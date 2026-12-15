# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.8: Ferdi / Kulüpsüz Kayıtların Tekilleştirilmesi

Kurallar:
1. 6894 ('Ö.Beyoğlu Saint Benoit Fransız Lisesi Ferdi') gerçek okul kaydı olduğu için
   2486 Ferdi'ye değil, aynı adlı 6893 ('Ö.Beyoğlu Saint Benoit Fransız Lisesi') kaydına birleştirilir.
2. faz1_adim1_2_8_ferdi_analiz.csv içindeki kalan 83 Ferdi/Bireysel/Unattached kaydı
   ana 2486 ('Ferdi') kaydına birleştirilir.
3. 2486 ('Ferdi') kaydının il alanı NULL, okul_mu=0 olarak temizlenir.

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
ANALIZ_CSV = REPORT_DIR / "faz1_adim1_2_8_ferdi_analiz.csv"

FERDI_ID = 2486
SAINT_BENOIT_SRC = 6894
SAINT_BENOIT_DST = 6893


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, il, okul_mu, toplam_yaris_sayisi FROM kulupler"
        ).fetchall()
    }

    with open(ANALIZ_CSV, encoding="utf-8-sig") as f:
        analiz_rows = list(csv.DictReader(f))

    actions = []
    for r in analiz_rows:
        cid = int(r["id"])
        if cid not in clubs or cid == FERDI_ID:
            continue
        if cid == SAINT_BENOIT_SRC:
            if SAINT_BENOIT_DST in clubs:
                actions.append({
                    "id": cid,
                    "eski_ad": clubs[cid]["kulup_adi"],
                    "il": clubs[cid]["il"] or "",
                    "yaris_sayisi": r["yaris_sayisi"],
                    "islem": "BIRLESTIR_OKUL",
                    "hedef_id": SAINT_BENOIT_DST,
                    "hedef_ad": clubs[SAINT_BENOIT_DST]["kulup_adi"],
                })
            continue
        actions.append({
            "id": cid,
            "eski_ad": clubs[cid]["kulup_adi"],
            "il": clubs[cid]["il"] or "",
            "yaris_sayisi": r["yaris_sayisi"],
            "islem": "BIRLESTIR_FERDI",
            "hedef_id": FERDI_ID,
            "hedef_ad": "Ferdi",
        })

    if FERDI_ID in clubs and clubs[FERDI_ID]["il"]:
        actions.append({
            "id": FERDI_ID,
            "eski_ad": clubs[FERDI_ID]["kulup_adi"],
            "il": clubs[FERDI_ID]["il"] or "",
            "yaris_sayisi": clubs[FERDI_ID]["toplam_yaris_sayisi"],
            "islem": "TEMIZLE_FERDI_IL_NULL",
            "hedef_id": FERDI_ID,
            "hedef_ad": "Ferdi",
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_8_ferdi_islem_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "il", "yaris_sayisi", "islem", "hedef_id", "hedef_ad"],
        )
        writer.writeheader()
        writer.writerows(actions)

    merges = sum(1 for a in actions if a["islem"].startswith("BIRLESTIR"))
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (Birlestirme: {merges})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"].startswith("BIRLESTIR"):
                    merge_club(cur, a["id"], a["hedef_id"])
            cur.execute("UPDATE kulupler SET il = NULL, okul_mu = 0 WHERE id = ?", (FERDI_ID,))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
