# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.2 & 2.2.3 (Analiz): sporcu_adi Kalite, Sembol, Mojibake ve Bitişik Ad Taraması (Salt-Okunur)
"""
import csv
import re
import sqlite3
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_PATH = BASE_DIR / "raporlar" / "faz2_adim2_2_2_isim_kalite_analiz.csv"


def main():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"
    ).fetchall()

    counts = Counter()
    findings = []

    for r in rows:
        name = r["sporcu_adi"] or ""
        if name.startswith("Maskeli sporcu"):
            continue
        reasons = []
        if name != name.strip() or "  " in name or re.search(r"[\r\n\t]", name):
            reasons.append("WHITESPACE")
        if any(ch in name for ch in ("Ã", "Å", "\ufffd")):
            reasons.append("MOJIBAKE")
        if re.search(r"[\[\]\(\){}<>*@#$%^_=+\\|]", name) and "(tk)" not in name.lower():
            reasons.append("SEMBOL")
        if re.search(r"[a-zçğıöşü]ı[a-zçğıöşü]", name) or re.search(r"[A-ZÇĞİÖŞÜ]ı", name):
            reasons.append("TURKCE_I_BOZUK")
        if " " not in name.strip() and len(name.strip()) >= 8 and r["cinsiyet"] != "Takım":
            reasons.append("TEK_KELIME_BITISIK")
        if re.search(r"[a-zçğıöşü][A-ZÇĞİÖŞÜ]", name):
            reasons.append("CAMEL_CASE")

        if reasons:
            for rs in reasons:
                counts[rs] += 1
            findings.append({
                "id": r["id"],
                "sorunlar": "|".join(reasons),
                "sporcu_adi": name,
                "dogum_yili": r["dogum_yili"] or "",
                "cinsiyet": r["cinsiyet"] or "",
            })

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT_PATH, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["id", "sorunlar", "sporcu_adi", "dogum_yili", "cinsiyet"])
        w.writeheader()
        w.writerows(findings)

    print(f"Taranan sporcu (Maskeli haric): {len(rows)}")
    print("Bulgular:", dict(counts))
    print(f"Toplam isaretlenen: {len(findings)}, Rapor: {REPORT_PATH}")
    for rs in ("MOJIBAKE", "WHITESPACE", "SEMBOL", "TEK_KELIME_BITISIK", "TURKCE_I_BOZUK"):
        ex = [f for f in findings if rs in f["sorunlar"]][:5]
        if ex:
            print(f"  [{rs}] ornekler:", [(x["id"], x["sporcu_adi"]) for x in ex])
    conn.close()


if __name__ == "__main__":
    main()
