# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.5: Serper API Yanlış İl Eşleşmelerinin Temizlenmesi

1. Başka ildeki adaş kulüpten çekildiği doğrulanan 10 kulübün Serper iletişim/konum alanları
   (adres, telefon, web_sitesi, google_maps_url, instagram, facebook, enlem, boylam, iletisim_guncellenme_tarihi)
   NULL yapılır.
2. 4592 ('Mev Toros Spor Kulübü'): il 'Samsun' -> 'Mersin' olarak düzeltilir.
3. 18829 ('Yıldızkent Borsa İstanbul Anadolu Lis'): Erzurum'daki 18819 ('Yıldızkent Borsa İstanbul Anadolu Lisesi')
   ile birleştirilir (Serper iletişim bilgileri ana kayda aktarılır).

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

WRONG_SERPER_IDS = [1000, 1027, 1943, 2072, 2789, 3200, 3542, 3894, 4213, 5192]
SERPER_COLS = [
    "adres", "telefon", "web_sitesi", "google_maps_url",
    "instagram", "facebook", "enlem", "boylam", "iletisim_guncellenme_tarihi",
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    actions = []
    for cid in WRONG_SERPER_IDS:
        r = conn.execute(
            "SELECT id, kulup_adi, il, adres, telefon, web_sitesi FROM kulupler WHERE id=?",
            (cid,),
        ).fetchone()
        if r:
            actions.append({
                "id": r["id"],
                "kulup_adi": r["kulup_adi"],
                "il": r["il"] or "",
                "islem": "SERPER_ALANLARI_SIFIRLA",
                "detay": f"adres={r['adres'] or ''}",
            })

    r4592 = conn.execute("SELECT id, kulup_adi, il FROM kulupler WHERE id=4592").fetchone()
    if r4592 and r4592["il"] != "Mersin":
        actions.append({
            "id": 4592,
            "kulup_adi": r4592["kulup_adi"],
            "il": r4592["il"] or "",
            "islem": "IL_DUZELT",
            "detay": f"{r4592['il']} -> Mersin",
        })

    r18829 = conn.execute("SELECT id, kulup_adi, il FROM kulupler WHERE id=18829").fetchone()
    r18819 = conn.execute("SELECT id, kulup_adi, il FROM kulupler WHERE id=18819").fetchone()
    if r18829 and r18819:
        actions.append({
            "id": 18829,
            "kulup_adi": r18829["kulup_adi"],
            "il": r18829["il"] or "",
            "islem": "BIRLESTIR",
            "detay": f"-> 18819 ({r18819['kulup_adi']}, {r18819['il']})",
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_5_serper_celiski_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "kulup_adi", "il", "islem", "detay"])
        writer.writeheader()
        writer.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            set_clause = ", ".join(f"{col} = NULL" for col in SERPER_COLS)
            for cid in WRONG_SERPER_IDS:
                cur.execute(f"UPDATE kulupler SET {set_clause} WHERE id = ?", (cid,))
            if r4592 and r4592["il"] != "Mersin":
                cur.execute("UPDATE kulupler SET il = 'Mersin' WHERE id = 4592")
            if r18829 and r18819:
                merge_club(cur, 18829, 18819)
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise
    conn.close()


if __name__ == "__main__":
    main()
