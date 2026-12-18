# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.5 (Analiz): İsim Olamayacak / Şüpheli sporcu_adi Kayıtlarının Taraması (Salt-Okunur)
"""
import csv
import re
import sqlite3
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_PATH = BASE_DIR / "raporlar" / "faz2_adim2_2_5_isim_olmayan_analiz.csv"

GARBAGE_KW_RE = re.compile(
    r"\b(?:DQ|DSQ|DNF|DNS|TERK|YARIŞ|YARIS|METRE|STİL|STIL|BAYRAK|BARAJ|PUAN|SIRA|YAŞ|YAS|"
    r"KULÜP|KULUB|KULÜBÜ|OKUL|ORTAOKUL|İLKOKUL|LİSE|LISE|HAVUZ|DÖNÜŞ|ÇIKIŞ|DUVARA|DOKUN|POZİSYON|"
    r"FEDERASYON|MÜSABAKA|SONUÇ|DERECE|TURKİYE|TÜRKİYE|FERDİ|TAKIM|GRUP|SERİ)\b",
    re.IGNORECASE,
)


def main():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    counts = Counter()
    findings = []

    for r in conn.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"):
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        if not nm or nm.startswith("Maskeli") or r["cinsiyet"] == "Takım":
            continue

        reasons = []
        if re.search(r"\d", nm):
            reasons.append("RAKAM")
        if re.search(r"[^A-Za-zÇĞİÖŞÜçğıöşü\s.\-']", nm):
            reasons.append("SEMBOL")
        if len(nm.strip()) <= 2 or not any(ch.isalpha() for ch in nm):
            reasons.append("COK_KISA")
        if len(nm) > 40 or len(nm.split()) >= 5:
            reasons.append("COK_UZUN")
        if GARBAGE_KW_RE.search(nm):
            reasons.append("COP_KELIME")

        if reasons:
            for rs in reasons:
                counts[rs] += 1
            findings.append({
                "id": sid,
                "sorunlar": "|".join(reasons),
                "sporcu_adi": nm,
                "dogum_yili": r["dogum_yili"] or "",
                "cinsiyet": r["cinsiyet"] or "",
            })

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT_PATH, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["id", "sorunlar", "sporcu_adi", "dogum_yili", "cinsiyet"])
        w.writeheader()
        w.writerows(findings)

    print(f"Toplam supheli kayit: {len(findings)}")
    print("Kategoriler:", dict(counts))
    print(f"Rapor: {REPORT_PATH}")
    for cat in ("RAKAM", "SEMBOL", "COK_KISA", "COP_KELIME", "COK_UZUN"):
        ex = [x for x in findings if cat in x["sorunlar"]][:8]
        if ex:
            print(f"  [{cat}] ornekler:", [(x["id"], x["sporcu_adi"]) for x in ex])
    conn.close()


if __name__ == "__main__":
    main()
