# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.6: Yüksek Ortak Sporcu (>= 10) + Genişletilmiş Benzerlik (Doğrulanmış Kesin Eşleşmeler)

Kapsam:
- Grup A (Aynı il & okul_mu): Kısaltma (BBSK, GSİM, YK, TDİ), lakap (Hido) ve alt-varyasyon birleşmeleri
- Grup B (Farklı/boş il veya hatalı okul_mu): Müsabaka ili kaynaklı il farkı veya 'Spc'/okul bayrağı hatası
  nedeniyle önceki adımlarda elenmiş, ortak_sporcu >= 10 ile kesinleşen birleşmeler.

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

# (kaynak_id, hedef_id, ortak_sporcu, kategori)
VERIFIED_MERGES = [
    # --- Grup A: Aynı il & okul_mu, kısaltma/yazım/lakap ---
    (11854, 1699, 65, "GRUP_A_KISALTMA"),    # Bursa BBSK -> Bursa Büyükşehir Belediyespor Kulübü
    (717, 25560, 43, "GRUP_A_YAZIM"),       # Altınkulaç Spor Kulübü Derneği -> Altın Kulaçlar Spor Kulübü
    (4838, 4840, 27, "GRUP_A_KISALTMA"),    # Nevşehir Gençlik Hizmetleri -> Nevşehir Gençlik Hizmetleri Ve Spor IL Müdürlüğü...
    (14593, 14111, 24, "GRUP_A_KISALTMA"),  # Eskişehir GSİM -> Eskişehir Gençlik Spor
    (7075, 7062, 21, "GRUP_A_OKUL"),        # Özel Antalya Koleji Muratpaşa Ortaokulu -> Özel Antalya Koleji
    (21, 1980, 21, "GRUP_A_KISALTMA"),      # Denizli Bbsk -> Denizli Büyükşehir Belediyespor Kulübü
    (13176, 14613, 19, "GRUP_A_KISALTMA"),  # Samsun Gençlik -> Samsun GSİM
    (13783, 3982, 19, "GRUP_A_KISALTMA"),   # Kocaeli YK -> Kocaeli Yüzme Kulübü
    (2425, 2426, 19, "GRUP_A_KISALTMA"),    # Eskişehir Gençlik Hizmetleri... -> Eskişehir Gençlik Ve Spor IL Müdürlüğü...
    (800, 801, 19, "GRUP_A_KISALTMA"),      # Ankara Gençlik Hizmetleri... -> Ankara Gsm Spor Kulübü
    (13886, 13181, 19, "GRUP_A_KISALTMA"),  # Türkiye Dz.İşlt.-İzmir -> TDİ Yüzme/İzmir
    (1990, 1989, 18, "GRUP_A_KISALTMA"),    # Denizli Gençlik Ve Spor IL Müdürlüğü... -> Denizli Gençlik Hizmetleri...
    (13180, 13385, 17, "GRUP_A_YAZIM"),     # Akademispor Kocaeli -> Kocaeli Akademi Spor Kulübü
    (13088, 13132, 15, "GRUP_A_YAZIM"),     # Antalya Su Spor -> Antalya Su Sporları
    (12356, 3094, 14, "GRUP_A_LAKAP"),      # Hido Yüzme -> Hidayet Türkoğlu Yüzme Spor Derneği
    (12981, 4332, 12, "GRUP_A_KISALTMA"),   # Manisa Bbsk -> Manisa Büyükşehir Belediye Spor
    (15034, 4332, 11, "GRUP_A_YAZIM"),      # Manisa Büyükşehir Spor Kulübü -> Manisa Büyükşehir Belediye Spor

    # --- Grup B: Farklı/boş il veya hatalı okul_mu (ortak_sporcu >= 10) ---
    (14452, 13066, 104, "GRUP_B_FARKLI_IL"),  # Ege Üniversitesi Yüzme Kulübü (Muğla) -> Ege Üniversitesi (İzmir)
    (16190, 13066, 46, "GRUP_B_FARKLI_IL"),   # Ege Üniversitesi Gençlik Ve Spor (Denizli) -> Ege Üniversitesi (İzmir)
    (13362, 1621, 55, "GRUP_B_FARKLI_IL"),    # Boschspor (Ankara) -> Bosch Spor Kulübü (Bursa)
    (23544, 5061, 46, "GRUP_B_FARKLI_IL"),    # Osmangazi Belediyesi Spor Kulübü (Muğla) -> Osmangazi Belediyespor Kulübü (Bursa)
    (23879, 8833, 38, "GRUP_B_FARKLI_IL"),    # Yüzme İdman Yurdu (Antalya) -> Yüzme İdman Yurdu Spor Kulübü (İstanbul)
    (16288, 6625, 37, "GRUP_B_FARKLI_IL"),    # Yıldızlar Yüzme Kulübü (Trabzon) -> Yıldızlar Yüzme Kulübü Kocaeli Derneği (Kocaeli)
    (13393, 14448, 29, "GRUP_B_BOS_IL"),      # İst. GSİM (NULL) -> İstanbul GSİM (İstanbul)
    (9773, 6848, 28, "GRUP_B_FARKLI_IL"),     # Çorlu Belediyesi Spor Kulübü (Tekirdağ) -> Çorlu Belediyesi Gençlik Ve Spor Kulübü (Edirne)
    (13083, 2616, 28, "GRUP_B_FARKLI_IL"),    # FMV Işıkspor (Muğla) -> Fmv Işık Spor Kulübü (İstanbul)
    (16177, 2616, 22, "GRUP_B_BOS_IL"),       # Fmv Işık Üniversitesi Spor Kul (NULL) -> Fmv Işık Spor Kulübü (İstanbul)
    (13110, 2616, 20, "GRUP_B_FARKLI_IL"),    # Işık Spor (Edirne) -> Fmv Işık Spor Kulübü (İstanbul)
    (14456, 13092, 28, "GRUP_B_FARKLI_IL"),   # Marmaris Belediyesi Gençlik Spor Kulübü (Muğla) -> Marmaris Belediyesi (İzmir)
    (13242, 13092, 20, "GRUP_B_BOS_IL"),      # Marmaris Belediyespor (NULL) -> Marmaris Belediyesi (İzmir)
    (13938, 13092, 11, "GRUP_B_BOS_IL"),      # MARMARİS BL D . (NULL) -> Marmaris Belediyesi (İzmir)
    (13865, 4166, 27, "GRUP_B_FARKLI_IL"),    # Kınalıada Su S.-İst. (Kayseri) -> Kınalıada Su Sporları Kulübü (İstanbul)
    (13078, 4166, 19, "GRUP_B_FARKLI_IL"),    # Kınalıada (Antalya) -> Kınalıada Su Sporları Kulübü (İstanbul)
    (13382, 13175, 23, "GRUP_B_FARKLI_IL"),   # Akdeniz Yüzme İhtisas (İzmir) -> Akdeniz Yüzme İhtisas Kulübü Antalya (Antalya)
    (10199, 5675, 20, "GRUP_B_FARKLI_IL"),    # Sultanşehir Spor Kulübü (Kayseri) -> Sultanşehir Gençlik Ve Spor Kulübü (Sivas)
    (15279, 5134, 19, "GRUP_B_FARKLI_IL"),    # Pamukkale Üniversitesi Mensupları Spor (Isparta) -> Pamukkale Üniversitesi Mensupları Spor Kulübü (Denizli)
    (14460, 5134, 14, "GRUP_B_FARKLI_IL"),    # Pamukkale Üniversitesi Gençlik Spor (Muğla) -> Pamukkale Üniversitesi Mensupları Spor Kulübü (Denizli)
    (15197, 5134, 12, "GRUP_B_FARKLI_IL"),    # Pamukkale Üniversitesi Yüzme Spor Kulübü (Manisa) -> Pamukkale Üniversitesi Mensupları Spor Kulübü (Denizli)
    (16295, 1434, 17, "GRUP_B_FARKLI_IL"),    # Bayrampaşa Akademi Demir Spor Kulübü (Trabzon) -> Bayrampaşa Demir Spor Kulübü (İstanbul)
    (1809, 1810, 17, "GRUP_B_FARKLI_IL"),     # Buzadam Yüzme İhtisas Ve Gençl (Samsun) -> Buzadam Yüzme İhtisas Ve Gençlik Ve Spor Kulübü (Denizli)
    (25698, 7264, 16, "GRUP_B_FARKLI_IL"),    # Özel Bilfen Camlıca Orta Okulu (Trabzon) -> Özel Bilfen Çamlıca Ortaokulu (İstanbul)
    (13774, 13174, 16, "GRUP_B_FARKLI_IL"),   # Cansu Gençlik (İstanbul) -> Ankara Cansu Gençlik (Ankara)
    (15751, 796, 16, "GRUP_B_FARKLI_IL"),     # Gazi Üniversitesi (Adana) -> Ankara Gazi Üniversitesi Spor Kulübü (Ankara)
    (5146, 5144, 15, "GRUP_B_FARKLI_IL"),     # Pasifik Yüzme Spor Kulübü (Konya) -> Pasifik Su Sporları Kulübü (İstanbul)
    (13467, 12943, 12, "GRUP_B_FARKLI_IL"),   # Anadolu Üniversitesi Spor Kulübü (İzmir) -> Anadolu Üniversitesi (Eskişehir)
    (12945, 14291, 11, "GRUP_B_FARKLI_IL"),   # Yakın Doğu Üniversitesi (Trabzon) -> Yakın Doğu Üniversitesi Kıbrıs (Kıbrıs (KKTC))
    (3792, 3791, 11, "GRUP_B_FARKLI_IL"),     # Karşıyaka Belediyesi Spor Kulübü (Samsun) -> Karşıyaka Belediyesi Gençlik Ve Spor Kulübü Derneği (İzmir)
    (13863, 3089, 11, "GRUP_B_FARKLI_IL"),    # Heybeliada Su Spor Kulübü (Ankara) -> Heybeliada Su Sporları Kulübü Spor Derneği (İstanbul)
    (15179, 3550, 11, "GRUP_B_FARKLI_IL"),    # Dokuz Eylül Üniversitesi Gençlik Ve Spor Kulübü (Muğla) -> İzmir Dokuz Eylül Üniversitesi (İzmir)
    (15774, 4107, 10, "GRUP_B_FARKLI_IL"),    # Kükürtlü Tic.Ve San.Od.Ortaok. (Samsun) -> Kükürtlü Tic. ve San. Odası Ortaokulu (Bursa)
    (15570, 4107, 13, "GRUP_B_FARKLI_OKUL"),  # Bursa Kükürtlü Ticaret Ve Sanayi Odası (okul_mu=0) -> Kükürtlü Tic. ve San. Odası Ortaokulu (okul_mu=1)
    (13787, 13096, 10, "GRUP_B_FARKLI_IL"),   # DSİ Nilüfer Spor (Kayseri) -> DSİ Nilüfer (İstanbul)
    (7942, 7943, 10, "GRUP_B_BOS_IL"),        # Özel Sezin Lisesi (NULL) -> Özel Sezin Okulu (İstanbul)
    (4523, 4592, 10, "GRUP_B_FARKLI_IL"),     # Mersin Eğitim Vakfı Toros Spor Kulübü (Mersin) -> Mev Toros Spor Kulübü (Samsun)
    (5652, 3866, 10, "GRUP_B_FARKLI_IL"),     # Spor Aş Gençlik Ve Spor Kulübü (Samsun) -> Kayseri Spor Aş Spor Kulübü (Kayseri)
    (23413, 3770, 10, "GRUP_B_FARKLI_IL"),    # Karesi Gençlik Ve Spor Kulübü (Muğla) -> Karesi Belediyespor Kulübü Derneği (Balıkesir)
    (20079, 3531, 10, "GRUP_B_FARKLI_OKUL"),  # İstanbul İTÜ Geliştirme Vakfı Okulları Spc (okul_mu=1) -> İTÜ Geliştirme Vakfı Okulları Spor Kulübü (okul_mu=0)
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
    for src_id, dst_id, shared, kat in VERIFIED_MERGES:
        if src_id not in clubs or dst_id not in clubs:
            continue
        s, d = clubs[src_id], clubs[dst_id]
        rows_out.append({
            "kategori": kat,
            "id": s["id"],
            "eski_ad": s["kulup_adi"],
            "eski_il": s["il"] or "",
            "eski_okul": s["okul_mu"],
            "yaris_sayisi": s["toplam_yaris_sayisi"],
            "ortak_sporcu": shared,
            "islem": "BIRLESTIR_ORTAK_10_KESIN",
            "hedef_id": d["id"],
            "hedef_ad": d["kulup_adi"],
            "hedef_il": d["il"] or "",
            "hedef_okul": d["okul_mu"],
            "hedef_yaris_sayisi": d["toplam_yaris_sayisi"],
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_6_ortak10_kesin_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "kategori", "id", "eski_ad", "eski_il", "eski_okul", "yaris_sayisi",
                "ortak_sporcu", "islem", "hedef_id", "hedef_ad", "hedef_il", "hedef_okul", "hedef_yaris_sayisi",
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
