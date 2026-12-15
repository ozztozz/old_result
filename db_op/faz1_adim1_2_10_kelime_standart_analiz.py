# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.10 (Analiz): Kulüp İsimlerindeki Kelime Varyasyonları ve Yazım Standardizasyonu

Mevcut 8.123 kulüp adında Spor, Kulübü, Yüzme, İhtisas, Gençlik, Derneği,
Ortaokulu, İlkokulu, Lisesi, Koleji, Üniversitesi, İl, Ve vb. kelimelerin
farklı yazım/kesik/büyük-küçük harf varyasyonlarını tarar.

Salt-okunur analiz betiğidir.
"""
import csv
import re
import sqlite3
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

CHECKS = [
    ("KULUBU_VARYASYON", re.compile(r"\b(Kulubü|Kulüb|Kulub|Külübü|Külüb|Klübü|Klüb|Klubü|Klub|Kulübu|Kulü|Kulut)\b", re.IGNORECASE)),
    ("ORTA_ILK_OKUL_BOSLUK", re.compile(r"\b(Orta Okulu|İlk Okulu|İlokulu|İlköukulu|Ortaok|Ortao|Ortac|İlkok|Ortaoku)\b", re.IGNORECASE)),
    ("SPOR_YUZME_IHTISAS_TYPO", re.compile(r"\b(Sopr|Spr|Spc|Yuzme|Yüzm|Ihtisas|İhtis|İht|Gnç|Gençl|Genclik|Üniversit|Dernegi|Mudurlugu)\b", re.IGNORECASE)),
    ("BUYUK_HARF_IL_VE_SPOR", re.compile(r"\b(IL|VE|SPOR|KULÜBÜ|ORTAOKULU|İLKOKULU|LİSESİ)\b")),
    ("KOLEJ_OKUL_KESIK", re.compile(r"\b(Kolej|Okullar|Anado|Anadol|Lises|Lis)\b(?![a-zçğıöşü])")),
]


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = conn.execute("SELECT id, kulup_adi, il, okul_mu FROM kulupler ORDER BY id").fetchall()

    rows_out = []
    token_counts = Counter()
    for c in clubs:
        name = c["kulup_adi"]
        matched_cats = []
        matched_tokens = []
        for kat, pat in CHECKS:
            for m in pat.finditer(name):
                tok = m.group(0)
                matched_cats.append(kat)
                matched_tokens.append(tok)
                token_counts[(kat, tok)] += 1
        if matched_cats:
            rows_out.append({
                "id": c["id"],
                "kulup_adi": name,
                "il": c["il"] or "",
                "okul_mu": c["okul_mu"],
                "kategoriler": "+".join(sorted(set(matched_cats))),
                "bulunan_kelimeler": " | ".join(matched_tokens),
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_10_kelime_standart_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "kulup_adi", "il", "okul_mu", "kategoriler", "bulunan_kelimeler"],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Toplam varyasyon iceren kulup: {len(rows_out)}")
    for (kat, tok), cnt in token_counts.most_common(45):
        print(f"  {kat:25s} | {tok!r:18s} : {cnt}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
