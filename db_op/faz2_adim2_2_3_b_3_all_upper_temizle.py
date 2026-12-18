# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.3.b.3: Tamamı BÜYÜK Harfli (ALL_UPPER) Sporcu Adlarını 'Ad SOYAD' Biçimine Çevirme

Kapsam:
- cinsiyet != 'Takım', Maskeli değil, çok kelimeli ve tamamı BÜYÜK harfli (~10.770 kayıt).
- Kulüp/okul/yarış adı sızıntıları (OKUL, LİSE, KULÜP, SPOR, ÜNİVERSİTE vb.) hariç tutulur (2.2.3.d'ye kalır).
- İlk kelime(ler) Türkçe Title Case, son kelime Türkçe BÜYÜK harf yapılır.
  Noktalı ön adlarda (M.RIDVAN KAYA -> M.Rıdvan KAYA) parça bazlı Title Case uygulanır.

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

CLUB_SCHOOL_RE = re.compile(
    r"(?:\bOKUL\b|\bOKULLARI\b|ORTAOKUL|İLKOKUL|ILKOKUL|\bLİSESİ\b|\bLİSE\b|\bLISESI\b|"
    r"KULÜB|KULUB|\bSPOR\b|\bSPORLARI\b|KOLEJ|ÜNİVERSİTE|UNIVERSITE|BELEDİYE|BELEDIYE|GENÇLİK|GENCLIK)",
    re.IGNORECASE,
)


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def tr_title_part(w: str) -> str:
    if not w:
        return w
    first = "İ" if w[0] in ("i", "İ") else ("I" if w[0] in ("ı", "I") else w[0].upper())
    rest = w[1:].replace("İ", "i").replace("I", "ı").lower()
    return first + rest


def tr_title_token(tok: str) -> str:
    if "." in tok:
        return ".".join(tr_title_part(p) for p in tok.split("."))
    if "-" in tok:
        return "-".join(tr_title_part(p) for p in tok.split("-"))
    return tr_title_part(tok)


def format_ad_soyad(name: str) -> str:
    toks = name.split()
    if len(toks) < 2:
        return tr_upper(name)
    return " ".join([tr_title_token(t) for t in toks[:-1]] + [tr_upper(toks[-1])])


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
    skipped_club = 0
    for r in rows:
        sid = r["id"]
        name = r["sporcu_adi"] or ""
        cins = r["cinsiyet"]
        if not name or name.startswith("Maskeli") or cins == "Takım" or " " not in name:
            continue
        if name != name.upper() or not any(ch.isalpha() for ch in name):
            continue
        if CLUB_SCHOOL_RE.search(name):
            skipped_club += 1
            continue

        new_name = format_ad_soyad(name)
        if new_name != name:
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": new_name,
                "dogum_yili": r["dogum_yili"] or "",
                "cinsiyet": cins or "",
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_3_b_3_all_upper_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "dogum_yili", "cinsiyet"],
        )
        w.writeheader()
        w.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (Kulup/okul haric tutulan: {skipped_club})")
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
