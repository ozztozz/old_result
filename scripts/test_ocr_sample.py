# -*- coding: utf-8 -*-
"""
test_ocr_sample.py
==================
Faz 2 (OCR) Örneklem Denemesi ve OCR Hata Analizi:
- 5 farklı taranmış PDF'in ilk 2 sayfasını RapidOCR ile okur,
- OCR kutularını VisualLine + WordToken yapısına çevirir,
- PyTorch LineClassifier + field_parser + DBValidator (temiz staging + sunucu DB)
  hattından geçirip ayrı `downloads/ocr_staging_sample.db` içine yazar,
- OCR kaynaklı tipik karakter/derece/isim/kulüp hatalarını raporlar.
"""

import json
import sqlite3
import sys
import time
from collections import Counter
import re
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import pymupdf
from rapidocr_onnxruntime import RapidOCR

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import DBValidator
from yuzme_projesi.sonuclar.ml_parser.field_parser import (
    parse_event_meta,
    parse_race_header,
    parse_result_line,
    parse_split_line,
)
from yuzme_projesi.sonuclar.ml_parser.layout_extractor import VisualLine, WordToken
from yuzme_projesi.sonuclar.ml_parser.line_classifier import LineClassifier

OCR_SAMPLE_DB = BASE_DIR / "downloads" / "ocr_staging_sample.db"
INVENTORY_PATH = BASE_DIR / "downloads" / "pdf_inventory.json"


def _clean_ocr_box_text(txt: str) -> str:
    """RapidOCR çıktısındaki bitişik kelime, noktalama ve sıra-harf hatalarını temizler."""
    s = str(txt).strip()
    if not s:
        return ""
    # '1.Ismail' veya '4.F Poyraz' -> '1. Ismail', '4. Poyraz'
    s = re.sub(r"^(\d{1,3})\.(?:[A-Z]\s+)?([A-Za-zçğıöşüÇĞİÖŞÜ])", r"\1. \2", s)
    # 'Bayanlar,50mKurbagalama' -> 'Bayanlar, 50m Kurbagalama'
    s = re.sub(r",(?=\S)", ", ", s)
    s = re.sub(r"\b(25|50|100|200|400|800|1500)m(?=[A-Za-zçğıöşüÇĞİÖŞÜ])", r"\1m ", s, flags=re.I)
    # CamelCase ve Ad+SOYAD yapışmalarını ayır:
    # - 'SporKulubu' -> 'Spor Kulubu', 'SerraNesli' -> 'Serra Nesli' (ancak 'PisKiN' bozulmaz)
    # - 'SezenAYGOR' -> 'Sezen AYGOR', '26Porsuk' -> '26 Porsuk'
    s = re.sub(r"([a-zçğıöşü])([A-ZÇĞİÖŞÜ][a-zçğıöşü]{2,})", r"\1 \2", s)
    s = re.sub(r"([a-zçğıöşü])([A-ZÇĞİÖŞÜ]{2,})", r"\1 \2", s)
    s = re.sub(r"(\d)([A-ZÇĞİÖŞÜ][a-zçğıöşü]{2,})", r"\1 \2", s)
    # OCR'da bitişik kalan yaygın kulüp eklerini ayır
    s = re.sub(r"(?i)\b(spor|sporlari|yuzme|genclik|belediye|belediyesi)(kul[uü]b[uüi]?|kl[uü]b[uüi]?|ihtisas)\b", r"\1 \2", s)
    return re.sub(r"\s+", " ", s).strip()


def ocr_boxes_to_visual_lines(
    ocr_res: List[Tuple], page_no: int, img_w: float, img_h: float, dpi_scale: float = 72.0 / 200.0
) -> Tuple[List[VisualLine], List[float]]:
    """RapidOCR kutularını (72 DPI PDF koordinatlarına ölçekleyerek) VisualLine listesine dönüştürür."""
    if not ocr_res:
        return [], []

    pw = img_w * dpi_scale
    ph = img_h * dpi_scale
    y_tol = 4.0  # OCR satırları için biraz daha geniş y toleransı

    items = []
    for box, txt, conf in ocr_res:
        t = _clean_ocr_box_text(txt)
        if not t:
            continue
        x0 = min(p[0] for p in box) * dpi_scale
        y0 = min(p[1] for p in box) * dpi_scale
        x1 = max(p[0] for p in box) * dpi_scale
        y1 = max(p[1] for p in box) * dpi_scale
        items.append((WordToken(x0, y0, x1, y1, t), float(conf)))

    items.sort(key=lambda it: (round(it[0].y0 / y_tol), it[0].x0))

    lines: List[VisualLine] = []
    line_confs: List[float] = []
    curr_toks: List[WordToken] = []
    curr_confs: List[float] = []
    curr_y: Optional[float] = None

    def _flush():
        nonlocal curr_toks, curr_confs
        # Kutu içinde birden fazla boşlukla ayrılmış kelime varsa WordToken'lara böl
        expanded: List[WordToken] = []
        for wt in sorted(curr_toks, key=lambda t: t.x0):
            parts = wt.text.split()
            if len(parts) <= 1:
                expanded.append(wt)
            else:
                total_len = max(len(wt.text), 1)
                w_span = wt.x1 - wt.x0
                pos = 0
                for p in parts:
                    idx = wt.text.find(p, pos)
                    px0 = wt.x0 + w_span * (idx / total_len)
                    px1 = wt.x0 + w_span * ((idx + len(p)) / total_len)
                    expanded.append(WordToken(px0, wt.y0, px1, wt.y1, p))
                    pos = idx + len(p)

        lines.append(
            VisualLine(
                page_no=page_no,
                line_no=len(lines) + 1,
                y0=min(t.y0 for t in expanded),
                y1=max(t.y1 for t in expanded),
                page_width=pw,
                page_height=ph,
                tokens=expanded,
            )
        )
        line_confs.append(sum(curr_confs) / max(len(curr_confs), 1))

    for wt, cf in items:
        if curr_y is None or abs(wt.y0 - curr_y) <= y_tol:
            curr_toks.append(wt)
            curr_confs.append(cf)
            curr_y = wt.y0 if curr_y is None else (curr_y * (len(curr_toks) - 1) + wt.y0) / len(curr_toks)
        else:
            _flush()
            curr_toks = [wt]
            curr_confs = [cf]
            curr_y = wt.y0

    if curr_toks:
        _flush()

    return lines, line_confs


def main() -> int:
    t0 = time.time()
    inv = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    scanned = [r for r in inv if r.get("kind") == "scanned_image"]

    # Farklı illerden/yıllardan 5 örnek PDF seç
    samples = []
    seen_groups = set()
    for r in scanned:
        grp = (r.get("il"), r["path"].split("/")[2] if len(r["path"].split("/")) > 2 else "")
        if grp not in seen_groups and r.get("pages", 0) >= 2:
            seen_groups.add(grp)
            samples.append(r)
        if len(samples) >= 5:
            break

    print("Secilen 5 orneklem PDF:")
    for s in samples:
        print(" ", s["pages"], "p |", s["path"])

    ocr = RapidOCR()
    clf = LineClassifier()
    val = DBValidator()

    if OCR_SAMPLE_DB.exists():
        OCR_SAMPLE_DB.unlink()
    conn = sqlite3.connect(str(OCR_SAMPLE_DB))
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE ocr_sample_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pdf_path TEXT,
            sayfa_no INTEGER,
            yaris_no TEXT,
            mesafe INTEGER,
            stil TEXT,
            cinsiyet TEXT,
            sira TEXT,
            sporcu_ham TEXT,
            sporcu_dogrulanmis TEXT,
            sporcu_eslesme TEXT,
            dogum_yili INTEGER,
            kulup_ham TEXT,
            kulup_dogrulanmis TEXT,
            kulup_eslesme TEXT,
            derece TEXT,
            derece_saniye REAL,
            puan INTEGER,
            ocr_conf REAL,
            ml_conf REAL,
            db_conf REAL,
            is_valid INTEGER,
            reject_reasons TEXT,
            audit_flags TEXT,
            ham_satir TEXT
        );
        """
    )

    total_rows = 0
    valid_rows = 0
    flag_counter: Counter = Counter()
    rej_counter: Counter = Counter()
    low_ocr_examples = []

    for item in samples:
        pdf_path = BASE_DIR / item["path"]
        doc = pymupdf.open(str(pdf_path))
        try:
            n_pages = min(len(doc), 2)
            all_pages = []
            meta_lines = []
            for p_idx in range(n_pages):
                pix = doc[p_idx].get_pixmap(dpi=200)
                img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                if pix.n == 4:
                    img = img[:, :, :3]
                res, _ = ocr(img)
                vls, ocr_confs = ocr_boxes_to_visual_lines(res or [], p_idx + 1, pix.width, pix.height)
                preds = clf.predict_visual_lines(vls)
                all_pages.append((vls, ocr_confs, preds))
                if p_idx == 0:
                    meta_lines = [vl for vl, (lbl, _) in zip(vls, preds) if lbl == "EVENT_META"]

            event_meta = parse_event_meta(meta_lines, fallback_filename=pdf_path.stem)
            ev_yr = int(event_meta["yaris_tarihi_baslangic"][:4]) if event_meta.get("yaris_tarihi_baslangic") else None
            curr_race = {}
            prev_rank = None

            for vls, ocr_confs, preds in all_pages:
                i = 0
                while i < len(vls):
                    vl = vls[i]
                    ocf = ocr_confs[i]
                    lbl, mprob = preds[i]
                    if lbl == "RACE_HEADER":
                        grp = [vl]
                        j = i + 1
                        while j < len(vls) and preds[j][0] == "RACE_HEADER":
                            grp.append(vls[j])
                            j += 1
                        pr = parse_race_header(grp)
                        for k, v in pr.items():
                            if v is not None:
                                curr_race[k] = v
                        prev_rank = None
                        i = j
                        continue
                    if lbl == "RESULT_ROW" and not curr_race.get("bayrak", False):
                        parsed = parse_result_line(vl, prev_rank=prev_rank, event_year=ev_yr)
                        if parsed:
                            parsed["ml_confidence"] = round(mprob, 3)
                            parsed["yaris_no"] = curr_race.get("yaris_no")
                            parsed["cinsiyet"] = parsed.pop("_inline_cinsiyet", None) or curr_race.get("cinsiyet")
                            parsed["mesafe"] = parsed.pop("_inline_mesafe", None) or curr_race.get("mesafe")
                            parsed["stil"] = parsed.pop("_inline_stil", None) or curr_race.get("stil")
                            parsed["ara_dereceler"] = {}
                            if parsed.get("sira"):
                                prev_rank = parsed["sira"]

                            enr = val.validate_and_enrich(
                                parsed,
                                {"cinsiyet": parsed["cinsiyet"], "mesafe": parsed["mesafe"], "stil": parsed["stil"]},
                                event_meta,
                            )
                            total_rows += 1
                            if enr["is_valid"]:
                                valid_rows += 1
                            for fl in enr["audit_flags"]:
                                flag_counter[fl.split("(")[0]] += 1
                            for rj in enr["reject_reasons"]:
                                rej_counter[rj] += 1

                            if ocf < 0.85 or not enr["is_valid"]:
                                if len(low_ocr_examples) < 15:
                                    low_ocr_examples.append({
                                        "pdf": pdf_path.name,
                                        "ocr_conf": round(ocf, 3),
                                        "valid": enr["is_valid"],
                                        "rej": enr["reject_reasons"],
                                        "sporcu_ham": parsed.get("sporcu_ham"),
                                        "sporcu_db": enr.get("sporcu_adi_dogrulanmis"),
                                        "kulup_ham": parsed.get("kulup_adi"),
                                        "kulup_db": enr.get("kulup_adi_dogrulanmis"),
                                        "derece": enr.get("derece"),
                                        "ham": vl.compact_text,
                                    })

                            cur.execute(
                                """
                                INSERT INTO ocr_sample_results (
                                    pdf_path, sayfa_no, yaris_no, mesafe, stil, cinsiyet, sira,
                                    sporcu_ham, sporcu_dogrulanmis, sporcu_eslesme, dogum_yili,
                                    kulup_ham, kulup_dogrulanmis, kulup_eslesme,
                                    derece, derece_saniye, puan, ocr_conf, ml_conf, db_conf,
                                    is_valid, reject_reasons, audit_flags, ham_satir
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    item["path"], vl.page_no, parsed.get("yaris_no"), parsed.get("mesafe"),
                                    parsed.get("stil"), parsed.get("cinsiyet"), parsed.get("sira"),
                                    parsed.get("sporcu_ham"), enr.get("sporcu_adi_dogrulanmis"), enr.get("sporcu_eslesme"),
                                    parsed.get("dogum_yili"), parsed.get("kulup_adi"), enr.get("kulup_adi_dogrulanmis"),
                                    enr.get("kulup_eslesme"), enr.get("derece"), enr.get("derece_saniye"),
                                    enr.get("puan"), round(ocf, 3), round(mprob, 3), enr.get("confidence"),
                                    1 if enr["is_valid"] else 0,
                                    json.dumps(enr["reject_reasons"], ensure_ascii=False),
                                    json.dumps(enr["audit_flags"], ensure_ascii=False),
                                    vl.compact_text,
                                ),
                            )
                    i += 1
        finally:
            doc.close()

    conn.commit()
    conn.close()

    print("\n=== OCR ORNEKLEM OZETI (5 PDF x 2 sayfa = 10 sayfa) ===")
    print(json.dumps({
        "elapsed_seconds": round(time.time() - t0, 1),
        "total_ocr_rows": total_rows,
        "valid_rows": valid_rows,
        "valid_pct": round(100.0 * valid_rows / max(total_rows, 1), 2),
        "flag_breakdown": dict(flag_counter.most_common()),
        "reject_breakdown": dict(rej_counter.most_common()),
        "ocr_sample_db": str(OCR_SAMPLE_DB),
    }, ensure_ascii=False, indent=2))
    print("\n=== ORNEK OCR HATALARI / DUSUK GUVEN SATIRLARI ===")
    print(json.dumps(low_ocr_examples[:10], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
