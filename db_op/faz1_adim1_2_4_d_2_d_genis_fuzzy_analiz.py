# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.2.d: Genişletilmiş Fuzzy Analizi (Salt-Okunur)

İki kademeyi tarar:
1. BANT_90_94_SPORCU_0: Aynı il + Aynı okul_mu + Okul kademesi korumalı + %90-%94 (ortak_sporcu = 0)
2. BANT_85_89_ORTAK_SPORCU: Aynı il + Aynı okul_mu + Okul kademesi korumalı + Ortak sporcu >= 1 + %85-%89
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
SCHOOL_LEVELS = ("ilkokulu", "ortaokulu", "lisesi", "anaokulu", "ilkogretim")


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def norm_base(name: str) -> str:
    s = tr_fold(name or "")
    s = re.sub(r"[.\-,/()'\"]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def numbers_in(name: str):
    return tuple(re.findall(r"\d+", name))


def school_level(name: str) -> str:
    nf = tr_fold(name)
    for w in SCHOOL_LEVELS:
        if w in nf:
            return w
    return ""


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    club_athletes = defaultdict(set)
    for r in conn.execute(
        "SELECT DISTINCT kulup_id, sporcu_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND sporcu_id IS NOT NULL"
    ).fetchall():
        club_athletes[r["kulup_id"]].add(r["sporcu_id"])

    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler ORDER BY id"
        ).fetchall()
        if "*" not in r["kulup_adi"]
        and r["il"]
        and not any(w in tr_fold(r["kulup_adi"]) for w in SKIP_WORDS)
    ]

    buckets = defaultdict(list)
    for r in rows:
        nb = norm_base(r["kulup_adi"])
        if len(nb) < 5:
            continue
        buckets[(r["okul_mu"], tr_lower(r["il"]), nb[:4])].append((r, nb))

    seen = set()
    report_rows = []

    for (okul_mu, il_k, prefix), items in buckets.items():
        m = len(items)
        if m < 2:
            continue
        for i in range(m):
            r1, n1 = items[i]
            for j in range(i + 1, m):
                r2, n2 = items[j]
                if n1 == n2 or numbers_in(n1) != numbers_in(n2):
                    continue
                lv1, lv2 = school_level(r1["kulup_adi"]), school_level(r2["kulup_adi"])
                if lv1 and lv2 and lv1 != lv2:
                    continue
                ratio = difflib.SequenceMatcher(None, n1, n2).ratio()
                if ratio < 0.85:
                    continue
                shared = len(club_athletes[r1["id"]] & club_athletes[r2["id"]])
                if ratio >= 0.90 and shared == 0:
                    bant = "BANT_90_94_SPORCU_0"
                elif 0.85 <= ratio < 0.90 and shared >= 1:
                    bant = "BANT_85_89_ORTAK_SPORCU"
                else:
                    continue

                a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
                pk = (b["id"], a["id"])
                if pk in seen:
                    continue
                seen.add(pk)

                report_rows.append({
                    "bant": bant,
                    "benzerlik": f"{ratio:.3f}",
                    "ortak_sporcu": shared,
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

    report_rows.sort(key=lambda x: (x["bant"], -float(x["benzerlik"]), x["kaynak_id"]))
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_4_d_2_d_genis_fuzzy_dry_run.csv"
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

    c1 = sum(1 for r in report_rows if r["bant"] == "BANT_90_94_SPORCU_0")
    c2 = sum(1 for r in report_rows if r["bant"] == "BANT_85_89_ORTAK_SPORCU")
    print(f"Toplam aday cift: {len(report_rows)} (BANT_90_94_SPORCU_0={c1}, BANT_85_89_ORTAK_SPORCU={c2})")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
