# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.8 (Analiz): Ortak Sporcusu Olmasa Bile Aynı İl & Okul İçinde Yüksek Token-Sort (>= 0.90) + Alias

Kurallar:
- Aynı dolu il & aynı okul_mu
- Aynı sayısal kodlar, okul kademesi korumalı
- Kurum Alias Sözlüğü (apply_aliases) sonrası token_sort >= 0.90
- Ortak sporcu sayısı da bilgi amaçlı rapora yazılır.

Salt-okunur analiz betiğidir.
"""
import csv
import difflib
import sqlite3
import sys
from collections import defaultdict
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
from faz1_adim1_2_4_d_7_rapidfuzz_alias_analiz import apply_aliases

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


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

    # Bilgi amaçlı ortak sporcu sayacı
    club_athletes = defaultdict(set)
    for r in conn.execute(
        "SELECT DISTINCT sporcu_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND sporcu_id IS NOT NULL"
    ).fetchall():
        cid = r["kulup_id"]
        if cid in clubs:
            club_athletes[cid].add(r["sporcu_id"])

    buckets = defaultdict(list)
    precomp = {}
    for cid, c in clubs.items():
        n = norm_base(c["kulup_adi"])
        a, ch = apply_aliases(n)
        sa = " ".join(sorted(a.split()))
        precomp[cid] = (
            sa,
            ch,
            numbers_in(n),
            school_level(c["kulup_adi"]),
        )
        buckets[(tr_lower(c["il"]), c["okul_mu"])].append(cid)

    rows_out = []
    for (il_k, okul_k), cids in buckets.items():
        m = len(cids)
        for i in range(m):
            id1 = cids[i]
            sa1, ch1, num1, lv1 = precomp[id1]
            for j in range(i + 1, m):
                id2 = cids[j]
                sa2, ch2, num2, lv2 = precomp[id2]
                if num1 != num2:
                    continue
                if lv1 and lv2 and lv1 != lv2:
                    continue
                if abs(len(sa1) - len(sa2)) > max(4, int(0.18 * max(len(sa1), len(sa2)))):
                    continue
                sm = difflib.SequenceMatcher(None, sa1, sa2)
                if sm.quick_ratio() < 0.88:
                    continue
                ratio = sm.ratio()
                if ratio < 0.90:
                    continue

                r1, r2 = clubs[id1], clubs[id2]
                shared = len(club_athletes[id1] & club_athletes[id2])
                a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
                rows_out.append({
                    "id": b["id"],
                    "eski_ad": b["kulup_adi"],
                    "il": b["il"],
                    "yaris_sayisi": b["toplam_yaris_sayisi"],
                    "okul_mu": a["okul_mu"],
                    "token_sort": f"{ratio:.3f}",
                    "ortak_sporcu": shared,
                    "alias_kullanildi": "EVET" if (ch1 or ch2) else "HAYIR",
                    "hedef_id": a["id"],
                    "hedef_ad": a["kulup_adi"],
                    "hedef_yaris_sayisi": a["toplam_yaris_sayisi"],
                })

    rows_out.sort(key=lambda x: (-float(x["token_sort"]), -x["ortak_sporcu"], -x["hedef_yaris_sayisi"]))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_4_d_8_ayni_il_yuksek_benzerlik_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi", "okul_mu",
                "token_sort", "ortak_sporcu", "alias_kullanildi",
                "hedef_id", "hedef_ad", "hedef_yaris_sayisi",
            ],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Toplam aday cift (token_sort >= 0.90): {len(rows_out)}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
