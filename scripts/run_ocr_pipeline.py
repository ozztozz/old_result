# -*- coding: utf-8 -*-
"""
run_ocr_pipeline.py
===================
Faz 2 Hibrit OCR Hattı:
1. RapidOCR (200 DPI, ham) ile sayfa kutularını çıkarır.
2. PyTorch LineClassifier + field_parser ile ayrıştırır.
3. OCREnhancedValidator (861k temiz staging + 670k sunucu DB) ile doğrular.
4. Eşleşmeyen (NEW_CANDIDATE) sporcu/kulüp satırlarında yalnızca ilgili satır bandını
   EasyOCR ['tr','en'] ile okuyup gerçek Türkçe karakterleri kurtarır ve tekrar DB'de arar.
5. Türkiye Yaş Rekorları + sert kalite kapılarını uygular, ayrı `downloads/ocr_results.db`
   veritabanına yazar (--limit N ve devam etme/resume destekli).
"""

import argparse
import gzip
import json
import os
import re
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import easyocr
import numpy as np
import pymupdf
import rapidocr_onnxruntime as rmod
import torch
from rapidocr_onnxruntime import RapidOCR

# PyTorch CUDA 12.8 / cuDNN DLL dizinini onnxruntime-gpu için ekle
_torch_lib = str(Path(torch.__file__).parent / "lib")
if os.path.isdir(_torch_lib):
    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(_torch_lib)
    os.environ["PATH"] = _torch_lib + os.pathsep + os.environ.get("PATH", "")

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.audit_advanced_consistency import _load_tr_age_bounds
from scripts.ocr_validator import OCREnhancedValidator
from scripts.test_ocr_sample import ocr_boxes_to_visual_lines
from yuzme_projesi.sonuclar.ml_parser.db_validator import (
    DISTANCE_TIME_BOUNDS,
    STYLE_DISTANCE_MIN_SECONDS,
    normalize_tr,
)
from yuzme_projesi.sonuclar.ml_parser.field_parser import (
    parse_event_meta,
    parse_race_header,
    parse_result_line,
)
from yuzme_projesi.sonuclar.ml_parser.line_classifier import LineClassifier

INVENTORY_PATH = BASE_DIR / "downloads" / "pdf_inventory.json"
OCR_DB_PATH = BASE_DIR / "downloads" / "ocr_results.db"
OCR_CACHE_DIR = BASE_DIR / "downloads" / "ocr_cache"
REPORT_PATH = BASE_DIR / "downloads" / "ocr_pipeline_report.json"


def _cache_path_for(rel_pdf_path: str) -> Path:
    return OCR_CACHE_DIR / (rel_pdf_path + ".ocr.json.gz")


def init_ocr_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;

        CREATE TABLE IF NOT EXISTS ocr_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pdf_path TEXT UNIQUE,
            source TEXT,
            il TEXT,
            musabaka_adi TEXT,
            sehir TEXT,
            yaris_tarihi_ham TEXT,
            yaris_tarihi_baslangic TEXT,
            yaris_tarihi_bitis TEXT,
            pages_parsed INTEGER,
            total_results INTEGER,
            valid_results INTEGER,
            club_matched INTEGER,
            athlete_matched INTEGER,
            easyocr_crops INTEGER,
            easyocr_rescued INTEGER,
            status TEXT,
            error TEXT
        );

        CREATE TABLE IF NOT EXISTS ocr_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ocr_event_id INTEGER,
            sayfa_no INTEGER,
            yaris_no TEXT,
            mesafe INTEGER,
            stil TEXT,
            cinsiyet TEXT,
            sira TEXT,
            sporcu_id INTEGER,
            sporcu_adi TEXT,
            sporcu_ham TEXT,
            sporcu_eslesme TEXT,
            dogum_yili INTEGER,
            kulup_id INTEGER,
            kulup_adi TEXT,
            kulup_ham TEXT,
            kulup_eslesme TEXT,
            derece TEXT,
            derece_saniye REAL,
            puan INTEGER,
            zaman_kontrolu TEXT,
            ocr_conf REAL,
            ml_conf REAL,
            used_easyocr INTEGER DEFAULT 0,
            is_valid INTEGER,
            reject_reasons TEXT,
            ham_satir TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_or_event ON ocr_results(ocr_event_id);
        CREATE INDEX IF NOT EXISTS idx_or_valid ON ocr_results(is_valid);
        """
    )
    conn.commit()
    return conn


def _easyocr_crop_line(
    easy_reader: easyocr.Reader, img: np.ndarray, y0_72: float, y1_72: float, dpi: int = 200
) -> str:
    """Satır bandını 200 DPI görüntüden kırpıp EasyOCR ['tr','en'] ile okur."""
    scale = dpi / 72.0
    h_img, w_img = img.shape[:2]
    py0 = max(0, int(y0_72 * scale) - 6)
    py1 = min(h_img, int(y1_72 * scale) + 6)
    if py1 - py0 < 8:
        return ""
    strip = img[py0:py1, 0:w_img]
    texts = easy_reader.readtext(strip, detail=0, paragraph=False)
    return " ".join(str(t).strip() for t in texts if str(t).strip())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10, help="Islenecek maksimum taranmis PDF sayisi (0=hepsi)")
    ap.add_argument("--reset", action="store_true", help="Mevcut ocr_results.db dosyasini sifirla")
    ap.add_argument("--skip-easyocr", action="store_true", help="Ana taramada EasyOCR crop adimini atla (sonradan ayri gecis icin)")
    args = ap.parse_args()

    t0 = time.time()
    if args.reset and OCR_DB_PATH.exists():
        OCR_DB_PATH.unlink()

    inv = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    scanned = [r for r in inv if r.get("kind") == "scanned_image"]

    # Çeşitli illerden dengeli seçim (limit > 0 ise ilk N farklı il/yıl öncelikli)
    if args.limit > 0:
        selected = []
        seen_il = set()
        for r in scanned:
            if r.get("il") not in seen_il:
                seen_il.add(r.get("il"))
                selected.append(r)
            if len(selected) >= args.limit:
                break
        if len(selected) < args.limit:
            for r in scanned:
                if r not in selected:
                    selected.append(r)
                if len(selected) >= args.limit:
                    break
        targets = selected
    else:
        targets = scanned

    conn = init_ocr_db(OCR_DB_PATH)
    cur = conn.cursor()
    done_paths = {r[0] for r in cur.execute("SELECT pdf_path FROM ocr_events WHERE status = 'OK'").fetchall()}
    targets = [t for t in targets if t["path"] not in done_paths]

    print(f"Islenecek taranmis PDF: {len(targets)} (Atlanan tamamlanmis: {len(done_paths)})", flush=True)
    if not targets:
        print("Islenecek yeni PDF yok.")
        return 0

    print("Modeller yukleniyor (RapidOCR CUDA cls=False + PyTorch + Birlesik DB)...", flush=True)
    _pkg = Path(rmod.__file__).parent
    rapid = RapidOCR(
        use_angle_cls=False,
        det_use_cuda=True, det_model_path=str(_pkg / "models" / "ch_PP-OCRv3_det_infer.onnx"),
        rec_use_cuda=True, rec_model_path=str(_pkg / "models" / "ch_PP-OCRv3_rec_infer.onnx"),
    )
    easy = None if args.skip_easyocr else easyocr.Reader(["tr", "en"], gpu=True, verbose=False)
    clf = LineClassifier()
    val = OCREnhancedValidator()
    tr_bounds = _load_tr_age_bounds()

    total_rows = 0
    total_valid = 0
    total_club_ok = 0
    total_ath_ok = 0
    total_crops = 0
    total_rescued_easy = 0
    rej_counter: Counter = Counter()

    for idx, item in enumerate(targets, 1):
        pdf_path = BASE_DIR / item["path"]
        try:
            doc = pymupdf.open(str(pdf_path))
        except Exception as exc:
            cur.execute(
                "INSERT OR REPLACE INTO ocr_events (pdf_path, source, il, status, error) VALUES (?, ?, ?, 'ERROR', ?)",
                (item["path"], item.get("source"), item.get("il"), str(exc)),
            )
            continue

        try:
            n_pages = len(doc)
            all_pages = []
            meta_lines = []
            cache_file = _cache_path_for(item["path"])
            cached_pages = None
            if cache_file.exists():
                try:
                    cached_pages = json.loads(gzip.decompress(cache_file.read_bytes()).decode("utf-8"))
                except Exception:
                    cached_pages = None

            raw_cache_dump = []
            for p_idx in range(n_pages):
                pix = doc[p_idx].get_pixmap(dpi=200)
                img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                if pix.n == 4:
                    img = img[:, :, :3]
                if cached_pages is not None and p_idx < len(cached_pages):
                    res = cached_pages[p_idx]["boxes"]
                else:
                    res, _ = rapid(img)
                    res = res or []
                    raw_cache_dump.append({
                        "page": p_idx + 1,
                        "w": pix.width,
                        "h": pix.height,
                        "boxes": [[box, str(txt), float(cf)] for box, txt, cf in res],
                    })
                vls, oconfs = ocr_boxes_to_visual_lines(res, p_idx + 1, pix.width, pix.height, 72.0 / 200.0)
                preds = clf.predict_visual_lines(vls)
                all_pages.append((vls, oconfs, preds, img))
                if p_idx == 0:
                    meta_lines = [vl for vl, (lbl, _) in zip(vls, preds) if lbl == "EVENT_META"]

            if cached_pages is None and raw_cache_dump:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_bytes(gzip.compress(json.dumps(raw_cache_dump, ensure_ascii=False).encode("utf-8")))

            event_meta = parse_event_meta(meta_lines, fallback_filename=pdf_path.stem)
            ev_yr = int(event_meta["yaris_tarihi_baslangic"][:4]) if event_meta.get("yaris_tarihi_baslangic") else None
            if ev_yr is None:
                m_yr = re.search(r"/(20\d{2})-\d{2}/", item["path"])
                if m_yr:
                    ev_yr = int(m_yr.group(1))
            sehir = event_meta.get("sehir") or (item.get("il").title() if item.get("il") and item.get("il") != "genel" else None)

            curr_race: Dict[str, Any] = {}
            prev_rank = None
            seen_keys = set()
            ev_rows = []
            ev_valid = 0
            ev_club_ok = 0
            ev_ath_ok = 0
            ev_crops = 0
            ev_rescued = 0

            for vls, oconfs, preds, page_img in all_pages:
                i = 0
                while i < len(vls):
                    vl = vls[i]
                    ocf = oconfs[i]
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
                            if parsed.get("sira"):
                                prev_rank = parsed["sira"]
                            mesafe = parsed.pop("_inline_mesafe", None) or curr_race.get("mesafe")
                            stil = parsed.pop("_inline_stil", None) or curr_race.get("stil")
                            cins = parsed.pop("_inline_cinsiyet", None) or curr_race.get("cinsiyet")

                            s_ham = parsed.get("sporcu_ham") or ""
                            k_ham = parsed.get("kulup_adi") or ""
                            dy = parsed.get("dogum_yili")

                            cres = val.match_club(k_ham, sehir=sehir)
                            ares = val.match_athlete(s_ham, dy, cins, normalize_tr(cres["kulup_adi"]), ev_yr)

                            used_easy = 0
                            # Hibrit EasyOCR Türkçe takviyesi: yeni aday kaldıysa yalnızca isim bölgesini tekrar oku
                            if easy is not None and ares["match_type"] == "NEW_CANDIDATE" and mesafe and stil and s_ham:
                                scale = 200 / 72.0
                                h_img, w_img = page_img.shape[:2]
                                py0 = max(0, int(vl.y0 * scale) - 5)
                                py1 = min(h_img, int(vl.y1 * scale) + 5)
                                px0 = max(0, int(vl.x_min * scale) - 4)
                                px1 = min(w_img, int((vl.x_min + (vl.x_max - vl.x_min) * 0.48) * scale))
                                if py1 - py0 >= 8 and px1 - px0 >= 20:
                                    strip = page_img[py0:py1, px0:px1]
                                    easy_parts = easy.readtext(strip, detail=0, paragraph=False)
                                    easy_txt = " ".join(str(t).strip() for t in easy_parts if str(t).strip())
                                    # Sıra numarasını temizle
                                    easy_name = re.sub(r"^\d{1,3}\.?\s*", "", easy_txt).strip()
                                    if easy_name:
                                        ev_crops += 1
                                        used_easy = 1
                                        ares2 = val.match_athlete(easy_name, dy, cins, normalize_tr(cres["kulup_adi"]), ev_yr)
                                        if ares2["match_type"] != "NEW_CANDIDATE":
                                            ares = ares2
                                            ev_rescued += 1

                            # Sert kalite kapıları
                            rejs: List[str] = []
                            is_v = True
                            if not mesafe or not stil:
                                is_v = False
                                rejs.append("MISSING_RACE_META")
                            if any(ch.isdigit() for ch in s_ham):
                                is_v = False
                                rejs.append("INVALID_ATHLETE_NAME")
                            sec = parsed.get("derece_saniye")
                            zk = parsed.get("zaman_kontrolu")
                            if zk == "GEÇERLİ":
                                if sec is None or sec <= 0:
                                    is_v = False
                                    rejs.append("MISSING_TIME")
                                elif mesafe in DISTANCE_TIME_BOUNDS:
                                    lo, hi = DISTANCE_TIME_BOUNDS[int(mesafe)]
                                    age_b = 19
                                    if dy and ev_yr:
                                        eff_age = (ev_yr - int(dy)) + 1
                                        age_b = 13 if eff_age <= 13 else (eff_age if eff_age <= 18 else 19)
                                    tr_min = tr_bounds.get((age_b, cins, int(mesafe), stil)) or STYLE_DISTANCE_MIN_SECONDS.get((int(mesafe), stil))
                                    if tr_min:
                                        lo = max(lo, tr_min)
                                    if not (lo <= sec <= hi):
                                        is_v = False
                                        rejs.append("TR_OR_TIME_OUT_OF_BOUNDS")
                            if dy and ev_yr and not (6 <= (ev_yr - int(dy)) <= 85):
                                is_v = False
                                rejs.append("AGE_OUT_OF_BOUNDS")

                            s_final = ares.get("sporcu_adi") or s_ham
                            k_final = cres.get("kulup_adi") or k_ham
                            dedup_k = (curr_race.get("yaris_no"), mesafe, stil, cins, s_final.lower(), parsed.get("derece"))
                            if dedup_k in seen_keys:
                                i += 1
                                continue
                            seen_keys.add(dedup_k)

                            if is_v:
                                ev_valid += 1
                            if cres.get("match_type") not in ("NEW_CANDIDATE", "EMPTY"):
                                ev_club_ok += 1
                            if ares.get("match_type") not in ("NEW_CANDIDATE", "EMPTY"):
                                ev_ath_ok += 1
                            for rj in rejs:
                                rej_counter[rj] += 1

                            ev_rows.append((
                                vl.page_no, curr_race.get("yaris_no"), mesafe, stil, cins, parsed.get("sira"),
                                ares.get("sporcu_id"), s_final, s_ham, ares.get("match_type"), dy,
                                cres.get("kulup_id"), k_final, k_ham, cres.get("match_type"),
                                parsed.get("derece"), sec, parsed.get("puan"), zk,
                                round(ocf, 3), round(mprob, 3), used_easy, 1 if is_v else 0,
                                json.dumps(rejs, ensure_ascii=False), vl.compact_text,
                            ))
                    i += 1

            cur.execute(
                """
                INSERT OR REPLACE INTO ocr_events (
                    pdf_path, source, il, musabaka_adi, sehir, yaris_tarihi_ham,
                    yaris_tarihi_baslangic, yaris_tarihi_bitis, pages_parsed,
                    total_results, valid_results, club_matched, athlete_matched,
                    easyocr_crops, easyocr_rescued, status, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OK', NULL)
                """,
                (
                    item["path"], item.get("source"), item.get("il"),
                    event_meta.get("musabaka_adi"), sehir, event_meta.get("yaris_tarihi_ham"),
                    event_meta.get("yaris_tarihi_baslangic"), event_meta.get("yaris_tarihi_bitis"),
                    n_pages, len(ev_rows), ev_valid, ev_club_ok, ev_ath_ok, ev_crops, ev_rescued,
                ),
            )
            ev_id = cur.lastrowid
            cur.executemany(
                """
                INSERT INTO ocr_results (
                    ocr_event_id, sayfa_no, yaris_no, mesafe, stil, cinsiyet, sira,
                    sporcu_id, sporcu_adi, sporcu_ham, sporcu_eslesme, dogum_yili,
                    kulup_id, kulup_adi, kulup_ham, kulup_eslesme,
                    derece, derece_saniye, puan, zaman_kontrolu,
                    ocr_conf, ml_conf, used_easyocr, is_valid, reject_reasons, ham_satir
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [(ev_id,) + row for row in ev_rows],
            )
            conn.commit()

            total_rows += len(ev_rows)
            total_valid += ev_valid
            total_club_ok += ev_club_ok
            total_ath_ok += ev_ath_ok
            total_crops += ev_crops
            total_rescued_easy += ev_rescued

            print(
                f"[{idx}/{len(targets)}] {pdf_path.name} ({n_pages}p) | satir={len(ev_rows)} gecerli={ev_valid} kulup={ev_club_ok} sporcu={ev_ath_ok} ({time.time()-t0:.1f}s)",
                flush=True,
            )
        finally:
            doc.close()

    conn.close()
    report = {
        "elapsed_seconds": round(time.time() - t0, 1),
        "pdfs_processed": len(targets),
        "total_rows": total_rows,
        "valid_rows": total_valid,
        "valid_pct": round(100.0 * total_valid / max(total_rows, 1), 2),
        "club_matched": total_club_ok,
        "club_matched_pct": round(100.0 * total_club_ok / max(total_rows, 1), 2),
        "athlete_matched": total_ath_ok,
        "athlete_matched_pct": round(100.0 * total_ath_ok / max(total_rows, 1), 2),
        "easyocr_crops": total_crops,
        "easyocr_rescued": total_rescued_easy,
        "reject_breakdown": dict(rej_counter.most_common()),
        "ocr_db": str(OCR_DB_PATH),
    }
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== OCR PILOT / PIPELINE OZETI ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
