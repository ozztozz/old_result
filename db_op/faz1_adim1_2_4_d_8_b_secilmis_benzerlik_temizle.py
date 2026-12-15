# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.8.b: Aynı İl & Okul (0.90 <= token_sort < 1.00) Seçilmiş Kesin Eşleşmeler

Kapsam:
- faz1_adim1_2_4_d_8_ayni_il_yuksek_benzerlik_analiz.csv içindeki farklı okul/kulüp
  çiftleri (Açı/ABC, Doğa/Okan, Sanko/Seçkin vb.) elenerek yalnızca kesin doğrulanmış
  yazım, kısaltma, il eki ve kesik ad eşleşmeleri.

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
    (15661, 25962),  # "Manisa, Özel Ülkem Ortaokulu" -> Özel Manisa Ülkem Ortaokul
    (14488, 13207),  # Adana Çınarlı Spor -> Çınarlıspor Adana
    (2578, 2577),    # Fevzipaşa İlkokulu A -> Fevzipaşa İlkokulu
    (16087, 15779),  # Edirne-Şehit Üstteğmen Efkan Y -> Edirne - Şehit Üsteğmen Efkan
    (15907, 16126),  # Bartın Özel Amerikan Kültür -> Bartın Özel Amerikan Kültür Ko
    (14718, 13768),  # IST. Maltepe Üniversitesi Marmara Koleji -> Maltepe Üniversitesi Marmara Koleji
    (16246, 3856),   # Kayseri Okyanus Yüzme Kulübü -> Kayseri Okyanus Spor Kulübü
    (16248, 8928),   # Kayseri Olimpik Yüzme Kulübü -> Kayseri Olimpik Spor Kulübü
    (20934, 1078),   # Ataşehir Nazmi Arıkan Fen Bilimleri Oku -> Ataşehir Nazmi Arıkan Fen Bilimleri Okulları
    (18570, 18686),  # Toki Şehit Jandarma Er Ali Bakış İlkokulu -> Toki Şehit Jandarma Er Ali Bakış İlk
    (26087, 14507),  # Gaziantep Kolej Vakfı Özel Okulları -> Gaziantep Kolej Vakfı Özel Okulları Spor
    (14466, 14646),  # Çanakkale Yüzme Içdaş Spor Kulübü -> Çanakkale Içdas Yüzme
    (15681, 10207),  # "Hatay, Ted Koleji Özel Ortaokulu" -> Ted Hatay Koleji Özel Okulu
    (18145, 7052),   # Final Akademi Ortaokulu - Antalya -> Özel Antalya Final Akademi Ortaokulu
    (16370, 23984),  # İzmir Büyük Çiğli Özel Türk Koleji Anadolu Lisesi -> İzmir Büyük Çiğli Özel Türk Koleji Anadolu
    (11921, 8652),   # Şehit Piy.Onb.Orhan Tezcan İlkokulu -> Şehit Piyade Onbaşı Orhan Tezcan İlkokulu
    (5099, 11742),   # Özel Ostim Osb Mesleki Ve Teknik Anadolu Lisesi -> Özel Ostim Osb Mesleki Ve Teknik Anadolu
    (16369, 10513),  # Niğde Bor Şehit Ramazan Konuş Fen Lisesi -> Bor Şehit Ramazan Konuş Fen Lisesi
    (8726, 8642),    # Şehit Pyd.Ercüment Türkmen Ortaokulu -> Şehit P. Bnb. Ercüment Türkmen Ortaokulu
    (15069, 14596),  # Kayseri Gsgm -> Kayseri GSİM
    (24610, 9997),   # Van Atatürk Anadolu Li -> Van Atatürk Anadolu Lisesi
    (21838, 21681),  # Samsun Özel Ezgililer Eğitim Kurun -> Samsun Özel Ezgililer Eğitim Kurumları
    (15584, 10611),  # ADANA Meryem-Abdurrahim Gizer Ortaokulu -> Meryem Abdurrahim gizer Ortaokulu
    (26027, 12683),  # Bahçeşehir Koleji Atakum Kampüsü -> Bahçeşehir Koleji Atakum Ka
    (26251, 18823),  # Hüseyin Avni Ulaş Anadolu Lisesi -> Hüseyin Avni Ulaş Anadolu I
    (18206, 8675),   # Şehit Volkan Canöz Anadolu İmam Hatip -> Şehit Volkan Canöz Anadolu İmam Hatip Lisesi
    (12352, 5731),   # Tekirdağ Gençlik Hizmetleri Ve Spor -> Tekirdağ Gençlik Hizmetleri Ve Spor Kul
    (15689, 6947),   # "Afyon, Özel Afyon Bahçesehir Ortaokulu" -> Özel Afyon Bahçeşehir Ortaokulu
    (2642, 5944),    # Ted Çorum Koleji Ortaokulu -> Ted Çorum Koleji Özel Ortaokulu
    (15718, 5968),   # "Konya, Ted Konya Koleji Özel Ortaokulu" -> Ted Konya Koleji Özel Ortaokulu
    (11762, 11761),  # MOHAMED Keçiören ABDALLA Okyanus ALHAMAHMY Koleji -> Keçiören ABDALLA Okyanus ALHAMAHMY Koleji
    (14156, 3589),   # Triatlon İzmir Yüzme -> İzmir Yüzme Triatlon Gençlik Ve Spor Kulübü
    (16291, 13900),  # İstanbul Arel Koleji Spor Kulübü -> Ar-El Koleji-İstanbul
    (15781, 16088),  # Edirne Kırkpınar Ağasi Alper Yazoğlu -> Edirne Kırpınar Ağası Alper Ya
    (10208, 16345),  # Necmi Asfuroğlu Anadolu Lisesi -> Hatay Necmi Asfuroğlu Anadolu Lisesi
    (26137, 16355),  # Özel Ege Atabey Anadolu Lisesi -> Aydın Özel Ege Atabey Anadolu Lisesi
    (219, 222),      # 26 Gençlik Spor Kulübü -> 26 Spor Kulübü
    (25966, 23345),  # 15 Temmuz Şehitleri Fen Lisesi -> Çorum 15 Temmuz Şehitleri Fen Lisesi
    (7901, 8202),    # Özel Rasim Şahinkaya Anadolu Lisesi -> Özel Şahinkaya Anadolu Lisesi
    (18564, 11947),  # Öğretmen Mehmet Aras İlkokulu -> Öğr.Mehmet Aras İlkokulu
    (12919, 15545),  # Adana Ted Koleji Spor Kulübü -> TED Adana Kolejliler Spor Kulübü
    (4147, 7730),    # Kütahya Özel Kırdar Bilgiören Koleji Ortaokulu -> Özel Kırdar Bilgiören Koleji Ortaokulu
    (3529, 3533),    # İTÜ Geliştirme Vakfı Okulları Beylerbeyi Ortaokulu -> İTÜ Geliştirme Vakfı Özel Beylerbeyi Okulları
    (8623, 8501),    # Şehit Muhammet Onur Demir Anadolu Lisesi -> Şehit M.Onur Demir Anadolu Lisesi
    (1793, 8231),    # Bursa Özlüce Aziz Sancar Ortaokulu -> Özlüce Aziz Sancar Ortaokulu
    (13396, 13195),  # AYSİ-Ankara -> Ankara Yüzme İhtisas
    (14228, 13195),  # Yüzme İhtisas K.Ankara -> Ankara Yüzme İhtisas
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
    for src_id, dst_id in VERIFIED_PAIRS:
        if src_id not in clubs or dst_id not in clubs:
            continue
        s, d = clubs[src_id], clubs[dst_id]
        rows_out.append({
            "id": s["id"],
            "eski_ad": s["kulup_adi"],
            "il": s["il"] or "",
            "yaris_sayisi": s["toplam_yaris_sayisi"],
            "islem": "BIRLESTIR_AYNI_IL_SECILMIS",
            "hedef_id": d["id"],
            "hedef_ad": d["kulup_adi"],
            "hedef_yaris_sayisi": d["toplam_yaris_sayisi"],
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_8_b_secilmis_benzerlik_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi",
                "islem", "hedef_id", "hedef_ad", "hedef_yaris_sayisi",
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
