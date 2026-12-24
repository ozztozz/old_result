# -*- coding: utf-8 -*-
"""
Faz 3 - Adim 3.1 & 3.2: Sahte Istatistik Satirlari, sporcu_maskeli Bos String ve Eksik kulup_id Temizligi

Kapsam:
1. SAHTE_ISTATISTIK_SIL: `dosya_adi = 'Istatistik_Kulup_Genel.pdf'` veya `mesafe IS NULL AND stil IS NULL`
   olan sahte istatistik satirlari silinir.
2. SPORCU_MASKELI_NULL: `sporcu_maskeli = ''` olan 13.495 satir NULL yapilir.
3. KULUP_ID_DOLDUR: `kulup_id IS NULL` olan satirlarda, bagli sporcunun `sporcular.birincil_kulup_id`
   alani dolu ve sporcunun tum yarislarinda baska bir kulup_id yoksa (tek-kuluplu sporcu),
   `kulup_id = birincil_kulup_id` olarak doldurulur.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from collections import defaultdict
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

    # 1. Sahte istatistik satirlari
    stat_rows = conn.execute(
        """
        SELECT id, sporcu_id, kulup_id, dosya_adi, mesafe, stil, derece
        FROM yaris_sonuclari
        WHERE dosya_adi = 'Istatistik_Kulup_Genel.pdf'
           OR (mesafe IS NULL AND stil IS NULL)
        """
    ).fetchall()

    # 2. sporcu_maskeli = ''
    mask_empty_cnt = conn.execute(
        "SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_maskeli = ''"
    ).fetchone()[0]

    # 3. Tek-kuluplu sporcularda kulup_id IS NULL doldurma
    sp_clubs = defaultdict(set)
    for sid, kid in conn.execute("SELECT sporcu_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL"):
        sp_clubs[sid].add(kid)

    birincil = {
        r[0]: r[1]
        for r in conn.execute("SELECT id, birincil_kulup_id FROM sporcular WHERE birincil_kulup_id IS NOT NULL")
    }

    kulup_updates = []
    for yid, sid in conn.execute("SELECT id, sporcu_id FROM yaris_sonuclari WHERE kulup_id IS NULL"):
        bkid = birincil.get(sid)
        if not bkid:
            continue
        existing = sp_clubs.get(sid, set())
        if not existing or existing == {bkid}:
            kulup_updates.append((bkid, yid))

    if args.apply:
        cur = conn.cursor()
        try:
            if stat_rows:
                cur.executemany("DELETE FROM yaris_sonuclari WHERE id = ?", [(r["id"],) for r in stat_rows])
            cur.execute("UPDATE yaris_sonuclari SET sporcu_maskeli = NULL WHERE sporcu_maskeli = ''")
            if kulup_updates:
                cur.executemany("UPDATE yaris_sonuclari SET kulup_id = ? WHERE id = ?", kulup_updates)
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz3_adim3_1_3_2_uygulanan.csv" if args.apply else "faz3_adim3_1_3_2_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["metrik", "deger"])
        w.writerow(["sahte_istatistik_silinecek", len(stat_rows)])
        w.writerow(["sporcu_maskeli_null_yapilacak", mask_empty_cnt])
        w.writerow(["kulup_id_doldurulacak", len(kulup_updates)])

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"1) Sahte istatistik satirlari silinecek: {len(stat_rows)}")
    print(f"2) sporcu_maskeli '' -> NULL: {mask_empty_cnt}")
    print(f"3) Tek-kuluplu sporcularda kulup_id NULL -> birincil_kulup_id: {len(kulup_updates)}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
