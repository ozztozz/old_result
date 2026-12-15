# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.10: Kulüp İsimlerinde Kelime Varyasyonları ve Yazım Standardizasyonu

Standardize edilen kalıplar:
- Kulübü varyasyonları: Kulubü, Klübü, Külübü, Kulüb, Klüb, Klub, Kulü, Kulut -> Kulübü
- Okul varyasyonları: Orta Okulu/Ortaoku/Ortaok/Ortao/Ortac -> Ortaokulu;
  İlk Okulu/İlokulu/İlköukulu/İlkok -> İlkokulu; Lises/Lis -> Lisesi; Anadol/Anado -> Anadolu
- Spor / Gençlik: Sopr/SpR -> Spor; Gençl/Gnç -> Gençlik
- Büyük harf kalan ekler: SPOR -> Spor, KULÜBÜ -> Kulübü, IL -> İl, VE -> Ve,
  ORTAOKULU -> Ortaokulu, LİSESİ -> Lisesi, İHTİSAS -> İhtisas

Eğer düzeltme sonrası oluşan isim veritabanında zaten varsa (ve il çelişmiyorsa)
otomatik birleştirme önerilir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TYPO_REPLACEMENTS = [
    (re.compile(r"(?<!U-)\b(?:Kulubü|Klübü|Külübü|Kulüb|Klüb|Klub|Kulü|Kulut)\b", re.IGNORECASE), "Kulübü"),
    (re.compile(r"\b(?:Orta\s+Okulu|Ortaoku|Ortaok|Ortao|Ortac)\b", re.IGNORECASE), "Ortaokulu"),
    (re.compile(r"\b(?:İlk\s+Okulu|İlokulu|İlköukulu|İlkok)\b", re.IGNORECASE), "İlkokulu"),
    (re.compile(r"\b(?:Lises|Lis)\b(?![a-zçğıöşü])", re.IGNORECASE), "Lisesi"),
    (re.compile(r"\b(?:Anadol|Anado)\b(?![a-zçğıöşü])", re.IGNORECASE), "Anadolu"),
    (re.compile(r"\b(?:Sopr|SpR)\b", re.IGNORECASE), "Spor"),
    (re.compile(r"\b(?:Gençl(?!\s+K\b)|Gnç)\b", re.IGNORECASE), "Gençlik"),
]

CASE_REPLACEMENTS = [
    (re.compile(r"\bSPOR\b"), "Spor"),
    (re.compile(r"\bKULÜBÜ\b"), "Kulübü"),
    (re.compile(r"\bIL\b"), "İl"),
    (re.compile(r"\bVE\b"), "Ve"),
    (re.compile(r"\bORTAOKULU\b"), "Ortaokulu"),
    (re.compile(r"\bİLKOKULU\b"), "İlkokulu"),
    (re.compile(r"\bLİSESİ\b"), "Lisesi"),
    (re.compile(r"\bİHTİSAS\b"), "İhtisas"),
]

DUP_SUFFIX_RE = re.compile(r"\b(Ortaokulu|İlkokulu|Lisesi|Kulübü)\s+\1\b", re.IGNORECASE)


def standardize_words(name: str) -> str:
    if re.search(r"\bPlivacki\b", name, re.IGNORECASE):
        return name
    s = name
    for pat, repl in TYPO_REPLACEMENTS:
        s = pat.sub(repl, s)
    if any(ch.islower() for ch in s):
        for pat, repl in CASE_REPLACEMENTS:
            s = pat.sub(repl, s)
    s = DUP_SUFFIX_RE.sub(r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, il, okul_mu, toplam_yaris_sayisi FROM kulupler ORDER BY id"
        ).fetchall()
    }

    by_lower = {}
    for cid, c in clubs.items():
        key = c["kulup_adi"].lower()
        if key not in by_lower or c["toplam_yaris_sayisi"] > by_lower[key]["toplam_yaris_sayisi"]:
            by_lower[key] = c

    actions = []
    for cid, c in clubs.items():
        old_name = c["kulup_adi"]
        new_name = standardize_words(old_name)
        if new_name == old_name:
            continue
        existing = by_lower.get(new_name.lower())
        if existing and existing["id"] != cid:
            # Aynı isimde zaten kayıt varsa birleştir
            il1 = (c["il"] or "").lower()
            il2 = (existing["il"] or "").lower()
            if il1 and il2 and il1 != il2:
                # Farklı ildeyse birleştirme, isim çakışmasın diye atla
                continue
            actions.append({
                "id": cid,
                "eski_ad": old_name,
                "yeni_ad": new_name,
                "il": c["il"] or "",
                "islem": "BIRLESTIR_CAKISMA",
                "hedef_id": existing["id"],
                "hedef_ad": existing["kulup_adi"],
            })
        else:
            actions.append({
                "id": cid,
                "eski_ad": old_name,
                "yeni_ad": new_name,
                "il": c["il"] or "",
                "islem": "ISIM_STANDARDIZE",
                "hedef_id": cid,
                "hedef_ad": new_name,
            })
            by_lower[new_name.lower()] = {**c, "kulup_adi": new_name}

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_10_kelime_standart_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "il", "islem", "hedef_id", "hedef_ad"],
        )
        writer.writeheader()
        writer.writerows(actions)

    merges = sum(1 for a in actions if a["islem"] == "BIRLESTIR_CAKISMA")
    renames = len(actions) - merges
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (Isim standardize: {renames}, Cakisan birlestirme: {merges})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "BIRLESTIR_CAKISMA":
                    merge_club(cur, a["id"], a["hedef_id"])
            for a in actions:
                if a["islem"] == "ISIM_STANDARDIZE":
                    cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (a["yeni_ad"], a["id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
