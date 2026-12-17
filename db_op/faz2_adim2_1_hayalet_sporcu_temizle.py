# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.1: 0 Yarışlı Hayalet Sporcular ve Dangling Tarihçe Temizliği

Kapsam:
1. yaris_sonuclari içinde hiçbir kaydı bulunmayan sporcular (0 yarışlı hayalet/maskeli artıklar)
2. Bu sporculara bağlı yetim sporcu_kulup_tarihce satırları
3. sporcular tablosunda karşılığı olmayan dangling sporcu_kulup_tarihce satırları

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    zero_race = conn.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet, s.birincil_kulup_id,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.sporcu_id = s.id) AS tr_cnt
        FROM sporcular s
        WHERE NOT EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.sporcu_id = s.id)
        ORDER BY s.id
        """
    ).fetchall()

    dangling_tr = conn.execute(
        """
        SELECT id, sporcu_id, kulup_id, toplam_yaris_sayisi
        FROM sporcu_kulup_tarihce
        WHERE sporcu_id IS NOT NULL AND sporcu_id NOT IN (SELECT id FROM sporcular)
        ORDER BY id
        """
    ).fetchall()

    actions = []
    for r in zero_race:
        actions.append({
            "tur": "SIL_SPORCU_0_YARIS",
            "id": r["id"],
            "sporcu_adi": r["sporcu_adi"],
            "dogum_yili": r["dogum_yili"] or "",
            "cinsiyet": r["cinsiyet"] or "",
            "birincil_kulup_id": r["birincil_kulup_id"] or "",
            "bagli_tarihce": r["tr_cnt"],
        })
    for r in dangling_tr:
        actions.append({
            "tur": "SIL_DANGLING_TARIHCE",
            "id": r["id"],
            "sporcu_adi": f"sporcu_id={r['sporcu_id']}, kulup_id={r['kulup_id']}",
            "dogum_yili": "",
            "cinsiyet": "",
            "birincil_kulup_id": r["kulup_id"] or "",
            "bagli_tarihce": 1,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_1_hayalet_sporcu_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["tur", "id", "sporcu_adi", "dogum_yili", "cinsiyet", "birincil_kulup_id", "bagli_tarihce"],
        )
        w.writeheader()
        w.writerows(actions)

    orphan_tr_cnt = sum(r["tr_cnt"] for r in zero_race)
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Silinecek 0 yarisli sporcu: {len(zero_race)} (bagli yetim tarihce: {orphan_tr_cnt})")
    print(f"Silinecek dangling tarihce: {len(dangling_tr)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            if dangling_tr:
                cur.executemany(
                    "DELETE FROM sporcu_kulup_tarihce WHERE id = ?",
                    [(r["id"],) for r in dangling_tr],
                )
            if zero_race:
                zero_ids = [(r["id"],) for r in zero_race]
                cur.executemany("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", zero_ids)
                cur.executemany("DELETE FROM sporcular WHERE id = ?", zero_ids)
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise
    conn.close()


if __name__ == "__main__":
    main()
