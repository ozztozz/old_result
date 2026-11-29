# -*- coding: utf-8 -*-
"""
TYF Sonuç PDF İndirici (https://www.tyf.gov.tr/spor/yuzme/dosyalar/sonuclar.html)
Sayfadaki tüm benzersiz sonuç PDF'lerini yerel `downloads/tyf_sonuclar/` klasörüne indirir.
Var olan (boyutu > 0) dosyaları atlar; tekrar çalıştırılabilir (idempotent).
"""

import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Tuple

SOURCE_URL = "https://www.tyf.gov.tr/spor/yuzme/dosyalar/sonuclar.html"
BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = BASE_DIR / "downloads" / "tyf_sonuclar"
MANIFEST_PATH = OUT_DIR / "manifest.json"

SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def fetch_pdf_links() -> List[str]:
    req = urllib.request.Request(SOURCE_URL, headers=HEADERS)
    with urllib.request.urlopen(req, context=SSL_CTX, timeout=30) as resp:
        html = resp.read().decode("utf-8", errors="replace")

    raw_links = re.findall(r'href=["\']([^"\']+\.pdf(?:\?[^"\']*)?)["\']', html, re.I)
    seen = set()
    unique_urls: List[str] = []
    for link in raw_links:
        full_url = urllib.parse.urljoin(SOURCE_URL, link.strip())
        if full_url not in seen:
            seen.add(full_url)
            unique_urls.append(full_url)
    return unique_urls


def target_path_for(url: str) -> Path:
    parsed = urllib.parse.urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    filename = urllib.parse.unquote(parts[-1]) if parts else "document.pdf"
    # Upload klasörü (ör. 2026-07) varsa alt klasör olarak kullan
    ym = "other"
    m = re.search(r"/upload/\d+/(\d{4}-\d{2})/", parsed.path)
    if m:
        ym = m.group(1)
    # Windows geçersiz dosya karakterlerini temizle
    safe_name = re.sub(r'[<>:"/\\|?*]', "_", filename)
    return OUT_DIR / ym / safe_name


def download_one(url: str, retries: int = 3) -> Dict:
    dest = target_path_for(url)
    dest.parent.mkdir(parents=True, exist_ok=True)

    if dest.exists() and dest.stat().st_size > 0:
        return {
            "url": url,
            "path": str(dest.relative_to(BASE_DIR)).replace("\\", "/"),
            "status": "skipped",
            "bytes": dest.stat().st_size,
        }

    last_err = None
    for attempt in range(1, retries + 1):
        try:
            # URL içinde ASCII dışı karakter varsa encode et
            parsed = urllib.parse.urlsplit(url)
            encoded_path = urllib.parse.quote(urllib.parse.unquote(parsed.path), safe="/")
            safe_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, encoded_path, parsed.query, parsed.fragment))

            req = urllib.request.Request(safe_url, headers=HEADERS)
            with urllib.request.urlopen(req, context=SSL_CTX, timeout=60) as resp:
                data = resp.read()
            if not data:
                raise ValueError("Boş yanıt (0 byte)")
            tmp_dest = dest.with_suffix(".part")
            tmp_dest.write_bytes(data)
            tmp_dest.replace(dest)
            return {
                "url": url,
                "path": str(dest.relative_to(BASE_DIR)).replace("\\", "/"),
                "status": "downloaded",
                "bytes": len(data),
            }
        except Exception as exc:
            last_err = str(exc)
            time.sleep(1.0 * attempt)

    return {
        "url": url,
        "path": str(dest.relative_to(BASE_DIR)).replace("\\", "/"),
        "status": "failed",
        "error": last_err,
        "bytes": 0,
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Liste aliniyor: {SOURCE_URL}")
    urls = fetch_pdf_links()
    print(f"Toplam benzersiz PDF linki: {len(urls)}")

    results: List[Dict] = []
    downloaded = 0
    skipped = 0
    failed = 0
    total_bytes = 0

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(download_one, u): u for u in urls}
        for idx, fut in enumerate(as_completed(futures), 1):
            res = fut.result()
            results.append(res)
            st = res["status"]
            total_bytes += res.get("bytes", 0)
            if st == "downloaded":
                downloaded += 1
            elif st == "skipped":
                skipped += 1
            else:
                failed += 1
                print(f"[HATA] {res['url']} -> {res.get('error')}", file=sys.stderr)

            if idx % 25 == 0 or idx == len(urls):
                print(
                    f"Ilerleme: {idx}/{len(urls)} | Indirilen: {downloaded} | Atlanan: {skipped} | Hatali: {failed}",
                    flush=True,
                )

    results.sort(key=lambda r: r["path"])
    MANIFEST_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    mb = total_bytes / (1024 * 1024)
    print(f"\nTamamlandi! Toplam: {len(urls)}, Indirilen: {downloaded}, Atlanan: {skipped}, Hatali: {failed}, Boyut: {mb:.2f} MB")
    print(f"Klasor: {OUT_DIR}")
    print(f"Manifest: {MANIFEST_PATH}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
