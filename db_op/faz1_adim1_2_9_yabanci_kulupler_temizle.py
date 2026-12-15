# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.9: Yabancı Kulüpler ve Ülke Takımları Mükerrer Birleştirme

Kapsam:
- Chernomorec Burgas (23935, 23595 -> 24117)
- Okeanos Greece (23957, 23477 -> 23687)
- Panathinaikos (23745 -> 24149)
- Goldswim Masters (24212 -> 24150)
- Georgia (16199, 16596 -> 2800)
- Azerbaijan (1203, 15054 -> 23793)
- Slovakia (16229 -> 15332)
- Kazakhstan (3882 -> 14904 + 'Kazakhstan.' -> 'Kazakhstan' nokta temizliği)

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

MERGE_MAP = [
    (23935, 24117, "BIRLESTIR_YABANCI"),  # Sc Chernomorest Burgas -> Swimming Club Chernomorec Burgas Bulgaria
    (23595, 24117, "BIRLESTIR_YABANCI"),  # Chernomorec Burgas -> Swimming Club Chernomorec Burgas Bulgaria
    (23957, 23687, "BIRLESTIR_YABANCI"),  # Okeanos Greek -> Okeanos Sport Club
    (23477, 23687, "BIRLESTIR_YABANCI"),  # Okeanos Ao-Greece -> Okeanos Sport Club
    (23745, 24149, "BIRLESTIR_YABANCI"),  # Panathınaıkos Sport Club -> Panathınaıkos Athletıc Club
    (24212, 24150, "BIRLESTIR_YABANCI"),  # Goldswim Masters -> Gold Swim Masters
    (16199, 2800, "BIRLESTIR_YABANCI"),   # Georgian Aquaic Snf -> Georgian Aquatic Sports National Federation-GEORGIAN
    (16596, 2800, "BIRLESTIR_YABANCI"),   # Georgian Swimming Team -> Georgian Aquatic Sports National Federation-GEORGIAN
    (1203, 23793, "BIRLESTIR_YABANCI"),   # Azerbaıjan Natıonal Team -> Azerbaijan
    (15054, 23793, "BIRLESTIR_YABANCI"),  # Azerbaijan ASF -> Azerbaijan
    (16229, 15332, "BIRLESTIR_YABANCI"),  # Slovakia Federation -> Slovakia
    (3882, 14904, "BIRLESTIR_YABANCI"),   # Kazakhstan National Swimming Team -> Kazakhstan.
]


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

    actions = []
    for src_id, dst_id, islem in MERGE_MAP:
        if src_id not in clubs or dst_id not in clubs:
            continue
        s, d = clubs[src_id], clubs[dst_id]
        actions.append({
            "id": src_id,
            "eski_ad": s["kulup_adi"],
            "il": s["il"] or "",
            "yaris_sayisi": s["toplam_yaris_sayisi"],
            "islem": islem,
            "hedef_id": dst_id,
            "hedef_ad": "Kazakhstan" if dst_id == 14904 else d["kulup_adi"],
        })

    if 14904 in clubs and clubs[14904]["kulup_adi"] == "Kazakhstan.":
        actions.append({
            "id": 14904,
            "eski_ad": "Kazakhstan.",
            "il": clubs[14904]["il"] or "",
            "yaris_sayisi": clubs[14904]["toplam_yaris_sayisi"],
            "islem": "YAZIM_DUZELT",
            "hedef_id": 14904,
            "hedef_ad": "Kazakhstan",
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_9_yabanci_kulupler_islem_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "il", "yaris_sayisi", "islem", "hedef_id", "hedef_ad"],
        )
        writer.writeheader()
        writer.writerows(actions)

    merges = sum(1 for a in actions if a["islem"] == "BIRLESTIR_YABANCI")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (Birlestirme: {merges})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "BIRLESTIR_YABANCI":
                    merge_club(cur, a["id"], a["hedef_id"])
            cur.execute("UPDATE kulupler SET kulup_adi = 'Kazakhstan' WHERE id = 14904 AND kulup_adi = 'Kazakhstan.'")
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
