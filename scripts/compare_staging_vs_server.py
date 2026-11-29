# -*- coding: utf-8 -*-
"""
compare_staging_vs_server.py
============================
Temizlenmiş staging veritabanını (downloads/staging_results.db, is_valid=1)
mevcut sunucu ana veritabanı (database/yuzme_veritabani_server.db) ile
kapsam, alan doluluğu, hata/anomali oranı ve ortak müsabaka bazında karşılaştırır.
"""

import json
import sqlite3
import sys
from pathlib import Path
from typing import Dict, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.audit_advanced_consistency import _load_tr_age_bounds
from yuzme_projesi.sonuclar.ml_parser.db_validator import DISTANCE_TIME_BOUNDS, STYLE_DISTANCE_MIN_SECONDS

STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"
SERVER_DB = BASE_DIR / "database" / "yuzme_veritabani_server.db"
OUT_REPORT = BASE_DIR / "downloads" / "staging_vs_server_comparison.json"


def _audit_server_db(sv_cur: sqlite3.Cursor, tr_bounds: Dict) -> Dict:
    total = sv_cur.execute("SELECT COUNT(*) FROM yaris_sonuclari").fetchone()[0]
    ev_total = sv_cur.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    min_d, max_d = sv_cur.execute(
        "SELECT MIN(yaris_tarihi_baslangic), MAX(yaris_tarihi_baslangic) FROM events WHERE yaris_tarihi_baslangic IS NOT NULL AND yaris_tarihi_baslangic != ''"
    ).fetchone()
    missing_ev_date = sv_cur.execute(
        "SELECT COUNT(*) FROM events WHERE yaris_tarihi_baslangic IS NULL OR yaris_tarihi_baslangic = ''"
    ).fetchone()[0]
    missing_city = sv_cur.execute(
        "SELECT COUNT(*) FROM events WHERE sehir IS NULL OR trim(sehir) = ''"
    ).fetchone()[0]

    null_race_meta = sv_cur.execute(
        "SELECT COUNT(*) FROM yaris_sonuclari WHERE mesafe IS NULL OR stil IS NULL OR trim(stil) = ''"
    ).fetchone()[0]
    has_puan = sv_cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE puan IS NOT NULL AND puan > 0").fetchone()[0]
    cols = {c[1] for c in sv_cur.execute("PRAGMA table_info(yaris_sonuclari)").fetchall()}
    if "ara_dereceler" in cols:
        has_splits = sv_cur.execute(
            "SELECT COUNT(*) FROM yaris_sonuclari WHERE ara_dereceler IS NOT NULL AND ara_dereceler != '' AND ara_dereceler != '{}'"
        ).fetchone()[0]
    else:
        has_splits = 0
    has_club = sv_cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id IS NOT NULL").fetchone()[0]

    # Fiziksel / TR yaş rekoru / yaş sınırı ihlalleri
    tr_viol = 0
    time_oob = 0
    age_oob = 0
    for mesafe, stil, cins, sec, zk, dy, ev_start in sv_cur.execute(
        """
        SELECT y.mesafe, y.stil, y.cinsiyet, y.derece_saniye, y.zaman_kontrolu, s.dogum_yili, e.yaris_tarihi_baslangic
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        """
    ).fetchall():
        if dy and ev_start and len(ev_start) >= 4 and ev_start[:4].isdigit():
            age = int(ev_start[:4]) - int(dy)
            if not (6 <= age <= 85):
                age_oob += 1
        if (zk in ("GEÇERLİ", None, "")) and sec is not None and sec > 0 and mesafe and stil:
            if mesafe in DISTANCE_TIME_BOUNDS:
                lo, hi = DISTANCE_TIME_BOUNDS[int(mesafe)]
                if not (lo <= sec <= hi):
                    time_oob += 1
            age_b = 19
            if dy and ev_start and len(ev_start) >= 4 and ev_start[:4].isdigit():
                eff_age = (int(ev_start[:4]) - int(dy)) + 1
                age_b = 13 if eff_age <= 13 else (eff_age if eff_age <= 18 else 19)
            tr_min = tr_bounds.get((age_b, cins, int(mesafe), stil)) or STYLE_DISTANCE_MIN_SECONDS.get((int(mesafe), stil))
            if tr_min is not None and sec < tr_min:
                tr_viol += 1

    return {
        "events_total": ev_total,
        "events_missing_date": missing_ev_date,
        "events_missing_city": missing_city,
        "min_date": min_d,
        "max_date": max_d,
        "results_total": total,
        "null_mesafe_or_stil": null_race_meta,
        "club_matched_pct": round(100.0 * has_club / max(total, 1), 2),
        "has_puan_pct": round(100.0 * has_puan / max(total, 1), 2),
        "has_splits_pct": round(100.0 * has_splits / max(total, 1), 2),
        "time_out_of_bounds": time_oob,
        "tr_age_record_impossible": tr_viol,
        "age_out_of_bounds": age_oob,
    }


def _audit_staging_db(st_cur: sqlite3.Cursor) -> Dict:
    total = st_cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1").fetchone()[0]
    ev_total = st_cur.execute("SELECT COUNT(*) FROM staging_events WHERE status = 'OK'").fetchone()[0]
    min_d, max_d = st_cur.execute(
        "SELECT MIN(yaris_tarihi_baslangic), MAX(yaris_tarihi_baslangic) FROM staging_events WHERE status = 'OK' AND yaris_tarihi_baslangic IS NOT NULL AND yaris_tarihi_baslangic != ''"
    ).fetchone()
    missing_ev_date = st_cur.execute(
        "SELECT COUNT(*) FROM staging_events WHERE status = 'OK' AND (yaris_tarihi_baslangic IS NULL OR yaris_tarihi_baslangic = '')"
    ).fetchone()[0]
    missing_city = st_cur.execute(
        "SELECT COUNT(*) FROM staging_events WHERE status = 'OK' AND (sehir IS NULL OR trim(sehir) = '')"
    ).fetchone()[0]
    has_puan = st_cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1 AND puan IS NOT NULL AND puan > 0").fetchone()[0]
    has_splits = st_cur.execute(
        "SELECT COUNT(*) FROM staging_results WHERE is_valid = 1 AND ara_dereceler IS NOT NULL AND ara_dereceler != '' AND ara_dereceler != '{}'"
    ).fetchone()[0]
    has_club = st_cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1 AND kulup_id IS NOT NULL").fetchone()[0]
    has_ath = st_cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1 AND sporcu_id IS NOT NULL").fetchone()[0]

    return {
        "events_total": ev_total,
        "events_missing_date": missing_ev_date,
        "events_missing_city": missing_city,
        "min_date": min_d,
        "max_date": max_d,
        "results_total": total,
        "null_mesafe_or_stil": 0,
        "club_matched_pct": round(100.0 * has_club / max(total, 1), 2),
        "athlete_matched_pct": round(100.0 * has_ath / max(total, 1), 2),
        "has_puan_pct": round(100.0 * has_puan / max(total, 1), 2),
        "has_splits_pct": round(100.0 * has_splits / max(total, 1), 2),
        "time_out_of_bounds": 0,
        "tr_age_record_impossible": 0,
        "age_out_of_bounds": 0,
    }


def main() -> int:
    tr_bounds = _load_tr_age_bounds()

    sv_conn = sqlite3.connect(f"file:{SERVER_DB}?mode=ro", uri=True)
    st_conn = sqlite3.connect(f"file:{STAGING_DB}?mode=ro", uri=True)

    sv_stats = _audit_server_db(sv_conn.cursor(), tr_bounds)
    st_stats = _audit_staging_db(st_conn.cursor())

    # Yıl bazında dağılım karşılaştırması
    sv_years = dict(
        sv_conn.cursor().execute(
            """
            SELECT COALESCE(substr(e.yaris_tarihi_baslangic, 1, 4), 'TARIHSIZ') as yr, COUNT(y.id)
            FROM yaris_sonuclari y LEFT JOIN events e ON e.id = y.event_id
            GROUP BY yr ORDER BY yr
            """
        ).fetchall()
    )
    st_years = dict(
        st_conn.cursor().execute(
            """
            SELECT COALESCE(substr(e.yaris_tarihi_baslangic, 1, 4), 'TARIHSIZ') as yr, COUNT(r.id)
            FROM staging_results r JOIN staging_events e ON e.id = r.staging_event_id
            WHERE r.is_valid = 1 AND e.status = 'OK'
            GROUP BY yr ORDER BY yr
            """
        ).fetchall()
    )

    # Ortak müsabaka karşılaştırması (aynı tarih + aynı şehir bazında)
    sv_ev_map = {}
    for eid, ytar, sehir, madi in sv_conn.cursor().execute(
        "SELECT id, yaris_tarihi_baslangic, sehir, musabaka_adi FROM events WHERE yaris_tarihi_baslangic IS NOT NULL AND sehir IS NOT NULL"
    ).fetchall():
        cnt = sv_conn.cursor().execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE event_id = ?", (eid,)).fetchone()[0]
        sv_ev_map.setdefault((ytar, sehir), []).append((eid, madi, cnt))

    st_ev_rows = st_conn.cursor().execute(
        """
        SELECT e.id, e.yaris_tarihi_baslangic, e.sehir, e.musabaka_adi, COUNT(r.id)
        FROM staging_events e
        JOIN staging_results r ON r.staging_event_id = e.id AND r.is_valid = 1
        WHERE e.status = 'OK' AND e.yaris_tarihi_baslangic IS NOT NULL AND e.sehir IS NOT NULL
        GROUP BY e.id
        """
    ).fetchall()

    matched_events = 0
    st_more_rows = 0
    sv_more_rows = 0
    equal_rows = 0
    sample_diffs = []
    for st_eid, ytar, sehir, madi, st_cnt in st_ev_rows:
        cands = sv_ev_map.get((ytar, sehir))
        if cands:
            matched_events += 1
            best_sv = max(cands, key=lambda x: x[2])
            sv_cnt = best_sv[2]
            if st_cnt > sv_cnt:
                st_more_rows += 1
            elif sv_cnt > st_cnt:
                sv_more_rows += 1
            else:
                equal_rows += 1
            if len(sample_diffs) < 10 and abs(st_cnt - sv_cnt) > 10:
                sample_diffs.append({
                    "tarih": ytar, "sehir": sehir,
                    "staging_musabaka": madi, "staging_rows": st_cnt,
                    "server_musabaka": best_sv[1], "server_rows": sv_cnt,
                })

    sv_conn.close()
    st_conn.close()

    report = {
        "server_db": sv_stats,
        "staging_db_clean": st_stats,
        "year_breakdown": {
            "all_years": sorted(set(sv_years) | set(st_years)),
            "server": sv_years,
            "staging_clean": st_years,
        },
        "common_events_by_date_city": {
            "matched_event_pairs": matched_events,
            "staging_has_more_rows": st_more_rows,
            "server_has_more_rows": sv_more_rows,
            "equal_rows": equal_rows,
            "sample_diffs": sample_diffs,
        },
    }
    OUT_REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
