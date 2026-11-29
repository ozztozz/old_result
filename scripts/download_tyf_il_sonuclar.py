# -*- coding: utf-8 -*-
"""
TYF 81 İl Temsilciliği Sonuç PDF İndirici
1. https://www.tyf.gov.tr/il-temsilcilikleri/ sayfasından tüm il linklerini alır.
2. Her il için <il_url>dosyalar/sonuclar.html sayfasını tarayıp benzersiz PDF linklerini çıkarır.
3. PDF'leri yerel `downloads/tyf_il_sonuclar/<il>/<YYYY-MM>/<dosya>.pdf` altına indirir.
   Var olan (boyutu > 0) dosyaları atlar; tekrar çalıştırılabilir (idempotent).
"""

import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Tuple

PROVINCES_INDEX_URL = "https://www.tyf.gov.tr/il-temsilcilikleri/"
BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = BASE_DIR / "downloads" / "tyf_il_sonuclar"
MANIFEST_PATH = OUT_DIR / "manifest.json"

SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def fetch_province_urls() -> List[Tuple[str, str]]:
    req = urllib.request.Request(PROVINCES_INDEX_URL, headers=HEADERS)
    with urllib.request.urlopen(req, context=SSL_CTX, timeout=30) as resp:
        html = resp.read().decode("utf-8", errors="replace")

    links = sorted(set(re.findall(r'href=["\']([^"\']*il-temsilciligi/?)["\']', html, re.I)))
    provinces: List[Tuple[str, str]] = []
    seen = set()
    for link in links:
        full_url = urllib.parse.urljoin(PROVINCES_INDEX_URL, link.strip())
        if not full_url.endswith("/"):
            full_url += "/"
        slug = full_url.rstrip("/").split("/")[-1].replace("-il-temsilciligi", "")
        if slug and slug not in seen:
            seen.add(slug)
            provinces.append((slug, full_url))
    return provinces


def fetch_province_pdfs(slug: str, base_url: str) -> Dict:
    sonuclar_url = urllib.parse.urljoin(base_url, "dosyalar/sonuclar.html")
    try:
        req = urllib.request.Request(sonuclar_url, headers=HEADERS)
        with urllib.request.urlopen(req, context=SSL_CTX, timeout=30) as resp:
            html = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return {"il": slug, "sonuclar_url": sonuclar_url, "status": f"http_{exc.code}", "pdfs": []}
    except Exception as exc:
        return {"il": slug, "sonuclar_url": sonuclar_url, "status": f"error: {exc}", "pdfs": []}

    raw_links = re.findall(r'href=["\']([^"\']+\.pdf(?:\?[^"\']*)?)["\']', html, re.I)
    seen = set()
    unique_urls: List[str] = []
    for link in raw_links:
        full_url = urllib.parse.urljoin(sonuclar_url, link.strip())
        if full_url not in seen:
            seen.add(full_url)
            unique_urls.append(full_url)

    return {"il": slug, "sonuclar_url": sonuclar_url, "status": "ok", "pdfs": unique_urls}


def target_path_for(il_slug: str, url: str) -> Path:
    parsed = urllib.parse.urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    filename = urllib.parse.unquote(parts[-1]) if parts else "document.pdf"
    ym = "other"
    m = re.search(r"/upload/\d+/(\d{4}-\d{2})/", parsed.path)
    if m:
        ym = m.group(1)
    safe_name = re.sub(r'[<>:"/\\|?*]', "_", filename)
    return OUT_DIR / il_slug / ym / safe_name


def download_one(il_slug: str, url: str, retries: int = 3) -> Dict:
    dest = target_path_for(il_slug, url)
    dest.parent.mkdir(parents=True, exist_ok=True)

    if dest.exists() and dest.stat().st_size > 0:
        return {
            "il": il_slug,
            "url": url,
            "path": str(dest.relative_to(BASE_DIR)).replace("\\", "/"),
            "status": "skipped",
            "bytes": dest.stat().st_size,
        }

    last_err = None
    for attempt in range(1, retries + 1):
        try:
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
                "il": il_slug,
                "url": url,
                "path": str(dest.relative_to(BASE_DIR)).replace("\\", "/"),
                "status": "downloaded",
                "bytes": len(data),
            }
        except Exception as exc:
            last_err = str(exc)
            time.sleep(1.0 * attempt)

    return {
        "il": il_slug,
        "url": url,
        "path": str(dest.relative_to(BASE_DIR)).replace("\\", "/"),
        "status": "failed",
        "error": last_err,
        "bytes": 0,
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Il listesi aliniyor: {PROVINCES_INDEX_URL}")
    provinces = fetch_province_urls()
    print(f"Bulunan il sayisi: {len(provinces)}")

    province_summaries: List[Dict] = []
    all_tasks: List[Tuple[str, str]] = []

    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = {pool.submit(fetch_province_pdfs, slug, url): slug for slug, url in provinces}
        for fut in as_completed(futs):
            info = fut.result()
            province_summaries.append({
                "il": info["il"],
                "sonuclar_url": info["sonuclar_url"],
                "status": info["status"],
                "pdf_count": len(info["pdfs"]),
            })
            for pdf_url in info["pdfs"]:
                all_tasks.append((info["il"], pdf_url))

    province_summaries.sort(key=lambda x: x["il"])
    active_provinces = [p for p in province_summaries if p["pdf_count"] > 0]
    print(f"PDF iceren il sayisi: {len(active_provinces)}/{len(provinces)} | Toplam PDF gorevi: {len(all_tasks)}", flush=True)

    results: List[Dict] = []
    downloaded = 0
    skipped = 0
    failed = 0
    total_bytes = 0

    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = {pool.submit(download_one, il, u): (il, u) for il, u in all_tasks}
        for idx, fut in enumerate(as_completed(futs), 1):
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
                print(f"[HATA] ({res['il']}) {res['url']} -> {res.get('error')}", file=sys.stderr)

            if idx % 100 == 0 or idx == len(all_tasks):
                print(
                    f"Ilerleme: {idx}/{len(all_tasks)} | Indirilen: {downloaded} | Atlanan: {skipped} | Hatali: {failed}",
                    flush=True,
                )

    results.sort(key=lambda r: r["path"])
    manifest = {
        "provinces": province_summaries,
        "files": results,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    mb = total_bytes / (1024 * 1024)
    print(
        f"\nTamamlandi! Il: {len(active_provinces)}/{len(provinces)}, Toplam PDF: {len(all_tasks)}, "
        f"Indirilen: {downloaded}, Atlanan: {skipped}, Hatali: {failed}, Boyut: {mb:.2f} MB"
    )
    print(f"Klasor: {OUT_DIR}")
    print(f"Manifest: {MANIFEST_PATH}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
