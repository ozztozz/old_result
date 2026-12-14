"""Faz 1 - Adım 1.2.6.b.5 (Dry-Run Analiz): event=1120 (2007-10-KASIMYARISLARI.pdf) kulüpleri.

Kulüp sütunu olmayan bu PDF'ten oluşan soyadı-kulüpler ile başka yarışlarda da geçen
gerçek kulüpleri ayırmak için db_op/raporlar/faz1_adim1_2_6_b_5_kasim2007_dry_run.csv üretir.
Veritabanını değiştirmez.
"""
import argparse
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def main():
    parser = argparse.ArgumentParser(description="1.2.6.b.5: event=1120 (2007-10-KASIMYARISLARI.pdf) analizi.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        cur.execute("""
            SELECT k.id, k.kulup_adi,
                   SUM(CASE WHEN y.event_id = 1120 THEN 1 ELSE 0 END) AS e1120_ys,
                   SUM(CASE WHEN y.event_id != 1120 THEN 1 ELSE 0 END) AS other_ys,
                   (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
                   MIN(CASE WHEN y.event_id = 1120 THEN s2.sporcu_adi END) AS ornek_sp,
                   MIN(CASE WHEN y.event_id = 1120 THEN y.ham_satir END) AS ornek_ham
            FROM kulupler k
            JOIN yaris_sonuclari y ON y.kulup_id = k.id
            LEFT JOIN sporcular s2 ON s2.id = y.sporcu_id
            WHERE k.id IN (SELECT DISTINCT kulup_id FROM yaris_sonuclari WHERE event_id = 1120 AND kulup_id IS NOT NULL)
            GROUP BY k.id
            ORDER BY other_ys ASC, e1120_ys DESC, k.id
        """)
        rows = cur.fetchall()
        conn.close()

        out_csv = REPORT_DIR / "faz1_adim1_2_6_b_5_kasim2007_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "kulup_adi", "event1120_ys", "baska_event_ys", "birincil_sp_cnt", "ornek_sporcu", "ornek_ham_satir"])
            w.writerows(rows)

        only_1120 = [r for r in rows if r[3] == 0]
        shared = [r for r in rows if r[3] > 0]
        print(f"[DRY-RUN] event=1120 toplam kulüp: {len(rows)} (Sadece bu PDF'te={len(only_1120)}, Başka eventlerde de var={len(shared)})")
        print("\nSadece bu PDF'te geçenlerden ilk 25:")
        for r in only_1120[:25]:
            print(f"  id={r[0]:5d} | ys={r[2]:2d} | {r[1]!r} | sp={r[5]!r} | ham={r[6]!r}")
        print("\nBaşka eventlerde de geçenlerden ilk 10:")
        for r in shared[:10]:
            print(f"  id={r[0]:5d} | e1120={r[2]:2d} other={r[3]:4d} | {r[1]!r} | ham={r[6]!r}")
        print(f"\n[DRY-RUN] Rapor: {out_csv}")
    else:
        print("[ERROR] Önce dry-run incelemesi bekleniyor.")


if __name__ == "__main__":
    main()
