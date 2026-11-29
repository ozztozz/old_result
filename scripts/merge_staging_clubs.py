# -*- coding: utf-8 -*-
"""
merge_staging_clubs.py
======================
Aynı ildeki (sehir) benzer isimli kulüpleri, ortak/muhtemel sporcularından hareketle
sunucu DB'deki resmi kulüplerle veya kendi aralarında (kanonik isim altında) birleştirir.

Kurallar:
- Okul takımları ile resmi spor kulüpleri asla birleştirilmez (is_school_team kontrolü).
- Ferdi / Bireysel kayıtlar birleştirilmez.
- Eşleşme sinyalleri: Ortak sporcu sayısı + safe_club_stem benzerliği (rapidfuzz).
"""

import json
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Set, Tuple

from rapidfuzz import fuzz

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import re
from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr
from yuzme_projesi.sonuclar.sqlite_tr import is_ferdi_club, safe_club_stem


def is_school_team(club_name: str) -> bool:
    if not club_name:
        return False
    name_lower = club_name.strip().replace("\u0307", "").replace("İ", "i").replace("I", "ı").lower()
    if name_lower in ("ferdi", "bireysel"):
        return False
    if re.search(
        r"(?:spor\s*kul[uü]b[uü]|(?:\b|[_\s])sk\b|(?:\b|[_\s])gsk\b|(?:\b|[_\s])skd\b|y[uü]zme\s*kul[uü]b[uü]|ihtisas|derne[gğ]i|belediye\s*spor|belediyespor|kolejliler|su\s*sporlar[ıi]|gen[çc]lik\s*ve\s*spor)",
        name_lower,
    ):
        return False
    if re.search(
        r"(?:[iı]lkokul|ortaokul|l[iı]se|imam\s*hatip|i\.?[oö]\.?okulu|a\.?i\.?h\.?l\.?|i\.?h\.?[ol]\.?|kolej|okull?ar[ıi]|anaokul|bilfen|bilsen|bilsem|kamp[uü]s|bilimler\s*akademisi)",
        name_lower,
    ):
        return True
    return bool(re.search(r"(?:okulu|l[iı]ses[iı]|koleji|\bok|\bo\.?o\.?|\ba\.?l\.?|\bf\.?l\.?)$", name_lower))

STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"
SERVER_DB = BASE_DIR / "database" / "yuzme_veritabani_server.db"
OUT_REPORT = BASE_DIR / "downloads" / "club_merge_report.json"


def _ath_key(name: str, dy: int = None) -> str:
    n = normalize_tr(name)
    return f"{n}|{dy}" if dy else n


def main() -> int:
    t0 = time.time()
    print("Sunucu DB kulup ve sporcu iliskileri yukleniyor...", flush=True)
    sv_conn = sqlite3.connect(f"file:{SERVER_DB}?mode=ro", uri=True)
    sv_cur = sv_conn.cursor()

    db_clubs: Dict[int, Tuple[str, str, str, bool]] = {}  # id -> (adi, il, stem, okul_mu)
    for cid, cname, cil, cokul in sv_cur.execute("SELECT id, kulup_adi, COALESCE(il,''), COALESCE(okul_mu,0) FROM kulupler").fetchall():
        db_clubs[cid] = (cname, cil, safe_club_stem(cname), bool(cokul))

    # Sunucu DB'deki kulüp -> sporcu kümesi
    db_club_athletes: Dict[int, Set[str]] = defaultdict(set)
    athlete_to_db_clubs: Dict[str, Set[int]] = defaultdict(set)
    for cid, sname, dy in sv_cur.execute(
        """
        SELECT DISTINCT h.kulup_id, s.sporcu_adi, s.dogum_yili
        FROM sporcu_kulup_tarihce h
        JOIN sporcular s ON s.id = h.sporcu_id
        """
    ).fetchall():
        ak = _ath_key(sname, dy)
        db_club_athletes[cid].add(ak)
        athlete_to_db_clubs[ak].add(cid)
    sv_conn.close()

    conn = sqlite3.connect(str(STAGING_DB))
    cur = conn.cursor()

    # Staging içindeki CLUB_NEW kulüpleri: (kulup_adi, sehir) -> sporcu kümesi
    rows = cur.execute(
        """
        SELECT r.id, r.kulup_adi, COALESCE(e.sehir, ''), r.sporcu_adi, r.dogum_yili
        FROM staging_results r
        JOIN staging_events e ON e.id = r.staging_event_id
        WHERE r.is_valid = 1 AND r.kulup_id IS NULL
          AND r.kulup_adi IS NOT NULL AND trim(r.kulup_adi) != ''
        """
    ).fetchall()
    print(f"Incelenecek eslesmemis kulup satiri: {len(rows)}", flush=True)

    new_club_athletes: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
    new_club_row_ids: Dict[Tuple[str, str], List[int]] = defaultdict(list)
    for rid, kname, sehir, sname, dy in rows:
        if is_ferdi_club(kname):
            continue
        kkey = (kname, sehir)
        new_club_row_ids[kkey].append(rid)
        if sname:
            new_club_athletes[kkey].add(_ath_key(sname, dy))

    print(f"Benzersiz (kulup_adi, sehir) sayisi: {len(new_club_row_ids)}", flush=True)

    # Faz A: Ortak sporcular + il + stem benzerliği ile Sunucu DB kulüplerine bağla
    db_merges: List[Dict] = []
    id_updates_db: List[Tuple[int, str, str, int]] = []
    remaining_clubs: Dict[Tuple[str, str], Set[str]] = {}

    for (kname, sehir), ath_set in new_club_athletes.items():
        k_stem = safe_club_stem(kname)
        k_school = is_school_team(kname)
        if not k_stem:
            remaining_clubs[(kname, sehir)] = ath_set
            continue

        # Ortak sporculardan aday DB kulüplerini topla
        cand_counts: Counter = Counter()
        for ak in ath_set:
            for cid in athlete_to_db_clubs.get(ak, ()):
                cand_counts[cid] += 1

        best_cid = None
        best_score = 0.0
        best_shared = 0
        for cid, shared_cnt in cand_counts.most_common(15):
            cname, cil, cstem, cschool = db_clubs[cid]
            if cschool != k_school:
                continue
            # İl varsa ve ikisi de farklıysa atla
            if sehir and cil and sehir != cil:
                continue
            sim = fuzz.token_sort_ratio(k_stem, cstem) / 100.0
            if (shared_cnt >= 2 and sim >= 0.65) or (shared_cnt >= 1 and sim >= 0.82):
                score = sim + min(shared_cnt, 10) * 0.02
                if score > best_score:
                    best_score = score
                    best_cid = cid
                    best_shared = shared_cnt

        if best_cid is not None:
            cname = db_clubs[best_cid][0]
            for rid in new_club_row_ids[(kname, sehir)]:
                id_updates_db.append((best_cid, cname, "ATHLETE_SHARED_DB", rid))
            db_merges.append({
                "raw": kname, "sehir": sehir, "merged_to": cname,
                "kulup_id": best_cid, "shared_athletes": best_shared,
                "rows": len(new_club_row_ids[(kname, sehir)]),
            })
        else:
            remaining_clubs[(kname, sehir)] = ath_set

    if id_updates_db:
        cur.executemany(
            "UPDATE staging_results SET kulup_id = ?, kulup_adi = ?, kulup_eslesme = ? WHERE id = ?",
            id_updates_db,
        )

    # Faz B: Kalan CLUB_NEW kulüplerini aynı il içinde ortak sporcular + stem benzerliğiyle kendi aralarında birleştir
    by_city: Dict[str, List[Tuple[str, Set[str]]]] = defaultdict(list)
    for (kname, sehir), ath_set in remaining_clubs.items():
        by_city[sehir].append((kname, ath_set))

    local_merges: List[Dict] = []
    id_updates_local: List[Tuple[str, str, int]] = []

    for sehir, items in by_city.items():
        if not sehir or len(items) < 2:
            continue
        # En çok sporcusu / en uzun adı olanı kanonik seçmek için sırala
        items.sort(key=lambda x: (len(x[1]), len(x[0])), reverse=True)
        ath_to_idx: Dict[str, List[int]] = defaultdict(list)
        stems = [safe_club_stem(k) for k, _ in items]
        schools = [is_school_team(k) for k, _ in items]
        for idx, (_, aset) in enumerate(items):
            for ak in aset:
                ath_to_idx[ak].append(idx)

        parent = list(range(len(items)))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for i in range(len(items)):
            if not stems[i]:
                continue
            cand_shared: Counter = Counter()
            for ak in items[i][1]:
                for j in ath_to_idx.get(ak, ()):
                    if j > i:
                        cand_shared[j] += 1
            for j, shared_cnt in cand_shared.items():
                if schools[i] != schools[j] or not stems[j]:
                    continue
                sim = fuzz.token_sort_ratio(stems[i], stems[j]) / 100.0
                if (shared_cnt >= 2 and sim >= 0.70) or (shared_cnt >= 1 and sim >= 0.85):
                    ri, rj = find(i), find(j)
                    if ri != rj:
                        # Küçük indeks (daha çok sporcu + uzun ad) kök olur
                        root, child = (ri, rj) if ri < rj else (rj, ri)
                        parent[child] = root

        for idx, (kname, _) in enumerate(items):
            root = find(idx)
            if root != idx:
                canon_name = items[root][0]
                for rid in new_club_row_ids[(kname, sehir)]:
                    id_updates_local.append((canon_name, "LOCAL_MERGED", rid))
                local_merges.append({
                    "raw": kname, "sehir": sehir, "merged_to": canon_name,
                    "rows": len(new_club_row_ids[(kname, sehir)]),
                })

    if id_updates_local:
        cur.executemany(
            "UPDATE staging_results SET kulup_adi = ?, kulup_eslesme = ? WHERE id = ?",
            id_updates_local,
        )

    conn.commit()
    total_valid = cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1").fetchone()[0]
    matched_db = cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1 AND kulup_id IS NOT NULL").fetchone()[0]
    distinct_clubs_after = cur.execute("SELECT COUNT(DISTINCT kulup_adi) FROM staging_results WHERE is_valid = 1").fetchone()[0]
    conn.close()

    report = {
        "elapsed_seconds": round(time.time() - t0, 1),
        "db_merges_clubs": len(db_merges),
        "db_merges_rows": len(id_updates_db),
        "local_merges_clubs": len(local_merges),
        "local_merges_rows": len(id_updates_local),
        "total_valid": total_valid,
        "club_matched_db_after": matched_db,
        "club_matched_db_pct": round(100.0 * matched_db / max(total_valid, 1), 2),
        "distinct_club_names_after": distinct_clubs_after,
        "sample_db_merges": db_merges[:15],
        "sample_local_merges": local_merges[:15],
    }
    OUT_REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if not k.startswith("sample_")}, ensure_ascii=False, indent=2))
    print("\nOrnek DB birlestirmeleri:", json.dumps(db_merges[:8], ensure_ascii=False, indent=2))
    print("\nOrnek il-ici birlestirmeler:", json.dumps(local_merges[:8], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
