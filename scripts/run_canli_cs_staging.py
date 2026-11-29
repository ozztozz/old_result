# -*- coding: utf-8 -*-
"""
run_canli_cs_staging.py
=======================
downloads/tyf_canli_cs/<il>/cs-<id>/*.pdf altındaki canlı sonuç PDF'lerini
HybridPDFParser + DBValidator ile ayrıştırıp ayrı `downloads/canli_cs_staging.db`
veritabanına yazar.
"""

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

import pymupdf

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import DBValidator
from yuzme_projesi.sonuclar.ml_parser.pipeline import HybridPDFParser
from yuzme_projesi.sonuclar.sqlite_tr import normalize_il_adi

CS_DIR = BASE_DIR / "downloads" / "tyf_canli_cs"
OUT_DB = BASE_DIR / "downloads" / "canli_cs_staging.db"


def init_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        CREATE TABLE IF NOT EXISTS cs_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pdf_path TEXT UNIQUE,
            il TEXT,
            cs_id TEXT,
            musabaka_adi TEXT,
            sehir TEXT,
            yaris_tarihi_baslangic TEXT,
            yaris_tarihi_bitis TEXT,
            kind TEXT,
            total_results INTEGER,
            valid_results INTEGER,
            status TEXT,
            error TEXT
        );
        CREATE TABLE IF NOT EXISTS cs_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cs_file_id INTEGER,
            yaris_no TEXT,
            mesafe INTEGER,
            stil TEXT,
            cinsiyet TEXT,
            sira TEXT,
            sporcu_id INTEGER,
            sporcu_adi TEXT,
            dogum_yili INTEGER,
            kulup_id INTEGER,
            kulup_adi TEXT,
            derece TEXT,
            derece_saniye REAL,
            puan INTEGER,
            zaman_kontrolu TEXT,
            ara_dereceler TEXT,
            is_valid INTEGER,
            reject_reasons TEXT,
            ham_satir TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_csr_file ON cs_results(cs_file_id);
        """
    )
    conn.commit()
    return conn


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cs-dir", type=str, default=str(CS_DIR))
    ap.add_argument("--db", type=str, default=str(OUT_DB))
    args = ap.parse_args()

    cs_dir = Path(args.cs_dir)
    if not cs_dir.is_absolute():
        cs_dir = (BASE_DIR / cs_dir).resolve()
    out_db = Path(args.db)
    if not out_db.is_absolute():
        out_db = (BASE_DIR / out_db).resolve()

    t0 = time.time()
    pdfs = sorted(cs_dir.rglob("*.pdf"))
    conn = init_db(out_db)
    cur = conn.cursor()
    done = {r[0] for r in cur.execute("SELECT pdf_path FROM cs_files WHERE status IN ('OK', 'SCANNED_SKIP')").fetchall()}
    targets = [p for p in pdfs if str(p.relative_to(BASE_DIR)).replace("\\", "/") not in done]

    print(f"Toplam PDF: {len(pdfs)} | Islenecek: {len(targets)} | Atlanan: {len(done)}", flush=True)
    if not targets:
        return 0

    val = DBValidator()
    parser = HybridPDFParser(validator=val)

    tot_valid = 0
    tot_scanned = 0
    for idx, pdf_path in enumerate(targets, 1):
        rel = str(pdf_path.relative_to(BASE_DIR)).replace("\\", "/")
        parts = rel.split("/")
        il = parts[2] if len(parts) > 2 else ""
        cs_id = parts[3] if len(parts) > 3 else ""
        try:
            doc = pymupdf.open(str(pdf_path))
            txt_len = sum(len((pg.get_text("text") or "").strip()) for pg in doc)
            doc.close()
            if txt_len < 60:
                tot_scanned += 1
                cur.execute(
                    "INSERT OR REPLACE INTO cs_files (pdf_path, il, cs_id, kind, total_results, valid_results, status) VALUES (?, ?, ?, 'scanned_image', 0, 0, 'SCANNED_SKIP')",
                    (rel, il, cs_id),
                )
                continue

            out = parser.parse_pdf(pdf_path)
            ev = out["event"]
            sehir = normalize_il_adi(ev.get("sehir") or il) or ev.get("sehir")
            rows = out["results"]
            v_cnt = sum(1 for r in rows if r.get("is_valid", True))
            tot_valid += v_cnt

            cur.execute(
                """
                INSERT OR REPLACE INTO cs_files (
                    pdf_path, il, cs_id, musabaka_adi, sehir, yaris_tarihi_baslangic,
                    yaris_tarihi_bitis, kind, total_results, valid_results, status, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'text_based', ?, ?, 'OK', NULL)
                """,
                (rel, il, cs_id, ev.get("musabaka_adi"), sehir, ev.get("yaris_tarihi_baslangic"), ev.get("yaris_tarihi_bitis"), len(rows), v_cnt),
            )
            fid = cur.lastrowid
            cur.executemany(
                """
                INSERT INTO cs_results (
                    cs_file_id, yaris_no, mesafe, stil, cinsiyet, sira, sporcu_id, sporcu_adi,
                    dogum_yili, kulup_id, kulup_adi, derece, derece_saniye, puan, zaman_kontrolu,
                    ara_dereceler, is_valid, reject_reasons, ham_satir
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        fid, r.get("yaris_no"), r.get("mesafe"), r.get("stil"), r.get("cinsiyet"),
                        r.get("sira"), r.get("sporcu_id"), r.get("sporcu_adi_dogrulanmis") or r.get("sporcu_ham"),
                        r.get("dogum_yili"), r.get("kulup_id"), r.get("kulup_adi_dogrulanmis") or r.get("kulup_adi"),
                        r.get("derece"), r.get("derece_saniye"), r.get("puan"), r.get("zaman_kontrolu"),
                        json.dumps(r.get("ara_dereceler") or {}, ensure_ascii=False),
                        1 if r.get("is_valid", True) else 0,
                        json.dumps(r.get("reject_reasons") or [], ensure_ascii=False),
                        r.get("ham_satir"),
                    )
                    for r in rows
                ],
            )
        except Exception as exc:
            cur.execute(
                "INSERT OR REPLACE INTO cs_files (pdf_path, il, cs_id, status, error) VALUES (?, ?, ?, 'ERROR', ?)",
                (rel, il, cs_id, str(exc)),
            )

        if idx % 100 == 0 or idx == len(targets):
            conn.commit()
            print(f"Ilerleme: {idx}/{len(targets)} ({time.time()-t0:.1f}s) | Gecerli: {tot_valid} | Taranmis atlanan: {tot_scanned}", flush=True)

    conn.commit()
    conn.close()
    print(f"Tamamlandi! ({time.time()-t0:.1f}s) | Gecerli: {tot_valid} | Taranmis: {tot_scanned} | DB: {out_db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
