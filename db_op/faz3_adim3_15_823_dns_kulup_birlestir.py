"""
Adım 3.15: Yarış 823 içinde StartList sonradan işlendiği için kulup_id=NULL kalan
15 DNS/DSQ ResultList satırını aynı (yaris_no, sporcu_maskeli) StartList
ikizlerindeki gerçek sporcu ve kulübe bağlar, mükerrer 'Bekleniyor' satırlarını
ve boşta kalan maskeli sporcuları (#171951..#171964) temizler.
"""

import argparse
import os
import sqlite3


def run(db_path: str, apply: bool) -> None:
    conn = sqlite3.connect(db_path, timeout=60.0)
    conn.row_factory = sqlite3.Row
    try:
        nulls = conn.execute(
            """
            SELECT ys.id, ys.sporcu_id, s.sporcu_adi, ys.yaris_no, ys.derece, ys.sporcu_maskeli
            FROM yaris_sonuclari ys
            JOIN sporcular s ON s.id = ys.sporcu_id
            WHERE ys.event_id = 823 AND ys.kulup_id IS NULL
            ORDER BY ys.id
            """
        ).fetchall()

        print(f"DB: {db_path} | Mode: {'APPLY' if apply else 'DRY-RUN'} | Bulunan: {len(nulls)}")
        old_masked_ids = set()
        target_athlete_ids = set()
        updated = 0
        deleted_start_dups = 0

        for r in nulls:
            st = conn.execute(
                """
                SELECT ys.id, ys.sporcu_id, s.sporcu_adi, ys.kulup_id, ys.seri, ys.kulvar, ys.giris_derecesi, ys.derece
                FROM yaris_sonuclari ys
                JOIN sporcular s ON s.id = ys.sporcu_id
                WHERE ys.event_id = 823
                  AND ys.yaris_no = ?
                  AND ys.sporcu_maskeli = ?
                  AND ys.kulup_id IS NOT NULL
                ORDER BY CASE WHEN ys.derece = 'Bekleniyor' THEN 0 ELSE 1 END, ys.id DESC
                LIMIT 1
                """,
                (r["yaris_no"], r["sporcu_maskeli"]),
            ).fetchone()
            if not st:
                print(f"  [SKIP] ys={r['id']} yno={r['yaris_no']} '{r['sporcu_maskeli']}' -> StartList ikizi yok")
                continue

            print(
                f"  ys={r['id']} ({r['derece']}) #{r['sporcu_id']} '{r['sporcu_maskeli']}' "
                f"-> #{st['sporcu_id']} {st['sporcu_adi']} (kulup={st['kulup_id']}, del_st={st['id']})"
            )
            old_masked_ids.add(r["sporcu_id"])
            target_athlete_ids.add(st["sporcu_id"])

            if apply:
                conn.execute(
                    """
                    UPDATE yaris_sonuclari
                    SET sporcu_id = ?,
                        kulup_id = ?,
                        sporcu_kulup_tarihce_id = NULL,
                        seri = COALESCE(seri, ?),
                        kulvar = COALESCE(kulvar, ?),
                        giris_derecesi = COALESCE(giris_derecesi, ?)
                    WHERE id = ?
                    """,
                    (st["sporcu_id"], st["kulup_id"], st["seri"], st["kulvar"], st["giris_derecesi"], r["id"]),
                )
                updated += 1
                if st["derece"] == "Bekleniyor":
                    conn.execute("DELETE FROM yaris_sonuclari WHERE id=?", (st["id"],))
                    deleted_start_dups += 1

        if apply:
            for sid in sorted(old_masked_ids):
                rem = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id=?", (sid,)).fetchone()[0]
                if rem == 0:
                    conn.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id=?", (sid,))
                    conn.execute("DELETE FROM sporcular WHERE id=?", (sid,))
            for sid in sorted(target_athlete_ids):
                cnt = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id=?", (sid,)).fetchone()[0]
                conn.execute("UPDATE sporcular SET toplam_yaris_sayisi=? WHERE id=?", (cnt, sid))
            conn.commit()
            print(f"[OK] {updated} satir baglandi, {deleted_start_dups} Bekleniyor ikizi silindi.")
        else:
            print("[DRY-RUN] Degisiklik yazilmadi.")
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--db",
        default=os.path.join(os.path.dirname(__file__), "yuzme_work.db"),
        help="SQLite DB yolu",
    )
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()
    run(args.db, apply=args.apply)
