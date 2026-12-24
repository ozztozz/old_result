# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.14: 1-Harfli Kelime Iceren ve Kirik Kisa Adlarin Temizlenmesi (Grup A + B + C)

Kapsam:
- Grup A (16 kayit, url=VAR): TYF Canli Takip PDF'leri (`StartList_1126.pdf`, `ResultList_1121.pdf`,
  `ResultList_1130.pdf`, `ResultList_1068.pdf`, `ResultList_1093.pdf`, `ResultList_1079.pdf`,
  `ResultList_1085.pdf`, `ResultList_1136.pdf`) gorsel OCR (`RapidOCR`) ile taranarak tam adlar kurtarilir
  ve varsa mevcut temiz sporcusuyla birlestirilir.
- Grup B (~22 kayit): Bastan/sondan tek harf sizintisi (`A Asya ONCU`, `E Beren ONAY A`,
  `T Basak Feyzioglu` vb.) temizlenip dogrulanmis adaslarina birlestirilir veya duzeltilir.
- Grup C (~14 kayit): Kirik bosluk / nokta artigi (`Bengüsu Zek İ` + `Bengüsu Z E Kİ`,
  `Arda Büyükarabasano ğ` + `Arda Büyükkarabostan o`, `Ali İ BADOV`, `Yonca . ERDEM` vb.) temizlenir.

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
CACHE_DIR = BASE_DIR / "ocr_cache_kisa"

# Diger 14 kayit TYF PDF'lerinde KVKK '*' ile maskeli oldugundan yalnizca acik font kirilmasi olan 2 kayit OCR'lanir
GRUP_A_IDS = [60404, 60405]

# Grup B & C: dogrudan mevcut temiz sporcusuna birlestirilecekler
DIRECT_MERGES = {
    124201: (124122, "T Başak Feyzioğlu -> Tara Başak Feyzioğlu (2007)"),
    124205: (24558, "D Batur Ertürk -> Doğukan Batur ERTÜRK (2008)"),
    124206: (29627, "S Emir Aksoy -> Salıh Emır AKSOY (2008)"),
    124223: (124242, "Y Batu Değirmenci -> Yaşar Batu Değirmenci (2007)"),
    124228: (15562, "Y Bora Eyüboğlu -> Yiğit Bora EYÜBOĞLU (2005)"),
    124229: (28743, "Y Savaş Bal -> Yiğit Savaş BAL (2005)"),
    130963: (128814, "Yonca . ERDEM -> Yonca Şevval ERDEM (1996)"),
    140127: (139926, "Dusan BABIC S -> M.Dusan BABIC (2000)"),
    149189: (541, "E Begum TANRIKOLUOGLU -> Begüm TANRIKOLUOĞLU (2014)"),
    149216: (3494, "S Serra GUNGOR -> Serra GÜNGÖR (2016)"),
    149219: (3499, "A Arya DURCAN -> Arya DURCAN (2016)"),
    150876: (22765, "A Ayse Balim CAN -> Ayşe Balım CAN (2014)"),
    151105: (22765, "EBalim CAN A -> Ayşe Balım CAN (2014)"),
    153023: (30575, "A Asya ONCU -> Asya ÖNCÜ (2016)"),
    155257: (170952, "I Metehan KILIC -> Metehan KILIC"),
    157986: (7194, "A Ata Kemal OZSİRİN -> Ata Kemal ÖZŞİRİN (2014)"),
    158018: (7545, "I Niki AKAY -> Nıkı AKAY (2015)"),
    130776: (130666, "Bengüsu Z E Kİ -> Bengüsu Zek İ (1994)"),
    130533: (130576, "Arda Büyükarabasano ğ -> Arda Büyükkarabostan o"),
    151137: (151120, "EBeren ONAY A -> E Beren ONAY A (2014)"),
}

# Grup B & C: ad duzeltmesi yapilacaklar (birlestirme sonrasi ana kayitlar dahil)
RENAMES = {
    31429: ("Rüya ERSOY", "Sondaki A harfi sizintisi temizligi"),
    31484: ("İrem BOZYAYLA", "Sondaki M harfi sizintisi temizligi"),
    130666: ("Bengüsu ZEKİ", "Kirik bosluk birlestirme"),
    130576: ("Arda BÜYÜKKARABOSTANO", "Kirik bosluk birlestirme"),
    151120: ("Beren ONAY", "Bas/son tek harf sizintisi temizligi"),
    151131: ("Tarık YILÇAYIRLI", "Kirik bosluk birlestirme"),
    170303: ("Ali İBADOV", "Kirik bosluk birlestirme"),
    145162: ("Ali TANRIVERDİ", "Sondaki O harfi sizintisi temizligi"),
    148954: ("Batuhan GÖL", "Bastaki E harfi sizintisi temizligi"),
    152881: ("Mia TUNA", "Bastaki N harfi sizintisi temizligi"),
    153804: ("Ali Mert GÖRGÜN", "Bastaki A harfi sizintisi temizligi"),
    155495: ("Meryem İnci YILMAZ", "Bastaki N harfi sizintisi temizligi"),
    162316: ("Selim Poyraz YERLİKAYA", "Bastaki S harfi sizintisi temizligi"),
}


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


def ocr_pdf_lines(pdf_bytes: bytes, ocr: RapidOCR):
    """PDF sayfalarini OCR ile okuyup her satirin birlesik metnini dondurur."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    all_lines = []
    for page in doc:
        pix = page.get_pixmap(dpi=160)
        res, _ = ocr(pix.tobytes("png"))
        if not res:
            continue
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
            all_lines.append(line)
    return all_lines


def extract_name_from_ocr_line(line):
    """OCR satirindan olasi sporcu adini (x in [140, 720]) ve yili cikarir."""
    name_parts = []
    dy = None
    for _, x, txt in line:
        if re.fullmatch(r"(?:19\d{2}|20[0-2]\d)", txt):
            dy = int(txt)
        elif 140 <= x < 720:
            if re.fullmatch(r"\d{1,3}", txt):
                continue
            if txt.lower() in ("sporcu", "sira", "kulvar", "kulüp", "kulup"):
                continue
            if any(k in txt.lower() for k in ("kulübü", "kulubu", "spor", "koleji", "ortaokulu", "lisesi", "ilkokulu", "ferdi", "belediye")):
                continue
            name_parts.append(txt)
    return " ".join(name_parts).strip(), dy


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    actions = []
    counts = {"OCR_BIRLESTIR": 0, "OCR_DUZELT": 0, "OCR_ESLESMEDI": 0, "BIRLESTIR": 0, "AD_DUZELT": 0}

    # --- 1. GRUP B & C ---
    for sid, (dst_id, desc) in DIRECT_MERGES.items():
        src = conn.execute("SELECT sporcu_adi FROM sporcular WHERE id=?", (sid,)).fetchone()
        dst = conn.execute("SELECT sporcu_adi FROM sporcular WHERE id=?", (dst_id,)).fetchone()
        if not src or not dst:
            continue
        counts["BIRLESTIR"] += 1
        if args.apply:
            merge_athlete(conn, sid, dst_id)
        actions.append({
            "sporcu_id": sid, "grup": "B/C", "islem": "BIRLESTIR",
            "eski_ad": src["sporcu_adi"], "yeni_ad": dst["sporcu_adi"],
            "hedef_id": dst_id, "detay": desc,
        })

    for sid, (yeni_ad, desc) in RENAMES.items():
        src = conn.execute("SELECT sporcu_adi FROM sporcular WHERE id=?", (sid,)).fetchone()
        if not src:
            continue
        counts["AD_DUZELT"] += 1
        if args.apply:
            conn.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (yeni_ad, sid))
        actions.append({
            "sporcu_id": sid, "grup": "B/C", "islem": "AD_DUZELT",
            "eski_ad": src["sporcu_adi"], "yeni_ad": yeni_ad,
            "hedef_id": sid, "detay": desc,
        })

    # --- 2. GRUP A (OCR) ---
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ocr = RapidOCR()

    clean_by_dy_cins = defaultdict(list)
    grup_a_set = set(GRUP_A_IDS)
    for c in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular WHERE COALESCE(cinsiyet,'') != 'Takım'"
    ).fetchall():
        if c["id"] not in grup_a_set:
            clean_by_dy_cins[(c["dogum_yili"], c["cinsiyet"])].append(c)

    pdf_cache = {}
    for sid in GRUP_A_IDS:
        sp = conn.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular WHERE id=?", (sid,)).fetchone()
        if not sp:
            continue
        ys = conn.execute(
            """
            SELECT y.event_id, y.dosya_adi, y.derece,
                   (SELECT dosya_url FROM canli_yaris_dosyalari d
                    WHERE d.event_id=y.event_id AND d.dosya_adi=y.dosya_adi LIMIT 1) as url
            FROM yaris_sonuclari y WHERE y.sporcu_id=? LIMIT 1
            """,
            (sid,),
        ).fetchone()
        if not ys or not ys["url"]:
            counts["OCR_ESLESMEDI"] += 1
            continue

        fname = f"{ys['event_id']}_{ys['dosya_adi']}"
        if fname not in pdf_cache:
            cpath = CACHE_DIR / fname
            if cpath.exists():
                b = cpath.read_bytes()
            else:
                req = urllib.request.Request(ys["url"], headers={"User-Agent": "Mozilla/5.0"})
                b = urllib.request.urlopen(req, timeout=20).read()
                cpath.write_bytes(b)
            pdf_cache[fname] = ocr_pdf_lines(b, ocr)
            print(f"OCR {fname}: {len(pdf_cache[fname])} satir")

        old_norm = norm_tr(sp["sporcu_adi"])
        dy = sp["dogum_yili"]
        cins = sp["cinsiyet"]
        best_cand = None
        best_score = -1.0

        for line in pdf_cache[fname]:
            cand_name, line_dy = extract_name_from_ocr_line(line)
            if not cand_name or len(cand_name.split()) < 2:
                continue
            if dy and line_dy and line_dy != dy:
                continue
            # Derece varsa satir icinde kontrol et (ResultList icin)
            line_txt = " ".join(t[2] for t in line)
            bonus = 0.20 if (ys["derece"] and ys["derece"] in line_txt) else 0.0
            sim = difflib.SequenceMatcher(None, old_norm, norm_tr(cand_name)).ratio() + bonus
            if sim > best_score:
                best_score = sim
                best_cand = cand_name

        if not best_cand or best_score < 0.35:
            counts["OCR_ESLESMEDI"] += 1
            actions.append({
                "sporcu_id": sid, "grup": "A", "islem": "OCR_ESLESMEDI",
                "eski_ad": sp["sporcu_adi"], "yeni_ad": best_cand or "",
                "hedef_id": "", "detay": f"score={best_score:.2f} | {fname}",
            })
            continue

        norm_cand = norm_tr(best_cand)
        exact = [
            c for c in clean_by_dy_cins.get((dy, cins), [])
            if difflib.SequenceMatcher(None, norm_cand, norm_tr(c["sporcu_adi"])).ratio() >= 0.90
        ]
        if len(exact) == 1:
            dst = exact[0]
            counts["OCR_BIRLESTIR"] += 1
            if args.apply:
                merge_athlete(conn, sid, dst["id"])
            actions.append({
                "sporcu_id": sid, "grup": "A", "islem": "OCR_BIRLESTIR",
                "eski_ad": sp["sporcu_adi"], "yeni_ad": dst["sporcu_adi"],
                "hedef_id": dst["id"], "detay": f"OCR='{best_cand}' (score={best_score:.2f})",
            })
        else:
            fmt_name = format_ad_soyad_ascii(best_cand)
            counts["OCR_DUZELT"] += 1
            if args.apply:
                conn.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (fmt_name, sid))
            actions.append({
                "sporcu_id": sid, "grup": "A", "islem": "OCR_DUZELT",
                "eski_ad": sp["sporcu_adi"], "yeni_ad": fmt_name,
                "hedef_id": sid, "detay": f"OCR='{best_cand}' (score={best_score:.2f})",
            })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_14_kisa_kirik_uygulanan.csv" if args.apply else "faz2_adim2_2_14_kisa_kirik_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["sporcu_id", "grup", "islem", "eski_ad", "yeni_ad", "hedef_id", "detay"])
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print("Islem dagilimi:", counts)
    print(f"Toplam islem: {len(actions)} | Mevcut sporcular sayisi: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
