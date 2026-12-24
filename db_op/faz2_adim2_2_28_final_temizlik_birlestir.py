# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.28: Son Denetimdeki 18 Kesin Mukerrer Ciftinin Birlestirilmesi
"""
import argparse
import csv
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

PAIRS = [
    # 1. Kesin
    (145579, 25640, "KESIN"),
    # 2. Token-sort (Ad Soyad <-> Soyad Ad)
    (145587, 13678, "TOKEN_SORT"),
    (118335, 22404, "TOKEN_SORT"),
    (124587, 22418, "TOKEN_SORT"),
    (124576, 25423, "TOKEN_SORT"),
    (117721, 36058, "TOKEN_SORT"),
    (117720, 36181, "TOKEN_SORT"),
    (39910, 118880, "TOKEN_SORT"),
    (124613, 51413, "TOKEN_SORT"),
    (137227, 134771, "TOKEN_SORT"),
    # 3. cinsiyet=NULL vs DOLU (ayni kulup)
    (126695, 126003, "CINS_NULL"),
    # 4. dy=NULL vs DOLU (ayni kulup, cakismasiz)
    (169900, 715, "DY_NULL"),
    (162480, 18314, "DY_NULL"),
    (169893, 156774, "DY_NULL"),
    # 5. Takim ayni ad
    (147560, 110813, "TAKIM_AD"),
    (156871, 153412, "TAKIM_AD"),
    (171341, 171339, "TAKIM_AD"),
    (151376, 151374, "TAKIM_AD"),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    actions = []
    for src_id, dst_id, sebep in PAIRS:
        src = conn.execute("SELECT sporcu_adi FROM sporcular WHERE id=?", (src_id,)).fetchone()
        dst = conn.execute("SELECT sporcu_adi FROM sporcular WHERE id=?", (dst_id,)).fetchone()
        if not src or not dst:
            continue
        if args.apply:
            merge_athlete(conn, src_id, dst_id)
        actions.append({
            "src_id": src_id, "dst_id": dst_id, "sebep": sebep,
            "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
        })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_28_final_uygulanan.csv" if args.apply else "faz2_adim2_2_28_final_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["src_id", "dst_id", "sebep", "src_ad", "dst_ad"])
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Birlestirme: {len(actions)} | Mevcut sporcular: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
