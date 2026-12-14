# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4: Mükerrer Kulüp İsimlerinin Birleştirilmesi (Salt-Okunur Analiz)

4 Katmanlı Tespit:
- Katman A (TAM_NORMALIZASYON): Noktalama/boşluk/büyük-küçük harf/Türkçe karakter katlaması sonrası birebir aynı adlar
  (farklı ildeki aynı isimli okullar ayrıştırılır).
- Katman B (ORTAK_ILETISIM): Aynı telefon, instagram veya web_sitesi değerini paylaşan kulüpler.
- Katman C (KOK_ESLESME): safe_club_stem() kökü aynı olan kulüpler (okul hariç, aynı il veya il boş).
- Katman D (YUKSEK_BENZERLIK): Aynı ilde (veya il boş) olup benzerliği >= %90 olan çiftler
  (İlkokulu/Ortaokulu/Lisesi ve 1./2./75. Yıl gibi sayı farkları hariç tutulur).
"""
import csv
import difflib
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import safe_club_stem, tr_fold

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

SCHOOL_WORDS = ("ilkokulu", "ortaokulu", "lisesi", "koleji", "okullari", "okulu", "imam hatip", "anaokulu")
SCHOOL_LEVEL_WORDS = ("ilkokulu", "ortaokulu", "lisesi", "anaokulu", "ilkogretim")


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def norm_exact(name: str) -> str:
    s = tr_fold(name or "")
    s = re.sub(r"[.\-,/()'\"]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def is_school(r: dict) -> bool:
    if r["okul_mu"]:
        return True
    nf = tr_fold(r["kulup_adi"])
    return any(w in nf for w in SCHOOL_WORDS)


def school_level(name: str) -> str:
    nf = tr_fold(name)
    for w in SCHOOL_LEVEL_WORDS:
        if w in nf:
            return w
    return ""


def numbers_in(name: str):
    return tuple(re.findall(r"\d+", name))


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT id, kulup_adi, okul_mu, il, adres, telefon, web_sitesi, instagram,
                   toplam_yaris_sayisi, toplam_sporcu_sayisi
            FROM kulupler
            ORDER BY id
            """
        ).fetchall()
        if "*" not in r["kulup_adi"]
    ]

    by_id = {r["id"]: r for r in rows}
    seen_pairs = set()
    report_rows = []

    def add_pair(katman, r1, r2, score, reason):
        # En çok yarışa sahip olanı hedef seç
        a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        pair_key = (b["id"], a["id"])
        if pair_key in seen_pairs:
            return
        seen_pairs.add(pair_key)
        report_rows.append({
            "katman": katman,
            "benzerlik": f"{score:.2f}",
            "neden": reason,
            "kaynak_id": b["id"],
            "kaynak_ad": b["kulup_adi"],
            "kaynak_il": b["il"] or "",
            "kaynak_okul": b["okul_mu"],
            "kaynak_yaris": b["toplam_yaris_sayisi"],
            "hedef_id": a["id"],
            "hedef_ad": a["kulup_adi"],
            "hedef_il": a["il"] or "",
            "hedef_okul": a["okul_mu"],
            "hedef_yaris": a["toplam_yaris_sayisi"],
        })

    # Katman A: Tam normalizasyon eşleşmesi
    exact_groups = defaultdict(list)
    for r in rows:
        exact_groups[norm_exact(r["kulup_adi"])].append(r)

    for k, grp in exact_groups.items():
        if len(grp) < 2 or not k:
            continue
        grp.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        master = grp[0]
        for other in grp[1:]:
            # Farklı ildeki aynı isimli okulları hariç tut
            if (is_school(master) or is_school(other)) and master["il"] and other["il"] and tr_lower(master["il"]) != tr_lower(other["il"]):
                continue
            add_pair("A_TAM_NORMALIZASYON", master, other, 1.00, f"norm='{k}'")

    # Katman B: Ortak telefon / instagram / web_sitesi
    for field in ("telefon", "instagram", "web_sitesi"):
        f_groups = defaultdict(list)
        for r in rows:
            val = (r[field] or "").strip()
            if not val or len(val) < 5:
                continue
            val_norm = re.sub(r"[\s\-()]+", "", val.lower()) if field == "telefon" else val.lower().rstrip("/")
            if field == "telefon" and len(val_norm) < 7:
                continue
            f_groups[val_norm].append(r)
        for val_norm, grp in f_groups.items():
            if len(grp) < 2 or len(grp) > 6:
                continue
            grp.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
            master = grp[0]
            for other in grp[1:]:
                # Aynı telefon farklı okul kademeleri (İlkokulu vs Ortaokulu) olmamalı
                if school_level(master["kulup_adi"]) != school_level(other["kulup_adi"]):
                    continue
                add_pair("B_ORTAK_ILETISIM", master, other, 1.00, f"{field}={val_norm}")

    # Katman C: safe_club_stem() eşleşmesi (okul hariç)
    stem_groups = defaultdict(list)
    for r in rows:
        if is_school(r):
            continue
        st = safe_club_stem(r["kulup_adi"])
        if st and len(st) >= 4 and not st.isdigit():
            stem_groups[st].append(r)

    for st, grp in stem_groups.items():
        if len(grp) < 2:
            continue
        grp.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        master = grp[0]
        for other in grp[1:]:
            if master["il"] and other["il"] and tr_lower(master["il"]) != tr_lower(other["il"]):
                continue
            add_pair("C_KOK_ESLESME", master, other, 0.98, f"stem='{st}'")

    # Katman D: Yüksek bulanık benzerlik (>= 0.90) — aynı il içinde bloklayarak hızlı tara
    il_buckets = defaultdict(list)
    for r in rows:
        il_key = tr_lower(r["il"] or "BOS")
        il_buckets[il_key].append(r)

    for il_key, bucket in il_buckets.items():
        n = len(bucket)
        # Çok büyük bloklarda ilk 4 karaktere göre alt-blokla
        sub_buckets = defaultdict(list)
        for r in bucket:
            ne = norm_exact(r["kulup_adi"])
            if len(ne) >= 5:
                sub_buckets[ne[:4]].append((r, ne))
        for prefix, items in sub_buckets.items():
            if len(items) < 2:
                continue
            m = len(items)
            for i in range(m):
                r1, n1 = items[i]
                for j in range(i + 1, m):
                    r2, n2 = items[j]
                    if n1 == n2:
                        continue
                    if school_level(r1["kulup_adi"]) != school_level(r2["kulup_adi"]):
                        continue
                    if numbers_in(n1) != numbers_in(n2):
                        continue
                    ratio = difflib.SequenceMatcher(None, n1, n2).ratio()
                    if ratio >= 0.90:
                        add_pair("D_YUKSEK_BENZERLIK", r1, r2, ratio, f"ratio={ratio:.2f}")

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_4_mukerrer_analiz_dry_run.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "katman", "benzerlik", "neden",
                "kaynak_id", "kaynak_ad", "kaynak_il", "kaynak_okul", "kaynak_yaris",
                "hedef_id", "hedef_ad", "hedef_il", "hedef_okul", "hedef_yaris",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    counts = defaultdict(int)
    for rr in report_rows:
        counts[rr["katman"]] += 1

    print(f"Toplam aday cift: {len(report_rows)}")
    print("Katman dagilimi:", dict(counts))
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
