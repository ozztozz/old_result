# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.3.e: TYF Rekoru Altinda Kalan ham_satir Kanitli dogum_yili Duzeltmesi

Kapsam:
- 146002 Mehmet Ali TOPAL: 2016 -> 2006
- 146838 Berat ALTINDAG:   2016 -> 2008
- 147276 Mirac Huseyin YILDIZ: 2014 -> 2010
- 147279 Akin Sarp KIRIS:  2014 -> 2010
- 147386 Mehmet Yigit KUCUKYILDIZ: 2015 -> 2009
"""
import argparse
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"

FIXES = [
    (146002, 2016, 2006),
    (146838, 2016, 2008),
    (147276, 2014, 2010),
    (147279, 2014, 2010),
    (147386, 2015, 2009),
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
    for sid, old_dy, new_dy in FIXES:
        row = cur.execute("SELECT id, sporcu_adi, dogum_yili FROM sporcular WHERE id = ?", (sid,)).fetchone()
        if row and row[2] == old_dy:
            ready.append((sid, row[1], old_dy, new_dy))

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Hazir: {len(ready)}")
    for r in ready:
        print(" ", r)

    if args.apply and ready:
        try:
            for sid, _, old_dy, new_dy in ready:
                cur.execute("UPDATE sporcular SET dogum_yili = ? WHERE id = ? AND dogum_yili = ?", (new_dy, sid, old_dy))
                cur.execute(
                    """
                    UPDATE yaris_sonuclari
                    SET hesaplanan_yas = CAST(substr((SELECT e.yaris_tarihi_baslangic FROM events e WHERE e.id = yaris_sonuclari.event_id), 1, 4) AS INT) - ?
                    WHERE sporcu_id = ?
                      AND event_id IN (SELECT id FROM events WHERE yaris_tarihi_baslangic IS NOT NULL)
                    """,
                    (new_dy, sid),
                )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
