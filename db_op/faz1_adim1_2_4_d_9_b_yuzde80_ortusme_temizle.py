# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.9.b: < 20 Sporculu Kulüplerde %80–99 Sporcu Örtüşmesi (Kademe 2)

Kapsam:
- faz1_adim1_2_4_d_9_havuz_kapsama_analiz.csv içindeki 2_YUZDE_80_99 (44 aday)
  arasından farklı kulüp/okul transferleri elenerek doğrulanan 21 kesin eşleşme.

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
    (13250, 13183, 19, 16),  # YÜKŞEHİR BUSKİ BELE -> Büyükşehir elediye Bursa
    (13877, 14291, 16, 14),  # Yakındoğu Yüzme-KKTC -> Yakın Doğu Üniversitesi Kıbrıs
    (14243, 13721, 14, 12),  # Üsk.Karadeniz-İstanbul -> Karadeniz Yüzme-İst.
    (13920, 14155, 13, 11),  # Bodrumspor -> Bodrum Belediye Spor
    (13867, 13184, 11, 10),  # Büyükada Deniz Kulübü -> Büyükada
    (14308, 796, 11, 9),     # Gazi Üniversitesi Spor Ku -> Ankara Gazi Üniversitesi Spor Kulübü
    (16193, 3791, 11, 9),    # Karşıyaka Belediyesi Gençlik v -> Karşıyaka Belediyesi Gençlik Ve Spor Kulübü Derneği
    (347, 23793, 8, 7),      # AZƏRBAYCAN -> Azerbaijan
    (7886, 7884, 7, 6),      # Özel Pendik Bahçeşehir Koleji Kuröy Ortaokulu -> ...İlkokulu
    (15038, 4340, 7, 6),     # Manisa İl Gençlikspor -> Manisa İl Gençlik Spor Kulübü Derneği
    (8971, 6091, 7, 6),      # Pya Tokat Plevne Yüzme Akademi 2023 SPOR KULÜBÜ -> Tokat Plevne Yüzme Akademi
    (23979, 4956, 6, 5),     # Okyanus Koleji_Özel Esenkent -> Okyanus Koleji_Özel Esenkent Okyanus Fen Lisesi
    (6550, 5449, 6, 5),      # Yıldız Su Sporları Kulübü Sams -> Samsun Yıldız Su Sporları
    (23322, 5275, 6, 5),     # İstanbul Özel Amerikan Robert Lisesi -> Robert Kolej
    (5017, 24176, 5, 4),     # Orgeneral Edip Başer Ortaokulu -> Şırnak Orgeneral Edip Başer Orta Okulu
    (8735, 8602, 5, 4),      # Şj Çvş Erman Aydın Ortaokulu -> Şehit Jandarma Çavuş Erman Aydın Ortaokulu
    (15627, 4479, 5, 4),     # "Melahat Ünügür Ortaokulu,Odunpazarı, Eskişehir" -> Melahat Ünügür Ortaokulu
    (15617, 4682, 5, 4),     # "Murat Atılgan Ortaokulu,Odunpazarı, Eskişehir" -> Murat Atılgan Ortaokulu
    (132, 16496, 5, 4),      # Arel Koleji Anadolu Lisesi -> Arel Koleji
    (13041, 3089, 5, 4),     # İstanbul Heybeliada Su Sporlar -> Heybeliada Su Sporları Kulübü Spor Derneği
    (15623, 6250, 5, 4),     # İstanbul Terakki Vakfı Okulları -> Tvo Özel Şişli Terakki Ortaokulu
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
            "islem": "BIRLESTIR_HAVUZ_80",
            "hedef_id": d["id"],
            "hedef_ad": d["kulup_adi"],
            "hedef_il": d["il"] or "",
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_9_b_yuzde80_ortusme_{suffix}.csv"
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
