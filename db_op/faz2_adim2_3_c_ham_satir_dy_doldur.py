# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.3.c: ham_satir Uzerinden Eksik dogum_yili (+ 3 Kesin cinsiyet) Doldurma ve Adas Birlestirme

Kapsam:
1. dogum_yili IS NULL (1.814 bireysel kayit) icinde `ham_satir` verisinde dogum yili bulunanlar
   (or. `yaris terk Selin GUNES  03  Adana...`, `01.01.2003`, `BEYHAN06` vb.):
   - Tum satirlarindan tutarli tek bir dogum yili cikiyorsa:
     a) Ayni (norm_ad, dy, cinsiyet) + (kulup veya il) icinde tekil mevcut kayit varsa -> BIRLESTIR,
     b) Yoksa -> dogum_yili doldurulur (DY_DOLDUR).
2. cinsiyet IS NULL (20 kayit) icinde kesinlesen 3 kayit:
   - 129878 Ilgaz TUMER (`yaris_sonuclari.cinsiyet='Kizlar'`) -> KADIN
   - 135055 Ceyda Umut SERHAT -> KADIN
   - 134771 Toluhan BALCI -> ERKEK

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

RE_HAM_2D = re.compile(r"\s{2,}(0\d|1\d|2[0-3])\s{2,}")
RE_HAM_4D = re.compile(r"\b(19[4-9]\d|20[0-2]\d)\b")

CINS_FIX = {
    129878: "KADIN",
    135055: "KADIN",
    134771: "ERKEK",
}


def norm_tr(s: str) -> str:
    return (
        (s or "")
        .replace("İ", "I").replace("ı", "I")
        .replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G")
        .replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O")
        .replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def extract_dy_from_ham(ham: str, event_year: int | None):
    h = (ham or "").strip()
    if not h:
        return None
    # 1. 4 haneli dogum yili (tarih veya yil sutunu; yarisma yilindan en az 5 yil kucuk olmali)
    for m in RE_HAM_4D.finditer(h):
        yr = int(m.group(1))
        if event_year is None or yr <= event_year - 5:
            return yr
    # 2. Iki bosluk arasinda 2 haneli yil: '  03  ', '  10  ', '  15  '
    m2 = RE_HAM_2D.search(h)
    if m2:
        yy = int(m2.group(1))
        yr = (1900 + yy) if yy >= 30 else (2000 + yy)
        if event_year is None or yr <= event_year - 5:
            return yr
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    kulup_il = {r[0]: r[1] for r in conn.execute("SELECT id, il FROM kulupler")}
    sp_races = defaultdict(set)
    for sid, eid, mes, stil in conn.execute("SELECT sporcu_id, event_id, mesafe, stil FROM yaris_sonuclari"):
        if eid:
            sp_races[sid].add((eid, mes, stil))

    clean_by_key = defaultdict(list)
    for r in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular WHERE dogum_yili IS NOT NULL"
    ):
        clean_by_key[(norm_tr(r["sporcu_adi"]), r["dogum_yili"], r["cinsiyet"])].append(dict(r))

    targets = conn.execute(
        """
        SELECT s.id, s.sporcu_adi, s.cinsiyet, s.birincil_kulup_id
        FROM sporcular s
        WHERE s.dogum_yili IS NULL
          AND COALESCE(s.cinsiyet, '') NOT IN ('Takım', 'Karma')
          AND s.sporcu_adi NOT LIKE 'Maskeli%'
        ORDER BY s.id
        """
    ).fetchall()

    actions = []
    counts = {"BIRLESTIR": 0, "DY_DOLDUR": 0, "CINS_DOLDUR": 0}

    for t in targets:
        sid = t["id"]
        ys = conn.execute(
            """
            SELECT y.ham_satir, e.yaris_tarihi_baslangic
            FROM yaris_sonuclari y
            LEFT JOIN events e ON e.id = y.event_id
            WHERE y.sporcu_id = ? AND y.ham_satir IS NOT NULL AND y.ham_satir != ''
            """,
            (sid,),
        ).fetchall()
        inferred = set()
        for r in ys:
            dt = (r["yaris_tarihi_baslangic"] or "").strip()
            ev_yr = int(dt[:4]) if len(dt) >= 4 and dt[:4].isdigit() else None
            dy = extract_dy_from_ham(r["ham_satir"], ev_yr)
            if dy is not None:
                inferred.add(dy)

        if len(inferred) != 1:
            continue
        dy = next(iter(inferred))

        cands = clean_by_key.get((norm_tr(t["sporcu_adi"]), dy, t["cinsiyet"]), [])
        src_il = kulup_il.get(t["birincil_kulup_id"])
        valid_cands = [
            c for c in cands
            if (
                (t["birincil_kulup_id"] and c["birincil_kulup_id"] == t["birincil_kulup_id"])
                or (src_il and kulup_il.get(c["birincil_kulup_id"]) == src_il)
            )
            and not (sp_races[sid] & sp_races[c["id"]])
        ]
        if len(valid_cands) == 1:
            dst = valid_cands[0]
            counts["BIRLESTIR"] += 1
            if args.apply:
                merge_athlete(conn, sid, dst["id"])
            actions.append({
                "sporcu_id": sid, "islem": "BIRLESTIR", "sporcu_adi": t["sporcu_adi"],
                "deger": dy, "hedef_id": dst["id"], "hedef_ad": dst["sporcu_adi"],
            })
        else:
            counts["DY_DOLDUR"] += 1
            if args.apply:
                conn.execute("UPDATE sporcular SET dogum_yili=? WHERE id=?", (dy, sid))
            actions.append({
                "sporcu_id": sid, "islem": "DY_DOLDUR", "sporcu_adi": t["sporcu_adi"],
                "deger": dy, "hedef_id": sid, "hedef_ad": t["sporcu_adi"],
            })

    for sid, cins in CINS_FIX.items():
        r = conn.execute("SELECT sporcu_adi, cinsiyet FROM sporcular WHERE id=?", (sid,)).fetchone()
        if r and r["cinsiyet"] is None:
            counts["CINS_DOLDUR"] += 1
            if args.apply:
                conn.execute("UPDATE sporcular SET cinsiyet=? WHERE id=?", (cins, sid))
            actions.append({
                "sporcu_id": sid, "islem": "CINS_DOLDUR", "sporcu_adi": r["sporcu_adi"],
                "deger": cins, "hedef_id": sid, "hedef_ad": r["sporcu_adi"],
            })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_3_c_ham_dy_cins_uygulanan.csv" if args.apply else "faz2_adim2_3_c_ham_dy_cins_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["sporcu_id", "islem", "sporcu_adi", "deger", "hedef_id", "hedef_ad"])
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print("Islem dagilimi:", counts)
    print(f"Toplam islem: {len(actions)} | Mevcut sporcular sayisi: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
