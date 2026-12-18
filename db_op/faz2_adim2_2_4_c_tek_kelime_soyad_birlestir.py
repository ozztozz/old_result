# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.4.c: Tek-Kelimeli Soyad Kayıtlarının Gerçek Sporcularıyla Eşleştirilmesi

Kapsam:
- Maskeli ve Takım kayıtları hariç tek kelimeli sporcular (~344 kayıt) arasından:
  dogum_yili ve cinsiyet dolu olup, aynı (soyad, dogum_yili, cinsiyet) altında:
  1. AYNI_KULUP: Ortak kulup_id'ye sahip tekil bir tam-adlı sporcu varsa, veya
  2. AYNI_IL: Ortak kulupler.il'e sahip tekil bir tam-adlı sporcu varsa
  o gerçek sporcuyla birleştirilir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from collections import defaultdict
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
    ys_counts = defaultdict(int)
    for sid, kid in conn.execute("SELECT sporcu_id, kulup_id FROM yaris_sonuclari"):
        ys_counts[sid] += 1
        if kid is not None:
            sp_clubs[sid].add(kid)
            il = kulup_il.get(kid)
            if il:
                sp_ils[sid].add(il)

    by_last = defaultdict(list)
    singles = []
    for r in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular ORDER BY id"
    ):
        sid = r["id"]
        name = r["sporcu_adi"] or ""
        if not name or name.startswith("Maskeli") or r["cinsiyet"] == "Takım":
            continue
        kid = r["birincil_kulup_id"]
        if kid is not None:
            sp_clubs[sid].add(kid)
            if kulup_il.get(kid):
                sp_ils[sid].add(kulup_il[kid])
        toks = norm_tr(name).split()
        if len(toks) >= 2:
            by_last[(toks[-1], r["dogum_yili"], (r["cinsiyet"] or "").upper())].append(dict(r))
        elif len(toks) == 1:
            singles.append(dict(r))

    actions = []
    for sp in singles:
        sid = sp["id"]
        dy = sp["dogum_yili"]
        cins = sp["cinsiyet"]
        if dy is None or not cins:
            continue
        cands = by_last.get((norm_tr(sp["sporcu_adi"]), dy, cins.upper()), [])
        if not cands:
            continue

        cc = [c for c in cands if sp_clubs[sid] & sp_clubs[c["id"]]]
        target = None
        neden = ""
        if len(cc) == 1:
            target = cc[0]
            neden = "AYNI_KULUP"
        elif len(cc) == 0:
            ic = [c for c in cands if sp_ils[sid] & sp_ils[c["id"]]]
            if len(ic) == 1:
                target = ic[0]
                neden = "AYNI_IL"

        if target:
            actions.append({
                "silinen_id": sid,
                "silinen_ad": sp["sporcu_adi"],
                "silinen_ys": ys_counts.get(sid, 0),
                "hedef_id": target["id"],
                "hedef_ad": target["sporcu_adi"],
                "hedef_ys": ys_counts.get(target["id"], 0),
                "dogum_yili": dy,
                "cinsiyet": cins,
                "neden": neden,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_4_c_tek_kelime_soyad_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "silinen_id", "silinen_ad", "silinen_ys",
                "hedef_id", "hedef_ad", "hedef_ys",
                "dogum_yili", "cinsiyet", "neden",
            ],
        )
        w.writeheader()
        w.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirme: {len(actions)} (AYNI_KULUP: {sum(1 for a in actions if a['neden']=='AYNI_KULUP')}, AYNI_IL: {sum(1 for a in actions if a['neden']=='AYNI_IL')})")
    print(f"Rapor: {csv_path}")
    for a in actions:
        print(f"  {a['silinen_id']} {a['silinen_ad']} -> {a['hedef_id']} {a['hedef_ad']} ({a['dogum_yili']} {a['cinsiyet']}, {a['neden']})")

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
