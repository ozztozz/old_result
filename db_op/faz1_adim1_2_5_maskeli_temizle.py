# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.5: Maskeli Kulüp Kayıtlarının Temizlenmesi

İşlemler:
1. 18715 Kuzey ER sporcusunun birincil_kulup_id değerini 26259 ('t *') yerine gerçek kulübü
   4532 ('Mersin Gençlerbirliği Spor Kulübü') olarak düzeltir ve sahte tarihçe kaydını siler.
2. 1'er yarışı bulunan 3 maskeli kulüp kaydını (10195 's y', 10196 '* ky', 26231 '** de *e*i*su *E*')
   canlı motor kuralıyla uyumlu şekilde 2486 ('Ferdi') kulübüne birleştirir.
3. 0 yarışlı 10 yıldızlı kulüp kaydını (26171..26178, 26258..26265) ve bunlara bağlı
   0 yarışlı yetim maskeli sporcu kayıtlarını temizler (167163 kaydının birincil kulübü 2486 yapılır).

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

FERDI_ID = 2486
MERGE_TO_FERDI_IDS = [10195, 10196, 26231]
ZERO_RESULT_STAR_IDS = [26171, 26172, 26177, 26178, 26258, 26259, 26260, 26262, 26263, 26265]
ORPHAN_ATHLETE_IDS = [167120, 167123, 167160, 168237, 168609, 168661, 168723, 168779]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, il, toplam_yaris_sayisi FROM kulupler"
        ).fetchall()
    }

    rows_out = []
    for cid in MERGE_TO_FERDI_IDS:
        if cid in clubs:
            c = clubs[cid]
            rows_out.append({
                "id": cid,
                "kulup_adi": c["kulup_adi"],
                "il": c["il"] or "",
                "islem": "BIRLESTIR_FERDI",
                "hedef_id": FERDI_ID,
                "hedef_ad": clubs[FERDI_ID]["kulup_adi"] if FERDI_ID in clubs else "Ferdi",
            })

    for cid in ZERO_RESULT_STAR_IDS:
        if cid in clubs:
            c = clubs[cid]
            rows_out.append({
                "id": cid,
                "kulup_adi": c["kulup_adi"],
                "il": c["il"] or "",
                "islem": "SIL_YETIM_YILDIZLI",
                "hedef_id": "",
                "hedef_ad": "",
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_5_maskeli_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "kulup_adi", "il", "islem", "hedef_id", "hedef_ad"],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islenecek maskeli kulup: {len(rows_out)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            # 1) 18715 Kuzey ER -> gerçek kulübü 4532
            cur.execute("UPDATE sporcular SET birincil_kulup_id = 4532 WHERE id = 18715 AND birincil_kulup_id = 26259")
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = 18715 AND kulup_id = 26259")

            # 2) 167163 kaydının birincil kulübünü Ferdi yap
            cur.execute("UPDATE sporcular SET birincil_kulup_id = ? WHERE id = 167163", (FERDI_ID,))

            # 3) 0 yarışlı yetim maskeli sporcuları sil
            placeholders = ",".join("?" for _ in ORPHAN_ATHLETE_IDS)
            cur.execute(
                f"DELETE FROM sporcular WHERE id IN ({placeholders}) AND id NOT IN (SELECT DISTINCT sporcu_id FROM yaris_sonuclari WHERE sporcu_id IS NOT NULL)",
                ORPHAN_ATHLETE_IDS,
            )

            # 4) 1'er yarışlı maskeli kulüpleri Ferdi'ye birleştir
            for cid in MERGE_TO_FERDI_IDS:
                if cid in clubs:
                    merge_club(cur, cid, FERDI_ID)

            # 5) 0 yarışlı yıldızlı kulüpleri sil
            for cid in ZERO_RESULT_STAR_IDS:
                if cid in clubs:
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id = ?", (cid,))
                    cur.execute("DELETE FROM kulupler WHERE id = ?", (cid,))

            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
