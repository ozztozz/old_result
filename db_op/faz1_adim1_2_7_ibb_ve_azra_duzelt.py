# -*- coding: utf-8 -*-
"""
Faz 1 - Adim 1.2.7: 26306 (IBB mukerreri) -> 3182 ve 170938 Azra MINAZ duzeltmesi
"""
import argparse
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz1_adim1_2_5_fmv_kulup_birlestir import merge_club

DB_PATH = BASE_DIR / "yuzme_work.db"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db, timeout=30.0)
    cur = conn.cursor()
    cur.execute("PRAGMA busy_timeout = 10000")

    src = cur.execute("SELECT id, kulup_adi FROM kulupler WHERE id = 26306").fetchone()
    dst = cur.execute("SELECT id, kulup_adi FROM kulupler WHERE id = 3182").fetchone()
    azra = cur.execute("SELECT id, sporcu_adi FROM sporcular WHERE id = 170938").fetchone()
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | src={src} -> dst={dst} | azra={azra}")

    if args.apply:
        try:
            if src and dst:
                merge_club(cur, 26306, 3182)
                agg = cur.execute(
                    """
                    SELECT COUNT(DISTINCT CASE WHEN s.cinsiyet NOT IN ('Takım', 'Karma') THEN ys.sporcu_id END),
                           COUNT(*),
                           MIN(e.yaris_tarihi_baslangic),
                           MAX(e.yaris_tarihi_baslangic)
                    FROM yaris_sonuclari ys
                    LEFT JOIN sporcular s ON s.id = ys.sporcu_id
                    LEFT JOIN events e ON e.id = ys.event_id
                    WHERE ys.kulup_id = 3182
                    """
                ).fetchone()
                cur.execute(
                    "UPDATE kulupler SET toplam_sporcu_sayisi = ?, toplam_yaris_sayisi = ?, ilk_yaris_tarihi = ?, son_yaris_tarihi = ? WHERE id = 3182",
                    (agg[0], agg[1], agg[2], agg[3]),
                )
            if azra and azra[1] == "Azra Mi NAZ":
                cur.execute("UPDATE sporcular SET sporcu_adi = 'Azra MİNAZ' WHERE id = 170938")
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
