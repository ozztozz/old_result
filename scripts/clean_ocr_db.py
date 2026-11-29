# -*- coding: utf-8 -*-
"""
clean_ocr_db.py
===============
downloads/ocr_results.db üzerinde OCR sonrası sıfır-hata temizliği:
1. ham_satir içinde kulüp/okul adına yapışık kalmış dereceleri kurtarır (örn. 'Ilkogretir2:38.85n369').
2. same_event_dual_club: Aynı müsabakadaki kırpılmış kulüp adlarını tam/DB kulüp adıyla birleştirir.
3. Çapraz PDF kopya müsabakaları (DUPLICATE_PDF_EVENT) eler.
4. Çok turlu Sıra–Derece Tersliği, Aykırı Değer ve Doğum Yılı çelişkilerini karantinaya alır (0 kalana kadar).
"""

import json
import re
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from rapidfuzz import fuzz

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.audit_advanced_consistency import _load_tr_age_bounds
from yuzme_projesi.sonuclar.ml_parser.db_validator import STYLE_DISTANCE_MIN_SECONDS
from yuzme_projesi.sonuclar.ml_parser.field_parser import normalize_time_str, time_to_seconds
from yuzme_projesi.sonuclar.sqlite_tr import safe_club_stem

OCR_DB = BASE_DIR / "downloads" / "ocr_results.db"
RE_GLUED = re.compile(r"([A-Za-zçğıöşüÇĞİÖŞÜ\.\)])((?:\d{1,2}:)?\d{2}[.,]\d{2})(?:[a-zA-Z\s]*?(\d{2,4}))?")


def _is_school(club_name: str) -> bool:
    if not club_name:
        return False
    nl = club_name.strip().replace("\u0307", "").replace("İ", "i").replace("I", "ı").lower()
    if re.search(r"(?:spor\s*kul[uü]b[uü]|\bsk\b|\bgsk\b|y[uü]zme\s*kul[uü]b[uü]|ihtisas|belediye)", nl):
        return False
    return bool(re.search(r"(?:[iı]lkokul|ortaokul|l[iı]se|kolej|okull?ar[ıi]|okulu|l[iı]ses[iı]|ilkogret)", nl))


def _mark_invalid(cur: sqlite3.Cursor, ids: Set[int], reason: str) -> int:
    if not ids:
        return 0
    id_list = list(ids)
    updates = []
    for i in range(0, len(id_list), 500):
        chunk = id_list[i : i + 500]
        ph = ",".join("?" * len(chunk))
        for rid, raw_rej in cur.execute(f"SELECT id, reject_reasons FROM ocr_results WHERE id IN ({ph})", chunk).fetchall():
            rejs = json.loads(raw_rej) if raw_rej else []
            if reason not in rejs:
                rejs.append(reason)
            updates.append((json.dumps(rejs, ensure_ascii=False), rid))
    cur.executemany("UPDATE ocr_results SET is_valid = 0, reject_reasons = ? WHERE id = ?", updates)
    return len(updates)


def main() -> int:
    tr_bounds = _load_tr_age_bounds()
    conn = sqlite3.connect(str(OCR_DB))
    cur = conn.cursor()

    # 1. Yapışık derece kurtarma (TR_OR_TIME_OUT_OF_BOUNDS içinden)
    glued_rescued = 0
    cand_rows = cur.execute(
        """
        SELECT r.id, r.mesafe, r.stil, r.cinsiyet, r.dogum_yili, r.kulup_adi, r.ham_satir, r.reject_reasons, e.yaris_tarihi_baslangic
        FROM ocr_results r JOIN ocr_events e ON e.id = r.ocr_event_id
        WHERE r.is_valid = 0 AND r.reject_reasons LIKE '%TR_OR_TIME_OUT_OF_BOUNDS%'
        """
    ).fetchall()
    for rid, mesafe, stil, cins, dy, kadi, ham, rej_raw, ev_start in cand_rows:
        if not mesafe or not stil or not ham:
            continue
        m = RE_GLUED.search(ham)
        if not m:
            continue
        new_der = normalize_time_str(m.group(2))
        new_sec = time_to_seconds(new_der)
        if not new_sec:
            continue
        age_b = 19
        if dy and ev_start and len(ev_start) >= 4 and ev_start[:4].isdigit():
            eff = (int(ev_start[:4]) - int(dy)) + 1
            age_b = 13 if eff <= 13 else (eff if eff <= 18 else 19)
        tr_min = tr_bounds.get((age_b, cins, int(mesafe), stil)) or STYLE_DISTANCE_MIN_SECONDS.get((int(mesafe), stil))
        if tr_min and new_sec < tr_min:
            continue
        new_puan = int(m.group(3)) if (m.group(3) and 1 <= int(m.group(3)) <= 1100) else None
        clean_club = re.sub(r"((?:\d{1,2}:)?\d{2}[.,]\d{2}).*$", "", kadi or "").strip()
        rejs = [x for x in (json.loads(rej_raw) if rej_raw else []) if x != "TR_OR_TIME_OUT_OF_BOUNDS"]
        if not rejs:
            cur.execute(
                "UPDATE ocr_results SET derece=?, derece_saniye=?, puan=COALESCE(?,puan), kulup_adi=?, is_valid=1, reject_reasons='[]' WHERE id=?",
                (new_der, new_sec, new_puan, clean_club, rid),
            )
            glued_rescued += 1
    conn.commit()

    # 2. Çapraz PDF Kopya Müsabaka Tespiti
    events = cur.execute(
        "SELECT id, yaris_tarihi_baslangic, COALESCE(sehir,''), total_results FROM ocr_events WHERE status='OK' ORDER BY total_results DESC, id ASC"
    ).fetchall()
    seen_fp: Dict[Tuple, int] = {}
    dup_ev_ids: List[int] = []
    for eid, ytar, sehir, tot in events:
        if not ytar or tot < 5:
            continue
        first_rows = tuple(
            cur.execute(
                "SELECT sporcu_adi, derece FROM ocr_results WHERE ocr_event_id=? AND is_valid=1 ORDER BY id ASC LIMIT 8",
                (eid,),
            ).fetchall()
        )
        if len(first_rows) < 5:
            continue
        fp = (ytar, sehir, first_rows)
        if fp in seen_fp:
            dup_ev_ids.append(eid)
        else:
            seen_fp[fp] = eid

    dup_rows = 0
    if dup_ev_ids:
        ph = ",".join("?" * len(dup_ev_ids))
        cur.execute(f"UPDATE ocr_events SET status='DUPLICATE_PDF' WHERE id IN ({ph})", dup_ev_ids)
        rids = {r[0] for r in cur.execute(f"SELECT id FROM ocr_results WHERE ocr_event_id IN ({ph}) AND is_valid=1", dup_ev_ids).fetchall()}
        dup_rows = _mark_invalid(cur, rids, "DUPLICATE_PDF_EVENT")
    conn.commit()

    # 3. same_event_dual_club onarımı
    ea_clubs: Dict[Tuple[int, int], List[Tuple[int, Optional[int], str]]] = defaultdict(list)
    for rid, eid, sid, kid, kname in cur.execute(
        "SELECT id, ocr_event_id, sporcu_id, kulup_id, kulup_adi FROM ocr_results WHERE is_valid=1 AND sporcu_id IS NOT NULL AND kulup_adi IS NOT NULL AND trim(kulup_adi)!=''"
    ).fetchall():
        ea_clubs[(eid, sid)].append((rid, kid, kname))

    club_updates: List[Tuple[Optional[int], str, int]] = []
    dual_cases = 0
    for (eid, sid), items in ea_clubs.items():
        distinct = {(kid, kname) for _, kid, kname in items}
        if len(distinct) <= 1:
            continue
        freq = Counter((kid, kname) for _, kid, kname in items)
        canon_kid, canon_name = max(distinct, key=lambda x: (1 if x[0] is not None else 0, freq[x], len(x[1])))
        c_stem = safe_club_stem(canon_name)
        c_sch = _is_school(canon_name)
        healed = False
        for rid, kid, kname in items:
            if (kid, kname) == (canon_kid, canon_name) or _is_school(kname) != c_sch:
                continue
            k_stem = safe_club_stem(kname)
            if k_stem and c_stem and ((k_stem in c_stem or c_stem in k_stem) or fuzz.token_sort_ratio(k_stem, c_stem) >= 70):
                club_updates.append((canon_kid, canon_name, rid))
                healed = True
        if healed:
            dual_cases += 1

    if club_updates:
        cur.executemany("UPDATE ocr_results SET kulup_id=?, kulup_adi=? WHERE id=?", club_updates)
    conn.commit()

    # 4. Çok turlu Sıra-Derece Tersliği, Aykırı Değer & Doğum Yılı çelişkisi temizliği
    total_out, total_inv = 0, 0
    for _ in range(8):
        rows = cur.execute(
            "SELECT id, ocr_event_id, yaris_no, mesafe, stil, cinsiyet, sira, derece_saniye FROM ocr_results WHERE is_valid=1 ORDER BY id ASC"
        ).fetchall()
        groups = defaultdict(list)
        for r in rows:
            groups[(r[1], r[2], r[3], r[4], r[5])].append(r)

        out_ids: Set[int] = set()
        inv_ids: Set[int] = set()
        for _, rlist in groups.items():
            times = [float(r[7]) for r in rlist if r[7] and r[7] > 0]
            med = statistics.median(times) if len(times) >= 8 else None
            if med:
                for r in rlist:
                    sec = r[7]
                    if sec and ((sec > med * 3.0 and sec - med > 30) or (sec < med * 0.35 and med - sec > 15)):
                        out_ids.add(r[0])

            sub, prev_rk = [], 0
            blocks = []
            for r in rlist:
                if r[0] in out_ids:
                    continue
                s, sec = r[6], r[7]
                if s and s.isdigit() and sec and sec > 0:
                    rk = int(s)
                    if rk < prev_rk and sub:
                        blocks.append(sub)
                        sub = []
                    sub.append((rk, float(sec), r[0]))
                    prev_rk = rk
            if sub:
                blocks.append(sub)

            for blk in blocks:
                bmed = statistics.median([x[1] for x in blk]) if len(blk) >= 3 else med
                for a, b in zip(blk, blk[1:]):
                    if a[0] < b[0] and a[1] > b[1] + 0.02:
                        t = a[2] if (bmed is None or abs(a[1] - bmed) >= abs(b[1] - bmed)) else b[2]
                        inv_ids.add(t)

        q1 = _mark_invalid(cur, out_ids, "RACE_TIME_OUTLIER")
        q2 = _mark_invalid(cur, inv_ids, "RANK_TIME_INVERSION")
        conn.commit()
        total_out += q1
        total_inv += q2
        if q1 == 0 and q2 == 0:
            break

    # Doğum yılı >1 yıl çelişkili sporcu_id'ler
    ath_yrs = defaultdict(set)
    for sid, dy in cur.execute("SELECT sporcu_id, dogum_yili FROM ocr_results WHERE is_valid=1 AND sporcu_id IS NOT NULL AND dogum_yili IS NOT NULL").fetchall():
        ath_yrs[sid].add(int(dy))
    bad_sids = [sid for sid, yrs in ath_yrs.items() if len(yrs) > 1 and max(yrs) - min(yrs) > 1]
    q_dy = 0
    if bad_sids:
        ph = ",".join("?" * len(bad_sids))
        rids = {r[0] for r in cur.execute(f"SELECT id FROM ocr_results WHERE is_valid=1 AND sporcu_id IN ({ph})", bad_sids).fetchall()}
        q_dy = _mark_invalid(cur, rids, "BIRTH_YEAR_CONFLICT")
        conn.commit()

    final_valid = cur.execute("SELECT COUNT(*) FROM ocr_results WHERE is_valid=1").fetchone()[0]
    conn.close()

    print(
        json.dumps(
            {
                "glued_times_rescued": glued_rescued,
                "duplicate_pdf_events": len(dup_ev_ids),
                "duplicate_pdf_rows_removed": dup_rows,
                "dual_club_cases_healed": dual_cases,
                "dual_club_rows_healed": len(club_updates),
                "quarantined_outliers": total_out,
                "quarantined_rank_inversions": total_inv,
                "quarantined_birth_year_conflicts": q_dy,
                "final_clean_ocr_valid_results": final_valid,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
