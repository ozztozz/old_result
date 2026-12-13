"""Faz 1 - Adım 1.2.1 (Geniş Kontrol - Dry-Run): kulup_adi içinde '(' veya ')' geçen tüm kayıtlar.

Veritabanını değiştirmez; tüm parantezli kulüpleri ve içerdikleri parantez ifadelerini
db_op/raporlar/faz1_adim1_2_1_parantez_dry_run.csv dosyasına yazar.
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

    cur.execute("""
        SELECT k.id, k.kulup_adi, k.il,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        WHERE k.kulup_adi LIKE '%(%' OR k.kulup_adi LIKE '%)%'
        ORDER BY k.id
    """)
    rows = cur.fetchall()
    conn.close()

    out_rows = []
    pos_counts = {}
    for cid, name, il, ys_cnt, sp_cnt, tr_cnt in rows:
        parens = re.findall(r'\([^)]*\)', name)
        balanced = name.count("(") == name.count(")") and len(parens) > 0
        if not balanced:
            konum = "DENGESIZ"
            icerik = name
        elif re.match(r'^\s*\([^)]*\)', name):
            konum = "BAS"
            icerik = " | ".join(parens)
        elif re.search(r'\([^)]*\)\s*$', name):
            konum = "SON"
            icerik = " | ".join(parens)
        else:
            konum = "ORTA"
            icerik = " | ".join(parens)

        pos_counts[konum] = pos_counts.get(konum, 0) + 1
        stripped = re.sub(r'\s*\([^)]*\)\s*', ' ', name)
        stripped = re.sub(r'\s+', ' ', stripped).strip()
        out_rows.append((cid, name, konum, icerik, stripped, il, ys_cnt, sp_cnt, tr_cnt))

    out_csv = REPORT_DIR / "faz1_adim1_2_1_parantez_dry_run.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "kulup_adi", "konum", "parantez_icerigi", "parantezsiz_aday", "il", "ys_cnt", "sp_cnt", "tr_cnt"])
        writer.writerows(out_rows)

    print(f"[DRY-RUN] Parantez içeren toplam kulüp: {len(out_rows)}")
    for k, v in pos_counts.items():
        print(f"  - {k}: {v}")
    print("\nÖrnekler (BAS / DENGESIZ / ORTA / SON):")
    for konum in ["BAS", "DENGESIZ", "ORTA", "SON"]:
        sample = [r for r in out_rows if r[2] == konum][:8]
        if sample:
            print(f"  [{konum}]")
            for s in sample:
                print(f"    id={s[0]:6d} | {s[1]!r} -> {s[4]!r}")
    print(f"\n[DRY-RUN] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
