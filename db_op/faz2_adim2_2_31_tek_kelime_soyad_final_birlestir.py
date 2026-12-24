# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.31: Kalan Tek Kelimeli (. SOYAD Kayitlarinin Dogrulanmis 8 Birlestirmesi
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
    (149068, 1603, "Ankara tekil DEMİRKAYIK"),
    (151617, 119306, "Erzurum 2010 ERKEK tekil ÖZDEMİR"),
    (157683, 2604, "Ankara 2010 ERKEK tekil KALENDER"),
    (157722, 557, "Ankara KADIN tekil TUNÇYÜREKLİ"),
    (157733, 633, "Nesibe Aydin event=27 100 Serbest 1:10.55 SELAMOĞLU"),
    (162785, 633, "Nesibe Aydin 2014 M. SELAMOĞLU event=27 1:10.55"),
    (157116, 633, "Nesibe Aydin 2014 Muharrem Kaan S."),
    (149108, 534, "Batikent Doga Anadolu Lisesi 2014 KADIN GÜLÖKSÜZ"),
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
            "src_id": src_id, "dst_id": dst_id,
            "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
            "sebep": sebep,
        })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_31_tek_kelime_uygulanan.csv" if args.apply else "faz2_adim2_2_31_tek_kelime_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["src_id", "dst_id", "src_ad", "dst_ad", "sebep"])
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Birlestirme: {len(actions)} | Mevcut sporcular: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
