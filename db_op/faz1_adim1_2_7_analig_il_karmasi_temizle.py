# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.7: ANALİG / İl Karması / Olimpik Destek & TOHM Standardizasyonu

Kurallar:
1. faz1_adim1_2_7_analig_il_karmasi_dry_run.csv içindeki SADECE_IL_ADI ve IL_KARMASI_KW
   kayıtları il bazında gruplanır (15475 İstanbul Anadolu İl Karması, 15555 İstanbul Avrupa
   İl Karması ve 14644 Kktc Karması ayrı korunur).
2. Her il grubundaki en yüksek yarış sayılı kayıt ana hedef seçilir, adı '<İl> İl Karması'
   ve okul_mu=0 olarak standardize edilir; aynı ilin diğer kayıtları (SADECE_IL_ADI,
   '<İl> Karması', yazım/büyük-küçük harf farkları) bu ana kayda birleştirilir.
3. Küçük yazım düzeltmeleri:
   - 14606: 'Denizli-2012 Olmp.Des Projesi' -> 'Denizli-2012 Olmp.Des.Projesi'
   - 25723: 'THOM' -> 'TOHM'

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
ANALIZ_CSV = REPORT_DIR / "faz1_adim1_2_7_analig_il_karmasi_dry_run.csv"

SPECIAL_KEEP_IDS = {15475, 15555, 14644}  # İstanbul Anadolu, İstanbul Avrupa, Kktc Karması

TYPO_RENAMES = {
    14606: "Denizli-2012 Olmp.Des.Projesi",
    25723: "TOHM",
    14644: "KKTC Karması",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler"
        ).fetchall()
    }

    with open(ANALIZ_CSV, encoding="utf-8-sig") as f:
        analiz_rows = list(csv.DictReader(f))

    groups = defaultdict(list)
    for r in analiz_rows:
        cid = int(r["id"])
        if cid not in clubs:
            continue
        kat = r["kategori"]
        if kat not in ("SADECE_IL_ADI", "IL_KARMASI_KW"):
            continue
        if cid in SPECIAL_KEEP_IDS:
            continue
        il = (clubs[cid]["il"] or r["il"] or "").strip()
        if not il:
            continue
        groups[il].append(clubs[cid])

    actions = []
    for il, items in sorted(groups.items()):
        # En yüksek yarış sayılı (eşitlikte adı zaten 'İl Karması' olan) kaydı hedef seç
        items_sorted = sorted(
            items,
            key=lambda x: (-x["toplam_yaris_sayisi"], 0 if "İl Karması" in x["kulup_adi"] else 1, x["id"]),
        )
        target = items_sorted[0]
        canonical_name = f"{il} İl Karması"
        if target["kulup_adi"] != canonical_name or target["okul_mu"] != 0:
            actions.append({
                "id": target["id"],
                "eski_ad": target["kulup_adi"],
                "il": il,
                "islem": "ISIM_OKUL_STANDARDIZE",
                "hedef_id": target["id"],
                "hedef_ad": canonical_name,
            })
        for src in items_sorted[1:]:
            actions.append({
                "id": src["id"],
                "eski_ad": src["kulup_adi"],
                "il": il,
                "islem": "BIRLESTIR_IL_KARMASI",
                "hedef_id": target["id"],
                "hedef_ad": canonical_name,
            })

    for cid, new_name in TYPO_RENAMES.items():
        if cid in clubs and clubs[cid]["kulup_adi"] != new_name:
            actions.append({
                "id": cid,
                "eski_ad": clubs[cid]["kulup_adi"],
                "il": clubs[cid]["il"] or "",
                "islem": "YAZIM_DUZELT",
                "hedef_id": cid,
                "hedef_ad": new_name,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_7_analig_il_karmasi_islem_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "il", "islem", "hedef_id", "hedef_ad"],
        )
        writer.writeheader()
        writer.writerows(actions)

    merges = sum(1 for a in actions if a["islem"] == "BIRLESTIR_IL_KARMASI")
    renames = len(actions) - merges
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (Birlestirme: {merges}, Isim/okul standardize: {renames})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "BIRLESTIR_IL_KARMASI":
                    merge_club(cur, a["id"], a["hedef_id"])
            for a in actions:
                if a["islem"] in ("ISIM_OKUL_STANDARDIZE", "YAZIM_DUZELT"):
                    cur.execute(
                        "UPDATE kulupler SET kulup_adi = ?, okul_mu = 0 WHERE id = ?",
                        (a["hedef_ad"], a["id"]),
                    )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
