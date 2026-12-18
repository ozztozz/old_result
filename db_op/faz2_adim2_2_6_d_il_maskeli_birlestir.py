# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.6.d: Kalan Maskeli Sporcuların Aynı İl + Doğum Yılı + Cinsiyet Üzerinden Eşleştirilmesi

Kapsam:
- 'Maskeli sporcu (...)' kayıtları için:
  - Parantez içindeki maske deseninde en az 4 harf (yıldızsız) bulunmalı.
  - Aynı (kulupler.il, dogum_yili, cinsiyet) altında maske desenine (* -> .) uyan
    ve aynı yarış serisinde çakışmayan TEKİL gerçek sporcusuyla eşleşirse birleştirilir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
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
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    kulup_il = {r[0]: r[1] for r in conn.execute("SELECT id, il FROM kulupler")}
    sp_ils = defaultdict(set)
    sp_races = defaultdict(set)
    for sid, kid, eid, yno, mes, stil in conn.execute(
        "SELECT sporcu_id, kulup_id, event_id, yaris_no, mesafe, stil FROM yaris_sonuclari"
    ):
        if kid is not None and kulup_il.get(kid):
            sp_ils[sid].add(kulup_il[kid])
        if eid is not None:
            sp_races[sid].add((eid, yno, mes, stil))

    by_il_dc = defaultdict(list)
    masked = []
    for r in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular ORDER BY id"
    ):
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        dy = r["dogum_yili"]
        cins = r["cinsiyet"]
        if r["birincil_kulup_id"] is not None and kulup_il.get(r["birincil_kulup_id"]):
            sp_ils[sid].add(kulup_il[r["birincil_kulup_id"]])
        if not nm or dy is None or cins not in ("ERKEK", "KADIN"):
            continue
        if nm.startswith("Maskeli sporcu ("):
            masked.append(dict(r))
        elif " " in nm:
            for il in sp_ils[sid]:
                by_il_dc[(il, dy, cins)].append(dict(r))

    actions = []
    for sp in masked:
        sid = sp["id"]
        nm = sp["sporcu_adi"]
        m = re.search(r"Maskeli sporcu \(([^)]+)", nm)
        if not m:
            continue
        pat = norm_tr(m.group(1)).strip()
        if "*" not in pat or sum(1 for ch in pat if ch.isalpha()) < 4:
            continue
        rx = re.compile("^" + "".join("." if ch == "*" else re.escape(ch) for ch in pat) + "$")

        cands = {}
        for il in sp_ils[sid]:
            for c in by_il_dc.get((il, sp["dogum_yili"], sp["cinsiyet"]), []):
                if c["id"] == sid:
                    continue
                if sp_races[sid] & sp_races[c["id"]]:
                    continue
                if rx.match(norm_tr(c["sporcu_adi"])):
                    cands[c["id"]] = c

        if len(cands) == 1:
            t = next(iter(cands.values()))
            actions.append({
                "silinen_id": sid,
                "silinen_ad": nm,
                "hedef_id": t["id"],
                "hedef_ad": t["sporcu_adi"],
                "dogum_yili": sp["dogum_yili"],
                "cinsiyet": sp["cinsiyet"],
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_6_d_il_maskeli_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["silinen_id", "silinen_ad", "hedef_id", "hedef_ad", "dogum_yili", "cinsiyet"],
        )
        w.writeheader()
        w.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirme: {len(actions)}")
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
