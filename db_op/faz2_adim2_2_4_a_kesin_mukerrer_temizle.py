# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.4.a: Kesin Mükerrer Sporcu Birleştirme (Tam Normalize + Token-Sort)

Kapsam:
- Maskeli sporcular ve Takım kayıtları hariç tutulur.
- dogum_yili ve cinsiyet dolu olanlar üzerinde:
  1. TAM_NORM: (norm_tr(sporcu_adi), dogum_yili, upper(cinsiyet)) birebir aynı gruplar.
  2. TOKEN_SORT: (sorted_tokens(norm_tr(sporcu_adi)), dogum_yili, upper(cinsiyet)) aynı gruplar
     (ters yazılmış SOYAD AD veya ikinci ad sırası farkları).
- Ana kayıt (master) seçimi:
  En çok Türkçe karakter içeren -> en çok yarış sonucu olan -> en küçük ID.
- Veri kaybı önleme:
  Silinecek kayıtlardaki dolu birincil_kulup_id / yas_dogum_yili ana kayıtta NULL ise aktarılır.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import math
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TR_CHARS = set("çğıöşüÇĞİÖŞÜ")


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I")
        .replace("ı", "I")
        .replace("Ş", "S")
        .replace("ş", "S")
        .replace("Ğ", "G")
        .replace("ğ", "G")
        .replace("Ü", "U")
        .replace("ü", "U")
        .replace("Ö", "O")
        .replace("ö", "O")
        .replace("Ç", "C")
        .replace("ç", "C")
        .upper()
        .strip()
    )


def tr_score(name: str) -> int:
    return sum(1 for ch in name if ch in TR_CHARS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    ys_stats = {
        r[0]: (r[1], r[2] or "")
        for r in conn.execute(
            "SELECT y.sporcu_id, COUNT(*), MAX(e.yaris_tarihi_baslangic) "
            "FROM yaris_sonuclari y LEFT JOIN events e ON e.id = y.event_id "
            "GROUP BY y.sporcu_id"
        )
    }

    rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, yas_dogum_yili, cinsiyet, birincil_kulup_id "
        "FROM sporcular ORDER BY id"
    ).fetchall()

    by_sorted = defaultdict(list)
    first_freq = Counter()
    last_freq = Counter()
    for r in rows:
        name = r["sporcu_adi"] or ""
        if not name or name.startswith("Maskeli") or r["cinsiyet"] == "Takım":
            continue
        ntoks = norm_tr(name).split()
        if len(ntoks) >= 2:
            for t in ntoks[:-1]:
                first_freq[t] += 1
            last_freq[ntoks[-1]] += 1
        if r["dogum_yili"] is None or not r["cinsiyet"]:
            continue
        toks = sorted(ntoks)
        if not toks:
            continue
        key = (" ".join(toks), r["dogum_yili"], r["cinsiyet"].upper())
        by_sorted[key].append(dict(r))

    def ad_soyad_score(name: str) -> float:
        ntoks = norm_tr(name).split()
        if len(ntoks) < 2:
            return 0.0
        score = sum(math.log((first_freq[t] + 1) / (last_freq[t] + 1)) for t in ntoks[:-1])
        score += math.log((last_freq[ntoks[-1]] + 1) / (first_freq[ntoks[-1]] + 1))
        return score

    actions = []
    for key, group in sorted(by_sorted.items(), key=lambda kv: kv[1][0]["id"]):
        if len(group) < 2:
            continue

        # En iyi ana kaydı seç: Ad-Soyad korpus skoru (fark >= 1.5 ise) > en güncel yarış tarihi > Türkçe karakter > yarış sayısı
        group_sorted = sorted(
            group,
            key=lambda x: (
                round(ad_soyad_score(x["sporcu_adi"]), 1),
                ys_stats.get(x["id"], (0, ""))[1],
                tr_score(x["sporcu_adi"]),
                ys_stats.get(x["id"], (0, ""))[0],
                -x["id"],
            ),
            reverse=True,
        )
        master = group_sorted[0]
        m_norm = norm_tr(master["sporcu_adi"])

        for dup in group_sorted[1:]:
            d_norm = norm_tr(dup["sporcu_adi"])
            tur = "TAM_NORM" if m_norm == d_norm else "TOKEN_SORT"
            actions.append({
                "silinen_id": dup["id"],
                "silinen_ad": dup["sporcu_adi"],
                "silinen_ys": ys_stats.get(dup["id"], (0, ""))[0],
                "hedef_id": master["id"],
                "hedef_ad": master["sporcu_adi"],
                "hedef_ys": ys_stats.get(master["id"], (0, ""))[0],
                "dogum_yili": master["dogum_yili"],
                "cinsiyet": master["cinsiyet"],
                "tur": tur,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_4_a_kesin_mukerrer_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "silinen_id", "silinen_ad", "silinen_ys",
                "hedef_id", "hedef_ad", "hedef_ys",
                "dogum_yili", "cinsiyet", "tur",
            ],
        )
        w.writeheader()
        w.writerows(actions)

    tam_cnt = sum(1 for a in actions if a["tur"] == "TAM_NORM")
    tok_cnt = sum(1 for a in actions if a["tur"] == "TOKEN_SORT")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirme: {len(actions)} (TAM_NORM: {tam_cnt}, TOKEN_SORT: {tok_cnt})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                merge_athlete(cur, a["silinen_id"], a["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
