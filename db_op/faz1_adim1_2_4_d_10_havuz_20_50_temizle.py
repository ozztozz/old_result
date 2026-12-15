# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.10: 20–49 Sporculu Kulüplerde Doğrulanmış Havuz Örtüşme Birleştirmeleri

Kapsam:
- faz1_adim1_2_4_d_10_havuz_20_50_analiz.csv (44 aday: 7 adet %80–99, 37 adet %50–79)
  içinden transfer/farklı okul/milli takım kayıtları elenerek doğrulanan 8 kesin eşleşme.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

VERIFIED_PAIRS = [
    # --- %80 - %99 ---
    (13223, 2682, 39, 38),   # G.Saray -> Galatasaray Spor Kulübü
    (13222, 2546, 40, 36),   # F.Bahçe -> Fenerbahçe Spor Kulübü
    (13237, 13356, 22, 19),  # ŞIKKENT YÜZME KLÜB -> Işıkkent
    (13019, 5134, 42, 36),   # Paüm Spor Kulübü -> Pamukkale Üniversitesi Mensupları Spor Kulübü
    # --- %50 - %79 ---
    (7029, 7033, 31, 22),    # Özel Antalya Bahçeşehir İlokulu-Or 1 -> Özel Antalya Bahçeşehir İlokulu-Ortaokulu-Anadolu Lisesi
    (3848, 3850, 24, 15),    # Kayseri Gençlik Hizmetleri Ve Spor Einlikleri Kulübü -> Kayseri Gençlik Ve Spor IL Müdürlüğü Spor Kulübü
    (5189, 221, 38, 20),     # Porsuk Gençlik Ve Spor Kulübü -> 26 Porsuk Spor Kulübü
    (16088, 3637, 20, 10),   # Edirne Kırpınar Ağası Alper Ya -> K.A.Alper Yazoğlu Ortaokulu
]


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
    }

    rows_out = []
    for src_id, dst_id, k_cnt, o_cnt in VERIFIED_PAIRS:
        if src_id not in clubs or dst_id not in clubs:
            continue
        s, d = clubs[src_id], clubs[dst_id]
        rows_out.append({
            "id": s["id"],
            "eski_ad": s["kulup_adi"],
            "eski_il": s["il"] or "",
            "kaynak_sporcu": k_cnt,
            "ortak_sporcu": o_cnt,
            "ortusme_orani": f"{o_cnt / k_cnt:.3f}",
            "islem": "BIRLESTIR_HAVUZ_20_50",
            "hedef_id": d["id"],
            "hedef_ad": d["kulup_adi"],
            "hedef_il": d["il"] or "",
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_10_havuz_20_50_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "eski_il", "kaynak_sporcu", "ortak_sporcu",
                "ortusme_orani", "islem", "hedef_id", "hedef_ad", "hedef_il",
            ],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirilecek kayit: {len(rows_out)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for item in rows_out:
                merge_club(cur, item["id"], item["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
