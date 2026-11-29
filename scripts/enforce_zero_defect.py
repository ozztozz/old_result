# -*- coding: utf-8 -*-
"""
enforce_zero_defect.py
======================
staging_results.db (is_valid=1) üzerinde sıfır-hata kapısı:
1. Çapraz PDF kopya müsabaka tespiti (DUPLICATE_PDF_EVENT)
2. Çok turlu Yarış İçi Sıra–Derece Tersliği & Aykırı Değer temizliği (0 kalana kadar)
3. Türkiye Yaş Rekorları ihlallerinin (tr_age_record_impossible) karantinası (0 kalana kadar)
4. Cinsiyet DB çelişkilerinin karantinası (0 kalana kadar)
5. Ağır FINA puanı-derece uyumsuzluklarının (>%40 ve >200 puan) karantinası
"""

import json
import sqlite3
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.audit_advanced_consistency import _load_tr_age_bounds
from yuzme_projesi.sonuclar.ml_parser.db_validator import STYLE_DISTANCE_MIN_SECONDS

STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"
SERVER_DB = BASE_DIR / "database" / "yuzme_veritabani_server.db"


def _mark_invalid(cur: sqlite3.Cursor, ids: Set[int], reason: str) -> int:
    if not ids:
        return 0
    id_list = list(ids)
    # Chunked fetch & update
    updates = []
    for i in range(0, len(id_list), 500):
        chunk = id_list[i : i + 500]
        ph = ",".join("?" * len(chunk))
        for rid, raw_rej in cur.execute(
            f"SELECT id, reject_reasons FROM staging_results WHERE id IN ({ph})", chunk
        ).fetchall():
            rejs = json.loads(raw_rej) if raw_rej else []
            if reason not in rejs:
                rejs.append(reason)
            updates.append((json.dumps(rejs, ensure_ascii=False), rid))
    cur.executemany("UPDATE staging_results SET is_valid = 0, reject_reasons = ? WHERE id = ?", updates)
    return len(updates)


def main() -> int:
    tr_bounds = _load_tr_age_bounds()

    sv_conn = sqlite3.connect(f"file:{SERVER_DB}?mode=ro", uri=True)
    sv_athletes: Dict[int, Tuple[Any, Any]] = {
        sid: (dy, cins)
        for sid, dy, cins in sv_conn.execute("SELECT id, dogum_yili, cinsiyet FROM sporcular").fetchall()
    }
    sv_conn.close()

    conn = sqlite3.connect(str(STAGING_DB))
    cur = conn.cursor()

    # 1. Çapraz PDF Kopya Müsabaka Tespiti (aynı tarih + aynı şehir + aynı ilk 8 satır parmak izi)
    events = cur.execute(
        """
        SELECT id, pdf_path, yaris_tarihi_baslangic, COALESCE(sehir, ''), total_results
        FROM staging_events
        WHERE status = 'OK' AND total_results > 0
        ORDER BY total_results DESC, id ASC
        """
    ).fetchall()

    seen_fp: Dict[Tuple, int] = {}
    dup_event_ids: List[int] = []
    for eid, pdf_path, ytar, sehir, tot in events:
        if not ytar:
            continue
        first_rows = tuple(
            cur.execute(
                "SELECT sporcu_adi, derece FROM staging_results WHERE staging_event_id = ? AND is_valid = 1 ORDER BY id ASC LIMIT 8",
                (eid,),
            ).fetchall()
        )
        if len(first_rows) < 5:
            continue
        fp = (ytar, sehir, first_rows)
        if fp in seen_fp:
            dup_event_ids.append(eid)
        else:
            seen_fp[fp] = eid

    dup_event_rows = 0
    if dup_event_ids:
        for i in range(0, len(dup_event_ids), 200):
            chunk = dup_event_ids[i : i + 200]
            ph = ",".join("?" * len(chunk))
            cur.execute(f"UPDATE staging_events SET status = 'DUPLICATE_PDF' WHERE id IN ({ph})", chunk)
            rids = {
                r[0]
                for r in cur.execute(
                    f"SELECT id FROM staging_results WHERE staging_event_id IN ({ph}) AND is_valid = 1", chunk
                ).fetchall()
            }
            dup_event_rows += _mark_invalid(cur, rids, "DUPLICATE_PDF_EVENT")
    conn.commit()

    # 2. Çok Turlu Sıra–Derece Tersliği & Aykırı Değer Temizliği (0 kalana kadar)
    total_inv_q = 0
    total_out_q = 0
    for _pass in range(6):
        rows = cur.execute(
            """
            SELECT id, staging_event_id, yaris_no, mesafe, stil, cinsiyet, sira, derece_saniye
            FROM staging_results
            WHERE is_valid = 1
            ORDER BY id ASC
            """
        ).fetchall()
        race_groups: Dict[Tuple, List[Tuple]] = defaultdict(list)
        for r in rows:
            race_groups[(r[1], r[2], r[3], r[4], r[5])].append(r)

        out_ids: Set[int] = set()
        inv_ids: Set[int] = set()

        for key, rlist in race_groups.items():
            times = [float(r[7]) for r in rlist if r[7] is not None and r[7] > 0]
            med = statistics.median(times) if len(times) >= 8 else None
            if med is not None:
                for r in rlist:
                    sec = r[7]
                    if sec is not None and sec > 0:
                        if (sec > med * 3.0 and (sec - med) > 30.0) or (sec < med * 0.35 and (med - sec) > 15.0):
                            out_ids.add(r[0])

            sub_block: List[Tuple[int, float, int]] = []
            blocks: List[List[Tuple[int, float, int]]] = []
            prev_rk = 0
            for r in rlist:
                if r[0] in out_ids:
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
                        if blk_med is not None:
                            target = id1 if abs(sec1 - blk_med) >= abs(sec2 - blk_med) else id2
                        else:
                            target = id1
                        inv_ids.add(target)

        q1 = _mark_invalid(cur, out_ids, "RACE_TIME_OUTLIER")
        q2 = _mark_invalid(cur, inv_ids, "RANK_TIME_INVERSION")
        conn.commit()
        total_out_q += q1
        total_inv_q += q2
        if q1 == 0 and q2 == 0:
            break

    # 3. Türkiye Yaş Rekorları & Cinsiyet DB Çelişkisi & Ağır FINA Uyumsuzluğu
    rows_check = cur.execute(
        """
        SELECT r.id, r.mesafe, r.stil, r.cinsiyet, r.derece_saniye, r.puan,
               r.sporcu_id, r.dogum_yili, r.zaman_kontrolu, e.yaris_tarihi_baslangic
        FROM staging_results r
        JOIN staging_events e ON e.id = r.staging_event_id
        WHERE r.is_valid = 1
        """
    ).fetchall()

    tr_ids: Set[int] = set()
    gen_ids: Set[int] = set()
    fina_groups: Dict[Tuple[int, str, str], List[Tuple[int, float, int]]] = defaultdict(list)

    for rid, mesafe, stil, cins, sec, puan, sid, dy, zk, ev_start in rows_check:
        if zk == "GEÇERLİ" and sec is not None and mesafe and stil:
            age_b = 19
            if dy and ev_start and len(ev_start) >= 4 and ev_start[:4].isdigit():
                eff_age = (int(ev_start[:4]) - int(dy)) + 1
                age_b = 13 if eff_age <= 13 else (eff_age if eff_age <= 18 else 19)
            tr_min = tr_bounds.get((age_b, cins, int(mesafe), stil)) or STYLE_DISTANCE_MIN_SECONDS.get((int(mesafe), stil))
            if tr_min is not None and sec < tr_min:
                tr_ids.add(rid)

            if puan and puan > 0 and cins in ("Erkek", "Kadın"):
                fina_groups[(int(mesafe), stil, cins)].append((rid, float(sec), int(puan)))

        if sid is not None and sid in sv_athletes:
            _, sv_cins = sv_athletes[sid]
            if sv_cins in ("Erkek", "Kadın", "ERKEK", "KADIN") and cins in ("Erkek", "Kadın"):
                sv_norm = "Erkek" if sv_cins.upper() == "ERKEK" else "Kadın"
                if cins != sv_norm:
                    gen_ids.add(rid)

    fina_bad_ids: Set[int] = set()
    for _, items in fina_groups.items():
        if len(items) < 20:
            continue
        med_base = statistics.median([sec * ((puan / 1000.0) ** (1.0 / 3.0)) for _, sec, puan in items])
        for rid, sec, puan in items:
            exp = 1000.0 * ((med_base / sec) ** 3.0)
            if abs(puan - exp) > 200 and abs(puan - exp) / max(exp, 1.0) > 0.40:
                fina_bad_ids.add(rid)

    q_tr = _mark_invalid(cur, tr_ids, "TR_AGE_RECORD_IMPOSSIBLE")
    q_gen = _mark_invalid(cur, gen_ids, "GENDER_DB_CONFLICT")
    q_fina = _mark_invalid(cur, fina_bad_ids, "FINA_MISMATCH_SEVERE")
    conn.commit()

    final_valid = cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1").fetchone()[0]
    conn.close()

    print(
        json.dumps(
            {
                "duplicate_pdf_events": len(dup_event_ids),
                "duplicate_pdf_rows_removed": dup_event_rows,
                "quarantined_outliers": total_out_q,
                "quarantined_rank_inversions": total_inv_q,
                "quarantined_tr_age_impossible": q_tr,
                "quarantined_gender_conflict": q_gen,
                "quarantined_fina_severe": q_fina,
                "final_zero_defect_valid_results": final_valid,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
