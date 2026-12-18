# -*- coding: utf-8 -*-
import hashlib
import json
import re
from functools import wraps
from typing import Any, Dict, Optional, Tuple
from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse


STROKE_MAP = {
    'SERBEST': 'free',
    'SIRTUSTU': 'back',
    'SIRTÜSTÜ': 'back',
    'KURBAGALAMA': 'breast',
    'KURBAĞALAMA': 'breast',
    'KELEBEK': 'fly',
    'KARISIK': 'medley',
    'KARIŞIK': 'medley',
}


def map_stroke(stil: Optional[str]) -> str:
    """Türkçe stil adını standart API enum değerine çevirir."""
    if not isinstance(stil, str) or not stil.strip():
        return 'other'
    normalized = stil.strip().upper()
    return STROKE_MAP.get(normalized, 'other')


def seconds_to_cs(val: Any) -> Optional[int]:
    """Saniye değerini (float, int veya '00:28.45' metin) tam sayı centisaniyeye çevirir."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        if val <= 0:
            return None
        return int(round(float(val) * 100))

    val_str = str(val).strip().upper()
    if not val_str or val_str in ('BEKLENIYOR', 'BEKLENİYOR', 'DNS', 'DQ', 'DNF', 'NT', 'NT.', '-'):
        return None

    # mm:ss.SS veya ss.SS formatını ayrıştır
    try:
        parts = val_str.replace(',', '.').split(':')
        if len(parts) == 3:  # hh:mm:ss.SS
            h, m, s = float(parts[0]), float(parts[1]), float(parts[2])
            tot = h * 3600 + m * 60 + s
            return int(round(tot * 100))
        elif len(parts) == 2:  # mm:ss.SS
            m, s = float(parts[0]), float(parts[1])
            tot = m * 60 + s
            return int(round(tot * 100))
        elif len(parts) == 1:  # ss.SS
            s = float(parts[0])
            if s > 0:
                return int(round(s * 100))
    except (ValueError, TypeError):
        return None
    return None


def map_result_status(derece: Optional[str], sira: Optional[str]) -> str:
    """Derece ve sıra metnine göre standart sonuç durumu döner."""
    d_norm = (derece or '').strip().upper()
    s_norm = (sira or '').strip().upper()

    if 'BEKLEN' in d_norm or 'BEKLEN' in s_norm:
        return 'WAITING'
    if any(tok in d_norm or tok in s_norm for tok in ('DNS', 'GIRMEDI', 'GİRMEDİ', 'BAŞLAMADI', 'BASLAMADI')):
        return 'DNS'
    if any(tok in d_norm or tok in s_norm for tok in ('DSQ', 'DQ', 'DISK', 'DİSK', 'İPTAL', 'IPTAL')):
        return 'DQ'
    if any(tok in d_norm or tok in s_norm for tok in ('DNF', 'TERK', 'BİTİREMEDİ', 'BITIREMEDI')):
        return 'DNF'
    return 'OK'


def parse_qualifying_standard(baraj_text: Optional[str]) -> Optional[Dict[str, Any]]:
    """Baraj metnini (A1, A2, B1 vb.) ayrıştırıp nesne olarak döner."""
    if not baraj_text:
        return None
    b = baraj_text.strip().upper()
    if not b or b in ('-', 'HAYIR', 'GEÇMEDİ', 'GECMEDI', 'YOK', '0'):
        return None
    return {
        'passed': True,
        'badge': baraj_text.strip()
    }


def detect_course(text_or_event: Any) -> str:
    """Müsabaka adı veya kaynak metninden havuz tipini (25m / 50m) tespit eder."""
    raw = str(text_or_event or '').upper()
    if '25M' in raw or '25 M' in raw or 'KISA KULVAR' in raw:
        return 'SC'
    if '50M' in raw or '50 M' in raw or 'UZUN KULVAR' in raw:
        return 'LC'
    return 'LC'  # TYF varsayılanı genellikle 50m'dir


def compute_age_group_info(result: Any, event_year: Optional[int] = None) -> Tuple[str, int]:
    """
    Sonuç satırı için yalnızca parse edilen resmi yaş grubunu (yas_grubu) ve
    sıralama anahtarını döndürür. Parse edilen yaş grubu yoksa yeni grup türetmez.
    """
    raw_group = str(getattr(result, 'yas_grubu', '') or '').strip()
    if raw_group:
        if raw_group.isdigit() and int(raw_group) > 0:
            age_num = int(raw_group)
            return (f'{age_num} Yaş', age_num)
        m_num = re.search(r'\d+', raw_group)
        order_num = int(m_num.group(0)) if m_num else 900
        return (raw_group, order_num)

    return ('Genel Sıralama', 999)


def api_response(data: Any, status: int = 200, request=None, cache_seconds: int = 0) -> HttpResponse:
    """
    Standart Mobil API JSON yanıtı üretir.
    ETag başlığı oluşturur; istemcinin If-None-Match başlığı eşleşirse 304 döner.
    """
    body_str = json.dumps(data, ensure_ascii=False)
    etag = f'"{hashlib.md5(body_str.encode("utf-8")).hexdigest()}"'

    if request and request.headers.get('If-None-Match') == etag:
        resp = HttpResponse(status=304)
        resp['ETag'] = etag
        resp['Access-Control-Allow-Origin'] = '*'
        return resp

    resp = HttpResponse(body_str, content_type='application/json; charset=utf-8', status=status)
    resp['ETag'] = etag
    resp['Access-Control-Allow-Origin'] = '*'
    resp['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
    resp['Access-Control-Allow-Headers'] = 'X-App-Key, Content-Type, If-None-Match, Authorization'

    if cache_seconds > 0 and not (settings.DEBUG or getattr(settings, 'DISABLE_API_CACHE', False)):
        resp['Cache-Control'] = f'public, max-age={cache_seconds}'
    else:
        resp['Cache-Control'] = 'no-store, no-cache, must-revalidate'

    return resp


def api_error(code: str, message: str, status: int = 400) -> HttpResponse:
    """Standart hata nesnesi döndürür."""
    return api_response({'error': {'code': code, 'message': message}}, status=status)


def cache_api_response(ttl: int, http_max_age: Optional[int] = None):
    """
    GET endpoint'leri için sunucu tarafı (Redis / LocMemCache) önbellek dekoratörü.
    Önbellekte veri varsa DB sorgusu ve JSON serileştirmesi yapmadan yanıt (veya 304) döner.
    `http_max_age` verilirse Cache-Control başlığı için ayrı süre kullanılır.
    """
    client_max_age = ttl if http_max_age is None else http_max_age

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if request.method != 'GET' or ttl <= 0 or settings.DEBUG or getattr(settings, 'DISABLE_API_CACHE', False):
                return view_func(request, *args, **kwargs)

            raw_key = f"{request.scheme}://{request.get_host()}{request.get_full_path()}"
            effective_ttl = ttl
            if '/live/' in request.path:
                try:
                    m_live = re.search(r'/live/(\d+)/', request.path)
                    if m_live:
                        from sonuclar.live_redis import get_live_meet_version
                        raw_key = f"{raw_key}|mv={get_live_meet_version(int(m_live.group(1)))}"
                    else:
                        from sonuclar.live_redis import get_live_global_version
                        raw_key = f"{raw_key}|lv={get_live_global_version()}"
                except Exception:
                    pass
            elif '/athletes/' in request.path:
                # Global canlı yarış sürümü tüm sporcu profillerini her 5 sn'de bir patlatmamalı;
                # en fazla 120 sn'lik taze TTL ile sporcu önbelleği yüksek hit oranında tutulur.
                effective_ttl = min(ttl, 120)
            cache_key = f"mobile_api:v1:{hashlib.md5(raw_key.encode('utf-8')).hexdigest()}"
            cached = cache.get(cache_key)
            if cached is not None:
                body_bytes, etag, status_code = cached
                if etag and request.headers.get('If-None-Match') == etag:
                    resp = HttpResponse(status=304)
                    resp['ETag'] = etag
                    resp['Access-Control-Allow-Origin'] = '*'
                    resp['X-Cache'] = 'HIT'
                    return resp
                resp = HttpResponse(body_bytes, content_type='application/json; charset=utf-8', status=status_code)
                if etag:
                    resp['ETag'] = etag
                resp['Access-Control-Allow-Origin'] = '*'
                resp['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
                resp['Access-Control-Allow-Headers'] = 'X-App-Key, Content-Type, If-None-Match, Authorization'
                if client_max_age > 0:
                    resp['Cache-Control'] = f'public, max-age={client_max_age}'
                else:
                    resp['Cache-Control'] = 'no-store, no-cache, must-revalidate'
                resp['X-Cache'] = 'HIT'
                return resp

            resp = view_func(request, *args, **kwargs)
            if resp.status_code == 200 and resp.content:
                cache.set(cache_key, (resp.content, resp.get('ETag', ''), 200), effective_ttl)
                resp['X-Cache'] = 'MISS'
            return resp
        return _wrapped
    return decorator


class MobileApiCorsMiddleware:
    """Flutter Web gibi tarayıcı istemcileri için /api/v1/ CORS ve OPTIONS preflight desteği."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith('/api/v1/'):
            if request.method == 'OPTIONS':
                resp = HttpResponse(status=200)
            else:
                resp = self.get_response(request)
            resp['Access-Control-Allow-Origin'] = '*'
            resp['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
            resp['Access-Control-Allow-Headers'] = 'X-App-Key, Content-Type, If-None-Match, Authorization'
            return resp
        return self.get_response(request)


def build_athlete_pb_map(athlete_ids, target_course=None):
    """Verilen sporcu ID'leri için (sporcu_id, mesafe, stroke, course) -> (pb_time, pb_cs) haritası üretir."""
    clean_ids = [aid for aid in set(athlete_ids) if aid]
    if not clean_ids:
        return {}

    from sonuclar.models import YarisSonucu

    qs = (
        YarisSonucu.objects
        .filter(
            sporcu_id__in=clean_ids,
            derece_saniye__gt=0,
            mesafe__isnull=False,
            stil__isnull=False,
        )
        .select_related('event')
        .only(
            'sporcu_id', 'mesafe', 'stil', 'derece', 'derece_saniye', 'sira',
            'event__musabaka_adi', 'event__kaynak_turu',
        )
        .order_by('derece_saniye')
    )

    pb_map = {}
    for r in qs:
        if map_result_status(r.derece, r.sira) != 'OK':
            continue
        pb_cs = seconds_to_cs(r.derece_saniye or r.derece)
        if not pb_cs or pb_cs <= 0:
            continue
        course = detect_course(
            (r.event.musabaka_adi or r.event.kaynak_turu) if r.event else ''
        )
        if target_course and course != target_course:
            continue
        key = (r.sporcu_id, r.mesafe, map_stroke(r.stil), course)
        if key not in pb_map:
            pb_str = (r.derece or '').strip()
            if not pb_str or pb_str == 'Bekleniyor':
                mins = pb_cs // 6000
                secs = (pb_cs % 6000) // 100
                cs_rem = pb_cs % 100
                pb_str = f'{mins}:{secs:02d}.{cs_rem:02d}' if mins > 0 else f'{secs}.{cs_rem:02d}'
            elif pb_str.startswith('00:'):
                pb_str = pb_str[3:]
            pb_map[key] = (pb_str, pb_cs)
    return pb_map


def serialize_race_result(
    r,
    *,
    time_cs=None,
    seed_cs=None,
    res_status=None,
    qualifying_standard=None,
    pb_time=None,
    pb_time_cs=None,
    source='official',
    include_splits=True,
    age_group=None,
    age_group_order=None,
    athlete_obj=None,
):
    """Canlı yarış, müsabaka detayı ve sporcu geçmişi için tekil RaceResult JSON şeması."""
    if time_cs is None:
        time_cs = seconds_to_cs(getattr(r, 'derece_saniye', None) or getattr(r, 'derece', None))
    if seed_cs is None:
        seed_cs = seconds_to_cs(getattr(r, 'giris_derecesi', None))
    if res_status is None:
        res_status = map_result_status(getattr(r, 'derece', None), getattr(r, 'sira', None))

    athlete = athlete_obj or getattr(r, 'sporcu', None)
    athlete_id = getattr(r, 'sporcu_id', None) or (athlete.id if athlete else 0)
    club = getattr(r, 'kulup', None)
    splits = getattr(r, 'ara_dereceler', None)
    warning_note = (getattr(r, 'uyari_notu', None) or '').strip() or None
    est_time = (getattr(r, 'tahmini_saat', None) or '').strip() or None
    derece = getattr(r, 'derece', None)
    puan = getattr(r, 'puan', None)

    return {
        'id': r.id,
        'event_no': str(getattr(r, 'yaris_no', None) or '').strip(),
        'day': getattr(r, 'gun', None),
        'estimated_time': est_time,
        'distance': getattr(r, 'mesafe', None),
        'stroke': map_stroke(getattr(r, 'stil', None)),
        'stroke_label': (getattr(r, 'stil', None) or '').strip(),
        'heat': (getattr(r, 'seri', None) or '').strip(),
        'lane': getattr(r, 'kulvar', None),
        'rank': str(getattr(r, 'sira', None) or '').strip(),
        'time': derece if derece != 'Bekleniyor' else None,
        'time_cs': time_cs if res_status == 'OK' else None,
        'seed_time': (getattr(r, 'giris_derecesi', None) or '').strip() or None,
        'seed_time_cs': seed_cs,
        'pb_time': pb_time,
        'pb_time_cs': pb_time_cs,
        'result_status': res_status,
        'warning_note': warning_note,
        'points': puan if (puan and puan > 0) else None,
        'qualifying_standard': qualifying_standard,
        'source': source,
        'split_times': (
            splits if (include_splits and isinstance(splits, dict) and splits) else None
        ),
        'age_group': age_group,
        'age_group_order': age_group_order,
        'athlete': {
            'id': athlete_id,
            'name': athlete.sporcu_adi if athlete else '',
            'birth_year': athlete.dogum_yili if athlete else None,
            'age': getattr(r, 'hesaplanan_yas', None) or None,
        },
        'club': {
            'id': getattr(r, 'kulup_id', None),
            'name': club.kulup_adi if club else 'Ferdi',
        } if club else None,
    }

