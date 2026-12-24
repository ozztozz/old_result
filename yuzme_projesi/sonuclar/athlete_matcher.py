# -*- coding: utf-8 -*-
"""
athlete_matcher.py
==================
Gelen istekteki sporcu adı, doğum yılı / doğum tarihi ve kulüp bilgisine göre
veritabanındaki Sporcu kayıtlarıyla eşleştirme yapar.

1. Tam Eşleşme (Exact Match): Ad-soyad ve doğum yılı tam uyuştuğunda doğrudan sporcu ID'si döner.
2. Muhtemel Eşleşmeler (Probable Matches): Tam eşleşme yoksa RapidFuzz benzerlik oranına göre
   en yüksek puanlı muhtemel adayları liste halinde döner.
"""

from __future__ import annotations
import re
import time
from functools import lru_cache
from typing import Dict, Any, List, Optional, Tuple
from django.db.models import Q
from .models import Sporcu

_MASKED_POOL_CACHE: Dict[
    Tuple[Any, Any],
    Tuple[float, Tuple[List[Tuple[int, List[str]]], Dict[str, List[Tuple[int, List[str]]]]]],
] = {}
_MASKED_POOL_TTL = 300.0
_MASKED_POOL_MAX_KEYS = 32

GENDER_VARIANTS: Dict[str, List[str]] = {
    "Erkek": ["Erkek", "ERKEK", "Erkekler", "ERKEKLER", "Bay", "BAY"],
    "Kadın": ["Kadın", "KADIN", "Kızlar", "KIZLAR", "Kız", "KIZ", "Bayan", "BAYAN", "Bayanlar", "BAYANLAR"],
}


def normalize_gender(val: Any) -> Optional[str]:
    """Farklı kaynaklardan gelen cinsiyet metnini veritabanı standardına ('Erkek' / 'Kadın') çevirir."""
    if not val:
        return None
    s = str(val).strip()
    if not s:
        return None
    low = s.replace("İ", "i").replace("I", "ı").lower()
    if any(k in low for k in ("kadın", "kadin", "kız", "kiz", "bayan", "girl", "female", "women")):
        return "Kadın"
    if any(k in low for k in ("erkek", "bay", "boy", "male", "men")) and "bayan" not in low:
        return "Erkek"
    if low == "k":
        return "Kadın"
    if low == "e":
        return "Erkek"
    return None


def masked_matches_real(masked_text: str, real_text: str) -> bool:
    """Maskeli ('*' içeren) ad veya kulüp metninin gerçek metinle uyumlu olup olmadığını kontrol eder."""
    m_toks = [normalize_tr(w, keep_asterisks=True) for w in (masked_text or "").split() if w]
    r_toks = [normalize_tr(w) for w in (real_text or "").split() if w]
    if not m_toks or not r_toks:
        return False
    if len(m_toks) == len(r_toks):
        return all(_token_match_tier(mt, ct, strict=False) > 0 for mt, ct in zip(m_toks, r_toks))
    if len(m_toks) == 2 and len(r_toks) >= 3:
        return (
            _token_match_tier(m_toks[0], r_toks[0], strict=False) > 0
            and _token_match_tier(m_toks[-1], r_toks[-1], strict=False) > 0
        )
    return False

try:
    from rapidfuzz import fuzz
except ImportError:
    fuzz = None


def clean_athlete_name_tags(name: Optional[str]) -> str:
    """
    Sporcu adında bulunan (F), (FD), (TK), (TD), (f5), ferdi, tasnif dışı vb.
    parantez içi veya ek etiketleri ve baştaki/sondaki artık karakterleri temizler.
    Maskeli (* içeren) veya normal tüm isimlerde güvenle çalışır, yıldızları korur.
    """
    if not name:
        return ""
    s = str(name).strip()

    # 1. Parantez veya köşeli parantez içindeki etiketler:
    # 1-4 karakterli kısa parantezler: (F), (FD), (TK), (TD), (f1), (TK-1), (A) vb.
    # VEYA bilinen özel etiketler: (ferdi), (tasnif dışı), (okul), (kulüp), (takım) vb.
    s = re.sub(
        r'\s*[\(\[]\s*(?:[^)\]]{1,4}|FERD[İI]|TASN[İI]F\s*DI[ŞS][Iİ]|OKUL|KUL[ÜU]P|TAKIM)[^\)\]]*[\)\]]',
        ' ',
        s,
        flags=re.IGNORECASE
    )

    # Sporcu adında bulunabilecek diğer tüm parantez içi ifadeler (sporcu adında parantez yer almaz)
    s = re.sub(r'\s*[\(\[][^\)\]]*[\)\]]', ' ', s)

    # 2. Baştaki kapatılmamış veya artık FD/TK/TD/F/D etiketleri: örn: "(F Metehan" -> "Metehan", "F) Metehan" -> "Metehan", "d) can" -> "can"
    # DİKKAT: Tek harf (F/T/D) ancak yanında parantez/nokta varsa silinir; aksi halde "Duru", "Furkan", "Tuna" gibi isimlerin ilk harfi silinir!
    s = re.sub(r'^\s*[\(\[]?\s*(?:[FfTt][DdKk]|[FfTt][0-9]|FERD[İI])\b[\.\)]?\s*', ' ', s, flags=re.IGNORECASE)
    s = re.sub(r'^\s*(?:[\(\[]\s*[FfTtDd]\s*[\)\]\.]?|[FfTtDd]\s*[\)\]\.])\s*', ' ', s, flags=re.IGNORECASE)

    # 3. Baştaki tek parantez veya artık işaretler: örn: "( Metehan İŞLER" -> "Metehan İŞLER" (yıldızlar korunur)
    s = re.sub(r'^\s*[\(\[\{\<\-\+\/\\.,:;~_]\s*', '', s)

    # 4. Sonda bağımsız kalan 2+ harfli FD/TK/TD etiketleri
    s = re.sub(r'\s*\b(?:[FfTt][DdKk]|[FfTt][0-9]|FERD[İI])\b[\.\)]?\s*$', ' ', s, flags=re.IGNORECASE)

    # 5. Baştaki ve sondaki artık parantez veya işaretler (yıldızlar korunur)
    s = re.sub(r'^\s*[\(\[\{\<\-\+\/\\.,:;~_]\s*', '', s)
    s = re.sub(r'\s*[\)\]\}\>\-\+\/\\.,:;~_]\s*$', '', s)

    # 6. Çift boşlukları temizle
    return re.sub(r'\s+', ' ', s).strip()


def clean_club_name_tags(name: Optional[str]) -> str:
    """
    Kulüp adında bulunabilecek (F), (TK), (FD), (TD), (f1), (tk-1), ferdi, tasnif dışı vb.
    parantez içi etiketleri, ayraçlı son ekleri ve baştaki/sondaki artık karakterleri temizler.
    """
    if not name:
        return ""
    s = str(name).strip()

    # 1. Parantez veya köşeli parantez içi etiketler:
    # 1-4 karakterli parantezler: (F), (FD), (TK), (TD), (f1), (tk-1), (A), (B) vb.
    # VEYA bilinen tüm etiketler: (ferdi), (tasnif dışı), (okul), (kulüp), (takım) vb.
    s = re.sub(
        r'\s*[\(\[]\s*(?:[^)\]]{1,4}|FERD[İI]|TASN[İI]F\s*DI[ŞS][Iİ]|OKUL|KUL[ÜU]P|TAKIM)[^\)\]]*[\)\]]',
        ' ',
        s,
        flags=re.IGNORECASE
    )

    # 2. Ayraçlı son ekler: örn: ' - TK', ' / FD', ' - TD', ' - FERDİ'
    s = re.sub(r'\s*[\-\/\\]\s*(?:[FfTt][DdKk0-9]?|FERD[İI]|TASN[İI]F\s*DI[ŞS][Iİ])\s*$', ' ', s, flags=re.IGNORECASE)

    # 3. Baştaki tek parantez veya artık işaretler
    s = re.sub(r'^\s*[\(\[\{\<\-\+\/\\.,:;~_]\s*', '', s)

    # 4. Baştaki veya sondaki bağımsız FD/TK/TD etiketleri
    s = re.sub(r'^\s*(?:[FfTt][DdKk]|[FfTt][0-9]|FERD[İI])\b[\.\)]?\s*', ' ', s, flags=re.IGNORECASE)
    s = re.sub(r'^\s*[\(\[]\s*[FfTt]\b[\.\)]?\s*', ' ', s, flags=re.IGNORECASE)
    s = re.sub(r'\s*\b(?:[FfTt][DdKk]|[FfTt][0-9]|FERD[İI])\b[\.\)]?\s*$', ' ', s, flags=re.IGNORECASE)

    # 5. Baştaki ve sondaki artık parantez veya işaretler
    s = re.sub(r'^\s*[\(\[\{\<\-\+\/\\.,:;~_]\s*', '', s)
    s = re.sub(r'\s*[\)\]\}\>\-\+\/\\.,:;~_]\s*$', '', s)
    return re.sub(r'\s+', ' ', s).strip()


def normalize_tr(s: Optional[str], keep_asterisks: bool = False) -> str:
    """Türkçe karakterleri ve noktalama işaretlerini eşleştirme için normalize eder."""
    if not s:
        return ""
    mapping = {
        'İ': 'I', 'ı': 'I', 'I': 'I', 'i': 'I',
        'Ş': 'S', 'ş': 'S',
        'Ğ': 'G', 'ğ': 'G',
        'Ü': 'U', 'ü': 'U',
        'Ö': 'O', 'ö': 'O',
        'Ç': 'C', 'ç': 'C'
    }
    cleaned = ''.join(mapping.get(c, c) for c in str(s).strip().upper())
    pattern = r'[^A-Z0-9\s\*]' if keep_asterisks else r'[^A-Z0-9\s]'
    cleaned = re.sub(pattern, ' ', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


@lru_cache(maxsize=4096)
def _compile_masked_token_regexes(m_tok: str) -> Tuple[re.Pattern, Optional[re.Pattern]]:
    def _rep(match):
        k = len(match.group())
        return f'.{{1,{k + 1}}}'

    regex_body = re.sub(r'\*+', _rep, m_tok)
    rx_exact = re.compile(f'^{regex_body}$')
    rx_prefix = re.compile(f'^{regex_body}') if len(m_tok) >= 4 else None
    return rx_exact, rx_prefix


def _token_match_tier(m_tok: str, c_tok: str, strict: bool = False) -> int:
    """
    Maskeli token eşleşme kalitesini döndürür:
    - 2: Tam token / rx_exact (uzunluk ve tüm görünür harfler tam uyumlu)
    - 1: Kırpılmış uzun soyad/ad önek eşleşmesi (rx_prefix / startswith)
    - 0: Eşleşme yok
    """
    if not m_tok or not c_tok:
        return 0

    if '*' not in m_tok:
        if m_tok == c_tok:
            return 2
        if not strict and c_tok.startswith(m_tok) and len(m_tok) >= 4:
            return 1
        return 0

    if len(m_tok) == len(c_tok) and all(m == '*' or m == c for m, c in zip(m_tok, c_tok)):
        return 2

    if strict:
        return 0

    try:
        rx_exact, rx_prefix = _compile_masked_token_regexes(m_tok)
    except Exception:
        return 0

    # 1. Tam bitiş eşleşmesi
    if rx_exact.match(c_tok):
        return 2

    # 2. PDF tarafından kesilmiş/kırpılmış uzun soyadlar için önek (prefix) eşleşmesi (en az 4 karakter)
    if rx_prefix is not None and len(c_tok) > len(m_tok) and len(m_tok) >= 4:
        if rx_prefix.match(c_tok):
            return 1

    return 0


def token_1to1_match(m_tok: str, c_tok: str, strict: bool = False) -> bool:
    """
    Maskeli token eşleştirmesi:
    1. Öncelikle kesin 1-e-1 karakter karşılaştırması (her '*' 1 harf).
    2. Eğer uzunluk birebir tutmuyorsa (Türkçe 2-byte karakterlerin veya Splash masking varyasyonunun
       neden olduğu 1-2 harf oynamalarında örn: '**O**N' vs 'DOGAN', '*U*B**' vs 'TUGBA'),
       ardışık '*' bloklarının esnek uzunluk eşleşmesine izin verilir.
    3. PDF tarafından kırpılmış/kesilmiş uzun soyadlar için (örn: '*EL**O*MAN' vs 'DELIORMANLI')
       önek (prefix) eşleşmesine izin verilir.
    """
    return _token_match_tier(m_tok, c_tok, strict=strict) > 0


def match_masked_athlete_exact(
    masked_name: str,
    birth_year: Any = None,
    gender: Optional[str] = None,
    club: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Maskeli (*'lı) sporcu adını veritabanındaki kayıtlarla '1 yıldız = 1 harf'
    deterministik kuralıyla eşleştirir.
    """
    clean_masked = clean_athlete_name_tags(masked_name)
    if not clean_masked:
        return {
            "durum": "gecersiz_istek",
            "sonuc": "yok",
            "bulunan_id": None,
            "sporcu": None,
            "muhtemel_eslesmeler": [],
            "mesaj": "Geçerli bir sporcu adı belirtilmelidir.",
            "sorgu": {"ad": masked_name, "dogum_yili": birth_year, "kulup": club, "cinsiyet": gender}
        }

    target_year = parse_year(birth_year)
    clean_club = clean_club_name_tags(club)
    norm_club = normalize_tr(clean_club, keep_asterisks=True) if clean_club else None

    target_gender = normalize_gender(gender)

    sorgu_info = {
        "ad": masked_name.strip(),
        "temiz_ad": clean_masked,
        "dogum_yili": target_year,
        "kulup": clean_club if clean_club else None,
        "cinsiyet": target_gender
    }

    norm_m_tokens = [normalize_tr(w, keep_asterisks=True) for w in clean_masked.split() if w]
    if not norm_m_tokens:
        return {
            "durum": "bulunamadi",
            "sonuc": "yok",
            "bulunan_id": None,
            "sporcu": None,
            "muhtemel_eslesmeler": [],
            "sorgu": sorgu_info
        }

    def _get_masked_pool(
        year_filter, gender_filter
    ) -> Tuple[List[Tuple[int, List[str]]], Dict[str, List[Tuple[int, List[str]]]]]:
        cache_key = (year_filter, (gender_filter or "").lower())
        now_ts = time.monotonic()
        cached = _MASKED_POOL_CACHE.get(cache_key)
        if cached and (now_ts - cached[0]) < _MASKED_POOL_TTL:
            return cached[1]

        cand_qs = Sporcu.objects.exclude(sporcu_adi__startswith="Maskeli sporcu")
        if year_filter:
            cand_qs = cand_qs.filter(Q(dogum_yili=year_filter) | Q(yas_dogum_yili=str(year_filter)[-2:]))
        if gender_filter:
            variants = GENDER_VARIANTS.get(gender_filter, [gender_filter])
            cand_qs = cand_qs.filter(Q(cinsiyet__in=variants) | Q(cinsiyet__isnull=True) | Q(cinsiyet=""))

        pool: List[Tuple[int, List[str]]] = []
        by_first_token: Dict[str, List[Tuple[int, List[str]]]] = {}
        for cand_id, sporcu_adi in cand_qs.values_list("id", "sporcu_adi"):
            cand_clean = clean_athlete_name_tags(sporcu_adi)
            norm_c_tokens = [normalize_tr(w) for w in cand_clean.split() if w]
            if norm_c_tokens:
                entry = (cand_id, norm_c_tokens)
                pool.append(entry)
                by_first_token.setdefault(norm_c_tokens[0], []).append(entry)

        packed = (pool, by_first_token)
        if len(_MASKED_POOL_CACHE) >= _MASKED_POOL_MAX_KEYS:
            _MASKED_POOL_CACHE.clear()
        _MASKED_POOL_CACHE[cache_key] = (now_ts, packed)
        return packed

    def _search_in_pool(year_filter, gender_filter, strict=True):
        pool, by_first_token = _get_masked_pool(year_filter, gender_filter)
        tier2_ids: List[int] = []
        tier1_ids: List[int] = []

        first_m_tok = norm_m_tokens[0]
        if "*" not in first_m_tok:
            search_pool = by_first_token.get(first_m_tok, [])
            if not strict and len(first_m_tok) >= 4:
                prefix_entries: List[Tuple[int, List[str]]] = []
                for f_key, entries in by_first_token.items():
                    if f_key != first_m_tok and f_key.startswith(first_m_tok):
                        prefix_entries.extend(entries)
                if prefix_entries:
                    search_pool = list(search_pool) + prefix_entries
        else:
            search_pool = pool

        for cand_id, norm_c_tokens in search_pool:
            # Senaryo 1: Token sayısı birebir aynı (Örn: 'D***Z K**T' vs 'DENIZ KURT' veya 'HANZADE **O**N' vs 'HANZADE DOGAN')
            match_tier = 0
            if len(norm_m_tokens) == len(norm_c_tokens):
                tiers = [_token_match_tier(mt, ct, strict=strict) for mt, ct in zip(norm_m_tokens, norm_c_tokens)]
                if all(t > 0 for t in tiers):
                    match_tier = 2 if all(t == 2 for t in tiers) else 1
            # Senaryo 2: Maskeli listede 2 isim varken veritabanında sporcunun birden fazla ilk adı olabilir
            # (Örn: 'M**** K**A' vs 'MEHMET CAN KAYA')
            elif len(norm_m_tokens) == 2 and len(norm_c_tokens) >= 3:
                if (
                    _token_match_tier(norm_m_tokens[0], norm_c_tokens[0], strict=strict) > 0
                    and _token_match_tier(norm_m_tokens[-1], norm_c_tokens[-1], strict=strict) > 0
                ):
                    match_tier = 1
            # Senaryo 3: OCR bölünmesi nedeniyle maskeli listede 1 fazla token varsa bitişik iki tokenı birleştirip dene
            elif not strict and len(norm_m_tokens) == len(norm_c_tokens) + 1:
                for join_idx in range(len(norm_m_tokens) - 1):
                    merged_m = (
                        norm_m_tokens[:join_idx]
                        + [norm_m_tokens[join_idx] + norm_m_tokens[join_idx + 1]]
                        + norm_m_tokens[join_idx + 2:]
                    )
                    if all(_token_match_tier(mt, ct, strict=False) > 0 for mt, ct in zip(merged_m, norm_c_tokens)):
                        match_tier = 1
                        break

            if match_tier == 2:
                tier2_ids.append(cand_id)
            elif match_tier == 1:
                tier1_ids.append(cand_id)

        matched_ids = tier2_ids if tier2_ids else tier1_ids
        if not matched_ids:
            return []
        return list(
            Sporcu.objects.filter(id__in=matched_ids)
            .select_related("birincil_kulup")
            .prefetch_related("kulup_tarihcesi__kulup")
        )

    # 1. Aşama: İsim + Cinsiyet + Yaş (önce katı, yoksa toleranslı, yoksa +-1 yıl)
    matched_cands = _search_in_pool(target_year, target_gender, strict=True)
    if not matched_cands:
        matched_cands = _search_in_pool(target_year, target_gender, strict=False)
    if not matched_cands and target_year:
        for alt_year in [target_year - 1, target_year + 1]:
            matched_cands = _search_in_pool(alt_year, target_gender, strict=True)
            if not matched_cands:
                matched_cands = _search_in_pool(alt_year, target_gender, strict=False)
            if matched_cands:
                break

    # 4. Aşama (Fallback): Yaş/cinsiyet ile hiç aday yoksa yalnızca isim üzerinden ara (çelişki korumalı)
    if not matched_cands and (target_year or target_gender):
        raw_fb = _search_in_pool(None, None, strict=True)
        if not raw_fb:
            raw_fb = _search_in_pool(None, None, strict=False)
        filtered_fb = []
        for sp in raw_fb:
            if target_year and sp.dogum_yili is not None and abs(sp.dogum_yili - target_year) > 1:
                continue
            sp_g = normalize_gender(sp.cinsiyet)
            if target_gender and sp_g and sp_g != target_gender:
                continue
            filtered_fb.append(sp)
        matched_cands = filtered_fb

    def _cand_clubs_for(sp: Sporcu) -> List[str]:
        clubs = [normalize_tr(sp.birincil_kulup.kulup_adi)] if sp.birincil_kulup else []
        clubs.extend([normalize_tr(h.kulup.kulup_adi) for h in sp.kulup_tarihcesi.all()])
        return clubs

    def _tr_exact_lower(s: str) -> str:
        """Türkçe noktalı/noktasız harf ayrımını koruyarak (ı!=i, ü!=u, ö!=o, ş!=s, ç!=c, ğ!=g) küçük harfe çevirir."""
        out = []
        for ch in s:
            if ch == "İ":
                out.append("i")
            elif ch == "I":
                out.append("ı")
            else:
                out.append(ch.lower())
        return "".join(out)

    def _diacritic_token_compatible(raw_m: str, raw_c: str) -> bool:
        """Görünür harflerde Türkçe aksan/nokta uyumluluğunu denetler (örn. '***ı*' vs 'ŞAHİN' -> False)."""
        lm = re.sub(r"[^a-zçğıöşü0-9*]", "", _tr_exact_lower(raw_m))
        lc = re.sub(r"[^a-zçğıöşü0-9]", "", _tr_exact_lower(raw_c))
        if not lm or not lc:
            return False
        if "*" not in lm:
            return lm == lc or lc.startswith(lm)
        if len(lm) == len(lc):
            return all(m == "*" or m == c for m, c in zip(lm, lc))
        regex_body = re.sub(r"\*+", lambda m: f".{{1,{len(m.group()) + 1}}}", lm)
        return bool(re.match(f"^{regex_body}$", lc))

    def _cand_diacritic_ok(sp: Sporcu) -> bool:
        raw_m_toks = [w for w in clean_masked.split() if w]
        raw_c_toks = [w for w in clean_athlete_name_tags(sp.sporcu_adi).split() if w]
        if len(raw_m_toks) == len(raw_c_toks):
            return all(_diacritic_token_compatible(mt, ct) for mt, ct in zip(raw_m_toks, raw_c_toks))
        if len(raw_m_toks) == 2 and len(raw_c_toks) >= 3:
            return _diacritic_token_compatible(raw_m_toks[0], raw_c_toks[0]) and _diacritic_token_compatible(raw_m_toks[-1], raw_c_toks[-1])
        return False

    def _narrow_same_club_duplicates(cands: List[Sporcu]) -> List[Sporcu]:
        """Aynı kulüpte kalan çoklu adaylarda (ör. bozuk kopya 'Cemre Cci MEN' vs 'Cemre ÇİMEN'
        veya 'Omer IREM' vs 'Ömer ŞİREM') token sayısı ve uzunluk yakınlığına göre daraltır."""
        if len(cands) <= 1:
            return cands
        # 1. Önce birebir token sayısını koruyan adayları tercih et
        same_tok_cnt = [
            sp for sp in cands
            if len([normalize_tr(w) for w in clean_athlete_name_tags(sp.sporcu_adi).split() if w]) == len(norm_m_tokens)
        ]
        if len(same_tok_cnt) == 1:
            return same_tok_cnt
        pool_n = same_tok_cnt if len(same_tok_cnt) > 1 else cands

        # 2. Toplam token uzunluk farkı en küçük olanı seç (tekil en iyi varsa)
        scored = []
        for sp in pool_n:
            ctoks = [normalize_tr(w) for w in clean_athlete_name_tags(sp.sporcu_adi).split() if w]
            if len(ctoks) == len(norm_m_tokens):
                diff = sum(abs(len(mt) - len(ct)) for mt, ct in zip(norm_m_tokens, ctoks))
                scored.append((diff, sp))
        if scored:
            min_diff = min(d for d, _ in scored)
            best = [sp for d, sp in scored if d == min_diff]
            if len(best) == 1:
                return best
        return cands

    # Çoklu aday varsa önce Türkçe nokta/aksan (ı!=i, ü!=u vb.) uyumuyla daralt (0 eşleşirse geri al)
    if len(matched_cands) > 1:
        dia_matched = [sp for sp in matched_cands if _cand_diacritic_ok(sp)]
        if 1 <= len(dia_matched) < len(matched_cands):
            matched_cands = dia_matched

    if len(matched_cands) == 1:
        sp = matched_cands[0]
        return {
            "durum": "basarili",
            "sonuc": "tam_eslesme",
            "bulunan_id": sp.id,
            "sporcu": _serialize_sporcu(sp, 100.0),
            "muhtemel_eslesmeler": [],
            "sorgu": sorgu_info
        }
    elif len(matched_cands) > 1:
        if norm_club:
            if "*" in norm_club:
                m_club_toks = [t for t in norm_club.split() if t]
                exact_club_matched = [
                    sp for sp in matched_cands
                    if any(
                        c and len(m_club_toks) <= len(c.split())
                        and all(token_1to1_match(mt, ct, strict=False) for mt, ct in zip(m_club_toks, c.split()))
                        for c in _cand_clubs_for(sp)
                    )
                ]
            else:
                # 1. Adım: Takım birebir eşleşmesi
                exact_club_matched = [
                    sp for sp in matched_cands
                    if any(c and (norm_club in c or c in norm_club) for c in _cand_clubs_for(sp))
                ]
            if not exact_club_matched and target_year is not None:
                tol_cands = _search_in_pool(target_year, target_gender, strict=False)
                if tol_cands:
                    if "*" in norm_club:
                        m_club_toks = [t for t in norm_club.split() if t]
                        exact_club_matched = [
                            sp for sp in tol_cands
                            if any(
                                c and len(m_club_toks) <= len(c.split())
                                and all(token_1to1_match(mt, ct, strict=False) for mt, ct in zip(m_club_toks, c.split()))
                                for c in _cand_clubs_for(sp)
                            )
                        ]
                    else:
                        exact_club_matched = [
                            sp for sp in tol_cands
                            if any(c and (norm_club in c or c in norm_club) for c in _cand_clubs_for(sp))
                        ]
            if len(exact_club_matched) > 1:
                exact_club_matched = _narrow_same_club_duplicates(exact_club_matched)
            if len(exact_club_matched) == 1:
                sp = exact_club_matched[0]
                return {
                    "durum": "basarili",
                    "sonuc": "tam_eslesme",
                    "bulunan_id": sp.id,
                    "sporcu": _serialize_sporcu(sp, 100.0),
                    "muhtemel_eslesmeler": [],
                    "sorgu": sorgu_info
                }

            # 2. Adım: Takım benzeşmesi (GENCLIK, VE, SPOR, KULUBU vb. ekleri soyarak)
            _CLUB_FILLER = {"GENCLIK", "VE", "SPOR", "KULUBU", "KULUP", "SK", "GSK"}
            core_target = [t for t in norm_club.split() if t not in _CLUB_FILLER]
            core_club_matched = []
            if core_target:
                core_club_matched = [
                    sp for sp in matched_cands
                    if any(
                        c and [t for t in c.split() if t not in _CLUB_FILLER] == core_target
                        for c in _cand_clubs_for(sp)
                    )
                ]
                if len(core_club_matched) > 1:
                    core_club_matched = _narrow_same_club_duplicates(core_club_matched)
                if len(core_club_matched) == 1:
                    sp = core_club_matched[0]
                    return {
                        "durum": "basarili",
                        "sonuc": "tam_eslesme",
                        "bulunan_id": sp.id,
                        "sporcu": _serialize_sporcu(sp, 100.0),
                        "muhtemel_eslesmeler": [],
                        "sorgu": sorgu_info
                    }

            if len(exact_club_matched) > 1:
                matched_cands = exact_club_matched
            elif len(core_club_matched) > 1:
                matched_cands = core_club_matched

        return {
            "durum": "basarili",
            "sonuc": "muhtemel_eslesmeler",
            "bulunan_id": None,
            "sporcu": None,
            "muhtemel_eslesmeler": [_serialize_sporcu(s, 95.0) for s in matched_cands],
            "sorgu": sorgu_info
        }

    return {
        "durum": "bulunamadi",
        "sonuc": "yok",
        "bulunan_id": None,
        "sporcu": None,
        "muhtemel_eslesmeler": [],
        "mesaj": "1-e-1 maskeli desen ile eşleşen sporcu bulunamadı.",
        "sorgu": sorgu_info
    }


def parse_year(val: Any) -> Optional[int]:
    """
    Tarih veya yıl girdisinden 4 basamaklı geçerli doğum yılını çıkarır.
    Örn: '2007', 2007, '07', '24.04.2007', '2007-04-24' -> 2007
    """
    if not val:
        return None
    s = str(val).strip()
    # 4 haneli yıl (1950 - 2035)
    m_full = re.search(r'\b(19\d{2}|20\d{2})\b', s)
    if m_full:
        return int(m_full.group(1))
    # 2 haneli doğum yılı ('07', '11' vb.)
    m_2dig = re.search(r'\b(\d{2})\b', s)
    if m_2dig:
        y = int(m_2dig.group(1))
        return 2000 + y if y <= 35 else 1900 + y
    return None


def match_athlete(
    name: str,
    birth_year_or_date: Any = None,
    club: Optional[str] = None,
    gender: Optional[str] = None,
    limit: int = 10
) -> Dict[str, Any]:
    """
    Sporcu adı ve doğum bilgisine göre arama ve eşleştirme yapar.
    
    Dönüş Formatı:
    {
        "durum": "basarili" | "bulunamadi" | "gecersiz_istek",
        "sonuc": "tam_eslesme" | "muhtemel_eslesmeler" | "yok",
        "bulunan_id": int | None,
        "sporcu": { ... } | None,
        "muhtemel_eslesmeler": [ { ... }, ... ],
        "sorgu": { "ad": ..., "dogum_yili": ..., "kulup": ..., "cinsiyet": ... }
    }
    """
    # 0. Aşama: İsimdeki (FD), (TK), (TD), ferdi vb. etiketleri temizle
    clean_name = clean_athlete_name_tags(name)
    if not clean_name or len(clean_name.strip()) < 2:
        return {
            "durum": "gecersiz_istek",
            "sonuc": "yok",
            "bulunan_id": None,
            "sporcu": None,
            "muhtemel_eslesmeler": [],
            "mesaj": "Geçerli bir sporcu adı belirtilmelidir.",
            "sorgu": {"ad": name, "temiz_ad": clean_name, "dogum_yili": birth_year_or_date, "kulup": club, "cinsiyet": gender}
        }

    # Eğer isimde '*' maskesi varsa 1-e-1 deterministik eşleştiriciye yönlendir
    if '*' in clean_name:
        return match_masked_athlete_exact(
            masked_name=clean_name,
            birth_year=birth_year_or_date,
            gender=gender,
            club=club,
        )

    norm_input = normalize_tr(clean_name)
    target_year = parse_year(birth_year_or_date)
    clean_club = clean_club_name_tags(club)
    norm_club = normalize_tr(clean_club) if clean_club else None

    target_gender = normalize_gender(gender)

    sorgu_info = {
        "ad": name.strip(),
        "temiz_ad": clean_name,
        "normalize_ad": norm_input,
        "dogum_yili": target_year,
        "kulup": clean_club if clean_club else None,
        "cinsiyet": target_gender
    }

    # ---------------------------------------------------------
    # 1. Aşama: Tam Eşleşme (Exact Match) Arama
    # ---------------------------------------------------------
    exact_qs = Sporcu.objects.select_related('birincil_kulup')
    if target_gender:
        exact_qs = exact_qs.filter(Q(cinsiyet__iexact=target_gender) | Q(cinsiyet__isnull=True) | Q(cinsiyet=""))
    if target_year:
        exact_qs = exact_qs.filter(
            Q(dogum_yili=target_year) | Q(yas_dogum_yili=str(target_year)[-2:])
        )

    # İsim birebir aynı mı? (Büyük/küçük harf ve Türkçe harf duyarsız)
    exact_matches = list(exact_qs.filter(Q(sporcu_adi__iexact=clean_name) | Q(sporcu_adi__iexact=name.strip())))
    tokens = [t for t in norm_input.split() if len(t) >= 2]
    if not exact_matches and tokens:
        # Türkçe normalize isim veya kelime sırası bağımsız tam eşleşme kontrolü
        # (SQLite icontains Unicode Türkçe harflerde Ö/O, Ç/C, İ/I ayırdığı için hem ham hem normalize kontrol et)
        raw_tokens = [w for w in clean_name.split() if len(w) >= 2]
        cand_token_filter = Q()
        for tok in set(tokens + raw_tokens):
            cand_token_filter |= Q(sporcu_adi__icontains=tok)
        for sp in exact_qs.filter(cand_token_filter)[:150]:
            sp_clean = clean_athlete_name_tags(sp.sporcu_adi)
            sp_norm = normalize_tr(sp_clean)
            if sp_norm == norm_input or sorted(sp_norm.split()) == sorted(tokens):
                if sp not in exact_matches:
                    exact_matches.append(sp)
        # SQLite icontains Türkçe karakterli (Özgür, Çiğdem, Işık) kaydı kaçırdıysa yıl/cinsiyet havuzunda Python ile ara
        if not exact_matches and target_year:
            sorted_tokens = sorted(tokens)
            matched_ids = [
                sp_id
                for sp_id, sp_adi in exact_qs.values_list("id", "sporcu_adi")
                if (
                    normalize_tr(clean_athlete_name_tags(sp_adi)) == norm_input
                    or sorted(normalize_tr(clean_athlete_name_tags(sp_adi)).split()) == sorted_tokens
                )
            ]
            if matched_ids:
                exact_matches = list(Sporcu.objects.filter(id__in=matched_ids).select_related("birincil_kulup"))

    # Doğum yılı +-1 toleransı ve kulüp geçmişi ile tam isim eşleşmesi kontrolü
    if not exact_matches and target_year and norm_club:
        tol_filter = Q(dogum_yili__in=[target_year, target_year - 1, target_year + 1]) | Q(yas_dogum_yili=str(target_year)[-2:])
        if target_gender:
            tol_filter &= (Q(cinsiyet__iexact=target_gender) | Q(cinsiyet__isnull=True) | Q(cinsiyet=""))
        cand_tol = list(Sporcu.objects.filter(tol_filter, Q(sporcu_adi__iexact=clean_name) | Q(sporcu_adi__iexact=name.strip())).select_related('birincil_kulup'))
        if not cand_tol and tokens:
            cand_tol = list(Sporcu.objects.filter(tol_filter, sporcu_adi__iexact=" ".join(tokens)).select_related('birincil_kulup'))
        for sp in cand_tol:
            cand_clubs = [normalize_tr(sp.birincil_kulup.kulup_adi)] if sp.birincil_kulup else []
            cand_clubs.extend([normalize_tr(h.kulup.kulup_adi) for h in sp.kulup_tarihcesi.all()])
            if any(c and (norm_club in c or c in norm_club) for c in cand_clubs):
                exact_matches.append(sp)

    if len(exact_matches) == 1:
        sp = exact_matches[0]
        return {
            "durum": "basarili",
            "sonuc": "tam_eslesme",
            "bulunan_id": sp.id,
            "sporcu": _serialize_sporcu(sp),
            "muhtemel_eslesmeler": [],
            "sorgu": sorgu_info
        }
    elif len(exact_matches) > 1:
        # Aynı isim ve doğum yılında birden fazla sporcu varsa kulüp veya okul ile filtrele (tekil eşleşme şartı)
        if norm_club:
            club_matched_exact = []
            for sp in exact_matches:
                aktif_k = sp.aktif_kulup()
                k_norm = normalize_tr(aktif_k.kulup_adi) if aktif_k else ""
                okul_norm = normalize_tr(sp.okul()) if sp.okul() else ""
                cand_clubs = [k_norm, okul_norm]
                cand_clubs.extend([normalize_tr(h.kulup.kulup_adi) for h in sp.kulup_tarihcesi.all()])
                if any(c and (norm_club in c or c in norm_club) for c in cand_clubs):
                    club_matched_exact.append(sp)
            if len(club_matched_exact) == 1:
                sp = club_matched_exact[0]
                return {
                    "durum": "basarili",
                    "sonuc": "tam_eslesme",
                    "bulunan_id": sp.id,
                    "sporcu": _serialize_sporcu(sp),
                    "muhtemel_eslesmeler": [],
                    "sorgu": sorgu_info
                }
            if len(club_matched_exact) > 1:
                exact_matches = club_matched_exact
        # Kulüp uyuşmadıysa muhtemel olarak hepsini sun
        return {
            "durum": "basarili",
            "sonuc": "muhtemel_eslesmeler",
            "bulunan_id": None,
            "sporcu": None,
            "muhtemel_eslesmeler": [_serialize_sporcu(s, 99.0) for s in exact_matches],
            "sorgu": sorgu_info
        }

    # ---------------------------------------------------------
    # 2. Aşama: Muhtemel Adaylar (Fuzzy / Probable Matches) Arama
    # ---------------------------------------------------------
    tokens = [t for t in norm_input.split() if len(t) >= 2]
    cand_filter = Q()
    if target_year:
        # Hedef yıl veya +-1 yıl toleransı
        cand_filter &= (
            Q(dogum_yili__in=[target_year, target_year - 1, target_year + 1]) |
            Q(yas_dogum_yili=str(target_year)[-2:])
        )
    if target_gender:
        cand_filter &= (Q(cinsiyet__iexact=target_gender) | Q(cinsiyet__isnull=True) | Q(cinsiyet=""))

    # Aday havuzu önceliklendirme: Önce TÜM tokenları içerenleri al
    pool_qs = []
    if len(tokens) >= 2:
        all_tokens_filter = Q()
        for tok in tokens:
            all_tokens_filter &= Q(sporcu_adi__icontains=tok)
        pool_qs.extend(list(Sporcu.objects.filter(cand_filter & all_tokens_filter).select_related('birincil_kulup')[:100]))

    if len(pool_qs) < 50 and tokens:
        exist_ids = {p.id for p in pool_qs}
        partial_filter = Q()
        for tok in tokens:
            partial_filter |= Q(sporcu_adi__icontains=tok)
        extra = Sporcu.objects.filter(cand_filter & partial_filter).exclude(id__in=exist_ids).select_related('birincil_kulup')[:150]
        pool_qs.extend(list(extra))

    scored_candidates: List[Dict[str, Any]] = []

    for sp in pool_qs:
        cand_norm = normalize_tr(sp.sporcu_adi)
        if not cand_norm:
            continue

        # Cinsiyet zıtlığı kontrolü
        if target_gender and sp.cinsiyet:
            sp_gen = sp.cinsiyet.strip().upper()
            if sp_gen and sp_gen != target_gender:
                continue

        # İlk ad ve soyad benzerliği ayrımı (Farklı ilk adları kesinlikle engelle)
        c_tokens = cand_norm.split()
        if len(tokens) >= 2 and len(c_tokens) >= 2:
            first_in = ' '.join(tokens[:-1])
            first_cand = ' '.join(c_tokens[:-1])
            sur_in = tokens[-1]
            sur_cand = c_tokens[-1]

            f_ratio = fuzz.ratio(first_in, first_cand) if fuzz else 100
            s_ratio = fuzz.ratio(sur_in, sur_cand) if fuzz else 100

            # İlk adlar tamamen farklıysa (Örn: Ömer vs Merve) -> kesinlikle elenir
            if f_ratio < 70.0 and not (first_in in first_cand or first_cand in first_in):
                continue
            # Soyadlar tamamen farklıysa -> elenir
            if s_ratio < 70.0:
                continue

        if fuzz:
            r_sort = fuzz.token_sort_ratio(norm_input, cand_norm)
            r_ratio = fuzz.ratio(norm_input, cand_norm)
            score = max(r_sort, r_ratio)
        else:
            # Fallback (difflib)
            import difflib
            score = difflib.SequenceMatcher(None, norm_input, cand_norm).ratio() * 100

        # Doğum yılı ve kulüp bonusları sadece temel ad benzerliği yüksekse (>= 75) eklenir
        if score >= 75.0:
            if target_year and sp.dogum_yili == target_year:
                score += 5
            elif target_year and sp.dogum_yili in [target_year - 1, target_year + 1]:
                score += 2

            if norm_club:
                cand_clubs = [normalize_tr(sp.birincil_kulup.kulup_adi)] if sp.birincil_kulup else []
                cand_clubs.extend([normalize_tr(h.kulup.kulup_adi) for h in sp.kulup_tarihcesi.all()])
                if any(c and (norm_club in c or c in norm_club) for c in cand_clubs):
                    score += 8

        score = min(round(float(score), 1), 99.5)

        # %50 üzeri benzerlik barajı
        if score >= 50.0:
            scored_candidates.append(_serialize_sporcu(sp, score))

    scored_candidates.sort(key=lambda x: x.get("benzerlik_orani", 0), reverse=True)
    top_candidates = scored_candidates[:limit]

    # Eğer en üstteki aday %98+ ve doğum yılı tam uyuyorsa tam eşleşme say
    if top_candidates and top_candidates[0].get("benzerlik_orani", 0) >= 97.0 and target_year:
        top_sp_data = top_candidates[0]
        if top_sp_data.get("dogum_yili") == target_year:
            return {
                "durum": "basarili",
                "sonuc": "tam_eslesme",
                "bulunan_id": top_sp_data["id"],
                "sporcu": top_sp_data,
                "muhtemel_eslesmeler": [],
                "sorgu": sorgu_info
            }

    if top_candidates:
        return {
            "durum": "basarili",
            "sonuc": "muhtemel_eslesmeler",
            "bulunan_id": None,
            "sporcu": None,
            "muhtemel_eslesmeler": top_candidates,
            "sorgu": sorgu_info
        }

    return {
        "durum": "bulunamadi",
        "sonuc": "yok",
        "bulunan_id": None,
        "sporcu": None,
        "muhtemel_eslesmeler": [],
        "mesaj": "Veritabanında eşleşen veya benzer sporcu bulunamadı.",
        "sorgu": sorgu_info
    }


def _serialize_sporcu(sp: Sporcu, benzerlik: Optional[float] = None) -> Dict[str, Any]:
    """Sporcu nesnesini JSON uyumlu sözlüğe dönüştürür."""
    aktif_k = sp.aktif_kulup()
    okul_adi = sp.okul()
    data = {
        "id": sp.id,
        "sporcu_adi": sp.sporcu_adi,
        "dogum_yili": sp.dogum_yili,
        "yas_dogum_yili": sp.yas_dogum_yili,
        "cinsiyet": sp.cinsiyet,
        "kulup": aktif_k.kulup_adi if aktif_k else (sp.birincil_kulup.kulup_adi if sp.birincil_kulup else "Kulüpsüz / Ferdi"),
        "okul": okul_adi,
        "toplam_yaris_sayisi": sp.toplam_yaris_sayisi,
        "son_yaris_tarihi": sp.son_yaris_tarihi,
        "profil_url": f"/sporcular/{sp.id}/"
    }
    if benzerlik is not None:
        data["benzerlik_orani"] = benzerlik
    return data

