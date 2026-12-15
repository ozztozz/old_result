# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.11 (Analiz): Kısa, Noktalamalı ve Şüpheli Rakamlı Kulüp Adları Taraması (Salt-Okunur)

Kategoriler:
1. KISA_AD: Toplam uzunluğu <= 4 veya generic ekler (Spor, Kulübü, SK, Yüzme) düşüldükten sonra <= 3 karakter kalanlar
2. NOKTALAMA: Adında olağandışı noktalama/özel karakter geçenler (*, ?, ;, :, !, =, +, _, [, ], {, }, <, >, |, ~, @, #, $, %, ^, &, \, çift boşluk/tire/nokta vb. veya genel noktalama)
3. SUPHELI_RAKAM: Adında rakam geçen ve standart okul/plaka/kuruluş yılı (19xx, 20xx, 100. Yıl, 75. Yıl, 15 Temmuz vb.) kalıpları dışında kalan veya derece/yaş/kod şüphesi taşıyanlar
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_PATH = BASE_DIR / "raporlar" / "faz1_adim1_2_11_supheli_adlar_analiz.csv"

GENERIC_TAIL_RE = re.compile(
    r"\b(?:spor|kulübü|kulubu|kulüb|yüzme|gençlik|ihtisas|akademi|sk|gsk|derneği)\b",
    re.IGNORECASE,
)

# Olağan Türkçe kulüp/okul adlarında nadiren görülen özel karakterler
WEIRD_PUNCT_RE = re.compile(r"[*?\[\]{}<>|~@#$%^_=+;:,!\"'\\()]|/{1}|\.{2,}|-{2,}|^\W|\W$")
# Normal kabul edilen noktalama sadece tek '.' (örn. Dr., Prof., 75.) veya tek '-' (örn. İl-İlçe) veya '&'
ANY_PUNCT_RE = re.compile(r"[^\w\sçğıöşüÇĞİÖŞÜ]", re.UNICODE)

# Rakam içerenler
DIGIT_RE = re.compile(r"\d")
SAFE_DIGIT_RE = re.compile(
    r"^(?:"
    r".*\b(?:18\d{2}|19\d{2}|20[0-2]\d)\b.*"  # Kuruluş/tarih yılı (1881, 1903, 1907, 2014 vb.)
    r"|.*\b(?:15\s*Temmuz|23\s*Nisan|19\s*Mayıs|29\s*Ekim|30\s*Ağustos|18\s*Mart|10\s*Kasım|23\s*Şubat|12\s*Şubat)\b.*"
    r"|.*\b(?:75\.?\s*Yıl|100\.?\s*Yıl|50\.?\s*Yıl|80\.?\s*Yıl|60\.?\s*Yıl|125\.?\s*Yıl)\b.*"
    r"|.*\b\d+\.?\s*(?:Yıl|İlkokulu|Ortaokulu|Lisesi|Anadolu|Mesleki|OSB|Etap)\b.*"
    r")$",
    re.IGNORECASE,
)


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        """
        SELECT k.id, k.kulup_adi, k.il, k.okul_mu,
               (SELECT COUNT(*) FROM yaris_sonuclari ys WHERE ys.kulup_id = k.id) AS sonuc_sayisi,
               (SELECT COUNT(DISTINCT ys.sporcu_id) FROM yaris_sonuclari ys WHERE ys.kulup_id = k.id) AS sporcu_sayisi
        FROM kulupler k
        ORDER BY k.id
        """
    ).fetchall()

    findings = []
    counts = {"KISA_AD": 0, "NOKTALAMA_OZEL": 0, "NOKTALAMA_DIGER": 0, "SUPHELI_RAKAM": 0}

    for r in rows:
        name = r["kulup_adi"] or ""
        stripped = GENERIC_TAIL_RE.sub("", name)
        stripped_alnum = re.sub(r"[\W_]+", "", stripped, flags=re.UNICODE)

        cats = []
        if len(name.strip()) <= 4 or len(stripped_alnum) <= 3:
            cats.append("KISA_AD")
            counts["KISA_AD"] += 1

        if WEIRD_PUNCT_RE.search(name):
            cats.append("NOKTALAMA_OZEL")
            counts["NOKTALAMA_OZEL"] += 1
        elif ANY_PUNCT_RE.search(name):
            cats.append("NOKTALAMA_DIGER")
            counts["NOKTALAMA_DIGER"] += 1

        if DIGIT_RE.search(name) and not SAFE_DIGIT_RE.match(name):
            cats.append("SUPHELI_RAKAM")
            counts["SUPHELI_RAKAM"] += 1

        if cats:
            findings.append({
                "id": r["id"],
                "kategoriler": "|".join(cats),
                "kulup_adi": name,
                "il": r["il"] or "",
                "okul_mu": r["okul_mu"],
                "sonuc_sayisi": r["sonuc_sayisi"],
                "sporcu_sayisi": r["sporcu_sayisi"],
            })

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT_PATH, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "kategoriler", "kulup_adi", "il", "okul_mu", "sonuc_sayisi", "sporcu_sayisi"],
        )
        writer.writeheader()
        writer.writerows(findings)

    print(f"Toplam taranan kulup: {len(rows)}")
    print(f"Bulgular: {len(findings)} kayit")
    for k, v in counts.items():
        print(f"  - {k}: {v}")
    print(f"Rapor: {REPORT_PATH}")


if __name__ == "__main__":
    main()
