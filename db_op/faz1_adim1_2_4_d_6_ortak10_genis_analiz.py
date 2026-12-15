# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.6 (Analiz): Ortak Sporcu >= 10 + Genişletilmiş Benzerlik

İki grup halinde incelenir:
- Grup A: Aynı il & okul_mu, ortak_sporcu >= 10, ortak kelime (GENERIC dahil) >= 1 veya kısaltma/benzerlik >= 0.50
- Grup B: Farklı/boş il (veya farklı okul_mu), ortak_sporcu >= 10, benzerlik >= 0.60

Salt-okunur analiz betiğidir.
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

STOP_ONLY = {"spor", "kulubu", "kulub", "dernegi", "ve", "il", "ozel"}


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler"
        ).fetchall()
        if "*" not in r["kulup_adi"]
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
            for j in range(i + 1, len(clist)):
                pair_shared[(clist[i], clist[j])] += 1

    rows_out = []
    for (id1, id2), shared in pair_shared.items():
        if shared < 10:
            continue
        r1, r2 = clubs[id1], clubs[id2]
        n1, n2 = norm_base(r1["kulup_adi"]), norm_base(r2["kulup_adi"])
        if numbers_in(n1) != numbers_in(n2):
            continue
        lv1, lv2 = school_level(r1["kulup_adi"]), school_level(r2["kulup_adi"])
        if lv1 and lv2 and lv1 != lv2:
            continue

        same_il = bool(r1["il"] and r2["il"] and tr_lower(r1["il"]) == tr_lower(r2["il"]))
        same_okul = r1["okul_mu"] == r2["okul_mu"]
        seq_ratio = difflib.SequenceMatcher(None, n1, n2).ratio()

        t1 = set(n1.split()) - STOP_ONLY
        t2 = set(n2.split()) - STOP_ONLY
        common_non_stop = t1 & t2

        if same_il and same_okul:
            if not common_non_stop and seq_ratio < 0.55:
                continue
            grup = "A_AYNI_IL_OKUL"
        else:
            if seq_ratio < 0.60 and not (len(common_non_stop) >= 2):
                continue
            grup = "B_FARKLI_IL_VEYA_OKUL"

        a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        rows_out.append({
            "grup": grup,
            "id": b["id"],
            "eski_ad": b["kulup_adi"],
            "eski_il": b["il"] or "",
            "eski_okul": b["okul_mu"],
            "yaris_sayisi": b["toplam_yaris_sayisi"],
            "benzerlik": f"{seq_ratio:.3f}",
            "ortak_sporcu": shared,
            "ortak_kelime": " ".join(sorted(common_non_stop)),
            "hedef_id": a["id"],
            "hedef_ad": a["kulup_adi"],
            "hedef_il": a["il"] or "",
            "hedef_okul": a["okul_mu"],
            "hedef_yaris_sayisi": a["toplam_yaris_sayisi"],
        })

    rows_out.sort(key=lambda x: (x["grup"], -x["ortak_sporcu"], -float(x["benzerlik"])))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_4_d_6_ortak10_genis_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "grup", "id", "eski_ad", "eski_il", "eski_okul", "yaris_sayisi",
                "benzerlik", "ortak_sporcu", "ortak_kelime",
                "hedef_id", "hedef_ad", "hedef_il", "hedef_okul", "hedef_yaris_sayisi",
            ],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    ga = sum(1 for r in rows_out if r["grup"] == "A_AYNI_IL_OKUL")
    gb = sum(1 for r in rows_out if r["grup"] == "B_FARKLI_IL_VEYA_OKUL")
    print(f"Toplam aday cift (ortak_sporcu >= 10): {len(rows_out)} (Grup A: {ga}, Grup B: {gb})")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
