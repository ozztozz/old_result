# -*- coding: utf-8 -*-
"""
Faz 1 - Adim 1.2.6: #823 Ulusal Yarisinda Antalya Iliyle Acilan Yeni Kuluplerin Birlestirilmesi & Il Duzeltmesi

- 26308 (1954 Hendek Spor Kulubu) -> 208 (1954 Hendekspor, il='Sakarya')
- 26317 (Cayirova Belediyesi Egitim Spor Kulubu) -> 6792 (Cayirova Egitim Spor Kulubu, Kocaeli)
- 26318 (Yalova Genclik Ve Spor Il Mudurlugu Spor Kulubu) -> 6458 (Yalova Genclik Hizmetleri Spor Kulubu, Yalova)
- 26320 (Sehitkamil Bahcelievler Yildiz Spor Kulubu) -> 14947 (Gaziantep Sehitkamil Bahceliev, Gaziantep)
- 26309 (Egyptian Swimming Federation) -> il=NULL
"""
import argparse
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz1_adim1_2_5_fmv_kulup_birlestir import merge_club

DB_PATH = BASE_DIR / "yuzme_work.db"

MERGES = [
    (26308, 208, "Sakarya"),
    (26317, 6792, None),
    (26318, 6458, None),
    (26320, 14947, None),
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
    for src_id, dst_id, new_il in MERGES:
        s = cur.execute("SELECT id, kulup_adi FROM kulupler WHERE id = ?", (src_id,)).fetchone()
        d = cur.execute("SELECT id, kulup_adi FROM kulupler WHERE id = ?", (dst_id,)).fetchone()
        if s and d:
            ready.append((src_id, s[1], dst_id, d[1], new_il))

    eg = cur.execute("SELECT id, il FROM kulupler WHERE id = 26309").fetchone()
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Birlestirme: {len(ready)} | 26309: {eg}")
    for r in ready:
        print(" ", r)

    if args.apply:
        try:
            for src_id, _, dst_id, _, new_il in ready:
                merge_club(cur, src_id, dst_id)
                if new_il:
                    cur.execute("UPDATE kulupler SET il = ? WHERE id = ?", (new_il, dst_id))
                agg = cur.execute(
                    """
                    SELECT COUNT(DISTINCT CASE WHEN s.cinsiyet NOT IN ('Takım', 'Karma') THEN ys.sporcu_id END),
                           COUNT(*),
                           MIN(e.yaris_tarihi_baslangic),
                           MAX(e.yaris_tarihi_baslangic)
                    FROM yaris_sonuclari ys
                    LEFT JOIN sporcular s ON s.id = ys.sporcu_id
                    LEFT JOIN events e ON e.id = ys.event_id
                    WHERE ys.kulup_id = ?
                    """,
                    (dst_id,),
                ).fetchone()
                cur.execute(
                    "UPDATE kulupler SET toplam_sporcu_sayisi = ?, toplam_yaris_sayisi = ?, ilk_yaris_tarihi = ?, son_yaris_tarihi = ? WHERE id = ?",
                    (agg[0], agg[1], agg[2], agg[3], dst_id),
                )
            if eg and eg[1] is not None:
                cur.execute("UPDATE kulupler SET il = NULL WHERE id = 26309")
            conn.commit()
            print("Birlestirme ve il duzeltmeleri tamamlandi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
