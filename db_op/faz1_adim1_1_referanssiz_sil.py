"""Faz 1 - Adım 1.1: Hiçbir tabloda referansı olmayan kulüplerin tespiti ve temizliği.

Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez,
etkilenecek kayıtları db_op/raporlar/ altına CSV olarak yazar.
"""
import argparse
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def find_unreferenced(cur):
    cur.execute("""
        SELECT
            k.id,
            k.kulup_adi,
            k.okul_mu,
            k.il,
            k.toplam_sporcu_sayisi,
            k.toplam_yaris_sayisi,
            k.ilk_yaris_tarihi,
            k.son_yaris_tarihi,
            k.adres,
            k.telefon,
            k.web_sitesi,
            k.google_maps_url,
            k.instagram,
            k.facebook
        FROM kulupler k
        WHERE NOT EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.kulup_id = k.id)
          AND NOT EXISTS (SELECT 1 FROM sporcular s WHERE s.birincil_kulup_id = k.id)
          AND NOT EXISTS (SELECT 1 FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id)
        ORDER BY k.id
    """)
    cols = [d[0] for d in cur.description]
    return cols, cur.fetchall()


def main():
    parser = argparse.ArgumentParser(description="Referanssız kulüpleri tespit et / sil.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        cols, rows = find_unreferenced(cur)
        out_csv = REPORT_DIR / "faz1_adim1_1_referanssiz_kulupler_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["islem", *cols])
            for r in rows:
                writer.writerow(["DRY_RUN_SILINECEK", *r])
        conn.close()
        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı.")
        print(f"[DRY-RUN] Tespit edilen referanssız kulüp sayısı: {len(rows)}")
        print(f"[DRY-RUN] Rapor dosyası: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cols, rows = find_unreferenced(cur)
        ids = [r[0] for r in rows]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            cur.execute(f"DELETE FROM kulupler WHERE id IN ({placeholders})", ids)
            conn.commit()
        out_csv = REPORT_DIR / "faz1_adim1_1_referanssiz_kulupler_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["islem", *cols])
            for r in rows:
                writer.writerow(["SILINDI", *r])
        conn.close()
        print(f"[APPLY] Silinen referanssız kulüp sayısı: {len(rows)}")
        print(f"[APPLY] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
