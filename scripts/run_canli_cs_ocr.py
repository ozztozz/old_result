# -*- coding: utf-8 -*-
"""
run_canli_cs_ocr.py
===================
downloads/canli_cs_staging.db içinde 'SCANNED_SKIP' olarak işaretlenmiş
1.308 adet canlı sonuç PDF'ini RTX 5070 GPU (RapidOCR CUDA, cls=False) +
ocr_cache + OCREnhancedValidator ile işleyip ayrı `downloads/canli_cs_ocr.db`
veritabanına yazar (kaldığı yerden devam / resume destekli).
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
from typing import Any, Dict, List

import numpy as np
import pymupdf
import rapidocr_onnxruntime as rmod
import torch
from rapidocr_onnxruntime import RapidOCR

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
from yuzme_projesi.sonuclar.sqlite_tr import normalize_il_adi

CS_STAGING_DB = BASE_DIR / "downloads" / "canli_cs_staging.db"
OUT_OCR_DB = BASE_DIR / "downloads" / "canli_cs_ocr.db"
OCR_CACHE_DIR = BASE_DIR / "downloads" / "ocr_cache"


def init_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        CREATE TABLE IF NOT EXISTS cs_ocr_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pdf_path TEXT UNIQUE,
            il TEXT,
            cs_id TEXT,
            musabaka_adi TEXT,
            sehir TEXT,
            yaris_tarihi_baslangic TEXT,
            yaris_tarihi_bitis TEXT,
            pages_parsed INTEGER,
            total_results INTEGER,
            valid_results INTEGER,
            status TEXT,
            error TEXT
        );
        CREATE TABLE IF NOT EXISTS cs_ocr_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cs_ocr_file_id INTEGER,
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
            is_valid INTEGER,
            reject_reasons TEXT,
            ham_satir TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_csor_file ON cs_ocr_results(cs_ocr_file_id);
        """
    )
    conn.commit()
    return conn


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staging-db", type=str, default=str(CS_STAGING_DB))
    ap.add_argument("--out-db", type=str, default=str(OUT_OCR_DB))
    args = ap.parse_args()

    staging_db = Path(args.staging_db)
    out_ocr_db = Path(args.out_db)

    t0 = time.time()
    src_conn = sqlite3.connect(f"file:{staging_db}?mode=ro", uri=True)
    scanned_rows = src_conn.execute(
        "SELECT pdf_path, il, cs_id FROM cs_files WHERE status = 'SCANNED_SKIP' ORDER BY pdf_path"
    ).fetchall()
    src_conn.close()

    conn = init_db(out_ocr_db)
    cur = conn.cursor()
    done = {r[0] for r in cur.execute("SELECT pdf_path FROM cs_ocr_files WHERE status = 'OK'").fetchall()}
    targets = [(p, il, cid) for p, il, cid in scanned_rows if p not in done]

    print(f"Toplam taranmis canli PDF: {len(scanned_rows)} | Islenecek: {len(targets)} | Atlanan: {len(done)}", flush=True)
    if not targets:
        return 0

    print("Modeller yukleniyor (RapidOCR CUDA cls=False + PyTorch + Birlesik DB)...", flush=True)
    _pkg = Path(rmod.__file__).parent
    rapid = RapidOCR(
        use_angle_cls=False,
        det_use_cuda=True, det_model_path=str(_pkg / "models" / "ch_PP-OCRv3_det_infer.onnx"),
        rec_use_cuda=True, rec_model_path=str(_pkg / "models" / "ch_PP-OCRv3_rec_infer.onnx"),
    )
    clf = LineClassifier()
    val = OCREnhancedValidator()
    tr_bounds = _load_tr_age_bounds()

    tot_valid = 0
    tot_pages = 0

    for idx, (rel_path, il, cs_id) in enumerate(targets, 1):
        pdf_path = BASE_DIR / rel_path
        try:
            doc = pymupdf.open(str(pdf_path))
        except Exception as exc:
            cur.execute(
                "INSERT OR REPLACE INTO cs_ocr_files (pdf_path, il, cs_id, status, error) VALUES (?, ?, ?, 'ERROR', ?)",
                (rel_path, il, cs_id, str(exc)),
            )
            continue

        try:
            n_pages = len(doc)
            tot_pages += n_pages
            cache_file = OCR_CACHE_DIR / (rel_path + ".ocr.json.gz")
            cached_pages = None
            if cache_file.exists():
                try:
                    cached_pages = json.loads(gzip.decompress(cache_file.read_bytes()).decode("utf-8"))
                except Exception:
                    cached_pages = None

            all_pages = []
            meta_lines = []
            raw_dump = []

            for p_idx in range(n_pages):
                pix = doc[p_idx].get_pixmap(dpi=200)
                if cached_pages is not None and p_idx < len(cached_pages):
                    res = cached_pages[p_idx]["boxes"]
                else:
                    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                    if pix.n == 4:
                        img = img[:, :, :3]
                    res, _ = rapid(img)
                    res = res or []
                    raw_dump.append({
                        "page": p_idx + 1, "w": pix.width, "h": pix.height,
                        "boxes": [[b, str(t), float(c)] for b, t, c in res],
                    })
                vls, oconfs = ocr_boxes_to_visual_lines(res, p_idx + 1, pix.width, pix.height, 72.0 / 200.0)
                preds = clf.predict_visual_lines(vls)
                all_pages.append((vls, oconfs, preds))
                if p_idx == 0:
                    meta_lines = [vl for vl, (lbl, _) in zip(vls, preds) if lbl == "EVENT_META"]

            if cached_pages is None and raw_dump:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_bytes(gzip.compress(json.dumps(raw_dump, ensure_ascii=False).encode("utf-8")))

            ev_meta = parse_event_meta(meta_lines, fallback_filename=pdf_path.stem)
            ev_yr = int(ev_meta["yaris_tarihi_baslangic"][:4]) if ev_meta.get("yaris_tarihi_baslangic") else None
            sehir = normalize_il_adi(ev_meta.get("sehir") or il) or ev_meta.get("sehir")

            curr_race: Dict[str, Any] = {}
            prev_rank = None
            seen_keys = set()
            ev_rows = []
            ev_valid = 0

            for vls, oconfs, preds in all_pages:
                i = 0
                while i < len(vls):
                    vl = vls[i]
                    ocf = oconfs[i]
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

                            rejs = []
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
                                        eff = (ev_yr - int(dy)) + 1
                                        age_b = 13 if eff <= 13 else (eff if eff <= 18 else 19)
                                    tr_min = tr_bounds.get((age_b, cins, int(mesafe), stil)) or STYLE_DISTANCE_MIN_SECONDS.get((int(mesafe), stil))
                                    if tr_min:
                                        lo = max(lo, tr_min)
                                    if not (lo <= sec <= hi):
                                        is_v = False
                                        rejs.append("TR_OR_TIME_OUT_OF_BOUNDS")

                            s_final = ares.get("sporcu_adi") or s_ham
                            k_final = cres.get("kulup_adi") or k_ham
                            dk = (curr_race.get("yaris_no"), mesafe, stil, cins, s_final.lower(), parsed.get("derece"))
                            if dk in seen_keys:
                                i += 1
                                continue
                            seen_keys.add(dk)
                            if is_v:
                                ev_valid += 1
                            ev_rows.append((
                                vl.page_no, curr_race.get("yaris_no"), mesafe, stil, cins, parsed.get("sira"),
                                ares.get("sporcu_id"), s_final, s_ham, ares.get("match_type"), dy,
                                cres.get("kulup_id"), k_final, k_ham, cres.get("match_type"),
                                parsed.get("derece"), sec, parsed.get("puan"), zk,
                                round(ocf, 3), 1 if is_v else 0, json.dumps(rejs, ensure_ascii=False), vl.compact_text,
                            ))
                    i += 1

            cur.execute(
                """
                INSERT OR REPLACE INTO cs_ocr_files (
                    pdf_path, il, cs_id, musabaka_adi, sehir, yaris_tarihi_baslangic,
                    yaris_tarihi_bitis, pages_parsed, total_results, valid_results, status, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OK', NULL)
                """,
                (
                    rel_path, il, cs_id, ev_meta.get("musabaka_adi"), sehir,
                    ev_meta.get("yaris_tarihi_baslangic"), ev_meta.get("yaris_tarihi_bitis"),
                    n_pages, len(ev_rows), ev_valid,
                ),
            )
            fid = cur.lastrowid
            cur.executemany(
                """
                INSERT INTO cs_ocr_results (
                    cs_ocr_file_id, sayfa_no, yaris_no, mesafe, stil, cinsiyet, sira,
                    sporcu_id, sporcu_adi, sporcu_ham, sporcu_eslesme, dogum_yili,
                    kulup_id, kulup_adi, kulup_ham, kulup_eslesme,
                    derece, derece_saniye, puan, zaman_kontrolu, ocr_conf, is_valid, reject_reasons, ham_satir
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [(fid,) + r for r in ev_rows],
            )
            tot_valid += ev_valid
        finally:
            doc.close()

        if idx % 25 == 0 or idx == len(targets):
            conn.commit()
            print(f"Ilerleme: {idx}/{len(targets)} ({tot_pages}p, {time.time()-t0:.1f}s) | Gecerli: {tot_valid}", flush=True)

    conn.commit()
    conn.close()
    print(f"Tamamlandi! ({time.time()-t0:.1f}s) | Sayfa: {tot_pages} | Gecerli: {tot_valid} | DB: {out_ocr_db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
