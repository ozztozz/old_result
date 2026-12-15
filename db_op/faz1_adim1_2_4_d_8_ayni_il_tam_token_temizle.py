# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.8.a: Aynı İl & Okul İçinde Alias + Kelime Sırası Tam Eşleşme (token_sort == 1.000)

Kurallar:
- Aynı dolu il & aynı okul_mu
- Aynı sayısal kodlar, okul kademesi korumalı
- Kurum Alias Sözlüğü (apply_aliases) sonrası kelime sırasından bağımsız birebir eşitlik (token_sort == 1.000)
- Her kaynak id tekil + zincirleme hedef kontrolü.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold
from faz1_adim1_2_1_gurultu_noktalama import merge_club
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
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

    buckets = defaultdict(list)
    for cid, c in clubs.items():
        n = norm_base(c["kulup_adi"])
        a, _ = apply_aliases(n)
        sa = " ".join(sorted(a.split()))
        key = (tr_lower(c["il"]), c["okul_mu"], sa, numbers_in(n), school_level(c["kulup_adi"]))
        buckets[key].append(cid)

    selected = []
    by_src = {}
    for key, cids in buckets.items():
        if len(cids) < 2:
            continue
        group = sorted([clubs[cid] for cid in cids], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        target = group[0]
        for src in group[1:]:
            row = {
                "id": src["id"],
                "eski_ad": src["kulup_adi"],
                "il": src["il"],
                "yaris_sayisi": src["toplam_yaris_sayisi"],
                "okul_mu": target["okul_mu"],
                "islem": "BIRLESTIR_AYNI_IL_TOKEN_100",
                "hedef_id": target["id"],
                "hedef_ad": target["kulup_adi"],
                "hedef_yaris_sayisi": target["toplam_yaris_sayisi"],
            }
            selected.append(row)
            by_src[src["id"]] = row

    selected.sort(key=lambda x: (-x["hedef_yaris_sayisi"], x["id"]))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_8_ayni_il_tam_token_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi", "okul_mu",
                "islem", "hedef_id", "hedef_ad", "hedef_yaris_sayisi",
            ],
        )
        writer.writeheader()
        writer.writerows(selected)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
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
