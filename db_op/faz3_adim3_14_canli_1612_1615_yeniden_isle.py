"""
Adım 3.14: Eski parser sürümüyle karışmış 1612 ve 1615 yarışlarının
yaris_sonuclari kayıtlarını (ve yalnızca bu yarışlarda açılmış yetim
sporcu/tarihçe kayıtlarını) temizleyip güncel LocalLiveEngine ile
sıfırdan yeniden parse eder.
"""

import argparse
import os
import sqlite3
import sys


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


def reset_events(db_path: str, event_ids: tuple[int, ...]) -> None:
    ph = ",".join("?" * len(event_ids))
    conn = sqlite3.connect(db_path, timeout=60.0)
    try:
        affected_sp = [
            r[0]
            for r in conn.execute(
                f"SELECT DISTINCT sporcu_id FROM yaris_sonuclari WHERE event_id IN ({ph})",
                event_ids,
            ).fetchall()
        ]
        only_sp = [
            r[0]
            for r in conn.execute(
                f"""
                SELECT s.id FROM sporcular s
                WHERE EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.sporcu_id=s.id AND ys.event_id IN ({ph}))
                  AND NOT EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.sporcu_id=s.id AND ys.event_id NOT IN ({ph}))
                """,
                event_ids + event_ids,
            ).fetchall()
        ]
        ys_cnt = conn.execute(
            f"SELECT COUNT(*) FROM yaris_sonuclari WHERE event_id IN ({ph})", event_ids
        ).fetchone()[0]
        print(f"Temizleniyor: events={event_ids}, yaris_sonuclari={ys_cnt}, yetim_sporcu={len(only_sp)}")

        conn.execute(f"DELETE FROM yaris_sonuclari WHERE event_id IN ({ph})", event_ids)
        only_sp_set = set(only_sp)
        if only_sp:
            sph = ",".join("?" * len(only_sp))
            conn.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id IN ({sph})", only_sp)
            conn.execute(f"DELETE FROM sporcular WHERE id IN ({sph})", only_sp)

        for sid in affected_sp:
            if sid not in only_sp_set:
                refresh_athlete_stats(conn, sid)

        conn.execute(
            f"""
            UPDATE canli_yaris_dosyalari
            SET durum='BEKLEMEDE', content_hash=NULL, etag=NULL, last_modified=NULL, kayit_sayisi=0
            WHERE event_id IN ({ph})
            """,
            event_ids,
        )
        conn.execute(
            f"""
            UPDATE canli_yarislar
            SET durum='PAUSED_REPARSE', islenen_start_listesi=0, islenen_sonuc_listesi=0, eklenen_kayit_sayisi=0
            WHERE event_id IN ({ph})
            """,
            event_ids,
        )
        conn.commit()
        print("[OK] DB temizlendi ve dosyalar BEKLEMEDE olarak isaretlendi.")
    finally:
        conn.close()


def reprocess_events(project_dir: str, event_ids: tuple[int, ...]) -> None:
    sys.path.insert(0, project_dir)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "yuzme_projesi.settings")
    import django

    django.setup()
    from sonuclar.local_live_engine import LocalLiveEngine
    from sonuclar.models import CanliYaris

    engine = LocalLiveEngine()
    for eid in event_ids:
        yaris = CanliYaris.objects.filter(event_id=eid).first()
        if not yaris:
            print(f"[SKIP] event_id={eid} CanliYaris bulunamadi")
            continue
        print(f"=== Yeniden isleniyor: event_id={eid} (CanliYaris #{yaris.id}) ===")
        res = engine.process_meet(yaris, force=True)
        print("Sonuc:", res)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="/home/ubuntu/app/database/yuzme_veritabani.db")
    parser.add_argument("--project", default="/home/ubuntu/app/yuzme_projesi")
    parser.add_argument("--events", default="1612,1615")
    args = parser.parse_args()
    eids = tuple(int(x.strip()) for x in args.events.split(",") if x.strip())
    reset_events(args.db, eids)
    reprocess_events(args.project, eids)
