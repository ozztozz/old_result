# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.a (Katman A): Tam Normalizasyon Eşleşmesiyle Mükerrer Birleştirme

Noktalama, boşluk, büyük/küçük harf ve Türkçe karakter katlaması (tr_fold) sonrası
birebir aynı olan kulüpleri (farklı illerdeki aynı isimli okullar hariç) ana kulüpte birleştirir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold
from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

SCHOOL_WORDS = ("ilkokulu", "ortaokulu", "lisesi", "koleji", "okullari", "okulu", "imam hatip", "anaokulu")

# Hedef kayıtta yazım/casing bozukluğu varsa birleştirme sonrası düzeltilecek adlar
TARGET_RENAME_MAP = {
    4250: "Milli Egemenlik İlkokulu",
    9010: "Elitswim Spor Kulübü",
    14459: "Kuşadası Gençlik Ve Spor Kulübü",
    15575: "Trabzon Beşirli İMKB Ortaokulu",
    21297: "Ispartakule İlkokulu",
}


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def norm_exact(name: str) -> str:
    s = tr_fold(name or "")
    s = re.sub(r"[.\-,/()'\"]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def is_school(r: dict) -> bool:
    if r["okul_mu"]:
        return True
    nf = tr_fold(r["kulup_adi"])
    return any(w in nf for w in SCHOOL_WORDS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi, toplam_sporcu_sayisi
            FROM kulupler
            ORDER BY id
            """
        ).fetchall()
        if "*" not in r["kulup_adi"]
    ]

    exact_groups = defaultdict(list)
    for r in rows:
        k = norm_exact(r["kulup_adi"])
        if k:
            exact_groups[k].append(r)

    report_rows = []
    for k, grp in exact_groups.items():
        if len(grp) < 2:
            continue
        grp.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        master = grp[0]
        for other in grp[1:]:
            if (is_school(master) or is_school(other)) and master["il"] and other["il"] and tr_lower(master["il"]) != tr_lower(other["il"]):
                continue
            report_rows.append({
                "id": other["id"],
                "eski_ad": other["kulup_adi"],
                "il": other["il"] or "",
                "yaris_sayisi": other["toplam_yaris_sayisi"],
                "islem": "BIRLESTIR_TAM_NORM",
                "hedef_id": master["id"],
                "hedef_ad": TARGET_RENAME_MAP.get(master["id"], master["kulup_adi"]),
                "hedef_il": master["il"] or "",
                "hedef_yaris_sayisi": master["toplam_yaris_sayisi"],
                "norm_key": k,
            })

    report_rows.sort(key=lambda x: x["id"])
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_a_tam_normalizasyon_{suffix}.csv"

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi", "islem",
                "hedef_id", "hedef_ad", "hedef_il", "hedef_yaris_sayisi", "norm_key",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirilecek kayit: {len(report_rows)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for rr in report_rows:
                merge_club(cur, rr["id"], rr["hedef_id"])
            for hid, clean_ad in TARGET_RENAME_MAP.items():
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (clean_ad, hid))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
