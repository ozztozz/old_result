# -*- coding: utf-8 -*-
"""
enforce_staging_consistency.py
==============================
downloads/staging_results.db üzerindeki is_valid=1 kayıtlarda:
1. 'td.' / 'ykle.' / 'ykm.' sporcu adı öneklerini temizler,
2. Yarış içi Sıra–Derece tersliği ve MAD aykırı değerlerini karantinaya alır (is_valid=0),
3. Sunucu DB'deki doğrulanmış cinsiyetle çelişenleri karantinaya alır, ±1 yıl doğum yılı kaymalarını düzeltir,
4. FINA puanı sınır dışı (>1100) kayıtları işaretler.
"""

import json
import re
import sqlite3
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"
SERVER_DB = BASE_DIR / "database" / "yuzme_veritabani_server.db"


def _add_reject(cur: sqlite3.Cursor, row_id: int, reason: str) -> None:
    raw = cur.execute("SELECT reject_reasons FROM staging_results WHERE id = ?", (row_id,)).fetchone()[0]
    rejs = json.loads(raw) if raw else []
    if reason not in rejs:
        rejs.append(reason)
    cur.execute(
        "UPDATE staging_results SET is_valid = 0, reject_reasons = ? WHERE id = ?",
        (json.dumps(rejs, ensure_ascii=False), row_id),
    )


def main() -> int:
    sv_conn = sqlite3.connect(f"file:{SERVER_DB}?mode=ro", uri=True)
    sv_athletes: Dict[int, Tuple[Any, Any]] = {
        sid: (dy, cins)
        for sid, dy, cins in sv_conn.execute("SELECT id, dogum_yili, cinsiyet FROM sporcular").fetchall()
    }
    sv_conn.close()

    conn = sqlite3.connect(str(STAGING_DB))
    cur = conn.cursor()

    # 1. 'td.' / 'ykle.' / 'ykm.' önek temizliği
    td_rows = cur.execute(
        "SELECT id, sporcu_adi FROM staging_results WHERE sporcu_adi LIKE 'td.%' OR sporcu_adi LIKE 'TD.%' OR sporcu_adi LIKE 'ykle.%' OR sporcu_adi LIKE 'ykm.%'"
    ).fetchall()
    for rid, sname in td_rows:
        cleaned = re.sub(r"^(?:td|ykle|ykm)\.?\s+", "", sname or "", flags=re.I).strip()
        cur.execute("UPDATE staging_results SET sporcu_adi = ? WHERE id = ?", (cleaned, rid))

    # 2. Geçerli kayıtları yarış bazında yükle
    race_groups: Dict[Tuple, List[Tuple]] = defaultdict(list)
    rows = cur.execute(
        """
        SELECT id, staging_event_id, yaris_no, mesafe, stil, cinsiyet,
               sira, derece_saniye, sporcu_id, dogum_yili, puan
        FROM staging_results
        WHERE is_valid = 1
        ORDER BY id ASC
        """
    ).fetchall()

    for r in rows:
        race_groups[(r[1], r[2], r[3], r[4], r[5])].append(r)

    quarantined_outlier = 0
    quarantined_inv = 0
    quarantined_gender = 0
    fixed_birth_year = 0
    quarantined_fina = 0

    for key, rlist in race_groups.items():
        times = [float(r[7]) for r in rlist if r[7] is not None and r[7] > 0]
        med = statistics.median(times) if len(times) >= 6 else None

        # 2a. İstatistiksel aykırı değerler (MAD / medyan sapması)
        bad_ids = set()
        if med is not None:
            for r in rlist:
                sec = r[7]
                if sec is not None and sec > 0:
                    if (sec > med * 3.0 and (sec - med) > 30.0) or (sec < med * 0.35 and (med - sec) > 15.0):
                        _add_reject(cur, r[0], "RACE_TIME_OUTLIER")
                        bad_ids.add(r[0])
                        quarantined_outlier += 1

        # 2b. Sıra–Derece tersliği (monoton sıra blokları içinde)
        sub_block: List[Tuple[int, float, int]] = []
        blocks: List[List[Tuple[int, float, int]]] = []
        prev_rk = 0
        for r in rlist:
            if r[0] in bad_ids:
                continue
            sira_str, sec = r[6], r[7]
            if sira_str and sira_str.isdigit() and sec is not None and sec > 0:
                rk = int(sira_str)
                if rk < prev_rk and sub_block:
                    blocks.append(sub_block)
                    sub_block = []
                sub_block.append((rk, float(sec), r[0]))
                prev_rk = rk
        if sub_block:
            blocks.append(sub_block)

        for blk in blocks:
            blk_med = statistics.median([x[1] for x in blk]) if len(blk) >= 3 else med
            for a, b in zip(blk, blk[1:]):
                rk1, sec1, id1 = a
                rk2, sec2, id2 = b
                if rk1 < rk2 and sec1 > sec2 + 0.02:
                    # Hangisi blok medyanından daha çok sapıyorsa onu karantinaya al
                    if blk_med is not None:
                        target_id = id1 if abs(sec1 - blk_med) >= abs(sec2 - blk_med) else id2
                    else:
                        target_id = id1
                    if target_id not in bad_ids:
                        _add_reject(cur, target_id, "RANK_TIME_INVERSION")
                        bad_ids.add(target_id)
                        quarantined_inv += 1

        # 3 & 4. Sporcu DB cinsiyet & doğum yılı + FINA puanı kontrolü
        for r in rlist:
            rid, _, _, _, _, cins, _, _, sid, dy, puan = r
            if rid in bad_ids:
                continue

            if puan is not None and puan > 1100:
                _add_reject(cur, rid, "FINA_OUT_OF_BOUNDS")
                bad_ids.add(rid)
                quarantined_fina += 1
                continue

            if sid is not None and sid in sv_athletes:
                sv_dy, sv_cins = sv_athletes[sid]
                if sv_cins in ("Erkek", "Kadın", "ERKEK", "KADIN") and cins in ("Erkek", "Kadın"):
                    sv_norm = "Erkek" if sv_cins.upper() == "ERKEK" else "Kadın"
                    if cins != sv_norm:
                        _add_reject(cur, rid, "GENDER_DB_CONFLICT")
                        bad_ids.add(rid)
                        quarantined_gender += 1
                        continue
                if sv_dy is not None and dy is not None and 1 <= abs(int(dy) - int(sv_dy)) <= 2:
                    cur.execute("UPDATE staging_results SET dogum_yili = ? WHERE id = ?", (int(sv_dy), rid))
                    fixed_birth_year += 1

    conn.commit()
    final_valid = cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1").fetchone()[0]
    conn.close()

    print(
        json.dumps(
            {
                "td_prefix_cleaned": len(td_rows),
                "quarantined_outlier": quarantined_outlier,
                "quarantined_rank_inversion": quarantined_inv,
                "quarantined_gender_conflict": quarantined_gender,
                "quarantined_fina": quarantined_fina,
                "fixed_birth_year_from_db": fixed_birth_year,
                "final_valid_results": final_valid,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
