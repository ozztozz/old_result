# -*- coding: utf-8 -*-
"""
field_parser.py
===============
Katman 3: Sınıflandırılmış PDF satırlarından (VisualLine) koordinat + regex + bağlam
kullanarak Event, Race, ResultRow ve SplitRow alanlarını çıkarır.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from .layout_extractor import VisualLine, WordToken

RE_TIME_TOKEN = re.compile(r"^(?:(\d{1,2}):)?(\d{2})[.,:](\d{2})$")
RE_KS_TOKEN = re.compile(r"^(\d{1,2})/(\d{1,2})$")
RE_RANK_TOKEN = re.compile(r"^(\d{1,3})\.?$")
RE_YEAR_4 = re.compile(r"^(19\d\d|20[0-2]\d)$")
RE_YEAR_2 = re.compile(r"^(\d{2})$")
RE_TAG = re.compile(r"\((?:Tk|Td|Fd|YK)\)", re.I)
RE_SPLIT_PAIR = re.compile(r"(\d{2,4})\s*m\s*:\s*((?:\d{1,2}:)?\d{2}[.,]\d{2})", re.I)

STATUS_MAP = {
    "dsq": "DSQ",
    "dq": "DSQ",
    "disk": "DSQ",
    "disk.": "DSQ",
    "diskalifiye": "DSQ",
    "dns": "DNS",
    "dnf": "DNF",
    "terk": "DNF",
    "exh": "EXH",
}

STIL_NORMALIZE = {
    "serbest": "Serbest",
    "free": "Serbest",
    "freestyle": "Serbest",
    "sirtustu": "Sırtüstü",
    "sırtüstü": "Sırtüstü",
    "sirt": "Sırtüstü",
    "back": "Sırtüstü",
    "backstroke": "Sırtüstü",
    "kurbagalama": "Kurbağalama",
    "kurbağalama": "Kurbağalama",
    "kurbaga": "Kurbağalama",
    "breast": "Kurbağalama",
    "breaststroke": "Kurbağalama",
    "kelebek": "Kelebek",
    "fly": "Kelebek",
    "butterfly": "Kelebek",
    "karisik": "Karışık",
    "karışık": "Karışık",
    "medley": "Karışık",
    "im": "Karışık",
}

CINSIYET_NORMALIZE = {
    "erkekler": "Erkek",
    "erkek": "Erkek",
    "men": "Erkek",
    "boys": "Erkek",
    "kızlar": "Kadın",
    "kizlar": "Kadın",
    "kadınlar": "Kadın",
    "kadinlar": "Kadın",
    "bayanlar": "Kadın",
    "bayan": "Kadın",
    "women": "Kadın",
    "girls": "Kadın",
    "karışık": "Karışık",
    "karisik": "Karışık",
    "karma": "Karışık",
    "mixed": "Karışık",
    "mix": "Karışık",
}

MONTHS_TR = {
    "ocak": 1, "subat": 2, "şubat": 2, "mart": 3, "nisan": 4, "mayis": 5, "mayıs": 5,
    "haziran": 6, "temmuz": 7, "agustos": 8, "ağustos": 8, "eylul": 9, "eylül": 9,
    "ekim": 10, "kasim": 11, "kasım": 11, "aralik": 12, "aralık": 12,
}


def time_to_seconds(t_str: Optional[str]) -> Optional[float]:
    if not t_str:
        return None
    s = t_str.strip().replace(",", ".")
    m = RE_TIME_TOKEN.match(s)
    if not m:
        return None
    mins = int(m.group(1)) if m.group(1) else 0
    secs = int(m.group(2))
    cs = int(m.group(3))
    if secs >= 60:
        return None
    return round(mins * 60.0 + secs + cs / 100.0, 2)


def normalize_time_str(t_str: str) -> str:
    s = t_str.strip().replace(",", ".")
    m = RE_TIME_TOKEN.match(s)
    if not m:
        return s
    mins = m.group(1)
    secs = m.group(2)
    cs = m.group(3)
    return f"{int(mins)}:{secs}.{cs}" if mins else f"{secs}.{cs}"


def parse_event_meta(meta_lines: List[VisualLine], fallback_filename: str = "") -> Dict[str, Any]:
    """EVENT_META satırlarından müsabaka adı, şehir, tarih ve havuz bilgisini çıkarır."""
    texts = [ln.compact_text for ln in meta_lines if ln.compact_text]
    joined = " | ".join(texts)

    # Havuz (25m / 50m)
    havuz = None
    if re.search(r"\b25\s*m\b|k[ıi]sa\s*kulvar", joined, re.I):
        havuz = "25m"
    elif re.search(r"\b50\s*m\b|uzun\s*kulvar", joined, re.I):
        havuz = "50m"

    # Tarih çıkarımı (örn: 16. - 17.1.2019 veya 25-29 ARALIK 2007 veya 28.10.2018)
    yaris_tarihi_ham = ""
    start_iso = None
    end_iso = None

    m_range = re.search(r"(\d{1,2})\.?\s*[-–]\s*(\d{1,2})\.(\d{1,2})\.((?:19|20)\d{2})", joined)
    if m_range:
        d1, d2, mo, yr = int(m_range.group(1)), int(m_range.group(2)), int(m_range.group(3)), int(m_range.group(4))
        yaris_tarihi_ham = m_range.group(0)
        start_iso = f"{yr:04d}-{mo:02d}-{d1:02d}"
        end_iso = f"{yr:04d}-{mo:02d}-{d2:02d}"
    else:
        m_single = re.search(r"(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d{2})", joined)
        if m_single:
            d, mo, yr = int(m_single.group(1)), int(m_single.group(2)), int(m_single.group(3))
            yaris_tarihi_ham = m_single.group(0)
            start_iso = f"{yr:04d}-{mo:02d}-{d:02d}"
            end_iso = start_iso
        else:
            m_tr = re.search(
                r"(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?\.?\s+([A-Za-zçğıöşüÇĞİÖŞÜ]+)\s+((?:19|20)\d{2})",
                joined,
            )
            if m_tr:
                mo = MONTHS_TR.get(m_tr.group(3).lower())
                if mo:
                    d1 = int(m_tr.group(1))
                    d2 = int(m_tr.group(2)) if m_tr.group(2) else d1
                    yr = int(m_tr.group(4))
                    yaris_tarihi_ham = m_tr.group(0)
                    start_iso = f"{yr:04d}-{mo:02d}-{d1:02d}"
                    end_iso = f"{yr:04d}-{mo:02d}-{d2:02d}"

    # Şehir (genellikle "ADANA, 28.10.2018" veya "İSTANBUL" biçiminde)
    from ..sqlite_tr import _TURKIYE_ILLERI, normalize_il_adi

    valid_cities = set(_TURKIYE_ILLERI)
    sehir = None
    for t in texts:
        m_city = re.match(r"^([A-ZÇĞİÖŞÜa-zçğıöşü\s]{3,35}),\s*\d", t)
        if m_city:
            cand = normalize_il_adi(m_city.group(1))
            if cand in valid_cities:
                sehir = cand
                break
    if not sehir:
        for t in texts:
            cand = normalize_il_adi(t)
            if cand in valid_cities:
                sehir = cand
                break

    # Müsabaka adı: tarih/seans/sayfa olmayan ilk anlamlı başlık satırı
    musabaka_adi = ""
    for t in texts:
        tl = t.lower()
        if any(k in tl for k in ("sayfa", "splash", "registered", "seans", "yarış", "sonuçlar")):
            continue
        if re.match(r"^[\d\s./-]+$", t):
            continue
        if len(t) >= 8:
            musabaka_adi = t
            break
    if not musabaka_adi:
        musabaka_adi = fallback_filename

    return {
        "musabaka_adi": musabaka_adi[:500],
        "sehir": sehir,
        "yaris_tarihi_ham": yaris_tarihi_ham[:100],
        "yaris_tarihi_baslangic": start_iso,
        "yaris_tarihi_bitis": end_iso,
        "havuz": havuz,
    }


def parse_race_header(lines: List[VisualLine]) -> Dict[str, Any]:
    """Bir veya ardışık RACE_HEADER satırlarından yarış no, cinsiyet, mesafe, stil, yaş grubu çıkarır."""
    joined = " | ".join(ln.compact_text for ln in lines)

    yaris_no = None
    m_y = re.search(r"\bYar[ıi][şs]\s+(\d+[A-Za-z]?)\b", joined, re.I)
    if m_y:
        yaris_no = m_y.group(1)

    cinsiyet = None
    for k, v in CINSIYET_NORMALIZE.items():
        if re.search(rf"\b{re.escape(k)}\b", joined, re.I):
            cinsiyet = v
            break

    mesafe = None
    bayrak = False
    m_relay = re.search(r"\b(\d+)\s*x\s*(\d+)\s*m\b", joined, re.I)
    if m_relay:
        mesafe = int(m_relay.group(1)) * int(m_relay.group(2))
        bayrak = True
    else:
        m_dist = re.search(r"\b(25|50|100|200|400|800|1500)\s*m(?:\b|(?=[A-Za-zçğıöşüÇĞİÖŞÜ]))", joined, re.I)
        if m_dist:
            mesafe = int(m_dist.group(1))

    stil = None
    for k, v in STIL_NORMALIZE.items():
        if re.search(rf"(?:\b|(?<=m)){re.escape(k)}\b", joined, re.I):
            stil = v
            break

    # "Kızlar, 200 Kurbağa/Breast" gibi 'm' harfi olmayan başlıklar için
    if mesafe is None and stil is not None:
        m_dist_nom = re.search(r"\b(25|50|100|200|400|800|1500)\b", joined)
        if m_dist_nom:
            mesafe = int(m_dist_nom.group(1))

    yas_grubu = None
    m_age = re.search(
        r"(\d+\s*[-–]\s*\d+\s*ya[şs](?:lar[ıi]\s*aras[ıi])?|\d+\+?\s*ya[şs](?:\s*ve\s*[üu]zeri)?|a[çc][ıi]k\s*ya[şs]|gen[çc]ler|y[ıi]ld[ıi]zlar|minikler)",
        joined,
        re.I,
    )
    if m_age:
        yas_grubu = m_age.group(1).strip()

    return {
        "yaris_no": yaris_no,
        "cinsiyet": cinsiyet,
        "mesafe": mesafe,
        "stil": stil,
        "yas_grubu": yas_grubu,
        "bayrak": bayrak,
    }


def parse_split_line(vl: VisualLine) -> Dict[str, str]:
    """'50m: 34.08  100m: 1:11.20' satırını { '50m': '34.08', ... } sözlüğüne dönüştürür."""
    splits: Dict[str, str] = {}
    for m in RE_SPLIT_PAIR.finditer(vl.compact_text):
        dist_key = f"{m.group(1)}m"
        splits[dist_key] = normalize_time_str(m.group(2))
    return splits


RE_LEGACY_CODE = re.compile(r"^(25|50|100|200|400|800|1500)([A-ZÇĞİÖŞÜ]{2,7})$")

LEGACY_STIL_PREFIXES = [
    ("KLB", "Kelebek"), ("FK", "Kelebek"), ("KE", "Kelebek"), ("KL", "Kelebek"),
    ("KRB", "Kurbağalama"), ("KB", "Kurbağalama"), ("KU", "Kurbağalama"),
    ("SRT", "Sırtüstü"), ("SI", "Sırtüstü"), ("SY", "Sırtüstü"),
    ("KRS", "Karışık"), ("KR", "Karışık"), ("KA", "Karışık"), ("IM", "Karışık"),
    ("SRB", "Serbest"), ("SE", "Serbest"), ("SR", "Serbest"),
]


def _decode_legacy_event_code(code: str) -> Optional[Tuple[int, Optional[str], Optional[str]]]:
    m = RE_LEGACY_CODE.match(code.strip().upper())
    if not m:
        return None
    mesafe = int(m.group(1))
    rest = m.group(2)
    stil = None
    cinsiyet = None
    for pref, st_name in LEGACY_STIL_PREFIXES:
        if rest.startswith(pref):
            stil = st_name
            rem = rest[len(pref):]
            if rem in ("BN", "K", "B", "BAYAN"):
                cinsiyet = "Kadın"
            elif rem in ("ER", "E", "BY", "BAY"):
                cinsiyet = "Erkek"
            break
    return mesafe, stil, cinsiyet


def _parse_legacy_inline_row(vl: VisualLine, event_year: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """2003-2010 TYF satır içi yarış kodlu (100KLBBN / 100FKBN / 200SRB) satırları ayrıştırır."""
    tokens = vl.compact_text.split()
    if len(tokens) < 5:
        return None
    decoded = _decode_legacy_event_code(tokens[0])
    if decoded is None:
        return None
    mesafe, stil, code_gender = decoded

    # Zaman ve durum kontrolü
    zaman_kontrolu = "GEÇERLİ"
    derece = None
    derece_saniye = None
    time_idx = -1
    for idx, tok in enumerate(tokens):
        tl = tok.lower().rstrip(".")
        if tl in STATUS_MAP:
            zaman_kontrolu = STATUS_MAP[tl]
            derece = zaman_kontrolu
            time_idx = idx
            break
        cand = tok.replace(",", ".")
        if RE_TIME_TOKEN.match(cand):
            derece = normalize_time_str(cand)
            derece_saniye = time_to_seconds(derece)
            time_idx = idx
            break

    if time_idx < 3:
        return None

    # Sol tarafta yaş/yıl ve sıra ('1-', '1 -', '2-') bul
    idx = 1
    yas_grubu = None
    dogum_yili = None
    cinsiyet = code_gender
    sira = None

    while idx < time_idx:
        tok = tokens[idx]
        if tok == "-" and sira is not None:
            idx += 1
            break
        m_rk = re.match(r"^(\d{1,3})[-.]?$", tok)
        if m_rk and idx + 1 < time_idx and tokens[idx + 1] == "-":
            sira = m_rk.group(1)
            idx += 2
            break
        if re.match(r"^(\d{1,3})-$", tok):
            sira = tok[:-1]
            idx += 1
            break
        if RE_YEAR_4.match(tok):
            dogum_yili = int(tok)
        elif tok.isdigit() and 6 <= int(tok) <= 20:
            yas_grubu = f"{tok} yaş"
            if event_year:
                dogum_yili = event_year - int(tok)
        elif tok.upper() in ("BAYAN", "KIZ"):
            cinsiyet = "Kadın"
        elif tok.upper() in ("ERKEK", "BAY"):
            cinsiyet = "Erkek"
        idx += 1

    # İsim ve kulübü chunk x-koordinatlarından ayır
    name_club_tokens = [t for t in vl.tokens if t.x0 >= vl.tokens[min(idx, len(vl.tokens) - 1)].x0 - 1.0]
    # time_idx öncesindeki visual token'ları al
    pre_time_text = " ".join(tokens[idx:time_idx]).strip()
    if not pre_time_text:
        return None

    # Görsel boşlukla ayrılmış parçalar
    mid_chunks: List[str] = []
    if idx < time_idx:
        # tokens[idx:time_idx] metnini vl.text içindeki çift boşluktan böl
        seg_words = tokens[idx:time_idx]
        # Basitçe vl.text içinde seg_words'ün ilk geçtiği yerden kes
        joined_seg = " ".join(seg_words)
        # Eğer iki kelime arasında büyük boşluk varsa ilk büyük boşluk isim|kulüp sınırıdır
        raw_split = re.split(r"\s{2,}", vl.text)
        # Sadece seg_words içeren parçaları bul
        matched_parts = [p.strip() for p in raw_split if any(w in p for w in seg_words[:1])]
        mid_chunks = [p.strip() for p in raw_split if p.strip()]

    # Sağdaki metadata: 1995Bayan / ER1990 / puan
    puan = None
    for tok in tokens[time_idx + 1 :]:
        m_bg = re.search(r"((?:19|20)\d{2})(Bayan|Erkek|Bay)?", tok, re.I)
        if m_bg:
            dogum_yili = int(m_bg.group(1))
            if m_bg.group(2):
                g = m_bg.group(2).lower()
                cinsiyet = "Kadın" if g == "bayan" else "Erkek"
            continue
        m_eb = re.match(r"^(ER|BN|BY)((?:19|20)\d{2})(\d{2,4})?$", tok, re.I)
        if m_eb:
            cinsiyet = "Kadın" if m_eb.group(1).upper() == "BN" else "Erkek"
            dogum_yili = int(m_eb.group(2))
            if m_eb.group(3) and m_eb.group(3).isdigit():
                p_val = int(m_eb.group(3))
                if 1 <= p_val <= 1200:
                    puan = p_val
            continue
        if tok.isdigit() and 1 <= int(tok) <= 1200 and puan is None:
            puan = int(tok)

    # İsim & kulüp ayrımı: chunk bazlı (vl.tokens üzerinde idx..time_idx arası x-boşluğu)
    # token indekslerini hizalamak için vl.tokens ile tokens aynıdır (whitespace split)
    if len(vl.tokens) == len(tokens) and idx < time_idx:
        sub_toks = vl.tokens[idx:time_idx]
        best_gap_i = -1
        best_gap = 0.0
        for k in range(len(sub_toks) - 1):
            g = sub_toks[k + 1].x0 - sub_toks[k].x1
            if g > best_gap:
                best_gap = g
                best_gap_i = k
        if best_gap > 8.0 and best_gap_i >= 0:
            raw_name = " ".join(t.text for t in sub_toks[: best_gap_i + 1])
            raw_club = " ".join(t.text for t in sub_toks[best_gap_i + 1 :])
        else:
            raw_name = " ".join(tokens[idx : min(idx + 2, time_idx)])
            raw_club = " ".join(tokens[min(idx + 2, time_idx) : time_idx])
    else:
        raw_name = " ".join(tokens[idx : min(idx + 2, time_idx)])
        raw_club = " ".join(tokens[min(idx + 2, time_idx) : time_idx])

    raw_name = raw_name.strip(" -|")
    raw_club = raw_club.strip(" -|")
    if not raw_name or len(raw_name) < 2:
        return None

    return {
        "sira": sira,
        "kulvar": None,
        "seri": None,
        "sporcu_adi": raw_name,
        "sporcu_maskeli": None,
        "sporcu_ham": raw_name,
        "sporcu_yas": str(dogum_yili) if dogum_yili else None,
        "dogum_yili": dogum_yili,
        "hesaplanan_yas": (event_year - dogum_yili) if (event_year and dogum_yili) else None,
        "kulup_adi": raw_club,
        "derece": derece,
        "derece_saniye": derece_saniye,
        "puan": puan,
        "zaman_kontrolu": zaman_kontrolu,
        "beraberlik_mi": "Hayır",
        "sayfa_no": vl.page_no,
        "satir_no": vl.line_no,
        "ham_satir": vl.text,
        "_inline_mesafe": mesafe,
        "_inline_stil": stil,
        "_inline_cinsiyet": cinsiyet,
        "_inline_yas_grubu": yas_grubu,
    }


def _extract_year_value(tok: str) -> Optional[Tuple[str, Optional[int]]]:
    """2 veya 4 haneli yıl/yaş token'ını (ham_metin, 4_haneli_dogum_yili) olarak döner."""
    if RE_YEAR_4.match(tok):
        yr = int(tok)
        return tok, yr
    if RE_YEAR_2.match(tok):
        val = int(tok)
        yr = (2000 + val) if val <= 26 else (1900 + val)
        return tok, yr
    return None


def parse_result_line(
    vl: VisualLine,
    prev_rank: Optional[str] = None,
    event_year: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Koordinat gruplu görsel satırdan yarış sonucu alanlarını çıkarır.
    Hem Splash Meet Manager hem de eski 2003-2019 Word/Excel formatlarını destekler.
    """
    tokens = vl.tokens
    if len(tokens) < 3:
        return None

    # Yatay boşluklara göre sütun parçalarına (chunks) böl
    chunks: List[Tuple[float, float, str]] = []
    curr_words = [tokens[0].text]
    c_x0, c_x1 = tokens[0].x0, tokens[0].x1
    for prev, curr in zip(tokens, tokens[1:]):
        if (curr.x0 - prev.x1) > 9.0:
            chunks.append((c_x0, c_x1, " ".join(curr_words)))
            curr_words = [curr.text]
            c_x0, c_x1 = curr.x0, curr.x1
        else:
            curr_words.append(curr.text)
            c_x1 = curr.x1
    chunks.append((c_x0, c_x1, " ".join(curr_words)))

    if re.search(r"(?:ya[şs]\s+barajlar[ıi]|\bbaraj[ıi]?\b|\bseans[ıi]?\b|g[üu]n\s+(?:sabah|ak[şs]am|öğle)|okul\s+sporlar[ıi]\s+gen[çc]ler\s+\d)", vl.compact_text, re.I):
        return None
    # Tarih + saat satırlarını (ör. '28.10.2018 - 10:05  Sonuçlar') sonuç sanma
    if re.match(r"^\d{1,2}[./-]\d{1,2}[./-](?:19|20)\d{2}\s*[-–]\s*\d{1,2}:\d{2}\b", vl.compact_text):
        return None
    # Ara derece satırlarını (ör. '50m: 34.08 ...') asla sonuç satırı olarak parse etme
    if re.match(r"^\s*\d{2,4}\s*m\s*:", vl.compact_text, re.I):
        return None
    # 2003-2010 TYF satır içi yarış kodlu eski format (ör. '100KLBBN 10 1- SUDE KILIÇ ENKA 01:31,69 1995Bayan 359')
    legacy = _parse_legacy_inline_row(vl, event_year=event_year)
    if legacy is not None:
        return legacy
    # Sporcu adı yerine tarih/saat/sayı ile başlayan bozuk satırları ele
    if re.match(r"^\s*\d{1,2}[./-]\d{1,2}[./-](?:19|20)\d{2}\b", vl.compact_text):
        return None

    raw_line = vl.text
    # Kulüp adına bitişik yazılmış dereceyi ayır (örn. 'Kulübü1:52.78' -> 'Kulübü 1:52.78')
    separated_text = re.sub(
        r"([A-Za-zçğıöşüÇĞİÖŞÜ\.\)])((?:\d{1,2}:)?\d{2}[.,]\d{2})\b",
        r"\1 \2",
        vl.compact_text,
    )
    flat_tokens = separated_text.split()

    # 1. Durum kontrolü (DSQ / DNS / DNF / EXH) ve derece/puan tespiti
    zaman_kontrolu = "GEÇERLİ"
    derece = None
    derece_saniye = None
    puan = None

    for tok in reversed(flat_tokens):
        tl = tok.lower().rstrip(".")
        if tl in STATUS_MAP or tok.lower() in STATUS_MAP:
            zaman_kontrolu = STATUS_MAP.get(tok.lower(), STATUS_MAP.get(tl, "DSQ"))
            derece = zaman_kontrolu
            break

    # Sağdaki sütunlardan derece ve puanı yakala:
    # Bazı PDF'lerde aynı satırda [Derece] [Puan] [AraDerece1] [AraDerece2] yan yana gelir.
    right_consumed_idx = len(flat_tokens)
    if zaman_kontrolu == "GEÇERLİ":
        # Önce "[Zaman] [Puan]" çiftini soldan ilk eşleşen zaman üzerinden ara
        for idx in range(len(flat_tokens) - 1):
            cand = flat_tokens[idx].replace(",", ".")
            nxt = flat_tokens[idx + 1]
            if RE_TIME_TOKEN.match(cand) and nxt.isdigit() and 1 <= int(nxt) <= 1200:
                derece = normalize_time_str(cand)
                derece_saniye = time_to_seconds(derece)
                puan = int(nxt)
                right_consumed_idx = idx
                break
        if derece is None:
            # Puan yoksa ilk (soldaki) zaman token'ını bitiş derecesi olarak al
            for idx in range(len(flat_tokens)):
                cand = flat_tokens[idx].replace(",", ".")
                if RE_TIME_TOKEN.match(cand):
                    derece = normalize_time_str(cand)
                    derece_saniye = time_to_seconds(derece)
                    right_consumed_idx = idx
                    break
    else:
        for idx in range(len(flat_tokens) - 1, -1, -1):
            tl = flat_tokens[idx].lower().rstrip(".")
            if tl in STATUS_MAP or flat_tokens[idx].lower() in STATUS_MAP:
                right_consumed_idx = idx
                break

    if derece is None and zaman_kontrolu == "GEÇERLİ":
        return None

    # 2. Sıra ve K/S (Kulvar/Seri) tespiti (soldan sağa)
    left_idx = 0
    sira = None
    kulvar = None
    seri = None
    beraberlik_mi = "Hayır"

    if left_idx < right_consumed_idx and RE_RANK_TOKEN.match(flat_tokens[left_idx]):
        sira = flat_tokens[left_idx].rstrip(".")
        left_idx += 1
    elif prev_rank is not None and chunks and (chunks[0][0] / vl.page_width) > 0.08:
        # Sıra sütunu boş bırakılmış beraberlik satırı
        sira = prev_rank
        beraberlik_mi = "Evet"

    if left_idx < right_consumed_idx and RE_KS_TOKEN.match(flat_tokens[left_idx]):
        m_ks = RE_KS_TOKEN.match(flat_tokens[left_idx])
        kulvar = int(m_ks.group(1))
        seri = m_ks.group(2)
        left_idx += 1

    # 3. Orta bölüm: [Sporcu Adı] + [Doğum Yılı / Yaş] + [Kulüp Adı]
    mid_tokens = flat_tokens[left_idx:right_consumed_idx]
    if not mid_tokens:
        return None

    # Yıl / yaş token'ını bul (ilk makul yıl token'ı)
    year_pos = -1
    sporcu_yas = None
    dogum_yili = None
    for i, tok in enumerate(mid_tokens):
        if i == 0:
            continue  # İlk token sporcu adının parçası olmalı
        if RE_YEAR_4.match(tok):
            full_y = int(tok)
            if 1950 <= full_y <= 2024:
                year_pos = i
                sporcu_yas = tok
                dogum_yili = full_y
                break
        elif RE_YEAR_2.match(tok):
            val = int(tok)
            cand_birth = (2000 + val) if val <= 26 else (1900 + val)
            if event_year is not None:
                # 2 haneli sayı doğum yılı mı yoksa yaş mı?
                # Örn: 2022 yarışında '18' -> 2018 olamaz (4 yaş!), o halde yaş=18 -> D.Yılı=2004
                if (event_year - cand_birth) >= 6:
                    year_pos = i
                    sporcu_yas = tok
                    dogum_yili = cand_birth
                    break
                elif 6 <= val <= 25:
                    year_pos = i
                    sporcu_yas = tok
                    dogum_yili = event_year - val
                    break
            else:
                year_pos = i
                sporcu_yas = tok
                dogum_yili = cand_birth
                break
        elif tok.isdigit() and 6 <= int(tok) <= 9:
            # Tek haneli yaş değeri (ör. Okul Sporları minikler: 6, 7, 8, 9)
            year_pos = i
            sporcu_yas = tok
            dogum_yili = (event_year - int(tok)) if event_year else None
            break

    if year_pos > 0:
        raw_name = " ".join(mid_tokens[:year_pos])
        raw_club = " ".join(mid_tokens[year_pos + 1 :])
    else:
        # Yıl kolonu yoksa chunk sınırlarından (x-koordinatından) ayırmayı dene
        mid_chunks = [c for c in chunks if c[0] >= (tokens[left_idx].x0 - 1.0)]
        # Sağdaki derece/puan chunk'larını çıkar
        if len(mid_chunks) >= 3:
            raw_name = mid_chunks[0][2]
            raw_club = mid_chunks[1][2]
        else:
            raw_name = " ".join(mid_tokens)
            raw_club = ""

    raw_name = RE_TAG.sub("", raw_name).strip(" -|")
    raw_name = re.sub(r"^(?:td|ykle|ykm)\.?\s+", "", raw_name, flags=re.I).strip()
    raw_club = raw_club.strip(" -|")

    if not raw_name or len(raw_name) < 2:
        return None

    is_masked = "*" in raw_name
    hesaplanan_yas = (event_year - dogum_yili) if (event_year and dogum_yili) else None

    return {
        "sira": sira,
        "kulvar": kulvar,
        "seri": seri,
        "sporcu_adi": None if is_masked else raw_name,
        "sporcu_maskeli": raw_name if is_masked else None,
        "sporcu_ham": raw_name,
        "sporcu_yas": sporcu_yas,
        "dogum_yili": dogum_yili,
        "hesaplanan_yas": hesaplanan_yas,
        "kulup_adi": raw_club,
        "derece": derece,
        "derece_saniye": derece_saniye,
        "puan": puan,
        "zaman_kontrolu": zaman_kontrolu,
        "beraberlik_mi": beraberlik_mi,
        "sayfa_no": vl.page_no,
        "satir_no": vl.line_no,
        "ham_satir": raw_line,
    }
