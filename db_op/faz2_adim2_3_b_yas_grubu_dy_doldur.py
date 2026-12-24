# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.3.b: dogum_yili=NULL Sporcularda Tekil yas_grubu Uzerinden Dogum Yili Cikarimi

Kapsam:
- dogum_yili IS NULL ve bireysel olan sporcular icin yaris_sonuclari.yas_grubu
  (`11 yaş`, `12 yaş` vb. tekil yas gruplari) + events.yaris_tarihi_baslangic taranir.
- Tum tekil yas gruplarindan tutarli tek bir dogum yili (`event_year - yas`) cikiyorsa:
  1. Ayni (norm_ad, dy, cinsiyet) + (kulup veya il) icinde tekil mevcut temiz kayit varsa -> BIRLESTIR,
  2. Yoksa -> dogum_yili = inferred_dy olarak doldurulur (DY_DOLDUR).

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
RE_SINGLE_AGE = re.compile(r"^(\d{1,2})\s*(?:yaş|yas)$", re.IGNORECASE)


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
    counts = {"BIRLESTIR": 0, "DY_DOLDUR": 0, "CELISKI_ATLA": 0}

    for t in targets:
        sid = t["id"]
        ys = conn.execute(
            """
            SELECT y.yas_grubu, e.yaris_tarihi_baslangic
            FROM yaris_sonuclari y
            JOIN events e ON e.id = y.event_id
            WHERE y.sporcu_id = ?
            """,
            (sid,),
        ).fetchall()
        inferred = set()
        for r in ys:
            yg = (r["yas_grubu"] or "").strip()
            dt = (r["yaris_tarihi_baslangic"] or "").strip()
            m = RE_SINGLE_AGE.match(yg)
            if m and len(dt) >= 4 and dt[:4].isdigit():
                age = int(m.group(1))
                ev_yr = int(dt[:4])
                if 5 <= age <= 95:
                    inferred.add(ev_yr - age)

        if not inferred:
            continue
        if len(inferred) > 1:
            counts["CELISKI_ATLA"] += 1
            continue

        dy = next(iter(inferred))
        cands = clean_by_key.get((norm_tr(t["sporcu_adi"]), dy, t["cinsiyet"]), [])
        # Ayni kulup veya ayni il ve yaris cakismasi olmayan tekil aday
        src_il = kulup_il.get(t["birincil_kulup_id"])
        valid_cands = [
            c for c in cands
            if (c["birincil_kulup_id"] == t["birincil_kulup_id"] or (src_il and kulup_il.get(c["birincil_kulup_id"]) == src_il))
            and not (sp_races[sid] & sp_races[c["id"]])
        ]
        if len(valid_cands) == 1:
            dst = valid_cands[0]
            counts["BIRLESTIR"] += 1
            if args.apply:
                merge_athlete(conn, sid, dst["id"])
            actions.append({
                "sporcu_id": sid, "islem": "BIRLESTIR", "sporcu_adi": t["sporcu_adi"],
                "dogum_yili": dy, "hedef_id": dst["id"], "hedef_ad": dst["sporcu_adi"],
            })
        else:
            counts["DY_DOLDUR"] += 1
            if args.apply:
                conn.execute("UPDATE sporcular SET dogum_yili=? WHERE id=?", (dy, sid))
            actions.append({
                "sporcu_id": sid, "islem": "DY_DOLDUR", "sporcu_adi": t["sporcu_adi"],
                "dogum_yili": dy, "hedef_id": sid, "hedef_ad": t["sporcu_adi"],
            })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_3_b_yas_grubu_dy_uygulanan.csv" if args.apply else "faz2_adim2_3_b_yas_grubu_dy_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["sporcu_id", "islem", "sporcu_adi", "dogum_yili", "hedef_id", "hedef_ad"])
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
