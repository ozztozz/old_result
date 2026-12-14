"""Faz 1 - Adım 1.2.6.b.4 (Alt Uygulama 4): Kalan 5 sütun kaymalı sahte kulüp temizliği.

- 22641, 23497, 23502 -> Ferdi (id=2486) ile birleştirilir (sonuçlar korunur).
- 25937, 25834 -> kulup_id / birincil_kulup_id NULL yapılır, sahte kulüp silinir (sonuçlar korunur).
"""
import csv
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

FERDI_ID = 2486
MERGE_TO_FERDI = [22641, 23497, 23502]
NULL_AND_DELETE = [25937, 25834]


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    report_rows = []
    for cid in MERGE_TO_FERDI:
        k = cur.execute("SELECT kulup_adi FROM kulupler WHERE id = ?", (cid,)).fetchone()
        if not k:
            continue
        ys = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id = ?", (cid,)).fetchone()[0]
        sp = cur.execute("SELECT COUNT(*) FROM sporcular WHERE birincil_kulup_id = ?", (cid,)).fetchone()[0]
        merge_club(cur, cid, FERDI_ID)
        report_rows.append((cid, k[0], "BIRLESTIRILDI_FERDI", FERDI_ID, ys, sp))

    for cid in NULL_AND_DELETE:
        k = cur.execute("SELECT kulup_adi FROM kulupler WHERE id = ?", (cid,)).fetchone()
        if not k:
            continue
        ys = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id = ?", (cid,)).fetchone()[0]
        sp = cur.execute("SELECT COUNT(*) FROM sporcular WHERE birincil_kulup_id = ?", (cid,)).fetchone()[0]
        cur.execute("UPDATE yaris_sonuclari SET kulup_id = NULL, sporcu_kulup_tarihce_id = NULL WHERE kulup_id = ?", (cid,))
        cur.execute("UPDATE sporcular SET birincil_kulup_id = NULL WHERE birincil_kulup_id = ?", (cid,))
        cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id = ?", (cid,))
        cur.execute("DELETE FROM kulupler WHERE id = ?", (cid,))
        report_rows.append((cid, k[0], "NULL_YAPILDI_VE_SILINDI", "", ys, sp))

    conn.commit()
    rem_k = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_6_b_4_kalan5_uygulanan.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "kulup_adi", "islem", "hedef_id", "etkilenen_ys", "etkilenen_sp"])
        w.writerows(report_rows)

    print(f"[APPLY] İşlenen kayıt sayısı: {len(report_rows)}")
    print(f"[APPLY] Kalan kulupler sayısı: {rem_k}")
    print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
