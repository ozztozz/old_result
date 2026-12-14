"""Faz 1 - Adım 1.2.8 (Dry-Run Analiz): Ferdi / Unattached / Bireysel kayıtları.

Veritabanını değiştirmez; tüm eşleşen kayıtları db_op/raporlar/faz1_adim1_2_8_ferdi_dry_run.csv
dosyasına yazar.
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

PAT = re.compile(r'(?i)(\bferd[iı]\b|\bunattached\b|\bbireysel\b|\bkul[üu]ps[üu]z\b|ferdi\s*\()')


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    cur = conn.cursor()

    cur.execute("""
        SELECT k.id, k.kulup_adi, k.il, k.okul_mu,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        ORDER BY ys_cnt DESC, k.id
    """)
    rows = []
    for cid, name, il, okul_mu, ys_cnt, sp_cnt, tr_cnt in cur.fetchall():
        if PAT.search(name):
            rows.append((cid, name, il or "", okul_mu, ys_cnt, sp_cnt, tr_cnt))
    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_8_ferdi_dry_run.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "kulup_adi", "il", "okul_mu", "ys_cnt", "sp_cnt", "tr_cnt"])
        w.writerows(rows)

    print(f"[DRY-RUN] Tespit edilen Ferdi/Unattached/Bireysel kayıt sayısı: {len(rows)}")
    for r in rows:
        print(f"  id={r[0]:6d} | ys={r[4]:6d} sp={r[5]:5d} tr={r[6]:5d} | il={r[2]!r} | {r[1]!r}")
    print(f"[DRY-RUN] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
