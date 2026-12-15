# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.5 (Analiz): Yüksek Ortak Sporcu (>= 5) + Genişletilmiş Benzerlik

Kurallar:
- Aynı okul_mu, aynı dolu il, aynı sayısal kodlar, okul kademesi korumalı
- Ortak sporcu >= 5
- %100 kelime kapsamı ve SAFE_EXTRA_TOKENS kısıtı KALDIRILDI
- En az 1 ortak anlamlı kelime (veya difflib >= 0.50)

Salt-okunur analiz betiğidir (--dry-run).
"""
import csv
import difflib
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold
from faz1_adim1_2_4_d_3_ortak_sporcu_temizle import (
    PROVINCES,
    SKIP_WORDS,
    norm_base,
    numbers_in,
    school_level,
    tr_lower,
)

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

GENERIC_TOKENS = PROVINCES | {
    "ozel", "koleji", "kolej", "okullari", "okulu", "ilkokulu", "ortaokulu", "lisesi",
    "anadolu", "fen", "vakfi", "egitim", "kurumlari", "kurumu", "kampusu", "yerleskesi",
    "spor", "kulubu", "kulub", "dernegi", "genclik", "ve", "yuzme", "su", "sporlari",
    "il", "mudurlugu", "hizmetleri", "belediyesi", "belediye", "belediyespor",
    "büyüksehir", "buyuksehir", "universitesi",
}


def main():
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
        if shared < 5:
            continue
        r1, r2 = clubs[id1], clubs[id2]
        n1, n2 = norm_base(r1["kulup_adi"]), norm_base(r2["kulup_adi"])
        if numbers_in(n1) != numbers_in(n2):
            continue
        lv1, lv2 = school_level(r1["kulup_adi"]), school_level(r2["kulup_adi"])
        if lv1 and lv2 and lv1 != lv2:
            continue

        t1, t2 = set(n1.split()), set(n2.split())
        common_all = t1 & t2
        common_meaningful = common_all - GENERIC_TOKENS
        seq_ratio = difflib.SequenceMatcher(None, n1, n2).ratio()

        if not common_meaningful and seq_ratio < 0.55:
            continue

        a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        candidates.append({
            "id": b["id"],
            "eski_ad": b["kulup_adi"],
            "il": b["il"],
            "yaris_sayisi": b["toplam_yaris_sayisi"],
            "benzerlik": f"{seq_ratio:.3f}",
            "ortak_sporcu": shared,
            "okul_mu": a["okul_mu"],
            "ortak_kelimeler": " ".join(sorted(common_meaningful)),
            "hedef_id": a["id"],
            "hedef_ad": a["kulup_adi"],
            "hedef_yaris_sayisi": a["toplam_yaris_sayisi"],
        })

    candidates.sort(key=lambda x: (-x["ortak_sporcu"], -float(x["benzerlik"]), -x["hedef_yaris_sayisi"]))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_4_d_5_yuksek_ortak_genis_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi", "benzerlik", "ortak_sporcu",
                "okul_mu", "ortak_kelimeler", "hedef_id", "hedef_ad", "hedef_yaris_sayisi",
            ],
        )
        writer.writeheader()
        writer.writerows(candidates)

    print(f"Toplam aday cift (ortak_sporcu >= 5): {len(candidates)}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
