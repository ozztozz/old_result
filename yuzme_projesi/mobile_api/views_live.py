# -*- coding: utf-8 -*-
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Optional
from django.db.models import Count, Q
from django.views.decorators.http import require_GET
from sonuclar.models import BarajKurali, CanliYaris, YarisSonucu
from sonuclar.live_redis import (
    get_live_meet_snapshot,
    get_live_meet_version,
    set_live_meet_snapshot,
)
from sonuclar.local_baraj_parser import _fold_tr, _normalize_stil, evaluate_baraj_for_result
from .utils import (
    api_response,
    api_error,
    cache_api_response,
    build_athlete_pb_map,
    serialize_race_result,
    seconds_to_cs,
    map_result_status,
    map_stroke,
    parse_qualifying_standard,
    detect_course,
    compute_age_group_info,
)

TR_TIMEZONE = dt_timezone(timedelta(hours=3))


def _norm_baraj_gender(raw_gender: str) -> str:
    g = _fold_tr(raw_gender or "")
    if "erkek" in g:
        return "erkek"
    if "kadin" in g or "bayan" in g:
        return "kadin"
    return ""


def _is_relay_or_corrupted_baraj(baraj_text: str, stil_text: str) -> bool:
    s_low = (stil_text or "").lower()
    if "bayrak" in s_low or "4x" in s_low or "4 x" in s_low:
        return True
    b_raw = (baraj_text or "").strip()
    if not b_raw:
        return False
    # Bayrak yarışı sporcu listelerinin yanlışlıkla baraj sütununa yazıldığı kayıtları ele
    if "*" in b_raw or ("(" in b_raw and ")" in b_raw and "," in b_raw):
        return True
    return False


_TR_SHORT_MONTHS = {
    "01": "Oca",
    "02": "Şub",
    "03": "Mar",
    "04": "Nis",
    "05": "May",
    "06": "Haz",
    "07": "Tem",
    "08": "Ağu",
    "09": "Eyl",
    "10": "Eki",
    "11": "Kas",
    "12": "Ara",
}


def _format_short_tr_date(date_iso: str) -> str:
    m = re.match(r"^(\d{4})-(\d{2})-\d{2}$", str(date_iso or "").strip())
    if not m:
        return ""
    year, month = m.group(1), m.group(2)
    m_name = _TR_SHORT_MONTHS.get(month)
    return f"{m_name} {year}" if m_name else year


def _format_baraj_meet_name(rule, rule_date: str = "") -> str:
    """Baraj kuralı için en okunaklı şampiyona/belge adını ve kısa tarihini döndürür."""
    if rule.belge and getattr(rule.belge, "baslik", None):
        name = str(rule.belge.baslik).strip()
    elif rule.event and getattr(rule.event, "musabaka_adi", None):
        name = str(rule.event.musabaka_adi).strip()
    else:
        name = str(rule.baraj_adi or "Katılım Barajı").strip()

    short_dt = _format_short_tr_date(rule_date)
    if short_dt and short_dt.lower() not in name.lower():
        name = f"{name} ({short_dt})"
    return name


def _extract_rule_date_iso(rule) -> str:
    """Baraj kuralının başlangıç tarihini YYYY-MM-DD olarak döndürür."""
    for cand in (
        getattr(rule.belge, "baslangic_tarihi", None) if rule.belge else None,
        getattr(rule.event, "yaris_tarihi_baslangic", None) if rule.event else None,
    ):
        s = str(cand or "").strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
            return s
    return ""


def _build_baraj_rule_index(course_label: str, min_date_iso: str = ""):
    """Aktif havuz tipine ve yarış tarihinden sonrasına göre Katılım Barajı kurallarını indeksler."""
    index = defaultdict(list)
    qs = (
        BarajKurali.objects.select_related("belge", "event")
        .filter(havuz=course_label, sure_saniye__gt=0)
        .exclude(baraj_turu__icontains="Harc")
        .only(
            "baraj_adi",
            "baraj_turu",
            "havuz",
            "cinsiyet",
            "yas_etiketi",
            "mesafe",
            "stil",
            "dogum_yillari",
            "max_dogum_yili",
            "min_yas",
            "max_yas",
            "sure",
            "sure_saniye",
            "belge__baslik",
            "belge__baslangic_tarihi",
            "event__musabaka_adi",
            "event__yaris_tarihi_baslangic",
        )
    )
    for rule in qs:
        rule_date = _extract_rule_date_iso(rule)
        if min_date_iso and rule_date and rule_date < min_date_iso:
            continue
        g_key = _norm_baraj_gender(rule.cinsiyet)
        s_key = _normalize_stil(rule.stil or "")
        if not g_key or not s_key or not rule.mesafe:
            continue
        index[(g_key, int(rule.mesafe), s_key)].append((rule_date, rule))
    return index


def _match_baraj_kurali(rule_index, gender_key: str, mesafe: int, stil_key: str, derece_sn: float, birth_year, age):
    rules = rule_index.get((gender_key, mesafe, stil_key))
    if not rules:
        return []
    matched = []
    seen_meets = set()
    # Tarihe göre en yakın şampiyonalar önce gelsin
    sorted_rules = sorted(rules, key=lambda item: (item[0] or "9999-99-99", float(item[1].sure_saniye)))
    for rule_date, rule in sorted_rules:
        if derece_sn > float(rule.sure_saniye):
            continue
        has_age_constraint = False
        matched_age = False
        if rule.dogum_yillari:
            has_age_constraint = True
            if birth_year and birth_year in rule.dogum_yillari:
                matched_age = True
        if not matched_age and rule.max_dogum_yili:
            has_age_constraint = True
            if birth_year and birth_year <= int(rule.max_dogum_yili):
                matched_age = True
        if not matched_age and (rule.min_yas is not None or rule.max_yas is not None):
            has_age_constraint = True
            if age is not None:
                lo_ok = rule.min_yas is None or age >= int(rule.min_yas)
                hi_ok = rule.max_yas is None or age <= int(rule.max_yas)
                if lo_ok and hi_ok:
                    matched_age = True
        if has_age_constraint and not matched_age:
            continue

        meet_name = _format_baraj_meet_name(rule, rule_date)
        dedup_key = (meet_name.lower(), rule_date)
        if dedup_key in seen_meets:
            continue
        seen_meets.add(dedup_key)
        matched.append({
            "meet_name": meet_name,
            "date": rule_date or None,
            "standard_time": (rule.sure or "").strip() or None,
            "pool": rule.havuz or None,
            "age_label": (rule.yas_etiketi or "").strip() or None,
        })
    return matched


def _evaluate_live_qualifying_standard(r, live, course_code: str, event_year: int, rule_index):
    """Canlı sonuç satırı için Katılım Barajı geçti/geçmedi bilgisini döndürür."""
    stil_text = (r.stil or "").strip()
    if _is_relay_or_corrupted_baraj(r.baraj, stil_text):
        return None

    stored = parse_qualifying_standard(r.baraj)
    if stored:
        if "harc" in _fold_tr(stored.get("badge", "")):
            return None
        return stored

    sec = r.derece_saniye
    if not sec or sec <= 0 or not r.mesafe or not stil_text:
        return None

    birth_year = r.sporcu.dogum_yili if (r.sporcu and r.sporcu.dogum_yili) else None
    eff_age = r.hesaplanan_yas or r.sporcu_yas
    if not birth_year and eff_age and eff_age > 0 and event_year:
        birth_year = event_year - int(eff_age)
    if not eff_age and birth_year and event_year:
        eff_age = event_year - int(birth_year)

    if isinstance(live.barajlar, dict) and live.barajlar.get("barajlar"):
        passed_label = evaluate_baraj_for_result(
            live.barajlar,
            cinsiyet=r.cinsiyet or "",
            mesafe=int(r.mesafe),
            stil=stil_text,
            derece_saniye=float(sec),
            birth_year=birth_year,
            course=course_code,
        )
        if passed_label and "harc" not in _fold_tr(passed_label):
            return {"passed": True, "badge": passed_label, "details": []}

    g_key = _norm_baraj_gender(r.cinsiyet or "")
    s_key = _normalize_stil(stil_text)
    if g_key and s_key:
        details = _match_baraj_kurali(
            rule_index,
            g_key,
            int(r.mesafe),
            s_key,
            float(sec),
            birth_year,
            eff_age,
        )
        if details:
            return {
                "passed": True,
                "badge": "Katılım Barajı",
                "details": details,
            }
    return None


def _extract_live_meet_dates(m: CanliYaris):
    """Müsabakanın (baslangic_iso, bitis_iso) tarihlerini döndürür."""
    start_iso = ""
    end_iso = ""
    if m.event_id and m.event:
        cand_s = str(m.event.yaris_tarihi_baslangic or "").strip()
        cand_e = str(m.event.yaris_tarihi_bitis or "").strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", cand_s):
            start_iso = cand_s
        if re.match(r"^\d{4}-\d{2}-\d{2}$", cand_e):
            end_iso = cand_e

    if not start_iso or not end_iso:
        raw_t = (m.gosterilen_tarih or m.tarih or "").strip()
        if raw_t and raw_t != "-":
            m_iso = re.search(r"(\d{4}-\d{2}-\d{2})", raw_t)
            if m_iso:
                if not start_iso:
                    start_iso = m_iso.group(1)
            else:
                from sonuclar.live_helpers import parse_tr_date_range
                p_start, p_end = parse_tr_date_range(raw_t)
                if not start_iso and p_start:
                    start_iso = p_start
                if not end_iso and p_end:
                    end_iso = p_end

    if not end_iso and start_iso:
        end_iso = start_iso
    return start_iso, end_iso


def _live_meet_sort_key(m: CanliYaris, today_iso: str = ""):
    start_iso, end_iso = _extract_live_meet_dates(m)
    is_live_today = 1 if (today_iso and start_iso and end_iso and start_iso <= today_iso <= end_iso) else 0
    is_active = 1 if (m.durum or "").upper() in ("ISLENIYOR", "BEKLIYOR", "BEKLEMEDE") else 0
    athlete_count = int(m.eklenen_kayit_sayisi or 0)
    ts = m.olusturulma_tarihi.timestamp() if m.olusturulma_tarihi else 0.0
    return (is_live_today, is_active, start_iso or "", athlete_count, ts, m.id)


def _collect_active_live_meets(today_tr):
    """Önümüzdeki 10 gün içinde başlayacak ve 1 haftadan eski olmayan (start listesi bulunan) canlı yarışlar."""
    week_ago_iso = (today_tr - timedelta(days=7)).isoformat()
    ten_days_ahead_iso = (today_tr + timedelta(days=10)).isoformat()

    qs = (
        CanliYaris.objects.select_related('event')
        .filter(Q(toplam_start_listesi__gt=0) | Q(islenen_start_listesi__gt=0))
        .exclude(event__yaris_tarihi_bitis__startswith='20', event__yaris_tarihi_bitis__lt=week_ago_iso)
        .exclude(event__yaris_tarihi_baslangic__startswith='20', event__yaris_tarihi_baslangic__gt=ten_days_ahead_iso)
    )

    filtered = []
    for m in qs:
        if (m.toplam_start_listesi or 0) <= 0 and (m.islenen_start_listesi or 0) <= 0:
            continue

        start_iso, end_iso = _extract_live_meet_dates(m)
        if start_iso:
            if start_iso > ten_days_ahead_iso:
                continue
            if end_iso and end_iso < week_ago_iso:
                continue
        else:
            if m.olusturulma_tarihi:
                created_tr = m.olusturulma_tarihi.astimezone(TR_TIMEZONE).date()
                if created_tr.isoformat() < week_ago_iso or created_tr.isoformat() > ten_days_ahead_iso:
                    continue

        filtered.append(m)
    return filtered


def _serialize_live_meets(meets, today_tr):
    event_ids = [m.event_id for m in meets if m.event_id]
    event_year_map = {}
    for m in meets:
        if m.event_id:
            s_iso, _ = _extract_live_meet_dates(m)
            yr = int(s_iso[:4]) if (s_iso and len(s_iso) >= 4 and s_iso[:4].isdigit()) else today_tr.year
            event_year_map[m.event_id] = yr

    age_range_by_event = {}
    if event_ids:
        agg_rows = (
            YarisSonucu.objects.filter(event_id__in=event_ids)
            .values('event_id', 'hesaplanan_yas', 'sporcu__dogum_yili')
            .annotate(cnt=Count('id'))
        )
        counts_by_event = defaultdict(Counter)
        for row in agg_rows:
            eid = row['event_id']
            cnt = row['cnt'] or 0
            if cnt <= 0:
                continue
            age = row.get('hesaplanan_yas')
            if not (age and 0 < age < 100):
                by = row.get('sporcu__dogum_yili')
                if by and by > 1900:
                    yr = event_year_map.get(eid, today_tr.year)
                    calc = yr - int(by)
                    if 0 < calc < 100:
                        age = calc
            if age and 0 < age < 100:
                counts_by_event[eid][int(age)] += cnt

        for eid, age_counter in counts_by_event.items():
            total_cnt = sum(age_counter.values())
            if total_cnt <= 0:
                continue
            min_threshold = 1 if total_cnt < 10 else max(3, int(total_cnt * 0.03))
            valid_ages = [a for a, c in age_counter.items() if c >= min_threshold]
            if not valid_ages:
                valid_ages = list(age_counter.keys())
            min_a = min(valid_ages)
            max_a = max(valid_ages)
            age_range_by_event[eid] = (
                f'{min_a} Yaş' if min_a == max_a else f'{min_a}–{max_a} Yaş'
            )

    data = []
    for m in meets:
        data.append({
            'id': m.id,
            'meet_id': m.event_id,
            'name': m.musabaka_adi or (m.event.musabaka_adi if m.event else 'Canlı Müsabaka'),
            'city': m.gosterilen_sehir,
            'date': m.gosterilen_tarih,
            'age_range': age_range_by_event.get(m.event_id),
            'status': m.durum,
            'total_athletes': m.eklenen_kayit_sayisi or 0,
            'start_list_progress': {
                'processed': m.islenen_start_listesi or 0,
                'total': m.toplam_start_listesi or 0,
            },
            'result_list_progress': {
                'processed': m.islenen_sonuc_listesi or 0,
                'total': m.toplam_sonuc_listesi or 0,
            },
            'last_activity': m.son_islem_tarihi.isoformat() if m.son_islem_tarihi else None,
        })
    return data


@require_GET
@cache_api_response(300, http_max_age=10)
def get_live_meets(request):
    """Genel canlı yarış oturumları listesi."""
    today_tr = datetime.now(TR_TIMEZONE).date()
    today_iso = today_tr.isoformat()
    filtered = _collect_active_live_meets(today_tr)
    meets = sorted(
        filtered,
        key=lambda m: _live_meet_sort_key(m, today_iso),
        reverse=True,
    )[:50]
    return api_response({'data': _serialize_live_meets(meets, today_tr)}, request=request, cache_seconds=10)


@require_GET
@cache_api_response(300, http_max_age=10)
def get_club_live_meets(request):
    """Seçili kulübün (club_id veya club_name) katıldığı canlı müsabakalar."""
    filter_club_id = (request.GET.get('club_id') or '').strip()
    filter_club_name = (request.GET.get('club_name') or '').strip()
    if not filter_club_id.isdigit() and not filter_club_name:
        return api_error('club_id veya club_name zorunludur.', status=400)

    today_tr = datetime.now(TR_TIMEZONE).date()
    today_iso = today_tr.isoformat()
    filtered = _collect_active_live_meets(today_tr)

    if filtered:
        candidate_event_ids = [m.event_id for m in filtered if m.event_id]
        matched_event_ids = set()
        if candidate_event_ids:
            if filter_club_id.isdigit():
                target_id = int(filter_club_id)
                matched_event_ids = set(
                    YarisSonucu.objects.filter(
                        event_id__in=candidate_event_ids,
                        kulup_id=target_id,
                    )
                    .values_list('event_id', flat=True)
                    .distinct()
                )
            elif filter_club_name:
                target_norm = _fold_tr(filter_club_name).strip()
                rows = (
                    YarisSonucu.objects.filter(event_id__in=candidate_event_ids)
                    .values_list('event_id', 'kulup__kulup_adi')
                    .distinct()
                )
                for eid, kname in rows:
                    if kname and target_norm in _fold_tr(kname):
                        matched_event_ids.add(eid)
        filtered = [m for m in filtered if m.event_id in matched_event_ids]

    meets = sorted(
        filtered,
        key=lambda m: _live_meet_sort_key(m, today_iso),
        reverse=True,
    )[:50]
    return api_response({'data': _serialize_live_meets(meets, today_tr)}, request=request, cache_seconds=10)


def _parse_leading_int(val, default=999999):
    if val is None:
        return default
    if isinstance(val, int):
        return val
    m = re.search(r'\d+', str(val))
    if m:
        try:
            return int(m.group(0))
        except ValueError:
            return default
    return default


def _sort_live_entry(r):
    is_dq = (r.sira or '').strip().upper() in ('DQ', 'DSQ', 'DNS', 'DNF') or (r.derece or '').strip().upper() in ('DQ', 'DSQ', 'DNS', 'DNF')
    is_waiting = (r.derece or '').strip() == 'Bekleniyor'
    sec = r.derece_saniye if (r.derece_saniye and r.derece_saniye > 0) else 999999.0
    seri_val = _parse_leading_int(r.seri, default=999)
    kulvar_val = _parse_leading_int(r.kulvar, default=999)
    rank_val = _parse_leading_int(r.sira, default=999999)

    if is_dq:
        return (2, seri_val, kulvar_val)
    if is_waiting or sec >= 999999.0:
        return (1, seri_val, kulvar_val)
    rank_score = rank_val if rank_val < 999999 else sec
    return (0, rank_score, sec, seri_val, kulvar_val)


def _sort_live_no_result(r):
    return (_parse_leading_int(r.seri, default=999), _parse_leading_int(r.kulvar, default=999))


def _norm_club_name(name: str) -> str:
    s = _fold_tr(name or '')
    for suf in ('spor kulubu', 'yuzme kulubu', 'kulubu', 'dernegi', 's.k.', 's.k', 'sk'):
        s = s.replace(suf, '')
    return ' '.join(s.split())


def build_live_meet_snapshot(live: CanliYaris, version: int = 0) -> dict:
    """
    Canlı yarışın tüm yarış başlıklarını ve serileştirilmiş sonuçlarını tek seferde
    hazırlayıp Redis'te saklanabilir kanonik anlık görüntüye (snapshot) dönüştürür.
    """
    if not live.event:
        return {
            'version': version,
            'live_id': live.id,
            'status': live.durum,
            'events': [],
            'data': [],
        }

    only_fields = [
        'id', 'event_id', 'yaris_no', 'tur', 'gun', 'tahmini_saat', 'mesafe', 'stil', 'cinsiyet', 'seri', 'kulvar', 'sira',
        'derece', 'derece_saniye', 'giris_derecesi', 'puan', 'baraj', 'uyari_notu',
        'hesaplanan_yas', 'sporcu_yas', 'yas_grubu',
        'sporcu_id', 'sporcu__sporcu_adi', 'sporcu__dogum_yili',
        'kulup_id', 'kulup__kulup_adi', 'ara_dereceler',
    ]
    results_raw = list(live.event.yaris_sonuclari.select_related('sporcu', 'kulup').only(*only_fields))

    # Yarış başlıkları özeti ve yarış bazlı gruplama (tek SQLite sorgusu üzerinden)
    max_eno_num = 0
    for r in results_raw:
        raw_eno = str(r.yaris_no or '').strip()
        if raw_eno:
            parsed_eno = _parse_leading_int(raw_eno, default=0)
            if parsed_eno > max_eno_num:
                max_eno_num = parsed_eno

    fallback_eno_by_combo = {}
    row_eno_by_id = {}
    for r in results_raw:
        eno = str(r.yaris_no or '').strip()
        if not eno:
            combo_key = (r.mesafe, (r.stil or '').strip(), (r.cinsiyet or '').strip())
            if combo_key not in fallback_eno_by_combo:
                max_eno_num += 1
                fallback_eno_by_combo[combo_key] = str(max_eno_num)
            eno = fallback_eno_by_combo[combo_key]
        row_eno_by_id[r.id] = eno

    rounds_by_eno = defaultdict(set)
    for r in results_raw:
        eno = row_eno_by_id[r.id]
        tur_str = (getattr(r, 'tur', None) or '').strip()
        if eno and tur_str:
            rounds_by_eno[eno].add(tur_str)

    event_prog_map = {}
    grouped = defaultdict(list)
    for r in results_raw:
        eno = row_eno_by_id[r.id]
        tur_str = (getattr(r, 'tur', None) or '').strip()
        has_multi_round = len(rounds_by_eno.get(eno, ())) > 1
        gkey = f"{eno}::{tur_str}" if (has_multi_round and tur_str) else eno
        grouped[gkey].append(r)
        if not eno:
            continue

        derece_str = (r.derece or '').strip()
        is_finished = bool((r.derece_saniye and r.derece_saniye > 0) or (derece_str and derece_str != 'Bekleniyor'))
        dist = r.mesafe
        gun_val = r.gun
        est_time = (r.tahmini_saat or '').strip() or None
        stil = (r.stil or '').strip()
        gender = (r.cinsiyet or '').strip()
        age_grp = (r.yas_grubu or '').strip()

        entry = event_prog_map.get(gkey)
        if entry is None:
            title_parts = []
            if dist:
                title_parts.append(f"{dist}m")
            if stil:
                title_parts.append(stil)
            name_str = " ".join(title_parts) if title_parts else "Yarış"
            if tur_str and has_multi_round:
                name_str = f"{name_str} ({tur_str})"
            event_prog_map[gkey] = {
                'event_no': eno,
                'round': tur_str or None,
                'day': gun_val,
                'estimated_time': est_time,
                'name': name_str,
                'distance': dist,
                'stroke': map_stroke(stil),
                'stroke_label': stil,
                'gender': gender,
                'age_group': age_grp,
                'is_pending': not is_finished,
                'status': 'Sonuçlandı' if is_finished else 'Bekliyor',
                'total_athletes': 1,
            }
        else:
            entry['total_athletes'] += 1
            if is_finished:
                entry['is_pending'] = False
                entry['status'] = 'Sonuçlandı'
            if entry.get('day') is None and gun_val is not None:
                entry['day'] = gun_val
            if est_time and (not entry.get('estimated_time') or est_time < entry['estimated_time']):
                entry['estimated_time'] = est_time
            if not entry.get('distance') and dist:
                entry['distance'] = dist
            if not entry.get('stroke_label') and stil:
                entry['stroke'] = map_stroke(stil)
                entry['stroke_label'] = stil

    events_prog = list(event_prog_map.values())
    def _round_session_rank(rnd: Optional[str]) -> int:
        r_low = (rnd or '').strip().lower()
        if r_low in ('hızlı seri', 'yarı final', 'b final', 'a final', 'final', 'swim-off'):
            return 1
        return 0

    try:
        events_prog.sort(key=lambda x: (x.get('day') or 999, _round_session_rank(x.get('round')), int(x['event_no']) if x['event_no'].isdigit() else 9999, x.get('round') or ''))
    except Exception:
        events_prog.sort(key=lambda x: (x.get('day') or 999, _round_session_rank(x.get('round')), x['name'], x.get('round') or ''))

    ordered_results = []
    for eno in sorted(grouped.keys(), key=lambda x: _parse_leading_int(x, default=999999)):
        ev_rows = grouped[eno]
        ev_has_res = any((r.derece_saniye or 0) > 0 for r in ev_rows)
        ev_rows.sort(key=_sort_live_entry if ev_has_res else _sort_live_no_result)
        ordered_results.extend(ev_rows)

    event_year = None
    if live.event and live.event.yaris_tarihi_baslangic and len(str(live.event.yaris_tarihi_baslangic)) >= 4:
        yr_str = str(live.event.yaris_tarihi_baslangic)[:4]
        if yr_str.isdigit():
            event_year = int(yr_str)
    if not event_year:
        event_year = datetime.now(TR_TIMEZONE).year

    meet_start_iso, _ = _extract_live_meet_dates(live)
    course_source = (
        (live.event.havuz if live.event and live.event.havuz in ('25m', '50m') else None)
        or (live.event.musabaka_adi if live.event else None)
        or live.musabaka_adi
    )
    course_code = 'SC' if course_source == '25m' else ('LC' if course_source == '50m' else detect_course(course_source))
    course_label = '25m' if course_code == 'SC' else '50m'
    baraj_rule_index = _build_baraj_rule_index(course_label, meet_start_iso) if ordered_results else {}
    pb_map = (
        build_athlete_pb_map([r.sporcu_id for r in ordered_results], target_course=course_code)
        if ordered_results
        else {}
    )

    feed_data = []
    for r in ordered_results:
        time_cs = seconds_to_cs(r.derece_saniye or r.derece)
        seed_cs = seconds_to_cs(r.giris_derecesi)
        res_status = map_result_status(r.derece, r.sira)
        age_group_label, age_group_order = compute_age_group_info(r, event_year)
        qualifying_standard = (
            _evaluate_live_qualifying_standard(r, live, course_code, event_year, baraj_rule_index)
            if res_status == 'OK'
            else None
        )
        pb_entry = pb_map.get((r.sporcu_id, r.mesafe, map_stroke(r.stil), course_code))
        serialized = serialize_race_result(
            r,
            time_cs=time_cs,
            seed_cs=seed_cs,
            res_status=res_status,
            qualifying_standard=qualifying_standard,
            pb_time=pb_entry[0] if pb_entry else None,
            pb_time_cs=pb_entry[1] if pb_entry else None,
            source='live',
            include_splits=True,
            age_group=age_group_label,
            age_group_order=age_group_order,
        )
        if not serialized.get('event_no'):
            serialized['event_no'] = row_eno_by_id.get(r.id, '')
        serialized['round'] = (getattr(r, 'tur', None) or '').strip() or None
        feed_data.append(serialized)

    return {
        'version': version,
        'live_id': live.id,
        'status': live.durum,
        'events': events_prog,
        'data': feed_data,
    }


def warm_live_meet_snapshot(live_id: int, version: int = None, ttl: int = 1800) -> bool:
    """Belirtilen canlı yarışın anlık görüntüsünü oluşturup Redis'e yazar."""
    try:
        live = CanliYaris.objects.select_related('event').get(pk=live_id)
    except CanliYaris.DoesNotExist:
        return False
    target_ver = get_live_meet_version(live_id) if version is None else version
    snapshot = build_live_meet_snapshot(live, version=target_ver)
    return set_live_meet_snapshot(live_id, snapshot, ttl=ttl)


@require_GET
@cache_api_response(600, http_max_age=5)
def get_live_feed(request, live_id: int):
    """
    Belirli bir canlı yarışın start ve netice listesi akışı (Seri ve Kulvar detaylı).
    Öncelikle Redis'teki sürüm kontrollü snapshot'tan servis eder; yoksa SQLite'tan üretip Redis'e yazar.
    """
    current_ver = get_live_meet_version(live_id)
    snapshot = get_live_meet_snapshot(live_id, expected_version=current_ver)
    data_source = 'redis-snapshot'

    if snapshot is None:
        try:
            live = CanliYaris.objects.select_related('event').get(pk=live_id)
        except CanliYaris.DoesNotExist:
            return api_error('not_found', 'Canlı yarış oturumu bulunamadı', status=404)

        snapshot = build_live_meet_snapshot(live, version=current_ver)
        set_live_meet_snapshot(live.id, snapshot, ttl=1800)
        data_source = 'sqlite-built'

    event_no = (request.GET.get('event_no') or '').strip()
    events_only = (request.GET.get('events_only') or '').strip().lower() in ('1', 'true', 'yes')
    include_events = (request.GET.get('include_events') or '1').strip().lower() not in ('0', 'false', 'no')
    summary_only = (request.GET.get('summary') or '').strip().lower() in ('1', 'true', 'yes')
    filter_club_id = (request.GET.get('club_id') or '').strip()
    filter_club_name = (request.GET.get('club_name') or '').strip().lower()
    filter_athlete_name = (request.GET.get('athlete_name') or '').strip().lower()
    raw_athlete_ids = (request.GET.get('athlete_ids') or '').strip()
    filter_athlete_ids = {
        int(tok) for tok in raw_athlete_ids.split(',') if tok.strip().isdigit()
    } if raw_athlete_ids else set()

    if events_only:
        resp = api_response({
            'live_id': snapshot['live_id'],
            'status': snapshot['status'],
            'events': snapshot['events'],
            'data': [],
        }, request=request, cache_seconds=5)
        resp['X-Data-Source'] = data_source
        resp['X-Live-Version'] = str(snapshot.get('version', current_ver))
        return resp

    rows = snapshot['data']
    if event_no:
        rows = [item for item in rows if item.get('event_no') == event_no]

    status = (request.GET.get('status') or 'all').strip().lower()
    if status == 'finished':
        rows = [
            item for item in rows
            if not (item.get('result_status') == 'WAITING' and item.get('time') is None)
        ]
    elif status == 'pending':
        rows = [
            item for item in rows
            if item.get('result_status') == 'WAITING' and item.get('time') is None
        ]

    if not event_no and summary_only:
        grouped = defaultdict(list)
        for item in rows:
            grouped[item.get('event_no') or ''].append(item)

        norm_filter_club = _norm_club_name(filter_club_name)
        norm_filter_athlete = _fold_tr(filter_athlete_name)
        has_focus_filter = bool(
            filter_club_id or filter_club_name or filter_athlete_name or filter_athlete_ids
        )

        def is_focus_item(item):
            club_obj = item.get('club') or {}
            athlete_obj = item.get('athlete') or {}
            if filter_club_id.isdigit() and club_obj.get('id') == int(filter_club_id):
                return True
            if norm_filter_club and club_obj.get('name'):
                nc = _norm_club_name(club_obj['name'])
                if nc and (norm_filter_club in nc or nc in norm_filter_club):
                    return True
            if filter_athlete_ids and athlete_obj.get('id') in filter_athlete_ids:
                return True
            if norm_filter_athlete and athlete_obj.get('name'):
                if _fold_tr(athlete_obj['name']) == norm_filter_athlete:
                    return True
            return False

        summarized = []
        for eno in sorted(grouped.keys(), key=lambda x: _parse_leading_int(x, default=999999)):
            ev_rows = grouped[eno]
            kept_ids = set()
            for item in ev_rows[:3]:
                kept_ids.add(item['id'])
                summarized.append(item)
            if has_focus_filter:
                for item in ev_rows[3:]:
                    if item['id'] not in kept_ids and is_focus_item(item):
                        kept_ids.add(item['id'])
                        summarized.append(item)

        rows = [{**item, 'split_times': None} for item in summarized]

    resp = api_response({
        'live_id': snapshot['live_id'],
        'status': snapshot['status'],
        'events': snapshot['events'] if include_events else [],
        'data': rows,
    }, request=request, cache_seconds=5)
    resp['X-Data-Source'] = data_source
    resp['X-Live-Version'] = str(snapshot.get('version', current_ver))
    return resp

