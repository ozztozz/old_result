# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.3.b: Kesin Okul/Kulüp Denetimi Sonrası `okul_mu` Güncellemesi

Kapsam (36 kayıt):
- 0 -> 1 (21 gerçek okul): İsim ve kesin okul yarışı oranıyla doğrulanan okullar
- 1 -> 0 (15 kulüp/üniversite): Spor Kulübü unvanlı ve üniversite kayıtları

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TO_SCHOOL_IDS = [
    4943, 4251, 7510, 25793, 12301, 12519, 12863, 17035, 23970, 15934,
    12852, 16131, 17376, 6477, 25611, 15866, 15853, 15873, 12804, 15964, 15707,
]

TO_CLUB_IDS = [
    12368, 14294, 12970, 12964, 14157, 14855, 15425, 14869, 14889, 26151,
    14171, 14887, 1469, 4556, 6071,
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute("SELECT id, kulup_adi, il, okul_mu FROM kulupler").fetchall()
    }

    actions = []
    for cid in TO_SCHOOL_IDS:
        if cid in clubs and clubs[cid]["okul_mu"] != 1:
            actions.append({
                "id": cid,
                "kulup_adi": clubs[cid]["kulup_adi"],
                "il": clubs[cid]["il"] or "",
                "eski_okul_mu": clubs[cid]["okul_mu"],
                "yeni_okul_mu": 1,
            })
    for cid in TO_CLUB_IDS:
        if cid in clubs and clubs[cid]["okul_mu"] != 0:
            actions.append({
                "id": cid,
                "kulup_adi": clubs[cid]["kulup_adi"],
                "il": clubs[cid]["il"] or "",
                "eski_okul_mu": clubs[cid]["okul_mu"],
                "yeni_okul_mu": 0,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_3_b_okul_mu_final_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "kulup_adi", "il", "eski_okul_mu", "yeni_okul_mu"],
        )
        writer.writeheader()
        writer.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam guncellenecek kayit: {len(actions)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                cur.execute("UPDATE kulupler SET okul_mu = ? WHERE id = ?", (a["yeni_okul_mu"], a["id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
