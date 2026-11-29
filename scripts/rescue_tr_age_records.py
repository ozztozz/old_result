# -*- coding: utf-8 -*-
"""
rescue_tr_age_records.py
========================
advanced_consistency_report.json içindeki tr_age_record_impossible (543) kayıtları
ham_satir üzerinden inceler:
1. Kulüp adına bitişik yazılmış gerçek bitiş derecesini ('Kulübü1:52.78  132  55.04') kurtarır.
2. 'OKUL SPORLARI GENÇLER 14 - 17: 24.91' gibi baraj başlıklarını karantinaya alır.
3. Kurtarılamayan ve Türkiye Yaş Rekorları sınırını ihlal edenleri karantinaya alır.
"""

import json
import re
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.audit_advanced_consistency import _load_tr_age_bounds
from yuzme_projesi.sonuclar.ml_parser.db_validator import STYLE_DISTANCE_MIN_SECONDS
from yuzme_projesi.sonuclar.ml_parser.field_parser import normalize_time_str, time_to_seconds

STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"

RE_GLUED_TIME = re.compile(r"([A-Za-zçğıöşüÇĞİÖŞÜ\.\)])((?:\d{1,2}:)?\d{2}[.,]\d{2})(?:\s+(\d{1,4}))?")
RE_BARAJ_LINE = re.compile(r"okul\s+sporlar[ıi]\s+gen[çc]ler\s+\d", re.I)


def main() -> int:
    tr_bounds = _load_tr_age_bounds()
    conn = sqlite3.connect(str(STAGING_DB))
    cur = conn.cursor()

    rows = cur.execute(
        """
        SELECT r.id, r.mesafe, r.stil, r.cinsiyet, r.derece_saniye, r.dogum_yili,
               r.kulup_adi, r.ham_satir, r.reject_reasons, e.yaris_tarihi_baslangic
        FROM staging_results r
        JOIN staging_events e ON e.id = r.staging_event_id
        WHERE r.is_valid = 1 AND r.zaman_kontrolu = 'GEÇERLİ' AND r.derece_saniye IS NOT NULL
        """
    ).fetchall()

    rescued = 0
    quarantined_baraj = 0
    quarantined_tr = 0

    for rid, mesafe, stil, cins, sec, dy, kulup, ham, rej_raw, ev_start in rows:
        if not mesafe or not stil:
            continue

        age_b = 19
        if dy and ev_start and len(ev_start) >= 4 and ev_start[:4].isdigit():
            calc_age = int(ev_start[:4]) - int(dy)
            eff_age = calc_age + 1
            age_b = 13 if eff_age <= 13 else (eff_age if eff_age <= 18 else 19)

        tr_min = tr_bounds.get((age_b, cins, int(mesafe), stil))
        if tr_min is None:
            tr_min = STYLE_DISTANCE_MIN_SECONDS.get((int(mesafe), stil))
        if tr_min is None or sec >= tr_min:
            continue

        # İhlal eden kayıt — kurtarma denemesi yap
        ham_s = ham or ""
        if RE_BARAJ_LINE.search(ham_s):
            rejs = json.loads(rej_raw) if rej_raw else []
            rejs.append("BARAJ_HEADER")
            cur.execute("UPDATE staging_results SET is_valid = 0, reject_reasons = ? WHERE id = ?", (json.dumps(rejs), rid))
            quarantined_baraj += 1
            continue

        m_glued = RE_GLUED_TIME.search(ham_s)
        if m_glued:
            new_derece = normalize_time_str(m_glued.group(2))
            new_sec = time_to_seconds(new_derece)
            new_puan = int(m_glued.group(3)) if (m_glued.group(3) and 1 <= int(m_glued.group(3)) <= 1200) else None
            if new_sec and new_sec >= tr_min:
                # Kulüp adından yapışık derece/puan kısmını temizle
                clean_club = re.sub(r"((?:\d{1,2}:)?\d{2}[.,]\d{2}).*$", "", kulup or "").strip()
                cur.execute(
                    "UPDATE staging_results SET derece = ?, derece_saniye = ?, puan = COALESCE(?, puan), kulup_adi = ? WHERE id = ?",
                    (new_derece, new_sec, new_puan, clean_club, rid),
                )
                rescued += 1
                continue

        # Kurtarılamadı -> karantinaya al
        rejs = json.loads(rej_raw) if rej_raw else []
        if "TR_AGE_RECORD_IMPOSSIBLE" not in rejs:
            rejs.append("TR_AGE_RECORD_IMPOSSIBLE")
        cur.execute("UPDATE staging_results SET is_valid = 0, reject_reasons = ? WHERE id = ?", (json.dumps(rejs), rid))
        quarantined_tr += 1

    conn.commit()
    final_valid = cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1").fetchone()[0]
    conn.close()

    print(
        json.dumps(
            {
                "rescued_glued_times": rescued,
                "quarantined_baraj_headers": quarantined_baraj,
                "quarantined_tr_age_impossible": quarantined_tr,
                "final_valid_results": final_valid,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
