# -*- coding: utf-8 -*-
"""
pipeline.py
===========
Katman 1-4 uçtan uca birleştirici:
Tek bir metin tabanlı PDF'i (veya klasörü) okuyup ML satır sınıflandırma,
alan ayrıştırma ve sunucu DB doğrulama / kalite kontrolünden geçirir.
"""

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pymupdf

from .db_validator import DBValidator
from .field_parser import parse_event_meta, parse_race_header, parse_result_line, parse_split_line
from .layout_extractor import extract_visual_lines
from .line_classifier import LineClassifier


class HybridPDFParser:
    def __init__(self, validator: Optional[DBValidator] = None, classifier: Optional[LineClassifier] = None):
        self.classifier = classifier or LineClassifier()
        self.validator = validator

    def parse_pdf(self, pdf_path: Path, max_pages: Optional[int] = None) -> Dict[str, Any]:
        doc = pymupdf.open(str(pdf_path))
        try:
            n_pages = len(doc) if max_pages is None else min(len(doc), max_pages)
            first_page_meta_lines = []
            current_race: Dict[str, Any] = {}
            results: List[Dict[str, Any]] = []
            prev_rank: Optional[str] = None
            last_result_idx: Optional[int] = None

            # Önce tüm sayfaları oku & sınıflandır
            all_page_lines = []
            for p_idx in range(n_pages):
                vlines = extract_visual_lines(doc[p_idx], p_idx + 1)
                preds = self.classifier.predict_visual_lines(vlines)
                all_page_lines.append((vlines, preds))
                if p_idx == 0:
                    first_page_meta_lines = [vl for vl, (lbl, _) in zip(vlines, preds) if lbl == "EVENT_META"]

            event_meta = parse_event_meta(first_page_meta_lines, fallback_filename=pdf_path.stem)
            event_year = int(event_meta["yaris_tarihi_baslangic"][:4]) if event_meta.get("yaris_tarihi_baslangic") else None

            for vlines, preds in all_page_lines:
                i = 0
                while i < len(vlines):
                    vl = vlines[i]
                    lbl, prob = preds[i]

                    if lbl == "RACE_HEADER":
                        race_group = [vl]
                        j = i + 1
                        while j < len(vlines) and preds[j][0] == "RACE_HEADER":
                            race_group.append(vlines[j])
                            j += 1
                        parsed_race = parse_race_header(race_group)
                        # Önceki yarışı tamamen ezmeden dolu alanları güncelle
                        for k, v in parsed_race.items():
                            if v is not None:
                                current_race[k] = v
                        prev_rank = None
                        last_result_idx = None
                        i = j
                        continue

                    if lbl == "SPLIT_ROW" or (lbl == "RESULT_ROW" and vl.compact_text.lstrip()[:6].lower().endswith("m:")):
                        if last_result_idx is not None:
                            splits = parse_split_line(vl)
                            if splits:
                                results[last_result_idx]["ara_dereceler"].update(splits)
                        i += 1
                        continue

                    if lbl == "RESULT_ROW" and not current_race.get("bayrak", False):
                        parsed_row = parse_result_line(vl, prev_rank=prev_rank, event_year=event_year)
                        if parsed_row:
                            parsed_row["ml_confidence"] = round(prob, 3)
                            parsed_row["yaris_no"] = current_race.get("yaris_no")
                            parsed_row["cinsiyet"] = parsed_row.pop("_inline_cinsiyet", None) or current_race.get("cinsiyet")
                            parsed_row["mesafe"] = parsed_row.pop("_inline_mesafe", None) or current_race.get("mesafe")
                            parsed_row["stil"] = parsed_row.pop("_inline_stil", None) or current_race.get("stil")
                            parsed_row["yas_grubu"] = parsed_row.pop("_inline_yas_grubu", None) or current_race.get("yas_grubu")
                            parsed_row["ara_dereceler"] = {}
                            if parsed_row.get("sira"):
                                prev_rank = parsed_row["sira"]
                            results.append(parsed_row)
                            last_result_idx = len(results) - 1
                        i += 1
                        continue

                    if lbl == "TABLE_HEADER":
                        last_result_idx = None
                        i += 1
                        continue

                    i += 1

            # Katman 4: DB doğrulama ve kalite kontrolü
            if self.validator is not None:
                validated = []
                for row in results:
                    race_meta = {
                        "cinsiyet": row.get("cinsiyet"),
                        "mesafe": row.get("mesafe"),
                        "stil": row.get("stil"),
                    }
                    validated.append(self.validator.validate_and_enrich(row, race_meta, event_meta))
                results = validated

            # Özet kalite metrikleri
            total = len(results)
            high_conf = sum(1 for r in results if r.get("confidence", 0) >= 0.80)
            club_matched = sum(1 for r in results if r.get("kulup_id") is not None)
            ath_matched = sum(1 for r in results if r.get("sporcu_id") is not None)
            flagged = sum(1 for r in results if r.get("audit_flags"))

            return {
                "pdf": str(pdf_path),
                "pages_parsed": n_pages,
                "event": event_meta,
                "stats": {
                    "total_results": total,
                    "high_confidence": high_conf,
                    "club_matched": club_matched,
                    "athlete_matched": ath_matched,
                    "flagged": flagged,
                },
                "results": results,
            }
        finally:
            doc.close()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Kullanim: python -m yuzme_projesi.sonuclar.ml_parser.pipeline <pdf_yolu>")
        raise SystemExit(1)
    pdf = Path(sys.argv[1])
    val = DBValidator()
    parser = HybridPDFParser(validator=val)
    out = parser.parse_pdf(pdf)
    print(json.dumps({"event": out["event"], "stats": out["stats"], "sample": out["results"][:5]}, ensure_ascii=False, indent=2))
