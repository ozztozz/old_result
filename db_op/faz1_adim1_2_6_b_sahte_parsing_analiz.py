# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.6.b (Analiz): Sahte / Parsing Hatası / PDF Sütun Kayması Kulüp Kayıtları

Kategoriler:
1. EMAIL: '@' içerenler
2. KURAL_DISKALIFIYE: 'sw4', 'sw6', 'sw ', 'diskalifiye', 'baraj', 'mts ' vb.
3. SAYI_PUAN_DERECE: Yalnızca sayı/ondalık/saat/puan olanlar ('2026', '1.00', '61', '1.064', ':')
4. KISA_GARIP: Uzunluk <= 3 (bilinen kısaltmalar FB, GS, BJK, İTÜ, TED, FMV, TDİ, İBB, ABC, PEV, MEV, SEV, VKV, OMÜ, DSK, YK, SK hariç) veya harf içermeyenler
5. SUTUN_KAYMASI_SUPHELI: Başında/sonunda yıl/doğum tarihi ('1995 ', '2012 '), 'mhk', 'baskani', 'hakem', 'antrenor', 'kiz', 'erkek', 'bayan', 'final', 'seri', 'kulvar' vb. geçenler.

Salt-okunur analiz betiğidir.
"""
import csv
import re
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

KNOWN_SHORT_CLUBS = {
    "fb", "gs", "bjk", "itu", "ted", "fmv", "tdi", "ibb", "abc", "pev",
    "mev", "sev", "vkv", "omu", "dsk", "dsi", "yk", "sk", "gsk", "tvo",
    "odt", "iyk", "tyf", "gsb", "iho", "jug", "lfg", "uae", "ksa", "usa",
    "ita", "ger", "fra", "rus", "bul", "rou", "gre", "aze", "geo", "kktc",
}


def classify_club(name: str) -> str:
    s = (name or "").strip()
    nf = tr_fold(s)
    if "@" in s:
        return "1_EMAIL"
    if re.search(r"\b(sw\s*\d|diskalifiye|mts\b|baraj|derece|puan|kulvar|seri\b|final\b|mhk\b|baskani\b)", nf):
        return "2_KURAL_BARAJ_MHK"
    if re.fullmatch(r"[\d\s.,:/\-+]+", s) or ":" in s:
        return "3_SAYI_PUAN_DERECE"
    letters = re.findall(r"[A-Za-zÇĞİÖŞÜçğıöşü]", s)
    if not letters:
        return "3_SAYI_PUAN_DERECE"
    if len(s) <= 3 and nf not in KNOWN_SHORT_CLUBS:
        return "4_COK_KISA"
    if re.match(r"^(19[5-9]\d|20[0-2]\d)\b", s) and "mart" not in nf and "yil" not in nf and "olmp" not in nf:
        return "5_BASINDA_YIL_KAYMASI"
    if len(letters) <= 3 and len(s) >= 5:
        return "4_COK_KISA"
    return ""


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = conn.execute(
        "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler ORDER BY id"
    ).fetchall()

    rows_out = []
    for c in clubs:
        kat = classify_club(c["kulup_adi"])
        if not kat:
            continue
        ys_rows = conn.execute("""
            SELECT ys.id, ys.sporcu_id, s.sporcu_adi, ys.derece, ys.puan, ys.ham_satir, ys.dosya_adi
            FROM yaris_sonuclari ys
            LEFT JOIN sporcular s ON s.id = ys.sporcu_id
            WHERE ys.kulup_id = ?
            LIMIT 3
        """, (c["id"],)).fetchall()
        cnt = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id = ?", (c["id"],)).fetchone()[0]
        ornek_ham = " ;; ".join(
            f"[{r['dosya_adi'] or ''}] {r['sporcu_adi'] or ''} | der={r['derece'] or ''} | ham={r['ham_satir'] or ''}"
            for r in ys_rows
        )
        rows_out.append({
            "kategori": kat,
            "id": c["id"],
            "kulup_adi": c["kulup_adi"],
            "il": c["il"] or "",
            "okul_mu": c["okul_mu"],
            "yaris_sayisi": cnt,
            "ornek_sonuc": ornek_ham,
        })

    rows_out.sort(key=lambda x: (x["kategori"], -x["yaris_sayisi"], x["id"]))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_6_b_sahte_parsing_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["kategori", "id", "kulup_adi", "il", "okul_mu", "yaris_sayisi", "ornek_sonuc"],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    from collections import Counter
    counts = Counter(r["kategori"] for r in rows_out)
    print(f"Toplam supheli/sahte kayit: {len(rows_out)}")
    for k, v in sorted(counts.items()):
        print(f"  {k}: {v}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
