"""Faz 1 - Adım 1.2.7 (Alt Uygulama 2): TOHM ve Olimpik Destek Projesi standardizasyonu."""
import csv
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

UPDATES = {
    6077: "TOHM Adana",
    6078: "TOHM Ankara",
    6079: "TOHM Bursa",
    6080: "TOHM İzmir",
    6081: "TOHM Kayseri",
    6082: "TOHM Trabzon",
    25723: "TOHM",
    14606: "Denizli-2012 Olmp.Des.Projesi",
}


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    applied = []
    for cid, new_name in UPDATES.items():
        row = cur.execute("SELECT kulup_adi FROM kulupler WHERE id = ?", (cid,)).fetchone()
        if not row or row[0] == new_name:
            continue
        old_name = row[0]
        existing = cur.execute("SELECT id FROM kulupler WHERE kulup_adi = ? AND id != ?", (new_name, cid)).fetchone()
        if existing:
            merge_club(cur, cid, existing[0])
            applied.append((cid, old_name, new_name, "BIRLESTIRILDI", existing[0]))
        else:
            cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
            applied.append((cid, old_name, new_name, "GUNCELLENDI", ""))

    conn.commit()
    rem_k = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_7_tohm_olmp_uygulanan.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id"])
        w.writerows(applied)

    print(f"[APPLY] İşlenen kayıt: {len(applied)}")
    print(f"[APPLY] Kalan kulupler sayısı: {rem_k}")
    print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
