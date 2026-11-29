# -*- coding: utf-8 -*-
"""
benchmark_ocr_engines.py
========================
Aynı 3 taranmış PDF sayfası üzerinde farklı OCR motorlarını ve ön-işleme/DPI
ayarlarını (RapidOCR 200/300 DPI + ön-işleme vs. EasyOCR Türkçe ['tr','en'])
hız, Türkçe karakter doğruluğu ve DB eşleşme kalitesi açısından kıyaslar.
"""

import json
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import cv2
import easyocr
import numpy as np
import pymupdf
from rapidocr_onnxruntime import RapidOCR

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.ocr_validator import OCREnhancedValidator
from scripts.test_ocr_sample import ocr_boxes_to_visual_lines
from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr
from yuzme_projesi.sonuclar.ml_parser.field_parser import parse_event_meta, parse_race_header, parse_result_line
from yuzme_projesi.sonuclar.ml_parser.line_classifier import LineClassifier

TR_CHARS = set("çğıöşüÇĞİÖŞÜ")

TEST_PAGES = [
    ("downloads/tyf_il_sonuclar/ankara/2025-07/1753269518.pdf", 0),
    ("downloads/tyf_il_sonuclar/balikesir/2026-05/1778583638.pdf", 0),
    ("downloads/tyf_il_sonuclar/bilecik/2026-02/1771840153.pdf", 0),
]


def _render_page(pdf_path: Path, page_idx: int, dpi: int, preprocess: bool = False) -> np.ndarray:
    doc = pymupdf.open(str(pdf_path))
    try:
        pix = doc[page_idx].get_pixmap(dpi=dpi)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        if pix.n == 4:
            img = img[:, :, :3]
        if preprocess:
            gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
            # Hafif kontrast + keskinleştirme (ince Türkçe noktaları korur)
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
            gray = clahe.apply(gray)
            img = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
        return img
    finally:
        doc.close()


def _eval_config(
    name: str,
    dpi: int,
    run_ocr_fn: Callable[[np.ndarray], List[Tuple]],
    preprocess: bool,
    clf: LineClassifier,
    val: OCREnhancedValidator,
) -> Dict:
    t0 = time.time()
    total_tr_chars = 0
    total_rows = 0
    club_exact = 0
    club_matched = 0
    ath_exact = 0
    ath_matched = 0
    sample_names: List[str] = []

    for rel_p, p_idx in TEST_PAGES:
        pdf_path = BASE_DIR / rel_p
        img = _render_page(pdf_path, p_idx, dpi=dpi, preprocess=preprocess)
        h, w = img.shape[:2]
        boxes = run_ocr_fn(img)
        for _, txt, _ in boxes:
            total_tr_chars += sum(1 for c in str(txt) if c in TR_CHARS)

        vls, _ = ocr_boxes_to_visual_lines(boxes, p_idx + 1, w, h, dpi_scale=72.0 / dpi)
        preds = clf.predict_visual_lines(vls)
        meta_lines = [vl for vl, (lbl, _) in zip(vls, preds) if lbl == "EVENT_META"]
        ev_meta = parse_event_meta(meta_lines, fallback_filename=pdf_path.stem)
        ev_yr = 2026 if "2026" in rel_p else 2025
        il = rel_p.split("/")[2]

        curr_race = {}
        prev_rank = None
        i = 0
        while i < len(vls):
            vl = vls[i]
            lbl, _ = preds[i]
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
                if parsed and curr_race.get("mesafe") and curr_race.get("stil"):
                    if parsed.get("sira"):
                        prev_rank = parsed["sira"]
                    total_rows += 1
                    s_ham = parsed.get("sporcu_ham") or ""
                    if len(sample_names) < 5:
                        sample_names.append(f"{s_ham} | {parsed.get('kulup_adi')} | {parsed.get('derece')}")
                    cres = val.match_club(parsed.get("kulup_adi"), sehir=il)
                    if cres["match_type"] == "EXACT":
                        club_exact += 1
                    if cres["match_type"] != "NEW_CANDIDATE":
                        club_matched += 1
                    ares = val.match_athlete(
                        s_ham,
                        parsed.get("dogum_yili"),
                        parsed.get("cinsiyet") or curr_race.get("cinsiyet"),
                        normalize_tr(cres["kulup_adi"]),
                        ev_yr,
                    )
                    if ares["match_type"] == "OCR_EXACT_OR_SORTED":
                        ath_exact += 1
                    if ares["match_type"] != "NEW_CANDIDATE":
                        ath_matched += 1
            i += 1

    elapsed = round(time.time() - t0, 2)
    return {
        "config": name,
        "elapsed_sec_3pages": elapsed,
        "sec_per_page": round(elapsed / len(TEST_PAGES), 2),
        "tr_chars_detected": total_tr_chars,
        "parsed_rows": total_rows,
        "club_exact": club_exact,
        "club_total_matched": club_matched,
        "athlete_exact": ath_exact,
        "athlete_total_matched": ath_matched,
        "samples": sample_names,
    }


def main() -> int:
    print("Modeller yukleniyor...", flush=True)
    clf = LineClassifier()
    val = OCREnhancedValidator()
    rapid = RapidOCR()
    easy = easyocr.Reader(["tr", "en"], gpu=False, verbose=False)

    def run_rapid(img: np.ndarray) -> List[Tuple]:
        res, _ = rapid(img)
        return res or []

    def run_easy(img: np.ndarray) -> List[Tuple]:
        res = easy.readtext(img, detail=1, paragraph=False)
        return [(box, txt, conf) for box, txt, conf in res]

    results = [
        _eval_config("RapidOCR (200 DPI, ham)", 200, run_rapid, False, clf, val),
        _eval_config("RapidOCR (300 DPI, ham)", 300, run_rapid, False, clf, val),
        _eval_config("RapidOCR (250 DPI, CLAHE)", 250, run_rapid, True, clf, val),
        _eval_config("EasyOCR ['tr','en'] (200 DPI, ham)", 200, run_easy, False, clf, val),
    ]

    print("\n=== OCR BENCHMARK KARSILASTIRMASI ===")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    (BASE_DIR / "downloads" / "ocr_benchmark_report.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
