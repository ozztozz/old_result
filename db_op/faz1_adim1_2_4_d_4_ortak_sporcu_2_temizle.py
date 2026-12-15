# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.4: Ortak Sporcu >= 2 (veya --min-shared 1) + %100 Kelime Kapsamı + Güvenli Ek Kelime Koruması

Kurallar (1.2.4.d.3 ile aynı, yalnızca ortak sporcu eşiği esnetilmiştir):
- Aynı okul_mu, aynı dolu il, aynı sayısal kodlar, okul kademesi korumalı
- Ortak sporcu >= --min-shared (varsayılan: 2)
- Bir kulüp adındaki tüm kelimelerin %100'ü diğerinde bulunmalı (t1 <= t2 veya t2 <= t1)
- Fazla kalan kelimeler yalnızca SAFE_EXTRA_TOKENS içinde olmalı.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import difflib
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold
from faz1_adim1_2_1_gurultu_noktalama import merge_club
from faz1_adim1_2_4_d_3_ortak_sporcu_temizle import (
    PROVINCES,
    SAFE_EXTRA_TOKENS,
    SKIP_WORDS,
    norm_base,
    numbers_in,
    school_level,
    tr_lower,
)

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
EXCLUDE_PAIRS = {
    frozenset({10022, 10020}),  # Denizli Lisesi != Özel Denizli Koleji Lisesi
    frozenset({10022, 7383}),   # Denizli Lisesi != Özel Denizli Koleji
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--min-shared", type=int, default=2)
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler"
        ).fetchall()
        if "*" not in r["kulup_adi"]
        and r["il"]
        and not any(w in tr_fold(r["kulup_adi"]) for w in SKIP_WORDS)
        and tr_fold(r["kulup_adi"]).strip() not in PROVINCES
    }

    ath_clubs = defaultdict(set)
    for r in conn.execute(
        "SELECT DISTINCT sporcu_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND sporcu_id IS NOT NULL"
    ).fetchall():
        cid = r["kulup_id"]
        if cid in clubs:
            ath_clubs[r["sporcu_id"]].add(cid)

    pair_shared = Counter()
    for sid, cids in ath_clubs.items():
        if len(cids) < 2 or len(cids) > 15:
            continue
        clist = sorted(cids)
        for i in range(len(clist)):
            c1 = clubs[clist[i]]
            for j in range(i + 1, len(clist)):
                c2 = clubs[clist[j]]
                if c1["okul_mu"] != c2["okul_mu"]:
                    continue
                if tr_lower(c1["il"]) != tr_lower(c2["il"]):
                    continue
                pair_shared[(clist[i], clist[j])] += 1

    candidates = []
    for (id1, id2), shared in pair_shared.items():
        if shared < args.min_shared:
            continue
        if frozenset({id1, id2}) in EXCLUDE_PAIRS:
            continue
        r1, r2 = clubs[id1], clubs[id2]
        n1, n2 = norm_base(r1["kulup_adi"]), norm_base(r2["kulup_adi"])
        if numbers_in(n1) != numbers_in(n2):
            continue
        lv1, lv2 = school_level(r1["kulup_adi"]), school_level(r2["kulup_adi"])
        if lv1 and lv2 and lv1 != lv2:
            continue

        t1, t2 = set(n1.split()), set(n2.split())
        if not t1 or not t2:
            continue
        if not (t1 <= t2 or t2 <= t1):
            continue
        sym_diff = t1 ^ t2
        if any(w not in SAFE_EXTRA_TOKENS for w in sym_diff):
            continue

        seq_ratio = difflib.SequenceMatcher(None, n1, n2).ratio()
        a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        candidates.append({
            "id": b["id"],
            "eski_ad": b["kulup_adi"],
            "il": b["il"],
            "yaris_sayisi": b["toplam_yaris_sayisi"],
            "benzerlik": f"{seq_ratio:.3f}",
            "ortak_sporcu": shared,
            "okul_mu": a["okul_mu"],
            "fark_kelimeler": " ".join(sorted(sym_diff)),
            "islem": f"BIRLESTIR_ORTAK_SPORCU_{args.min_shared}",
            "hedef_id": a["id"],
            "hedef_ad": a["kulup_adi"],
            "hedef_yaris_sayisi": a["toplam_yaris_sayisi"],
        })

    candidates.sort(key=lambda x: (-x["ortak_sporcu"], -float(x["benzerlik"]), -x["hedef_yaris_sayisi"]))
    by_src = {}
    for c in candidates:
        if c["id"] not in by_src:
            by_src[c["id"]] = c
    selected = sorted(by_src.values(), key=lambda x: (-x["ortak_sporcu"], x["id"]))

    for item in selected:
        seen_c = {item["id"]}
        cur_hid = item["hedef_id"]
        while cur_hid in by_src and cur_hid not in seen_c:
            seen_c.add(cur_hid)
            cur_hid = by_src[cur_hid]["hedef_id"]
        if cur_hid != item["hedef_id"] and cur_hid in clubs:
            item["hedef_id"] = cur_hid
            item["hedef_ad"] = clubs[cur_hid]["kulup_adi"]
            item["hedef_yaris_sayisi"] = clubs[cur_hid]["toplam_yaris_sayisi"]

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_4_ortak_sporcu_{args.min_shared}_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi", "benzerlik", "ortak_sporcu",
                "okul_mu", "fark_kelimeler", "islem", "hedef_id", "hedef_ad", "hedef_yaris_sayisi",
            ],
        )
        writer.writeheader()
        writer.writerows(selected)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} (min_shared={args.min_shared})")
    print(f"Toplam birlestirilecek kayit: {len(selected)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for item in selected:
                merge_club(cur, item["id"], item["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
