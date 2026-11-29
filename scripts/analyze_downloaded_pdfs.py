# -*- coding: utf-8 -*-
"""
Adım 2: Yereldeki tüm indirilen PDF'lerin (downloads/tyf_sonuclar + downloads/tyf_il_sonuclar)
metin/resim/format envanterini çıkarır ve downloads/pdf_inventory.json dosyasına yazar.
"""

import json
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List

import fitz  # PyMuPDF

BASE_DIR = Path(__file__).resolve().parent.parent
DOWNLOADS_DIR = BASE_DIR / "downloads"
OUT_JSON = DOWNLOADS_DIR / "pdf_inventory.json"


def _guess_doc_type(filename: str, sample_text: str) -> str:
    fn = filename.lower()
    txt = sample_text[:2500].lower()
    if any(k in fn for k in ("reglaman", "talimat", "statu", "statü", "baraj")):
        return "reglaman_baraj"
    if any(k in fn for k in ("start", "baslangic", "başlangıç", "seri")):
        return "start_list"
    if any(k in fn for k in ("program", "takvim")):
        return "program"
    if any(k in txt for k in ("start list", "başlangıç listesi", "startlist")):
        return "start_list"
    if any(k in fn for k in ("sonuc", "sonuç", "result", "toplu", "tum-", "tüm-")) or any(
        k in txt for k in ("sonuç", "sonuc", "result", "sıra", "derece", "puan")
    ):
        return "result_list"
    return "other"


def _guess_format_family(producer: str, creator: str, sample_text: str) -> str:
    meta = f"{producer} {creator}".lower()
    txt = sample_text[:3000].lower()
    if "splash" in meta or "splash meet manager" in txt:
        return "splash_meet_manager"
    if "okul" in txt and ("sporlar" in txt or "meb" in txt or "gençlik ve spor" in txt):
        return "okul_sporlari"
    if "excel" in meta or "calc" in meta:
        return "excel_export"
    if "word" in meta or "writer" in meta:
        return "word_export"
    if "hy-tek" in meta or "hy-tek" in txt or "meet manager" in txt:
        return "hytek_meet_manager"
    return "other_text"


def inspect_pdf(pdf_path_str: str) -> Dict:
    p = Path(pdf_path_str)
    rel = str(p.relative_to(BASE_DIR)).replace("\\", "/")
    source = "genel" if "tyf_sonuclar" in rel else "il"
    il = rel.split("/")[2] if source == "il" and len(rel.split("/")) > 2 else "genel"

    try:
        doc = fitz.open(p)
    except Exception as exc:
        return {
            "path": rel,
            "source": source,
            "il": il,
            "size_bytes": p.stat().st_size,
            "kind": "corrupt",
            "error": str(exc),
        }

    try:
        page_count = len(doc)
        if page_count == 0:
            return {
                "path": rel,
                "source": source,
                "il": il,
                "size_bytes": p.stat().st_size,
                "kind": "empty",
                "pages": 0,
            }

        meta = doc.metadata or {}
        producer = (meta.get("producer") or "").strip()
        creator = (meta.get("creator") or "").strip()

        total_chars = 0
        total_images = 0
        sample_chunks: List[str] = []
        # Tüm sayfaları hızlıca tara (text uzunluğu)
        for idx, page in enumerate(doc):
            txt = page.get_text("text") or ""
            total_chars += len(txt.strip())
            if idx < 2:
                sample_chunks.append(txt)
                total_images += len(page.get_images(full=False))

        avg_chars = total_chars / max(page_count, 1)
        sample_text = "\n".join(sample_chunks)

        if total_chars < 80 or (avg_chars < 45 and total_images > 0):
            kind = "scanned_image"
            format_family = "scanned_image"
        else:
            kind = "text_based"
            format_family = _guess_format_family(producer, creator, sample_text)

        doc_type = _guess_doc_type(p.name, sample_text)

        return {
            "path": rel,
            "source": source,
            "il": il,
            "size_bytes": p.stat().st_size,
            "pages": page_count,
            "total_chars": total_chars,
            "avg_chars_per_page": round(avg_chars, 1),
            "sample_images": total_images,
            "producer": producer[:120],
            "creator": creator[:120],
            "kind": kind,
            "doc_type": doc_type,
            "format_family": format_family,
        }
    finally:
        doc.close()


def main() -> int:
    pdf_files = sorted(
        str(p)
        for sub in ("tyf_sonuclar", "tyf_il_sonuclar")
        if (DOWNLOADS_DIR / sub).exists()
        for p in (DOWNLOADS_DIR / sub).rglob("*.pdf")
    )
    print(f"Taranacak toplam PDF: {len(pdf_files)}")

    records: List[Dict] = []
    with ProcessPoolExecutor() as pool:
        futs = [pool.submit(inspect_pdf, pf) for pf in pdf_files]
        for idx, fut in enumerate(as_completed(futs), 1):
            records.append(fut.result())
            if idx % 200 == 0 or idx == len(pdf_files):
                print(f"Ilerleme: {idx}/{len(pdf_files)}", flush=True)

    records.sort(key=lambda r: r["path"])
    OUT_JSON.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    kinds = Counter(r["kind"] for r in records)
    doc_types = Counter(r.get("doc_type", "unknown") for r in records)
    formats = Counter(r.get("format_family", "unknown") for r in records if r["kind"] == "text_based")
    text_results = [r for r in records if r["kind"] == "text_based" and r.get("doc_type") == "result_list"]

    print("\n=== PDF ENVANTER OZETI ===")
    print("Tur dagilimi:", dict(kinds))
    print("Belge tipi dagilimi:", dict(doc_types))
    print("Metin tabanli format aileleri:", dict(formats))
    print(f"Metin tabanli + Sonuc Listesi (hedef Faz 1): {len(text_results)} PDF ({sum(r['pages'] for r in text_results)} sayfa)")
    print(f"Rapor: {OUT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
