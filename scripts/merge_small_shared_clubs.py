# -*- coding: utf-8 -*-
"""
merge_small_shared_clubs.py
===========================
Sporcu sayısı az olan (`1 <= sp_cnt <= 10`) resmi kulüplerin (`okul_mu=0`),
ortak sporcu paylaştığı daha büyük kulüplerle aynı kulüp olup olmadığını
hem tam ad hem kök (stem) benzerliğiyle kontrol eder ve güvenli olanları birleştirir.

Güvenlik kuralları:
1. Yalnızca `okul_mu=0` resmi kulüpler içinde çalışır (`FERDİ` ve il karmaları hariç).
2. En az 1 ortak sporcu (`shared >= 1`) şartı aranır.
3. Hem tam/boşluksuz isim benzerliği >= 85% hem de kulüp kökü (stem) benzerliği >= 78%
   şartı aranır (ör. 'Ozak Yüzme' vs 'Orca Yüzme' gibi farklı kulüpler asla birleşmez).
4. Çelişen il/ilçe adı veya `(A)` / `(B)` alt takım farkı varsa birleştirmez.

Kullanım:
    python scripts/merge_small_shared_clubs.py --dry-run
    python scripts/merge_small_shared_clubs.py --apply
"""

import argparse
import os
import re
import sqlite3
import sys
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from typing import Dict, List, Set, Tuple

import django

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
YUZME_APP_DIR = os.path.join(ROOT_DIR, "yuzme_projesi")
if YUZME_APP_DIR not in sys.path:
    sys.path.insert(0, YUZME_APP_DIR)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "yuzme_projesi.settings")
django.setup()

from django.db import connection
from sonuclar.club_sync import is_representative_team
from scripts.fix_small_ocr_clubs import (
    TR_PROVINCES_NORM,
    _has_conflicting_location,
    _merge_club_into,
    expand_norm,
    stem_norm,
)


def _sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio() * 100.0


def find_small_shared_merges(max_athletes: int = 10) -> List[Dict]:
    with connection.cursor() as cur:
        clubs = {
            cid: (cid, cname, okul, sp_c, ys_c)
            for cid, cname, okul, sp_c, ys_c in cur.execute(
                """
                SELECT k.id, k.kulup_adi, COALESCE(k.okul_mu, 0),
                       COUNT(DISTINCT ys.sporcu_id), COUNT(ys.id)
                FROM kulupler k
                LEFT JOIN yaris_sonuclari ys ON ys.kulup_id = k.id
                GROUP BY k.id
                """
            ).fetchall()
        }
        ath_clubs: Dict[int, Set[int]] = defaultdict(set)
        club_aths: Dict[int, Set[int]] = defaultdict(set)
        for sid, kid in cur.execute(
            "SELECT DISTINCT sporcu_id, kulup_id FROM yaris_sonuclari WHERE sporcu_id IS NOT NULL AND kulup_id IS NOT NULL"
        ).fetchall():
            ath_clubs[sid].add(kid)
            club_aths[kid].add(sid)

    merges = []
    for cid, (_, cname, okul, sp_c, ys_c) in sorted(clubs.items(), key=lambda x: (x[1][3], x[0])):
        if okul != 0 or not (1 <= sp_c <= max_athletes):
            continue
        e1 = expand_norm(cname)
        if not e1 or e1 in ("ferdi", "bireysel") or is_representative_team(cname):
            continue
        st1 = stem_norm(e1)

        overlap: Dict[int, int] = defaultdict(int)
        for sid in club_aths[cid]:
            for okid in ath_clubs[sid]:
                if okid == cid:
                    continue
                oc = clubs.get(okid)
                if not oc or oc[2] != 0 or oc[3] <= sp_c:
                    continue
                if is_representative_team(oc[1]):
                    continue
                e2_check = expand_norm(oc[1])
                if e2_check in ("ferdi", "bireysel"):
                    continue
                overlap[okid] += 1

        if not overlap:
            continue

        best = None
        for okid, sh in overlap.items():
            oc = clubs[okid]
            e2 = expand_norm(oc[1])
            if _has_conflicting_location(e1, e2, cname, oc[1]):
                continue
            # Baştaki tekil il adı farkını da kontrol et (ör. 'Istanbul Galatasaray' vs 'Galatasaray')
            e1_no_city = " ".join(e1.split()[1:]) if (e1.split() and e1.split()[0] in TR_PROVINCES_NORM and len(e1.split()) >= 2) else e1
            e2_no_city = " ".join(e2.split()[1:]) if (e2.split() and e2.split()[0] in TR_PROVINCES_NORM and len(e2.split()) >= 2) else e2

            full_s = max(
                _sim(e1, e2),
                _sim(e1.replace(" ", ""), e2.replace(" ", "")),
                _sim(e1_no_city, e2_no_city) if e1_no_city != e1 or e2_no_city != e2 else 0.0,
            )
            st2 = stem_norm(e2)
            st1_nc = stem_norm(e1_no_city)
            st2_nc = stem_norm(e2_no_city)
            stem_s = max(
                _sim(st1.replace(" ", ""), st2.replace(" ", "")) if (st1 and st2) else 0.0,
                _sim(st1_nc.replace(" ", ""), st2_nc.replace(" ", "")) if (st1_nc and st2_nc) else 0.0,
            )
            if not (st1 and st2):
                stem_s = full_s

            min_full = 85.0
            min_stem = 90.0 if sp_c > 10 else 78.0
            min_sh_ratio = 0.20 if sp_c > 10 else 0.0
            if full_s >= min_full and stem_s >= min_stem and (sh / sp_c) >= min_sh_ratio:
                score_key = (sh, round(full_s, 1), oc[3])
                if not best or score_key > best[0]:
                    best = (score_key, full_s, stem_s, sh, oc)

        if best:
            _, full_s, stem_s, sh, oc = best
            merges.append({
                "src": (cid, cname, sp_c, ys_c),
                "dst": oc,
                "full_sim": round(full_s, 1),
                "stem_sim": round(stem_s, 1),
                "shared": sh,
            })

    return merges


def main() -> int:
    parser = argparse.ArgumentParser(description="Az sporculu ve ortak sporculu mükerrer kulüpleri birleştirir.")
    parser.add_argument("--max-athletes", type=int, default=10, help="Maksimum sporcu sayısı (varsayılan: 10)")
    parser.add_argument("--apply", action="store_true", help="Değişiklikleri uygular")
    parser.add_argument("--dry-run", action="store_true", help="Önizleme gösterir (varsayılan)")
    args = parser.parse_args()

    do_apply = bool(args.apply and not args.dry_run)
    merges = find_small_shared_merges(max_athletes=args.max_athletes)

    total_ys = 0
    total_sp = 0
    for m in merges:
        s, d = m["src"], m["dst"]
        if do_apply:
            ys_u, sp_u = _merge_club_into(s[0], d[0])
        else:
            ys_u, sp_u = s[3], s[2]
        total_ys += ys_u
        total_sp += sp_u
        print(
            f"  [sim={m['full_sim']}% stem={m['stem_sim']}% sh={m['shared']}/{s[2]}] "
            f"ID={s[0]} '{s[1]}' ===> ID={d[0]} '{d[1]}' (sp={d[3]})"
        )

    mode = "UYGULANDI" if do_apply else "DRY-RUN"
    print(f"\n[+] İŞLEM {mode}:")
    print(f"    - Birleştirilen kulüp : {len(merges)}")
    print(f"    - Etkilenen yarış     : {total_ys}")
    print(f"    - Etkilenen sporcu    : {total_sp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
