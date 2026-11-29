# -*- coding: utf-8 -*-
"""
scan_and_download_canli_cs.py
=============================
https://canli.tyf.gov.tr/<il>/cs-<id>/ formatındaki sayfaları tarar,
aktif (HTTP 200) yarışlardan yalnızca sonuç PDF'lerini (ResultList_*.pdf / *sonuc*.pdf)
yerel `downloads/tyf_canli_cs/<il>/cs-<id>/` altına indirir.
--il all verilince 81 ilin tamamını tarar; HTTP keep-alive (requests.Session) kullanır.
"""

import argparse
import json
import re
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Tuple

import requests
import urllib3
from requests.adapters import HTTPAdapter

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.sqlite_tr import _TURKIYE_ILLERI, tr_fold

OUT_ROOT = BASE_DIR / "downloads" / "tyf_canli_cs"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def _all_province_slugs() -> List[str]:
    return [tr_fold(il).replace(" ", "") for il in _TURKIYE_ILLERI]


def _make_session(pool_size: int) -> requests.Session:
    s = requests.Session()
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update(HEADERS)
    s.verify = False
    return s


def _build_url(il: str, cs_id: int) -> str:
    if il and il.lower() not in ("merkez", "none", "-"):
        return f"https://canli.tyf.gov.tr/{il}/cs-{cs_id}/"
    return f"https://canli.tyf.gov.tr/cs-{cs_id}/"


def check_and_fetch(session: requests.Session, il: str, cs_id: int, timeout: float = 5.0) -> Tuple[str, int, str, List[str]]:
    url = _build_url(il, cs_id)
    try:
        r_head = session.head(url, timeout=timeout, allow_redirects=True)
        if r_head.status_code != 200:
            return il, cs_id, url, []
        r_get = session.get(url, timeout=10.0)
        if r_get.status_code != 200:
            return il, cs_id, url, []
        html = r_get.text
    except requests.RequestException:
        return il, cs_id, url, []

    pdfs = sorted(set(re.findall(r'href=["\']([^"\']+\.pdf(?:\?[^"\']*)?)["\']', html, re.I)))
    result_urls = []
    for p in pdfs:
        pl = p.lower()
        if "result" in pl or "sonuc" in pl:
            result_urls.append(urllib.parse.urljoin(url, p.strip()))
    return il, cs_id, url, result_urls


def download_pdf(session: requests.Session, il: str, cs_id: int, pdf_url: str) -> Dict:
    fname = urllib.parse.unquote(urllib.parse.urlparse(pdf_url).path.split("/")[-1])
    dest = OUT_ROOT / il / f"cs-{cs_id}" / fname
    dest.parent.mkdir(parents=True, exist_ok=True)

    if dest.exists() and dest.stat().st_size > 0:
        return {"il": il, "cs_id": cs_id, "url": pdf_url, "path": str(dest.relative_to(BASE_DIR)).replace("\\", "/"), "status": "skipped", "bytes": dest.stat().st_size}

    try:
        r = session.get(pdf_url, timeout=30.0)
        if r.status_code != 200 or not r.content:
            return {"il": il, "cs_id": cs_id, "url": pdf_url, "status": f"http_{r.status_code}", "bytes": 0}
        dest.write_bytes(r.content)
        return {"il": il, "cs_id": cs_id, "url": pdf_url, "path": str(dest.relative_to(BASE_DIR)).replace("\\", "/"), "status": "downloaded", "bytes": len(r.content)}
    except Exception as exc:
        return {"il": il, "cs_id": cs_id, "url": pdf_url, "status": "failed", "error": str(exc), "bytes": 0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--il", type=str, default="ankara", help="Il slug (ankara, istanbul), 'merkez' veya 'all' (81 il)")
    ap.add_argument("--start", type=int, default=1003000, help="Baslangic cs ID")
    ap.add_argument("--end", type=int, default=1006000, help="Bitis cs ID")
    ap.add_argument("--workers", type=int, default=32)
    args = ap.parse_args()

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    provinces = _all_province_slugs() if args.il.lower() == "all" else [args.il.lower()]
    ids = list(range(args.start, args.end + 1))

    print(f"Taraniyor: {len(provinces)} il x {len(ids)} ID ({args.start}..{args.end})", flush=True)
    t0 = time.time()
    session = _make_session(args.workers + 8)

    all_results: List[Dict] = []
    total_found_pages = 0
    total_dl, total_sk, total_fl, total_bytes = 0, 0, 0, 0

    try:
        for p_idx, il in enumerate(provinces, 1):
            found_pages: List[Tuple[int, str, List[str]]] = []
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futs = [pool.submit(check_and_fetch, session, il, cid) for cid in ids]
                for fut in as_completed(futs):
                    _, cid, url, rpdfs = fut.result()
                    if rpdfs:
                        found_pages.append((cid, url, rpdfs))

            found_pages.sort()
            if found_pages:
                total_found_pages += len(found_pages)
                tasks = [(il, cid, u) for cid, _, rpdfs in found_pages for u in rpdfs]
                with ThreadPoolExecutor(max_workers=12) as dpool:
                    dfuts = [dpool.submit(download_pdf, session, i_il, cid, u) for i_il, cid, u in tasks]
                    for fut in as_completed(dfuts):
                        r = fut.result()
                        all_results.append(r)
                        total_bytes += r.get("bytes", 0)
                        if r["status"] == "downloaded":
                            total_dl += 1
                        elif r["status"] == "skipped":
                            total_sk += 1
                        else:
                            total_fl += 1
                print(
                    f"[{p_idx}/{len(provinces)}] {il}: {len(found_pages)} yaris, {len(tasks)} PDF | Toplam indirilen: {total_dl} ({time.time()-t0:.1f}s)",
                    flush=True,
                )
            elif p_idx % 10 == 0 or p_idx == len(provinces):
                print(f"[{p_idx}/{len(provinces)}] {il}: 0 yaris ({time.time()-t0:.1f}s)", flush=True)
    finally:
        session.close()

    manifest_path = OUT_ROOT / f"manifest_{args.il}_{args.start}_{args.end}.json"
    manifest_path.write_text(json.dumps(all_results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"\nTamamlandi! ({time.time()-t0:.1f}s) | Yaris sayfasi: {total_found_pages} | "
        f"Indirilen: {total_dl}, Atlanan: {total_sk}, Hatali: {total_fl}, Boyut: {total_bytes/(1024*1024):.2f} MB",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
