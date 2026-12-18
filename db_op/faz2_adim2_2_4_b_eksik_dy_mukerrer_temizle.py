# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.4.b: dogum_yili=NULL Mükerrer Sporcuların Kulüp / İl Doğrulamalı Birleştirilmesi

Kapsam:
- Maskeli ve Takım kayıtları hariç tutulur.
- dogum_yili IS NULL olan çok-kelimeli sporcular için:
  Aynı (sorted_tokens(norm_tr(ad)), uyumlu cinsiyet) havuzunda dogum_yili dolu adaylar aranır.
  Yalnızca:
  1. AYNI_KULUP: Ortak kulup_id'ye sahip tekil bir dogum_yili adayı varsa, veya
  2. AYNI_IL: Ortak kulupler.il'e sahip tekil bir dogum_yili adayı varsa
  birleştirilir. Aynı kulüpte/ilde aynı ada sahip 2+ farklı doğum yılı varsa birleştirilmez.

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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    kulup_il = {r[0]: r[1] for r in conn.execute("SELECT id, il FROM kulupler")}

    sp_clubs = defaultdict(set)
    sp_ils = defaultdict(set)
    ys_counts = Counter()
    for sid, kid in conn.execute("SELECT sporcu_id, kulup_id FROM yaris_sonuclari"):
        ys_counts[sid] += 1
        if kid is not None:
            sp_clubs[sid].add(kid)
            il = kulup_il.get(kid)
            if il:
                sp_ils[sid].add(il)

    rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular ORDER BY id"
    ).fetchall()

    first_freq = Counter()
    last_freq = Counter()
    by_sorted = defaultdict(list)
    for r in rows:
        name = r["sporcu_adi"] or ""
        if not name or name.startswith("Maskeli") or r["cinsiyet"] == "Takım":
            continue
        ntoks = norm_tr(name).split()
        if len(ntoks) >= 2:
            for t in ntoks[:-1]:
                first_freq[t] += 1
            last_freq[ntoks[-1]] += 1
        if len(ntoks) < 2:
            continue
        if r["birincil_kulup_id"] is not None:
            sp_clubs[r["id"]].add(r["birincil_kulup_id"])
            il = kulup_il.get(r["birincil_kulup_id"])
            if il:
                sp_ils[r["id"]].add(il)
        by_sorted[" ".join(sorted(ntoks))].append(dict(r))

    def ad_soyad_score(name: str) -> float:
        ntoks = norm_tr(name).split()
        if len(ntoks) < 2:
            return 0.0
        score = sum(math.log((first_freq[t] + 1) / (last_freq[t] + 1)) for t in ntoks[:-1])
        score += math.log((last_freq[ntoks[-1]] + 1) / (first_freq[ntoks[-1]] + 1))
        return score

    actions = []
    for k, grp in sorted(by_sorted.items(), key=lambda kv: kv[1][0]["id"]):
        if len(grp) < 2:
            continue
        nulls = [x for x in grp if x["dogum_yili"] is None]
        filled = [x for x in grp if x["dogum_yili"] is not None]
        if not nulls or not filled:
            continue

        for dup in nulls:
            sid = dup["id"]
            cins = dup["cinsiyet"]
            compat = [
                f for f in filled
                if not cins or not f["cinsiyet"] or cins.upper() == f["cinsiyet"].upper()
            ]
            if not compat:
                continue

            # 1. Aynı kulüp
            d_clubs = sp_clubs.get(sid, set())
            club_cands = [f for f in compat if d_clubs & sp_clubs.get(f["id"], set())]
            club_dys = {f["dogum_yili"] for f in club_cands}

            target = None
            neden = ""
            if len(club_dys) == 1 and len(club_cands) == 1:
                target = club_cands[0]
                neden = "AYNI_KULUP"
            elif len(club_dys) == 0:
                # 2. Aynı il
                d_ils = sp_ils.get(sid, set())
                il_cands = [f for f in compat if d_ils & sp_ils.get(f["id"], set())]
                il_dys = {f["dogum_yili"] for f in il_cands}
                if len(il_dys) == 1 and len(il_cands) == 1:
                    target = il_cands[0]
                    neden = "AYNI_IL"

            if target:
                # Eğer dup'ın adı Ad-Soyad skoru açısından belirgin biçimde daha iyiyse hedef adı da koru
                use_dup_name = (
                    ad_soyad_score(dup["sporcu_adi"]) - ad_soyad_score(target["sporcu_adi"]) >= 1.5
                )
                actions.append({
                    "silinen_id": sid,
                    "silinen_ad": dup["sporcu_adi"],
                    "silinen_ys": ys_counts.get(sid, 0),
                    "hedef_id": target["id"],
                    "hedef_ad": dup["sporcu_adi"] if use_dup_name else target["sporcu_adi"],
                    "eski_hedef_ad": target["sporcu_adi"],
                    "dogum_yili": target["dogum_yili"],
                    "cinsiyet": target["cinsiyet"] or cins or "",
                    "neden": neden,
                    "ad_guncelle": "EVET" if use_dup_name else "",
                })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_4_b_eksik_dy_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "silinen_id", "silinen_ad", "silinen_ys",
                "hedef_id", "hedef_ad", "eski_hedef_ad",
                "dogum_yili", "cinsiyet", "neden", "ad_guncelle",
            ],
        )
        w.writeheader()
        w.writerows(actions)

    c_club = sum(1 for a in actions if a["neden"] == "AYNI_KULUP")
    c_il = sum(1 for a in actions if a["neden"] == "AYNI_IL")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirme: {len(actions)} (AYNI_KULUP: {c_club}, AYNI_IL: {c_il})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["ad_guncelle"] == "EVET":
                    cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["hedef_ad"], a["hedef_id"]))
                merge_athlete(cur, a["silinen_id"], a["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
