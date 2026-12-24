"""
Adım 3.16: Yerel kopya DB (db_op/yuzme_local_reparse.db) üzerinde tüm CanliYaris
kayıtlarını güncel LocalLiveEngine ile yarış yarış sıfırdan yeniden işler,
öncesi/sonrası metriklerini (sonuç, maskeli, isim-maske uyuşmazlığı, kulüpsüz,
kulüp sayısı, süre) db_op/reparse_progress.jsonl dosyasına kaydeder.
"""

import argparse
import json
import os
import re
import sqlite3
import sys
import time


def _norm_tr(s: str) -> str:
    s = (s or "").upper()
    for a, b in [("İ", "I"), ("I", "I"), ("Ş", "S"), ("Ğ", "G"), ("Ü", "U"), ("Ö", "O"), ("Ç", "C")]:
        s = s.replace(a, b)
    return s


def _mask_matches(mask: str, full: str) -> bool:
    if not mask or "*" not in mask:
        return True
    if full.startswith("Maskeli sporcu ("):
        full = full[len("Maskeli sporcu ("):-1]
    m_first = _norm_tr(mask).split()[0] if _norm_tr(mask).split() else ""
    f_first = _norm_tr(full).split()[0] if _norm_tr(full).split() else ""
    if not m_first or not f_first:
        return True
    pat = "^" + re.escape(m_first).replace(r"\*", ".*") + "$"
    return bool(re.match(pat, f_first))


def measure_event(conn: sqlite3.Connection, event_id: int) -> dict:
    sonuc = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE event_id=?", (event_id,)).fetchone()[0]
    kulupsuz = conn.execute(
        "SELECT COUNT(*) FROM yaris_sonuclari WHERE event_id=? AND kulup_id IS NULL", (event_id,)
    ).fetchone()[0]
    maskeli = conn.execute(
        """
        SELECT COUNT(DISTINCT ys.sporcu_id)
        FROM yaris_sonuclari ys
        JOIN sporcular s ON s.id = ys.sporcu_id
        WHERE ys.event_id=? AND s.sporcu_adi LIKE 'Maskeli sporcu (%'
        """,
        (event_id,),
    ).fetchone()[0]
    rows = conn.execute(
        """
        SELECT ys.sporcu_id, s.sporcu_adi, ys.sporcu_maskeli
        FROM yaris_sonuclari ys
        JOIN sporcular s ON s.id = ys.sporcu_id
        WHERE ys.event_id=? AND ys.sporcu_maskeli IS NOT NULL AND ys.sporcu_maskeli != ''
        GROUP BY ys.sporcu_id, ys.sporcu_maskeli
        """,
        (event_id,),
    ).fetchall()
    uyumsuz = sum(1 for r in rows if not _mask_matches(r[2], r[1]))
    return {
        "sonuc": sonuc,
        "kulupsuz": kulupsuz,
        "maskeli": maskeli,
        "uyumsuz": uyumsuz,
    }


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
        SET toplam_yaris_sayisi = ?, ilk_yaris_tarihi = ?, son_yaris_tarihi = ?, birincil_kulup_id = ?
        WHERE id = ?
        """,
        (cnt, min_dt, max_dt, primary_club, sporcu_id),
    )
    conn.execute(
        """
        DELETE FROM sporcu_kulup_tarihce
        WHERE sporcu_id = ?
          AND id NOT IN (
              SELECT DISTINCT sporcu_kulup_tarihce_id FROM yaris_sonuclari
              WHERE sporcu_id = ? AND sporcu_kulup_tarihce_id IS NOT NULL
          )
          AND kulup_id NOT IN (
              SELECT DISTINCT kulup_id FROM yaris_sonuclari
              WHERE sporcu_id = ? AND kulup_id IS NOT NULL
          )
        """,
        (sporcu_id, sporcu_id, sporcu_id),
    )


def reset_single_event(db_path: str, event_id: int) -> None:
    conn = sqlite3.connect(db_path, timeout=60.0)
    try:
        affected_sp = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT sporcu_id FROM yaris_sonuclari WHERE event_id=?", (event_id,)
            ).fetchall()
        ]
        only_sp = [
            r[0]
            for r in conn.execute(
                """
                SELECT s.id FROM sporcular s
                WHERE EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.sporcu_id=s.id AND ys.event_id=?)
                  AND NOT EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.sporcu_id=s.id AND ys.event_id!=?)
                """,
                (event_id, event_id),
            ).fetchall()
        ]
        conn.execute("DELETE FROM yaris_sonuclari WHERE event_id=?", (event_id,))
        only_sp_set = set(only_sp)
        if only_sp:
            ph = ",".join("?" * len(only_sp))
            conn.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id IN ({ph})", only_sp)
            conn.execute(f"DELETE FROM sporcular WHERE id IN ({ph})", only_sp)
        for sid in affected_sp:
            if sid not in only_sp_set:
                refresh_athlete_stats(conn, sid)

        conn.execute(
            """
            UPDATE canli_yaris_dosyalari
            SET durum='BEKLEMEDE', content_hash=NULL, etag=NULL, last_modified=NULL, kayit_sayisi=0
            WHERE event_id=?
            """,
            (event_id,),
        )
        conn.execute(
            """
            UPDATE canli_yarislar
            SET durum='ISLENIYOR', islenen_start_listesi=0, islenen_sonuc_listesi=0, eklenen_kayit_sayisi=0
            WHERE event_id=?
            """,
            (event_id,),
        )
        conn.commit()
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--db",
        default=os.path.join(os.path.dirname(__file__), "yuzme_local_reparse.db"),
    )
    parser.add_argument(
        "--log",
        default=os.path.join(os.path.dirname(__file__), "reparse_progress.jsonl"),
    )
    parser.add_argument("--order", choices=["asc", "desc"], default="desc")
    parser.add_argument("--limit", type=int, default=0, help="0 = tumu")
    args = parser.parse_args()

    os.environ["YUZME_DB_PATH"] = os.path.abspath(args.db)
    project_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "yuzme_projesi"))
    sys.path.insert(0, project_dir)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "yuzme_projesi.settings")
    import django

    django.setup()
    from sonuclar.local_live_engine import LocalLiveEngine, is_ignored_portal_test_meet
    from sonuclar.models import CanliYaris

    done_events: set[int] = set()
    if os.path.exists(args.log):
        with open(args.log, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    done_events.add(json.loads(line)["event_id"])

    qs = CanliYaris.objects.exclude(event_id__isnull=True).select_related("event")
    qs = qs.order_by("id" if args.order == "asc" else "-id")
    meets = [y for y in qs if y.event_id not in done_events and not is_ignored_portal_test_meet(y.musabaka_adi)]
    if args.limit > 0:
        meets = meets[: args.limit]

    print(f"DB: {args.db} | Islenecek yaris: {len(meets)} | Daha once biten: {len(done_events)}")
    engine = LocalLiveEngine()

    for idx, y in enumerate(meets, 1):
        eid = y.event_id
        t0 = time.perf_counter()
        conn = sqlite3.connect(args.db, timeout=60.0)
        before = measure_event(conn, eid)
        clubs_before = conn.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()

        reset_single_event(args.db, eid)
        y.refresh_from_db()
        res = engine.process_meet(y, force=True)

        conn = sqlite3.connect(args.db, timeout=60.0)
        after = measure_event(conn, eid)
        clubs_after = conn.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()

        dt = round(time.perf_counter() - t0, 1)
        rec = {
            "cy_id": y.id,
            "event_id": eid,
            "musabaka_adi": y.musabaka_adi,
            "before": before,
            "after": after,
            "yeni_kulup": clubs_after - clubs_before,
            "hatalar": res.get("hatalar", []),
            "sure_sn": dt,
        }
        with open(args.log, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(
            f"[{idx}/{len(meets)}] E{eid} (CY#{y.id}) {dt}s | "
            f"sonuc:{before['sonuc']}->{after['sonuc']} | "
            f"uyumsuz:{before['uyumsuz']}->{after['uyumsuz']} | "
            f"maskeli:{before['maskeli']}->{after['maskeli']} | "
            f"kulupsuz:{before['kulupsuz']}->{after['kulupsuz']} | "
            f"+kulup:{clubs_after - clubs_before} | err:{len(rec['hatalar'])}"
        )


if __name__ == "__main__":
    main()
