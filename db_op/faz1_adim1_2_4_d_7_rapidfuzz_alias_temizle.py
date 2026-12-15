# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.7: Ortak Sporcu Anahtarlı Token-Sort (>= 0.85) & Kurum Alias Temizliği

Kurallar:
- Ortak sporcu >= 1 (ters indeks)
- Aynı okul_mu, aynı sayısal kodlar, okul kademesi korumalı
- Kurum Alias Sözlüğü (FMV, TED, ODTÜ, İTÜ, İBB, GSİM, BBSK, TSYD, VKV, TVO, TDİ, PEV, OMÜ vb.)
- token_sort >= 0.85 (veya alias_kullanildi == True ve token_set >= 0.95 & ortak_sporcu >= 5)
- Okul kayıtlarında (okul_mu == 1) farklı dolu il varsa birleştirme yapılmaz (zincir/devlet okulu koruması).
- Farklı kulüp çiftleri (EXCLUDE_PAIRS) hariç tutulur.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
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
    SKIP_WORDS,
    norm_base,
    numbers_in,
    school_level,
    tr_lower,
)
from faz1_adim1_2_4_d_7_rapidfuzz_alias_analiz import (
    apply_aliases,
    token_set_ratio,
    token_sort_ratio,
)

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

EXCLUDE_PAIRS: set[frozenset[int]] = {
    frozenset({6997, 6995}),   # Anabilim Ümraniye != Anabilim Sancaktepe
    frozenset({14299, 7383}),  # Denizli PEV Kolej != Özel Denizli Koleji
    frozenset({14607, 13919}), # Balıkesir GSİM != DSİ Balıkesir
    frozenset({14594, 10562}), # Gaziantep GSİM != Gaziantep İmer Gençlik
    frozenset({3531, 3408}),   # İTÜ Geliştirme Vakfı Okulları SK != İTÜ Spor Kulübü
    frozenset({796, 869}),     # Ankara Gazi Üniversitesi SK != Ankara Üniversitesi SK
    frozenset({6625, 3982}),   # Yıldızlar YK Kocaeli != Kocaeli YK
    frozenset({13780, 3982}),  # Yıldızlar YK != Kocaeli YK
    frozenset({15363, 12913}), # Bilfen (İstanbul) != Adana Bilfen Koleji SK (Adana)
    frozenset({2711, 2743}),   # Gaziantep Belediye != Gaziantep Şehitkamil Belediye
    frozenset({2789, 4532}),   # Gençlerbirliği SK (Ankara) != Mersin Gençlerbirliği SK
    frozenset({5369, 5381}),   # Sakarya Atlantis Su Sporları != Sakarya Su Sporları
    frozenset({5932, 7062}),   # Ted Antalya Koleji != Özel Antalya Koleji
    frozenset({13091, 13149}), # Pamukkale (İzmir) != Pamukkale YK
    frozenset({3200, 3622}),   # İda SK != İçdaş SK
    frozenset({7535, 8018}),   # Özel Genç Ufuk AL != Özel Ufuk Çizgisi AL
    frozenset({3852, 3870}),   # Kayseri Kale Yüzme SK != Kayseri Yüzme SK
    frozenset({7050, 7062}),   # Özel Antalya Doğa Koleji != Özel Antalya Koleji
    frozenset({7057, 7241}),   # Özel Antalya Final != Özel Bilfen Antalya
    frozenset({9774, 6028}),   # Tekirdağ Ata Yüzme != Tekirdağ Yüzme
    frozenset({10012, 10005}), # Ted Trabzon != Özel Trabzon Uğur
    frozenset({15693, 145}),   # Özel İzmir Ortaokulu != İzmir İTÜ GV Özel İzmir Ortaokulu
    frozenset({16892, 7554}),  # Özel Etlik Sınav != Özel Güneşli Sınav
    frozenset({26069, 635}),   # Alanya Feyzi Alaettinoğlu != Alanya Nimet Alaettinoğlu
    frozenset({4445, 25681}),  # Mehmet Akif İnan İlkokulu != Mehmet Akif İlköukulu
    frozenset({9001, 5631}),   # Nova Yüzme Akademi != Sivas Yüzme Akademi
    frozenset({11886, 7318}),  # Mudanya Özel Bahçeşehir != Özel Bursa Bahçeşehir
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--min-shared", type=int, default=5)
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
                pair_shared[(clist[i], clist[j])] += 1

    candidates = []
    for (id1, id2), shared in pair_shared.items():
        if shared < args.min_shared:
            continue
        if frozenset({id1, id2}) in EXCLUDE_PAIRS:
            continue
        r1, r2 = clubs[id1], clubs[id2]
        same_il = bool(r1["il"] and r2["il"] and tr_lower(r1["il"]) == tr_lower(r2["il"]))
        both_il_filled = bool(r1["il"] and r2["il"])

        # Okullarda farklı dolu il varsa birleştirme (zincir/devlet okulu koruması)
        if r1["okul_mu"] == 1 and both_il_filled and not same_il:
            continue
        if shared < 3 and not same_il:
            continue

        n1, n2 = norm_base(r1["kulup_adi"]), norm_base(r2["kulup_adi"])
        if numbers_in(n1) != numbers_in(n2):
            continue
        lv1, lv2 = school_level(r1["kulup_adi"]), school_level(r2["kulup_adi"])
        if lv1 and lv2 and lv1 != lv2:
            continue

        a1, ch1 = apply_aliases(n1)
        a2, ch2 = apply_aliases(n2)
        t_sort = token_sort_ratio(a1, a2)
        t_set = token_set_ratio(a1, a2)

        if not (
            t_sort >= 0.85
            or ((ch1 or ch2) and t_set >= 0.95 and shared >= 5)
        ):
            continue

        a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        candidates.append({
            "id": b["id"],
            "eski_ad": b["kulup_adi"],
            "eski_il": b["il"] or "",
            "yaris_sayisi": b["toplam_yaris_sayisi"],
            "ortak_sporcu": shared,
            "okul_mu": a["okul_mu"],
            "token_sort": f"{t_sort:.3f}",
            "token_set": f"{t_set:.3f}",
            "alias_kullanildi": "EVET" if (ch1 or ch2) else "HAYIR",
            "islem": "BIRLESTIR_TOKEN_ALIAS",
            "hedef_id": a["id"],
            "hedef_ad": a["kulup_adi"],
            "hedef_il": a["il"] or "",
            "hedef_yaris_sayisi": a["toplam_yaris_sayisi"],
        })

    candidates.sort(key=lambda x: (-x["ortak_sporcu"], -float(x["token_sort"]), -x["hedef_yaris_sayisi"]))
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
            item["hedef_il"] = clubs[cur_hid]["il"] or ""
            item["hedef_yaris_sayisi"] = clubs[cur_hid]["toplam_yaris_sayisi"]

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_7_rapidfuzz_alias_{args.min_shared}_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "eski_il", "yaris_sayisi", "ortak_sporcu", "okul_mu",
                "token_sort", "token_set", "alias_kullanildi", "islem",
                "hedef_id", "hedef_ad", "hedef_il", "hedef_yaris_sayisi",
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
