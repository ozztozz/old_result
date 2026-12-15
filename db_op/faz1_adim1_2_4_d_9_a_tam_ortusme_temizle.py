# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.9.a: < 20 Sporculu Kulüplerde %100 Sporcu Örtüşmesi (Kademe 1)

Kurallar:
- Kaynak kulüp sporcu sayısı: 2 <= sporcu < 20
- Aynı okul_mu ve ortak_sporcu == kaynak_sporcu (%100 örtüşme)
- İsim benzerliği >= 0.75 (farklı okul/kulüp çiftleri hariç) VEYA doğrulanmış kısaltma çifti (BSYK, ANKÜN, PYA, ESSK, İBB, TDİ vb.)
- Okullarda (okul_mu == 1) farklı ildeki jenerik/zincir okul çakışmaları (EXCLUDE_PAIRS) hariç tutulur.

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
from faz1_adim1_2_4_d_3_ortak_sporcu_temizle import PROVINCES, SKIP_WORDS, norm_base

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

VERIFIED_ABBR_PAIRS = {
    (12369, 1662),   # BSYK -> Burak Sezgin Yüzme Kulübü Derneği (10/10)
    (329, 869),      # ANKÜN -> Ankara Üniversitesi Spor Kulübü (9/9)
    (12355, 3391),   # PYA Spor Kulübü -> İstanbul Performans Yüzme Spor Kulübü (8/8)
    (23727, 3182),   # İstanbul Büyük Şehir Belediye -> İBB Spor Kulübü (7/7)
    (13265, 3263),   # KENDERUN YÜZME İH -> İskenderun Yüzme İhtisas Spor Kulübü (6/6)
    (13944, 13356),  # IŞIKKENT SPOR KUL Ü BÜ -> Işıkkent (6/6)
    (24568, 26278),  # Özel Gaziemir Modern -> Özel Gaziemir Modern Bilimler Akademisi Fen Lisesi (5/5)
    (15649, 2445),   # Essk-Eskişehir -> Eskişehir Su Sporları Kulübü Derneği (3/3)
    (13358, 13079),  # Türkiye Denizcilik İşlt. -> TDİ (3/3)
    (4265, 5321),    # Macedonia Swim Team -> SWIMMING FEDERATION NORTH MACEDONIA (3/3)
    (15123, 15078),  # SC STEP GIRLS 14 -> STEP (3/3)
    (13160, 14291),  # KKTC Yakındoğu -> Yakın Doğu Üniversitesi Kıbrıs (4/4)
    (15657, 8144),   # "İst.Kadiköy, Özel Çevre Ortaokulu" -> Özel Çevre Koleji (14/14)
}

EXCLUDE_PAIRS = {
    frozenset({17500, 4987}),   # Özak Yüzme != Orca Yüzme
    frozenset({12024, 7710}),   # Özel Yalova Uğur != Özel Kurtköy Uğur
    frozenset({7535, 8018}),    # Özel Genç Ufuk != Özel Ufuk Çizgisi
    frozenset({21690, 628}),    # Fatih Sultan Mehmet (Samsun) != Alanya Fatih Sultan Mehmet
    frozenset({21031, 4683}),   # Murat Hüdavendigar (İstanbul) != Murat Hüdavendigar (Bilecik)
    frozenset({18829, 18819}),  # Yıldızkent Borsa İstanbul (İstanbul vs Erzurum? - kontrol)
    frozenset({24397, 6256}),   # SM5 Türkiye != Türkiye
    frozenset({16270, 12973}),  # Gençlik Hizmetleri (İstanbul) != Kayseri Gençlik Hizmetleri
    frozenset({15194, 2000}),   # Denizli Performans != Denizli Olimpik
    frozenset({229, 6187}),     # 32 Net Yüzme != Trabzon Yüzme
    frozenset({8891, 8573}),    # Şehit Serdar Albayrak AL != Şehit Feramil Ferhat Kaya AL
}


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

    best_for_src = {}
    for (id1, id2), shared in pair_shared.items():
        s1, s2 = len(club_athletes[id1]), len(club_athletes[id2])
        for src_id, src_cnt, dst_id, dst_cnt in ((id1, s1, id2, s2), (id2, s2, id1, s1)):
            if src_cnt < 2 or src_cnt >= 20 or shared != src_cnt:
                continue
            if frozenset({src_id, dst_id}) in EXCLUDE_PAIRS:
                continue
            if (dst_cnt, clubs[dst_id]["toplam_yaris_sayisi"], -dst_id) <= (
                src_cnt, clubs[src_id]["toplam_yaris_sayisi"], -src_id
            ):
                continue
            name_sim = difflib.SequenceMatcher(
                None, norm_base(clubs[src_id]["kulup_adi"]), norm_base(clubs[dst_id]["kulup_adi"])
            ).ratio()
            if name_sim < 0.75 and (src_id, dst_id) not in VERIFIED_ABBR_PAIRS:
                continue
            cand = (shared, name_sim, dst_cnt, dst_id)
            if src_id not in best_for_src or cand > best_for_src[src_id]:
                best_for_src[src_id] = cand

    selected = []
    by_src = {}
    for src_id, (shared, name_sim, dst_cnt, dst_id) in best_for_src.items():
        src, dst = clubs[src_id], clubs[dst_id]
        row = {
            "id": src["id"],
            "eski_ad": src["kulup_adi"],
            "eski_il": src["il"] or "",
            "okul_mu": src["okul_mu"],
            "kaynak_sporcu": shared,
            "ortak_sporcu": shared,
            "isim_benzerlik": f"{name_sim:.3f}",
            "islem": "BIRLESTIR_HAVUZ_100",
            "hedef_id": dst["id"],
            "hedef_ad": dst["kulup_adi"],
            "hedef_il": dst["il"] or "",
            "hedef_sporcu": dst_cnt,
        }
        selected.append(row)
        by_src[src["id"]] = row

    for item in selected:
        seen_c = {item["id"]}
        cur_hid = item["hedef_id"]
        while cur_hid in by_src and cur_hid not in seen_c:
            seen_c.add(cur_hid)
            cur_hid = by_src[cur_hid]["hedef_id"]
        if cur_hid != item["hedef_id"] and cur_hid in clubs:
            item["hedef_id"] = cur_hid
            item["hedef_ad"] = clubs[cur_hid]["kulup_adi"]
            item["hedef_il"] = clubs[cur_hid]["il"] or ""
            item["hedef_sporcu"] = len(club_athletes[cur_hid])

    selected.sort(key=lambda x: (-x["ortak_sporcu"], -float(x["isim_benzerlik"]), x["id"]))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_9_a_tam_ortusme_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "eski_il", "okul_mu",
                "kaynak_sporcu", "ortak_sporcu", "isim_benzerlik",
                "islem", "hedef_id", "hedef_ad", "hedef_il", "hedef_sporcu",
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
