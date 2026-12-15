# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.9.c: < 20 Sporculu Kulüplerde %50–79 Sporcu Örtüşmesi (Kademe 3 - Seçilmiş Kesin Eşleşmeler)

Kapsam:
- faz1_adim1_2_4_d_9_c_yuzde50_analiz.csv (isim_benzerlik >= 0.75, 103 aday)
  içinden farklı okul/kulüp transferleri ve ayrı ilkokul/ortaokul/lise kademeleri
  elenerek doğrulanan kesin mükerrer kayıtlar.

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
    (16579, 24055, 12, 8),   # TK-Yakın Doğu Koleji -> Kktc Yakın Doğu Koleji
    (16141, 24055, 14, 8),   # Yakın Doğu Koleji -> Kktc Yakın Doğu Koleji
    (15196, 6608, 9, 7),     # Yıldırım Belediye Spor Kulübü -> Yıldırım Belediyesi Jimnastik Spor Kulübü
    (16267, 3921, 10, 7),    # Keçiören Beld.Bağlum Spor -> Keçiören Belediyesi Bağlum Spor Kulübü
    (11975, 4107, 12, 6),    # Kükürtlü Tic.San.Od.İlkokulu -> Kükürtlü Tic. ve San. Odası Ortaokulu
    (24057, 9916, 7, 5),     # Gebzeadolu Lisesi -> Gebze Anadolu Lisesi
    (2001, 1975, 8, 4),      # Denizli Pamukkale Atatürk Ortaokulu -> Denizli Atatürk Ortaokulu
    (12449, 3363, 8, 4),     # İstanbul Gençlik ve Spor İl Müdürlüğü Klübü -> İstanbul Gençlik Spor Kulübü
    (15937, 6784, 4, 3),     # Çaykur Orta Okulu -> Çaykur Ortaokulu
    (15191, 12104, 5, 3),    # Mavi Bilgi Okulları Spor Kulüb -> Mavi Bilgi Okulları Spo
    (21257, 7926, 5, 3),     # Özel Sarıyer Açı İlkokulu -> Özel Sarıyer Açı Okulları
    (15160, 16255, 5, 3),    # Mavi Bilgi Okulları Spor Kulübü -> Mavi Bilgi Spor Kulübü
    (13128, 13056, 4, 3),    # Ank.DSİ -> Ankara DSİ.
    (7360, 7359, 4, 3),      # Özel Denizatı İlkokulu -> Özel Denizatı Okulları
    (7220, 7229, 6, 3),      # Özel Beyikdüzü Okyanus -> Özel Beylikdüzü Okyanus İlkokulu
    (13413, 13207, 6, 3),    # Çınarlı Spor Kulübü Adana -> Çınarlıspor Adana
    (2953, 2952, 6, 3),      # Hacı Bektaşı Veli Ortaokulu -> Hacı Bektaş-I Veli İlkokulu Ve Ortaokulu
    (18117, 26067, 4, 3),    # Özel Muratpaşa Yükseliş Koleji Ai -> Özel Muratpaşa Yükseliş Anadolu Lisesi
    (15293, 15563, 6, 3),    # İzmir Rota Koleji Spor Kulübü -> İzmir Özel Rota Koleji Ortaokulu
    (16574, 8333, 6, 3),     # TK-İstek Özel Kemal Atatürk An -> İSTEK Özel Kemal Atatürk Anadolu Lisesi
    (23471, 23400, 5, 3),    # Turkcell Yüzme Takımı Spor Kulübü -> Turkcell Spor Kulübü
    (17490, 4356, 5, 3),     # Afyonkarahisar Maraşal Gençlik Spor Kulübü -> Maraşal Gençlik Ve Spor Kulübü
    (7278, 7279, 3, 2),      # Özel Bilim Yaşam İlkokulu -> Özel Bilim Yaşam Okulları
    (16188, 2365, 3, 2),     # Erzincan Gençlikspor -> Erzincan Gençlik Spor Kulübü
    (13216, 13262, 3, 2),    # Malatya Beden Terbiyesi -> Malatya Bed.Terb.
    (2942, 8655, 3, 2),      # HAYRETTİN ŞİŞMAN Ortaokulu -> Şehit Polis Hayrettin Şişman Ortaokulu
    (1051, 7130, 4, 2),      # Ataşehir Okyanus Koleji İlkokulu -> Özel Ataşehir Okyanus Koleji
    (6970, 6969, 3, 2),      # Özel Alev Ortaokulu -> Özel Alev Okulları
    (15890, 3503, 4, 2),     # İstanbul İstek Barış Ortaokulu -> İstek Özel Barış Ortaokulu
    (15974, 2760, 2, 1),     # Gebze Gençlik Hizmetleri Spor Kulübü -> Gebze Gençlik Hizmetleri Ve Spor Kulübü
    (16109, 5995, 2, 1),     # Ted Zonguldak Koleji -> Ted Özel Zonguldak Koleji
    (20488, 12311, 2, 1),    # Özel Beşiktaş Erkan Ulu Ortaokulu -> Özel Erkan Ulu Ortaokulu
    (15788, 4390, 2, 1),     # Muğla / Marmaris Orta Okulu -> Marmaris Ortaokulu
    (1266, 21686, 2, 1),     # Bafra Gençlerin Koleji Okulu -> Özel Bafra Genglerin Koleji Ortaokulu
    (7749, 7747, 2, 1),      # Özel Maltepe Ak İlkokulu -> Özel Maltepe Ak Koleji
    (2505, 12020, 2, 1),     # Fahri Kasapoğlu Ortaokulu -> KIRKLARELİ/ Fahri Kasapoğlu Ortaokulu
    (6825, 6824, 2, 1),      # Çekmeköy Sınav İlkokulu -> Çekmeköy Sınav Koleji
    (20943, 6096, 2, 1),     # Toki Avrupa Konutları İlkokulu Ortaok -> Toki Avrupa Konutları İlkokulu Ortaokulu Gaziosmanpaşa
    (13113, 13136, 2, 1),    # Ankara Yüz.Su.Al -> Ank.Yüz.Sualtı
    (6971, 6972, 2, 1),      # Özel Ali Kurt Anadolu Lisesi -> Özel Ali Kurt Eğitim Merkezi Anadolu Lisesi
    (7427, 5101, 2, 1),      # Özel Düşünür Koleji Trabzon Ortaokulu -> Özel Trabzon Düşünür Koleji Ortaokulu
    (19022, 12394, 2, 1),    # Özel Silivri Mektebim Koleji -> Özel Mektebim Koleji-Td
    (4829, 7849, 2, 1),      # Nesilden Nesile Tad Koleji -> Özel Nesilden Nesile Tad İlkokulu
    (19066, 385, 2, 1),      # Özel Acıbadem Bilim Doğa İlkokulu -> Acıbadem Bilim Doğa Koleji
    (13105, 13119, 2, 1),    # Hatay Altay -> H.Altay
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
            "islem": "BIRLESTIR_HAVUZ_50",
            "hedef_id": d["id"],
            "hedef_ad": d["kulup_adi"],
            "hedef_il": d["il"] or "",
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_9_c_yuzde50_ortusme_{suffix}.csv"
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
