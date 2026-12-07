# -*- coding: utf-8 -*-
"""
merge_same_year_clubs.py
========================
Aynı yarış yılında (`SUBSTR(event.yaris_tarihi_baslangic, 1, 4)`) ortak sporcuları
paylaşan (`sy_sh >= 2`) ve kulüp kökü (stem) benzerliği >= %90 olan resmi kulüpleri
(`okul_mu=0`) güvenli kurallarla birleştirir.

Güvenlik kuralları:
1. `FERDİ`, `BİREYSEL` ve il karması/temsili takımlar (`is_representative_team`) hariçtir.
2. Kök yalnızca bir il/ilçe adıysa (`adana`, `trabzon` vb.) veya 4 karakterden kısaysa birleştirilmez
   (ör. 'Adana Yüzme SK' ile 'Adana Gençlik SK' birbirine karışmaz).
3. Çelişen il/ilçe veya `(A)` / `(B)` alt takım farkı varsa birleştirilmez.

Kullanım:
    python scripts/merge_same_year_clubs.py --dry-run
    python scripts/merge_same_year_clubs.py --apply
"""

import argparse
import os
import sys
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
    return SequenceMatcher(None, a, b).ratio() * 100.0 if (a and b) else 0.0


def find_same_year_merges(min_shared: int = 2) -> List[Dict]:
    with connection.cursor() as cur:
        clubs = {
            r[0]: r
            for r in cur.execute(
                """
                SELECT k.id, k.kulup_adi, COALESCE(k.okul_mu, 0),
                       COUNT(DISTINCT ys.sporcu_id), COUNT(ys.id)
                FROM kulupler k
                LEFT JOIN yaris_sonuclari ys ON ys.kulup_id = k.id
                GROUP BY k.id
                """
            ).fetchall()
        }

        sy_clubs: Dict[Tuple[int, str], Set[int]] = defaultdict(set)
        for sid, yr, kid in cur.execute(
            """
            SELECT DISTINCT ys.sporcu_id, SUBSTR(e.yaris_tarihi_baslangic, 1, 4), ys.kulup_id
            FROM yaris_sonuclari ys
            JOIN events e ON e.id = ys.event_id
            WHERE ys.sporcu_id IS NOT NULL AND ys.kulup_id IS NOT NULL
              AND LENGTH(COALESCE(e.yaris_tarihi_baslangic, '')) >= 4
            """
        ).fetchall():
            cl = clubs.get(kid)
            if not cl or cl[2] != 0:
                continue
            if expand_norm(cl[1]) in ("ferdi", "bireysel") or is_representative_team(cl[1]):
                continue
            sy_clubs[(sid, yr)].add(kid)

    pair_sy: Dict[Tuple[int, int], Set[Tuple[int, str]]] = defaultdict(set)
    for (sid, yr), kids in sy_clubs.items():
        if len(kids) < 2:
            continue
        kl = sorted(kids)
        for i in range(len(kl)):
            for j in range(i + 1, len(kl)):
                a, b = kl[i], kl[j]
                if clubs[a][3] < clubs[b][3] or (clubs[a][3] == clubs[b][3] and len(clubs[a][1]) <= len(clubs[b][1])):
                    pair_sy[(a, b)].add((sid, yr))
                else:
                    pair_sy[(b, a)].add((sid, yr))

    # Her kaynak kulüp için en güçlü hedefi seç
    best_for_src: Dict[int, Dict] = {}
    for (src_id, dst_id), sy_set in pair_sy.items():
        sh_sy = len(sy_set)
        if sh_sy < min_shared:
            continue
        sc = clubs[src_id]
        dc = clubs[dst_id]
        e1, e2 = expand_norm(sc[1]), expand_norm(dc[1])
        if _has_conflicting_location(e1, e2, sc[1], dc[1]):
            continue

        e1_nc = " ".join(e1.split()[1:]) if (e1.split() and e1.split()[0] in TR_PROVINCES_NORM and len(e1.split()) >= 2) else e1
        e2_nc = " ".join(e2.split()[1:]) if (e2.split() and e2.split()[0] in TR_PROVINCES_NORM and len(e2.split()) >= 2) else e2

        st1, st2 = stem_norm(e1), stem_norm(e2)
        st1_nc, st2_nc = stem_norm(e1_nc), stem_norm(e2_nc)

        # Kök sadece bir il/ilçe adıysa veya çok kısaysa veya sadece 'buyuksehir' ise birleştirme
        if st1 in TR_PROVINCES_NORM or st2 in TR_PROVINCES_NORM:
            continue
        if st1_nc.replace(" ", "") in ("buyuksehir", "buyuksehirbelediye", "buyuksehirbelediyespor"):
            continue
        if len(st1_nc.replace(" ", "")) < 4 or len(st2_nc.replace(" ", "")) < 4:
            continue

        # Biri il ön-ekli diğeri il ön-eksizse en az %15 aynı yıl ortak sporcu oranı ara
        has_city_diff = (e1 != e1_nc) != (e2 != e2_nc)
        if has_city_diff and sc[3] > 0 and (sh_sy / sc[3]) < 0.15:
            continue

        st_sim = max(
            _sim(st1.replace(" ", ""), st2.replace(" ", "")) if (st1 and st2) else 0.0,
            _sim(st1_nc.replace(" ", ""), st2_nc.replace(" ", "")) if (st1_nc and st2_nc) else 0.0,
        )
        if st_sim < 90.0:
            continue

        cand = {
            "src": sc,
            "dst": dc,
            "stem_sim": round(st_sim, 1),
            "sy_sh": sh_sy,
        }
        prev = best_for_src.get(src_id)
        if not prev or (cand["sy_sh"], cand["stem_sim"], dc[3]) > (prev["sy_sh"], prev["stem_sim"], prev["dst"][3]):
            best_for_src[src_id] = cand

    return sorted(best_for_src.values(), key=lambda x: (-x["sy_sh"], -x["stem_sim"]))


def main() -> int:
    parser = argparse.ArgumentParser(description="Aynı yılda ortak sporcu paylaşan benzer kulüpleri birleştirir.")
    parser.add_argument("--min-shared", type=int, default=2, help="Aynı yılda minimum ortak sporcu (varsayılan: 2)")
    parser.add_argument("--apply", action="store_true", help="Değişiklikleri uygular")
    parser.add_argument("--dry-run", action="store_true", help="Önizleme gösterir (varsayılan)")
    args = parser.parse_args()

    do_apply = bool(args.apply and not args.dry_run)
    merges = find_same_year_merges(min_shared=args.min_shared)

    # Döngü veya zincir hedef koruması: aktif kaynaklar setinde olan bir hedefe giderken hedef yok olmasın
    src_ids = {m["src"][0] for m in merges}
    filtered = [m for m in merges if m["dst"][0] not in src_ids]

    total_ys = 0
    total_sp = 0
    for m in filtered:
        s, d = m["src"], m["dst"]
        if do_apply:
            ys_u, sp_u = _merge_club_into(s[0], d[0])
        else:
            ys_u, sp_u = s[4], s[3]
        total_ys += ys_u
        total_sp += sp_u
        print(
            f"  [stem={m['stem_sim']}% sy_sh={m['sy_sh']}] "
            f"ID={s[0]} '{s[1]}' (sp={s[3]}) ===> ID={d[0]} '{d[1]}' (sp={d[3]})"
        )

    mode = "UYGULANDI" if do_apply else "DRY-RUN"
    print(f"\n[+] İŞLEM {mode}:")
    print(f"    - Birleştirilen kulüp : {len(filtered)}")
    print(f"    - Etkilenen yarış     : {total_ys}")
    print(f"    - Etkilenen sporcu    : {total_sp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
