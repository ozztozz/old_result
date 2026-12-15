# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.2: Kademeli Fuzzy Eşleştirme (%95+ ve %90-%94) (Salt-Okunur)

Kurallar:
- Aynı okul_mu (1 ile 1, 0 ile 0)
- Aynı il (ikisi de doluysa eşit olmalı; ikisi de boş olan okullar hariç)
- Aynı sayısal kodlar (75. Yıl, 100. Yıl, 19 Mayıs vb.)
- Okul kademesi (İlkokulu/Ortaokulu/Lisesi) filtresi aranmaz (daha geniş eşleşme)
- Ortak sporcu sayısı (yaris_sonuclari üzerinden) çapraz doğrulama sinyali olarak eklenir.
"""
import csv
import difflib
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

SKIP_WORDS = ("ferdi", "karmasi", "olmp", "tohm", "thom", "unattached")


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def norm_base(name: str) -> str:
    s = tr_fold(name or "")
    s = re.sub(r"[.\-,/()'\"]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def numbers_in(name: str):
    return tuple(re.findall(r"\d+", name))


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Ortak sporcu kontrolü için kulup_id -> set(sporcu_id)
    club_athletes = defaultdict(set)
    for r in conn.execute(
        "SELECT DISTINCT kulup_id, sporcu_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND sporcu_id IS NOT NULL"
    ).fetchall():
        club_athletes[r["kulup_id"]].add(r["sporcu_id"])

    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi
            FROM kulupler
            ORDER BY id
            """
        ).fetchall()
        if "*" not in r["kulup_adi"]
        and not any(w in tr_fold(r["kulup_adi"]) for w in SKIP_WORDS)
    ]

    # (okul_mu, il_veya_BOS, ilk_4_karakter) bloklaması ile hızlı karşılaştırma
    buckets = defaultdict(list)
    for r in rows:
        nb = norm_base(r["kulup_adi"])
        if len(nb) < 5:
            continue
        il_k = tr_lower(r["il"] or "BOS")
        buckets[(r["okul_mu"], il_k, nb[:4])].append((r, nb))

    seen = set()
    report_rows = []

    for (okul_mu, il_k, prefix), items in buckets.items():
        if il_k == "bos" and okul_mu == 1:
            continue
        m = len(items)
        if m < 2:
            continue
        for i in range(m):
            r1, n1 = items[i]
            for j in range(i + 1, m):
                r2, n2 = items[j]
                if n1 == n2:
                    continue
                if numbers_in(n1) != numbers_in(n2):
                    continue
                ratio = difflib.SequenceMatcher(None, n1, n2).ratio()
                if ratio < 0.90:
                    continue

                a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
                pk = (b["id"], a["id"])
                if pk in seen:
                    continue
                seen.add(pk)

                bant = "BANT_95_PLUS" if ratio >= 0.95 else "BANT_90_94"
                shared_ath = len(club_athletes[a["id"]] & club_athletes[b["id"]])

                report_rows.append({
                    "bant": bant,
                    "benzerlik": f"{ratio:.3f}",
                    "ortak_sporcu": shared_ath,
                    "okul_mu": okul_mu,
                    "kaynak_id": b["id"],
                    "kaynak_ad": b["kulup_adi"],
                    "kaynak_il": b["il"] or "",
                    "kaynak_yaris": b["toplam_yaris_sayisi"],
                    "hedef_id": a["id"],
                    "hedef_ad": a["kulup_adi"],
                    "hedef_il": a["il"] or "",
                    "hedef_yaris": a["toplam_yaris_sayisi"],
                })

    report_rows.sort(key=lambda x: (-float(x["benzerlik"]), -x["ortak_sporcu"], x["kaynak_id"]))
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_4_d_2_fuzzy_dry_run.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "bant", "benzerlik", "ortak_sporcu", "okul_mu",
                "kaynak_id", "kaynak_ad", "kaynak_il", "kaynak_yaris",
                "hedef_id", "hedef_ad", "hedef_il", "hedef_yaris",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    b95 = sum(1 for r in report_rows if r["bant"] == "BANT_95_PLUS")
    b90 = sum(1 for r in report_rows if r["bant"] == "BANT_90_94")
    print(f"Toplam aday cift: {len(report_rows)} (BANT_95_PLUS={b95}, BANT_90_94={b90})")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
