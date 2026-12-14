"""Faz 1 - Adım 1.2.6.b (Genel Tarama): Veritabanındaki tüm soyadı/doğum yılı taşma kümelerini bulur.

1) Başında doğum yılı (1950-2020) olup 'Mayıs/Nisan/Temmuz/Yıl' olmayan kulüpleri,
2) Az yarışlı (ys <= 5) ve tekil kulüp sayısı yüksek olan PDF/event kümelerini tarar.
Veritabanını değiştirmez.
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    cur = conn.cursor()

    # 1. Başında 19xx / 20xx yılı bulunan kulüpler (19 Mayıs vb. hariç)
    cur.execute("""
        SELECT k.id, k.kulup_adi, k.il,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt
        FROM kulupler k
        ORDER BY k.id
    """)
    year_leaks = []
    for cid, name, il, ys_cnt in cur.fetchall():
        if "*" in name:
            continue
        m = re.match(r'^(19[5-9]\d|20[0-2]\d)\b\s*(.+)', name)
        if m and not re.search(r'(?i)^(19\s*Mayıs|20\s*Temmuz|2023|1915|1919|1923|1903|1905|1907)', name):
            if not re.match(r'^\d{4}$', name.strip()):
                year_leaks.append((cid, name, il or "", ys_cnt))

    print(f"1) Başında doğum yılı/sayı taşması olabilecek kulüp: {len(year_leaks)}")
    for r in year_leaks:
        print("  ", r)

    # 2. Çok sayıda küçük (ys <= 5) yeni kulüp üreten event/dosya kümeleri
    cur.execute("""
        WITH small_clubs AS (
            SELECT kulup_id, COUNT(*) AS cnt
            FROM yaris_sonuclari
            GROUP BY kulup_id
            HAVING cnt <= 5
        )
        SELECT y.event_id, e.musabaka_adi, y.dosya_adi,
               COUNT(DISTINCT y.kulup_id) AS kucuk_kulup_sayisi,
               COUNT(*) AS satir_sayisi
        FROM yaris_sonuclari y
        JOIN small_clubs sc ON sc.kulup_id = y.kulup_id
        LEFT JOIN events e ON e.id = y.event_id
        GROUP BY y.event_id, y.dosya_adi
        HAVING kucuk_kulup_sayisi >= 15
        ORDER BY kucuk_kulup_sayisi DESC
        LIMIT 25
    """)
    clusters = cur.fetchall()
    print(f"\n2) Çok sayıda küçük kulüp (ys<=5) içeren PDF/Event kümeleri (top 25):")
    for c in clusters:
        print(f"  event={c[0]} | kucuk_kulup={c[3]:3d} | satir={c[4]:4d} | dosya={c[2]!r} | musabaka={c[1]!r}")

    out_csv = REPORT_DIR / "faz1_adim1_2_6_b_tasma_kumeleri_dry_run.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "musabaka_adi", "dosya_adi", "kucuk_kulup_sayisi", "satir_sayisi"])
        w.writerows(clusters)

    conn.close()
    print(f"\n[DRY-RUN] Küme raporu: {out_csv}")


if __name__ == "__main__":
    main()
