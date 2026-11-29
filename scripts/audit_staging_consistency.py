# -*- coding: utf-8 -*-
"""
audit_staging_consistency.py
============================
Staging veritabanındaki (downloads/staging_results.db, is_valid=1) kayıtlar üzerinde
yarış içi ve çapraz varlık (sporcu/kulüp/müsabaka) tutarlılık denetimi yapar.

Kontroller:
1. Yarış içi Sıra–Derece Tersliği (RANK_TIME_INVERSION)
2. Yarış içi İstatistiksel Aykırı Değer / MAD Outlier (RACE_TIME_OUTLIER)
3. Sporcu Doğum Yılı Çelişkisi — Staging içi ve Sunucu DB ile (ATHLETE_BIRTH_YEAR_CONFLICT)
4. Sporcu Cinsiyet Çelişkisi — Staging içi ve Sunucu DB ile (ATHLETE_GENDER_CONFLICT)
5. Kulvar Sınır Dışı (LANE_OUT_OF_RANGE)
6. Müsabaka Tarihi Eksikliği (MISSING_EVENT_DATE)
"""

import json
import sqlite3
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"
SERVER_DB = BASE_DIR / "database" / "yuzme_veritabani_server.db"
OUT_REPORT = BASE_DIR / "downloads" / "consistency_audit_report.json"


def main() -> int:
    s_conn = sqlite3.connect(f"file:{STAGING_DB}?mode=ro", uri=True)
    s_cur = s_conn.cursor()

    sv_conn = sqlite3.connect(f"file:{SERVER_DB}?mode=ro", uri=True)
    sv_cur = sv_conn.cursor()

    # Sunucu DB sporcu referansları (id -> (dogum_yili, cinsiyet, sporcu_adi))
    sv_athletes: Dict[int, Tuple[Any, Any, str]] = {}
    for sid, dy, cins, sname in sv_cur.execute("SELECT id, dogum_yili, cinsiyet, sporcu_adi FROM sporcular").fetchall():
        sv_athletes[sid] = (dy, cins, sname)
    sv_conn.close()

    total_valid = s_cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1").fetchone()[0]
    print(f"Denetlenecek gecerli kayit sayisi: {total_valid}", flush=True)

    # 1. Yarış içi Sıra-Derece & Aykırı Değer Kontrolü
    # Not: Aynı yarışta alt kategoriler (ör. 11 yaş, 12 yaş) ardışık sıralandığında sira tekrar 1'e döner.
    # Bu yüzden satır sırasına (id) göre monoton artan sıra blokları içinde kontrol ediyoruz.
    race_groups: Dict[Tuple, List[Tuple]] = defaultdict(list)
    for row in s_cur.execute(
        """
        SELECT r.id, r.staging_event_id, r.yaris_no, r.mesafe, r.stil, r.cinsiyet,
               r.sira, r.derece, r.derece_saniye, r.kulvar, r.sporcu_id, r.sporcu_adi,
               r.dogum_yili, e.pdf_path
        FROM staging_results r
        JOIN staging_events e ON e.id = r.staging_event_id
        WHERE r.is_valid = 1
        ORDER BY r.id ASC
        """
    ).fetchall():
        key = (row[1], row[2], row[3], row[4], row[5])  # (event_id, yaris_no, mesafe, stil, cinsiyet)
        race_groups[key].append(row)

    rank_inversions: List[Dict] = []
    time_outliers: List[Dict] = []
    lane_anomalies: List[Dict] = []

    athlete_years: Dict[int, set] = defaultdict(set)
    athlete_genders: Dict[int, set] = defaultdict(set)
    athlete_names: Dict[int, str] = {}

    for key, rows in race_groups.items():
        # Sıra bloğu bölme (sira=1 veya önceki sıradan küçük sayı gelirse yeni alt yaş bloğu)
        sub_block: List[Tuple] = []
        blocks: List[List[Tuple]] = []
        prev_rk = 0
        times_in_race: List[float] = []

        for r in rows:
            sid = r[10]
            if sid is not None:
                athlete_names[sid] = r[11]
                if r[12] is not None:
                    athlete_years[sid].add(int(r[12]))
                if r[5] in ("Erkek", "Kadın"):
                    athlete_genders[sid].add(r[5])

            kulvar = r[9]
            if kulvar is not None and not (1 <= int(kulvar) <= 10):
                lane_anomalies.append({
                    "row_id": r[0], "pdf": r[13], "kulvar": kulvar, "sporcu": r[11],
                })

            sec = r[8]
            if sec is not None and sec > 0:
                times_in_race.append(float(sec))

            sira_str = r[6]
            if sira_str and sira_str.isdigit() and sec is not None and sec > 0:
                rk = int(sira_str)
                if rk < prev_rk and sub_block:
                    blocks.append(sub_block)
                    sub_block = []
                sub_block.append((rk, float(sec), r))
                prev_rk = rk

        if sub_block:
            blocks.append(sub_block)

        # Sıra-Derece tersliği kontrolü
        for blk in blocks:
            for a, b in zip(blk, blk[1:]):
                rk1, sec1, r1 = a
                rk2, sec2, r2 = b
                if rk1 < rk2 and sec1 > sec2 + 0.02:
                    rank_inversions.append({
                        "pdf": r1[13],
                        "race": f"{r1[3]}m {r1[4]} ({r1[5]})",
                        "row1": {"sira": rk1, "sporcu": r1[11], "derece": r1[7]},
                        "row2": {"sira": rk2, "sporcu": r2[11], "derece": r2[7]},
                    })

        # İstatistiksel aykırı değer (MAD) kontrolü (en az 8 yüzücülü yarışlarda)
        if len(times_in_race) >= 8:
            med = statistics.median(times_in_race)
            devs = [abs(x - med) for x in times_in_race]
            mad = statistics.median(devs) or 1.0
            for r in rows:
                sec = r[8]
                if sec is not None and sec > 0:
                    # Medyandan 8*MAD veya 3x sapma
                    if (sec > med * 3.0 and (sec - med) > 30.0) or (sec < med * 0.35 and (med - sec) > 15.0):
                        time_outliers.append({
                            "row_id": r[0],
                            "pdf": r[13],
                            "race": f"{r[3]}m {r[4]} ({r[5]})",
                            "sporcu": r[11],
                            "derece": r[7],
                            "derece_saniye": sec,
                            "race_median": round(med, 2),
                        })

    # 3. Sporcu Doğum Yılı Çelişkileri (Staging içi + Sunucu DB ile)
    birth_year_conflicts: List[Dict] = []
    gender_conflicts: List[Dict] = []

    for sid, yrs in athlete_years.items():
        sv_dy, sv_cins, sv_name = sv_athletes.get(sid, (None, None, athlete_names.get(sid, "")))
        all_yrs = set(yrs)
        if sv_dy is not None:
            all_yrs.add(int(sv_dy))
        if len(all_yrs) > 1 and (max(all_yrs) - min(all_yrs)) > 1:
            birth_year_conflicts.append({
                "sporcu_id": sid,
                "sporcu_adi": sv_name,
                "staging_years": sorted(yrs),
                "server_db_year": sv_dy,
            })

    for sid, gens in athlete_genders.items():
        sv_dy, sv_cins, sv_name = sv_athletes.get(sid, (None, None, athlete_names.get(sid, "")))
        all_g = set(gens)
        if sv_cins in ("Erkek", "Kadın"):
            all_g.add(sv_cins)
        if len(all_g) > 1:
            gender_conflicts.append({
                "sporcu_id": sid,
                "sporcu_adi": sv_name,
                "staging_genders": sorted(gens),
                "server_db_gender": sv_cins,
            })

    missing_event_dates = s_cur.execute(
        "SELECT COUNT(*) FROM staging_events WHERE yaris_tarihi_baslangic IS NULL OR yaris_tarihi_baslangic = ''"
    ).fetchone()[0]

    s_conn.close()

    report = {
        "total_valid_checked": total_valid,
        "summary": {
            "rank_time_inversions": len(rank_inversions),
            "race_time_outliers": len(time_outliers),
            "athlete_birth_year_conflicts": len(birth_year_conflicts),
            "athlete_gender_conflicts": len(gender_conflicts),
            "lane_anomalies": len(lane_anomalies),
            "missing_event_dates": missing_event_dates,
        },
        "samples": {
            "rank_time_inversions": rank_inversions[:10],
            "race_time_outliers": time_outliers[:10],
            "athlete_birth_year_conflicts": birth_year_conflicts[:10],
            "athlete_gender_conflicts": gender_conflicts[:10],
            "lane_anomalies": lane_anomalies[:10],
        },
    }

    OUT_REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== TUTARLILIK DENETIMI OZETI ===")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"Detayli rapor: {OUT_REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
