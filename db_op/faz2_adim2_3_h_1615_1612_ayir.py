çok fazla maskeli v"""
Adım 2.3.h: 1615 yarışında #139376 (Ayça Deniz BERBEROĞLU, 2001) üzerine yazılan
3 satırı 2017 doğumlu 'Maskeli sporcu (Ayça *e*i* **r*r)' (#26329) kaydına,
1612 yarışında #9299 (Ekaterına Ivanova AVRAMOVA, 1991) üzerine yazılan 3 satırı
2016 doğumlu 'Maskeli sporcu (Sare *az***)' (#1467) kaydına ayırır.
"""

import argparse
import os
import sqlite3

SPLIT_TARGETS = [
    # (event_id, old_sporcu_id, new_masked_name, cinsiyet, dogum_yili, kulup_id)
    (1615, 139376, "Maskeli sporcu (Ayça *e*i* **r*r)", "Kadın", 2017, 26329),
    (1612, 9299, "Maskeli sporcu (Sare *az***)", "Kadın", 2016, 1467),
]


def refresh_athlete_stats(conn: sqlite3.Connection, sporcu_id: int) -> None:
    cnt_row = conn.execute(
        """
        SELECT COUNT(*), MIN(e.yaris_tarihi_baslangic), MAX(e.yaris_tarihi_baslangic)
        FROM yaris_sonuclari ys
        LEFT JOIN events e ON e.id = ys.event_id
        WHERE ys.sporcu_id = ?
        """,
        (sporcu_id,),
    ).fetchone()
    cnt, min_dt, max_dt = cnt_row[0], cnt_row[1], cnt_row[2]

    non_school = conn.execute(
        """
        SELECT ys.kulup_id
        FROM yaris_sonuclari ys
        JOIN kulupler k ON k.id = ys.kulup_id
        LEFT JOIN events e ON e.id = ys.event_id
        WHERE ys.sporcu_id = ?
          AND ys.kulup_id IS NOT NULL
          AND COALESCE(k.okul_mu, 0) = 0
        ORDER BY COALESCE(e.yaris_tarihi_baslangic, '') DESC, ys.id DESC
        LIMIT 1
        """,
        (sporcu_id,),
    ).fetchone()
    if non_school:
        primary_club = non_school[0]
    else:
        fb = conn.execute(
            """
            SELECT ys.kulup_id
            FROM yaris_sonuclari ys
            LEFT JOIN events e ON e.id = ys.event_id
            WHERE ys.sporcu_id = ? AND ys.kulup_id IS NOT NULL
            ORDER BY COALESCE(e.yaris_tarihi_baslangic, '') DESC, ys.id DESC
            LIMIT 1
            """,
            (sporcu_id,),
        ).fetchone()
        primary_club = fb[0] if fb else None

    conn.execute(
        """
        UPDATE sporcular
        SET toplam_yaris_sayisi = ?,
            ilk_yaris_tarihi = ?,
            son_yaris_tarihi = ?,
            birincil_kulup_id = ?
        WHERE id = ?
        """,
        (cnt, min_dt, max_dt, primary_club, sporcu_id),
    )

    conn.execute(
        """
        DELETE FROM sporcu_kulup_tarihce
        WHERE sporcu_id = ?
          AND id NOT IN (
              SELECT DISTINCT sporcu_kulup_tarihce_id
              FROM yaris_sonuclari
              WHERE sporcu_id = ? AND sporcu_kulup_tarihce_id IS NOT NULL
          )
          AND kulup_id NOT IN (
              SELECT DISTINCT kulup_id
              FROM yaris_sonuclari
              WHERE sporcu_id = ? AND kulup_id IS NOT NULL
          )
        """,
        (sporcu_id, sporcu_id, sporcu_id),
    )


def run(db_path: str, apply: bool) -> None:
    conn = sqlite3.connect(db_path, timeout=60.0)
    conn.row_factory = sqlite3.Row
    try:
        print(f"DB: {db_path} | Mode: {'APPLY' if apply else 'DRY-RUN'}")
        total_moved = 0

        for eid, old_id, new_name, cinsiyet, dy, kulup_id in SPLIT_TARGETS:
            rows = conn.execute(
                "SELECT id, yaris_no, stil, sporcu_maskeli FROM yaris_sonuclari WHERE event_id=? AND sporcu_id=?",
                (eid, old_id),
            ).fetchall()
            print(f"  event={eid} #{old_id} -> {new_name} ({cinsiyet}, {dy}, kulup={kulup_id}): {len(rows)} satir")
            if not rows:
                continue

            if not apply:
                total_moved += len(rows)
                continue

            existing = conn.execute(
                "SELECT id FROM sporcular WHERE sporcu_adi=? AND dogum_yili=? AND cinsiyet=? AND birincil_kulup_id=?",
                (new_name, dy, cinsiyet, kulup_id),
            ).fetchone()
            if existing:
                new_id = existing["id"]
            else:
                cur = conn.execute(
                    """
                    INSERT INTO sporcular (sporcu_adi, dogum_yili, yas_dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi)
                    VALUES (?, ?, ?, ?, ?, 0)
                    """,
                    (new_name, dy, dy, cinsiyet, kulup_id),
                )
                new_id = cur.lastrowid

            conn.execute(
                "UPDATE yaris_sonuclari SET sporcu_id=?, sporcu_kulup_tarihce_id=NULL WHERE event_id=? AND sporcu_id=?",
                (new_id, eid, old_id),
            )
            refresh_athlete_stats(conn, old_id)
            refresh_athlete_stats(conn, new_id)
            total_moved += len(rows)
            print(f"    -> Tasindi: yeni sporcu #{new_id}")

        if apply:
            conn.commit()
            print(f"[OK] Toplam {total_moved} satir ayrildi.")
        else:
            print(f"[DRY-RUN] Toplam {total_moved} satir ayrilacak.")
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
