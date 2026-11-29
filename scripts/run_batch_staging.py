# -*- coding: utf-8 -*-
"""
run_batch_staging.py
====================
downloads/pdf_inventory.json içindeki tüm metin tabanlı sonuç listesi PDF'lerini
(1.026 PDF / ~43.178 sayfa) PyTorch + koordinat + DB doğrulama hattından geçirir;
sonuçları ana DB'ye dokunmadan `downloads/staging_results.db` (SQLite) ve
`downloads/staging_quality_report.json` olarak kaydeder.
"""

import json
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import DBValidator
from yuzme_projesi.sonuclar.ml_parser.pipeline import HybridPDFParser

INVENTORY_PATH = BASE_DIR / "downloads" / "pdf_inventory.json"
STAGING_DB_PATH = BASE_DIR / "downloads" / "staging_results.db"
REPORT_PATH = BASE_DIR / "downloads" / "staging_quality_report.json"


def init_staging_db(db_path: Path) -> sqlite3.Connection:
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;

        CREATE TABLE staging_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pdf_path TEXT UNIQUE,
            source TEXT,
            il TEXT,
            format_family TEXT,
            musabaka_adi TEXT,
            sehir TEXT,
            yaris_tarihi_ham TEXT,
            yaris_tarihi_baslangic TEXT,
            yaris_tarihi_bitis TEXT,
            havuz TEXT,
            pages_parsed INTEGER,
            total_results INTEGER,
            high_confidence INTEGER,
            club_matched INTEGER,
            athlete_matched INTEGER,
            flagged INTEGER,
            status TEXT,
            error TEXT
        );

        CREATE TABLE staging_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            staging_event_id INTEGER,
            sayfa_no INTEGER,
            satir_no INTEGER,
            yaris_no TEXT,
            cinsiyet TEXT,
            mesafe INTEGER,
            stil TEXT,
            yas_grubu TEXT,
            sira TEXT,
            kulvar INTEGER,
            seri TEXT,
            sporcu_id INTEGER,
            sporcu_adi TEXT,
            sporcu_maskeli TEXT,
            sporcu_eslesme TEXT,
            dogum_yili INTEGER,
            sporcu_yas TEXT,
            hesaplanan_yas INTEGER,
            kulup_id INTEGER,
            kulup_adi TEXT,
            kulup_eslesme TEXT,
            derece TEXT,
            derece_saniye REAL,
            puan INTEGER,
            zaman_kontrolu TEXT,
            beraberlik_mi TEXT,
            ara_dereceler TEXT,
            confidence REAL,
            audit_flags TEXT,
            is_valid INTEGER,
            reject_reasons TEXT,
            ham_satir TEXT
        );

        CREATE INDEX idx_sr_event ON staging_results(staging_event_id);
        CREATE INDEX idx_sr_conf ON staging_results(confidence);
        CREATE INDEX idx_sr_valid ON staging_results(is_valid);
        CREATE INDEX idx_sr_sporcu ON staging_results(sporcu_id);
        CREATE INDEX idx_sr_kulup ON staging_results(kulup_id);
        """
    )
    conn.commit()
    return conn


def main() -> int:
    t0 = time.time()
    inv = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    targets = [r for r in inv if r.get("kind") == "text_based" and r.get("doc_type") == "result_list"]
    print(f"Hedef metin tabanli sonuc PDF sayisi: {len(targets)}", flush=True)

    print("Referans sunucu DB yukleniyor...", flush=True)
    validator = DBValidator()
    parser = HybridPDFParser(validator=validator)
    conn = init_staging_db(STAGING_DB_PATH)
    cur = conn.cursor()

    total_rows = 0
    total_valid = 0
    total_quarantined = 0
    total_dedup_skipped = 0
    total_high = 0
    total_club_ok = 0
    total_ath_ok = 0
    total_flagged = 0
    failed_pdfs = 0
    flag_counter: Counter = Counter()
    reject_counter: Counter = Counter()

    for idx, item in enumerate(targets, 1):
        pdf_path = BASE_DIR / item["path"]
        try:
            out = parser.parse_pdf(pdf_path)
            ev = out["event"]
            st = out["stats"]
            cur.execute(
                """
                INSERT INTO staging_events (
                    pdf_path, source, il, format_family, musabaka_adi, sehir,
                    yaris_tarihi_ham, yaris_tarihi_baslangic, yaris_tarihi_bitis, havuz,
                    pages_parsed, total_results, high_confidence, club_matched,
                    athlete_matched, flagged, status, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OK', NULL)
                """,
                (
                    item["path"], item.get("source"), item.get("il"), item.get("format_family"),
                    ev.get("musabaka_adi"), ev.get("sehir"), ev.get("yaris_tarihi_ham"),
                    ev.get("yaris_tarihi_baslangic"), ev.get("yaris_tarihi_bitis"), ev.get("havuz"),
                    out.get("pages_parsed"), st["total_results"], st["high_confidence"],
                    st["club_matched"], st["athlete_matched"], st["flagged"],
                ),
            )
            ev_id = cur.lastrowid

            batch_rows = []
            seen_keys = set()
            for r in out["results"]:
                ath_name = r.get("sporcu_adi_dogrulanmis") or r.get("sporcu_ham") or ""
                dedup_key = (
                    r.get("yaris_no"),
                    r.get("mesafe"),
                    r.get("stil"),
                    r.get("cinsiyet"),
                    ath_name.strip().lower(),
                    r.get("derece"),
                )
                if dedup_key in seen_keys:
                    total_dedup_skipped += 1
                    continue
                seen_keys.add(dedup_key)

                flags = r.get("audit_flags") or []
                for fl in flags:
                    flag_counter[fl.split("(")[0]] += 1
                rejs = r.get("reject_reasons") or []
                for rj in rejs:
                    reject_counter[rj] += 1
                is_v = 1 if r.get("is_valid", True) else 0
                if is_v:
                    total_valid += 1
                else:
                    total_quarantined += 1

                batch_rows.append(
                    (
                        ev_id,
                        r.get("sayfa_no"),
                        r.get("satir_no"),
                        r.get("yaris_no"),
                        r.get("cinsiyet"),
                        r.get("mesafe"),
                        r.get("stil"),
                        r.get("yas_grubu"),
                        r.get("sira"),
                        r.get("kulvar"),
                        r.get("seri"),
                        r.get("sporcu_id"),
                        ath_name,
                        r.get("sporcu_maskeli"),
                        r.get("sporcu_eslesme"),
                        r.get("dogum_yili"),
                        r.get("sporcu_yas"),
                        r.get("hesaplanan_yas"),
                        r.get("kulup_id"),
                        r.get("kulup_adi_dogrulanmis") or r.get("kulup_adi"),
                        r.get("kulup_eslesme"),
                        r.get("derece"),
                        r.get("derece_saniye"),
                        r.get("puan"),
                        r.get("zaman_kontrolu"),
                        r.get("beraberlik_mi"),
                        json.dumps(r.get("ara_dereceler") or {}, ensure_ascii=False),
                        r.get("confidence"),
                        json.dumps(flags, ensure_ascii=False),
                        is_v,
                        json.dumps(rejs, ensure_ascii=False),
                        r.get("ham_satir"),
                    )
                )

            cur.executemany(
                """
                INSERT INTO staging_results (
                    staging_event_id, sayfa_no, satir_no, yaris_no, cinsiyet, mesafe, stil, yas_grubu,
                    sira, kulvar, seri, sporcu_id, sporcu_adi, sporcu_maskeli, sporcu_eslesme,
                    dogum_yili, sporcu_yas, hesaplanan_yas, kulup_id, kulup_adi, kulup_eslesme,
                    derece, derece_saniye, puan, zaman_kontrolu, beraberlik_mi, ara_dereceler,
                    confidence, audit_flags, is_valid, reject_reasons, ham_satir
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch_rows,
            )

            total_rows += st["total_results"]
            total_high += st["high_confidence"]
            total_club_ok += st["club_matched"]
            total_ath_ok += st["athlete_matched"]
            total_flagged += st["flagged"]
        except Exception as exc:
            failed_pdfs += 1
            cur.execute(
                """
                INSERT INTO staging_events (pdf_path, source, il, format_family, status, error)
                VALUES (?, ?, ?, ?, 'ERROR', ?)
                """,
                (item["path"], item.get("source"), item.get("il"), item.get("format_family"), str(exc)),
            )

        if idx % 50 == 0 or idx == len(targets):
            conn.commit()
            elapsed = time.time() - t0
            print(
                f"Ilerleme: {idx}/{len(targets)} ({elapsed:.1f}s) | Kayit: {total_rows} | YuksekGuven: {total_high} | KulupOK: {total_club_ok} | SporcuOK: {total_ath_ok} | Hata: {failed_pdfs}",
                flush=True,
            )

    conn.commit()
    conn.close()

    report = {
        "total_pdfs": len(targets),
        "failed_pdfs": failed_pdfs,
        "total_results": total_rows,
        "valid_results": total_valid,
        "valid_pct": round(100.0 * total_valid / max(total_valid + total_quarantined, 1), 2),
        "quarantined_results": total_quarantined,
        "dedup_skipped": total_dedup_skipped,
        "high_confidence": total_high,
        "high_confidence_pct": round(100.0 * total_high / max(total_rows, 1), 2),
        "club_matched": total_club_ok,
        "club_matched_pct": round(100.0 * total_club_ok / max(total_rows, 1), 2),
        "athlete_matched": total_ath_ok,
        "athlete_matched_pct": round(100.0 * total_ath_ok / max(total_rows, 1), 2),
        "flagged_rows": total_flagged,
        "flag_breakdown": dict(flag_counter.most_common()),
        "reject_breakdown": dict(reject_counter.most_common()),
        "elapsed_seconds": round(time.time() - t0, 1),
        "staging_db": str(STAGING_DB_PATH),
    }
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== TOPLU STAGING OZETI ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
