# -*- coding: utf-8 -*-
"""
scan_low_result_athletes_detailed.py
====================================
Az sonuçlu (<= 5 yarış) sporcuları düz metin benzerliği yerine çok-sinyalli
(fonetik/OCR kanonizasyonu, token/orta-ad analizi, ortak kulüp/şehir/müsabaka
ve doğum yılı/cinsiyet doğrulamalı) tarama ile ana profillere eşleştirir.
"""

import argparse
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from rapidfuzz import fuzz

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"


def phonetic_ocr_key(s: str) -> str:
    """Türkçe + OCR karışıklıklarını (rn->m, l/1->i, çift harf, sessiz yumuşama) normalize eder."""
    n = normalize_tr(s)
    # Yaygın OCR ve yazım varyantları
    n = n.replace("rn", "m").replace("vv", "w").replace("ph", "f")
    n = re.sub(r"([a-z])\1+", r"\1", n)  # muhammed -> muhamed, aleyna, etc.
    # Türkçe son sessiz yumuşaması / OCR: d/t, b/p, c/ç, k/g
    n = re.sub(r"\b([a-z]+)t\b", r"\1d", n)
    n = re.sub(r"\b([a-z]+)p\b", r"\1b", n)
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    cur = conn.cursor()

    sp_clubs: Dict[int, Set[int]] = defaultdict(set)
    sp_cities: Dict[int, Set[str]] = defaultdict(set)
    for sid, kid, sehir in cur.execute(
        """
        SELECT y.sporcu_id, y.kulup_id, e.sehir
        FROM yaris_sonuclari y
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.sporcu_id IS NOT NULL
        """
    ).fetchall():
        if kid:
            sp_clubs[sid].add(kid)
        if sehir:
            sp_cities[sid].add(sehir.strip().lower())

    # Tüm sporcular
    athletes = cur.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi
        FROM sporcular
        WHERE sporcu_adi NOT LIKE 'Maskeli%'
        """
    ).fetchall()

    # Ana aday havuzu (toplam_yaris_sayisi >= 3) -> (cinsiyet, soyad_ilk2) ve (cinsiyet, fonetik_soyad) ile indeksle
    mains_by_key: Dict[Tuple[str, str], List[Tuple]] = defaultdict(list)
    low_athletes = []

    for sid, sname, dy, cins, bkid, cnt in athletes:
        if bkid:
            sp_clubs[sid].add(bkid)
        nn = normalize_tr(sname)
        toks = nn.split()
        if len(toks) < 2 or len(nn) < 6:
            continue
        ph_toks = phonetic_ocr_key(sname).split()
        if cnt >= 3 and cins in ("ERKEK", "KADIN"):
            # Son kelimeye (soyad) göre blokla: ilk 2 harfi
            mains_by_key[(cins, ph_toks[-1][:2])].append((sid, sname, dy, cins, cnt, toks, ph_toks))
        if 1 <= cnt <= 5:
            low_athletes.append((sid, sname, dy, cins, cnt, toks, ph_toks))

    candidates = []  # (category, score, keeper, dup, reason)
    used_dups: Set[int] = set()

    for sid_b, raw_b, dy_b, cins_b, cnt_b, toks_b, ph_b in low_athletes:
        if sid_b in used_dups:
            continue
        g_list = [cins_b] if cins_b in ("ERKEK", "KADIN") else ["ERKEK", "KADIN"]
        best = None
        best_score = 0.0

        for g in g_list:
            for sid_a, raw_a, dy_a, cins_a, cnt_a, toks_a, ph_a in mains_by_key.get((g, ph_b[-1][:2]), []):
                if sid_a == sid_b or cnt_a < cnt_b * 2:
                    continue
                # Doğum yılı uyumu: ikisi de doluysa eşit olmalı
                if dy_a is not None and dy_b is not None and dy_a != dy_b:
                    continue

                shared_club = bool(sp_clubs[sid_a] & sp_clubs[sid_b])
                shared_city = bool(sp_cities[sid_a] & sp_cities[sid_b])
                if not shared_club and not shared_city:
                    continue

                # Soyad benzerliği (fonetik)
                last_sim = fuzz.ratio(ph_a[-1], ph_b[-1])
                if last_sim < 82.0:
                    continue

                cat = None
                score = 0.0

                # 1. Fonetik/OCR tam eşleşme (ör. Muhammet vs Muhammed, lpek vs İpek, Çiftçi vs Ciftci)
                if " ".join(ph_a) == " ".join(ph_b):
                    cat = "phonetic_exact"
                    score = 98.0
                # 2. Eksik orta/ilk ad (3 kelimeli ana sporcu vs 2 kelimeli az sonuçlu, aynı soyad)
                elif len(toks_a) == 3 and len(toks_b) == 2 and last_sim >= 90.0:
                    if toks_b[0] in (toks_a[0], toks_a[1]) or fuzz.ratio(ph_b[0], ph_a[0]) >= 90 or fuzz.ratio(ph_b[0], ph_a[1]) >= 90:
                        if shared_club and (dy_a == dy_b or dy_b is None):
                            cat = "missing_middle_name"
                            score = 94.0
                # 3. Çoklu sinyal OCR yazım hatası (ortak kulüp + fonetik ilk/son ad)
                elif shared_club and (dy_a == dy_b or dy_b is None):
                    first_sim = fuzz.ratio(ph_a[0], ph_b[0])
                    full_ph_sim = fuzz.token_sort_ratio(" ".join(ph_a), " ".join(ph_b))
                    if first_sim >= 82.0 and last_sim >= 86.0 and full_ph_sim >= 88.0:
                        # Kısa kardeş adı koruması (Efe vs Ege)
                        if toks_a[0] != toks_b[0] and min(len(toks_a[0]), len(toks_b[0])) <= 4 and toks_a[0][0] != toks_b[0][0]:
                            continue
                        cat = "club_phonetic_fuzzy"
                        score = full_ph_sim

                if cat and score > best_score:
                    ev_ctx = ("club" if shared_club else "city") + (f" dy={dy_a}" if dy_b is None else "")
                    best_score = score
                    best = (cat, score, (sid_a, raw_a, dy_a, cins_a, cnt_a), (sid_b, raw_b, dy_b, cins_b, cnt_b), ev_ctx)

        if best:
            candidates.append(best)
            used_dups.add(sid_b)

    by_cat = defaultdict(list)
    for c in candidates:
        by_cat[c[0]].append(c)

    print(f"[APPLY={args.apply}] Toplam bulunan detayli eslesme: {len(candidates)}")
    for cat, items in sorted(by_cat.items(), key=lambda x: -len(x[1])):
        print(f"\n  {cat}: {len(items)}")
        for _, sc, k, d, rsn in items[:10]:
            print(f"    [{sc:.1f}% {rsn}] KEEP {k[0]}:{k[1]!r}(dy={k[2]},{k[4]}) <- {d[0]}:{d[1]!r}(dy={d[2]},{d[4]})")

    if not args.apply or not candidates:
        conn.close()
        return 0

    for _, _, k, d, _ in candidates:
        kid, did = k[0], d[0]
        cur.execute("UPDATE yaris_sonuclari SET sporcu_id=? WHERE sporcu_id=?", (kid, did))
        cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id=?", (did,))
        cur.execute("DELETE FROM sporcular WHERE id=?", (did,))

    # Mükerrer temizliği
    dup_groups = cur.execute(
        """
        SELECT event_id, sporcu_id, mesafe, stil, ROUND(derece_saniye, 2) as rds, COUNT(*) as c
        FROM yaris_sonuclari
        WHERE event_id IS NOT NULL AND sporcu_id IS NOT NULL AND derece_saniye IS NOT NULL
        GROUP BY event_id, sporcu_id, mesafe, stil, rds
        HAVING c > 1
        """
    ).fetchall()
    del_ids = []
    for ev_id, sp_id, mes, stil, rds, _ in dup_groups:
        rows = cur.execute(
            "SELECT id FROM yaris_sonuclari WHERE event_id=? AND sporcu_id=? AND mesafe=? AND stil=? AND ROUND(derece_saniye, 2)=? ORDER BY CASE WHEN puan IS NOT NULL THEN 0 ELSE 1 END, id",
            (ev_id, sp_id, mes, stil, rds),
        ).fetchall()
        for (rid,) in rows[1:]:
            del_ids.append(rid)
    for i in range(0, len(del_ids), 900):
        ch = del_ids[i : i + 900]
        qm = ",".join("?" * len(ch))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({qm})", ch)

    cur.execute(
        "UPDATE sporcular SET toplam_yaris_sayisi=COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id=sporcular.id), 0)"
    )
    conn.commit()
    conn.close()
    print(f"\n[OK] {len(candidates)} sporcu birlestirildi, {len(del_ids)} mukerrer satir temizlendi.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
