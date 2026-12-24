# -*- coding: utf-8 -*-
"""
Faz 3 - Adim 3.3: yaris_no, yas_grubu Bos Stringler ve cinsiyet Standardizasyonu

Kapsam:
1. `yaris_no = ''` -> NULL (26 satir)
2. `yas_grubu = ''` -> NULL (47.337 satir)
3. `cinsiyet` standardizasyonu:
   - 'Erkekler' -> 'Erkek'
   - 'Kızlar' -> 'Kadın'
   - 'Karışık' -> 'Karma'
4. `cinsiyet` bos/NULL (7.899 satir):
   - Bagli `sporcular.cinsiyet` ('ERKEK'->'Erkek', 'KADIN'->'Kadın') veya `canli_yaris_dosyalari.cinsiyet`
     uzerinden doldurulur; hala bilinmeyen '' -> NULL yapilir.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

CINS_MAP = {
    "Erkekler": "Erkek",
    "ERKEK": "Erkek",
    "Kızlar": "Kadın",
    "KADIN": "Kadın",
    "Karışık": "Karma",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    yno_empty = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE yaris_no = ''").fetchone()[0]
    yg_empty = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE yas_grubu = ''").fetchone()[0]

    std_counts = {}
    for old_val, new_val in CINS_MAP.items():
        cnt = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE cinsiyet = ?", (old_val,)).fetchone()[0]
        if cnt:
            std_counts[f"{old_val}->{new_val}"] = cnt

    # Bos / NULL cinsiyet doldurma
    fill_from_sp = conn.execute(
        """
        SELECT COUNT(*)
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        WHERE (y.cinsiyet IS NULL OR y.cinsiyet = '')
          AND s.cinsiyet IN ('ERKEK', 'KADIN')
        """
    ).fetchone()[0]

    rem_empty = conn.execute(
        """
        SELECT COUNT(*)
        FROM yaris_sonuclari y
        LEFT JOIN sporcular s ON s.id = y.sporcu_id
        WHERE y.cinsiyet = ''
          AND COALESCE(s.cinsiyet, '') NOT IN ('ERKEK', 'KADIN')
        """
    ).fetchone()[0]

    if args.apply:
        cur = conn.cursor()
        try:
            cur.execute("UPDATE yaris_sonuclari SET yaris_no = NULL WHERE yaris_no = ''")
            cur.execute("UPDATE yaris_sonuclari SET yas_grubu = NULL WHERE yas_grubu = ''")
            for old_val, new_val in CINS_MAP.items():
                cur.execute("UPDATE yaris_sonuclari SET cinsiyet = ? WHERE cinsiyet = ?", (new_val, old_val))
            cur.execute(
                """
                UPDATE yaris_sonuclari
                SET cinsiyet = (
                    SELECT CASE s.cinsiyet WHEN 'ERKEK' THEN 'Erkek' WHEN 'KADIN' THEN 'Kadın' END
                    FROM sporcular s WHERE s.id = yaris_sonuclari.sporcu_id
                )
                WHERE (cinsiyet IS NULL OR cinsiyet = '')
                  AND EXISTS (
                      SELECT 1 FROM sporcular s
                      WHERE s.id = yaris_sonuclari.sporcu_id AND s.cinsiyet IN ('ERKEK', 'KADIN')
                  )
                """
            )
            cur.execute("UPDATE yaris_sonuclari SET cinsiyet = NULL WHERE cinsiyet = ''")
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz3_adim3_3_uygulanan.csv" if args.apply else "faz3_adim3_3_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["metrik", "deger"])
        w.writerow(["yaris_no_null", yno_empty])
        w.writerow(["yas_grubu_null", yg_empty])
        for k, v in std_counts.items():
            w.writerow([f"cinsiyet_std_{k}", v])
        w.writerow(["cinsiyet_sporcudan_doldur", fill_from_sp])
        w.writerow(["cinsiyet_kalan_empty_null", rem_empty])

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"yaris_no ''->NULL: {yno_empty} | yas_grubu ''->NULL: {yg_empty}")
    print("cinsiyet standardizasyon:", std_counts)
    print(f"cinsiyet bos/NULL -> sporcudan doldurulacak: {fill_from_sp} | kalan ''->NULL: {rem_empty}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
