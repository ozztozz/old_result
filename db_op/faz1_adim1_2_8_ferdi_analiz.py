# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.8 (Analiz): Ferdi / Kulüpsüz (Ferdi, Unattached, Bireysel vb.) Kayıtların Tespiti

Salt-okunur analiz betiğidir.
"""
import csv
import re
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

PATTERN = re.compile(
    r"\b(ferdi|ferd|unattached|bireysel|kulupsuz|sahsi|fd)\b",
    re.IGNORECASE,
)


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = conn.execute(
        "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler ORDER BY toplam_yaris_sayisi DESC, id"
    ).fetchall()

    rows_out = []
    for c in clubs:
        nf = tr_fold(c["kulup_adi"])
        if PATTERN.search(nf) or "(ferd" in nf or "unattach" in nf:
            ys_cnt = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id = ?", (c["id"],)).fetchone()[0]
            rows_out.append({
                "id": c["id"],
                "kulup_adi": c["kulup_adi"],
                "il": c["il"] or "",
                "okul_mu": c["okul_mu"],
                "yaris_sayisi": ys_cnt,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_8_ferdi_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "kulup_adi", "il", "okul_mu", "yaris_sayisi"],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Toplam tespit edilen kayit: {len(rows_out)}")
    for r in rows_out:
        print(f"  {r['id']:5d} | ys={r['yaris_sayisi']:6d} | okul={r['okul_mu']} | il={r['il']!r} | {r['kulup_adi']!r}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
