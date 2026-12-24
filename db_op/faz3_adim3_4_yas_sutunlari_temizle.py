# -*- coding: utf-8 -*-
"""
Faz 3 - Adim 3.4: sporcu_yas Bos String ve hesaplanan_yas Tamamlama / Senkronizasyon

Kapsam:
1. `sporcu_yas = ''` -> NULL (2.149 satir)
2. `hesaplanan_yas` doldurma & duzeltme:
   `sporcular.dogum_yili` ve `events.yaris_tarihi_baslangic` bilinen tum satirlarda
   `yas = CAST(substr(yaris_tarihi_baslangic, 1, 4) AS INTEGER) - dogum_yili` (4 <= yas <= 99)
   hesaplanir; NULL veya farkli olan satirlar guncellenir.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    sp_yas_empty = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_yas = ''").fetchone()[0]

    fill_cnt = conn.execute(
        """
        SELECT COUNT(*)
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        JOIN events e ON e.id = y.event_id
        WHERE y.hesaplanan_yas IS NULL
          AND s.dogum_yili IS NOT NULL
          AND e.yaris_tarihi_baslangic IS NOT NULL AND e.yaris_tarihi_baslangic != ''
          AND (CAST(substr(e.yaris_tarihi_baslangic, 1, 4) AS INTEGER) - s.dogum_yili) BETWEEN 4 AND 99
        """
    ).fetchone()[0]

    fix_cnt = conn.execute(
        """
        SELECT COUNT(*)
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        JOIN events e ON e.id = y.event_id
        WHERE y.hesaplanan_yas IS NOT NULL
          AND s.dogum_yili IS NOT NULL
          AND e.yaris_tarihi_baslangic IS NOT NULL AND e.yaris_tarihi_baslangic != ''
          AND (CAST(substr(e.yaris_tarihi_baslangic, 1, 4) AS INTEGER) - s.dogum_yili) BETWEEN 4 AND 99
          AND y.hesaplanan_yas != (CAST(substr(e.yaris_tarihi_baslangic, 1, 4) AS INTEGER) - s.dogum_yili)
        """
    ).fetchone()[0]

    if args.apply:
        cur = conn.cursor()
        try:
            cur.execute("UPDATE yaris_sonuclari SET sporcu_yas = NULL WHERE sporcu_yas = ''")
            cur.execute(
                """
                UPDATE yaris_sonuclari
                SET hesaplanan_yas = (
                    SELECT CAST(substr(e.yaris_tarihi_baslangic, 1, 4) AS INTEGER) - s.dogum_yili
                    FROM sporcular s, events e
                    WHERE s.id = yaris_sonuclari.sporcu_id
                      AND e.id = yaris_sonuclari.event_id
                )
                WHERE EXISTS (
                    SELECT 1
                    FROM sporcular s, events e
                    WHERE s.id = yaris_sonuclari.sporcu_id
                      AND e.id = yaris_sonuclari.event_id
                      AND s.dogum_yili IS NOT NULL
                      AND e.yaris_tarihi_baslangic IS NOT NULL AND e.yaris_tarihi_baslangic != ''
                      AND (CAST(substr(e.yaris_tarihi_baslangic, 1, 4) AS INTEGER) - s.dogum_yili) BETWEEN 4 AND 99
                      AND (
                          yaris_sonuclari.hesaplanan_yas IS NULL
                          OR yaris_sonuclari.hesaplanan_yas != (CAST(substr(e.yaris_tarihi_baslangic, 1, 4) AS INTEGER) - s.dogum_yili)
                      )
                )
                """
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz3_adim3_4_uygulanan.csv" if args.apply else "faz3_adim3_4_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["metrik", "deger"])
        w.writerow(["sporcu_yas_empty_null", sp_yas_empty])
        w.writerow(["hesaplanan_yas_doldurulacak", fill_cnt])
        w.writerow(["hesaplanan_yas_duzeltilecek", fix_cnt])

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"1) sporcu_yas ''->NULL: {sp_yas_empty}")
    print(f"2) hesaplanan_yas doldurulacak: {fill_cnt} | duzeltilecek: {fix_cnt}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
