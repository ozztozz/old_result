"""
Adım 3.13: PORTAL TEST MÜSABAKASI - BAŞVURU YAPMAYINIZ (event_id 1610, 1618)
kayıtlarını, bu yarışlara bağlı canli_yaris_dosyalari / canli_yarislar / events
kayıtlarını, yalnızca bu yarışlarda geçen sporcu/kulüp kayıtlarını temizler ve
etkilenen sporcuların birincil_kulup_id + sporcu_kulup_tarihce + istatistiklerini
kalan gerçek yarışlara göre (okul_mu=0 öncelikli) geri alır.
"""

import argparse
import os
import sqlite3

PORTAL_EVENT_IDS = (1610, 1618)


def refresh_athlete_after_delete(conn: sqlite3.Connection, sporcu_id: int) -> tuple[int | None, int | None]:
    """Kalan gerçek yarışlara göre sporcunun birincil_kulup_id ve tarihçesini günceller."""
    old_row = conn.execute(
        "SELECT birincil_kulup_id FROM sporcular WHERE id=?", (sporcu_id,)
    ).fetchone()
    old_club_id = old_row[0] if old_row else None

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

    # Önce okul_mu=0 (gerçek yüzme kulübü) olan en güncel yarışı ara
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
        new_club_id = non_school[0]
    else:
        fallback = conn.execute(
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
        new_club_id = fallback[0] if fallback else None

    conn.execute(
        """
        UPDATE sporcular
        SET toplam_yaris_sayisi = ?,
            ilk_yaris_tarihi = ?,
            son_yaris_tarihi = ?,
            birincil_kulup_id = ?
        WHERE id = ?
        """,
        (cnt, min_dt, max_dt, new_club_id, sporcu_id),
    )

    # Kalan yaris_sonuclari tarafından referans edilmeyen tarihçe satırlarını sil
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
    return old_club_id, new_club_id


def run(db_path: str, apply: bool) -> None:
    conn = sqlite3.connect(db_path, timeout=60.0)
    conn.row_factory = sqlite3.Row
    try:
        ev_rows = conn.execute(
            "SELECT id, musabaka_adi FROM events WHERE id IN (1610, 1618) ORDER BY id"
        ).fetchall()
        ys_cnt = conn.execute(
            "SELECT COUNT(*) FROM yaris_sonuclari WHERE event_id IN (1610, 1618)"
        ).fetchone()[0]
        cy_rows = conn.execute(
            "SELECT id, event_id FROM canli_yarislar WHERE event_id IN (1610, 1618)"
        ).fetchall()
        cyd_cnt = conn.execute(
            "SELECT COUNT(*) FROM canli_yaris_dosyalari WHERE event_id IN (1610, 1618)"
        ).fetchone()[0]

        affected_sp = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT sporcu_id FROM yaris_sonuclari WHERE event_id IN (1610, 1618)"
            ).fetchall()
        ]
        only_sp = [
            r[0]
            for r in conn.execute(
                """
                SELECT s.id FROM sporcular s
                WHERE EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.sporcu_id=s.id AND ys.event_id IN (1610,1618))
                  AND NOT EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.sporcu_id=s.id AND ys.event_id NOT IN (1610,1618))
                """
            ).fetchall()
        ]
        only_kl = [
            r[0]
            for r in conn.execute(
                """
                SELECT k.id FROM kulupler k
                WHERE EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.kulup_id=k.id AND ys.event_id IN (1610,1618))
                  AND NOT EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.kulup_id=k.id AND ys.event_id NOT IN (1610,1618))
                  AND NOT EXISTS (
                      SELECT 1 FROM sporcular s
                      WHERE s.birincil_kulup_id=k.id
                        AND EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.sporcu_id=s.id AND ys.event_id NOT IN (1610,1618))
                  )
                """
            ).fetchall()
        ]

        print(f"DB: {db_path} | Mode: {'APPLY' if apply else 'DRY-RUN'}")
        print(f"Events: {[dict(r) for r in ev_rows]}")
        print(f"Silinecek yaris_sonuclari: {ys_cnt}")
        print(f"Silinecek canli_yarislar: {len(cy_rows)}, canli_yaris_dosyalari: {cyd_cnt}")
        print(f"Etkilenen sporcu: {len(affected_sp)} (yalnizca testte olan silinecek: {len(only_sp)})")
        print(f"Yalnizca testte olan silinecek kulup: {only_kl}")

        if not apply:
            print("[DRY-RUN] Degisiklik yazilmadi.")
            return

        conn.execute("DELETE FROM yaris_sonuclari WHERE event_id IN (1610, 1618)")
        conn.execute("DELETE FROM canli_yaris_dosyalari WHERE event_id IN (1610, 1618)")
        conn.execute("DELETE FROM canli_yarislar WHERE event_id IN (1610, 1618)")
        conn.execute("DELETE FROM events WHERE id IN (1610, 1618)")

        only_sp_set = set(only_sp)
        if only_sp:
            ph = ",".join("?" * len(only_sp))
            conn.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id IN ({ph})", only_sp)
            conn.execute(f"DELETE FROM sporcular WHERE id IN ({ph})", only_sp)

        club_reverted = 0
        for sid in affected_sp:
            if sid in only_sp_set:
                continue
            old_k, new_k = refresh_athlete_after_delete(conn, sid)
            if old_k != new_k:
                club_reverted += 1

        if only_kl:
            ph = ",".join("?" * len(only_kl))
            conn.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE kulup_id IN ({ph})", only_kl)
            conn.execute(f"DELETE FROM kulupler WHERE id IN ({ph})", only_kl)

        conn.commit()
        print(f"[OK] Temizlendi. Kulubu eski/gercek haline donen sporcu sayisi: {club_reverted}")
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
