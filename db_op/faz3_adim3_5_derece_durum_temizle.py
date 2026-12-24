# -*- coding: utf-8 -*-
"""
Faz 3 - Adim 3.5: sira/baraj/uyari_notu Bos String, DQ->DSQ ve disk./td. Durum Temizligi

Kapsam:
1. `sira = ''` -> NULL (1.448)
2. `baraj = ''` -> NULL (4.724)
3. `uyari_notu = ''` -> NULL (772.615)
4. `derece = 'DQ'` -> 'DSQ' (208)
5. `ham_satir` icinde `disk.` bulunan ve `derece_saniye IS NOT NULL` olan diskalifiye satirlari:
   `derece = 'DSQ'`, `derece_saniye = NULL`, `uyari_notu = 'Diskalifiye (Süre: <eski_derece>)'` (uyari_notu bossa).
6. `ham_satir` icinde `td.` bulunan ve `uyari_notu` bos olan takim disi satirlari:
   `uyari_notu = 'Takım Dışı (EXH)'` (gecerli sure korunur).

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

RE_DISK = re.compile(r"(?:^|\s)disk\.", re.IGNORECASE)
RE_TD = re.compile(r"(?:^|\s)td\.", re.IGNORECASE)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    sira_emp = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sira = ''").fetchone()[0]
    baraj_emp = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE baraj = ''").fetchone()[0]
    uyari_emp = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE uyari_notu = ''").fetchone()[0]
    dq_cnt = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE derece = 'DQ'").fetchone()[0]

    disk_updates = []
    td_updates = []
    for r in conn.execute(
        """
        SELECT id, derece, derece_saniye, uyari_notu, ham_satir
        FROM yaris_sonuclari
        WHERE ham_satir IS NOT NULL
          AND (ham_satir LIKE '%disk.%' OR ham_satir LIKE '%td.%')
        """
    ):
        ham = r["ham_satir"] or ""
        if RE_DISK.search(ham) and r["derece_saniye"] is not None:
            note = r["uyari_notu"] if (r["uyari_notu"] or "").strip() else f"Diskalifiye (Süre: {r['derece']})"
            disk_updates.append((note, r["id"]))
        elif RE_TD.search(ham) and not (r["uyari_notu"] or "").strip():
            td_updates.append(("Takım Dışı (EXH)", r["id"]))

    if args.apply:
        cur = conn.cursor()
        try:
            cur.execute("UPDATE yaris_sonuclari SET sira = NULL WHERE sira = ''")
            cur.execute("UPDATE yaris_sonuclari SET baraj = NULL WHERE baraj = ''")
            cur.execute("UPDATE yaris_sonuclari SET uyari_notu = NULL WHERE uyari_notu = ''")
            cur.execute("UPDATE yaris_sonuclari SET derece = 'DSQ' WHERE derece = 'DQ'")
            if disk_updates:
                cur.executemany(
                    "UPDATE yaris_sonuclari SET derece = 'DSQ', derece_saniye = NULL, uyari_notu = ? WHERE id = ?",
                    disk_updates,
                )
            if td_updates:
                cur.executemany(
                    "UPDATE yaris_sonuclari SET uyari_notu = ? WHERE id = ?",
                    td_updates,
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz3_adim3_5_uygulanan.csv" if args.apply else "faz3_adim3_5_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["metrik", "deger"])
        w.writerow(["sira_empty_null", sira_emp])
        w.writerow(["baraj_empty_null", baraj_emp])
        w.writerow(["uyari_notu_empty_null", uyari_emp])
        w.writerow(["dq_to_dsq", dq_cnt])
        w.writerow(["disk_timed_to_dsq", len(disk_updates)])
        w.writerow(["td_uyari_notu_eklenecek", len(td_updates)])

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"1) Bos string -> NULL: sira={sira_emp}, baraj={baraj_emp}, uyari_notu={uyari_emp}")
    print(f"2) DQ -> DSQ: {dq_cnt}")
    print(f"3) disk. sureli -> DSQ (derece_saniye=NULL): {len(disk_updates)}")
    print(f"4) td. -> uyari_notu='Takım Dışı (EXH)': {len(td_updates)}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
