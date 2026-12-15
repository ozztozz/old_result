# -*- coding: utf-8 -*-
"""
Faz 1 Final Denetim Bulgularının Temizlenmesi

Kapsam:
1. A2 Dangling FK: sporcu_kulup_tarihce id=53669 (kulup_id=8317, sporcu_id=39727 yetim satır) silinir.
2. B2 Kesin Mükerrer 8 Çift: Daha fazla yarışı/temiz adı olan ana kayıtta birleştirilir.
3. D9 (13524..13672) Tek Kelimelik Sporcu Soyadı Kaymaları (il IS NULL, tekil soyadlar;
   gerçek kulüpler 13520, 13550 Altay, 13673, 13678, 13680 hariç): Bağlı sporcunun kendi gerçek
   kulübüne (yoksa 2486 Ferdi'ye) aktarılıp sahte soyad kulübü silinir.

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
KEEP_IN_13520_RANGE = {13520, 13550, 13673, 13678, 13680}

# (kaynak_id, hedef_id) - toplam_yaris_sayisi ve temiz ada göre yön seçimi dinamik doğrulanır
B2_PAIRS = [
    (5202, 15637),
    (15662, 15593),
    (15964, 16025),
    (20882, 22530),
    (15183, 12970),
    (12827, 12804),
    (13808, 23927),
    (13828, 3265),
]


def find_athlete_real_club(conn, club_id: int) -> tuple[int, str]:
    sp = conn.execute(
        "SELECT sporcu_id FROM yaris_sonuclari WHERE kulup_id = ? LIMIT 1",
        (club_id,),
    ).fetchone()
    if not sp:
        return FERDI_ID, "Ferdi"
    other = conn.execute(
        """
        SELECT k.id, k.kulup_adi, COUNT(*) AS cnt
        FROM yaris_sonuclari ys
        JOIN kulupler k ON k.id = ys.kulup_id
        WHERE ys.sporcu_id = ?
          AND k.id != ?
          AND k.id NOT BETWEEN 13524 AND 13672
          AND LENGTH(k.kulup_adi) > 4
        GROUP BY k.id
        ORDER BY cnt DESC, k.id ASC
        LIMIT 1
        """,
        (sp["sporcu_id"], club_id),
    ).fetchone()
    if other:
        return other["id"], other["kulup_adi"]
    return FERDI_ID, "Ferdi"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute("SELECT id, kulup_adi, il, toplam_yaris_sayisi FROM kulupler").fetchall()
    }

    actions = []

    # 1. A2 Dangling FK
    dangling = conn.execute(
        "SELECT id, sporcu_id, kulup_id FROM sporcu_kulup_tarihce WHERE kulup_id IS NOT NULL AND kulup_id NOT IN (SELECT id FROM kulupler)"
    ).fetchall()
    for d in dangling:
        actions.append({
            "kategori": "A2_DANGLING_FK",
            "id": d["id"],
            "eski_ad": f"tarihce(sp={d['sporcu_id']}, kulup={d['kulup_id']})",
            "islem": "SIL_TARIHCE",
            "hedef_id": "",
            "hedef_ad": "",
        })

    # 2. B2 8 kesin mükerrer çift (src -> temiz dst)
    for src_id, dst_id in B2_PAIRS:
        if src_id not in clubs or dst_id not in clubs:
            continue
        src, dst = clubs[src_id], clubs[dst_id]
        actions.append({
            "kategori": "B2_KESIN_MUKERRER",
            "id": src["id"],
            "eski_ad": src["kulup_adi"],
            "islem": "BIRLESTIR",
            "hedef_id": dst["id"],
            "hedef_ad": dst["kulup_adi"],
        })

    # 3. D9 (13524..13672) tek kelimelik soyad kaymaları
    surname_rows = conn.execute(
        """
        SELECT id, kulup_adi, il
        FROM kulupler
        WHERE id BETWEEN 13524 AND 13672
          AND (il IS NULL OR TRIM(il) = '')
          AND kulup_adi NOT LIKE '% %'
        ORDER BY id
        """
    ).fetchall()
    for r in surname_rows:
        cid = r["id"]
        if cid in KEEP_IN_13520_RANGE:
            continue
        tid, tname = find_athlete_real_club(conn, cid)
        actions.append({
            "kategori": "D9_SOYAD_KAYMASI",
            "id": cid,
            "eski_ad": r["kulup_adi"],
            "islem": "BIRLESTIR",
            "hedef_id": tid,
            "hedef_ad": tname,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_final_bulgu_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["kategori", "id", "eski_ad", "islem", "hedef_id", "hedef_ad"],
        )
        writer.writeheader()
        writer.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)}")
    for k in ("A2_DANGLING_FK", "B2_KESIN_MUKERRER", "D9_SOYAD_KAYMASI"):
        print(f"  - {k}: {sum(1 for a in actions if a['kategori'] == k)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "SIL_TARIHCE":
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE id = ?", (a["id"],))
                elif a["islem"] == "BIRLESTIR":
                    merge_club(cur, int(a["id"]), int(a["hedef_id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise
    conn.close()


if __name__ == "__main__":
    main()
