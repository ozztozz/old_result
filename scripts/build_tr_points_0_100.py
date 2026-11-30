# -*- coding: utf-8 -*-
"""
Türkiye Yüzme Veritabanı (2024-2026, Sporcu Bazlı PB) Aylık 0-100 Puan Tablosu Üretici.

Özellikler:
  - Havuz boyu ayrımı:
      * SCM: keyword=SCM + puan_scm (MEDLEY_100 oylama dışı, puan>=50, >=20 oy, >=%80 SCM)
      * LCM: keyword=LCM + assumed_lcm (belirsiz etkinlikler 50m varsayımıyla)
  - Branş/mesafe tutarlılık temizliği (kayıt düzeyi filtreden önce):
      * LCM'de MEDLEY_100 tamamen hariç tutulur
      * (etkinlik, cinsiyet, yaş, ev_key) n>=15 için mesafe imzası ve |d| eşikleri
  - Kayıt düzeyi aykırı değer filtresi: log(süre) medyan ± k*MAD (n>=20)
  - Yetişkin grubu: 19-30 yaş (30+ master kayıtları hariç)
  - Minimum n=30 ve komşu ay havuzlaması (max_radius=3, yıl sınırı 1..12)
  - NumPy Weibull quantile (qs: 0.995 -> 0.005) + monotonluk zorlaması
  - Meta JSON çıktısı + otomatik doğrulama kontrolleri
"""

import argparse
import json
import math
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

import numpy as np

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
sys.path.insert(0, os.path.join(_REPO_ROOT, "yuzme_projesi"))

from pooling_core import (  # noqa: E402
    estimate_pair_age_shifts,
    resolve_cell_thresholds,
    thresholds_dict_from_weighted,
)
from sonuclar.fina_calculator import BASE_TIMES  # noqa: E402
from sonuclar.tr_score_calc import _STROKE_MAP  # noqa: E402

_DEFAULT_DB = os.path.join(_REPO_ROOT, "database", "yuzme_veritabani.db")
_DEFAULT_OUT = os.path.join(_REPO_ROOT, "yuzme_projesi", "sonuclar", "tr_points_0_100.json")

_VALID_EVENTS = {
    "FREE_50", "FREE_100", "FREE_200", "FREE_400", "FREE_800", "FREE_1500",
    "BACK_50", "BACK_100", "BACK_200",
    "BREAST_50", "BREAST_100", "BREAST_200",
    "FLY_50", "FLY_100", "FLY_200",
    "MEDLEY_100", "MEDLEY_200", "MEDLEY_400",
}

_VALID_ZAMAN_KONTROLU = ("GEÇERLİ", "BERABERLİK")

_STROKE_TO_FINA = {
    "FREE": "Serbest",
    "BACK": "Sırtüstü",
    "BREAST": "Kurbağalama",
    "FLY": "Kelebek",
    "MEDLEY": "Karışık",
}

_SCM_TEXT_RE = re.compile(r"(?:k[ıi]sa\s*kulvar|\bscm\b|\b25\s*m\b)", re.IGNORECASE)
_LCM_TEXT_RE = re.compile(r"(?:uzun\s*kulvar|\blcm\b|\b50\s*m\b)", re.IGNORECASE)


def _tr_lower(raw: Optional[str]) -> str:
    return (raw or "").strip().replace("İ", "i").replace("I", "ı").lower()


def _normalize_gender(raw: Optional[str]) -> Optional[str]:
    g = _tr_lower(raw).upper()
    if g in ("M", "E", "ERKEK", "MALE"):
        return "M"
    if g in ("F", "K", "KADIN", "KADİN", "BAYAN", "FEMALE", "W"):
        return "F"
    return None


def _normalize_stroke(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = _tr_lower(raw)
    return _STROKE_MAP.get(s) or _STROKE_MAP.get(raw.strip().lower())


def _normalize_name(raw: Optional[str]) -> str:
    if not raw:
        return ""
    return re.sub(r"\s+", " ", _tr_lower(raw))


def _normalize_course(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = _tr_lower(raw)
    if not s:
        return None
    has_25 = bool(re.search(r"(?:\b25\s*m?\b|\bscm\b|k[ıi]sa\s*kulvar)", s))
    has_50 = bool(re.search(r"(?:\b50\s*m?\b|\blcm\b|uzun\s*kulvar)", s))
    if has_25 and has_50:
        return None
    if has_25:
        return "SCM"
    if has_50:
        return "LCM"
    return None


def _strict_keyword_course(musabaka_adi: Optional[str], dosya_adi: Optional[str]) -> Optional[str]:
    """Önce musabaka_adi, sonra dosya_adi üzerinde sıkı TR normalizasyonlu anahtar kelime arar."""
    for txt in (musabaka_adi, dosya_adi):
        t = _tr_lower(txt)
        if not t:
            continue
        is_scm = bool(_SCM_TEXT_RE.search(t))
        is_lcm = bool(_LCM_TEXT_RE.search(t))
        if is_scm and is_lcm:
            return "CONFLICT"
        if is_scm:
            return "SCM"
        if is_lcm:
            return "LCM"
    return None


def _puan_implied_vote(
    gender: str, s_key: str, distance: int, time_sec: float, puan: Optional[int]
) -> Optional[str]:
    """
    Yalnızca puan >= 50 (MEDLEY_100 hariç) için örtük baz sürenin LCM veya SCM
    baz süresine yakınlığını oylar.
    """
    if s_key == "MEDLEY" and distance == 100:
        return None
    if not puan or puan < 50 or time_sec <= 0:
        return None
    fina_gender = "ERKEK" if gender == "M" else "KADIN"
    fina_stroke = _STROKE_TO_FINA.get(s_key)
    if not fina_stroke:
        return None
    b_lcm = BASE_TIMES["50m"][fina_gender].get((fina_stroke, distance))
    b_scm = BASE_TIMES["25m"][fina_gender].get((fina_stroke, distance))
    if not b_lcm or not b_scm:
        return None
    implied_b = time_sec * ((puan / 1000.0) ** (1.0 / 3.0))
    dl = abs(implied_b - b_lcm)
    ds = abs(implied_b - b_scm)
    if dl < ds:
        return "LCM"
    if ds < dl:
        return "SCM"
    return None


def _is_valid_age(age: int) -> bool:
    """8-18 yaş ve 19-30 yetişkin yaş aralığını kabul eder (30+ masterlar hariç)."""
    return 8 <= age <= 30


def _should_apply_slow_outlier(age_b: object) -> bool:
    """Yaş <= 10 için yavaş uç filtresi uygulanmaz; 11-18 ve open için uygulanır."""
    if isinstance(age_b, int) and age_b <= 10:
        return False
    return True


def _find_excluded_events(
    ev_total_rows: Dict[int, int],
    ev_excluded_rows: Dict[int, int],
    threshold: float = 0.30,
) -> set:
    """Tutarlılık filtresiyle elenen kayıt payı > threshold olan etkinlik ID'lerini döner."""
    excluded = set()
    for eid, tot in ev_total_rows.items():
        if tot > 0 and (ev_excluded_rows.get(eid, 0) / tot) > threshold:
            excluded.add(eid)
    return excluded


def _is_course_event_allowed(course: str, ev_key: str) -> bool:
    """Resmi program tutarlılığı: LCM'de MEDLEY_100 hariç tutulur."""
    if course == "LCM" and ev_key == "MEDLEY_100":
        return False
    return True


def _check_distance_signature(
    group_med_log: float,
    d: float,
    ev_key: str,
    other_dist_refs: Dict[str, float],
) -> bool:
    """
    Mesafe imzası kontrolü:
    - Grup medyanı aynı (gender, course, age, stroke) için başka bir mesafenin
      referansına 0.15 log içinde yakınsa VEYA
    - 50m ev_key'de d = -0.75 ± 0.15 (25m şüphesi) ise True döner.
    """
    dist = int(ev_key.split("_")[1])
    if dist == 50 and (-0.90 <= d <= -0.60):
        return True
    for other_ev, ref_log in other_dist_refs.items():
        if other_ev != ev_key and abs(group_med_log - ref_log) <= 0.15:
            return True
    return False


def _outlier_bounds(times_cs: List[int], k: float = 5.0) -> Tuple[Optional[float], Optional[float]]:
    """
    log(süre) üzerinde (alt_sınır, üst_sınır) = exp(medyan ± k * MAD * 1.4826) döner.
    n < 20 veya MAD == 0 ise (None, None) döner.
    """
    if len(times_cs) < 20:
        return None, None
    arr = np.asarray(times_cs, dtype=np.float64)
    arr = arr[arr > 0]
    if len(arr) < 20:
        return None, None
    log_t = np.log(arr)
    med = float(np.median(log_t))
    mad = float(np.median(np.abs(log_t - med))) * 1.4826
    if mad <= 0.0:
        return None, None
    return float(math.exp(med - k * mad)), float(math.exp(med + k * mad))


def _compute_percentiles(times_cs: List[int]) -> Dict[str, int]:
    """
    NumPy Weibull quantile: 1 puan = 0.5. yüzdelik (en yavaş, q=0.995),
    100 puan = 99.5. yüzdelik (en hızlı, q=0.005).
    """
    if not times_cs:
        return {}
    arr = np.asarray(times_cs, dtype=np.float64)
    wts = np.ones(len(arr), dtype=np.float64)
    return thresholds_dict_from_weighted(arr, wts)


def _classify_scm_event_type(musabaka_adi: Optional[str]) -> str:
    t = _tr_lower(musabaka_adi)
    if any(w in t for w in ("okul", "meb", "küçükler", "kucukler", "yıldızlar", "yildizlar", "gençler", "gencler", "minikler")):
        if "türkiye" not in t and "turkiye" not in t and "arena" not in t and "şampiyona" not in t:
            return "okul"
    if any(w in t for w in ("ugp", "ulusal gelişim", "ulusal gelisim", "şenlik", "senlik", "vize", "sem", "baraj")):
        return "UGP"
    return "federasyon"


def _resolve_output_paths(out_path: str) -> Dict[str, Tuple[str, str]]:
    base, ext = os.path.splitext(out_path)
    if not ext:
        ext = ".json"
    return {
        "LCM": (f"{base}_lcm{ext}", f"{base}_lcm_meta{ext}"),
        "SCM": (f"{base}_scm{ext}", f"{base}_scm_meta{ext}"),
    }


def build_distribution(
    db_path: str,
    min_year: int = 2018,
    max_year: int = 2026,
    outlier_k: float = 5.0,
    min_n: int = 30,
    max_radius: int = 3,
) -> Tuple[Dict[str, dict], Dict[str, dict], dict]:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    ev_cols = {r[1] for r in cur.execute("PRAGMA table_info(events)").fetchall()}
    havuz_select = "e.havuz" if "havuz" in ev_cols else "NULL AS havuz"

    query = f"""
        SELECT
            y.event_id,
            y.sporcu_id,
            COALESCE(NULLIF(TRIM(s.cinsiyet), ''), y.cinsiyet) AS cinsiyet,
            s.dogum_yili,
            y.stil,
            y.mesafe,
            y.derece_saniye,
            y.puan,
            y.zaman_kontrolu,
            y.dosya_adi,
            e.musabaka_adi,
            e.yaris_tarihi_baslangic,
            {havuz_select}
        FROM yaris_sonuclari y
        LEFT JOIN sporcular s ON y.sporcu_id = s.id
        LEFT JOIN events e ON y.event_id = e.id
    """

    drop_reasons = Counter()
    ev_names: Dict[int, str] = {}
    ev_kw: Dict[int, str] = {}
    ev_puan_votes: Dict[int, Counter] = defaultdict(Counter)
    total_scanned = 0
    in_year_rows = 0

    candidates = []

    for (
        event_id, sporcu_id, cinsiyet, dogum_yili, stil, mesafe,
        derece_saniye, puan, zk, dosya_adi, musabaka_adi, tarih, havuz_col
    ) in cur.execute(query):
        total_scanned += 1

        if not tarih or len(tarih) < 7 or dogum_yili is None:
            drop_reasons["tarih_veya_dogum_yili_eksik"] += 1
            continue
        try:
            year = int(tarih[:4])
            month = int(tarih[5:7])
        except (ValueError, TypeError):
            drop_reasons["tarih_veya_dogum_yili_eksik"] += 1
            continue

        if year < min_year or year > max_year or not (1 <= month <= 12):
            drop_reasons["yil_araligi_disi"] += 1
            continue

        in_year_rows += 1
        if event_id is not None and event_id not in ev_names:
            ev_names[event_id] = musabaka_adi or ""

        if zk is not None and zk not in _VALID_ZAMAN_KONTROLU:
            drop_reasons["zaman_kontrolu"] += 1
            continue

        if derece_saniye is None or float(derece_saniye) <= 0:
            drop_reasons["sure_eksik_veya_sifir"] += 1
            continue

        g_key = _normalize_gender(cinsiyet)
        s_key = _normalize_stroke(stil)
        if not g_key or not s_key or mesafe is None:
            drop_reasons["gecersiz_brans_veya_cinsiyet"] += 1
            continue

        dist = int(mesafe)
        ev_key = f"{s_key}_{dist}"
        if ev_key not in _VALID_EVENTS:
            drop_reasons["gecersiz_brans_veya_cinsiyet"] += 1
            continue

        age = year - int(dogum_yili)
        if age < 8:
            drop_reasons["yas_8_alti"] += 1
            continue
        if age > 30:
            drop_reasons["yas_30_ustu_master"] += 1
            continue

        sec = float(derece_saniye)
        time_cs = int(round(sec * 100))
        if time_cs <= 0:
            drop_reasons["sure_eksik_veya_sifir"] += 1
            continue

        if event_id is not None and event_id not in ev_kw:
            kw = _normalize_course(havuz_col) or _strict_keyword_course(musabaka_adi, dosya_adi)
            if kw:
                ev_kw[event_id] = kw

        pv = _puan_implied_vote(g_key, s_key, dist, sec, puan)
        if pv and event_id is not None:
            ev_puan_votes[event_id][pv] += 1

        candidates.append((event_id, int(sporcu_id), g_key, year, age, month, s_key, ev_key, time_cs))

    conn.close()

    # Etkinlik havuz ataması
    puan_scm_eids = set()
    for eid, v in ev_puan_votes.items():
        if ev_kw.get(eid) in ("LCM", "SCM"):
            continue
        tot_v = v["SCM"] + v["LCM"]
        if tot_v >= 20 and (v["SCM"] / tot_v) >= 0.80:
            puan_scm_eids.add(eid)

    ev_course: Dict[int, str] = {}
    ev_source: Dict[int, str] = {}
    for eid in ev_names:
        kw = ev_kw.get(eid)
        if kw == "SCM":
            ev_course[eid] = "SCM"
            ev_source[eid] = "keyword_scm"
        elif kw == "LCM":
            ev_course[eid] = "LCM"
            ev_source[eid] = "keyword_lcm"
        elif eid in puan_scm_eids:
            ev_course[eid] = "SCM"
            ev_source[eid] = "puan_scm"
        else:
            ev_course[eid] = "LCM"
            ev_source[eid] = "assumed_lcm"

    # Kayıtları havuza ayır + MEDLEY_100 LCM hariç tutma
    source_rows = Counter()
    source_events = Counter()
    for eid, src in ev_source.items():
        source_events[src] += 1

    medley100_lcm_dropped = 0
    passed_stage1 = []
    for eid, sid, g_key, year, age, month, s_key, ev_key, time_cs in candidates:
        course = ev_course.get(eid, "LCM")
        src = ev_source.get(eid, "assumed_lcm")
        if not _is_course_event_allowed(course, ev_key):
            medley100_lcm_dropped += 1
            drop_reasons["medley100_lcm_haric"] += 1
            continue
        source_rows[src] += 1
        passed_stage1.append((eid, course, src, sid, g_key, year, age, month, s_key, ev_key, time_cs))

    # Madde 2b: Branş/mesafe tutarlılık kontrolü (kayıt düzeyi filtreden ÖNCE)
    ev_grp_logs: Dict[Tuple[int, str, str, object, str], List[float]] = defaultdict(list)
    ref_grp_logs: Dict[Tuple[str, str, object, str], List[Tuple[int, float]]] = defaultdict(list)

    for eid, course, src, sid, g_key, year, age, month, s_key, ev_key, time_cs in passed_stage1:
        age_b: object = "open" if age >= 19 else age
        lt = math.log(time_cs)
        ev_grp_logs[(eid, course, g_key, age_b, ev_key)].append(lt)
        ref_grp_logs[(course, g_key, age_b, ev_key)].append((eid, lt))

    # Ön hesap: (course, g_key, age_b, s_key) -> {ev_key: median_log}
    stroke_dist_refs: Dict[Tuple[str, str, object, str], Dict[str, float]] = defaultdict(dict)
    for (course, g_key, age_b, ev_key), items in ref_grp_logs.items():
        if len(items) >= 15:
            s_key = ev_key.split("_")[0]
            stroke_dist_refs[(course, g_key, age_b, s_key)][ev_key] = float(
                np.median([x[1] for x in items])
            )

    excluded_groups: Dict[Tuple[int, str, str, object, str], str] = {}
    consistency_report_rows = []
    consistency_class_counts = Counter()
    consistency_row_counts = Counter()
    eid_special_rows = []
    total_rows_by_cell: Dict[Tuple[str, object, str], int] = Counter()
    excluded_rows_by_cell: Dict[Tuple[str, object, str], int] = Counter()
    ev_total_rows: Dict[int, int] = Counter()
    ev_excluded_rows: Dict[int, int] = Counter()

    for (eid, course, g_key, age_b, ev_key), lts in ev_grp_logs.items():
        total_rows_by_cell[(course, age_b, ev_key)] += len(lts)
        ev_total_rows[eid] += len(lts)
        if len(lts) < 15:
            continue
        other_lts = [lt for o_eid, lt in ref_grp_logs[(course, g_key, age_b, ev_key)] if o_eid != eid]
        if len(other_lts) < 15:
            continue

        grp_med = float(np.median(lts))
        ref_med = float(np.median(other_lts))
        d = grp_med - ref_med
        s_key = ev_key.split("_")[0]

        is_sig = _check_distance_signature(
            grp_med, d, ev_key, stroke_dist_refs[(course, g_key, age_b, s_key)]
        )
        is_young = isinstance(age_b, int) and age_b <= 10
        low_thr = 0.40 if is_young else 0.25
        high_thr = 0.60 if is_young else 0.50

        cls = None
        if is_sig:
            cls = "distance_signature"
            excluded_groups[(eid, course, g_key, age_b, ev_key)] = cls
        elif abs(d) > high_thr:
            cls = "extreme_diff"
            excluded_groups[(eid, course, g_key, age_b, ev_key)] = cls
        elif abs(d) > low_thr:
            cls = "pop_diff_kept"

        if cls:
            consistency_class_counts[(course, cls)] += 1
            consistency_row_counts[(course, cls)] += len(lts)
            rec = (course, eid, ev_names.get(eid, ""), g_key, age_b, ev_key, len(lts), d, cls)
            if cls in ("distance_signature", "extreme_diff"):
                excluded_rows_by_cell[(course, age_b, ev_key)] += len(lts)
                ev_excluded_rows[eid] += len(lts)
                consistency_report_rows.append(rec)
            if eid in (88, 118, 127):
                eid_special_rows.append(rec)

    # Madde 2 (etkinlik düzeyi dışlama): tutarlılıktan elenen pay > %30 ise etkinliği tamamen dışla
    excluded_event_ids = _find_excluded_events(ev_total_rows, ev_excluded_rows, threshold=0.30)
    excluded_events_info = [
        (
            eid,
            ev_course.get(eid, "LCM"),
            ev_names.get(eid, ""),
            ev_excluded_rows.get(eid, 0),
            ev_total_rows.get(eid, 0),
        )
        for eid in sorted(excluded_event_ids)
    ]

    # Sporcu bazlı PB toplama (yıl bazlı + birleşik-yıl, tutarlılık filtresinden geçenler)
    # yearly_pb[(course, g_key, year, age_b, hy_key, ev_key)][sid] = min_cs
    # pooled_pb[(course, g_key, age_b, hy_key, ev_key)][sid] = min_cs
    yearly_pb: Dict[Tuple[str, str, int, object, str, str], Dict[int, int]] = defaultdict(dict)
    pooled_pb: Dict[Tuple[str, str, object, str, str], Dict[int, int]] = defaultdict(dict)
    year_cov_rows: Dict[Tuple[str, int], Counter] = defaultdict(Counter)
    year_cov_sids: Dict[Tuple[str, int], set] = defaultdict(set)
    lcm_src_logs: Dict[Tuple[str, str, object, str], List[float]] = defaultdict(list)
    consistency_dropped_rows = 0
    event_excluded_rows = 0

    for eid, course, src, sid, g_key, year, age, month, s_key, ev_key, time_cs in passed_stage1:
        age_b: object = "open" if age >= 19 else age
        if eid in excluded_event_ids:
            event_excluded_rows += 1
            drop_reasons["etkinlik_duzeyi_dislama"] += 1
            continue
        if (eid, course, g_key, age_b, ev_key) in excluded_groups:
            consistency_dropped_rows += 1
            drop_reasons["tutarlilik_filtresi"] += 1
            continue
        if course == "LCM" and src in ("assumed_lcm", "keyword_lcm"):
            lcm_src_logs[(src, g_key, age_b, ev_key)].append(math.log(time_cs))

        year_cov_rows[(course, year)][src] += 1
        year_cov_sids[(course, year)].add(sid)

        hy_key = "H1" if month <= 6 else "H2"
        by = yearly_pb[(course, g_key, year, age_b, hy_key, ev_key)]
        if sid not in by or time_cs < by[sid]:
            by[sid] = time_cs

        bp = pooled_pb[(course, g_key, age_b, hy_key, ev_key)]
        if sid not in bp or time_cs < bp[sid]:
            bp[sid] = time_cs

    # Madde 3: Kayıt düzeyi aykırı değer filtresi (yaş <= 10 için yavaş uç muaf)
    fast_outliers = Counter()
    slow_outliers = Counter()
    fast_by_age_grp = Counter()
    slow_by_age_grp = Counter()

    def _age_grp_label(ab: object) -> str:
        if ab == "open":
            return "open"
        return "<=10" if int(ab) <= 10 else "11-18"

    # (course, g_key, age_b, ev_key) bazında sınırları hesapla
    grp_all_times: Dict[Tuple[str, str, object, str], List[int]] = defaultdict(list)
    for (course, g_key, year, age_b, hy_key, ev_key), pb_d in yearly_pb.items():
        grp_all_times[(course, g_key, age_b, ev_key)].extend(pb_d.values())

    grp_bounds = {k: _outlier_bounds(ts, k=outlier_k) for k, ts in grp_all_times.items()}

    for (course, g_key, year, age_b, hy_key, ev_key), pb_d in yearly_pb.items():
        lo_bnd, hi_bnd = grp_bounds.get((course, g_key, age_b, ev_key), (None, None))
        if lo_bnd is None:
            continue
        apply_slow = _should_apply_slow_outlier(age_b)
        ag_lbl = _age_grp_label(age_b)
        for sid, t_val in list(pb_d.items()):
            if t_val < lo_bnd:
                pb_d.pop(sid)
                fast_outliers[course] += 1
                fast_by_age_grp[ag_lbl] += 1
                drop_reasons["aykiri_hizli"] += 1
            elif apply_slow and hi_bnd is not None and t_val > hi_bnd:
                pb_d.pop(sid)
                slow_outliers[course] += 1
                slow_by_age_grp[ag_lbl] += 1
                drop_reasons["aykiri_yavas"] += 1

    for (course, g_key, age_b, hy_key, ev_key), pb_d in pooled_pb.items():
        lo_bnd, hi_bnd = grp_bounds.get((course, g_key, age_b, ev_key), (None, None))
        if lo_bnd is None:
            continue
        apply_slow = _should_apply_slow_outlier(age_b)
        for sid, t_val in list(pb_d.items()):
            if t_val < lo_bnd or (apply_slow and hi_bnd is not None and t_val > hi_bnd):
                pb_d.pop(sid)

    # M3b sporcu-çifti yaş kaydırması (tüm yıllardaki ardışık-yıl sporcu çiftlerinden)
    by_sid_age: Dict[Tuple[str, str, str, int], Dict[int, int]] = defaultdict(dict)
    for (course, g_key, year, age_b, hy_key, ev_key), pb_d in yearly_pb.items():
        if isinstance(age_b, int):
            for sid, t_cs in pb_d.items():
                prev = by_sid_age[(course, g_key, ev_key, sid)].get(age_b)
                if prev is None or t_cs < prev:
                    by_sid_age[(course, g_key, ev_key, sid)][age_b] = t_cs
    pair_shifts, pair_counts = estimate_pair_age_shifts(by_sid_age, min_pairs=5, clamp_range=(-0.35, 0.35))

    # Yıl bazlı ana tablolar, birleşik-yıl tablolar ve ay-uyumlu tablolar
    years_list = sorted({yr for (_, _, yr, _, _, _) in yearly_pb})
    tables_yearly: Dict[str, dict] = {"LCM": {"M": {}, "F": {}}, "SCM": {"M": {}, "F": {}}}
    metas_yearly: Dict[str, dict] = {"LCM": {}, "SCM": {}}
    tables_pooled: Dict[str, dict] = {"LCM": {"M": {}, "F": {}}, "SCM": {"M": {}, "F": {}}}
    metas_pooled: Dict[str, dict] = {"LCM": {}, "SCM": {}}
    tables_compat: Dict[str, dict] = {"LCM": {"M": {}, "F": {}}, "SCM": {"M": {}, "F": {}}}

    method_counts_by_course: Dict[str, Counter] = {"LCM": Counter(), "SCM": Counter()}
    conf_counts_by_course: Dict[str, Counter] = {"LCM": Counter(), "SCM": Counter()}
    m3b_shift_gt03_by_yr_ag: Dict[Tuple[str, int, str], List[int]] = defaultdict(lambda: [0, 0])  # [gt03, tot]
    _DOWNGRADE_CONF = {"high": "medium", "medium": "medium_low", "medium_low": "low", "low": "low"}
    empty_by_course_yr_age: Dict[Tuple[str, int, str], List[int]] = defaultdict(lambda: [0, 0])  # [empty, total]
    tier_by_course_yr_age: Dict[Tuple[str, int, str], Counter] = defaultdict(Counter)
    nown_by_course_yr_age: Dict[Tuple[str, int, str], List[int]] = defaultdict(list)
    empty_by_course_ev: Dict[str, Counter] = {"LCM": Counter(), "SCM": Counter()}
    total_by_course_ev: Dict[str, Counter] = {"LCM": Counter(), "SCM": Counter()}
    empty_by_course_age: Dict[str, Counter] = {"LCM": Counter(), "SCM": Counter()}
    total_by_course_age: Dict[str, Counter] = {"LCM": Counter(), "SCM": Counter()}
    n_values_used: Dict[str, List[int]] = {"LCM": [], "SCM": []}

    for course in ("LCM", "SCM"):
        allowed_events = [ev for ev in sorted(_VALID_EVENTS) if _is_course_event_allowed(course, ev)]
        cell_meta_yearly: dict = {"M": {}, "F": {}}
        cell_meta_pooled: dict = {"M": {}, "F": {}}

        for g_key in ("M", "F"):
            # 1) YIL BAZLI ANA TABLO (yalnızca aynı takvim yılı içinden M0 / M3b)
            for yr in years_list:
                yr_str = str(yr)
                tables_yearly[course][g_key][yr_str] = {}
                cell_meta_yearly[g_key][yr_str] = {}

                for age_b in list(range(8, 19)) + ["open"]:
                    age_str = str(age_b)
                    tables_yearly[course][g_key][yr_str][age_str] = {}
                    cell_meta_yearly[g_key][yr_str][age_str] = {}
                    for hy_key in ("H1", "H2"):
                        ev_dict = {}
                        ev_meta = {}
                        for ev_key in allowed_events:
                            total_by_course_ev[course][ev_key] += 1
                            total_by_course_age[course][age_str] += 1
                            empty_by_course_yr_age[(course, yr, age_str)][1] += 1

                            own_pb = yearly_pb.get((course, g_key, yr, age_b, hy_key, ev_key), {})
                            if own_pb:
                                nown_by_course_yr_age[(course, yr, age_str)].append(len(own_pb))

                            neighbor_pbs = (
                                {
                                    na: yearly_pb.get((course, g_key, yr, na, hy_key, ev_key), {})
                                    for na in (int(age_b) - 1, int(age_b) + 1)
                                    if 8 <= na <= 18
                                }
                                if isinstance(age_b, int)
                                else {}
                            )
                            resolved = resolve_cell_thresholds(
                                course=course,
                                gender=g_key,
                                age_b=age_b,
                                ev_key=ev_key,
                                own_pb=own_pb,
                                neighbor_pbs=neighbor_pbs,
                                pair_shifts=pair_shifts,
                                pair_counts=pair_counts,
                            )
                            if resolved is None:
                                empty_by_course_ev[course][ev_key] += 1
                                empty_by_course_age[course][age_str] += 1
                                empty_by_course_yr_age[(course, yr, age_str)][0] += 1
                                tier_by_course_yr_age[(course, yr, age_str)]["empty"] += 1
                                continue

                            thr_dict, c_meta = resolved
                            c_meta["half_year"] = hy_key
                            if yr == 2026:
                                c_meta["partial_year"] = True
                                c_meta["confidence_flag"] = (
                                    "low"
                                    if int(age_b) >= 15
                                    else _DOWNGRADE_CONF.get(c_meta["confidence_flag"], "low")
                                )
                            if (
                                isinstance(age_b, int)
                                and 11 <= age_b <= 14
                                and yr in (2025, 2026)
                                and c_meta["confidence_flag"] == "high"
                            ):
                                c_meta["confidence_flag"] = "medium"
                            if c_meta["method_used"].startswith("M3b") and own_pb:
                                raw_med = float(np.median(list(own_pb.values())))
                                ag_l = "8-10" if int(age_b) <= 10 else ("11-14" if int(age_b) <= 14 else "15-18")
                                m3b_shift_gt03_by_yr_ag[(course, yr, ag_l)][1] += 1
                                if abs(math.log(thr_dict["50"]) - math.log(raw_med)) > 0.03:
                                    m3b_shift_gt03_by_yr_ag[(course, yr, ag_l)][0] += 1
                            ev_dict[ev_key] = thr_dict
                            ev_meta[ev_key] = c_meta
                            method_counts_by_course[course][c_meta["method_used"]] += 1
                            conf_counts_by_course[course][c_meta["confidence_flag"]] += 1
                            tier_by_course_yr_age[(course, yr, age_str)][c_meta["method_used"]] += 1
                            n_values_used[course].append(int(round(c_meta["n_effective"])))

                        if ev_dict:
                            tables_yearly[course][g_key][yr_str][age_str][hy_key] = ev_dict
                            cell_meta_yearly[g_key][yr_str][age_str][hy_key] = ev_meta
                    if not tables_yearly[course][g_key][yr_str][age_str]:
                        tables_yearly[course][g_key][yr_str].pop(age_str, None)
                        cell_meta_yearly[g_key][yr_str].pop(age_str, None)

            # 2) BİRLEŞİK-YIL TABLO (_pooled_years.json) + AY UYUMLULUK (_compat.json)
            for age_b in list(range(8, 19)) + ["open"]:
                age_str = str(age_b)
                tables_pooled[course][g_key][age_str] = {}
                cell_meta_pooled[g_key][age_str] = {}
                tables_compat[course][g_key][age_str] = {}
                for hy_key in ("H1", "H2"):
                    ev_dict = {}
                    ev_meta = {}
                    for ev_key in allowed_events:
                        own_pb = pooled_pb.get((course, g_key, age_b, hy_key, ev_key), {})
                        neighbor_pbs = (
                            {
                                na: pooled_pb.get((course, g_key, na, hy_key, ev_key), {})
                                for na in (int(age_b) - 1, int(age_b) + 1)
                                if 8 <= na <= 18
                            }
                            if isinstance(age_b, int)
                            else {}
                        )
                        resolved = resolve_cell_thresholds(
                            course=course,
                            gender=g_key,
                            age_b=age_b,
                            ev_key=ev_key,
                            own_pb=own_pb,
                            neighbor_pbs=neighbor_pbs,
                            pair_shifts=pair_shifts,
                            pair_counts=pair_counts,
                        )
                        if resolved is not None:
                            thr_dict, c_meta = resolved
                            c_meta["half_year"] = hy_key
                            if yr == 2026:
                                c_meta["partial_year"] = True
                                c_meta["confidence_flag"] = (
                                    "low"
                                    if int(age_b) >= 15
                                    else _DOWNGRADE_CONF.get(c_meta["confidence_flag"], "low")
                                )
                            if (
                                isinstance(age_b, int)
                                and 11 <= age_b <= 14
                                and yr in (2025, 2026)
                                and c_meta["confidence_flag"] == "high"
                            ):
                                c_meta["confidence_flag"] = "medium"
                            if c_meta["method_used"].startswith("M3b") and own_pb:
                                raw_med = float(np.median(list(own_pb.values())))
                                ag_l = "8-10" if int(age_b) <= 10 else ("11-14" if int(age_b) <= 14 else "15-18")
                                m3b_shift_gt03_by_yr_ag[(course, yr, ag_l)][1] += 1
                                if abs(math.log(thr_dict["50"]) - math.log(raw_med)) > 0.03:
                                    m3b_shift_gt03_by_yr_ag[(course, yr, ag_l)][0] += 1
                            ev_dict[ev_key] = thr_dict
                            ev_meta[ev_key] = c_meta
                    if ev_dict:
                        tables_pooled[course][g_key][age_str][hy_key] = ev_dict
                        cell_meta_pooled[g_key][age_str][hy_key] = ev_meta
                        months_in_hy = range(1, 7) if hy_key == "H1" else range(7, 13)
                        for m in months_in_hy:
                            tables_compat[course][g_key][age_str][str(m)] = ev_dict
                if not tables_pooled[course][g_key][age_str]:
                    tables_pooled[course][g_key].pop(age_str, None)
                    cell_meta_pooled[g_key].pop(age_str, None)
                    tables_compat[course][g_key].pop(age_str, None)

        # assumed_lcm vs keyword_lcm medyan log(süre) farkı (n >= 30 hücreler)
        lcm_diffs = []
        lcm_weights = []
        for (src_k, g_k, ab_k, ev_k), a_lts in lcm_src_logs.items():
            if src_k != "assumed_lcm" or len(a_lts) < 30:
                continue
            k_lts = lcm_src_logs.get(("keyword_lcm", g_k, ab_k, ev_k), [])
            if len(k_lts) < 30:
                continue
            d_val = float(np.median(a_lts)) - float(np.median(k_lts))
            lcm_diffs.append(d_val)
            lcm_weights.append(min(len(a_lts), len(k_lts)))

        if lcm_diffs:
            lcm_diff_summary = {
                "cells": len(lcm_diffs),
                "weighted_mean": round(float(np.average(lcm_diffs, weights=lcm_weights)), 4),
                "min": round(float(min(lcm_diffs)), 4),
                "median": round(float(np.median(lcm_diffs)), 4),
                "max": round(float(max(lcm_diffs)), 4),
            }
        else:
            lcm_diff_summary = {"cells": 0, "weighted_mean": None, "min": None, "median": None, "max": None}

        # Yıl bazlı kapsama özeti (_meta.years)
        years_meta = {}
        for yr in years_list:
            yr_rows = year_cov_rows[(course, yr)]
            tot_yr_r = sum(yr_rows.values())
            n_ath = len(year_cov_sids[(course, yr)])
            y_entry = {
                "records": tot_yr_r,
                "distinct_athletes": n_ath,
                "sources": dict(yr_rows),
            }
            if course == "LCM" and tot_yr_r > 0:
                y_entry["keyword_lcm_ratio"] = round(yr_rows.get("keyword_lcm", 0) / tot_yr_r, 4)
            if yr == 2026:
                y_entry["partial_year"] = True
            years_meta[str(yr)] = y_entry

        # Meta üst bilgisi
        from datetime import datetime, timezone
        common_note = "yarışan sporcuların dağılımıdır; lisanslı/yarışa katılan sporcularla sınırlı"
        known_issues = (
            "kapsam yıldan yıla değişiyor (veri toplama yakın zamanlı, eski yıllar dar/elit ağırlıklı); "
            "yıllar arası puan farkı performans değişimi anlamına gelmeyebilir. "
            "Kanıt: 15-16 yaş tüm-etkinlik medyanı +%16-20, baraj/seçme/şampiyona medyanı ±%3.5, "
            "aynı sporcular %3-5 hızlanıyor."
        )
        coverage_version = "2026-11-30"
        generated_at = datetime.now(timezone.utc).isoformat()
        if course == "LCM":
            lcm_tot = source_rows["keyword_lcm"] + source_rows["assumed_lcm"]
            assumed_ratio = round(source_rows["assumed_lcm"] / lcm_tot, 4) if lcm_tot else 0.0
            meta_top = {
                "coverage_version": coverage_version,
                "generated_at": generated_at,
                "year_range": f"{min_year}-{max_year}",
                "excluded_years": "2003-2017 (keyword payı düşük, sporcu sayısı anomalili)",
                "reference": "aynı yıldaki aynı yaş ve cinsiyetteki yaşıtlar",
                "window_mode": "half_year",
                "open": "no_data",
                "open_note": "yıllık n_own >= 60 yalnızca 1-5 hücrede sağlanıyor",
                "population": "havuz bilgisi açık LCM + belirsiz (50 m varsayımı) etkinlikler",
                "note": common_note,
                "known_issues": known_issues,
                "assumed_lcm_record_ratio": assumed_ratio,
                "assumed_vs_keyword_lcm_log_diff": lcm_diff_summary,
                "assumed_lcm_diff_note": "yavaş yönde +%7, popülasyon farkı, SCM sızıntısı değil",
                "assumed_lcm_note": "belirsizlerin küçük bir kısmı SCM olabilir",
                "years": years_meta,
            }
        else:
            scm_type_counts = Counter(
                _classify_scm_event_type(ev_names[eid])
                for eid, c_val in ev_course.items()
                if c_val == "SCM" and eid not in excluded_event_ids
            )
            scm_rows = source_rows["keyword_scm"] + source_rows["puan_scm"]
            cov_ratio = round(scm_rows / len(candidates), 4) if candidates else 0.0
            scm_tot_cells = sum(total_by_course_age["SCM"].values()) or 1
            scm_emp_cells = sum(empty_by_course_age["SCM"].values())
            meta_top = {
                "coverage_version": coverage_version,
                "generated_at": generated_at,
                "year_range": f"{min_year}-{max_year}",
                "excluded_years": "2003-2017 (keyword payı düşük, sporcu sayısı anomalili)",
                "reference": "aynı yıldaki aynı yaş ve cinsiyetteki yaşıtlar",
                "window_mode": "half_year",
                "open": "no_data",
                "open_note": "yıllık n_own >= 60 sağlanamıyor",
                "population": "yalnızca havuz bilgisi açık SCM etkinlikleri (ağırlıkla okul/UGP)",
                "note": common_note,
                "known_issues": known_issues,
                "confidence": "low",
                "empty_cell_ratio": round(scm_emp_cells / scm_tot_cells, 4),
                "empty_cell_policy": "no_data",
                "coverage_ratio": cov_ratio,
                "event_type_distribution": dict(scm_type_counts),
                "years": years_meta,
            }

        metas_yearly[course] = {"_meta": meta_top, **cell_meta_yearly}
        metas_pooled[course] = {"_meta": {**meta_top, "reference": "tüm yıllar birleşik (2023-2026)"}, **cell_meta_pooled}

    # Yıllar arası medyan kayma (12 yaş M FREE_50) ve en fazla kayan 5 hücre (LCM)
    m12_free50_meds = {}
    for yr in years_list:
        pb_12 = yearly_pb.get(("LCM", "M", yr, 12, "H1", "FREE_50"), {})
        if pb_12:
            m12_free50_meds[yr] = round(float(np.median(list(pb_12.values()))) / 100.0, 2)

    cell_shifts = []
    for g_k in ("M", "F"):
        for age_b in range(8, 19):
            for hy_k in ("H1", "H2"):
                for ev_k in sorted(_VALID_EVENTS):
                    if ev_k == "MEDLEY_100":
                        continue
                    yr_meds = []
                    for yr in years_list:
                        pb_d = yearly_pb.get(("LCM", g_k, yr, age_b, hy_k, ev_k), {})
                        if len(pb_d) >= 30:
                            yr_meds.append((yr, float(np.median(np.log(list(pb_d.values()))))))
                    if len(yr_meds) >= 2:
                        vals_l = [x[1] for x in yr_meds]
                        span = max(vals_l) - min(vals_l)
                        cell_shifts.append((span, g_k, age_b, hy_k, ev_k, [(y, round(math.exp(v) / 100.0, 2)) for y, v in yr_meds]))
    top5_shifting_cells = sorted(cell_shifts, key=lambda x: -x[0])[:5]

    # A/B: Birleşik-yıl vs yıl-bazlı puan farkı dağılımı (LCM)
    ab_diffs_by_ag: Dict[str, List[int]] = defaultdict(list)
    ab_15_18_by_yr_m: Dict[Tuple[int, str], List[int]] = defaultdict(list)
    for (course, g_k, yr, age_b, hy_k, ev_k), pb_d in yearly_pb.items():
        if course != "LCM" or not pb_d:
            continue
        thr_y = tables_yearly["LCM"].get(g_k, {}).get(str(yr), {}).get(str(age_b), {}).get(hy_k, {}).get(ev_k)
        meta_y = metas_yearly["LCM"].get(g_k, {}).get(str(yr), {}).get(str(age_b), {}).get(hy_k, {}).get(ev_k, {})
        thr_p = tables_pooled["LCM"].get(g_k, {}).get(str(age_b), {}).get(hy_k, {}).get(ev_k)
        if not thr_y or not thr_p:
            continue
        ag_lbl = "open" if age_b == "open" else ("8-10" if int(age_b) <= 10 else ("11-14" if int(age_b) <= 14 else "15-18"))
        asc_y = np.array([thr_y[str(p)] for p in range(100, 0, -1)], dtype=np.int64)
        asc_p = np.array([thr_p[str(p)] for p in range(100, 0, -1)], dtype=np.int64)
        t_arr = np.array(list(pb_d.values()), dtype=np.int64)
        jy = np.searchsorted(asc_y, t_arr, side="left")
        jp = np.searchsorted(asc_p, t_arr, side="left")
        sy = np.where(jy < 100, 100 - jy, 0)
        sp = np.where(jp < 100, 100 - jp, 0)
        diffs_abs = np.abs(sy - sp).tolist()
        ab_diffs_by_ag[ag_lbl].extend(diffs_abs)
        if ag_lbl == "15-18":
            ab_15_18_by_yr_m[(yr, meta_y.get("method_used", "?"))].extend(diffs_abs)

    ab_summary = {}
    for ag_lbl, ds in ab_diffs_by_ag.items():
        arr = np.asarray(ds)
        ab_summary[ag_lbl] = {
            "n": len(arr),
            "mae": round(float(np.mean(arr)), 2),
            "gt10_pct": round(100.0 * float(np.mean(arr > 10)), 2),
        }
    ab_15_18_summary = {
        f"{yr}_{mu}": {"n": len(ds), "gt10_pct": round(100.0 * float(np.mean(np.asarray(ds) > 10)), 2)}
        for (yr, mu), ds in sorted(ab_15_18_by_yr_m.items())
    }

    flagged_cells = []
    for (course, age_b, ev_key), tot_c in total_rows_by_cell.items():
        exc_c = excluded_rows_by_cell.get((course, age_b, ev_key), 0)
        if tot_c > 0 and (exc_c / tot_c) > 0.30:
            flagged_cells.append((course, age_b, ev_key, exc_c, tot_c, exc_c / tot_c))

    stats = {
        "years_list": years_list,
        "total_scanned": total_scanned,
        "in_year_rows": in_year_rows,
        "drop_reasons": dict(drop_reasons),
        "source_events": dict(source_events),
        "source_rows": dict(source_rows),
        "medley100_lcm_dropped": medley100_lcm_dropped,
        "excluded_events": excluded_events_info,
        "event_excluded_rows": event_excluded_rows,
        "lcm_diff_summary": metas_yearly["LCM"]["_meta"]["assumed_vs_keyword_lcm_log_diff"],
        "consistency_class_counts": dict(consistency_class_counts),
        "consistency_row_counts": dict(consistency_row_counts),
        "consistency_excluded_top30": sorted(consistency_report_rows, key=lambda x: -abs(x[7]))[:30],
        "eid_special_rows": eid_special_rows,
        "flagged_cells_gt30pct": sorted(flagged_cells, key=lambda x: -x[5]),
        "fast_outliers": dict(fast_outliers),
        "slow_outliers": dict(slow_outliers),
        "fast_by_age_grp": dict(fast_by_age_grp),
        "slow_by_age_grp": dict(slow_by_age_grp),
        "method_counts_by_course": {c: dict(cnt) for c, cnt in method_counts_by_course.items()},
        "conf_counts_by_course": {c: dict(cnt) for c, cnt in conf_counts_by_course.items()},
        "empty_by_course_yr_age": {k: v for k, v in empty_by_course_yr_age.items()},
        "tier_by_course_yr_age": {k: dict(v) for k, v in tier_by_course_yr_age.items()},
        "nown_by_course_yr_age": {k: v for k, v in nown_by_course_yr_age.items()},
        "empty_by_course_ev": {c: dict(cnt) for c, cnt in empty_by_course_ev.items()},
        "total_by_course_ev": {c: dict(cnt) for c, cnt in total_by_course_ev.items()},
        "empty_by_course_age": {c: dict(cnt) for c, cnt in empty_by_course_age.items()},
        "total_by_course_age": {c: dict(cnt) for c, cnt in total_by_course_age.items()},
        "n_values_used": n_values_used,
        "m12_free50_meds": m12_free50_meds,
        "top5_shifting_cells": top5_shifting_cells,
        "ab_summary": ab_summary,
        "ab_15_18_summary": ab_15_18_summary,
        "m3b_shift_gt03_by_yr_ag": {k: v for k, v in m3b_shift_gt03_by_yr_ag.items()},
        "tables_pooled": tables_pooled,
        "metas_pooled": metas_pooled,
        "tables_compat": tables_compat,
    }
    return tables_yearly, metas_yearly, stats


def _validate_tables(tables: Dict[str, dict]) -> int:
    violations = 0

    def _check_node(node: dict) -> None:
        nonlocal violations
        if "1" in node and "100" in node and isinstance(node["1"], int):
            for p in range(2, 101):
                if node[str(p)] > node[str(p - 1)]:
                    violations += 1
        else:
            for v in node.values():
                if isinstance(v, dict):
                    _check_node(v)

    _check_node(tables)
    return violations


def _print_consistency_report(stats: dict) -> None:
    print("=== MADDE 2: BRANŞ/MESAFE TUTARLILIK RAPORU ===")
    print(f"LCM MEDLEY_100 hariç tutulan kayıt: {stats['medley100_lcm_dropped']}")
    print(f"Etkinlik düzeyinde dışlananlar (>%30): {len(stats['excluded_events'])} etkinlik, {stats['event_excluded_rows']} kayıt")
    for eid, c_val, name, exc_r, tot_r in stats["excluded_events"]:
        pct = (100.0 * exc_r / tot_r) if tot_r else 0.0
        print(f"  {c_val} | eid={eid} | {exc_r}/{tot_r} (%{pct:.1f}) | {name}")
    print("Sınıf bazında grup sayısı (havuz, sınıf):", stats["consistency_class_counts"])
    print("Sınıf bazında kayıt sayısı (havuz, sınıf):", stats["consistency_row_counts"])
    print("Hariç tutulan ilk 30 grup:")
    for row in stats["consistency_excluded_top30"]:
        print(f"  {row[0]} | eid={row[1]} | {row[3]} {row[4]} {row[5]} | n={row[6]} | d={row[7]:+.3f} | {row[8]} | {row[2][:45]}")
    if stats["eid_special_rows"]:
        print("Özel kontrol (eid=88 / 118 / 127):")
        for row in stats["eid_special_rows"]:
            print(f"  {row[0]} | eid={row[1]} | {row[3]} {row[4]} {row[5]} | n={row[6]} | d={row[7]:+.3f} | {row[8]}")
    if stats["flagged_cells_gt30pct"]:
        print("UYARI - %30'dan fazla kaydı hariç tutulan (course, yaş, ev_key) hücreleri:")
        for c, ab, ev, exc_c, tot_c, pct in stats["flagged_cells_gt30pct"][:20]:
            print(f"  {c} | yaş={ab} | {ev} | {exc_c}/{tot_c} (%{100*pct:.1f})")


def _print_full_report(tables: Dict[str, dict], metas: Dict[str, dict], stats: dict) -> None:
    print(f"\n=== GENEL VE HAVUZ RAPORLARI ===")
    print(f"Taranan toplam kayıt: {stats['total_scanned']}")
    print(f"Düşüş nedenleri: {stats['drop_reasons']}")
    print(f"course_source etkinlik sayıları: {stats['source_events']}")
    print(f"course_source kayıt sayıları: {stats['source_rows']}")
    lcm_tot = stats["source_rows"].get("keyword_lcm", 0) + stats["source_rows"].get("assumed_lcm", 0)
    if lcm_tot:
        print(f"LCM içinde assumed_lcm payı: %{100.0 * stats['source_rows'].get('assumed_lcm', 0) / lcm_tot:.1f}")
    print(f"assumed_lcm vs keyword_lcm log(süre) farkı: {stats['lcm_diff_summary']}")
    print(f"Kayıt düzeyi aykırı (hızlı / yavaş): fast={stats['fast_outliers']} ({stats['fast_by_age_grp']}), slow={stats['slow_outliers']} ({stats['slow_by_age_grp']})")

    _print_consistency_report(stats)

    for course in ("LCM", "SCM"):
        print(f"\n--- {course} YIL BAZLI KAPSAMA VE DOLULUK RAPORU ---")
        print(f"Yöntem dağılımı: {stats['method_counts_by_course'][course]}")
        print(f"Güven dağılımı: {stats['conf_counts_by_course'][course]}")

        yrs_meta = metas[course]["_meta"]["years"]
        ath_counts = [yrs_meta[str(y)]["distinct_athletes"] for y in stats["years_list"]]
        print("Yıl bazında kapsama:")
        for idx_y, yr in enumerate(stats["years_list"]):
            ym = yrs_meta[str(yr)]
            dev_flag = ""
            nbrs = [ath_counts[j] for j in (idx_y - 1, idx_y + 1) if 0 <= j < len(ath_counts) and ath_counts[j] > 0]
            if nbrs:
                avg_n = sum(nbrs) / len(nbrs)
                if abs(ym["distinct_athletes"] - avg_n) / avg_n > 0.30:
                    dev_flag = " [UYARI: >%30 SAPMA]"
            extra = f", kw_lcm=%{100*ym.get('keyword_lcm_ratio', 0):.1f}" if course == "LCM" else ""
            part = " (partial)" if ym.get("partial_year") else ""
            print(f"  {yr}{part}: kayıt={ym['records']}, sporcu={ym['distinct_athletes']}{extra}{dev_flag}")

        print("Yıl x Yaş doluluk ve kademe dağılımı:")
        for yr in stats["years_list"]:
            print(f"  [{yr}]")
            for age_key in [str(a) for a in range(8, 19)] + ["open"]:
                emp, tot = stats["empty_by_course_yr_age"].get((course, yr, age_key), [0, 0])
                pct = (100.0 * emp / tot) if tot else 0.0
                tc = stats["tier_by_course_yr_age"].get((course, yr, age_key), {})
                nows = stats["nown_by_course_yr_age"].get((course, yr, age_key), [])
                if nows:
                    arr_n = np.asarray(nows)
                    n_str = f"n_own={int(arr_n.min())}/{int(np.median(arr_n))}/{int(arr_n.max())}"
                else:
                    n_str = "n_own=-"
                print(
                    f"    yaş={age_key:>4}: boş={emp}/{tot} (%{pct:4.1f}) | "
                    f"M0={tc.get('M0',0)}, M3b={tc.get('M3b_pooled',0)}, M3b_t={tc.get('M3b_pooled_tight',0)} | {n_str}"
                )

        print("Örnek (M / 12 yaş / H1 / FREE_50) yıl bazlı:")
        for yr in stats["years_list"]:
            ex = tables[course].get("M", {}).get(str(yr), {}).get("12", {}).get("H1", {}).get("FREE_50")
            ex_m = metas[course].get("M", {}).get(str(yr), {}).get("12", {}).get("H1", {}).get("FREE_50")
            if ex and ex_m:
                pts = {k: ex[k] for k in ("1", "25", "50", "75", "90", "100")}
                print(f"  {yr}: {pts} | method={ex_m['method_used']}, n_own={ex_m['n_own']}, n_eff={ex_m['n_effective']}")
            else:
                print(f"  {yr}: veri yok")

    print(f"\nYıllar arası 12 yaş M FREE_50 (LCM H1) medyanları: {stats['m12_free50_meds']}")
    print("En fazla kayan 5 hücre (LCM):")
    for span, g_k, age_b, hy_k, ev_k, y_meds in stats["top5_shifting_cells"]:
        print(f"  {g_k} yaş={age_b} {hy_k} {ev_k}: span_log={span:.3f} -> {y_meds}")
    print(f"A/B (Yıl-Bazlı vs Birleşik-Yıl, LCM): {stats['ab_summary']}")
    print(f"A/B 15-18 yaş kırılımı (yıl_method): {stats['ab_15_18_summary']}")
    print("M3b 50. puan vs ham medyan (|log fark| > 0.03):")
    for (c, yr, ag), (gt03, tot) in sorted(stats["m3b_shift_gt03_by_yr_ag"].items()):
        if tot > 0:
            print(f"  {c} {yr} {ag}: {gt03}/{tot} (%{100*gt03/tot:.1f})")

    tot_viol = (
        _validate_tables(tables)
        + _validate_tables(stats["tables_pooled"])
        + _validate_tables(stats["tables_compat"])
    )
    print(f"\nDoğrulama - Monotonluk ihlali (tüm tablolar): {tot_viol}")


def main() -> None:
    parser = argparse.ArgumentParser(description="TR 0-100 aylık puan dağılımı üretici")
    parser.add_argument("--db", default=_DEFAULT_DB, help="SQLite veritabanı yolu")
    parser.add_argument("--out", default=_DEFAULT_OUT, help="Temel çıktı JSON yolu (_lcm/_scm eklenir)")
    parser.add_argument("--min-year", type=int, default=2018, help="Başlangıç yılı (varsayılan: 2018)")
    parser.add_argument("--max-year", type=int, default=2026, help="Bitiş yılı (varsayılan: 2026)")
    parser.add_argument("--outlier-k", type=float, default=5.0, help="MAD aykırı değer çarpanı (varsayılan: 5.0)")
    parser.add_argument("--min-n", type=int, default=30, help="Hücre başına minimum sporcu sayısı (varsayılan: 30)")
    parser.add_argument("--max-radius", type=int, default=3, help="Komşu ay yarıçapı (varsayılan: 3)")
    parser.add_argument("--dry-run", action="store_true", help="Dosyaya yazmadan istatistikleri göster")
    args = parser.parse_args()

    if not os.path.exists(args.db):
        print(f"HATA: Veritabanı bulunamadı: {args.db}", file=sys.stderr)
        sys.exit(1)

    tables, metas, stats = build_distribution(
        args.db,
        min_year=args.min_year,
        max_year=args.max_year,
        outlier_k=args.outlier_k,
        min_n=args.min_n,
        max_radius=args.max_radius,
    )
    _print_full_report(tables, metas, stats)

    if args.dry_run:
        return

    paths = _resolve_output_paths(args.out)
    base, ext = os.path.splitext(args.out)
    if not ext:
        ext = ".json"
    for course, (data_path, meta_path) in paths.items():
        os.makedirs(os.path.dirname(os.path.abspath(data_path)), exist_ok=True)
        c_low = course.lower()
        pooled_path = f"{base}_{c_low}_pooled_years{ext}"
        pooled_meta_path = f"{base}_{c_low}_pooled_years_meta{ext}"
        compat_path = f"{base}_{c_low}_compat{ext}"
        with open(data_path, "w", encoding="utf-8") as f:
            json.dump(tables[course], f, separators=(",", ":"), ensure_ascii=False)
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(metas[course], f, separators=(",", ":"), ensure_ascii=False)
        with open(pooled_path, "w", encoding="utf-8") as f:
            json.dump(stats["tables_pooled"][course], f, separators=(",", ":"), ensure_ascii=False)
        with open(pooled_meta_path, "w", encoding="utf-8") as f:
            json.dump(stats["metas_pooled"][course], f, separators=(",", ":"), ensure_ascii=False)
        with open(compat_path, "w", encoding="utf-8") as f:
            json.dump(stats["tables_compat"][course], f, separators=(",", ":"), ensure_ascii=False)
        print(f"Kaydedildi ({course}): {data_path}, {meta_path}, {pooled_path}, {compat_path}")


if __name__ == "__main__":
    main()
