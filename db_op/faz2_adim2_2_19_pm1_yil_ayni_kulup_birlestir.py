# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.19: Ayni (norm_ad, cinsiyet, kulup_id) + +-1 Yil Kaymasi 11 Ciftin Birlestirilmesi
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
    (150705, 61707),  # Beyazit MAZLUM
    (156741, 7302),   # Defne BILGEN
    (152454, 20058),  # Derin DEMIRCI
    (149717, 18088),  # Duru CETINOGLU
    (152457, 20807),  # Ela EKINCI
    (156797, 6359),   # Emir SIMSEK
    (156860, 21322),  # Habibe Sema CINOGLU
    (156847, 18425),  # Ilker KAS
    (156833, 18589),  # Ismail BILGI
    (156641, 23769),  # Kubra KESIMAL
    (156897, 31520),  # Masal Hira FITOZ
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    actions = []
    for src_id, dst_id in PAIRS:
        src = conn.execute("SELECT sporcu_adi, dogum_yili, birincil_kulup_id FROM sporcular WHERE id=?", (src_id,)).fetchone()
        dst = conn.execute("SELECT sporcu_adi, dogum_yili, birincil_kulup_id FROM sporcular WHERE id=?", (dst_id,)).fetchone()
        if not src or not dst:
            continue
        if args.apply:
            merge_athlete(conn, src_id, dst_id)
        actions.append({
            "src_id": src_id, "dst_id": dst_id,
            "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
            "src_dy": src["dogum_yili"], "dst_dy": dst["dogum_yili"],
            "kulup_id": dst["birincil_kulup_id"],
        })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_19_pm1_yil_uygulanan.csv" if args.apply else "faz2_adim2_2_19_pm1_yil_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["src_id", "dst_id", "src_ad", "dst_ad", "src_dy", "dst_dy", "kulup_id"])
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Birlestirme: {len(actions)} | Mevcut sporcular: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
