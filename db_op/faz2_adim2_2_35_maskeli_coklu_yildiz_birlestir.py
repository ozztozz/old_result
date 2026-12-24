# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.35: Turkce Karakter Coklu Yildiz & Yeni Acilan Maskeli Birlestirmesi

athlete_matcher.py guncellemesi ve Adim 2.3.c/d/e + 2.5.b sonrasinda aciga cikan
11 kesin Maskeli -> Gercek sporcu eslesmesini birlestirir.
"""
import argparse
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"

MERGES = [
    (171902, 21094),
    (171898, 8950),
    (171892, 147386),
    (171890, 21984),
    (171883, 19803),
    (171874, 22212),
    (168897, 155341),
    (163774, 147069),
    (114517, 51635),
    (114204, 147279),
    (58257, 21327),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db, timeout=30.0)
    cur = conn.cursor()
    cur.execute("PRAGMA busy_timeout = 10000")

    ready = []
    for src_id, dst_id in MERGES:
        s = cur.execute("SELECT id, sporcu_adi FROM sporcular WHERE id = ?", (src_id,)).fetchone()
        d = cur.execute("SELECT id, sporcu_adi FROM sporcular WHERE id = ?", (dst_id,)).fetchone()
        if s and d:
            ready.append((src_id, s[1], dst_id, d[1]))

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Hazir: {len(ready)}")
    for r in ready:
        print(" ", r)

    if args.apply and ready:
        try:
            for src_id, _, dst_id, _ in ready:
                merge_athlete(cur, src_id, dst_id)
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
