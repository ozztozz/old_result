# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.4.i: dogum_yili=1960 Parsing Kayması Temizliği

Kapsam:
- dogum_yili = 1960 olan ~251 kayıt taranır.
- Aynı (norm_tr(sporcu_adi), cinsiyet) altında >= 2000 doğumlu gerçek sporcusuyla:
  1. AYNI_KULUP: Ortak kulup_id'ye sahip tekil >= 2000 adayı varsa, veya
  2. TEKIL_DB: Tüm DB'de tekil bir >= 2000 adayı varsa
  1960 kaydı gerçek >= 2000 sporcusuyla birleştirilir.
- Gerçek 1960 doğumlu Masters yüzücülere (ör. Aynur ÇARIKCIOĞLU) dokunulmaz.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    sp_clubs = defaultdict(set)
    for sid, kid in conn.execute("SELECT sporcu_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL"):
        sp_clubs[sid].add(kid)

    by_nc_2000 = defaultdict(list)
    rows_1960 = []
    for r in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular ORDER BY id"
    ):
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        if not nm or nm.startswith("Maskeli") or r["cinsiyet"] == "Takım":
            continue
        if r["birincil_kulup_id"] is not None:
            sp_clubs[sid].add(r["birincil_kulup_id"])
        if r["dogum_yili"] == 1960:
            rows_1960.append(dict(r))
        elif r["dogum_yili"] is not None and r["dogum_yili"] >= 2000:
            by_nc_2000[(norm_tr(nm), (r["cinsiyet"] or "").upper())].append(dict(r))

    actions = []
    for sp in rows_1960:
        sid = sp["id"]
        cands = by_nc_2000.get((norm_tr(sp["sporcu_adi"]), (sp["cinsiyet"] or "").upper()), [])
        if not cands:
            continue
        cc = [c for c in cands if sp_clubs[sid] & sp_clubs[c["id"]]]
        target = None
        neden = ""
        if len(cc) == 1:
            target = cc[0]
            neden = "AYNI_KULUP"
        elif len(cc) == 0 and len(cands) == 1:
            target = cands[0]
            neden = "TEKIL_DB"
        if target:
            actions.append({
                "silinen_id": sid,
                "silinen_ad": sp["sporcu_adi"],
                "hedef_id": target["id"],
                "hedef_ad": target["sporcu_adi"],
                "hedef_dy": target["dogum_yili"],
                "cinsiyet": sp["cinsiyet"] or "",
                "neden": neden,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_4_i_1960_kaymasi_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["silinen_id", "silinen_ad", "hedef_id", "hedef_ad", "hedef_dy", "cinsiyet", "neden"],
        )
        w.writeheader()
        w.writerows(actions)

    c_club = sum(1 for a in actions if a["neden"] == "AYNI_KULUP")
    c_db = sum(1 for a in actions if a["neden"] == "TEKIL_DB")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam 1960 kayit: {len(rows_1960)} | Birlestirilen: {len(actions)} (AYNI_KULUP: {c_club}, TEKIL_DB: {c_db})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                merge_athlete(cur, a["silinen_id"], a["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
