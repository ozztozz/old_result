# -*- coding: utf-8 -*-
"""
Faz 1 - Adim 1.2.5: FMV Isik Spor Kulubu Birlestirmesi (26316, 23775 -> 2616)

Kapsam:
- 26316 (Feyziye Mektepleri Vakfi Isik Okullari Spor Kulubu) -> 2616 (Fmv Isik Spor Kulubu)
- 23775 (Fevziye Mektepleri (FMV)Vakfi Isik Spor Kulubu) -> 2616 (Fmv Isik Spor Kulubu)
"""
import argparse
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"

TARGET_ID = 2616
SOURCE_IDS = [26316, 23775]


def merge_club(cur: sqlite3.Cursor, src_id: int, dst_id: int):
    # 1. sporcu_kulup_tarihce cakismalarini coz
    src_tars = cur.execute(
        "SELECT id, sporcu_id, toplam_yaris_sayisi, ilk_yaris_tarihi, son_yaris_tarihi FROM sporcu_kulup_tarihce WHERE kulup_id = ?",
        (src_id,),
    ).fetchall()
    for tid, sid, cnt, ilk_t, son_t in src_tars:
        dst_tar = cur.execute(
            "SELECT id, toplam_yaris_sayisi, ilk_yaris_tarihi, son_yaris_tarihi FROM sporcu_kulup_tarihce WHERE sporcu_id = ? AND kulup_id = ?",
            (sid, dst_id),
        ).fetchone()
        if dst_tar:
            dtid, dcnt, dilk, dson = dst_tar
            cur.execute(
                "UPDATE yaris_sonuclari SET sporcu_kulup_tarihce_id = ? WHERE sporcu_kulup_tarihce_id = ?",
                (dtid, tid),
            )
            new_ilk = min([x for x in (dilk, ilk_t) if x], default=None)
            new_son = max([x for x in (dson, son_t) if x], default=None)
            cur.execute(
                "UPDATE sporcu_kulup_tarihce SET toplam_yaris_sayisi = ?, ilk_yaris_tarihi = ?, son_yaris_tarihi = ? WHERE id = ?",
                ((dcnt or 0) + (cnt or 0), new_ilk, new_son, dtid),
            )
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE id = ?", (tid,))
        else:
            cur.execute("UPDATE sporcu_kulup_tarihce SET kulup_id = ? WHERE id = ?", (dst_id, tid))

    # 2. yaris_sonuclari ve sporcular.birincil_kulup_id guncelle
    cur.execute("UPDATE yaris_sonuclari SET kulup_id = ? WHERE kulup_id = ?", (dst_id, src_id))
    cur.execute("UPDATE sporcular SET birincil_kulup_id = ? WHERE birincil_kulup_id = ?", (dst_id, src_id))

    # 3. Kaynak kulubu sil
    cur.execute("DELETE FROM kulupler WHERE id = ?", (src_id,))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db, timeout=30.0)
    cur = conn.cursor()
    cur.execute("PRAGMA busy_timeout = 10000")

    dst = cur.execute("SELECT id, kulup_adi FROM kulupler WHERE id = ?", (TARGET_ID,)).fetchone()
    srcs = cur.execute(
        f"SELECT id, kulup_adi FROM kulupler WHERE id IN ({','.join('?' * len(SOURCE_IDS))})",
        SOURCE_IDS,
    ).fetchall()

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Hedef: {dst} | Kaynaklar: {srcs}")
    if args.apply and dst and srcs:
        try:
            for sid, _ in srcs:
                merge_club(cur, sid, TARGET_ID)
            # Hedef kulup sayaclarini guncelle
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
                (TARGET_ID,),
            ).fetchone()
            cur.execute(
                "UPDATE kulupler SET toplam_sporcu_sayisi = ?, toplam_yaris_sayisi = ?, ilk_yaris_tarihi = ?, son_yaris_tarihi = ? WHERE id = ?",
                (agg[0], agg[1], agg[2], agg[3], TARGET_ID),
            )
            conn.commit()
            print(f"Birlestirme tamamlandi. {TARGET_ID} guncel: sporcu={agg[0]}, yaris={agg[1]}")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
