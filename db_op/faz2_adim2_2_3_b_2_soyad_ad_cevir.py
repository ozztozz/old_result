# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.3.b.2: SOYAD Ad -> Ad SOYAD Sıra Düzeltmesi

Kapsam:
- İlk kelimesi BÜYÜK harf (noktasız), son kelimesi Title Case olan 60 kayıt:
  - 6 adet gerçek Ad Soyad (ZEYNEP Oezbay, GÖNÜL Uzun, BATUHAN Oecal, ALIM Seyhan,
    RASIM Goer, IDIL Bengisu Tunçbilek) -> sırası korunur, Ad SOYAD casing + Oe->Ö düzeltilir.
  - 54 adet gerçek SOYAD Ad (ör. 'TİRYAKİ Arda Sabri', 'CESMECİ Derin', 'KAYA Enver')
    -> ilk BÜYÜK kelime(ler) sona alınarak 'Ad SOYAD' yapılır.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

# İlk kelimesi zaten Ad olan istisna ID'ler (sırası çevrilmez, yalnızca casing/Oe düzeltilir)
AD_SOYAD_EXCEPTIONS = {138745, 138833, 138903, 138945, 139005, 161123}


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def tr_title_word(w: str) -> str:
    if not w:
        return w
    first = "İ" if w[0] == "i" else ("I" if w[0] == "ı" else w[0].upper())
    rest = w[1:].replace("İ", "i").replace("I", "ı").lower()
    return first + rest


def fix_oe_ue_ascii(s: str) -> str:
    s = re.sub(r"\bOe", "Ö", s)
    s = re.sub(r"oe", "ö", s)
    s = re.sub(r"\bUe", "Ü", s)
    s = re.sub(r"ue", "ü", s)
    return s


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"
    ).fetchall()

    actions = []
    for r in rows:
        sid = r["id"]
        name = r["sporcu_adi"] or ""
        cins = r["cinsiyet"]
        if not name or name.startswith("Maskeli") or cins == "Takım":
            continue
        if any(k in name.upper() for k in ("OKUL", "LİSE", "LISE", "KULÜB", "KULUB", "SPOR", "KOLEJ", "ÜNİVERSİTE")):
            continue

        toks = name.split()
        if len(toks) < 2:
            continue
        t0, tlast = toks[0], toks[-1]
        if "." in t0:
            continue
        if not (
            len(t0) >= 2
            and t0 == t0.upper()
            and any(ch.isalpha() for ch in t0)
            and len(tlast) >= 2
            and tlast[0].isupper()
            and any(ch.islower() for ch in tlast)
        ):
            continue

        if sid in AD_SOYAD_EXCEPTIONS:
            cleaned = fix_oe_ue_ascii(name)
            ctoks = cleaned.split()
            new_name = " ".join([tr_title_word(t) for t in ctoks[:-1]] + [tr_upper(ctoks[-1])])
            islem = "AD_SOYAD_CASING"
        else:
            # Baştaki tüm UPPER tokenları (ör. 'DEMİRCİO GLU' iki token) sona taşı
            split_idx = 0
            while split_idx < len(toks) - 1 and toks[split_idx] == toks[split_idx].upper() and any(ch.isalpha() for ch in toks[split_idx]):
                split_idx += 1
            surname_toks = toks[:split_idx]
            given_toks = toks[split_idx:]
            new_name = " ".join(given_toks + surname_toks)
            islem = "SOYAD_AD_CEVIR"

        actions.append({
            "id": sid,
            "eski_ad": name,
            "yeni_ad": new_name,
            "dogum_yili": r["dogum_yili"] or "",
            "cinsiyet": cins or "",
            "islem": islem,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_3_b_2_soyad_ad_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "dogum_yili", "cinsiyet", "islem"],
        )
        w.writeheader()
        w.writerows(actions)

    by_type = {}
    for a in actions:
        by_type[a["islem"]] = by_type.get(a["islem"], 0) + 1
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} {by_type}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["yeni_ad"], a["id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
