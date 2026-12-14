# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.3.c: İl Eki Kaldırılarak Doğrulanmış Ana Kulüplerle Birleştirme

faz1_adim1_2_3_c_il_eki_dry_run.csv içindeki 'BIRLESTIR_ADAYI' kayıtlarından
yanlış birleştirme riski olan farklı-il/jenerik kulüpleri hariç tutarak yalnızca
il uyumlu ve doğrulanmış aynı-kulüp eşleşmelerini birleştirir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
ANALYSIS_CSV = REPORT_DIR / "faz1_adim1_2_3_c_il_eki_dry_run.csv"

# Farklı illerde aynı adı taşıyan jenerik/bağımsız kulüpler ve hariç tutulacak ID'ler
EXCLUDE_IDS = {
    2829,   # Giresun Şahin Spor -> Şahin (İstanbul)
    2830,   # Giresun Şahin Spor Kulübü -> Şahin (İstanbul)
    8949,   # Isparta lotus spor kulübü -> Lotus (Antalya)
    8955,   # Isparta Akdeniz Spor Kulübü -> Akdeniz (Antalya)
    10559,  # Adana Kurtuluş Spor Kulübü -> Kurtuluş
    10562,  # Gaziantep İmer Gençlik Spor Kulübü -> İmer
    13183,  # Büyükşehir elediye Bursa (OCR 'elediye' hatası)
    13800,  # Gazi Spor Kulübü/Gaziantep -> Gazi Spor Kulübü (Ankara)
    13842,  # Kale Spor Kulübü/Gaziantep -> Kale Spor Kulübü
    13893,  # Çanakkale Barbaros -> Barbaros (İzmir)
    13915,  # TEDAŞ/Bursa vs Hatay TEDAŞ (bölge şubeleri ayrı kalabilir)
    13059,  # Hatay TEDAŞ
    14146,  # Hatay Gençlik Spor Kulübü Hatay -> Hatay (ANALİG)
    14152,  # Giresun Sağlık Spor -> Sağlik Spor Kulübü
    14439,  # Gaziantep Kale Spor Kulübü -> Kale Spor Kulübü
    14707,  # Giresun Turkuaz -> Turkuaz Spor
    14710,  # Adana Sağlık Spor Kulübü -> Sağlik Spor Kulübü
    14847,  # Isparta Bölge Spor Kulübü -> Bölge Spor Kulübü
    14856,  # Sakarya Turkuaz Spor Kulübü -> Turkuaz Spor
    15651,  # Boss-Bolu -> Boss (İstanbul)
    21005,  # 15 Temmuz Şehitleri - İstanbul -> 15 Temmuz Şehitleri (Düzce)
    14938,  # İstanbul Fmv Işık Üniversitesi Ve Işık -> 12347 (Işik OCR)
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if not ANALYSIS_CSV.exists():
        raise FileNotFoundError(f"Analiz CSV bulunamadi: {ANALYSIS_CSV}")

    with open(ANALYSIS_CSV, encoding="utf-8-sig") as f:
        analysis_rows = list(csv.DictReader(f))

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Mevcut ID -> kulup_adi haritası (doğrulama için)
    existing_ids = {
        r["id"]: r["kulup_adi"]
        for r in conn.execute("SELECT id, kulup_adi FROM kulupler").fetchall()
    }

    report_rows = []
    for r in analysis_rows:
        if r["durum"] != "BIRLESTIR_ADAYI":
            continue
        cid = int(r["id"])
        if cid in EXCLUDE_IDS or not r["hedef_id"]:
            continue
        hid = int(r["hedef_id"])
        if cid not in existing_ids or hid not in existing_ids or cid == hid:
            continue

        report_rows.append({
            "id": cid,
            "eski_ad": existing_ids[cid],
            "ek_turu": r["ek_turu"],
            "tespit_edilen_il": r["tespit_edilen_il"],
            "islem": "BIRLESTIR_IL_EKI",
            "hedef_id": hid,
            "hedef_ad": existing_ids[hid],
            "yaris_sayisi": int(r["yaris_sayisi"]),
        })

    # Hedeflerin zincirleme silinmesini önle (eğer bir hedef_id başka bir satırda kaynak id ise hariç tut)
    source_ids = {rr["id"] for rr in report_rows}
    report_rows = [rr for rr in report_rows if rr["hedef_id"] not in source_ids]

    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_3_c_il_eki_temizle_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "ek_turu", "tespit_edilen_il",
                "islem", "hedef_id", "hedef_ad", "yaris_sayisi",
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
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
