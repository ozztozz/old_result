# -*- coding: utf-8 -*-
"""
scan_tyf_merkez_dual.py
=======================
https://canli.tyf.gov.tr/<prefix>/cs-<id>/ (varsayılan: tyf, 1..1000) sayfalarını tarar:
1. Eğer sayfada gerçek bir Lenex dosyası (results.lxf / *.lxf / *.lef) 200 OK olarak
   sunuluyorsa: indirir ve doğrudan lenex_parser.py ile parse edip
   downloads/tyf_merkez_staging.db veritabanına yazar (PDF indirmeyi atlar).
2. Eğer Lenex dosyası yoksa (404):
   ResultList_*.pdf / *sonuc*.pdf dosyalarını downloads/tyf_merkez_cs/<prefix>/cs-<id>/
   altına indirir ve ileride PDF/OCR parser ile işlenmek üzere PENDING_PDF olarak kaydeder.
"""

import argparse
import json
import re
import sqlite3
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
import urllib3
from requests.adapters import HTTPAdapter

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.lenex_parser import parse_lenex

OUT_ROOT = BASE_DIR / "downloads" / "tyf_merkez_cs"
STAGING_DB = BASE_DIR / "downloads" / "tyf_merkez_staging.db"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 5.1) AppleWebKit/537.36"}


def _make_session(pool_size: int) -> requests.Session:
    s = requests.Session()
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update(HEADERS)
    s.verify = False
    return s


def _init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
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
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cs_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cs_file_id INTEGER,
            yaris_no INTEGER,
            mesafe INTEGER,
            stil TEXT,
            cinsiyet TEXT,
            sira INTEGER,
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
        )
        """
    )
    conn.commit()
    return conn


def _probe_meet(session: requests.Session, prefix: str, cs_id: int) -> Optional[Dict]:
    url = f"https://canli.tyf.gov.tr/{prefix}/cs-{cs_id}/"
    try:
        r = session.get(url, timeout=8.0)
        if r.status_code != 200:
            return None
        html = r.text
    except requests.RequestException:
        return None

    # Lenex linkleri (önce results.lxf dene, yoksa html içindeki .lxf/.lef)
    lxf_candidates = ["results.lxf"]
    for m in re.findall(r'href=["\']([^"\']+\.(?:lxf|lef)(?:\?[^"\']*)?)["\']', html, re.I):
        if m.strip() not in lxf_candidates:
            lxf_candidates.append(m.strip())

    lxf_url = None
    lxf_bytes = None
    for cand in lxf_candidates:
        full = urllib.parse.urljoin(url, cand)
        try:
            rl = session.get(full, timeout=15.0)
            if rl.status_code == 200 and rl.content and (rl.content[:2] == b"PK" or rl.content.lstrip()[:1] == b"<"):
                lxf_url = full
                lxf_bytes = rl.content
                break
        except requests.RequestException:
            continue

    if lxf_url and lxf_bytes:
        return {
            "prefix": prefix,
            "cs_id": cs_id,
            "url": url,
            "mode": "LENEX",
            "lxf_url": lxf_url,
            "lxf_bytes": lxf_bytes,
            "pdf_urls": [],
        }

    # Lenex yoksa sonuç PDF'lerini topla
    pdfs = sorted(set(re.findall(r'href=["\']([^"\']+\.pdf(?:\?[^"\']*)?)["\']', html, re.I)))
    result_urls = []
    for p in pdfs:
        pl = p.lower()
        if "result" in pl or "sonuc" in pl:
            result_urls.append(urllib.parse.urljoin(url, p.strip()))

    return {
        "prefix": prefix,
        "cs_id": cs_id,
        "url": url,
        "mode": "PDF",
        "lxf_url": None,
        "lxf_bytes": None,
        "pdf_urls": result_urls,
    }


def _download_pdf(session: requests.Session, prefix: str, cs_id: int, pdf_url: str) -> Dict:
    fname = urllib.parse.unquote(urllib.parse.urlparse(pdf_url).path.split("/")[-1])
    dest = OUT_ROOT / prefix / f"cs-{cs_id}" / fname
    dest.parent.mkdir(parents=True, exist_ok=True)
    rel = str(dest.relative_to(BASE_DIR)).replace("\\", "/")

    if dest.exists() and dest.stat().st_size > 0:
        return {"cs_id": cs_id, "url": pdf_url, "path": rel, "status": "skipped", "bytes": dest.stat().st_size}

    try:
        r = session.get(pdf_url, timeout=30.0)
        if r.status_code != 200 or not r.content:
            return {"cs_id": cs_id, "url": pdf_url, "path": rel, "status": f"http_{r.status_code}", "bytes": 0}
        dest.write_bytes(r.content)
        return {"cs_id": cs_id, "url": pdf_url, "path": rel, "status": "downloaded", "bytes": len(r.content)}
    except Exception as exc:
        return {"cs_id": cs_id, "url": pdf_url, "path": rel, "status": "failed", "error": str(exc), "bytes": 0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix", type=str, default="tyf", help="URL prefix (varsayilan: tyf)")
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=1000)
    ap.add_argument("--workers", type=int, default=32)
    args = ap.parse_args()

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    conn = _init_db(STAGING_DB)
    cur = conn.cursor()
    session = _make_session(args.workers + 8)
    t0 = time.time()

    ids = list(range(args.start, args.end + 1))
    print(f"Taraniyor: /{args.prefix}/cs-{args.start}..{args.end} ({len(ids)} ID)", flush=True)

    meets: List[Dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(_probe_meet, session, args.prefix, cid) for cid in ids]
        for fut in as_completed(futs):
            res = fut.result()
            if res is not None:
                meets.append(res)

    meets.sort(key=lambda m: m["cs_id"])
    lenex_meets = [m for m in meets if m["mode"] == "LENEX"]
    pdf_meets = [m for m in meets if m["mode"] == "PDF"]
    print(f"Bulunan aktif musabaka: {len(meets)} | LENEX: {len(lenex_meets)} | PDF fallback: {len(pdf_meets)}", flush=True)

    # 1. LENEX müsabakalarını kaydet ve doğrudan parse et
    lenex_rows_total = 0
    for m in lenex_meets:
        cs_label = f"cs-{m['cs_id']}"
        dest = OUT_ROOT / args.prefix / cs_label / "results.lxf"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(m["lxf_bytes"])
        rel = str(dest.relative_to(BASE_DIR)).replace("\\", "/")

        try:
            parsed = parse_lenex(m["lxf_bytes"])
            meet_meta = parsed["meet"]
            st = parsed["stats"]

            cur.execute("DELETE FROM cs_results WHERE cs_file_id IN (SELECT id FROM cs_files WHERE pdf_path = ?)", (rel,))
            cur.execute("DELETE FROM cs_files WHERE pdf_path = ?", (rel,))
            cur.execute(
                """
                INSERT INTO cs_files (
                    pdf_path, il, cs_id, musabaka_adi, sehir,
                    yaris_tarihi_baslangic, yaris_tarihi_bitis, kind,
                    total_results, valid_results, status, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'LENEX', ?, ?, 'OK', NULL)
                """,
                (
                    rel,
                    args.prefix,
                    cs_label,
                    meet_meta["musabaka_adi"],
                    meet_meta["sehir"],
                    meet_meta["yaris_tarihi_baslangic"],
                    meet_meta["yaris_tarihi_bitis"],
                    st["total_results"],
                    st["valid_results"],
                ),
            )
            fid = cur.lastrowid
            cur.executemany(
                """
                INSERT INTO cs_results (
                    cs_file_id, yaris_no, mesafe, stil, cinsiyet, sira,
                    sporcu_id, sporcu_adi, dogum_yili, kulup_id, kulup_adi,
                    derece, derece_saniye, puan, zaman_kontrolu, ara_dereceler,
                    is_valid, reject_reasons, ham_satir
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, NULL, ?, ?, ?, ?, ?, NULL, ?, ?, NULL)
                """,
                [
                    (
                        fid, r["yaris_no"], r["mesafe"], r["stil"], r["cinsiyet"], r["sira"],
                        r["sporcu_adi"], r["dogum_yili"], r["kulup_adi"],
                        r["derece"], r["derece_saniye"], r["puan"], r["zaman_kontrolu"],
                        r["is_valid"], r["reject_reason"],
                    )
                    for r in parsed["results"]
                ],
            )
            lenex_rows_total += st["valid_results"]
            print(f"  [LENEX OK] {cs_label}: {meet_meta['musabaka_adi']} -> {st['valid_results']}/{st['total_results']} sonuc", flush=True)
        except Exception as exc:
            cur.execute(
                "INSERT OR REPLACE INTO cs_files (pdf_path, il, cs_id, kind, status, error) VALUES (?, ?, ?, 'LENEX', 'ERROR', ?)",
                (rel, args.prefix, cs_label, str(exc)),
            )
            print(f"  [LENEX ERR] {cs_label}: {exc}", flush=True)

    conn.commit()

    # 2. Lenex olmayan müsabakaların PDF'lerini indir ve PENDING_PDF olarak kaydet
    pdf_tasks: List[Tuple[int, str]] = []
    for m in pdf_meets:
        for pu in m["pdf_urls"]:
            pdf_tasks.append((m["cs_id"], pu))

    dl_results: List[Dict] = []
    if pdf_tasks:
        print(f"PDF indiriliyor: {len(pdf_tasks)} dosya...", flush=True)
        with ThreadPoolExecutor(max_workers=min(16, args.workers)) as pool:
            futs = [pool.submit(_download_pdf, session, args.prefix, cid, pu) for cid, pu in pdf_tasks]
            for fut in as_completed(futs):
                dl_results.append(fut.result())

        for dr in dl_results:
            if dr["status"] in ("downloaded", "skipped"):
                cur.execute(
                    """
                    INSERT OR IGNORE INTO cs_files (pdf_path, il, cs_id, kind, status)
                    VALUES (?, ?, ?, 'PDF', 'PENDING_PDF')
                    """,
                    (dr["path"], args.prefix, f"cs-{dr['cs_id']}"),
                )
        conn.commit()

    dl_ok = sum(1 for d in dl_results if d["status"] == "downloaded")
    dl_skip = sum(1 for d in dl_results if d["status"] == "skipped")
    dl_fail = sum(1 for d in dl_results if d["status"] not in ("downloaded", "skipped"))
    dl_bytes = sum(d["bytes"] for d in dl_results)

    manifest = {
        "prefix": args.prefix,
        "range": [args.start, args.end],
        "elapsed_sec": round(time.time() - t0, 2),
        "active_meets": len(meets),
        "lenex_meets": len(lenex_meets),
        "lenex_valid_results": lenex_rows_total,
        "pdf_meets": len(pdf_meets),
        "pdf_total": len(pdf_tasks),
        "pdf_downloaded": dl_ok,
        "pdf_skipped": dl_skip,
        "pdf_failed": dl_fail,
        "pdf_mb": round(dl_bytes / (1024 * 1024), 2),
    }
    manifest_path = OUT_ROOT / f"manifest_{args.prefix}_{args.start}_{args.end}.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== OZET ===", flush=True)
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
