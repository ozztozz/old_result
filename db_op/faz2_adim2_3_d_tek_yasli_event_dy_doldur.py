# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.3.d: Tek-Yasli / Baskin (%94+, n>=50) Dogum Yilli Yarislardan Eksik dogum_yili Doldurma

Kapsam:
- Bilinen dogum yilli >= 50 sporcusu olup >= %94'u tek bir dogum yilinda yogunlasan
  (or. ev=1404 -> 2016 %98.8, ev=1406 -> 2017 %98.2, ev=1408 -> 2018 %94.2)
  ve `musabaka_adi`nda coklu yas araligi (`8-9`, `11-12`, `Acik`) gecmeyen yarislardaki
  `dogum_yili IS NULL` bireysel sporcular taranir.
- Tutarli tek bir dogum yili cikiyorsa:
  1. Ayni (norm_ad, dy, cinsiyet) + (kulup veya il) icinde tekil mevcut kayit varsa -> BIRLESTIR,
  2. Yoksa -> DY_DOLDUR.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
RE_RANGE = re.compile(r"\d+\s*[-/]\s*\d+")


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
    event_il = {r[0]: r[1] for r in conn.execute("SELECT id, sehir FROM events")}

    # 1. Tek-dogum-yili baskin eventleri bul
    ev_dy_counts = defaultdict(Counter)
    for eid, dy in conn.execute(
        """
        SELECT DISTINCT y.event_id, s.dogum_yili
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        WHERE y.event_id IS NOT NULL AND s.dogum_yili IS NOT NULL
          AND COALESCE(s.cinsiyet, '') NOT IN ('Takım', 'Karma')
        """
    ):
        pass  # DISTINCT yanlis sayar; sporcu bazli sayalim

    ev_sp_dy = defaultdict(dict)
    sp_races = defaultdict(set)
    sp_ev_ils = defaultdict(set)
    for sid, eid, mes, stil, dy, cins in conn.execute(
        """
        SELECT y.sporcu_id, y.event_id, y.mesafe, y.stil, s.dogum_yili, s.cinsiyet
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        WHERE y.event_id IS NOT NULL AND COALESCE(s.cinsiyet, '') NOT IN ('Takım', 'Karma')
        """
    ):
        sp_races[sid].add((eid, mes, stil))
        eil = event_il.get(eid)
        if eil and eil not in ("Genel", "Türkiye", "Bölge"):
            sp_ev_ils[sid].add(eil)
        if dy is not None:
            ev_sp_dy[eid][sid] = dy

    dominant_ev_dy = {}
    for eid, mp in ev_sp_dy.items():
        if len(mp) < 50:
            continue
        cnt = Counter(mp.values())
        top_dy, top_n = cnt.most_common(1)[0]
        ratio = top_n / len(mp)
        if ratio >= 0.94:
            title = conn.execute("SELECT musabaka_adi FROM events WHERE id=?", (eid,)).fetchone()["musabaka_adi"] or ""
            if RE_RANGE.search(title):
                continue
            dominant_ev_dy[eid] = (top_dy, ratio, len(mp), title)

    print("Baskin tek-dy eventler:", [(eid, v[0], f"{v[1]:.3f}", v[2], v[3][:35]) for eid, v in dominant_ev_dy.items()])

    clean_by_key = defaultdict(list)
    for r in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular WHERE dogum_yili IS NOT NULL"
    ):
        clean_by_key[(norm_tr(r["sporcu_adi"]), r["dogum_yili"], r["cinsiyet"])].append(dict(r))

    targets = conn.execute(
        """
        SELECT id, sporcu_adi, cinsiyet, birincil_kulup_id
        FROM sporcular
        WHERE dogum_yili IS NULL
          AND COALESCE(cinsiyet, '') NOT IN ('Takım', 'Karma')
          AND sporcu_adi NOT LIKE 'Maskeli%'
        ORDER BY id
        """
    ).fetchall()

    actions = []
    counts = {"BIRLESTIR": 0, "DY_DOLDUR": 0, "CELISKI_ATLA": 0}

    for t in targets:
        sid = t["id"]
        eids = {r[0] for r in conn.execute("SELECT DISTINCT event_id FROM yaris_sonuclari WHERE sporcu_id=?", (sid,)).fetchall()}
        inferred = {dominant_ev_dy[e][0] for e in eids if e in dominant_ev_dy}
        if not inferred:
            continue
        if len(inferred) > 1:
            counts["CELISKI_ATLA"] += 1
            continue
        dy = next(iter(inferred))

        cands = clean_by_key.get((norm_tr(t["sporcu_adi"]), dy, t["cinsiyet"]), [])
        src_il = kulup_il.get(t["birincil_kulup_id"])
        src_ils = ({src_il} if src_il else set()) | sp_ev_ils[sid]
        valid_cands = [
            c for c in cands
            if (
                (t["birincil_kulup_id"] and t["birincil_kulup_id"] != 2486 and c["birincil_kulup_id"] == t["birincil_kulup_id"])
                or (src_ils & (({kulup_il[c["birincil_kulup_id"]]} if kulup_il.get(c["birincil_kulup_id"]) else set()) | sp_ev_ils[c["id"]]))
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
    rep_name = "faz2_adim2_3_d_tek_yasli_event_uygulanan.csv" if args.apply else "faz2_adim2_3_d_tek_yasli_event_dry_run.csv"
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
