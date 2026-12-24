# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.13: event_id=761 Bozuk Fontlu 8 ResultList PDF'inin Gorsel OCR ile Kurtarilmasi

Kapsam:
- event_id=761 (`ANKARA-11-12 YAS SEM BARAJ GECME...`) altindaki 8 `ResultList_*.pdf` dosyasi
  (4539, 4541, 4543, 4545, 4548, 4551, 4553, 4555).
- Bu PDF'lerin metin katmanindaki font eslemesi bozuk oldugundan `sporcu_id` 60980..61250 araligindaki
  174 sporcu adi kirik/tek kelime (`Met`, `Mstaf`, `Tiu`, `Mert K`, `Bat Krama` vb.) olarak kaydedilmistir.
- PDF'ler `canli_yaris_dosyalari` URL'lerinden indirilir (yerel `ocr_cache_761/` klasorunde onbelleklenir),
  `PyMuPDF (fitz)` ile goruntu olarak render edilir ve `RapidOCR` ile okunur.
- `(dosya_adi, derece, dogum_yili)` (+ gerekirse kirik ad benzerligi) uzerinden `yaris_sonuclari`
  satirlariyla eslestirilir; mevcut temiz sporcusu varsa birlestirilir, yoksa adi duzeltilir.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import difflib
import re
import sqlite3
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

import fitz
from rapidocr_onnxruntime import RapidOCR

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
CACHE_DIR = BASE_DIR / "ocr_cache_761"

RE_TIME = re.compile(r"^(?:\d{1,2}:)?\d{2}\.\d{2}$")
RE_YEAR = re.compile(r"^(?:19\d{2}|20[0-2]\d)$")


def norm_tr(s: str) -> str:
    return (
        (s or "")
        .replace("İ", "I")
        .replace("ı", "I")
        .replace("Ş", "S")
        .replace("ş", "S")
        .replace("Ğ", "G")
        .replace("ğ", "G")
        .replace("Ü", "U")
        .replace("ü", "U")
        .replace("Ö", "O")
        .replace("ö", "O")
        .replace("Ç", "C")
        .replace("ç", "C")
        .upper()
        .strip()
    )


def format_ad_soyad_ascii(ocr_name: str) -> str:
    parts = [p for p in ocr_name.strip().split() if p]
    if len(parts) < 2:
        return ocr_name.strip()
    first = " ".join(p.capitalize() for p in parts[:-1])
    last = parts[-1].upper()
    return f"{first} {last}"


def parse_pdf_ocr(pdf_bytes: bytes, ocr: RapidOCR):
    """PDF sayfalarini OCR ile okuyup (sporcu_adi, dogum_yili, derece) listesi dondurur."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    records = []
    for page in doc:
        pix = page.get_pixmap(dpi=160)
        img_bytes = pix.tobytes("png")
        res, _ = ocr(img_bytes)
        if not res:
            continue

        # Y koordinatina gore satirlara grupla (14 px tolerans)
        items = []
        for box, txt, _ in res:
            x = (box[0][0] + box[2][0]) / 2.0
            y = (box[0][1] + box[2][1]) / 2.0
            items.append((y, x, txt.strip()))
        items.sort()

        lines = []
        for y, x, txt in items:
            if not lines or abs(y - lines[-1][0][0]) > 14:
                lines.append([(y, x, txt)])
            else:
                lines[-1].append((y, x, txt))

        for line in lines:
            line.sort(key=lambda t: t[1])
            name_parts = []
            dy = None
            derece = None
            for _, x, txt in line:
                # Sutun X araliklari (dpi=160 icin ~1320px genislik):
                # Sporcu: x in [200, 720], D.Yili: x in [720, 860], Derece: x in [860, 1050]
                if 200 <= x < 720:
                    if txt.lower() not in ("sporcu", "sira", "kulvar"):
                        name_parts.append(txt)
                elif 720 <= x < 860 and RE_YEAR.match(txt):
                    dy = int(txt)
                elif 860 <= x < 1080 and RE_TIME.match(txt):
                    derece = txt
            if name_parts and dy and derece:
                records.append((" ".join(name_parts), dy, derece))
    return records


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    files = conn.execute(
        """
        SELECT dosya_adi, dosya_url
        FROM canli_yaris_dosyalari
        WHERE event_id = 761 AND dosya_adi LIKE 'ResultList%'
        ORDER BY id
        """
    ).fetchall()

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ocr = RapidOCR()

    # Tum OCR kayitlarini (dosya_adi, dy, derece) altinda topla
    ocr_by_key = defaultdict(list)
    for f in files:
        fname = f["dosya_adi"]
        cache_file = CACHE_DIR / fname
        if cache_file.exists():
            pdf_bytes = cache_file.read_bytes()
        else:
            req = urllib.request.Request(f["dosya_url"], headers={"User-Agent": "Mozilla/5.0"})
            pdf_bytes = urllib.request.urlopen(req, timeout=20).read()
            cache_file.write_bytes(pdf_bytes)
        recs = parse_pdf_ocr(pdf_bytes, ocr)
        print(f"OCR {fname}: {len(recs)} satir okundu")
        for nm, dy, der in recs:
            ocr_by_key[(fname, dy, der)].append(nm)

    # DB'deki 60980..61250 sporcularini ve event 761 satirlarini cek
    broken_rows = conn.execute(
        """
        SELECT s.id as sporcu_id, s.sporcu_adi, s.dogum_yili, s.cinsiyet,
               y.dosya_adi, y.derece
        FROM sporcular s
        JOIN yaris_sonuclari y ON y.sporcu_id = s.id
        WHERE y.event_id = 761
          AND s.id BETWEEN 60980 AND 61250
          AND y.dosya_adi LIKE 'ResultList%'
        ORDER BY s.id
        """
    ).fetchall()

    # Her sporcu_id icin en iyi OCR eslesmesini bul
    by_sp = defaultdict(list)
    for r in broken_rows:
        by_sp[r["sporcu_id"]].append(r)

    # Mevcut temiz sporculari (60980..61250 disindaki) indeksle
    clean_by_norm = defaultdict(list)
    for c in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular WHERE id NOT BETWEEN 60980 AND 61250 AND COALESCE(cinsiyet,'') != 'Takım'"
    ).fetchall():
        clean_by_norm[(norm_tr(c["sporcu_adi"]), c["dogum_yili"], c["cinsiyet"])].append(c)

    actions = []
    counts = {"BIRLESTIR": 0, "AD_DUZELT": 0, "ESLESMEDI": 0}

    for sid, rows in sorted(by_sp.items()):
        old_ad = rows[0]["sporcu_adi"]
        dy = rows[0]["dogum_yili"]
        cins = rows[0]["cinsiyet"]

        best_ocr_name = None
        best_sim = -1.0
        for r in rows:
            cands = ocr_by_key.get((r["dosya_adi"], dy, r["derece"]), [])
            for cand in cands:
                sim = difflib.SequenceMatcher(None, norm_tr(old_ad), norm_tr(cand)).ratio()
                if sim > best_sim:
                    best_sim = sim
                    best_ocr_name = cand

        if not best_ocr_name or best_sim < 0.20:
            counts["ESLESMEDI"] += 1
            actions.append({
                "sporcu_id": sid, "islem": "ESLESMEDI",
                "eski_ad": old_ad, "ocr_ad": best_ocr_name or "",
                "yeni_ad": old_ad, "hedef_id": "", "benzerlik": f"{best_sim:.2f}",
            })
            continue

        norm_ocr = norm_tr(best_ocr_name)
        matches = clean_by_norm.get((norm_ocr, dy, cins), [])
        if not matches:
            # OCR 1-harf kaymasi (Tung->TUNÇ, Kalaycl->KALAYCI, Ball->BALLI) icin ayni (dy, cins) icinde >=0.90 ara
            fuzzy_cands = [
                c for (cn, cdy, cc), lst in clean_by_norm.items()
                if cdy == dy and cc == cins and difflib.SequenceMatcher(None, norm_ocr, cn).ratio() >= 0.90
                for c in lst
            ]
            if len(fuzzy_cands) == 1:
                matches = fuzzy_cands
        if len(matches) == 1:
            dst = matches[0]
            counts["BIRLESTIR"] += 1
            if args.apply:
                merge_athlete(conn, sid, dst["id"])
            actions.append({
                "sporcu_id": sid, "islem": "BIRLESTIR",
                "eski_ad": old_ad, "ocr_ad": best_ocr_name,
                "yeni_ad": dst["sporcu_adi"], "hedef_id": dst["id"], "benzerlik": f"{best_sim:.2f}",
            })
        else:
            fmt_name = format_ad_soyad_ascii(best_ocr_name)
            counts["AD_DUZELT"] += 1
            if args.apply:
                conn.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (fmt_name, sid))
            actions.append({
                "sporcu_id": sid, "islem": "AD_DUZELT",
                "eski_ad": old_ad, "ocr_ad": best_ocr_name,
                "yeni_ad": fmt_name, "hedef_id": sid, "benzerlik": f"{best_sim:.2f}",
            })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_13_event761_ocr_uygulanan.csv" if args.apply else "faz2_adim2_2_13_event761_ocr_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["sporcu_id", "islem", "eski_ad", "ocr_ad", "yeni_ad", "hedef_id", "benzerlik"],
        )
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print("Islem dagilimi:", counts)
    print(f"Toplam taranan: {len(actions)} | Mevcut sporcular sayisi: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
