# -*- coding: utf-8 -*-
"""
live_engine.py
==============
TYF Canlı Yarış Takip, Ayrıştırma, Cron Orkestrasyonu ve Sürekli Dinleme Motoru.
(TAMAMEN BAĞIMSIZ - TEK DOSYA MİMARİSİ)

Bu modül başka hiçbir harici klasöre (örn: google_cloud_runner) bağımlı değildir.
Tüm TYF web tarayıcıları, PDF indirme, Gemini/Groq ayrıştırma, sporcu-kulüp eşleme,
FINA puanı hesaplama ve Django ORM veritabanı kayıt mantığı bu dosyada yer alır.

Görevleri:
1. SERVİS 1 (Saatlik Cron Orkestratörü - `run_cron_orchestrator`):
   - Her saat başında çalışır.
   - 08:00 - 19:00 çalışma saatlerini kontrol eder (19:00 - 07:59 arasında çalışmaz).
   - Veritabanında canlı takibi aktif ('ISLENIYOR') veya bekleyen yarış olup olmadığını denetler.
   - Eğer aktif yarış varsa ve 2. Servis çalışmıyorsa arka planda başlatır.
   - 2. Servis zaten çalışıyorsa hiçbir şey yapmaz.

2. SERVİS 2 (10 Saniyelik Canlı Takipçi / Worker - `run_daemon_worker`):
   - 1. Servisin aktivasyonuyla veya arayüzden tetiklenerek ayağa kalkar.
   - PID dosya kilidi ile tekil kopya garantisi sağlar (çift çalışma ve DB kilitlenmelerini önler).
   - Her 10 saniyede bir aktif yarışların TYF sayfalarını hafif HTTP HEAD istekleriyle yoklar.
   - Yeni sonuç/start listesi PDF'i düştüğünde Gemini/Groq ile ayrıştırıp veritabanına atomik olarak yazar.
   - Saat 19:00'a ulaştığında veya takipte yarış kalmadığında kendini güvenle kapatır.
"""

import os
import sys
import re
import time
import json
import signal
import tempfile
import logging
import subprocess
from datetime import datetime, timezone as dt_timezone, timedelta, date
from typing import Dict, List, Any, Optional, Tuple
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

# Proje dizinini sys.path'e ekle
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(CURRENT_DIR)
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

# Django ortamı başlatılmamışsa başlat
if "django" not in sys.modules:
    import django
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "yuzme_projesi.settings")
    django.setup()

import requests
from requests.adapters import HTTPAdapter
from bs4 import BeautifulSoup
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

from django.db import transaction, connection
from django.db.models import Q
from django.utils import timezone

from sonuclar.models import (
    CanliYaris,
    CanliYarisDosya,
    Event,
    YarisSonucu,
    Kulup,
    Sporcu,
    is_school_team,
)
from sonuclar.athlete_matcher import match_athlete, clean_athlete_name_tags, clean_club_name_tags
from sonuclar.turkish_names import standardize_turkish_athlete_name, tr_fold
from sonuclar.fina_calculator import calculate_fina_points, detect_course
from sonuclar.club_sync import sync_event_athlete_clubs

# Türkiye Zaman Dilimi (UTC+3)
TR_TIMEZONE = dt_timezone(timedelta(hours=3))

def configure_sqlite_pragmas():
    try:
        with connection.cursor() as cur:
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA busy_timeout=60000;")
    except Exception:
        pass

configure_sqlite_pragmas()

DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
GROQ_API_KEY = (os.environ.get("GROQ_API_KEY") or "").strip().strip("'\"")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
TYF_CANLI_SONUC_URL = "https://www.tyf.gov.tr/canli-sonuc/"

LOG_FILE_PATH = os.path.join(tempfile.gettempdir(), "yuzme_live_engine.log")
PID_FILE_PATH = os.path.join(tempfile.gettempdir(), "yuzme_live_engine.pid")

logger = logging.getLogger("LiveEngine")
if not logger.handlers:
    c_handler = logging.StreamHandler()
    c_handler.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
    logger.addHandler(c_handler)
    try:
        f_handler = logging.FileHandler(LOG_FILE_PATH, encoding="utf-8")
        f_handler.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
        logger.addHandler(f_handler)
    except Exception:
        pass
    logger.setLevel(logging.INFO)

SHUTDOWN_SIGNAL_RECEIVED = False

_HTTP_SESSION: Optional[requests.Session] = None
_FALLBACK_GEMINI_CLIENT: Optional[genai.Client] = None
_USE_FALLBACK_KEY: bool = False


# ==============================================================================
# 1. HTTP BAĞLANTI HAVUZU VE YARDIMCILAR
# ==============================================================================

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


# ==============================================================================
# 2. AI MODEL VE YEDEKLEME (GEMINI + GROQ FALLBACK)
# ==============================================================================

class GroqFallbackResponse:
    """Gemini response nesnesiyle uyumlu (.text özniteliği sağlayan) Groq yanıt sarmalayıcısı."""
    def __init__(self, text: str):
        self.text = text


def call_groq_fallback(contents: List[Any], model: str = GROQ_MODEL) -> GroqFallbackResponse:
    """Gemini anahtarlarının ikisi de kota sınırına ulaştığında Groq API devreye girer."""
    api_key = (os.environ.get("GROQ_API_KEY") or GROQ_API_KEY or "").strip().strip("'\"")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY ortam değişkeni tanımlı değil.")

    pdf_bytes = None
    prompt_parts = []
    for item in contents:
        if isinstance(item, str):
            prompt_parts.append(item)
        elif hasattr(item, "inline_data") and getattr(item.inline_data, "data", None):
            pdf_bytes = item.inline_data.data
        elif isinstance(item, bytes):
            pdf_bytes = item

    doc_text = ""
    if pdf_bytes and fitz is not None:
        try:
            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            doc_text = "\n".join(page.get_text("text") for page in doc).strip()
            doc.close()
        except Exception:
            doc_text = ""

    full_prompt = "\n\n".join(prompt_parts)
    user_content = f"{full_prompt}\n\n[BELGE METNİ]:\n{doc_text}" if doc_text else full_prompt

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    }
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "Sen TYF yüzme yarış listelerini ve sonuçlarını yapılandıran uzman bir veri çıkarıcısısın. SADECE istenen geçerli JSON nesnesini döndür.",
            },
            {"role": "user", "content": user_content},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.1,
    }

    res = get_http_session().post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers=headers,
        json=payload,
        timeout=35,
    )
    res.raise_for_status()
    data = res.json()
    res_text = data["choices"][0]["message"]["content"]
    return GroqFallbackResponse(text=res_text)


def _is_transient_or_quota_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    transient_tokens = (
        "429", "402", "503", "500", "502", "504",
        "resource_exhausted", "quota", "rate limit", "ratelimit",
        "too many requests", "exhausted", "depleted",
        "unavailable", "high demand", "temporarily", "try again later",
        "overloaded", "server error", "connection reset", "timeout"
    )
    return any(tok in msg for tok in transient_tokens)


def get_fallback_gemini_client() -> Optional[genai.Client]:
    global _FALLBACK_GEMINI_CLIENT
    if _FALLBACK_GEMINI_CLIENT is None:
        key2 = (os.environ.get("GEMINI_API_KEY_2") or "").strip().strip("'\"")
        if key2:
            _FALLBACK_GEMINI_CLIENT = genai.Client(api_key=key2)
    return _FALLBACK_GEMINI_CLIENT


def generate_content_with_fallback(
    primary_client: genai.Client,
    model: str,
    contents: List[Any], 
    config: types.GenerateContentConfig
):
    """
    Kademeli ve Akıllı Hata Yönetimi:
    1. Birincil Gemini Modeli & Anahtarı
    2. Geçici 503 (High Demand) durumunda alternatif modeller (gemini-2.0-flash / gemini-1.5-flash) ve kısa bekleme (backoff)
    3. GEMINI_API_KEY_2 (Yedek Anahtar)
    4. Groq API Yedek Çağrısı
    """
    global _USE_FALLBACK_KEY
    fallback_client = get_fallback_gemini_client()
    groq_key = (os.environ.get("GROQ_API_KEY") or GROQ_API_KEY or "").strip().strip("'\"")

    models_to_try = [model]
    for m in ("gemini-2.0-flash", "gemini-1.5-flash", "gemini-flash-lite-latest"):
        if m not in models_to_try:
            models_to_try.append(m)

    max_attempts = 4
    for attempt in range(max_attempts):
        use_fallback = (_USE_FALLBACK_KEY and fallback_client is not None)
        client = fallback_client if use_fallback else primary_client
        current_model = models_to_try[attempt % len(models_to_try)]

        try:
            return client.models.generate_content(model=current_model, contents=contents, config=config)
        except Exception as e:
            if _is_transient_or_quota_error(e):
                err_str = str(e)

                # 1. Aşama: Eğer birincil anahtar kota/erişim hatası aldıysa ve yedek anahtar varsa geçiş yap
                if not _USE_FALLBACK_KEY and fallback_client is not None:
                    logger.warning("[!] Gemini API uyarısı, GEMINI_API_KEY_2 deneniyor...")
                    try:
                        res = fallback_client.models.generate_content(model=current_model, contents=contents, config=config)
                        _USE_FALLBACK_KEY = True
                        return res
                    except Exception as fb_err:
                        logger.warning(f"[!] GEMINI_API_KEY_2 de yanıt vermedi: {fb_err}")
                        _USE_FALLBACK_KEY = False

                # 2. Aşama: Groq API tanımlıysa devreye sok
                if groq_key:
                    logger.warning("[!] Gemini meşgul/sınırda. Yedek Groq API devreye giriyor...")
                    try:
                        return call_groq_fallback(contents)
                    except Exception as groq_err:
                        logger.error(f"[!] Groq API yedek çağrısı da hata verdi: {groq_err}")

                # 3. Aşama: Geçici yüksek talep (503) veya hız limiti (429) için bekle ve alternatif modelle tekrar dene
                if attempt < max_attempts - 1:
                    wait_sec = (attempt + 1) * 6  # 6s, 12s, 18s
                    next_model = models_to_try[(attempt + 1) % len(models_to_try)]
                    logger.info(
                        f"[*] Gemini yüksek talep / kota uyarısı ({err_str[:80]}...). "
                        f"{wait_sec} sn beklenip alternatif modelle ({next_model}) tekrar denenecek "
                        f"({attempt + 1}/{max_attempts})..."
                    )
                    time.sleep(wait_sec)
                    continue
            raise


def safe_json_loads(raw: str) -> Any:
    """Markdown kod bloklarını temizleyerek JSON ayrıştırır."""
    if not raw:
        return {}
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", cleaned, re.DOTALL)
        if m:
            return json.loads(m.group(1))
        raise


def parse_meet_pdf(
    pdf_bytes: bytes,
    client: genai.Client,
    pdf_url: str = "",
    model: str = DEFAULT_MODEL,
) -> Dict[str, Any]:
    """
    PDF belgesini tüm sayfalarıyla bir bütün olarak Gemini ile yapılandırılmış JSON verisine dönüştürür.
    Sayfalar fiziksel olarak bölünmediği için sayfa geçişlerinde ikiye bölünen seriler (örn: Kulvar 1
    önceki sayfada, Kulvar 2-8 sonraki sayfada) seri başlığını kaybetmez ve tüm sporcular eksiksiz çıkarılır.
    """
    doc_type = detect_pdf_type(pdf_url, pdf_bytes)
    total_pages = 1
    fitz_header = {}
    if fitz is not None:
        try:
            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            total_pages = len(doc)
            if total_pages > 0:
                first_text = doc[0].get_text()
                m_yno = re.search(r'(?:Yarı[şs]|Event)\s*(\d+)', first_text, re.IGNORECASE)
                if m_yno:
                    fitz_header["yaris_no"] = int(m_yno.group(1))
                m_dist = re.search(r'\b(50|100|200|400|800|1500)\s*m\b', first_text, re.IGNORECASE)
                if m_dist:
                    fitz_header["mesafe"] = int(m_dist.group(1))
                for st in ['Serbest', 'Sırtüstü', 'Kurbağalama', 'Kelebek', 'Karışık']:
                    if re.search(r'\b' + st + r'\b', first_text, re.IGNORECASE):
                        fitz_header["stil"] = st
                        break
                if re.search(r'\b(?:Erkek|Erkekler|Men|Boys)\b', first_text, re.IGNORECASE):
                    fitz_header["cinsiyet"] = 'Erkek'
                elif re.search(r'\b(?:Kadın|Kadınlar|Bayan|Bayanlar|Women|Girls)\b', first_text, re.IGNORECASE):
                    fitz_header["cinsiyet"] = 'Kadın'
            doc.close()
        except Exception:
            pass

    header_data = {
        "tur": doc_type,
        "musabaka_adi": "",
        "sehir": "",
        "tarih": "",
        "yaris_no": fitz_header.get("yaris_no"),
        "cinsiyet": fitz_header.get("cinsiyet", ""),
        "mesafe": fitz_header.get("mesafe"),
        "stil": fitz_header.get("stil", ""),
        "yas_grubu": "",
        "toplam_sayfa": total_pages,
        "sonuclar": [],
    }

    prompt = f"""Bu bir TYF Splash Meet Manager {'SONUÇ' if doc_type == 'sonuc_listesi' else 'START'} LİSTESİ PDF belgesidir.
Belgenin TÜM sayfalarındaki tüm {'yarış sonuçlarını' if doc_type == 'sonuc_listesi' else 'seri ve kulvarlardaki sporcuları'} eksiksiz çıkar.
ÖNEMLİ KURALLAR:
1. Başlıktan müsabaka_adı, şehir, tarih (YYYY-MM-DD), yarış_no, cinsiyet (Erkek/Kadın), mesafe (m tam sayı), stil ve yaş_grubu bilgilerini çıkar.
2. Sayfa geçişlerinde seri tablosu bölünmüş olabilir (örneğin bir serinin 1. kulvarı 1. sayfada, 2-8 kulvarları 2. sayfada olabilir). Seri başlığı önceki sayfada kalmış olsa bile sonraki sayfadaki devam eden kulvarları aynı seriye dahil et.
3. Belgedeki hiçbir sporcuyu, seriyi veya kulvarı kesinlikle atlama.
4. Sporcu adı veya kulüp/okul adı KVKK nedeniyle '*' ile maskelenmişse (ör. '*e i*su *E*' veya 'Kuz*y *r'), '*' karakterlerini koru; maskeli sporcu adını kesinlikle kulup alanına taşıma.
Format:
{{
  "musabaka_adi": string veya null,
  "sehir": string veya null,
  "tarih": string veya null,
  "yaris_no": integer veya null,
  "cinsiyet": string veya null,
  "mesafe": integer veya null,
  "stil": string veya null,
  "yas_grubu": string veya null,
  "sonuclar": [
    {{
      "seri": string veya null,
      "kulvar": integer veya null,
      "sira": integer veya string veya null,
      "ad_soyad": string,
      "dogum_yili": string veya integer veya null,
      "kulup": string veya null,
      "derece": string veya null,
      "giris_derecesi": string veya null,
      "puan": integer veya null,
      "durum": string veya null
    }}
  ]
}}
SADECE geçerli JSON nesnesi döndür."""

    part = types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")

    page_data = None
    max_page_retries = 5
    last_page_exc = None

    for attempt in range(max_page_retries):
        try:
            res = generate_content_with_fallback(
                primary_client=client,
                model=model,
                contents=[part, prompt],
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1)
            )
            raw_text = (res.text or "").strip()
            if not raw_text:
                raise ValueError("Yapay zekadan boş yanıt döndü.")

            parsed_json = safe_json_loads(raw_text)
            if not isinstance(parsed_json, dict) or not parsed_json:
                raise ValueError(f"Geçerli bir JSON nesnesi elde edilemedi (Ham Yanıt: {raw_text[:120]}).")

            page_data = parsed_json
            if attempt > 0:
                logger.info(f"    [+] PDF cevabı {attempt + 1}. denemede başarıyla alındı.")
            break

        except Exception as exc:
            last_page_exc = exc
            if attempt < max_page_retries - 1:
                wait_sec = (attempt + 1) * 3
                logger.warning(
                    f"    [!] PDF ayrıştırılırken hata oluştu ({exc}). "
                    f"Yanıt bekleniyor, {wait_sec} sn sonra tekrar denenecek ({attempt + 1}/{max_page_retries})..."
                )
                time.sleep(wait_sec)

    if page_data is None:
        raise RuntimeError(
            f"PDF için geçerli yanıt alınamadı ({last_page_exc}). "
            f"Eksik veri oluşmaması için aktarım durduruldu."
        )

    for k in ("musabaka_adi", "sehir", "tarih", "yaris_no", "cinsiyet", "mesafe", "stil", "yas_grubu"):
        if page_data.get(k) and not header_data[k]:
            header_data[k] = page_data[k]

    records = page_data.get("sonuclar") or page_data.get("kayitlar") or []
    for r in records:
        if not r.get("ad_soyad") and r.get("sporcu"):
            r["ad_soyad"] = r["sporcu"]
        header_data["sonuclar"].append(r)

    return header_data


# ==============================================================================
# 3. PROCESS & KİLİT YÖNETİMİ (SINGLETON DAEMON)
# ==============================================================================

def is_pid_running(pid: int) -> bool:
    """Belirtilen PID'ye sahip bir sürecin aktif olup olmadığını denetler."""
    if pid <= 0:
        return False
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        try:
            if os.name == 'nt':
                import ctypes
                kernel32 = ctypes.windll.kernel32
                SYNCHRONIZE = 0x00100000
                process = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
                if process:
                    kernel32.CloseHandle(process)
                    return True
                return False
            else:
                os.kill(pid, 0)
                return True
        except (OSError, SystemError):
            return False


def get_running_daemon_pid() -> Optional[int]:
    """Çalışan canlı takip daemon'ının PID'sini döner. Çalışmıyorsa None döner."""
    if not os.path.exists(PID_FILE_PATH):
        return None
    try:
        with open(PID_FILE_PATH, "r", encoding="utf-8") as f:
            content = f.read().strip()
        if not content:
            return None
        pid = int(content)
        if is_pid_running(pid):
            return pid
        else:
            try:
                os.remove(PID_FILE_PATH)
            except OSError:
                pass
            return None
    except Exception:
        return None


def acquire_daemon_lock() -> bool:
    """Bu process için PID kilit dosyasını alır. Başka process varsa False döner."""
    existing_pid = get_running_daemon_pid()
    current_pid = os.getpid()
    if existing_pid is not None and existing_pid != current_pid:
        return False
    try:
        with open(PID_FILE_PATH, "w", encoding="utf-8") as f:
            f.write(str(current_pid))
        return True
    except Exception as e:
        logger.error(f"Kilit dosyası oluşturulamadı: {e}")
        return False


def release_daemon_lock() -> None:
    """PID kilit dosyasını güvenle siler."""
    try:
        if os.path.exists(PID_FILE_PATH):
            os.remove(PID_FILE_PATH)
    except OSError:
        pass


def stop_daemon() -> bool:
    """Çalışan daemon sürecini tespit edip durdurur."""
    pid = get_running_daemon_pid()
    if not pid:
        logger.info("[*] Durdurulacak çalışan daemon bulunamadı.")
        return False
    try:
        logger.info(f"[*] PID {pid} sürecine durdurma sinyali gönderiliyor...")
        if os.name == 'nt':
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.kill(pid, signal.SIGTERM)
        time.sleep(1)
        release_daemon_lock()
        logger.info(f"[+] Daemon (PID: {pid}) başarıyla durduruldu.")
        return True
    except Exception as e:
        logger.error(f"[!] Daemon durdurulamadı: {e}")
        return False


def get_python_executable() -> str:
    """Ubuntu venv veya yerel Python yorumlayıcısını bulur."""
    candidates = [
        "/home/ubuntu/app/venv/bin/python",
        os.path.join(PROJECT_DIR, "..", "venv", "bin", "python"),
        os.path.join(PROJECT_DIR, "venv", "bin", "python"),
        os.path.join(PROJECT_DIR, "my_env", "bin", "python"),
        sys.executable
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return sys.executable


def start_daemon_background() -> Optional[int]:
    """2. Servisi (Canlı Takipçi) arka planda başlatır."""
    running_pid = get_running_daemon_pid()
    if running_pid:
        logger.info(f"[*] Daemon zaten çalışıyor (PID: {running_pid}).")
        return running_pid

    py_exe = get_python_executable()
    engine_script = os.path.abspath(__file__)
    cmd = [py_exe, engine_script, "--daemon"]

    env = os.environ.copy()
    env["PYTHONPATH"] = f"{PROJECT_DIR}:{env.get('PYTHONPATH', '')}"

    try:
        log_file = open(LOG_FILE_PATH, "a", encoding="utf-8")
        if os.name == 'nt':
            DETACHED_PROCESS = 0x00000008
            CREATE_NEW_PROCESS_GROUP = 0x00000200
            proc = subprocess.Popen(
                cmd,
                cwd=PROJECT_DIR,
                env=env,
                creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
                stdout=log_file,
                stderr=log_file,
                close_fds=True,
            )
        else:
            proc = subprocess.Popen(
                cmd,
                cwd=PROJECT_DIR,
                env=env,
                start_new_session=True,
                stdout=log_file,
                stderr=log_file,
                close_fds=True,
            )
        time.sleep(0.5)
        if proc.poll() is not None:
            logger.error(f"[!] Daemon hemen sonlandı (kod: {proc.returncode}). Detay: {LOG_FILE_PATH}")
            return None

        logger.info(f"[+] 2. Servis (Canlı Takipçi) arka planda başlatıldı (PID: {proc.pid}, Log: {LOG_FILE_PATH}).")
        return proc.pid
    except Exception as e:
        logger.error(f"[!] Daemon başlatılırken hata: {e}")
        return None


# ==============================================================================
# 4. ZAMAN & ÇALIŞMA SAATLERİ VE KARAR MOTORU
# ==============================================================================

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


def get_gemini_client() -> genai.Client:
    """Ortam değişkenlerinden (.env) Gemini istemcisini oluşturur."""
    gemini_key = (
        os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GEMINI_API_KEY_2")
        or ""
    ).strip().strip("'\"")
    if not gemini_key:
        raise RuntimeError("GEMINI_API_KEY veya GEMINI_API_KEY_2 tanımlı değil.")
    return genai.Client(api_key=gemini_key)


def is_meet_truly_completed(
    yaris: CanliYaris,
    kalan_dosya: int = 0,
    hatalar: Optional[List[str]] = None,
) -> bool:
    """Erken TAMAMLANDI işaretlenmesini engeller."""
    if kalan_dosya > 0 or hatalar:
        return False

    t_start = int(yaris.toplam_start_listesi or 0)
    i_start = int(yaris.islenen_start_listesi or 0)
    t_sonuc = int(yaris.toplam_sonuc_listesi or 0)
    i_sonuc = int(yaris.islenen_sonuc_listesi or 0)

    if t_start == 0 and t_sonuc == 0:
        return False
    if t_start > 0 and i_start < t_start:
        return False
    if t_sonuc == 0 or i_sonuc < t_sonuc:
        return False
    if t_start > 0 and i_sonuc < t_start:
        return False

    # Çok günlük yarışlarda bitiş tarihine kadar erken TAMAMLANDI işaretlenmesini engelle
    ev = yaris.event
    end_iso = (ev.yaris_tarihi_bitis or "").strip() if ev else ""
    if not end_iso and ev and ev.yaris_tarihi_baslangic:
        end_iso = (ev.yaris_tarihi_baslangic or "").strip()
    if not end_iso:
        raw_date = (yaris.tarih or (ev.yaris_tarihi_ham if ev else "") or "").strip()
        if raw_date:
            p_start, p_end = parse_tr_date_range(raw_date)
            end_iso = p_end or p_start

    if end_iso:
        now_tr = get_current_tr_time()
        today_iso = now_tr.date().isoformat()
        if today_iso < end_iso:
            return False
        if today_iso == end_iso and now_tr.hour < 19:
            return False

    return True


def canli_yaris_to_eval_dict(yaris: CanliYaris) -> Dict[str, Any]:
    ev = yaris.event
    return {
        "id": yaris.id,
        "musabaka_adi": yaris.musabaka_adi or yaris.canli_url,
        "canli_url": yaris.canli_url,
        "durum": yaris.durum,
        "toplam_start_listesi": yaris.toplam_start_listesi or 0,
        "islenen_start_listesi": yaris.islenen_start_listesi or 0,
        "toplam_sonuc_listesi": yaris.toplam_sonuc_listesi or 0,
        "islenen_sonuc_listesi": yaris.islenen_sonuc_listesi or 0,
        "baslangic_tarihi": ev.yaris_tarihi_baslangic if ev else None,
        "bitis_tarihi": ev.yaris_tarihi_bitis if ev else None,
    }


def should_scan_meet_db(yaris: CanliYaris, today: Optional[date] = None) -> Tuple[bool, str]:
    meet_dict = canli_yaris_to_eval_dict(yaris)
    return evaluate_single_meet(meet_dict, today=today)


def fetch_known_files_db(yaris: CanliYaris) -> Dict[str, Dict[str, Any]]:
    known = {}
    for d in CanliYarisDosya.objects.filter(canli_yaris=yaris):
        known[d.dosya_adi] = {
            "durum": d.durum,
            "etag": d.etag,
            "last_modified": d.last_modified,
            "boyut": d.dosya_boyutu,
        }
    return known


def update_meet_status_db(yaris: CanliYaris, data: Dict[str, Any]) -> None:
    fields = []
    for k in (
        "musabaka_adi", "sehir", "tarih", "durum", "toplam_start_listesi",
        "islenen_start_listesi", "toplam_sonuc_listesi", "islenen_sonuc_listesi",
        "hata_mesaji", "reglaman_linki", "barajlar",
    ):
        if k in data and getattr(yaris, k) != data[k]:
            setattr(yaris, k, data[k])
            fields.append(k)

    if data.get("durum") == "TAMAMLANDI":
        kalan = int(data.get("kalan_dosya") or 0)
        hatalar = data.get("hatalar") or []
        if not is_meet_truly_completed(yaris, kalan_dosya=kalan, hatalar=hatalar):
            yaris.durum = "ISLENIYOR"
            if "durum" not in fields:
                fields.append("durum")

    yaris.son_islem_tarihi = timezone.now()
    fields.append("son_islem_tarihi")

    if fields:
        yaris.save(update_fields=fields)


# ==============================================================================
# 5. DOĞRUDAN VERİTABANI İŞLEYİCİSİ (DJANGO ORM)
# ==============================================================================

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


_CLUB_LOOKUP_CACHE: Dict[str, Any] = {"ts": 0.0, "count": -1, "by_norm": {}, "by_stem": {}}
_CLUB_LOOKUP_TTL = 120.0


def _get_club_lookup_cache() -> Dict[str, Any]:
    """Tüm Kulup kayıtları için tr_fold ve safe_club_stem RAM indeksini (TTL=120 sn) döndürür."""
    from .sqlite_tr import safe_club_stem, tr_fold
    now_ts = time.monotonic()
    cur_count = Kulup.objects.count()
    if (
        _CLUB_LOOKUP_CACHE["by_norm"]
        and _CLUB_LOOKUP_CACHE["count"] == cur_count
        and (now_ts - _CLUB_LOOKUP_CACHE["ts"]) < _CLUB_LOOKUP_TTL
    ):
        return _CLUB_LOOKUP_CACHE

    by_norm: Dict[str, Kulup] = {}
    by_stem: Dict[str, List[Kulup]] = {}
    for k in Kulup.objects.all().order_by("-toplam_yaris_sayisi", "id"):
        nk = tr_fold(k.kulup_adi or "")
        if nk and nk not in by_norm:
            by_norm[nk] = k
        if k.okul_mu == 0:
            st = safe_club_stem(k.kulup_adi or "")
            if st and len(st) >= 3 and not st.isdigit():
                by_stem.setdefault(st, []).append(k)

    _CLUB_LOOKUP_CACHE["ts"] = now_ts
    _CLUB_LOOKUP_CACHE["count"] = cur_count
    _CLUB_LOOKUP_CACHE["by_norm"] = by_norm
    _CLUB_LOOKUP_CACHE["by_stem"] = by_stem
    return _CLUB_LOOKUP_CACHE


def _register_club_in_cache(club: Kulup) -> None:
    from .sqlite_tr import safe_club_stem, tr_fold
    if not _CLUB_LOOKUP_CACHE["by_norm"]:
        return
    nk = tr_fold(club.kulup_adi or "")
    if nk and nk not in _CLUB_LOOKUP_CACHE["by_norm"]:
        _CLUB_LOOKUP_CACHE["by_norm"][nk] = club
    if club.okul_mu == 0:
        st = safe_club_stem(club.kulup_adi or "")
        if st and len(st) >= 3 and not st.isdigit():
            _CLUB_LOOKUP_CACHE["by_stem"].setdefault(st, []).append(club)
    _CLUB_LOOKUP_CACHE["count"] = Kulup.objects.count()


def get_or_resolve_canonical_club(
    raw_club_name: str,
    is_school: bool = False,
    il: Optional[str] = None,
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
    by_stem = cache["by_stem"]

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

    # 2. Stem eşleşmesi (okul_mu=0 kulüpler, RAM O(1))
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
                # Çoklu stem eşleşmesinde jenerik olmayan özel bir kulüp adıysa en çok yarışı olan kanonik kaydı seç
                if target_stem not in _GENERIC_MULTI_CITY_STEMS and not norm_il:
                    return stem_matches[0], False

        # 1.2.3.c: İl eki/kısaltması ('İst. Enka', 'Enka Spor - İstanbul', 'Slam - İzmir') kaldırıldığında
        city_tag = _extract_city_tag_for_lookup(clean_name or c_name)
        if city_tag:
            stripped_raw, tag_il = city_tag
            stripped_clean = clean_and_expand_club_name(stripped_raw)
            stripped_nk = tr_fold(stripped_clean or stripped_raw)
            exact_stripped = by_norm.get(stripped_nk)
            if exact_stripped and exact_stripped.okul_mu == 0:
                if (
                    not exact_stripped.il
                    or not tag_il
                    or exact_stripped.il.lower() == tag_il.lower()
                ):
                    return exact_stripped, False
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
                if len(tag_stem_matches) == 1:
                    return tag_stem_matches[0], False

    display_name = format_club_display_name(clean_name or c_name) or "Ferdi"
    disp_nk = tr_fold(display_name)
    if disp_nk in by_norm:
        return _finish_existing(by_norm[disp_nk])

    existing_ci = Kulup.objects.filter(kulup_adi__iexact=display_name).first()
    if existing_ci:
        _register_club_in_cache(existing_ci)
        return _finish_existing(existing_ci)

    club = Kulup.objects.create(
        kulup_adi=display_name,
        il=norm_il or None,
        okul_mu=is_school_flag,
    )
    _register_club_in_cache(club)
    return club, True


def _process_single_race_payload(payload: dict) -> dict:
    """Tek bir yarış PDF'inin Gemini çıktısını atomik olarak SQLite veritabanına kaydeder."""
    stats = {"eklenen_sonuc": 0, "guncellenen_sonuc": 0, "mukerrer_atlanilan": 0}
    doc_type = payload.get("tur") or "sonuc_listesi"
    yaris_adi = payload.get("musabaka_adi") or ""
    sehir = payload.get("sehir") or ""
    canli_yaris_id = payload.get("canli_yaris_id")
    event_id = payload.get("event_id")

    canli_yaris = None
    if canli_yaris_id:
        canli_yaris = CanliYaris.objects.filter(id=canli_yaris_id).first()

    if canli_yaris and canli_yaris.event:
        event = canli_yaris.event
    elif event_id:
        event = Event.objects.get(id=event_id)
    else:
        # Canlı yarışın benzersiz linkine özel yeni Event oluştur
        event = Event.objects.create(
            musabaka_adi=yaris_adi or "TYF Canlı Yarış",
            sehir=sehir,
            kaynak_turu="CANLI_TAKIP",
        )
        if canli_yaris:
            canli_yaris.event = event
            canli_yaris.save(update_fields=["event"])

    is_school = is_school_meet(event.musabaka_adi)
    dosya_adi = payload.get("dosya_adi") or "dosya.pdf"
    dosya_turu = "START_LISTESI" if doc_type == "start_listesi" else "SONUC_LISTESI"

    lookup_dosya = {"dosya_adi": dosya_adi}
    if canli_yaris:
        lookup_dosya["canli_yaris"] = canli_yaris
    else:
        lookup_dosya["event"] = event

    dosya_kaydi, _ = CanliYarisDosya.objects.update_or_create(
        **lookup_dosya,
        defaults={
            "event": event,
            "canli_yaris": canli_yaris,
            "dosya_url": payload.get("dosya_url"),
            "dosya_turu": dosya_turu,
            "yaris_no": str(payload.get("yaris_no") or ""),
            "gun": payload.get("gun"),
            "mesafe": payload.get("mesafe"),
            "stil": payload.get("stil"),
            "cinsiyet": payload.get("cinsiyet"),
            "yas_grubu": payload.get("yas_grubu"),
            "etag": payload.get("etag"),
            "last_modified": payload.get("last_modified"),
            "dosya_boyutu": payload.get("dosya_boyutu"),
            "durum": "ISLENDI",
        },
    )

    races = payload.get("yarismalar") or []
    touched_athlete_ids = set()
    if not races and (payload.get("mesafe") or payload.get("stil") or payload.get("sonuclar")):
        races = [{
            "yaris_no": payload.get("yaris_no"),
            "mesafe": payload.get("mesafe"),
            "stil": payload.get("stil"),
            "cinsiyet": payload.get("cinsiyet"),
            "yas_grubu": payload.get("yas_grubu"),
            "sonuclar": payload.get("sonuclar", []),
        }]

    course = detect_course(event.musabaka_adi or "")
    for race in races:
        mesafe = race.get("mesafe") or payload.get("mesafe")
        stil = race.get("stil") or payload.get("stil")
        cinsiyet = race.get("cinsiyet") or payload.get("cinsiyet")
        yas_grubu = race.get("yas_grubu") or payload.get("yas_grubu")

        raw_yaris_no = race.get("yaris_no") or payload.get("yaris_no") or ""
        yaris_no_str = ""
        if raw_yaris_no:
            m_yno = re.search(r'\d+', str(raw_yaris_no))
            if m_yno:
                yaris_no_str = m_yno.group()

        for s in race.get("sonuclar", []):
            raw_name = (s.get("ad_soyad") or s.get("sporcu") or "").strip()
            if not raw_name:
                continue

            # 1. (FD), (TK), (TD), ferdi vb. etiketleri temizle
            clean_name = clean_athlete_name_tags(raw_name)
            birth_year = s.get("dogum_yili")
            gender = cinsiyet or s.get("cinsiyet")
            raw_club = s.get("kulup") or ""
            clean_club_str = clean_club_name_tags(raw_club)
            club_is_masked = _is_masked_or_invalid_club(clean_club_str or raw_club)

            # 2. Sporcuyu bul veya 1-e-1 maskeli eşleştir
            match_res = match_athlete(clean_name, birth_year_or_date=birth_year, club=clean_club_str or raw_club, gender=gender)
            athlete = None
            if match_res.get("bulunan_id"):
                athlete = Sporcu.objects.filter(id=match_res["bulunan_id"]).first()

            if club_is_masked and athlete and athlete.birincil_kulup:
                club = athlete.birincil_kulup
            else:
                club_il = None if is_national_meet(event.musabaka_adi) else event.sehir
                club, _ = get_or_resolve_canonical_club(clean_club_str or raw_club, is_school=is_school, il=club_il)

            # 2b. Çoklu maskeli aday varsa çözümlenmiş kanonik kulüp üzerinden tekilleştir
            if not athlete and club and match_res.get("muhtemel_eslesmeler"):
                cand_ids = [m["id"] for m in match_res["muhtemel_eslesmeler"] if m.get("id")]
                if cand_ids:
                    from django.db.models import Q
                    club_cands = list(
                        Sporcu.objects.filter(id__in=cand_ids).filter(
                            Q(birincil_kulup=club) | Q(kulup_tarihcesi__kulup=club)
                        ).distinct()
                    )
                    if len(club_cands) == 1:
                        athlete = club_cands[0]

            if not athlete:
                if '*' in clean_name:
                    sp_target_name = f"Maskeli sporcu ({clean_name})"
                else:
                    sp_target_name = standardize_turkish_athlete_name(clean_name) or clean_name

                # get_or_create yerine filter().first() kullanarak MultipleObjectsReturned hatasını önle
                filter_kwargs = {"sporcu_adi": sp_target_name}
                if birth_year:
                    filter_kwargs["dogum_yili"] = birth_year
                if gender:
                    filter_kwargs["cinsiyet"] = gender

                athlete = Sporcu.objects.filter(**filter_kwargs).first()
                if not athlete and (birth_year or gender):
                    athlete = Sporcu.objects.filter(sporcu_adi=sp_target_name).first()

                # Aynı kulüp + doğum yılındaki uyumlu mevcut Maskeli sporcu kaydını yeniden kullan
                if not athlete and '*' in clean_name and club and birth_year:
                    db_masks = Sporcu.objects.filter(
                        sporcu_adi__startswith="Maskeli sporcu (",
                        birincil_kulup=club,
                        dogum_yili=birth_year,
                    )
                    compat = []
                    for m_sp in db_masks:
                        inner = m_sp.sporcu_adi[len("Maskeli sporcu ("):-1] if m_sp.sporcu_adi.endswith(")") else m_sp.sporcu_adi
                        ov = _masked_token_overlap(clean_name, inner)
                        if ov >= 2:
                            compat.append((ov, m_sp))
                    if len(compat) == 1:
                        athlete = compat[0][1]

                if not athlete:
                    athlete = Sporcu.objects.create(
                        sporcu_adi=sp_target_name,
                        dogum_yili=birth_year,
                        cinsiyet=gender,
                        birincil_kulup=club,
                    )

            if athlete and club and not athlete.birincil_kulup:
                athlete.birincil_kulup = club
                athlete.save(update_fields=["birincil_kulup"])

            seri = s.get("seri")
            kulvar = s.get("kulvar")
            derece = s.get("derece")
            sira = s.get("sira")
            puan = s.get("puan")
            durum_str = s.get("durum") or "NORMAL"

            derece_sn = _time_to_seconds(derece)

            fina = puan
            if (derece_sn or derece) and not fina:
                fina = calculate_fina_points(cinsiyet, mesafe, stil, derece_sn or derece, course)

            if doc_type == "start_listesi":
                defaults = {
                    "yaris_no": yaris_no_str,
                    "dosya_adi": dosya_adi,
                    "kulup": club,
                    "giris_derecesi": derece or s.get("giris_derecesi"),
                    "derece": "Bekleniyor",
                    "derece_saniye": None,
                    "sira": None,
                    "puan": None,
                    "seri": seri,
                    "kulvar": kulvar,
                    "canli_dosya": dosya_kaydi,
                    "kaynak_turu": "CANLI_START_LISTESI",
                }
            else:
                defaults = {
                    "yaris_no": yaris_no_str,
                    "dosya_adi": dosya_adi,
                    "kulup": club,
                    "derece": derece,
                    "derece_saniye": derece_sn,
                    "sira": sira,
                    "puan": fina,
                    "seri": seri,
                    "kulvar": kulvar,
                    "canli_dosya": dosya_kaydi,
                    "kaynak_turu": "CANLI_SONUC",
                }
                if s.get("giris_derecesi"):
                    defaults["giris_derecesi"] = s.get("giris_derecesi")

            if '*' in clean_name or '*' in raw_name:
                defaults["sporcu_maskeli"] = clean_name
            if durum_str and durum_str != "NORMAL":
                defaults["uyari_notu"] = durum_str

            lookup = {
                "event": event,
                "sporcu": athlete,
                "mesafe": mesafe,
                "stil": stil,
                "cinsiyet": cinsiyet,
            }
            if yaris_no_str:
                lookup["yaris_no"] = yaris_no_str
            if yas_grubu:
                lookup["yas_grubu"] = yas_grubu

            sonuc_obj = YarisSonucu.objects.filter(**lookup).first()
            if not sonuc_obj and yaris_no_str:
                fallback_lookup = {k: v for k, v in lookup.items() if k != "yaris_no"}
                sonuc_obj = YarisSonucu.objects.filter(**fallback_lookup).first()

            if sonuc_obj:
                if doc_type == "sonuc_listesi" or sonuc_obj.kaynak_turu == "CANLI_START_LISTESI":
                    for k, v in defaults.items():
                        setattr(sonuc_obj, k, v)
                    sonuc_obj.save()
                    if athlete and athlete.id:
                        touched_athlete_ids.add(athlete.id)
                    stats["guncellenen_sonuc"] += 1
                else:
                    stats["mukerrer_atlanilan"] += 1
            else:
                lookup.update(defaults)
                YarisSonucu.objects.create(**lookup)
                if athlete and athlete.id:
                    touched_athlete_ids.add(athlete.id)
                stats["eklenen_sonuc"] += 1

    if touched_athlete_ids:
        sync_event_athlete_clubs(event, touched_athlete_ids)

    dosya_kaydi.kayit_sayisi = stats["eklenen_sonuc"] + stats["guncellenen_sonuc"]
    dosya_kaydi.save(update_fields=["kayit_sayisi"])
    return stats


def process_single_meet_db(
    yaris: CanliYaris,
    client: genai.Client,
    model: str = DEFAULT_MODEL,
    limit: Optional[int] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Bir canlı yarışın tüm bekleyen PDF'lerini Gemini ile ayrıştırıp veritabanına yazar."""
    event_id = yaris.id
    event_url = yaris.canli_url
    stats = {
        "event_id": event_id,
        "musabaka_adi": yaris.musabaka_adi or "",
        "sehir": yaris.sehir or "",
        "tarih": yaris.tarih or "",
        "durum": "ISLENIYOR",
        "toplam_start_listesi": 0,
        "islenen_start_listesi": 0,
        "toplam_sonuc_listesi": 0,
        "islenen_sonuc_listesi": 0,
        "basarili": 0,
        "atlanilan": 0,
        "hatali": 0,
        "kalan_dosya": 0,
        "hatalar": [],
    }

    try:
        meet_title, city, date_str, start_date, end_date, all_pdf_urls = fetch_meet_pdf_urls(event_url, mode="all")
        if meet_title:
            stats["musabaka_adi"] = meet_title
        if city:
            stats["sehir"] = city
        if date_str or start_date:
            stats["tarih"] = date_str or start_date

        if not yaris.event_id and stats["musabaka_adi"]:
            # Canlı yarışın tekil linkine (URL) özel bağımsız Event kaydı oluştur
            event_obj = Event.objects.create(
                musabaka_adi=stats["musabaka_adi"],
                sehir=stats.get("sehir") or "",
                yaris_tarihi_baslangic=start_date or "",
                yaris_tarihi_bitis=end_date or "",
                yaris_tarihi_ham=date_str or "",
                kaynak_turu="CANLI_TAKIP",
            )
            yaris.event = event_obj
            yaris.save(update_fields=["event"])
        elif yaris.event_id and yaris.event:
            ev = yaris.event
            ev_dirty = []
            if stats["musabaka_adi"] and ev.musabaka_adi != stats["musabaka_adi"]:
                ev.musabaka_adi = stats["musabaka_adi"]
                ev_dirty.append("musabaka_adi")
            if stats.get("sehir") and not ev.sehir:
                ev.sehir = stats["sehir"]
                ev_dirty.append("sehir")
            if start_date and not ev.yaris_tarihi_baslangic:
                ev.yaris_tarihi_baslangic = start_date
                ev_dirty.append("yaris_tarihi_baslangic")
            if end_date and not ev.yaris_tarihi_bitis:
                ev.yaris_tarihi_bitis = end_date
                ev_dirty.append("yaris_tarihi_bitis")
            if ev_dirty:
                ev.save(update_fields=ev_dirty)

        start_urls = [u for u in all_pdf_urls if detect_pdf_type(u, b"") == "start_listesi"]
        result_urls = [u for u in all_pdf_urls if detect_pdf_type(u, b"") == "sonuc_listesi"]

        stats["toplam_start_listesi"] = len(start_urls)
        stats["toplam_sonuc_listesi"] = len(result_urls)

        # Otomatik Sıfırlama: Eğer force=True VEYA event'e bağlı yarış sonucu yoksa
        # ama eski CanliYarisDosya kayıtları varsa, dosya önbelleğini sıfırla ki tüm PDF'ler baştan işlensin!
        event_has_results = bool(yaris.event and YarisSonucu.objects.filter(event=yaris.event).exists())
        if force:
            logger.info(f"[*] #{yaris.id} ({yaris.musabaka_adi or yaris.canli_url}): Force devrede. Tüm dosyalar ve sonuçlar sıfırlanıyor...")
            if yaris.event:
                YarisSonucu.objects.filter(event=yaris.event).delete()
            CanliYarisDosya.objects.filter(canli_yaris=yaris).delete()
            yaris.islenen_start_listesi = 0
            yaris.islenen_sonuc_listesi = 0
            yaris.durum = "ISLENIYOR"
            yaris.save(update_fields=["islenen_start_listesi", "islenen_sonuc_listesi", "durum"])
        elif not event_has_results:
            if CanliYarisDosya.objects.filter(canli_yaris=yaris).exists():
                logger.info(f"[*] #{yaris.id} ({yaris.musabaka_adi or yaris.canli_url}): Sonuçlar boş/silinmiş. Dosya önbelleği sıfırlanıyor...")
                CanliYarisDosya.objects.filter(canli_yaris=yaris).delete()
                yaris.islenen_start_listesi = 0
                yaris.islenen_sonuc_listesi = 0
                yaris.durum = "ISLENIYOR"
                yaris.save(update_fields=["islenen_start_listesi", "islenen_sonuc_listesi", "durum"])

        known_files = fetch_known_files_db(yaris)
        remote_headers = fetch_remote_headers_map(all_pdf_urls)

        def is_file_unchanged(fname: str) -> bool:
            kf = known_files.get(fname)
            if not kf or kf.get("durum") != "ISLENDI":
                return False
            rh = remote_headers.get(fname) or {}
            known_etag = (kf.get("etag") or "").strip('"')
            remote_etag = (rh.get("etag") or "").strip('"')
            known_lm = (kf.get("last_modified") or "").strip()
            remote_lm = (rh.get("last_modified") or "").strip()

            if remote_etag and known_etag:
                return remote_etag == known_etag
            if remote_lm and known_lm:
                return remote_lm == known_lm
            return True

        pending_start_urls = [u for u in start_urls if not is_file_unchanged(clean_pdf_filename(u))]
        pending_result_urls = [u for u in result_urls if not is_file_unchanged(clean_pdf_filename(u))]

        stats["islenen_start_listesi"] = len(start_urls) - len(pending_start_urls)
        stats["islenen_sonuc_listesi"] = len(result_urls) - len(pending_result_urls)
        stats["atlanilan"] = stats["islenen_start_listesi"] + stats["islenen_sonuc_listesi"]

        pending_queue = (
            [("start_listesi", u) for u in pending_start_urls]
            + [("sonuc_listesi", u) for u in pending_result_urls]
        )

        logger.info(
            f"[*] #{yaris.id} ({stats['musabaka_adi'] or yaris.canli_url}): "
            f"Toplam PDF: {len(all_pdf_urls)} (Start: {len(start_urls)}, Sonuç: {len(result_urls)}) | "
            f"İşlenecek: {len(pending_queue)} (Atlanılan: {stats['atlanilan']})"
        )

        if not all_pdf_urls:
            logger.warning(
                f"[!] #{yaris.id}: '{event_url}' sayfasında hiçbir PDF linki bulunamadı! "
                f"Lütfen linkin doğru TYF canlı yarış adresi olduğunu kontrol edin."
            )

        if not pending_queue:
            stats["kalan_dosya"] = 0
            if is_meet_truly_completed(yaris, kalan_dosya=0, hatalar=[]):
                stats["durum"] = "TAMAMLANDI"
            else:
                stats["durum"] = "ISLENIYOR"
            update_meet_status_db(yaris, stats)
            return stats

        from sonuclar.fcm_service import get_race_notify_key

        already_notified_races = {
            get_race_notify_key(
                yaris_no=d.yaris_no,
                cinsiyet=d.cinsiyet,
                mesafe=d.mesafe,
                stil=d.stil,
                dosya_adi=d.dosya_adi,
            )
            for d in CanliYarisDosya.objects.filter(
                canli_yaris=yaris,
                dosya_turu="SONUC_LISTESI",
                durum="ISLENDI",
                kayit_sayisi__gt=0,
            )
        }
        current_batch = pending_queue[:limit] if limit else pending_queue
        batch_new_result_files = 0
        batch_new_results = 0
        batch_result_filenames: List[str] = []
        for doc_type, pdf_url in current_batch:
            filename = clean_pdf_filename(pdf_url)
            try:
                pdf_bytes, meta = download_file_with_meta(pdf_url)
                logger.info(f"  [>] {filename} ayrıştırılıyor ({doc_type})...")
                parsed = parse_meet_pdf(
                    pdf_bytes,
                    client,
                    pdf_url=pdf_url,
                    model=model,
                )
                parsed["tur"] = doc_type
                parsed["musabaka_adi"] = stats["musabaka_adi"]
                parsed["sehir"] = stats["sehir"]
                parsed["tarih"] = stats["tarih"]
                parsed["canli_yaris_id"] = event_id
                parsed["dosya_adi"] = filename
                parsed["dosya_url"] = pdf_url
                parsed["etag"] = meta.get("etag")
                parsed["last_modified"] = meta.get("last_modified")
                parsed["dosya_boyutu"] = meta.get("dosya_boyutu")

                max_retries = 5
                db_stats = {}
                for attempt in range(max_retries):
                    try:
                        with transaction.atomic():
                            db_stats = _process_single_race_payload(parsed)
                        break
                    except Exception as db_exc:
                        if "locked" in str(db_exc).lower() and attempt < max_retries - 1:
                            wait_time = (attempt + 1) * 2
                            logger.warning(
                                f"  [!] Veritabanı kilitli ({db_exc}), {wait_time}s beklenip tekrar denenecek "
                                f"({attempt+1}/{max_retries})..."
                            )
                            time.sleep(wait_time)
                        else:
                            raise

                stats["basarili"] += 1
                if doc_type == "start_listesi":
                    stats["islenen_start_listesi"] += 1
                else:
                    stats["islenen_sonuc_listesi"] += 1
                    race_key = get_race_notify_key(
                        yaris_no=parsed.get("yaris_no"),
                        cinsiyet=parsed.get("cinsiyet"),
                        mesafe=parsed.get("mesafe"),
                        stil=parsed.get("stil"),
                        dosya_adi=filename,
                    )
                    eklenen_sonuc = int(db_stats.get("eklenen_sonuc", 0) or 0)
                    if eklenen_sonuc > 0 and race_key not in already_notified_races:
                        batch_new_result_files += 1
                        batch_new_results += eklenen_sonuc
                        batch_result_filenames.append(filename)
                        already_notified_races.add(race_key)

                update_meet_status_db(yaris, {
                    "durum": "ISLENIYOR",
                    "toplam_start_listesi": stats["toplam_start_listesi"],
                    "islenen_start_listesi": stats["islenen_start_listesi"],
                    "toplam_sonuc_listesi": stats["toplam_sonuc_listesi"],
                    "islenen_sonuc_listesi": stats["islenen_sonuc_listesi"],
                    "eklenen_kayit_sayisi": (yaris.eklenen_kayit_sayisi or 0) + db_stats.get("eklenen_sonuc", 0),
                })
                logger.info(f"  [+] {filename} kaydedildi ({db_stats.get('eklenen_sonuc', 0)} sporcu eklendi).")
                time.sleep(3)

            except Exception as e:
                err = f"{filename} ({doc_type}): {str(e)}"
                logger.error(f"  [!] Hata: {err}")
                stats["hatali"] += 1
                stats["hatalar"].append(err)

        stats["kalan_dosya"] = len(pending_queue) - len(current_batch)

    except Exception as e:
        err = f"Genel Tarama Hatası ({event_url}): {str(e)}"
        logger.error(f"[!] {err}")
        stats["hatali"] += 1
        stats["hatalar"].append(err)

    if stats.get("kalan_dosya", 0) > 0:
        stats["durum"] = "ISLENIYOR"
    elif stats["hatali"] > 0:
        stats["durum"] = "ISLENIYOR" if (stats["basarili"] + stats["atlanilan"]) > 0 else "HATA"
    else:
        if is_meet_truly_completed(yaris, kalan_dosya=0, hatalar=stats.get("hatalar")):
            stats["durum"] = "TAMAMLANDI"
        else:
            stats["durum"] = "ISLENIYOR"

    update_meet_status_db(yaris, stats)

    if locals().get("batch_new_result_files", 0) > 0:
        try:
            from sonuclar.fcm_service import (
                build_live_result_notification_body,
                send_live_meet_notification,
            )

            meet_title = (
                (stats.get("musabaka_adi") or "").strip()
                or (yaris.musabaka_adi or "").strip()
                or "Canlı Yarış Güncellemesi"
            )
            body_text, single_yaris_no = build_live_result_notification_body(
                yaris,
                batch_result_filenames,
                added_count=batch_new_results,
            )
            extra = {"yaris_no": single_yaris_no} if single_yaris_no else None
            send_live_meet_notification(
                live_meet_id=yaris.id,
                title=meet_title,
                body=body_text,
                extra_data=extra,
            )
        except Exception as fcm_exc:
            logger.warning(f"[!] FCM bildirim tetiklenemedi: {fcm_exc}")

    return stats


def discover_new_meets_db() -> int:
    """TYF merkezi canlı sonuç sayfasını tarayıp yeni yarışları veritabanına ekler."""
    logger.info(f"TYF merkezi canlı sonuç sayfası taranıyor: {TYF_CANLI_SONUC_URL}")
    added_count = 0
    try:
        res = get_http_session().get(TYF_CANLI_SONUC_URL, timeout=12)
        if res.status_code != 200:
            return 0
        soup = BeautifulSoup(res.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if "canli.tyf.gov.tr" in href or "/cs-" in href:
                if href.startswith("/"):
                    href = urljoin("https://canli.tyf.gov.tr", href)
                elif not href.startswith("http"):
                    href = "https://" + href

                title = a.get_text(strip=True)
                title = re.sub(r"\s*-\s*SPLASH\s+Meet\s+Manager\s*\d*", "", title, flags=re.IGNORECASE).strip()

                _, created = CanliYaris.objects.get_or_create(
                    canli_url=href,
                    defaults={
                        "musabaka_adi": title or "TYF Canlı Yarış",
                        "durum": "BEKLIYOR",
                    },
                )
                if created:
                    added_count += 1
                    logger.info(f"[+] Yeni canlı yarış keşfedildi: {title or href}")
    except Exception as e:
        logger.warning(f"Keşif hatası: {e}")
    return added_count


# ==============================================================================
# 6. SERVİS 1: SAATLİK CRON ORKESTRATÖRÜ
# ==============================================================================

def run_cron_orchestrator(kesfet: bool = False) -> None:
    now = get_current_tr_time()
    logger.info(f"=== [Servis 1: Saatlik Cron Kontrolü Başladı] (Saat: {now.strftime('%H:%M:%S')}) ===")

    if not is_within_working_hours(start_hour=8, end_hour=19):
        logger.info(f"[*] Şu an saat {now.strftime('%H:%M')}. Çalışma saatleri dışındayız (08:00 - 19:00). İşlem yapılmadı.")
        return

    if kesfet:
        logger.info("[*] TYF sayfalarından yeni yarış keşfi yapılıyor...")
        added = discover_new_meets_db()
        logger.info(f"[*] Keşif tamamlandı ({added} yeni yarış eklendi).")

    # Erken TAMAMLANDI işaretlenmiş çok günlük devam eden yarışları tekrar aç
    today_iso = now.date().isoformat()
    for done_y in CanliYaris.objects.filter(durum="TAMAMLANDI").select_related("event"):
        if not is_meet_truly_completed(done_y):
            ev = done_y.event
            end_iso = (ev.yaris_tarihi_bitis or ev.yaris_tarihi_baslangic or "") if ev else ""
            if not end_iso and done_y.tarih:
                p_s, p_e = parse_tr_date_range(done_y.tarih)
                end_iso = p_e or p_s
            if (end_iso and today_iso <= end_iso) or (
                done_y.toplam_start_listesi and done_y.islenen_sonuc_listesi < done_y.toplam_start_listesi
            ):
                done_y.durum = "ISLENIYOR"
                done_y.save(update_fields=["durum"])
                logger.info(f"[↻] #{done_y.id} ({done_y.musabaka_adi or done_y.canli_url}) devam eden yarış olduğu için ISLENIYOR yapıldı.")

    qs = CanliYaris.objects.filter(
        Q(durum="ISLENIYOR") | Q(durum="BEKLIYOR")
    ).order_by("-olusturulma_tarihi")

    active_meets = []
    for y in qs:
        should_run, reason = should_scan_meet_db(y)
        logger.info(f"[*] Karar Motoru (#{y.id} {y.musabaka_adi or y.canli_url}): {reason}")
        if should_run:
            active_meets.append(y)

    if not active_meets:
        logger.info("[*] Takipte olan veya taranması gereken aktif canlı yarış bulunmadı. Çıkılıyor.")
        return

    running_pid = get_running_daemon_pid()
    if running_pid:
        logger.info(f"[+] 2. Servis (Canlı Takipçi) zaten aktif çalışıyor (PID: {running_pid}). Müdahale edilmedi.")
        return

    logger.info(f"[*] {len(active_meets)} aktif yarış için 2. Servis (Canlı Takipçi) uyandırılıyor...")
    proc_pid = start_daemon_background()
    if proc_pid:
        logger.info(f"[+] 2. Servis başarıyla başlatıldı (PID: {proc_pid}).")
    else:
        logger.error("[!] 2. Servis başlatılamadı!")


# ==============================================================================
# 7. SERVİS 2: 10 SANİYELİK CANLI TAKİP DÖNGÜSÜ (DAEMON)
# ==============================================================================

def _signal_handler(signum, _frame):
    global SHUTDOWN_SIGNAL_RECEIVED
    logger.info(f"[*] Kapanma sinyali alındı ({signum}). Servis nazikçe durduruluyor...")
    SHUTDOWN_SIGNAL_RECEIVED = True


def run_daemon_worker(poll_interval: int = 10, model: str = DEFAULT_MODEL) -> None:
    global SHUTDOWN_SIGNAL_RECEIVED
    if not acquire_daemon_lock():
        existing_pid = get_running_daemon_pid()
        logger.warning(f"[!] 2. Servis zaten çalışıyor (PID: {existing_pid}). İkinci bir kopya açılamaz.")
        return

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _signal_handler)

    logger.info(f"=== [Servis 2: Canlı Takipçi Başlatıldı] (PID: {os.getpid()}, Aralık: {poll_interval} sn) ===")
    try:
        client = get_gemini_client()
    except Exception as e:
        logger.error(f"[!] Gemini istemcisi başlatılamadı: {e}")
        release_daemon_lock()
        return

    try:
        while not SHUTDOWN_SIGNAL_RECEIVED:
            now = get_current_tr_time()

            if now.hour >= 19 or now.hour < 8:
                logger.info(f"[*] Saat {now.strftime('%H:%M:%S')} - Saat 19:00 sınırı aşıldı. Günlük canlı takip oturumu güvenle sonlandırılıyor.")
                break

            # Hem ISLENIYOR olanları hem de BEKLIYOR durumunda olup bugün yarış günü olanları topla
            active_meets_dict = {m.id: m for m in CanliYaris.objects.filter(durum="ISLENIYOR").order_by("id")}
            pending_meets = list(CanliYaris.objects.filter(durum="BEKLIYOR").order_by("id"))
            for p in pending_meets:
                should_run, _ = should_scan_meet_db(p, today=now.date())
                if should_run:
                    p.durum = "ISLENIYOR"
                    p.save(update_fields=["durum"])
                    active_meets_dict[p.id] = p

            active_meets = list(active_meets_dict.values())
            if not active_meets:
                logger.info("[*] Takip edilecek aktif canlı yarış kalmadı. Servis kendini kapatıyor.")
                break

            for yaris in active_meets:
                if SHUTDOWN_SIGNAL_RECEIVED:
                    break
                try:
                    stats = process_single_meet_db(
                        yaris=yaris,
                        client=client,
                        model=model,
                    )
                    if stats.get("basarili", 0) > 0:
                        logger.info(
                            f"[+] #{yaris.id} ({yaris.musabaka_adi or yaris.canli_url}): "
                            f"{stats['basarili']} yeni dosya işlendi, durum={stats['durum']}"
                        )
                except Exception as e:
                    logger.error(f"[!] Yarış #{yaris.id} taranırken hata: {e}")

            for _ in range(poll_interval):
                if SHUTDOWN_SIGNAL_RECEIVED:
                    break
                time.sleep(1)

    except Exception as e:
        logger.error(f"[!] Daemon döngüsünde beklenmeyen hata: {e}", exc_info=True)
    finally:
        release_daemon_lock()
        logger.info("=== [Servis 2: Canlı Takipçi Güvenle Kapandı] ===")


# ==============================================================================
# 8. CLI VE YARDIMCI GİRİŞ NOKTALARI
# ==============================================================================

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="TYF Canlı Yarış Takip ve Ayrıştırma Motoru (live_engine)")
    parser.add_argument("--cron", action="store_true", help="1. Servis: Saatlik cron orkestratörünü çalıştır")
    parser.add_argument("--daemon", action="store_true", help="2. Servis: 10 saniyelik canlı takipçi döngüsünü başlat")
    parser.add_argument("--kesfet", action="store_true", help="TYF sayfalarından yeni yarışları keşfet")
    parser.add_argument("--durdur", action="store_true", help="Çalışan 2. Servisi (daemon) durdur")
    parser.add_argument("--durum", action="store_true", help="Canlı takipçi servisinin durumunu kontrol et")
    parser.add_argument("--id", type=int, default=None, help="Belirli bir yarış ID'sini anında tek seferlik tara")
    parser.add_argument("--force", action="store_true", help="Eski dosya önbelleğini sıfırla ve tüm PDF'leri baştan tara")
    parser.add_argument("--aralik", type=int, default=10, help="Daemon döngü aralığı (saniye, varsayılan: 10)")
    parser.add_argument("--model", type=str, default=DEFAULT_MODEL, help="Gemini model adı")

    args = parser.parse_args()

    if args.durdur:
        stop_daemon()
    elif args.durum:
        pid = get_running_daemon_pid()
        if pid:
            print(f"[+] 2. Servis (Canlı Takipçi) AKTİF çalışıyor. PID: {pid}")
        else:
            print("[-] 2. Servis (Canlı Takipçi) şu anda ÇALIŞMIYOR.")
    elif args.cron:
        run_cron_orchestrator(kesfet=args.kesfet)
    elif args.daemon:
        run_daemon_worker(poll_interval=args.aralik, model=args.model)
    elif args.id:
        y = CanliYaris.objects.filter(id=args.id).first()
        if not y:
            print(f"[!] ID {args.id} olan canlı yarış bulunamadı.")
            sys.exit(1)
        cl = get_gemini_client()
        st = process_single_meet_db(y, cl, model=args.model, force=args.force)
        print(f"[+] Sonuç: {st}")
    else:
        run_cron_orchestrator(kesfet=args.kesfet)
