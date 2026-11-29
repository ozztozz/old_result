# -*- coding: utf-8 -*-
"""
audit_advanced_consistency.py
=============================
downloads/staging_results.db (is_valid=1) üzerinde 3 ileri tutarlılık kontrolü:
1. Türkiye Yaş Rekorları Tablosu (turkiye_rekorlari.json) Bazlı Fiziksel Alt Sınır (TR_AGE_RECORD_IMPOSSIBLE)
2. Aynı Müsabaka İçinde Sporcunun Çift Kulüp Kontrolü (SAME_EVENT_DUAL_CLUB)
3. FINA Puanı – Derece Tutarlılığı (FINA_POINTS_MISMATCH)
"""

import json
import re
import sqlite3
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import STYLE_DISTANCE_MIN_SECONDS

STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"
RECORDS_JSON = BASE_DIR / "yuzme_projesi" / "sonuclar" / "turkiye_rekorlari.json"
OUT_REPORT = BASE_DIR / "downloads" / "advanced_consistency_report.json"


def _parse_rec_sec(val: str) -> Optional[float]:
    s = val.strip().replace(",", ".")
    m = re.match(r"^(?:(\d{1,2}):)?(\d{2})\.(\d{2})$", s)
    if not m:
        return None
    mins = int(m.group(1)) if m.group(1) else 0
    return round(mins * 60.0 + int(m.group(2)) + int(m.group(3)) / 100.0, 2)


def _load_tr_age_bounds() -> Dict[Tuple[int, str, int, str], float]:
    """
    (age_bucket, cinsiyet, mesafe, stil) -> en hızlı Türkiye rekoru (25m/50m min) * 0.97.
    age_bucket: 13 (13 ve altı), 14, 15, 16, 17, 18, 19 (19+ Açık Yaş).
    """
    raw = json.loads(RECORDS_JSON.read_text(encoding="utf-8"))
    best: Dict[Tuple[int, str, int, str], float] = {}
    for item in raw:
        mesafe_str = str(item.get("mesafe") or "")
        if "x" in mesafe_str.lower():
            continue
        m_d = re.match(r"^(\d+)m$", mesafe_str.strip(), re.I)
        if not m_d:
            continue
        mesafe = int(m_d.group(1))
        stil = item.get("stil")
        cins = item.get("cinsiyet")
        yas_raw = str(item.get("yas") or "")
        age_b = 19 if yas_raw.startswith("19") else (int(yas_raw) if yas_raw.isdigit() else 19)
        sec = _parse_rec_sec(str(item.get("derece") or ""))
        if sec is None or not stil or cins not in ("Erkek", "Kadın"):
            continue
        k = (age_b, cins, mesafe, stil)
        if k not in best or sec < best[k]:
            best[k] = sec

    return {k: round(v * 0.97, 2) for k, v in best.items()}


def main() -> int:
    tr_bounds = _load_tr_age_bounds()
    conn = sqlite3.connect(str(STAGING_DB))
    cur = conn.cursor()

    rows = cur.execute(
        """
        SELECT r.id, r.staging_event_id, r.mesafe, r.stil, r.cinsiyet,
               r.derece, r.derece_saniye, r.puan, r.sporcu_id, r.sporcu_adi,
               r.kulup_id, r.kulup_adi, r.zaman_kontrolu, r.dogum_yili,
               e.yaris_tarihi_baslangic, e.pdf_path
        FROM staging_results r
        JOIN staging_events e ON e.id = r.staging_event_id
        WHERE r.is_valid = 1
        """
    ).fetchall()
    print(f"Denetlenen gecerli kayit: {len(rows)}", flush=True)

    tr_violations: List[Dict] = []
    event_athlete_clubs: Dict[Tuple[int, int], set] = defaultdict(set)
    event_athlete_meta: Dict[Tuple[int, int], Tuple[str, str]] = {}
    fina_groups: Dict[Tuple[int, str, str], List[Tuple]] = defaultdict(list)

    for rid, eid, mesafe, stil, cins, derece, sec, puan, sid, sname, kid, kname, zk, dy, ev_start, pdf in rows:
        # 1. Türkiye Yaş Rekorları Tablosu Alt Sınırı
        if zk == "GEÇERLİ" and sec is not None and mesafe and stil:
            # Yaş hesabı (takvim/spor yaşı ±1 toleransı için age+1 kovasına bakılır)
            age_b = 19
            calc_age = None
            if dy and ev_start and len(ev_start) >= 4 and ev_start[:4].isdigit():
                calc_age = int(ev_start[:4]) - int(dy)
                eff_age = calc_age + 1  # ±1 yıl spor yaşı payı
                if eff_age <= 13:
                    age_b = 13
                elif eff_age <= 18:
                    age_b = eff_age
                else:
                    age_b = 19

            tr_min = tr_bounds.get((age_b, cins, int(mesafe), stil))
            if tr_min is None:
                tr_min = STYLE_DISTANCE_MIN_SECONDS.get((int(mesafe), stil))

            if tr_min is not None and sec < tr_min:
                tr_violations.append({
                    "row_id": rid,
                    "pdf": pdf,
                    "race": f"{mesafe}m {stil} ({cins})",
                    "age": calc_age,
                    "age_bucket": age_b,
                    "sporcu": sname,
                    "derece": derece,
                    "derece_saniye": sec,
                    "tr_record_min": tr_min,
                })

        # 2. Aynı müsabaka içinde sporcunun çift kulüp kontrolü
        if sid is not None and kname and kname.strip():
            c_ident = str(kid) if kid is not None else kname.strip().lower()
            event_athlete_clubs[(eid, sid)].add((c_ident, kname))
            event_athlete_meta[(eid, sid)] = (sname, pdf)

        # 3. FINA puanı grubu
        if zk == "GEÇERLİ" and sec and sec > 0 and puan and puan > 0 and mesafe and stil and cins in ("Erkek", "Kadın"):
            fina_groups[(int(mesafe), stil, cins)].append((rid, float(sec), int(puan), sname, derece, pdf))

    dual_club_conflicts: List[Dict] = []
    for (eid, sid), cset in event_athlete_clubs.items():
        distinct_ids = {c[0] for c in cset}
        if len(distinct_ids) > 1:
            sname, pdf = event_athlete_meta[(eid, sid)]
            dual_club_conflicts.append({
                "staging_event_id": eid,
                "sporcu_id": sid,
                "sporcu": sname,
                "pdf": pdf,
                "clubs": sorted({c[1] for c in cset}),
            })

    fina_mismatches: List[Dict] = []
    for (mesafe, stil, cins), items in fina_groups.items():
        if len(items) < 20:
            continue
        bases = [sec * ((puan / 1000.0) ** (1.0 / 3.0)) for _, sec, puan, _, _, _ in items]
        med_base = statistics.median(bases)
        for rid, sec, puan, sname, derece, pdf in items:
            expected_puan = 1000.0 * ((med_base / sec) ** 3.0)
            if abs(puan - expected_puan) > 150 and abs(puan - expected_puan) / max(expected_puan, 1.0) > 0.30:
                fina_mismatches.append({
                    "row_id": rid,
                    "pdf": pdf,
                    "race": f"{mesafe}m {stil} ({cins})",
                    "sporcu": sname,
                    "derece": derece,
                    "puan": puan,
                    "expected_puan": round(expected_puan),
                })

    conn.close()

    report = {
        "total_valid_checked": len(rows),
        "summary": {
            "tr_age_record_impossible": len(tr_violations),
            "same_event_dual_club": len(dual_club_conflicts),
            "fina_points_mismatch": len(fina_mismatches),
        },
        "samples": {
            "tr_age_record_impossible": tr_violations[:15],
            "same_event_dual_club": dual_club_conflicts[:15],
            "fina_points_mismatch": fina_mismatches[:15],
        },
    }
    OUT_REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== TURKIYE YAS REKORLARI ILE DENETIM OZETI ===")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print("Ornek tr_age_record_impossible:", json.dumps(tr_violations[:5], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
