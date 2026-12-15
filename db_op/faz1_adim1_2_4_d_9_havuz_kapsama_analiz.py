# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.9 (Analiz): < 20 Sporculu Kulüplerde Sporcu Havuzu Örtüşme Analizi

Kademeler (kaynak kulüp sporcu sayısı < 20, aynı okul_mu):
- Kademe 1: %100 örtüşen (ortak_sporcu == kaynak_sporcu_sayisi)
- Kademe 2: %80 - %99.9 örtüşen
- Kademe 3: %50 - %79.9 örtüşen

Not: Tek sporculu (sporcu_sayisi == 1) kulüpler transfer gürültüsü oluşturabildiği için
raporda hem `sporcu >= 2` hem `sporcu == 1` sayıları ayrı ayrı özetlenir.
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
from faz1_adim1_2_4_d_3_ortak_sporcu_temizle import PROVINCES, SKIP_WORDS, norm_base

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
        and not any(w in tr_fold(r["kulup_adi"]) for w in SKIP_WORDS)
        and tr_fold(r["kulup_adi"]).strip() not in PROVINCES
    }

    club_athletes = defaultdict(set)
    ath_clubs = defaultdict(set)
    for r in conn.execute(
        "SELECT DISTINCT sporcu_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND sporcu_id IS NOT NULL"
    ).fetchall():
        cid, sid = r["kulup_id"], r["sporcu_id"]
        if cid in clubs:
            club_athletes[cid].add(sid)
            ath_clubs[sid].add(cid)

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
                pair_shared[(clist[i], clist[j])] += 1

    # Her küçük kulüp (< 20 sporcu) için en yüksek örtüşen hedefi bul
    best_for_src = {}
    for (id1, id2), shared in pair_shared.items():
        s1 = len(club_athletes[id1])
        s2 = len(club_athletes[id2])
        for src_id, src_cnt, dst_id, dst_cnt in (
            (id1, s1, id2, s2),
            (id2, s2, id1, s1),
        ):
            if src_cnt == 0 or src_cnt >= 20:
                continue
            # Hedef kulüp daha büyük veya aynı büyüklükte olsun
            if (dst_cnt, clubs[dst_id]["toplam_yaris_sayisi"], -dst_id) <= (
                src_cnt, clubs[src_id]["toplam_yaris_sayisi"], -src_id
            ):
                continue
            ratio = shared / src_cnt
            if ratio < 0.50:
                continue
            name_sim = difflib.SequenceMatcher(
                None, norm_base(clubs[src_id]["kulup_adi"]), norm_base(clubs[dst_id]["kulup_adi"])
            ).ratio()
            cand = (ratio, shared, name_sim, dst_cnt, dst_id)
            if src_id not in best_for_src or cand > best_for_src[src_id]:
                best_for_src[src_id] = cand

    rows_out = []
    for src_id, (ratio, shared, name_sim, dst_cnt, dst_id) in best_for_src.items():
        src = clubs[src_id]
        dst = clubs[dst_id]
        src_cnt = len(club_athletes[src_id])
        if ratio >= 0.9999:
            kademe = "1_TAM_100"
        elif ratio >= 0.80:
            kademe = "2_YUZDE_80_99"
        else:
            kademe = "3_YUZDE_50_79"
        rows_out.append({
            "kademe": kademe,
            "id": src["id"],
            "eski_ad": src["kulup_adi"],
            "eski_il": src["il"] or "",
            "okul_mu": src["okul_mu"],
            "kaynak_sporcu": src_cnt,
            "ortak_sporcu": shared,
            "ortusme_orani": f"{ratio:.3f}",
            "isim_benzerlik": f"{name_sim:.3f}",
            "hedef_id": dst["id"],
            "hedef_ad": dst["kulup_adi"],
            "hedef_il": dst["il"] or "",
            "hedef_sporcu": dst_cnt,
        })

    rows_out.sort(key=lambda x: (x["kademe"], -int(x["ortak_sporcu"]), -float(x["isim_benzerlik"])))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_4_d_9_havuz_kapsama_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "kademe", "id", "eski_ad", "eski_il", "okul_mu",
                "kaynak_sporcu", "ortak_sporcu", "ortusme_orani", "isim_benzerlik",
                "hedef_id", "hedef_ad", "hedef_il", "hedef_sporcu",
            ],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    for k in ("1_TAM_100", "2_YUZDE_80_99", "3_YUZDE_50_79"):
        ge2 = sum(1 for r in rows_out if r["kademe"] == k and r["kaynak_sporcu"] >= 2)
        eq1 = sum(1 for r in rows_out if r["kademe"] == k and r["kaynak_sporcu"] == 1)
        print(f"{k}: sporcu>=2 -> {ge2}, sporcu==1 -> {eq1}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
