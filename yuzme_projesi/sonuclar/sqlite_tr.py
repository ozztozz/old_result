# -*- coding: utf-8 -*-
"""
sqlite_tr.py
============
SQLite varsayılan olarak ASCII dışındaki (Türkçe) karakterlerde LIKE ve UPPER/LOWER
fonksiyonlarını büyük/küçük harf duyarsız (case-insensitive) çalıştırmaz.
Bu modül, SQLite veritabanı bağlantısına Türkçe uyumlu LIKE, UPPER ve LOWER
fonksiyonlarını ekler; böylece hem Türkçe karakterli ("ç, Ç, ğ, Ğ, ı, I, i, İ, ö, Ö, ş, Ş, ü, Ü")
hem de ASCII karşılıkları ("c, g, i, o, s, u") ile arama yapıldığında doğru sonuç döner.
"""

import re
import unicodedata

# Türkçe karakterleri eşleştirme için küçük harf ASCII'ye katlar (fold eder)
TR_FOLD_MAP = {
    ord('İ'): 'i', ord('I'): 'i', ord('ı'): 'i', ord('i'): 'i',
    ord('Ş'): 's', ord('ş'): 's',
    ord('Ğ'): 'g', ord('ğ'): 'g',
    ord('Ü'): 'u', ord('ü'): 'u',
    ord('Ö'): 'o', ord('ö'): 'o',
    ord('Ç'): 'c', ord('ç'): 'c',
}

TR_LOWER_MAP = {
    ord('İ'): 'i', ord('I'): 'ı',
    ord('Ş'): 'ş', ord('Ğ'): 'ğ',
    ord('Ü'): 'ü', ord('Ö'): 'ö',
    ord('Ç'): 'ç',
}

TR_UPPER_MAP = {
    ord('i'): 'İ', ord('ı'): 'I',
    ord('ş'): 'Ş', ord('ğ'): 'Ğ',
    ord('ü'): 'Ü', ord('ö'): 'Ö',
    ord('ç'): 'Ç',
}


def tr_fold(s: str) -> str:
    """Metni Türkçe ve İngilizce duyarsızlaştırarak küçük harfe dönüştürür."""
    if not s:
        return ""
    return str(s).translate(TR_FOLD_MAP).lower()


def tr_lower(s: str) -> str:
    """Türkçe kurallarına uygun küçük harfe çevirir."""
    if not s:
        return ""
    return str(s).translate(TR_LOWER_MAP).lower()


def tr_upper(s: str) -> str:
    """Türkçe kurallarına uygun büyük harfe çevirir."""
    if not s:
        return ""
    return str(s).translate(TR_UPPER_MAP).upper()


def py_like(*args) -> bool:
    """
    SQLite LIKE operatörünün Türkçe ve harf duyarsız Python uygulaması.
    like(pattern, string) veya like(pattern, string, escape)
    """
    if len(args) < 2 or args[0] is None or args[1] is None:
        return False
    pattern = args[0]
    string = args[1]
    escape = args[2] if len(args) > 2 else None

    pat = tr_fold(pattern)
    target = tr_fold(string)

    # Hızlı yol 1: Tam eşleşme (wildcard veya escape yoksa)
    if '%' not in pat and '_' not in pat and not escape:
        return pat == target

    # Hızlı yol 2: %metin% (içerir / contains - iç kısımda wildcard yoksa)
    if pat.startswith('%') and pat.endswith('%') and not escape:
        inner = pat[1:-1]
        if '%' not in inner and '_' not in inner:
            return inner in target

    # Hızlı yol 3: %metin (ile biter / endswith)
    if pat.startswith('%') and not pat.endswith('%') and not escape:
        inner = pat[1:]
        if '%' not in inner and '_' not in inner:
            return target.endswith(inner)

    # Hızlı yol 4: metin% (ile başlar / startswith)
    if not pat.startswith('%') and pat.endswith('%') and not escape:
        inner = pat[:-1]
        if '%' not in inner and '_' not in inner:
            return target.startswith(inner)

    # Genel regex dönüşümü
    esc = tr_fold(escape) if escape else None
    if esc:
        pat = pat.replace(esc + '%', '\x01').replace(esc + '_', '\x02').replace(esc + esc, '\x03')

    # Wildcard'ları geçici yer tutuculara al
    pat = pat.replace('%', '\x04').replace('_', '\x05')

    # Regex özel karakterlerini kaçır
    pat = re.escape(pat)

    # SQL wildcard'larını regex'e çevir
    pat = pat.replace('\x04', '.*').replace('\x05', '.')

    # Escape edilen karakterleri geri yükle
    if esc:
        pat = pat.replace('\x01', '%').replace('\x02', '_').replace('\x03', re.escape(esc))

    return bool(re.search(r'\A' + pat + r'\Z', target, re.DOTALL))


def register_sqlite_tr_functions(sender=None, connection=None, **kwargs):
    """
    Django SQLite bağlantısına Türkçe uyumlu LIKE, UPPER ve LOWER fonksiyonlarını bağlar
    ve WAL modu/performans PRAGMA ayarlarını etkinleştirir.
    """
    conn = connection.connection if connection else None
    if conn and hasattr(conn, 'create_function'):
        try:
            conn.create_function('like', 2, py_like)
            conn.create_function('like', 3, py_like)
            conn.create_function('upper', 1, tr_upper)
            conn.create_function('lower', 1, tr_lower)
            
            # SQLite Concurrency & Hızlandırma PRAGMA'ları
            cur = conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA busy_timeout=60000;")
            cur.execute("PRAGMA cache_size=-64000;")
            cur.execute("PRAGMA temp_store=MEMORY;")
            cur.execute("PRAGMA mmap_size=268435456;")
        except Exception:
            pass


_TURKIYE_ILLERI = (
    "Adana", "Adıyaman", "Afyonkarahisar", "Ağrı", "Aksaray", "Amasya", "Ankara",
    "Antalya", "Ardahan", "Artvin", "Aydın", "Balıkesir", "Bartın", "Batman",
    "Bayburt", "Bilecik", "Bingöl", "Bitlis", "Bolu", "Burdur", "Bursa",
    "Çanakkale", "Çankırı", "Çorum", "Denizli", "Diyarbakır", "Düzce", "Edirne",
    "Elazığ", "Erzincan", "Erzurum", "Eskişehir", "Gaziantep", "Giresun",
    "Gümüşhane", "Hakkari", "Hatay", "Iğdır", "Isparta", "İstanbul", "İzmir",
    "Kahramanmaraş", "Karabük", "Karaman", "Kars", "Kastamonu", "Kayseri",
    "Kırıkkale", "Kırklareli", "Kırşehir", "Kilis", "Kocaeli", "Konya",
    "Kütahya", "Malatya", "Manisa", "Mardin", "Mersin", "Muğla", "Muş",
    "Nevşehir", "Niğde", "Ordu", "Osmaniye", "Rize", "Sakarya", "Samsun",
    "Şanlıurfa", "Siirt", "Sinop", "Sivas", "Şırnak", "Tekirdağ", "Tokat",
    "Trabzon", "Tunceli", "Uşak", "Van", "Yalova", "Yozgat", "Zonguldak",
)

_IL_FOLD_MAP = {tr_fold(il): il for il in _TURKIYE_ILLERI}
_IL_FOLD_MAP.update({
    "alanya": "Antalya",
    "icel": "Mersin",
    "afyon": "Afyonkarahisar",
    "urfa": "Şanlıurfa",
    "antep": "Gaziantep",
    "maras": "Kahramanmaraş",
})

# Uzun il adları önce kontrol edilsin (örn. Kahramanmaraş > Maraş)
_IL_REGEX_LIST = sorted(_IL_FOLD_MAP.keys(), key=len, reverse=True)
_IL_WORD_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in _IL_REGEX_LIST) + r")\b"
)


def normalize_il_adi(raw_city: str) -> str:
    """
    Ham şehir/il bilgisini standart Türkiye il adına dönüştürür.
    Boş veya geçersiz değerler ('LİVE', 'LIVE', '-') için '' döner.
    """
    if not raw_city:
        return ""
    cleaned = unicodedata.normalize("NFC", str(raw_city)).replace("\u0307", "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return ""

    folded = tr_fold(cleaned)
    if folded in ("", "live", "-", "bilinmiyor", "yok", "none", "null"):
        return ""

    if folded in _IL_FOLD_MAP:
        return _IL_FOLD_MAP[folded]

    m = _IL_WORD_PATTERN.search(folded)
    if m:
        return _IL_FOLD_MAP[m.group(1)]

    return tr_upper(cleaned[0]) + tr_lower(cleaned[1:])


def is_ferdi_club(club_name: str) -> bool:
    """Kulüp adının bireysel/ferdi katılım kaydı olup olmadığını döner."""
    if not club_name:
        return False
    folded = re.sub(r"\s+", " ", tr_fold(club_name)).strip()
    return (
        folded in ("ferdi", "unattached", "bireysel")
        or folded.startswith("ferdi ")
        or folded.startswith("ferdi-")
        or folded.startswith("ferdi(")
        or folded.endswith(" ferdi")
        or folded.endswith("-ferdi")
    )


def canonicalize_ferdi_club(club_name: str):
    """Ferdi/Unattached/Bireysel kulüp adını ('<İl> Ferdi', '<İl>') veya ('Ferdi', None) olarak döndürür.

    Okul veya normal kulüp adıysa (ör. 'Ö.Beyoğlu Saint Benoit Fransız Lisesi Ferdi') None döner.
    İl bilgisi bulunamazsa il değeri None döner.
    """
    if not club_name or not is_ferdi_club(club_name):
        return None
    folded = re.sub(r"\s+", " ", tr_fold(club_name)).strip()
    if any(k in folded for k in ("lise", "ortaokul", "ilkokul", "kolej", "okul", "universite", "kulub", "spor kul")):
        return None
    if folded in ("ferdi", "unattached", "bireysel", "ferdi sporcu", "ferdi lisans", "ferdi lisansli sporcu"):
        return ("Ferdi", None)
    if "istanbul anadolu" in folded:
        return ("İstanbul Anadolu Ferdi", "İstanbul")
    if "istanbul avrupa" in folded:
        return ("İstanbul Avrupa Ferdi", "İstanbul")

    # Başta/sonda Ferdi, Lisanslı Sporcu, parantez/tire temizle
    cleaned = re.sub(r"(?i)(\bferd[iı]\b|lisansl[ıi]\s*sporcu|sporcu|\(|\)|\-)", " ", club_name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return ("Ferdi", None)

    il_std = normalize_il_adi(cleaned)
    if il_std and tr_fold(il_std) in _IL_FOLD_MAP:
        return (f"{il_std} Ferdi", il_std)

    # Bilinen ilçe/bölge ferdi istisnaları
    c_fold = tr_fold(cleaned)
    if c_fold == "alanya":
        return ("Alanya Ferdi", "Antalya")
    if c_fold == "manavgat":
        return ("Manavgat Ferdi", "Antalya")
    if c_fold == "marmaris":
        return ("Marmaris Ferdi", "Muğla")

    # İl bilgisi bulunamazsa il=None bırak
    return (f"{format_club_display_name(cleaned)} Ferdi", None)


def safe_club_stem(name: str) -> str:
    """Ek/unvan kelimelerini temizleyerek güvenli kulüp kökünü döner."""
    s = unicodedata.normalize("NFC", name or "").replace("\u0307", "")
    s = tr_fold(s)
    # Çok harfli noktalı kısaltmaları birleştir: "v.a.m.o.s." -> "vamos", "k.k.t.c." -> "kktc"
    s = re.sub(
        r"(?<![a-z0-9])(?:[a-z]\.\s*){2,}[a-z]?\.?(?![a-z0-9])",
        lambda m: re.sub(r"[.\s]+", "", m.group(0)) + " ",
        s,
    )
    s = re.sub(r"[.\-,/()]+", " ", s)
    s = re.sub(r"(spor|sporlari|yuzme|genclik)(kulub[ui]?|klub[ui]?|ihtisas)", r"\1 \2", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\bbelediye(?:si)?\s+spor\b", "belediyespor", s)
    for w in ("genclik", "ve", "spor", "kulubu", "kulubi", "kulub", "klubu", "kulup", "dernegi", "dernek", "sk", "gsk", "ysk"):
        s = re.sub(r"\b" + w + r"\b", "", s)
    return re.sub(r"\s+", " ", s).strip()


# Tamamı büyük kalması gereken kulüp/kurum kısaltmaları ve özel kodlar
_CLUB_UPPER_ACRONYMS = {
    "ABC", "ANKÜN", "FB", "GS", "BJK", "TDİ", "TDİ.", "T.D.İ.", "TYK",
    "İYİK", "İ.Y.İ.K.", "EYİK", "AYSİ", "A.Y.S.İ", "AYİK", "ATDSK", "BSYK",
    "ASSK", "SASFİT", "HSSK", "İSSK", "İ.S.S.K.", "İBBSK", "THOM", "TOHM", "SEM",
    "SK", "SK.", "S.K.", "S.K", "GSK", "G.S.K.", "G.S.K", "BBSK", "BSK", "DSK", "YSK",
    "YK", "Y.K.", "Yİ", "Yİ.", "Y.İ.", "Y.İ", "Y.İ.K.", "Y.İ.K", "Y.İ.S.K.", "O.S.K.",
    "İK", "İK.", "SS", "SS.",
    "GSİM", "G.S.İ.M.", "GSGM", "DSİ", "DSİ.", "İTÜ", "GVO", "İDV", "TED", "FMV",
    "ODTÜ", "OMÜ", "O.M.Ü", "OMÜSAS", "SAS", "KKTC", "K.K.T.C",
    "TSYD", "T.S.Y.D.", "TEDAŞ", "T.E.D.A.Ş.", "BUSKİ", "TOKİ", "TOBB",
    "MTSO", "MTAL", "MTL", "M.T.A.L", "M.T.A.L.", "AİHL", "A.İ.H.L.", "İHL", "İHO", "İ.H.O.",
    "İO", "İ.O.", "İ.Ö.O.", "İ.Ö.O", "O.O.", "O.O", "Ö.O.", "A.L.", "A.L",
    "E.K.", "TD", "YİBO", "PEV", "YKM", "TCK", "TYF", "MHK", "SC", "WPSC", "PYA",
    "İBB", "İMKB", "İTO", "İ.T.O.", "İELEV", "SEV", "S.E.V.", "OSB", "BTSO",
    "BŞB", "B.Ş.B.", "VKV", "V.K.V", "V.K.V.", "ECA", "E.C.A", "U.A.E", "UAE", "JUG", "LFG",
    "II", "II.", "III", "III.", "IV", "IV.",
}

_CLUB_UPPER_ACRONYM_FOLD_MAP = {tr_lower(a): a for a in _CLUB_UPPER_ACRONYMS}
_CLUB_UPPER_ACRONYM_FOLD_MAP.update({
    "itu": "İTÜ",
    "itü": "İTÜ",
    "idv": "İDV",
    "imkb": "İMKB",
    "ito": "İTO",
    "ibb": "İBB",
    "ibbsk": "İBBSK",
    "iyik": "İYİK",
    "ielev": "İELEV",
    "odtu": "ODTÜ",
    "gsim": "GSİM",
    "dsi": "DSİ",
    "dsı": "DSİ",
    "tdi": "TDİ",
    "io": "İO",
    "i.s.s.k.": "İ.S.S.K.",
})

# ASCII 'I' harfinin Türkçe 'İ' karşılığı olduğu yaygın kulüp/okul kelimeleri
_ASCII_DOT_I_CLUB_WORDS = {
    "IST": "İst",
    "IST.": "İst.",
    "ISTANBUL": "İstanbul",
    "IZMIR": "İzmir",
    "IZMIT": "İzmit",
    "ISKENDERUN": "İskenderun",
    "INEGOL": "İnegöl",
    "IZNIK": "İznik",
    "ILKOKUL": "İlkokul",
    "ILKOKULU": "İlkokulu",
    "ILKOGRETIM": "İlköğretim",
    "UNIVERSITE": "Üniversite",
    "UNIVERSITESI": "Üniversitesi",
    "LISESI": "Lisesi",
    "KOLEJI": "Koleji",
    "FERDI": "Ferdi",
    "IHTISAS": "İhtisas",
    "IHT": "İht",
    "IHT.": "İht.",
    "IMAM": "İmam",
    "HATIP": "Hatip",
    "EDIRNE": "Edirne",
    "DENIZLI": "Denizli",
    "MARMARIS": "Marmaris",
    "GIRESUN": "Giresun",
    "MERSIN": "Mersin",
    "KAYSERI": "Kayseri",
    "KOCAELI": "Kocaeli",
    "GAZIANTEP": "Gaziantep",
    "ESKISEHIR": "Eskişehir",
    "BALIKESIR": "Balıkesir",
    "DIYARBAKIR": "Diyarbakır",
    "KIRSEHIR": "Kırşehir",
    "NEVSEHIR": "Nevşehir",
    "NIGDE": "Niğde",
    "SIIRT": "Siirt",
    "SINOP": "Sinop",
    "SIVAS": "Sivas",
    "KILIS": "Kilis",
    "BITLIS": "Bitlis",
    "BILECIK": "Bilecik",
    "BINGOL": "Bingöl",
    "ARTVIN": "Artvin",
    "ERZINCAN": "Erzincan",
    "RIZE": "Rize",
    "TEKIRDAG": "Tekirdağ",
    "ANABILIM": "Anabilim",
    "BILGE": "Bilge",
    "VALI": "Vali",
    "SEHIT": "Şehit",
    "SEHIR": "Şehir",
    "BUYUKSEHIR": "Büyükşehir",
    "BELEDIYESI": "Belediyesi",
    "BELEDIYE": "Belediye",
    "DERNEGI": "Derneği",
    "GENCLIK": "Gençlik",
    "YUZME": "Yüzme",
    "KULUBU": "Kulübü",
}


def _tr_capitalize_token(word: str) -> str:
    if not word:
        return word
    up = tr_upper(word)
    if word in _ASCII_DOT_I_CLUB_WORDS:
        return _ASCII_DOT_I_CLUB_WORDS[word]
    if word in _CLUB_UPPER_ACRONYMS:
        return word
    low = tr_lower(word)
    if low in _CLUB_UPPER_ACRONYM_FOLD_MAP:
        return _CLUB_UPPER_ACRONYM_FOLD_MAP[low]
    if up in _CLUB_UPPER_ACRONYMS:
        return up
    # 'llkokul' OCR/yazım bozulması koruması
    if low.startswith("llkokul"):
        return "İlkokul" + low[len("llkokul"):]
    chars = list(low)
    for idx, ch in enumerate(chars):
        if ch.isalpha():
            chars[idx] = tr_upper(ch)
            break
    return "".join(chars)


def _format_club_segment(seg: str) -> str:
    if not seg:
        return seg
    if seg in _ASCII_DOT_I_CLUB_WORDS:
        return _ASCII_DOT_I_CLUB_WORDS[seg]
    if seg in _CLUB_UPPER_ACRONYMS:
        return seg
    low = tr_lower(seg)
    if low in _CLUB_UPPER_ACRONYM_FOLD_MAP:
        return _CLUB_UPPER_ACRONYM_FOLD_MAP[low]

    # Zaten düzgün Karma (Title/Mixed) yazılmış kelimeleri bozma (örn. Boğaziçi, 105-th),
    # yalnızca llkokul ve baştaki ASCII I->İ (Istanbul->İstanbul, Ilkokulu->İlkokulu) düzeltmesini uygula.
    letters = [c for c in seg if c.isalpha()]
    if letters and not all(c.isupper() for c in letters) and not all(c.islower() for c in letters):
        if low.startswith("llkokul"):
            return "İlkokul" + seg[len("llkokul"):]
        up_ascii = seg.upper()
        if up_ascii in _ASCII_DOT_I_CLUB_WORDS and seg[0] == "I":
            return _ASCII_DOT_I_CLUB_WORDS[up_ascii]
        return seg

    if "." in seg:
        parts = seg.split(".")
        out_parts = []
        for i, p in enumerate(parts):
            if p == "":
                out_parts.append("")
                continue
            has_dot = (i < len(parts) - 1)
            with_dot = p + "." if has_dot else p
            if with_dot in _ASCII_DOT_I_CLUB_WORDS:
                val = _ASCII_DOT_I_CLUB_WORDS[with_dot]
                out_parts.append(val[:-1] if (has_dot and val.endswith(".")) else val)
            elif with_dot in _CLUB_UPPER_ACRONYMS or p in _CLUB_UPPER_ACRONYMS:
                out_parts.append(p)
            elif tr_lower(with_dot) in _CLUB_UPPER_ACRONYM_FOLD_MAP:
                val = _CLUB_UPPER_ACRONYM_FOLD_MAP[tr_lower(with_dot)]
                out_parts.append(val[:-1] if (has_dot and val.endswith(".")) else val)
            else:
                out_parts.append(_tr_capitalize_token(p))
        return ".".join(out_parts)

    return _tr_capitalize_token(seg)


def format_club_display_name(name: str) -> str:
    """
    Yeni kulüp kaydı oluşturulurken tamamı BÜYÜK veya tamamı küçük harfli kulüp/okul
    isimlerini kısaltmaları (GSİM, DSİ, TED, FMV, İTÜ, ODTÜ, SK vb.) ve maskeli (*)
    kayıtları koruyarak Türkçe Title Case biçimine dönüştürür.
    """
    if not name:
        return ""
    s = unicodedata.normalize("NFC", str(name)).replace("I\u0307", "İ").replace("\u0307", "")
    s = re.sub(r"\s+", " ", s).strip()
    if not s or "*" in s:
        return s

    parts = re.split(r"(\s+|[-/()])", s)
    out = []
    for part in parts:
        if not part or re.fullmatch(r"\s+|[-/()]", part):
            out.append(part)
        else:
            out.append(_format_club_segment(part))
    return re.sub(r"\s+", " ", "".join(out)).strip()



