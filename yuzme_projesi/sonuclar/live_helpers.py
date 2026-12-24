# -*- coding: utf-8 -*-
"""
live_helpers.py
===============
Yerel canlı motor (local_live_engine.py), görünümler ve testler tarafından kullanılan
yapay-zekasız HTTP indirme, tarih/URL ayrıştırma, kulüp çözümleme ve maskeli birleştirme yardımcıları.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from django.db import close_old_connections, connection

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

from sonuclar.models import Event, Kulup, Sporcu, YarisSonucu, is_school_team
from sonuclar.sqlite_tr import safe_club_stem, tr_fold
from sonuclar.athlete_matcher import (
    clean_athlete_name_tags,
    clean_club_name_tags,
    normalize_gender,
    GENDER_VARIANTS,
    masked_matches_real,
)

logger = logging.getLogger("live_helpers")
_HTTP_SESSION: Optional[requests.Session] = None


def get_http_session() -> requests.Session:
    global _HTTP_SESSION
    if _HTTP_SESSION is None:
        session = requests.Session()
        session.verify = False
        session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
            ),
            "Connection": "keep-alive"
        })
        adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20, max_retries=1)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _HTTP_SESSION = session
    return _HTTP_SESSION


def download_bytes(url: str) -> bytes:
    resp = get_http_session().get(url, timeout=30)
    resp.raise_for_status()
    return resp.content


def download_file_with_meta(url: str) -> Tuple[bytes, Dict[str, Any]]:
    """Dosyayı indirir ve ETag, Last-Modified meta verilerini çıkarır."""
    resp = get_http_session().get(url, timeout=30)
    resp.raise_for_status()
    content = resp.content
    etag = (resp.headers.get("ETag") or "").strip('"')
    last_modified = resp.headers.get("Last-Modified") or ""
    meta = {
        "etag": etag,
        "last_modified": last_modified,
        "dosya_boyutu": len(content),
    }
    return content, meta


def get_remote_file_header(url: str) -> Tuple[str, Dict[str, str]]:
    """Tek bir URL için HTTP HEAD isteği atarak ETag ve Last-Modified bilgisini döner."""
    try:
        resp = get_http_session().head(url, timeout=8, allow_redirects=True)
        if resp.status_code == 200:
            return url, {
                "etag": (resp.headers.get("ETag") or "").strip('"'),
                "last_modified": resp.headers.get("Last-Modified") or "",
                "dosya_boyutu": int(resp.headers.get("Content-Length") or 0)
            }
    except Exception:
        pass
    return url, {"etag": "", "last_modified": "", "dosya_boyutu": 0}


def clean_pdf_filename(url_or_name: str) -> str:
    """URL veya dosya adındaki '?v=...' gibi parametreleri temizleyip dosya adını döner."""
    if not url_or_name:
        return ""
    base = os.path.basename(str(url_or_name).split("?")[0].split("#")[0])
    return base.strip()


def fetch_remote_headers_map(urls: List[str]) -> Dict[str, Dict[str, Any]]:
    """Tüm PDF URL'lerinin ETag ve Last-Modified başlıklarını paralel HTTP HEAD ile çeker (~0.2 sn)."""
    if not urls:
        return {}
    headers_map = {}
    with ThreadPoolExecutor(max_workers=10) as executor:
        for u, h in executor.map(get_remote_file_header, urls):
            fname = clean_pdf_filename(u)
            headers_map[fname] = h
    return headers_map


def parse_tr_date_range(d_str: str) -> Tuple[str, str]:
    """Türkçe tarih aralığını ISO formatına dönüştürür (Örn: '30.10. - 1.11.2026' -> '2026-10-30', '2026-11-01')."""
    if not d_str:
        return '', ''
    d_clean = re.sub(r'\s+', ' ', d_str.strip())
    m_diff = re.search(r'(\d{1,2})\.(\d{1,2})\.?(?:\d{4})?\s*-\s*(\d{1,2})\.(\d{1,2})\.(\d{4})', d_clean)
    if m_diff:
        d1, m1, d2, m2, y = m_diff.groups()
        return f'{y}-{int(m1):02d}-{int(d1):02d}', f'{y}-{int(m2):02d}-{int(d2):02d}'

    m_same = re.search(r'(\d{1,2})\.?\s*-\s*(\d{1,2})\.(\d{1,2})\.(\d{4})', d_clean)
    if m_same:
        d1, d2, m, y = m_same.groups()
        return f'{y}-{int(m):02d}-{int(d1):02d}', f'{y}-{int(m):02d}-{int(d2):02d}'

    m_single = re.search(r'(\d{1,2})\.(\d{1,2})\.(\d{4})', d_clean)
    if m_single:
        d, m, y = m_single.groups()
        iso = f'{y}-{int(m):02d}-{int(d):02d}'
        return iso, iso
    return '', ''


def fetch_meet_pdf_urls(event_url: str, mode: str = "all") -> Tuple[str, str, str, str, str, List[str]]:
    """TYF Canlı sonuç web sayfasından başlık, şehir, tarih ve PDF URL'lerini çeker."""
    if not event_url:
        return "", "", "", "", "", []

    target_url = event_url.strip()
    if not target_url.endswith("/") and not os.path.splitext(target_url.split("?")[0])[1]:
        target_url += "/"

    resp = get_http_session().get(target_url, timeout=30)
    resp.raise_for_status()

    base_url = resp.url if resp.url else target_url
    if not base_url.endswith("/") and not os.path.splitext(base_url.split("?")[0])[1]:
        base_url += "/"

    html = resp.content.decode("utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    meet_title = soup.title.string.replace("- SPLASH Meet Manager 11", "").strip() if soup.title and soup.title.string else ""
    if any(ch in meet_title for ch in ("Ã", "Ä", "Å", "â")):
        try:
            meet_title = meet_title.encode("latin1").decode("utf-8")
        except Exception:
            pass

    plain_text = soup.get_text("\n")
    city = ""
    date_str = ""
    start_date = ""
    end_date = ""

    m_pipe = re.search(
        r'^([A-ZÇĞİÖŞÜa-zçğıöşü\s]{2,30})\s*\|\s*(\d{1,2}\.\d{1,2}\.\d{4}(?:\s*-\s*\d{1,2}\.\d{1,2}\.\d{4})?)\s*\|',
        plain_text,
        re.MULTILINE,
    )
    if m_pipe:
        city = re.sub(r'\s+', ' ', m_pipe.group(1)).strip()
        date_str = re.sub(r'\s+', ' ', m_pipe.group(2)).strip()
        start_date, end_date = parse_tr_date_range(date_str)

    if not city:
        m_city = re.search(r'([A-ZÇĞİÖŞÜa-zçğıöşü\s]{3,30})\s*\((?:TUR|TR)\)', plain_text)
        if m_city:
            city = re.sub(r'\s+', ' ', m_city.group(1)).strip()

    # Başlıktan şehir çıkarma (Örn: "ANKARA- OKUL SPORLARI...")
    if not city and meet_title:
        m_tcity = re.match(r'^([A-ZÇĞİÖŞÜa-zçğıöşü]+)\s*[\-\:]', meet_title)
        if m_tcity:
            c_cand = m_tcity.group(1).upper()
            if len(c_cand) >= 3:
                city = c_cand

    if not date_str:
        m_date = re.search(r'(\d{1,2}\.?\s*(?:-\s*\d{1,2}\.)?\s*\d{1,2}\.\d{4})', plain_text)
        if m_date:
            date_str = re.sub(r'\s+', ' ', m_date.group(1)).strip()
            start_date, end_date = parse_tr_date_range(date_str)

    if not city:
        m_u = re.search(r'canli\.tyf\.gov\.tr/([a-zA-ZçğıöşüÇĞİÖŞÜ]+)/', base_url)
        if m_u:
            c_raw = m_u.group(1).lower()
            if c_raw not in ("live", "canli", "cs", "results"):
                city = c_raw.replace('i', 'İ').replace('ı', 'I').upper()

    m_lower = (mode or "").lower()
    is_sonuc = m_lower in ("sonuc_listesi", "result_list", "sonuc", "results")
    is_start = m_lower in ("start_listesi", "start_list", "start")

    seen = set()
    pdf_urls = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        h_clean = href.split("?")[0].split("#")[0].lower()

        matches = False
        if is_sonuc:
            matches = ("resultlist" in h_clean or "result_list" in h_clean or "sonuc" in h_clean)
        elif is_start:
            matches = ("startlist" in h_clean or "start_list" in h_clean or "start" in h_clean)
        else:  # all / hepsi
            matches = ("startlist" in h_clean or "start_list" in h_clean or "resultlist" in h_clean or "result_list" in h_clean or "sonuc" in h_clean or "start" in h_clean)

        if matches and h_clean.endswith(".pdf"):
            full_url = urljoin(base_url, href)
            fname = clean_pdf_filename(full_url)
            if fname not in seen:
                seen.add(fname)
                pdf_urls.append(full_url)

    return meet_title, city, date_str, start_date, end_date, pdf_urls


def detect_pdf_type(pdf_url: str, pdf_bytes: bytes = b"") -> str:
    """PDF URL'sine ve içeriğine göre Start Listesi mi Sonuç Listesi mi olduğunu saptar."""
    u = pdf_url.lower()
    if "resultlist" in u or "result_list" in u or "sonuc" in u:
        return "sonuc_listesi"
    if "startlist" in u or "start_list" in u or "start" in u:
        return "start_listesi"
    if pdf_bytes and fitz is not None:
        try:
            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            if len(doc) > 0:
                txt = doc[0].get_text().lower()
                if "start list" in txt or "start listesi" in txt:
                    return "start_listesi"
                if "sonuç" in txt or "results" in txt:
                    return "sonuc_listesi"
            doc.close()
        except Exception:
            pass
    return "start_listesi"



def get_current_tr_time() -> datetime:
    """Türkiye Zaman Dilimindeki (UTC+3) güncel zamanı döner."""
    return datetime.now(TR_TIMEZONE)


def is_within_working_hours(start_hour: int = 8, end_hour: int = 19) -> bool:
    """08:00 - 18:59 arası True, 19:00 ve sonrası False döner."""
    now = get_current_tr_time()
    return start_hour <= now.hour < end_hour


def evaluate_single_meet(meet: Dict[str, Any], today: Optional[date] = None) -> Tuple[bool, str]:
    """
    Tek bir yarış için parser'ın çalışması gerekip gerekmediğini kararlaştırır.
    Dönüş: (should_run: bool, reason: str)
    """
    if today is None:
        today = datetime.now(TR_TIMEZONE).date()

    meet_id = meet.get("id")
    title = meet.get("musabaka_adi") or meet.get("canli_url") or f"Yarış #{meet_id}"
    durum = (meet.get("durum") or "BEKLIYOR").upper()
    toplam_start = int(meet.get("toplam_start_listesi") or 0)
    islenen_start = int(meet.get("islenen_start_listesi") or 0)
    toplam_sonuc = int(meet.get("toplam_sonuc_listesi") or 0)
    islenen_sonuc = int(meet.get("islenen_sonuc_listesi") or 0)

    gercekten_tamam = (
        durum == "TAMAMLANDI"
        and toplam_sonuc > 0
        and islenen_sonuc >= toplam_sonuc
        and (toplam_start == 0 or islenen_sonuc >= toplam_start)
    )
    if gercekten_tamam:
        return False, f"[{title}] Müsabaka tüm sonuç listeleri ({islenen_sonuc}/{toplam_sonuc}) ile tamamlandı."

    startlist_tamam = (toplam_start > 0 and islenen_start >= toplam_start)
    if not startlist_tamam:
        kalan = max(0, toplam_start - islenen_start) if toplam_start > 0 else 'Bilinmiyor'
        return True, f'[{title}] Start listeleri eksik ({islenen_start}/{toplam_start}, Kalan: {kalan}). Parser çalışmalı.'

    if toplam_sonuc > 0 and islenen_sonuc < toplam_sonuc:
        return True, f'[{title}] Yeni yayınlanan sonuç listeleri mevcut ({islenen_sonuc}/{toplam_sonuc}).'

    start_iso = meet.get('baslangic_tarihi')
    end_iso = meet.get('bitis_tarihi') or start_iso

    if start_iso and end_iso:
        today_str = today.isoformat()
        if today_str < str(start_iso):
            return False, f"[{title}] Start listeleri hazır. Yarış {start_iso} tarihinde başlayacak."
        elif str(start_iso) <= today_str <= str(end_iso):
            return True, f"[{title}] BUGÜN YARIŞ GÜNÜ ({start_iso} - {end_iso})! Canlı sonuç takibi aktif."
        else:
            if durum != "TAMAMLANDI" or (toplam_sonuc > 0 and islenen_sonuc < toplam_sonuc):
                return True, f"[{title}] Yarış tarihi bitti fakat eksik sonuç listeleri var."
            return False, f"[{title}] Yarış geçmiş tarihte bitti ({end_iso})."

    return True, f"[{title}] Tarih bilgisi henüz yok, güvenli modda start/sonuç kontrolü yapılıyor."



def is_school_meet(meet_name: str) -> bool:
    if not meet_name:
        return False
    nm = tr_fold(meet_name)
    tokens = ["okul", "okullar", "meb", "okul spor", "kucukler il", "yildizlar il", "gencler il"]
    return any(t in nm for t in tokens)


def _time_to_seconds(time_str: Optional[str]) -> Optional[float]:
    if not time_str:
        return None
    s = str(time_str).strip()
    try:
        if ":" in s:
            p = s.split(":")
            return round(int(p[0]) * 60 + float(p[1]), 2)
        return round(float(s), 2)
    except Exception:
        return None


def clean_and_expand_club_name(name: str) -> str:
    if not name:
        return ""
    from .sqlite_tr import format_club_display_name

    name = clean_club_name_tags(name)
    name = re.sub(r"\s+", " ", name.strip())
    if not name or "*" in name:
        return name

    tr_w = r"[A-Za-zÇĞİÖŞÜçğıöşü]"
    tr_wb = r"[A-Za-zÇĞİÖŞÜçğıöşü.]"

    expansions = [
        # Bilinen uzun->kısa kulüp eşanlamlıları
        (r"(?i)\bFe[vy]ziye\s+Mektepleri(?:\s*\(FMV\))?\s+Vakf[ıiİI]\s+[Iİıi][şsŞS][ıiİI]k\s+(?:Okullar[ıiİI]\s+)?(?:Spor\s+Kul[üuÜU]b[üuÜU]|S\.?\s*K\.?)\b", "Fmv Işık Spor Kulübü"),

        # İl / ilçe kısaltmaları (kulüp adı içi)
        (rf"(?<!{tr_w})Esk\.\s*", "Eskişehir "),
        (rf"(?<!{tr_w})[ÇC]\.Kale(?=\s|$|[-,/)])", "Çanakkale"),
        (rf"(?<!{tr_w})K\.Mara[şs](?=\s|$|[-,/)])", "Kahramanmaraş"),
        (rf"(?<!{tr_w})D\.Bak[ıi]r(?=\s|$|[-,/)])", "Diyarbakır"),
        (rf"(?<!{tr_w})T\.Da[ğg](?=\s|$|[-,/)])", "Tekirdağ"),
        (rf"(?<!{tr_w})Y\.Mahalle(?=\s|$|[-,/)])", "Yenimahalle"),

        # Büyükşehir / Belediye
        (rf"(?<!{tr_wb})B\.[ŞS]\.B\.?\s*", "Büyükşehir Belediyesi "),
        (rf"(?<!{tr_wb})B\.[ŞS]ehir(?=\s|$|[-,/)])", "Büyükşehir"),
        (rf"(?<!{tr_wb})B\.B\.?\s*", "Büyükşehir "),
        (r"\bBŞB\b\.?", "Büyükşehir Belediyesi"),
        (rf"(?<!{tr_w})Bld\.Spor(?=\s|$|[-,/)])", "Belediyespor"),
        (rf"(?<!{tr_w})(?:Bld|Beld|Bel)\.(?=\s|$|[-,/)])", "Belediyesi"),
        (rf"(?<!{tr_w})(?:Bld|Beld)(?=\s|$|[-,/)])", "Belediyesi"),

        # Yüzme İhtisas / İhtisas
        (rf"(?<!{tr_w})Y\.[İI]\.S\.K\.?\s*", "Yüzme İhtisas Spor Kulübü "),
        (rf"(?<!{tr_w})Y\.[İI]\.K\.?\s*", "Yüzme İhtisas Kulübü "),

        # Üniversite (Y.K. öncesinde ki Ünv.Y.K. ayrılsın)
        (rf"(?<!{tr_w})(?:[ÜU]niv|[ÜU]nv|[ÜU]ni|[ÜU]n)\.\s*", "Üniversitesi "),
        (rf"(?<!{tr_w})(?:[ÜU]niv|[ÜU]nv|[ÜU]ni)(?=\s|$|[-,/)])", "Üniversitesi"),

        # Yüzme Kulübü & Yüzme İhtisas
        (rf"(?<!{tr_wb})Y\.K\.?\s*", "Yüzme Kulübü "),
        (rf"(?<!{tr_w})(?:Y[İI]\.|Y\.[İI]\.)\s*", "Yüzme İhtisas "),
        (rf"(?<!{tr_w})(?:Y[İI]|Y\.[İI])(?=\s|$|[-,/)])", "Yüzme İhtisas"),
        (rf"(?<!{tr_w})Y\.[İI]h\.?\s*", "Yüzme İhtisas "),
        (rf"(?<!{tr_w})Y[üu]z\.\s*(?:[İI]ht|[İI]h)\.?\s*", "Yüzme İhtisas "),
        (rf"(?<!{tr_w})(?:[İI]ht|[İI]h)\.\s*", "İhtisas "),
        (rf"(?<!{tr_w})(?:[İI]ht|[İI]h)(?=\s|$|[-,/)])", "İhtisas"),

        # Gençlik / Vakfı / Eğitim / Hizmetleri / Geliştirme / Koleji / Spor / Unvanlar
        (rf"(?<!{tr_w})Gen[çc]\.\s*", "Gençlik "),
        (rf"(?<!{tr_w})Gen\.\s*", "Gençlik "),
        (rf"(?<!{tr_w})Vak\.\s*", "Vakfı "),
        (rf"(?<!{tr_w})E[ğg]t\.\s*", "Eğitim "),
        (rf"(?<!{tr_w})Hiz\.\s*", "Hizmetleri "),
        (rf"(?<!{tr_w})Gl[şs]\.\s*", "Geliştirme "),
        (rf"(?<!{tr_w})Kol\.\s*", "Koleji "),
        (rf"(?<!{tr_w})Sp\.?(?=\s|$|[-,/)])", "Spor"),
        (rf"(?<!{tr_w})[ŞS]ht\.\s*", "Şehit "),
        (rf"(?<!{tr_w})[ÖO][ğg]rt\.\s*", "Öğretmeni "),

        # GSK / G.H.S.K. / S.S.K. / Y.S.K. / Spor Kulübü / Kulübü
        (r"\bG\.?S\.?K\.?(?=\s|$|[-,/)])", "Gençlik Ve Spor Kulübü"),
        (rf"(?<!{tr_wb})G\.H\.S\.K\.?(?=\s|$|[-,/)])", "Gençlik Hizmetleri Spor Kulübü"),
        (rf"(?<!{tr_wb})(?:S\.S\.K\.?|S\.S\.Sk)(?=\s|$|[-,/)])", "Su Sporları Kulübü"),
        (rf"(?<!{tr_wb})Y\.S\.K\.?(?=\s|$|[-,/)])", "Yüzme Spor Kulübü"),
        (rf"(?<!{tr_wb})(?:S\.K\.|S\.\s+K\.|S\s+K\.?|Sk\.|S\.k\.?)\s*", "Spor Kulübü "),
        (rf"(?<!{tr_wb})(?:SK|S\.K)(?=\s|$|[-,/)])", "Spor Kulübü"),
        (rf"(?<!{tr_w})Klb\.?\s*", "Kulübü "),
        (rf"(?<!{tr_wb})K\.?(?=\s|$|[-,/)])", "Kulübü"),

        # Okul kısaltmaları
        (rf"(?<!{tr_w})(?:[ÖO]z\.O\.?|[ÖO]zel O\.?)(?=\s|$|[-,/)])", "Özel Okulu"),
        (rf"(?<!{tr_w})[ÖO]z\.\s*", "Özel "),
        (rf"(?<!{tr_wb})(?:M\.T\.A\.L\.?|MTAL|M\.T\.Anadolu Lisesi)(?=\s|$|[-,/)])", "Mesleki Ve Teknik Anadolu Lisesi"),
        (rf"(?<!{tr_wb})(?:A\.[İI]\.H\.L\.?|A[İI]HL)(?=\s|$|[-,/)])", "Anadolu İmam Hatip Lisesi"),
        (rf"(?<!{tr_w})And\.\s*Lis(?:esi|\.)\s*", "Anadolu Lisesi "),
        (rf"(?<!{tr_wb})(?:A\.L\.?|ANDL)(?=\s|$|[-,/)])", "Anadolu Lisesi"),
        (rf"(?<!{tr_w})And\.\s*", "Anadolu "),
        (rf"(?<!{tr_w})Lis\.(?=\s|$|[-,/)])", "Lisesi"),
        (rf"(?<!{tr_wb})(?:[İI]\.H\.O\.?|Iho)(?=\s|$|[-,/)])", "İmam Hatip Ortaokulu"),
        (rf"(?<!{tr_wb})[İI]HL(?=\s|$|[-,/)])", "İmam Hatip Lisesi"),
        (rf"(?<!{tr_wb})[İI]\.H\.O\.O\.?(?=\s|$|[-,/)])", "İmam Hatip Ortaokulu"),
        (rf"(?<!{tr_wb})[İI]\.[ÖO]\.O\.?(?=\s|$|[-,/)])", "İlköğretim Okulu"),
        (rf"(?<!{tr_wb})[İI]\.O\.?(?=\s|$|[-,/)])", "İlkokulu"),
        (rf"(?<!{tr_wb})(?:O\.Okulu|O\s*\.O\.?|OO)(?=\s|$|[-,/)])", "Ortaokulu"),
    ]
    for pat, rep in expansions:
        name = re.sub(pat, rep, name, flags=re.IGNORECASE)
    # 1.2.3.d: Çok harfli noktalı kısaltmalar (U.A.E -> UAE, K.K.T.C. -> KKTC, V.A.M.O.S. -> Vamos vb.)
    dotted_canonical = {
        "vamos": "Vamos",
        "uae": "UAE",
        "kktc": "KKTC",
        "iyik": "İYİK",
        "aysi": "AYSİ",
        "tedas": "TEDAŞ",
        "tsyd": "TSYD",
        "tdi": "TDİ",
        "itu": "İTÜ",
        "imkb": "İMKB",
        "ito": "İTO",
        "omu": "OMÜ",
        "gsim": "GSİM",
        "vkv": "VKV",
        "sev": "SEV",
        "eca": "ECA",
        "tobb": "TOBB",
        "ted": "TED",
        "issk": "İSSK",
        "meb": "MEB",
        "odtu": "ODTÜ",
        "dsi": "DSİ",
        "ibb": "İBB",
        "osb": "OSB",
        "btso": "BTSO",
    }

    name = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])G\.S\.(?=\s|$|[-,/)])", "Gençlik Spor", name, flags=re.IGNORECASE)
    name = re.sub(r"A\.I\.H\.Lisesi\b", "Anadolu İmam Hatip Lisesi", name, flags=re.IGNORECASE)
    name = re.sub(r"O\.O\.\(FERD\b\.?", "Ortaokulu", name, flags=re.IGNORECASE)

    from .sqlite_tr import tr_fold

    def _repl_dotted(m):
        raw = m.group(0)
        letters = re.sub(r"[.\s]+", "", raw)
        if len(letters) < 2:
            return raw
        key = tr_fold(letters)
        if key in dotted_canonical:
            rep = dotted_canonical[key]
        elif letters.isupper():
            rep = letters
        else:
            rep = format_club_display_name(letters)
        return rep + (" " if raw.endswith(".") else "")

    dotted_re = re.compile(
        r"(?<![A-Za-zÇĞİÖŞÜçğıöşü])(?:[A-Za-zÇĞİÖŞÜçğıöşü]\.\s*){2,}[A-Za-zÇĞİÖŞÜçğıöşü]?\.?(?![A-Za-zÇĞİÖŞÜçğıöşü])"
    )
    if dotted_re.search(name):
        name = dotted_re.sub(_repl_dotted, name)
        name = re.sub(r"([A-ZÇĞİÖŞÜ]{2,})\.([A-Za-zÇĞİÖŞÜçğıöşü])", r"\1 \2", name)

    name = re.sub(r"\bEğitim\s+Eğitim\b", "Eğitim", name, flags=re.IGNORECASE)
    name = re.sub(r"\s+([,)])", r"\1", name)
    return format_club_display_name(re.sub(r"\s+", " ", name.strip()))


_CITY_TAG_ABBR_MAP = {
    "ist": "İstanbul",
    "ank": "Ankara",
    "izm": "İzmir",
    "ant": "Antalya",
    "bur": "Bursa",
    "ada": "Adana",
    "esk": "Eskişehir",
    "koc": "Kocaeli",
    "sam": "Samsun",
    "mer": "Mersin",
    "kon": "Konya",
    "kay": "Kayseri",
    "gaz": "Gaziantep",
    "den": "Denizli",
    "edi": "Edirne",
    "tra": "Trabzon",
    "mug": "Muğla",
}

_CITY_TAG_FULL_SET = {
    "adana", "adiyaman", "afyonkarahisar", "afyon", "agri", "aksaray", "amasya", "ankara",
    "antalya", "ardahan", "artvin", "aydin", "balikesir", "bartin", "batman", "bayburt",
    "bilecik", "bingol", "bitlis", "bolu", "burdur", "bursa", "canakkale", "cankiri",
    "corum", "denizli", "diyarbakir", "duzce", "edirne", "elazig", "erzincan", "erzurum",
    "eskisehir", "gaziantep", "giresun", "gumushane", "hakkari", "hatay", "igdir",
    "isparta", "istanbul", "izmir", "kahramanmaras", "karabuk", "karaman", "kars",
    "kastamonu", "kayseri", "kirikkale", "kirklareli", "kirsehir", "kilis", "kocaeli",
    "konya", "kutahya", "malatya", "manisa", "mardin", "mersin", "mugla", "mus",
    "nevsehir", "nigde", "ordu", "osmaniye", "rize", "sakarya", "samsun", "siirt",
    "sinop", "sivas", "sanliurfa", "sirnak", "tekirdag", "tokat", "trabzon", "tunceli",
    "usak", "van", "yalova", "yozgat", "zonguldak", "izmit", "kibris", "kktc",
}

_GENERIC_MULTI_CITY_STEMS = {
    "yuzme", "yuzme ihtisas", "genclik", "genclik merkezi", "buyuksehir belediye",
    "buyuksehir belediyespor", "belediye", "belediyespor", "yurdum", "dsi",
    "yildizlar", "olimpik", "olimpik yuzme", "olimpik kulaclar", "elit",
    "akademi", "rota", "atlantis", "aslan", "kumsal", "mavi kulvar",
    "su sporlari", "maraton", "performans", "spor", "universitesi",
    "gsim", "gsgm", "sahin", "lotus", "akdeniz", "kurtulus", "imer", "gazi",
    "kale", "saglik", "turkuaz", "bolge", "boss",
}


def _extract_city_tag_for_lookup(name: str) -> Optional[Tuple[str, str]]:
    """
    Kulüp başındaki/sonundaki açık il kısaltması veya ayraçlı il etiketini
    yalnızca mevcut ana kulüp eşleştirmesi için ayırır: (kalan_ad, il_adi).
    """
    from .sqlite_tr import normalize_il_adi, tr_fold

    s = (name or "").strip()
    if not s or "*" in s:
        return None
    nf = tr_fold(s)
    if any(w in nf for w in ("gsim", "g.s.i.m", "gsgm", "dsi", "karmasi", "tohm", "thom", "ferdi")):
        return None

    # 1. Başta kısaltma ("İst. Enka") veya ayraçlı il ("İstanbul - Enka")
    m = re.match(r"^([A-Za-zÇĞİÖŞÜçğıöşü]{2,15}\.?)\s*(?:[-/,]|\s)\s*(.+)$", s)
    if m:
        first_raw, rest = m.group(1), m.group(2).strip()
        fc = tr_fold(first_raw.rstrip("."))
        is_abbr = first_raw.endswith(".") and fc in _CITY_TAG_ABBR_MAP
        is_sep = bool(re.match(r"^[A-Za-zÇĞİÖŞÜçğıöşü]{2,15}\.?\s*[-/,]", s))
        if (is_abbr or is_sep) and (fc in _CITY_TAG_ABBR_MAP or fc in _CITY_TAG_FULL_SET) and len(rest) >= 3:
            city = _CITY_TAG_ABBR_MAP.get(fc) or normalize_il_adi(first_raw.rstrip("."))
            return rest, city

    # 2. Sonda ayraçlı il/kısaltma ("Enka Spor - İstanbul", "Slam - İzmir")
    m = re.match(r"^(.+?)\s*[-/,]\s*([A-Za-zÇĞİÖŞÜçğıöşü]{2,15}\.?)$", s)
    if m:
        rest, last_raw = m.group(1).strip(), m.group(2)
        lc = tr_fold(last_raw.rstrip("."))
        if (lc in _CITY_TAG_ABBR_MAP or lc in _CITY_TAG_FULL_SET) and len(rest) >= 3:
            city = _CITY_TAG_ABBR_MAP.get(lc) or normalize_il_adi(last_raw.rstrip("."))
            return rest, city

    # 3. Sonda boşluk/nokta ile ayrılmış kısaltma/il ("FMV Işık Spor Kulübü İst.")
    m = re.match(r"^(.+?)\s+([A-Za-zÇĞİÖŞÜçğıöşü]{2,15}\.?)$", s)
    if m:
        rest, last_raw = m.group(1).strip(), m.group(2)
        lc = tr_fold(last_raw.rstrip("."))
        if last_raw.endswith(".") and lc in _CITY_TAG_ABBR_MAP and len(rest) >= 3:
            return rest, _CITY_TAG_ABBR_MAP[lc]

    return None


def _masked_token_overlap(mask_a: str, mask_b: str) -> int:
    """İki maskeli isim deseninin aynı uzunluk/token yapısında uyumlu olup olmadığını kontrol eder.
    Uyumluysa ortak görünür harf sayısını, çelişki varsa 0 döner."""
    from sonuclar.athlete_matcher import normalize_tr
    ta = [normalize_tr(t, keep_asterisks=True) for t in mask_a.split() if t]
    tb = [normalize_tr(t, keep_asterisks=True) for t in mask_b.split() if t]
    if not ta or len(ta) != len(tb):
        return 0
    common = 0
    for wa, wb in zip(ta, tb):
        if len(wa) != len(wb):
            return 0
        for ca, cb in zip(wa, wb):
            if ca != "*" and cb != "*":
                if ca != cb:
                    return 0
                common += 1
    return common


def _is_year_compat(y1, y2) -> bool:
    if y1 is None or y2 is None:
        return True
    try:
        return abs(int(y1) - int(y2)) <= 1
    except (ValueError, TypeError):
        return True


def _is_gender_compat(g1, g2) -> bool:
    n1 = normalize_gender(g1)
    n2 = normalize_gender(g2)
    if n1 and n2:
        return n1 == n2
    return True


def _is_strict_provincial_meet(musabaka_adi: str) -> bool:
    if not musabaka_adi or is_national_meet(musabaka_adi):
        return False
    low = musabaka_adi.replace("İ", "i").replace("I", "ı").lower()
    return any(k in low for k in ("il birincil", "il içi", "il ici", "okul sporlar"))


def _merge_masked_athlete_into(masked_sp, real_sp, touched_athlete_ids: set):
    """Maskeli sporcuyu transaction.atomic() icinde cakisma guvenli sekilde gercek sporcuya aktarir."""
    if not masked_sp or not real_sp or masked_sp.id == real_sp.id:
        return
    from django.db import transaction
    from sonuclar.models import SporcuKulupTarihce

    with transaction.atomic():
        for m_ys in YarisSonucu.objects.filter(sporcu=masked_sp):
            dup_qs = YarisSonucu.objects.filter(
                event_id=m_ys.event_id,
                sporcu=real_sp,
                mesafe=m_ys.mesafe,
                stil=m_ys.stil,
            )
            if m_ys.yaris_no:
                dup_qs = dup_qs.filter(yaris_no=m_ys.yaris_no)
            if m_ys.tur:
                dup_qs = dup_qs.filter(tur=m_ys.tur)
            if dup_qs.exists():
                m_ys.delete()
            else:
                m_ys.sporcu = real_sp
                m_ys.save(update_fields=["sporcu"])

        existing_club_ids = set(
            SporcuKulupTarihce.objects.filter(sporcu=real_sp).values_list("kulup_id", flat=True)
        )
        for tr in SporcuKulupTarihce.objects.filter(sporcu=masked_sp):
            if tr.kulup_id in existing_club_ids:
                tr.delete()
            else:
                tr.sporcu = real_sp
                tr.save(update_fields=["sporcu"])
                existing_club_ids.add(tr.kulup_id)

        upd_fields = []
        if real_sp.dogum_yili is None and masked_sp.dogum_yili is not None:
            real_sp.dogum_yili = masked_sp.dogum_yili
            upd_fields.append("dogum_yili")
        if not real_sp.cinsiyet and masked_sp.cinsiyet:
            real_sp.cinsiyet = normalize_gender(masked_sp.cinsiyet) or masked_sp.cinsiyet
            upd_fields.append("cinsiyet")
        if real_sp.birincil_kulup_id is None and masked_sp.birincil_kulup_id is not None:
            real_sp.birincil_kulup_id = masked_sp.birincil_kulup_id
            upd_fields.append("birincil_kulup")
        if upd_fields:
            real_sp.save(update_fields=upd_fields)

        masked_sp.delete()
        touched_athlete_ids.add(real_sp.id)


def _mask_pair_compatible(m1: str, m2: str) -> bool:
    """Iki maskeli isim deseninin ayni uzunluk/token yapisinda karakter bazli uyumlu olup olmadigini denetler."""
    tr_map = str.maketrans("çğıöşüÇĞİÖŞÜıİ", "cgiosucgiosuii")
    def _toks(s: str):
        t = (s or "").translate(tr_map).lower()
        t = re.sub(r"[^a-z0-9*\s]", " ", t)
        return [w for w in t.split() if w]

    t1, t2 = _toks(m1), _toks(m2)
    if len(t1) != len(t2) or len(t1) < 2:
        return False
    visible_match = 0
    for a, b in zip(t1, t2):
        if len(a) != len(b):
            return False
        for ca, cb in zip(a, b):
            if ca != "*" and cb != "*":
                if ca != cb:
                    return False
                visible_match += 1
    return visible_match >= 2


def _is_masked_or_invalid_club(name: str) -> bool:
    """KVKK maskeli ('*' içeren) veya harf bütünlüğü bozuk ('t *', 's y', '*') kulüp metinlerini tespit eder."""
    s = (name or "").strip()
    if not s:
        return True
    if "*" in s:
        return True
    letters = re.findall(r"[A-Za-zÇĞİÖŞÜçğıöşü]", s)
    if len(letters) < 2:
        return True
    tokens = s.split()
    if all(len(t) == 1 for t in tokens):
        return True
    # FINA/TYF diskalifiye kural açıklamaları ('SW 4.4 - ...', 'SW 6.2 - ...') kulüp adı olamaz
    sl = s.lower()
    if re.match(r"^sw\s*\d", sl) or any(
        kw in sl
        for kw in (
            "çıkış sinyal",
            "hareketsizliğini",
            "dönüş hariç",
            "pozisyonunu boz",
            "diskalifiye",
            "erken çıkış",
            "hatalı dönüş",
        )
    ):
        return True
    return False


def is_national_meet(meet_name: str) -> bool:
    """Türkiye geneli / çok illi müsabakaları (müsabaka şehrinin kulüp ili sayılmaması için) tespit eder."""
    if not meet_name:
        return False
    nm = tr_fold(meet_name)
    # İl içi/mahalli müsabakalar ulusal değildir
    if any(t in nm for t in ("il birinciligi", "il vize", "il secme", "mahalli", "il ici", "il sampiyonasi")):
        return False
    return any(
        t in nm
        for t in ("turkiye", "milli takim", "ulusal", "secme", "sampiyonasi", "bolge", "grup", "acik yas")
    )


def _infer_city_from_club_name(name: str) -> Optional[str]:
    """Kulüp adının içinde açıkça bir Türkiye ili geçiyorsa onu döndürür (ör. 'Bursa Osmangazi...' -> 'Bursa')."""
    from .sqlite_tr import normalize_il_adi, tr_fold
    if not name or "*" in name:
        return None
    for tok in re.findall(r"[A-Za-zÇĞİÖŞÜçğıöşü]+", name):
        ft = tr_fold(tok)
        if ft in _CITY_TAG_FULL_SET:
            return normalize_il_adi(tok)
    return None


import threading

_CLUB_CACHE_LOCK = threading.Lock()
_CLUB_LOOKUP_CACHE: Dict[str, Any] = {
    "ts": 0.0,
    "last_count_ts": 0.0,
    "count": -1,
    "by_norm": {},
    "by_spaceless": {},
    "by_stem": {},
    "by_core_il": {},
    "by_il": {},
}
_CLUB_LOOKUP_TTL = 120.0

_CLUB_FILLER_WORDS = {
    "genclik", "ve", "spor", "kulubu", "kulup", "dernegi", "as", "ltd", "ihtisas", "sk", "gsk",
}
_GENERIC_CORE_WORDS = {
    "spor", "yuzme", "belediye", "belediyesi", "turkiye", "gsim", "ferdi", "okul", "okullari",
    "adana", "ankara", "antalya", "bursa", "istanbul", "izmir", "kocaeli", "konya", "mersin", "samsun",
}


def _club_norm_and_core(name: str, is_school: int) -> Tuple[str, str, str]:
    """Kulup adindan normalize metin, bosluksuz anahtar ve guvenli core_key uretir."""
    tr_map = str.maketrans("çğıöşüÇĞİÖŞÜıİ", "cgiosucgiosuii")
    raw = (name or "").strip()
    # CamelCase / bitisik ayirma
    raw = re.sub(r"([a-zçğıöşü])([A-ZÇĞİÖŞÜ])", r"\1 \2", raw)
    t = raw.translate(tr_map).lower()
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    t = re.sub(r"llkokul(u|lari)?", lambda m: "ilkokul" + (m.group(1) or ""), t)
    t = re.sub(r"\bkulu[btp]\b", "kulubu", t)
    t = re.sub(r"\bkulu\b", "kulubu", t)
    t = re.sub(r"\bs\s*k\b", "spor kulubu", t)
    t = re.sub(r"\bg\s*s\s*k\b", "genclik ve spor kulubu", t)
    t = re.sub(r"\bb\s*s\s*b\b|\bbsb\b", "buyuksehir belediyesi", t)
    t = re.sub(r"\bi\s*b\s*b\b|\bibb\b", "istanbul buyuksehir belediyesi", t)
    t = re.sub(r"\band\b", "anadolu", t)
    t = re.sub(r"\s+", " ", t).strip()

    spaceless = t.replace(" ", "")
    tokens = [w for w in t.split() if w]
    if is_school:
        core_tokens = [w for w in tokens if w not in _CLUB_FILLER_WORDS]
    else:
        core_tokens = [w for w in tokens if w not in _CLUB_FILLER_WORDS and w != "yuzme"]
    core_key = " ".join(core_tokens).strip()
    if len(core_key.replace(" ", "")) < 4 or core_key in _GENERIC_CORE_WORDS:
        core_key = ""
    return t, spaceless, core_key


def _index_club_into_cache(
    club: Kulup,
    by_norm: Dict[str, Kulup],
    by_spaceless: Dict[str, List[Kulup]],
    by_stem: Dict[str, List[Kulup]],
    by_core_il: Dict[Tuple[str, str], List[Kulup]],
    by_il: Dict[str, List[Tuple[Kulup, str, str]]],
) -> None:
    from .sqlite_tr import safe_club_stem, tr_fold
    cname = club.kulup_adi or ""
    nk = tr_fold(cname)
    if nk and nk not in by_norm:
        by_norm[nk] = club

    norm_str, sp_key, core_key = _club_norm_and_core(cname, club.okul_mu or 0)
    if sp_key and len(sp_key) >= 4:
        by_spaceless.setdefault(sp_key, []).append(club)

    il_key = (club.il or "").strip().lower()
    if core_key and il_key:
        by_core_il.setdefault((core_key, il_key), []).append(club)
    if il_key and norm_str:
        by_il.setdefault(il_key, []).append((club, norm_str, sp_key))

    if club.okul_mu == 0:
        st = safe_club_stem(cname)
        if st and len(st) >= 3 and not st.isdigit():
            by_stem.setdefault(st, []).append(club)


def _get_club_lookup_cache() -> Dict[str, Any]:
    """Tüm Kulup kayıtları için çok katmanlı RAM indeksini (thread-safe, TTL=120 sn) döndürür."""
    with _CLUB_CACHE_LOCK:
        now_ts = time.monotonic()
        if (
            _CLUB_LOOKUP_CACHE["by_norm"]
            and (now_ts - _CLUB_LOOKUP_CACHE["ts"]) < _CLUB_LOOKUP_TTL
        ):
            if (now_ts - _CLUB_LOOKUP_CACHE["last_count_ts"]) < 15.0:
                return _CLUB_LOOKUP_CACHE
            cur_count = Kulup.objects.count()
            _CLUB_LOOKUP_CACHE["last_count_ts"] = now_ts
            if _CLUB_LOOKUP_CACHE["count"] == cur_count:
                return _CLUB_LOOKUP_CACHE
        else:
            cur_count = Kulup.objects.count()
            _CLUB_LOOKUP_CACHE["last_count_ts"] = now_ts

        by_norm: Dict[str, Kulup] = {}
        by_spaceless: Dict[str, List[Kulup]] = {}
        by_stem: Dict[str, List[Kulup]] = {}
        by_core_il: Dict[Tuple[str, str], List[Kulup]] = {}
        by_il: Dict[str, List[Tuple[Kulup, str, str]]] = {}

        for k in Kulup.objects.all().order_by("-toplam_yaris_sayisi", "id"):
            _index_club_into_cache(k, by_norm, by_spaceless, by_stem, by_core_il, by_il)

        _CLUB_LOOKUP_CACHE["ts"] = now_ts
        _CLUB_LOOKUP_CACHE["count"] = cur_count
        _CLUB_LOOKUP_CACHE["by_norm"] = by_norm
        _CLUB_LOOKUP_CACHE["by_spaceless"] = by_spaceless
        _CLUB_LOOKUP_CACHE["by_stem"] = by_stem
        _CLUB_LOOKUP_CACHE["by_core_il"] = by_core_il
        _CLUB_LOOKUP_CACHE["by_il"] = by_il
        return _CLUB_LOOKUP_CACHE


def _register_club_in_cache(club: Kulup) -> None:
    with _CLUB_CACHE_LOCK:
        if not _CLUB_LOOKUP_CACHE["by_norm"]:
            return
        _index_club_into_cache(
            club,
            _CLUB_LOOKUP_CACHE["by_norm"],
            _CLUB_LOOKUP_CACHE["by_spaceless"],
            _CLUB_LOOKUP_CACHE["by_stem"],
            _CLUB_LOOKUP_CACHE["by_core_il"],
            _CLUB_LOOKUP_CACHE["by_il"],
        )
        _CLUB_LOOKUP_CACHE["count"] = Kulup.objects.count()


def _resolve_club_by_shared_athletes(
    raw_club_name: str,
    is_school_flag: int,
    athlete_hints: List[Tuple[str, Optional[int], str]],
) -> Optional[Kulup]:
    """
    Kademeli kulüp eşleşmesinin son adımı: yeni kulüp açmadan önce aynı PDF'te
    bu kulüp adıyla yüzen sporcuların veritabanındaki birincil kulüplerine bakar.
    Ortak sporcu oylaması + çekirdek isim benzerliği (>=55) + il uyumu varsa
    mevcut kulübü döndürür.
    """
    if not athlete_hints or not raw_club_name:
        return None
    try:
        from rapidfuzz import fuzz as rf_fuzz
    except ImportError:
        return None
    from collections import Counter
    from .sqlite_tr import tr_fold

    _, _, new_core = _club_norm_and_core(raw_club_name, is_school_flag)
    new_city = _infer_city_from_club_name(raw_club_name)
    if not new_core or len(new_core) < 3:
        return None

    club_votes: Counter[int] = Counter()
    club_objs: Dict[int, Kulup] = {}

    hints = [(a_name, by, cins) for a_name, by, cins in athlete_hints[:12] if a_name and by]
    years = sorted({by for _, by, _ in hints})
    if not years:
        return None

    pool_by_year: Dict[int, List[Sporcu]] = {}
    for s in (
        Sporcu.objects.filter(
            dogum_yili__in=years,
            birincil_kulup__isnull=False,
            birincil_kulup__okul_mu=is_school_flag,
        )
        .exclude(sporcu_adi__startswith="Maskeli sporcu")
        .select_related("birincil_kulup")
    ):
        pool_by_year.setdefault(s.dogum_yili, []).append(s)

    for a_name, by, cins in hints:
        year_cands = pool_by_year.get(by, [])
        if cins:
            year_cands = [s for s in year_cands if s.cinsiyet == cins]

        if "*" not in a_name:
            target_fold = tr_fold(a_name)
            matched = [s for s in year_cands if tr_fold(s.sporcu_adi) == target_fold]
        else:
            toks = [t for t in tr_fold(a_name).split() if t]
            if not toks:
                continue
            pats = [re.compile("^" + re.escape(t).replace(r"\*", ".*") + "$") for t in toks]
            matched = []
            for s in year_cands:
                stoks = [t for t in tr_fold(s.sporcu_adi).split() if t]
                if len(stoks) == len(pats) and all(p.match(st) for p, st in zip(pats, stoks)):
                    matched.append(s)

        distinct_clubs = {s.birincil_kulup_id: s.birincil_kulup for s in matched if s.birincil_kulup}
        if len(distinct_clubs) == 1:
            kid, kobj = next(iter(distinct_clubs.items()))
            club_votes[kid] += 1
            club_objs[kid] = kobj

    if not club_votes:
        return None

    total_votes = sum(club_votes.values())
    new_acro = "".join(t[0] for t in tr_fold(raw_club_name).split() if t)
    new_core_nocity = (
        " ".join(t for t in new_core.split() if t != tr_fold(new_city))
        if new_city
        else new_core
    )

    for kid, votes in club_votes.most_common(3):
        cand = club_objs[kid]
        if votes < 2 and len(athlete_hints) > 2:
            continue
        if new_city and cand.il and tr_fold(new_city) != tr_fold(cand.il):
            continue
        _, _, cand_core = _club_norm_and_core(cand.kulup_adi, is_school_flag)
        if not cand_core:
            continue
        cand_acro = "".join(t[0] for t in tr_fold(cand.kulup_adi).split() if t)
        cand_toks = set(tr_fold(cand.kulup_adi).split())
        new_toks = set(tr_fold(raw_club_name).split())
        acro_match = (
            (len(new_acro) >= 3 and any(t.startswith(new_acro) or new_acro.startswith(t) for t in cand_toks if len(t) >= 3))
            or (len(cand_acro) >= 3 and any(t.startswith(cand_acro) or cand_acro.startswith(t) for t in new_toks if len(t) >= 3))
        )
        cand_core_nocity = (
            " ".join(t for t in cand_core.split() if t != tr_fold(new_city))
            if new_city
            else cand_core
        )
        strong_consensus = (is_school_flag == 0 and votes >= 3 and (votes / total_votes) >= 0.75)
        if acro_match or strong_consensus or rf_fuzz.token_set_ratio(new_core_nocity or new_core, cand_core_nocity or cand_core) >= 55.0:
            return cand
    return None


def get_or_resolve_canonical_club(
    raw_club_name: str,
    is_school: bool = False,
    il: Optional[str] = None,
    athlete_hints: Optional[List[Tuple[str, Optional[int], str]]] = None,
) -> Tuple[Kulup, bool]:
    from .sqlite_tr import canonicalize_ferdi_club, format_club_display_name, is_ferdi_club, normalize_il_adi, safe_club_stem, tr_fold

    c_name = clean_club_name_tags(raw_club_name) if raw_club_name else "Ferdi"
    if not c_name or _is_masked_or_invalid_club(raw_club_name) or _is_masked_or_invalid_club(c_name):
        c_name = "Ferdi"
    c_name = re.sub(r"\s+", " ", c_name)

    clean_name = clean_and_expand_club_name(c_name)
    ferdi_canon = canonicalize_ferdi_club(clean_name or c_name)
    if ferdi_canon is not None:
        c_name, ferdi_il = ferdi_canon
        clean_name = c_name
        is_school_flag = 0
        norm_il = ferdi_il or ""
    else:
        # Kısaltmalar açıldıktan sonra (S.K. -> Spor Kulübü) okul/kulüp ayrımı yap
        is_school_flag = 1 if (is_school or is_school_team(clean_name or c_name)) else 0
        # Kulüp adında açıkça bir il geçiyorsa müsabaka şehrini değil kulübün kendi ilini kullan
        inferred_il = _infer_city_from_club_name(clean_name or c_name)
        if is_ferdi_club(clean_name or c_name):
            norm_il = ""
        elif inferred_il:
            norm_il = inferred_il
        else:
            norm_il = normalize_il_adi(il) if il else ""

    cache = _get_club_lookup_cache()
    by_norm = cache["by_norm"]
    by_spaceless = cache["by_spaceless"]
    by_stem = cache["by_stem"]
    by_core_il = cache["by_core_il"]
    by_il = cache["by_il"]

    def _finish_existing(club_obj: Kulup) -> Tuple[Kulup, bool]:
        if norm_il and not club_obj.il and not is_ferdi_club(club_obj.kulup_adi):
            club_obj.il = norm_il
            club_obj.save(update_fields=["il"])
        return club_obj, False

    # 1. Türkçe-duyarsız (Il == İl) tam ad eşleşmesi (RAM O(1))
    for candidate_name in (c_name, clean_name):
        if not candidate_name:
            continue
        nk = tr_fold(candidate_name)
        if nk in by_norm:
            return _finish_existing(by_norm[nk])

    # 2. Boşluksuz (spaceless) & Çekirdek+İl (by_core_il) eşleşmesi
    norm_str, sp_key, core_key = _club_norm_and_core(clean_name or c_name, is_school_flag)
    if sp_key and sp_key in by_spaceless:
        sp_cands = [k for k in by_spaceless[sp_key] if (k.okul_mu or 0) == is_school_flag] or by_spaceless[sp_key]
        if norm_il:
            same_il = [k for k in sp_cands if not k.il or k.il.lower() == norm_il.lower()]
            if len(same_il) == 1:
                return _finish_existing(same_il[0])
        elif len(sp_cands) == 1:
            return _finish_existing(sp_cands[0])

    if core_key and norm_il:
        core_cands = [
            k for k in by_core_il.get((core_key, norm_il.lower()), [])
            if (k.okul_mu or 0) == is_school_flag
        ]
        if len(core_cands) == 1:
            return _finish_existing(core_cands[0])

    # 3. Stem eşleşmesi (okul_mu=0 kulüpler, RAM O(1))
    if is_school_flag == 0:
        target_stem = safe_club_stem(clean_name or c_name)
        if target_stem and len(target_stem) >= 3 and not target_stem.isdigit():
            stem_matches = by_stem.get(target_stem, [])
            if stem_matches:
                if norm_il:
                    same_il = [k for k in stem_matches if (k.il or "").lower() == norm_il.lower()]
                    if same_il:
                        return same_il[0], False
                if len(stem_matches) == 1:
                    return _finish_existing(stem_matches[0])
                if target_stem not in _GENERIC_MULTI_CITY_STEMS and not norm_il:
                    return stem_matches[0], False

    # 4. İl eki/kısaltması ('İst. Enka', 'Karabük-Ted...', 'Enka Spor - İstanbul') veya baştaki il adı kaldırıldığında
    city_tag = _extract_city_tag_for_lookup(clean_name or c_name)
    if not city_tag and norm_il:
        _raw_for_city = clean_name or c_name
        _toks = _raw_for_city.split()
        if len(_toks) >= 2 and tr_fold(_toks[0]) == tr_fold(norm_il):
            city_tag = (" ".join(_toks[1:]), norm_il)
    if city_tag:
        stripped_raw, tag_il = city_tag
        stripped_clean = clean_and_expand_club_name(stripped_raw)
        stripped_nk = tr_fold(stripped_clean or stripped_raw)
        exact_stripped = by_norm.get(stripped_nk)
        if exact_stripped and (exact_stripped.okul_mu or 0) == is_school_flag:
            if not exact_stripped.il or not tag_il or exact_stripped.il.lower() == tag_il.lower():
                return exact_stripped, False
        if is_school_flag == 0:
            stripped_stem = safe_club_stem(stripped_clean or stripped_raw)
            if (
                stripped_stem
                and len(stripped_stem) >= 4
                and not stripped_stem.isdigit()
                and stripped_stem not in _GENERIC_MULTI_CITY_STEMS
            ):
                tag_stem_matches = [
                    k for k in by_stem.get(stripped_stem, [])
                    if (not k.il or not tag_il or k.il.lower() == tag_il.lower())
                ]
                if tag_il and len(tag_stem_matches) > 1:
                    exact_il_matches = [
                        k for k in tag_stem_matches
                        if (k.il or "").lower() == tag_il.lower()
                    ]
                    if exact_il_matches:
                        tag_stem_matches = exact_il_matches
                if len(tag_stem_matches) == 1:
                    return tag_stem_matches[0], False

    # 5. Kontrollü RapidFuzz (token_sort_ratio >= 90, margin >= 3, yalnızca aynı il ve okul_mu uyumu)
    rf_il = (city_tag[1] if city_tag and city_tag[1] else None) or norm_il
    rf_name = (clean_and_expand_club_name(city_tag[0]) or city_tag[0]) if city_tag else (clean_name or c_name)
    rf_norm_str, rf_sp_key, _ = _club_norm_and_core(rf_name, is_school_flag)
    if rf_il and rf_norm_str and len(rf_sp_key) >= 8:
        try:
            from rapidfuzz import fuzz as rf_fuzz
        except ImportError:
            rf_fuzz = None
        if rf_fuzz is not None:
            scored = []
            first_ch = rf_sp_key[0]
            for cand_k, cand_norm, cand_sp in by_il.get(rf_il.lower(), []):
                if (cand_k.okul_mu or 0) != is_school_flag:
                    continue
                if not cand_sp or cand_sp[0] != first_ch or abs(len(cand_sp) - len(rf_sp_key)) > 6:
                    continue
                sc = rf_fuzz.token_sort_ratio(rf_norm_str, cand_norm)
                if sc >= 90.0:
                    scored.append((sc, cand_k))
            if scored:
                scored.sort(key=lambda x: (-x[0], -x[1].toplam_yaris_sayisi, x[1].id))
                if len(scored) == 1 or (scored[0][0] - scored[1][0]) >= 3.0:
                    return _finish_existing(scored[0][1])

    display_name = format_club_display_name(clean_name or c_name) or "Ferdi"
    disp_nk = tr_fold(display_name)
    if disp_nk in by_norm:
        return _finish_existing(by_norm[disp_nk])

    existing_ci = Kulup.objects.filter(kulup_adi__iexact=display_name).first()
    if existing_ci:
        _register_club_in_cache(existing_ci)
        return _finish_existing(existing_ci)

    # 6. Son çare: ortak sporcu oylaması + çekirdek isim benzerliği
    if athlete_hints:
        shared_club = _resolve_club_by_shared_athletes(
            clean_name or c_name, is_school_flag, athlete_hints
        )
        if shared_club is not None:
            _register_club_in_cache(shared_club)
            return _finish_existing(shared_club)

    club = Kulup.objects.create(
        kulup_adi=display_name,
        il=norm_il or None,
        okul_mu=is_school_flag,
    )
    _register_club_in_cache(club)
    return club, True


