# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.2.e: Genişletilmiş Eşleşme + Ortak Sporcu Analizi (Salt-Okunur)

Ters indeks (sporcu_id -> kulup_id) üzerinden ortak sporcuya (ortak_sporcu >= 1) sahip
aynı il + aynı okul_mu çiftlerini ön ek kısıtı OLMADAN tarar ve
benzerlik >= %75 (veya kelime sırası/alt-küme token kesişimi >= %85) olanları raporlar.
"""
import csv
import difflib
import re
import sqlite3
import sys
from collections import Counter, defaultdict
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


def token_jaccard(n1: str, n2: str) -> float:
    s1 = set(n1.split())
    s2 = set(n2.split())
    if not s1 or not s2:
        return 0.0
    return len(s1 & s2) / min(len(s1), len(s2))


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
    }

    # sporcu_id -> set(kulup_id)
    ath_clubs = defaultdict(set)
    for r in conn.execute(
        "SELECT DISTINCT sporcu_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND sporcu_id IS NOT NULL"
    ).fetchall():
        cid = r["kulup_id"]
        if cid in clubs:
            ath_clubs[r["sporcu_id"]].add(cid)

    # Ortak sporcu çiftlerini say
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

    report_rows = []
    for (id1, id2), shared in pair_shared.items():
        r1, r2 = clubs[id1], clubs[id2]
        n1, n2 = norm_base(r1["kulup_adi"]), norm_base(r2["kulup_adi"])
        if numbers_in(n1) != numbers_in(n2):
            continue
        lv1, lv2 = school_level(r1["kulup_adi"]), school_level(r2["kulup_adi"])
        if lv1 and lv2 and lv1 != lv2:
            continue

        seq_ratio = difflib.SequenceMatcher(None, n1, n2).ratio()
        tok_overlap = token_jaccard(n1, n2)
        if seq_ratio < 0.75 and tok_overlap < 0.80:
            continue

        a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        if seq_ratio >= 0.85:
            bant = "BANT_85_89"
        elif seq_ratio >= 0.75:
            bant = "BANT_75_84"
        else:
            bant = "KELIME_KAPSAM_80"

        report_rows.append({
            "bant": bant,
            "benzerlik": f"{seq_ratio:.3f}",
            "kelime_kapsam": f"{tok_overlap:.2f}",
            "ortak_sporcu": shared,
            "okul_mu": a["okul_mu"],
            "kaynak_id": b["id"],
            "kaynak_ad": b["kulup_adi"],
            "il": b["il"],
            "kaynak_yaris": b["toplam_yaris_sayisi"],
            "hedef_id": a["id"],
            "hedef_ad": a["kulup_adi"],
            "hedef_yaris": a["toplam_yaris_sayisi"],
        })

    report_rows.sort(key=lambda x: (-float(x["benzerlik"]), -x["ortak_sporcu"], x["kaynak_id"]))
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_4_d_2_e_ortak_sporcu_genis_dry_run.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "bant", "benzerlik", "kelime_kapsam", "ortak_sporcu", "okul_mu",
                "kaynak_id", "kaynak_ad", "il", "kaynak_yaris",
                "hedef_id", "hedef_ad", "hedef_yaris",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    counts = Counter(r["bant"] for r in report_rows)
    print(f"Toplam aday cift: {len(report_rows)} -> {dict(counts)}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
