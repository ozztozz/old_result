# -*- coding: utf-8 -*-
"""
fix_dual_club_and_fina.py
=========================
1. same_event_dual_club: Aynı müsabakada aynı sporcunun kırpılmış/kısa kulüp adını
   tam/DB-doğrulanmış kulüp adıyla (uyumluysa) birleştirir.
2. fina_points_mismatch:
   a) Yarış bloğundaki yüzücülerin >=%70'i FINA puanı hesabına göre başka bir mesafeye
      uyuyorsa (ör. 25m başlığı altında 100m yüzülmüşse) o yarışın mesafesini düzeltir.
   b) Tekil satırlarda bariz hatalı/saçma puanları (ör. >1050 veya yarışla uyumsuz) temizler.
"""

import json
import re
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from rapidfuzz import fuzz

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.sqlite_tr import safe_club_stem

STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"


def _is_school(club_name: str) -> bool:
    if not club_name:
        return False
    nl = club_name.strip().replace("\u0307", "").replace("İ", "i").replace("I", "ı").lower()
    if re.search(r"(?:spor\s*kul[uü]b[uü]|\bsk\b|\bgsk\b|y[uü]zme\s*kul[uü]b[uü]|ihtisas|belediye)", nl):
        return False
    return bool(re.search(r"(?:[iı]lkokul|ortaokul|l[iı]se|kolej|okull?ar[ıi]|okulu|l[iı]ses[iı])", nl))


def main() -> int:
    conn = sqlite3.connect(str(STAGING_DB))
    cur = conn.cursor()

    # === 1. SAME_EVENT_DUAL_CLUB ONARIMI ===
    rows = cur.execute(
        """
        SELECT id, staging_event_id, sporcu_id, kulup_id, kulup_adi
        FROM staging_results
        WHERE is_valid = 1 AND sporcu_id IS NOT NULL AND kulup_adi IS NOT NULL AND trim(kulup_adi) != ''
        """
    ).fetchall()

    ea_clubs: Dict[Tuple[int, int], List[Tuple[int, Optional[int], str]]] = defaultdict(list)
    for rid, eid, sid, kid, kname in rows:
        ea_clubs[(eid, sid)].append((rid, kid, kname))

    dual_club_rows_healed = 0
    dual_club_cases_healed = 0
    club_updates: List[Tuple[Optional[int], str, int]] = []

    for (eid, sid), items in ea_clubs.items():
        distinct = {(kid, kname) for _, kid, kname in items}
        if len(distinct) <= 1:
            continue

        # Kanonik kulüp seçimi: (kulup_id var mı, kaç kez geçti, isim uzunluğu)
        freq = Counter((kid, kname) for _, kid, kname in items)
        canon_kid, canon_name = max(
            distinct,
            key=lambda x: (1 if x[0] is not None else 0, freq[x], len(x[1])),
        )
        c_stem = safe_club_stem(canon_name)
        c_sch = _is_school(canon_name)

        healed_this = False
        for rid, kid, kname in items:
            if (kid, kname) == (canon_kid, canon_name):
                continue
            if _is_school(kname) != c_sch:
                continue
            k_stem = safe_club_stem(kname)
            if not k_stem or not c_stem:
                continue
            sim = fuzz.token_sort_ratio(k_stem, c_stem)
            if (k_stem in c_stem or c_stem in k_stem) or sim >= 70:
                club_updates.append((canon_kid, canon_name, rid))
                dual_club_rows_healed += 1
                healed_this = True
        if healed_this:
            dual_club_cases_healed += 1

    if club_updates:
        cur.executemany("UPDATE staging_results SET kulup_id = ?, kulup_adi = ? WHERE id = ?", club_updates)
    conn.commit()

    # === 2. FINA PUANI – MESAFE TUTARLILIĞI ===
    fina_rows = cur.execute(
        """
        SELECT id, staging_event_id, yaris_no, mesafe, stil, cinsiyet, derece_saniye, puan
        FROM staging_results
        WHERE is_valid = 1 AND zaman_kontrolu = 'GEÇERLİ'
          AND derece_saniye > 0 AND puan > 0
          AND mesafe IS NOT NULL AND stil IS NOT NULL AND cinsiyet IN ('Erkek', 'Kadın')
        """
    ).fetchall()

    # Her (mesafe, stil, cinsiyet) için referans medyan FINA base_time hesapla
    ref_bases: Dict[Tuple[int, str, str], float] = {}
    grp_bases: Dict[Tuple[int, str, str], List[float]] = defaultdict(list)
    race_blocks: Dict[Tuple[int, str, int, str, str], List[Tuple[int, float, int]]] = defaultdict(list)

    for rid, eid, yno, mesafe, stil, cins, sec, puan in fina_rows:
        grp_bases[(int(mesafe), stil, cins)].append(float(sec) * ((int(puan) / 1000.0) ** (1.0 / 3.0)))
        race_blocks[(eid, str(yno or ""), int(mesafe), stil, cins)].append((rid, float(sec), int(puan)))

    for k, blist in grp_bases.items():
        if len(blist) >= 20:
            ref_bases[k] = statistics.median(blist)

    race_mesafe_fixed = 0
    race_rows_fixed = 0
    puan_cleared = 0
    mesafe_updates: List[Tuple[int, int]] = []
    puan_updates: List[Tuple[int]] = []

    cand_distances = (25, 50, 100, 200, 400, 800, 1500)

    for (eid, yno, mesafe, stil, cins), items in race_blocks.items():
        cur_base = ref_bases.get((mesafe, stil, cins))
        if cur_base is None or len(items) < 3:
            continue

        # Mevcut mesafedeki uyumsuz oranını ölç
        bad_cur = sum(
            1 for _, sec, puan in items
            if abs(puan - 1000.0 * ((cur_base / sec) ** 3.0)) > 150
            and abs(puan - 1000.0 * ((cur_base / sec) ** 3.0)) / max(1000.0 * ((cur_base / sec) ** 3.0), 1.0) > 0.30
        )
        if bad_cur / len(items) >= 0.65:
            # Daha iyi uyan alternatif mesafe var mı?
            best_d = None
            best_bad = bad_cur
            for d in cand_distances:
                if d == mesafe or (d, stil, cins) not in ref_bases:
                    continue
                dbase = ref_bases[(d, stil, cins)]
                d_bad = sum(
                    1 for _, sec, puan in items
                    if abs(puan - 1000.0 * ((dbase / sec) ** 3.0)) > 150
                    and abs(puan - 1000.0 * ((dbase / sec) ** 3.0)) / max(1000.0 * ((dbase / sec) ** 3.0), 1.0) > 0.30
                )
                if d_bad < best_bad and (d_bad / len(items)) <= 0.20:
                    best_bad = d_bad
                    best_d = d

            if best_d is not None:
                for rid, _, _ in items:
                    mesafe_updates.append((best_d, rid))
                race_mesafe_fixed += 1
                race_rows_fixed += len(items)
                continue

        # Tekil satırlarda bariz bozuk FINA puanlarını temizle (örn. > 1050 veya 3x sapma)
        for rid, sec, puan in items:
            exp = 1000.0 * ((cur_base / sec) ** 3.0)
            if puan > 1050 or (abs(puan - exp) > 250 and (puan > exp * 2.5 or puan < exp * 0.25)):
                puan_updates.append((rid,))
                puan_cleared += 1

    if mesafe_updates:
        cur.executemany("UPDATE staging_results SET mesafe = ? WHERE id = ?", mesafe_updates)
    if puan_updates:
        cur.executemany("UPDATE staging_results SET puan = NULL WHERE id = ?", puan_updates)

    conn.commit()
    conn.close()

    print(
        json.dumps(
            {
                "dual_club_cases_healed": dual_club_cases_healed,
                "dual_club_rows_healed": dual_club_rows_healed,
                "race_mesafe_blocks_fixed": race_mesafe_fixed,
                "race_mesafe_rows_fixed": race_rows_fixed,
                "bogus_puan_cleared": puan_cleared,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
