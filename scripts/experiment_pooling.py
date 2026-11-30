# -*- coding: utf-8 -*-
"""
Yalnızca-Okuma Havuzlama Deneyi (scripts/experiment_pooling.py).
Küçük n'de farklı havuzlama ve küçültme (shrinkage) yöntemlerinin
gerçek yüzdelik eşiklerine ve sporcu puanlarına yakınlığını ölçer.

Üretim tablolarına ve build_tr_points_0_100.py mantığına dokunmaz.
"""

import argparse
import csv
import math
import os
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Set, Tuple

import numpy as np

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
sys.path.insert(0, os.path.join(_REPO_ROOT, "yuzme_projesi"))

from build_tr_points_0_100 import (  # noqa: E402
    _VALID_EVENTS,
    _VALID_ZAMAN_KONTROLU,
    _check_distance_signature,
    _find_excluded_events,
    _is_course_event_allowed,
    _normalize_course,
    _normalize_gender,
    _normalize_stroke,
    _outlier_bounds,
    _puan_implied_vote,
    _should_apply_slow_outlier,
    _strict_keyword_course,
)

from pooling_core import (  # noqa: E402
    thresholds_array_from_weighted as thresholds_from_weighted,
    weighted_quantiles,
)

_DEFAULT_DB = os.path.join(_REPO_ROOT, "database", "yuzme_veritabani.db")
_EVAL_PCTS = (10, 25, 50, 75, 90, 95, 99)
_EVAL_QS = np.array([1.0 - p / 100.0 for p in _EVAL_PCTS], dtype=np.float64)


def score_athletes(times_cs: np.ndarray, thresholds_1_100: np.ndarray) -> np.ndarray:
    """
    Her sporcunun süresini aşmayan en yüksek eşik puanını (0..100) vektörel hesaplar.
    thresholds_1_100 azalan sıradadır (indeks 0 -> 1 puan, indeks 99 -> 100 puan).
    """
    # thresholds[::-1] artan sırada: 100 puan eşiği indeks 0'da
    asc = thresholds_1_100[::-1]
    # searchsorted(asc, t, side='right') -> t'den küçük veya eşit en hızlı eşik sayısı
    idx = np.searchsorted(asc, times_cs, side="right")
    # idx == 0 -> hiçbir eşiği geçemedi (0 puan); idx == k -> puan = 100 - (k - 1)?
    # Dikkat: asc[0] = 100 puan eşiği. t <= asc[0] ise idx >= 1, en yüksek puan = 100.
    # Genel olarak t <= asc[j] sağlayan en küçük j için puan = 100 - j.
    # searchsorted(asc, t, side='left') ilk asc[j] >= t indeksini verir!
    j = np.searchsorted(asc, times_cs, side="left")
    scores = np.where(j < 100, 100 - j, 0)
    return scores.astype(np.int32)


def age_group_of(age: object) -> str:
    if age == "open":
        return "open"
    a = int(age)
    if a <= 10:
        return "8-10"
    if a <= 14:
        return "11-14"
    return "15-18"


def event_group_of(ev_key: str) -> str:
    d = int(ev_key.split("_")[1])
    if d == 50:
        return "50m"
    if d == 100:
        return "100m"
    return "200m+"


def load_cleaned_records(db_path: str) -> List[Tuple[str, str, int, object, int, str, int, int]]:
    """
    build_tr_points_0_100 temizlik adımlarını tüm yıllar üzerinde uygular.
    Dönüş: [(course, gender, year, age_b, month, ev_key, sporcu_id, time_cs), ...]
    """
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

    ev_names: Dict[int, str] = {}
    ev_kw: Dict[int, str] = {}
    ev_puan_votes: Dict[int, Counter] = defaultdict(Counter)
    candidates = []

    for (
        event_id, sporcu_id, cinsiyet, dogum_yili, stil, mesafe,
        derece_saniye, puan, zk, dosya_adi, musabaka_adi, tarih, havuz_col
    ) in cur.execute(query):
        if not tarih or len(tarih) < 7 or dogum_yili is None:
            continue
        try:
            year = int(tarih[:4])
            month = int(tarih[5:7])
        except (ValueError, TypeError):
            continue
        if not (1 <= month <= 12) or year < 2000 or year > 2030:
            continue

        if zk is not None and zk not in _VALID_ZAMAN_KONTROLU:
            continue
        if derece_saniye is None or float(derece_saniye) <= 0:
            continue

        g_key = _normalize_gender(cinsiyet)
        s_key = _normalize_stroke(stil)
        if not g_key or not s_key or mesafe is None:
            continue

        dist = int(mesafe)
        ev_key = f"{s_key}_{dist}"
        if ev_key not in _VALID_EVENTS:
            continue

        age = year - int(dogum_yili)
        if age < 8 or age > 30:
            continue

        sec = float(derece_saniye)
        time_cs = int(round(sec * 100))
        if time_cs <= 0:
            continue

        if event_id is not None:
            if event_id not in ev_names:
                ev_names[event_id] = musabaka_adi or ""
            if event_id not in ev_kw:
                kw = _normalize_course(havuz_col) or _strict_keyword_course(musabaka_adi, dosya_adi)
                if kw:
                    ev_kw[event_id] = kw

        pv = _puan_implied_vote(g_key, s_key, dist, sec, puan)
        if pv and event_id is not None:
            ev_puan_votes[event_id][pv] += 1

        candidates.append((event_id, int(sporcu_id), g_key, year, age, month, ev_key, time_cs))

    conn.close()

    puan_scm_eids = set()
    for eid, v in ev_puan_votes.items():
        if ev_kw.get(eid) in ("LCM", "SCM"):
            continue
        tot_v = v["SCM"] + v["LCM"]
        if tot_v >= 20 and (v["SCM"] / tot_v) >= 0.80:
            puan_scm_eids.add(eid)

    ev_course: Dict[int, str] = {}
    for eid in ev_names:
        kw = ev_kw.get(eid)
        if kw == "SCM":
            ev_course[eid] = "SCM"
        elif kw == "LCM":
            ev_course[eid] = "LCM"
        elif eid in puan_scm_eids:
            ev_course[eid] = "SCM"
        else:
            ev_course[eid] = "LCM"

    passed_stage1 = []
    for eid, sid, g_key, year, age, month, ev_key, time_cs in candidates:
        course = ev_course.get(eid, "LCM")
        if not _is_course_event_allowed(course, ev_key):
            continue
        passed_stage1.append((eid, course, sid, g_key, year, age, month, ev_key, time_cs))

    # Branş/mesafe tutarlılık kontrolü
    ev_grp_logs: Dict[Tuple[int, str, str, object, str], List[float]] = defaultdict(list)
    ref_grp_logs: Dict[Tuple[str, str, object, str], List[Tuple[int, float]]] = defaultdict(list)

    for eid, course, sid, g_key, year, age, month, ev_key, time_cs in passed_stage1:
        age_b: object = "open" if age >= 19 else age
        lt = math.log(time_cs)
        ev_grp_logs[(eid, course, g_key, age_b, ev_key)].append(lt)
        ref_grp_logs[(course, g_key, age_b, ev_key)].append((eid, lt))

    stroke_dist_refs: Dict[Tuple[str, str, object, str], Dict[str, float]] = defaultdict(dict)
    for (course, g_key, age_b, ev_key), items in ref_grp_logs.items():
        if len(items) >= 15:
            s_key = ev_key.split("_")[0]
            stroke_dist_refs[(course, g_key, age_b, s_key)][ev_key] = float(
                np.median([x[1] for x in items])
            )

    excluded_groups = set()
    ev_total_rows: Dict[int, int] = Counter()
    ev_excluded_rows: Dict[int, int] = Counter()

    for (eid, course, g_key, age_b, ev_key), lts in ev_grp_logs.items():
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
        high_thr = 0.60 if is_young else 0.50
        if is_sig or abs(d) > high_thr:
            excluded_groups.add((eid, course, g_key, age_b, ev_key))
            ev_excluded_rows[eid] += len(lts)

    excluded_eids = _find_excluded_events(ev_total_rows, ev_excluded_rows, threshold=0.30)

    # Aykırı değer sınırları: (course, g_key, age_b, ev_key) bazında (tüm yıllar/aylar)
    grp_times: Dict[Tuple[str, str, object, str], List[int]] = defaultdict(list)
    stage2 = []
    for eid, course, sid, g_key, year, age, month, ev_key, time_cs in passed_stage1:
        age_b = "open" if age >= 19 else age
        if eid in excluded_eids or (eid, course, g_key, age_b, ev_key) in excluded_groups:
            continue
        grp_times[(course, g_key, age_b, ev_key)].append(time_cs)
        stage2.append((course, g_key, year, age_b, month, ev_key, sid, time_cs))

    bounds_map = {k: _outlier_bounds(ts, k=5.0) for k, ts in grp_times.items()}
    cleaned = []
    for course, g_key, year, age_b, month, ev_key, sid, time_cs in stage2:
        lo_bnd, hi_bnd = bounds_map[(course, g_key, age_b, ev_key)]
        if lo_bnd is not None:
            if time_cs < lo_bnd:
                continue
            if _should_apply_slow_outlier(age_b) and hi_bnd is not None and time_cs > hi_bnd:
                continue
        cleaned.append((course, g_key, year, age_b, month, ev_key, sid, time_cs))

    return cleaned


def build_cell_maps(
    cleaned: List[Tuple[str, str, int, object, int, str, int, int]],
    course: str,
    window_mode: str,
) -> Dict[Tuple[str, int, object, int, str], Dict[int, int]]:
    """
    (gender, year, age_b, window, ev_key) -> {sporcu_id: best_time_cs}
    window_mode: 'ay' (1..12) veya 'yariyil' (1=Oca-Haz, 2=Tem-Ara)
    """
    cells: Dict[Tuple[str, int, object, int, str], Dict[int, int]] = defaultdict(dict)
    for c, g_key, year, age_b, month, ev_key, sid, time_cs in cleaned:
        if c != course:
            continue
        win = month if window_mode == "ay" else (1 if month <= 6 else 2)
        b = cells[(g_key, year, age_b, win, ev_key)]
        prev = b.get(sid)
        if prev is None or time_cs < prev:
            b[sid] = time_cs
    return cells


def report_truth_distribution(
    lcm_ay: Dict[Tuple[str, int, object, int, str], Dict[int, int]],
    lcm_yy: Dict[Tuple[str, int, object, int, str], Dict[int, int]],
    scm_ay: Dict[Tuple[str, int, object, int, str], Dict[int, int]],
    scm_yy: Dict[Tuple[str, int, object, int, str], Dict[int, int]],
) -> Tuple[List[Tuple[str, int, object, int, str]], List[Tuple[str, int, object, int, str]]]:
    truth_ay = [k for k, v in lcm_ay.items() if len(v) >= 120]
    truth_yy = [k for k, v in lcm_yy.items() if len(v) >= 120]
    scm_t_ay = sum(1 for v in scm_ay.values() if len(v) >= 120)
    scm_t_yy = sum(1 for v in scm_yy.values() if len(v) >= 120)

    print("=== MADDE 2: TRUTH HÜCRE DAĞILIMI (N >= 120) ===")
    print(f"LCM truth hücre sayısı: ay={len(truth_ay)}, yarıyıl={len(truth_yy)}")
    print(f"SCM truth hücre sayısı (yalnızca sayı): ay={scm_t_ay}, yarıyıl={scm_t_yy}")

    for w_name, t_list in (("ay", truth_ay), ("yarıyıl", truth_yy)):
        ag_cnt = Counter(age_group_of(k[2]) for k in t_list)
        ev_cnt = Counter(event_group_of(k[4]) for k in t_list)
        print(f"  [{w_name}] Yaş grupları:")
        for ag in ("8-10", "11-14", "15-18", "open"):
            c = ag_cnt.get(ag, 0)
            flag = " [YETERSİZ]" if c < 15 else ""
            print(f"    {ag:>5}: {c}{flag}")
        print(f"  [{w_name}] Branş grupları:")
        for eg in ("50m", "100m", "200m+"):
            c = ev_cnt.get(eg, 0)
            flag = " [YETERSİZ]" if c < 15 else ""
            print(f"    {eg:>5}: {c}{flag}")

    return truth_ay, truth_yy


def filter_aux_no_leakage(
    cells: Dict[Tuple[str, int, object, int, str], Dict[int, int]],
    truth_ids: Set[int],
) -> Dict[Tuple[str, int, object, int, str], Dict[int, int]]:
    """
    SIZINTI KONTROLÜ: T'deki tüm sporcuları yardımcı veriden tamamen çıkarır.
    """
    out: Dict[Tuple[str, int, object, int, str], Dict[int, int]] = {}
    for k, pb_dict in cells.items():
        filtered = {sid: t for sid, t in pb_dict.items() if sid not in truth_ids}
        if filtered:
            out[k] = filtered
    return out


def thin_aux_athletes(
    aux_cells: Dict[Tuple[str, int, object, int, str], Dict[int, int]],
    keep_prob: float,
    rng: np.random.Generator,
) -> Dict[Tuple[str, int, object, int, str], Dict[int, int]]:
    if keep_prob >= 1.0:
        return aux_cells
    all_sids = sorted({sid for d in aux_cells.values() for sid in d})
    if not all_sids:
        return {}
    mask = rng.random(len(all_sids)) < keep_prob
    kept = {sid for sid, m in zip(all_sids, mask) if m}
    out: Dict[Tuple[str, int, object, int, str], Dict[int, int]] = {}
    for k, d in aux_cells.items():
        sub = {sid: t for sid, t in d.items() if sid in kept}
        if sub:
            out[k] = sub
    return out


def _estimate_age_shifts(
    aux_cells: Dict[Tuple[str, int, object, int, str], Dict[int, int]],
) -> Tuple[
    Dict[Tuple[str, str, int, int], float],
    Dict[Tuple[str, str, int, int], float],
    Dict[Tuple[str, str, int], float],
]:
    """
    1) medyan farkı: (gender, ev_key, target_age, neighbor_age) -> med(log target) - med(log neighbor)
    2) sporcu-çifti farkı (ardışık yaş): (gender, ev_key, target_age, neighbor_age)
    3) MAD ölçeği: (gender, ev_key, age) -> log-süre MAD
    """
    # Yıl + yaş bazında sporcu süreleri
    by_g_ev_yr_age: Dict[Tuple[str, str, int, int], Dict[int, int]] = defaultdict(dict)
    by_g_ev_age_logs: Dict[Tuple[str, str, int], List[float]] = defaultdict(list)

    for (g, yr, age_b, win, ev), d in aux_cells.items():
        if not isinstance(age_b, int):
            continue
        for sid, t in d.items():
            prev = by_g_ev_yr_age[(g, ev, yr, age_b)].get(sid)
            if prev is None or t < prev:
                by_g_ev_yr_age[(g, ev, yr, age_b)][sid] = t
            by_g_ev_age_logs[(g, ev, age_b)].append(math.log(t))

    mad_map: Dict[Tuple[str, str, int], float] = {}
    for k, lts in by_g_ev_age_logs.items():
        if len(lts) >= 15:
            arr = np.asarray(lts, dtype=np.float64)
            med = float(np.median(arr))
            mad = float(np.median(np.abs(arr - med))) * 1.4826
            if mad > 0:
                mad_map[k] = mad

    # Aynı yıl iki yaşın medyan farkları (yıllar üzerinden medyan)
    diff_samples: Dict[Tuple[str, str, int, int], List[float]] = defaultdict(list)
    # Sporcu-çifti: (g, ev, sid, age) -> best_t
    by_sid_age: Dict[Tuple[str, str, int], Dict[int, int]] = defaultdict(dict)
    for (g, ev, yr, age), d in by_g_ev_yr_age.items():
        for sid, t in d.items():
            prev = by_sid_age[(g, ev, sid)].get(age)
            if prev is None or t < prev:
                by_sid_age[(g, ev, sid)][age] = t

    all_g_ev_yr = {(g, ev, yr) for (g, ev, yr, _) in by_g_ev_yr_age}
    for g, ev, yr in all_g_ev_yr:
        for a_tgt in range(8, 19):
            d_tgt = by_g_ev_yr_age.get((g, ev, yr, a_tgt), {})
            if len(d_tgt) < 10:
                continue
            med_t = float(np.median(np.log(list(d_tgt.values()))))
            for delta in (-2, -1, 1, 2):
                a_nbr = a_tgt + delta
                if not (8 <= a_nbr <= 18):
                    continue
                d_nbr = by_g_ev_yr_age.get((g, ev, yr, a_nbr), {})
                if len(d_nbr) < 10:
                    continue
                med_n = float(np.median(np.log(list(d_nbr.values()))))
                diff_samples[(g, ev, a_tgt, a_nbr)].append(med_t - med_n)

    med_shift = {k: float(np.median(v)) for k, v in diff_samples.items() if v}

    pair_diffs: Dict[Tuple[str, str, int, int], List[float]] = defaultdict(list)
    for (g, ev, sid), age_map in by_sid_age.items():
        for a_tgt in range(8, 19):
            if a_tgt not in age_map:
                continue
            for delta in (-1, 1):
                a_nbr = a_tgt + delta
                if a_nbr in age_map:
                    pair_diffs[(g, ev, a_tgt, a_nbr)].append(
                        math.log(age_map[a_tgt]) - math.log(age_map[a_nbr])
                    )
    pair_shift = {k: float(np.median(v)) for k, v in pair_diffs.items() if len(v) >= 5}

    return med_shift, pair_shift, mad_map


def _merge_best_weighted(
    sources: List[Tuple[Dict[int, int], float, Optional[float], Optional[Tuple[float, float, float]]]]
) -> Tuple[np.ndarray, np.ndarray]:
    """
    sources: [(pb_dict, weight, log_shift, scale_params=(med_nbr_log, mad_nbr, mad_tgt)), ...]
    Aynı sporcu birden çok kaynakta varsa en iyi (en küçük) dönüştürülmüş süreyi alır.
    """
    best: Dict[int, Tuple[float, float]] = {}  # sid -> (time_cs, weight)
    for d, w, shift, sc in sources:
        for sid, t_cs in d.items():
            lt = math.log(t_cs)
            if sc is not None:
                med_n, mad_n, mad_t = sc
                lt_adj = (med_n + (shift or 0.0)) + (lt - med_n) * (mad_t / mad_n)
                t_adj = math.exp(lt_adj)
            elif shift is not None:
                t_adj = math.exp(lt + shift)
            else:
                t_adj = float(t_cs)

            prev = best.get(sid)
            if prev is None or t_adj < prev[0]:
                best[sid] = (t_adj, w)
            elif t_adj == prev[0] and w > prev[1]:
                best[sid] = (t_adj, w)

    if not best:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
    vals = np.array([v[0] for v in best.values()], dtype=np.float64)
    wts = np.array([v[1] for v in best.values()], dtype=np.float64)
    return vals, wts


def run_methods_on_sample(
    cell_key: Tuple[str, int, object, int, str],
    s_dict: Dict[int, int],
    aux_cells: Dict[Tuple[str, int, object, int, str], Dict[int, int]],
    window_mode: str,
    med_shift: Dict[Tuple[str, str, int, int], float],
    pair_shift: Dict[Tuple[str, str, int, int], float],
    mad_map: Dict[Tuple[str, str, int], float],
) -> Dict[str, Optional[np.ndarray]]:
    g, yr, age_b, win, ev = cell_key
    n_own = len(s_dict)
    results: Dict[str, Optional[np.ndarray]] = {}

    def _finish(vals: np.ndarray, wts: np.ndarray) -> Optional[np.ndarray]:
        if len(vals) < 5:
            return None
        return thresholds_from_weighted(vals, wts)

    # M0: yalnızca S
    v0, w0 = _merge_best_weighted([(s_dict, 1.0, None, None)])
    results["M0"] = _finish(v0, w0)

    # M1: komşu aylar (yalnızca 'ay' tasarımı)
    if window_mode == "ay":
        merged_m1: Dict[int, int] = dict(s_dict)
        for r in range(1, 7):
            if len(merged_m1) >= 30:
                break
            for m in range(max(1, win - r), min(12, win + r) + 1):
                if m == win:
                    continue
                for sid, t in aux_cells.get((g, yr, age_b, m, ev), {}).items():
                    prev = merged_m1.get(sid)
                    if prev is None or t < prev:
                        merged_m1[sid] = t
        v1, w1 = _merge_best_weighted([(merged_m1, 1.0, None, None)])
        results["M1"] = _finish(v1, w1)
    else:
        results["M1"] = None

    # M2, M3, M3b, M3c, M4 (yaş komşuları: yalnızca 8..18 arası için komşu yaş)
    if isinstance(age_b, int):
        # M2: ham +-1 yaş
        src_m2 = [(s_dict, 1.0, None, None)]
        for d_age in (-1, 1):
            na = age_b + d_age
            if 8 <= na <= 18:
                src_m2.append((aux_cells.get((g, yr, na, win, ev), {}), 0.5, None, None))
        results["M2"] = _finish(*_merge_best_weighted(src_m2))

        # M3: düzeltmeli +-1 yaş
        src_m3 = [(s_dict, 1.0, None, None)]
        src_m3b = [(s_dict, 1.0, None, None)]
        src_m3c = [(s_dict, 1.0, None, None)]
        mad_t = mad_map.get((g, ev, age_b))

        for d_age in (-1, 1):
            na = age_b + d_age
            if not (8 <= na <= 18):
                continue
            nbr_d = aux_cells.get((g, yr, na, win, ev), {})
            if not nbr_d:
                continue
            sh = med_shift.get((g, ev, age_b, na), 0.0)
            src_m3.append((nbr_d, 0.5, sh, None))

            sh_b = pair_shift.get((g, ev, age_b, na), sh)
            src_m3b.append((nbr_d, 0.5, sh_b, None))

            mad_n = mad_map.get((g, ev, na))
            if mad_t and mad_n and len(nbr_d) >= 5:
                med_n = float(np.median(np.log(list(nbr_d.values()))))
                src_m3c.append((nbr_d, 0.5, sh, (med_n, mad_n, mad_t)))
            else:
                src_m3c.append((nbr_d, 0.5, sh, None))

        results["M3"] = _finish(*_merge_best_weighted(src_m3))
        results["M3b"] = _finish(*_merge_best_weighted(src_m3b))
        results["M3c"] = _finish(*_merge_best_weighted(src_m3c))

        # M4: düzeltmeli +-2 yaş (1 / 0.5 / 0.25)
        src_m4 = [(s_dict, 1.0, None, None)]
        for d_age, wt in ((-2, 0.25), (-1, 0.5), (1, 0.5), (2, 0.25)):
            na = age_b + d_age
            if 8 <= na <= 18:
                nbr_d = aux_cells.get((g, yr, na, win, ev), {})
                if nbr_d:
                    sh = med_shift.get((g, ev, age_b, na), 0.0)
                    src_m4.append((nbr_d, wt, sh, None))
        results["M4"] = _finish(*_merge_best_weighted(src_m4))
    else:
        for mname in ("M2", "M3", "M3b", "M3c", "M4"):
            results[mname] = results["M0"]

    # M5: komşu yıl (+-1 yıl, aynı yaş, ağırlık 0.5)
    src_m5 = [(s_dict, 1.0, None, None)]
    for dy in (-1, 1):
        nbr_y = aux_cells.get((g, yr + dy, age_b, win, ev), {})
        if nbr_y:
            src_m5.append((nbr_y, 0.5, None, None))
    results["M5"] = _finish(*_merge_best_weighted(src_m5))

    # M6: shrinkage (S vs tüm yıl birleşik)
    max_w = 12 if window_mode == "ay" else 2
    yr_pool: Dict[int, int] = dict(s_dict)
    for w_i in range(1, max_w + 1):
        for sid, t in aux_cells.get((g, yr, age_b, w_i, ev), {}).items():
            prev = yr_pool.get(sid)
            if prev is None or t < prev:
                yr_pool[sid] = t
    q_s = results["M0"]
    q_yr = _finish(*_merge_best_weighted([(yr_pool, 1.0, None, None)]))
    for k_sh in (15, 30, 60):
        key_m = f"M6_{k_sh}"
        if q_s is None or q_yr is None:
            results[key_m] = q_s
        else:
            w_s = n_own / (n_own + k_sh)
            mix = np.rint(w_s * q_s + (1.0 - w_s) * q_yr).astype(np.int64)
            results[key_m] = np.minimum.accumulate(mix)

    # M7: M1 + M3 birleşik
    if window_mode == "ay":
        merged_m7: Dict[int, int] = dict(s_dict)
        for r in range(1, 7):
            if len(merged_m7) >= 30:
                break
            for m in range(max(1, win - r), min(12, win + r) + 1):
                if m == win:
                    continue
                for sid, t in aux_cells.get((g, yr, age_b, m, ev), {}).items():
                    prev = merged_m7.get(sid)
                    if prev is None or t < prev:
                        merged_m7[sid] = t
        src_m7 = [(merged_m7, 1.0, None, None)]
        if len(merged_m7) < 30 and isinstance(age_b, int):
            for d_age in (-1, 1):
                na = age_b + d_age
                if 8 <= na <= 18:
                    nbr_d = aux_cells.get((g, yr, na, win, ev), {})
                    if nbr_d:
                        sh = med_shift.get((g, ev, age_b, na), 0.0)
                        src_m7.append((nbr_d, 0.5, sh, None))
        results["M7"] = _finish(*_merge_best_weighted(src_m7))
    else:
        results["M7"] = results["M3"]

    return results


def run_experiment(
    cells: Dict[Tuple[str, int, object, int, str], Dict[int, int]],
    truth_keys: List[Tuple[str, int, object, int, str]],
    window_mode: str,
    n_owns: Tuple[int, ...] = (10, 15, 20, 30, 45, 60),
    repeats: int = 100,
    seed: int = 42,
) -> Tuple[List[dict], dict]:
    rng = np.random.default_rng(seed)
    methods = ("M0", "M1", "M2", "M3", "M3b", "M3c", "M4", "M5", "M6_15", "M6_30", "M6_60", "M7")
    # Bellek dostu artımlı toplama: (window, scenario, method, n_own, age_grp, ev_grp, gender)
    agg: Dict[Tuple[str, str, str, int, str, str, str], List[float]] = defaultdict(lambda: [0.0] * 10)
    # [0:total, 1:failed, 2:sum_mae, 3:sum_gt5, 4:sum_mae90, 5:cnt_mae90, 6:sum_b50, 7:sum_b90, 8:sum_b95, 9:sum_rmse90]
    cell_mae_sum: Dict[Tuple[str, str, int, Tuple], List[float]] = defaultdict(lambda: [0.0, 0])

    by_g_ev_cells: Dict[Tuple[str, str], Dict[Tuple[str, int, object, int, str], Dict[int, int]]] = defaultdict(dict)
    for k, d in cells.items():
        by_g_ev_cells[(k[0], k[4])][k] = d

    for c_idx, ck in enumerate(truth_keys):
        pb_dict = cells[ck]
        all_sids = np.array(sorted(pb_dict.keys()), dtype=np.int64)
        all_times = np.array([pb_dict[s] for s in all_sids], dtype=np.int64)
        N = len(all_sids)
        ag = age_group_of(ck[2])
        eg = event_group_of(ck[4])
        gender = ck[0]
        sub_cells = by_g_ev_cells[(ck[0], ck[4])]

        g_k, yr_k, age_k, win_k, ev_k = ck
        rel_keys = set()
        max_w = 12 if window_mode == "ay" else 2
        for w_i in range(1, max_w + 1):
            rel_keys.add((g_k, yr_k, age_k, w_i, ev_k))
        if isinstance(age_k, int):
            for d_age in (-2, -1, 1, 2):
                if 8 <= age_k + d_age <= 18:
                    rel_keys.add((g_k, yr_k, age_k + d_age, win_k, ev_k))
        for dy in (-1, 1):
            rel_keys.add((g_k, yr_k + dy, age_k, win_k, ev_k))
        rel_cells = {k: sub_cells[k] for k in rel_keys if k in sub_cells}

        cell_sid_set = set(all_sids.tolist())
        shift_aux = filter_aux_no_leakage(sub_cells, cell_sid_set)
        med_sh, pair_sh, mad_m = _estimate_age_shifts(shift_aux)

        for n_own in n_owns:
            if N - n_own < 60:
                continue

            for rep in range(repeats):
                perm = rng.permutation(N)
                s_idx = perm[:n_own]
                t_idx = perm[n_own:]

                s_dict = {int(all_sids[i]): int(all_times[i]) for i in s_idx}
                t_sids = {int(all_sids[i]) for i in t_idx}
                t_times = all_times[t_idx]

                truth_thr = thresholds_from_weighted(
                    t_times.astype(np.float64), np.ones(len(t_times), dtype=np.float64)
                )
                truth_scores = score_athletes(t_times, truth_thr)
                mask_90 = truth_scores >= 90

                aux_full = filter_aux_no_leakage(rel_cells, t_sids)
                aux_thin = thin_aux_athletes(aux_full, keep_prob=(n_own / N), rng=rng)

                for scen_name, aux_data in (("seyreltilmis", aux_thin), ("tam", aux_full)):
                    preds = run_methods_on_sample(
                        ck, s_dict, aux_data, window_mode, med_sh, pair_sh, mad_m
                    )
                    for m_name in methods:
                        ak = (window_mode, scen_name, m_name, n_own, ag, eg, gender)
                        st = agg[ak]
                        st[0] += 1.0
                        p_thr = preds.get(m_name)
                        if p_thr is None:
                            st[1] += 1.0
                            continue

                        p_scores = score_athletes(t_times, p_thr)
                        diffs = np.abs(p_scores - truth_scores)
                        mae = float(np.mean(diffs))
                        gt5 = float(np.mean(diffs > 5))
                        st[2] += mae
                        st[3] += gt5
                        if np.any(mask_90):
                            st[4] += float(np.mean(diffs[mask_90]))
                            st[5] += 1.0

                        log_err50 = float(math.log(p_thr[49]) - math.log(truth_thr[49]))
                        log_err90 = float(math.log(p_thr[89]) - math.log(truth_thr[89]))
                        log_err95 = float(math.log(p_thr[94]) - math.log(truth_thr[94]))
                        st[6] += log_err50
                        st[7] += log_err90
                        st[8] += log_err95
                        st[9] += log_err90 ** 2

                        cm = cell_mae_sum[(scen_name, m_name, n_own, ck)]
                        cm[0] += mae
                        cm[1] += 1

        if (c_idx + 1) % 50 == 0:
            print(f"  [{window_mode}] {c_idx + 1}/{len(truth_keys)} truth hücresi tamamlandı", flush=True)

    summary_rows = []
    for (w_m, sc, m_n, n_o, ag, eg, gen), st in sorted(agg.items()):
        tot = int(st[0])
        fail = int(st[1])
        ok = tot - fail
        summary_rows.append({
            "window": w_m,
            "scenario": sc,
            "method": m_n,
            "n_own": n_o,
            "age_grp": ag,
            "ev_grp": eg,
            "gender": gen,
            "total": tot,
            "ok": ok,
            "failed": fail,
            "fail_rate": fail / tot if tot else 0.0,
            "mae": st[2] / ok if ok else np.nan,
            "gt5": st[3] / ok if ok else np.nan,
            "mae90": st[4] / st[5] if st[5] > 0 else np.nan,
            "bias50": st[6] / ok if ok else np.nan,
            "bias90": st[7] / ok if ok else np.nan,
            "bias95": st[8] / ok if ok else np.nan,
            "rmse90": math.sqrt(st[9] / ok) if ok else np.nan,
        })

    cell_mae_map = {k: [v[0] / v[1]] for k, v in cell_mae_sum.items() if v[1] > 0}
    return summary_rows, cell_mae_map


def bootstrap_paired_ci(
    cell_mae_map: Dict[Tuple[str, str, int, Tuple], List[float]],
    scen: str,
    m_a: str,
    m_b: str,
    n_own: int,
    seed: int = 42,
    n_boot: int = 1000,
) -> Tuple[float, float, float]:
    keys_a = {ck for (sc, m, n, ck) in cell_mae_map if sc == scen and m == m_a and n == n_own}
    keys_b = {ck for (sc, m, n, ck) in cell_mae_map if sc == scen and m == m_b and n == n_own}
    common = sorted(keys_a & keys_b)
    if not common:
        return np.nan, np.nan, np.nan
    diffs = np.array([
        float(np.mean(cell_mae_map[(scen, m_a, n_own, ck)])) -
        float(np.mean(cell_mae_map[(scen, m_b, n_own, ck)]))
        for ck in common
    ], dtype=np.float64)
    rng = np.random.default_rng(seed)
    means = []
    m = len(diffs)
    for _ in range(n_boot):
        idx = rng.integers(0, m, size=m)
        means.append(float(np.mean(diffs[idx])))
    return float(np.mean(diffs)), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def main() -> None:
    parser = argparse.ArgumentParser(description="Havuzlama Yöntemleri Deneyi")
    parser.add_argument("--db", default=_DEFAULT_DB, help="SQLite veritabanı yolu")
    parser.add_argument("--repeats", type=int, default=100, help="Tekrar sayısı R (varsayılan: 100)")
    parser.add_argument("--seed", type=int, default=42, help="Rastgelelik seed (varsayılan: 42)")
    parser.add_argument("--truth-only", action="store_true", help="Yalnızca truth hücre dağılımını göster")
    parser.add_argument("--out-csv", default=os.path.join(_REPO_ROOT, "scripts", "experiment_pooling_results.csv"))
    args = parser.parse_args()

    t0 = time.time()
    cleaned = load_cleaned_records(args.db)
    print(f"Temizlenmiş kayıt sayısı (tüm yıllar): {len(cleaned)} ({time.time()-t0:.1f}s)")

    lcm_ay = build_cell_maps(cleaned, "LCM", "ay")
    lcm_yy = build_cell_maps(cleaned, "LCM", "yariyil")
    scm_ay = build_cell_maps(cleaned, "SCM", "ay")
    scm_yy = build_cell_maps(cleaned, "SCM", "yariyil")

    truth_ay, truth_yy = report_truth_distribution(lcm_ay, lcm_yy, scm_ay, scm_yy)
    if args.truth_only:
        return

    if len(truth_ay) == 0 and len(truth_yy) == 0:
        print("HATA: Hiç truth hücresi bulunamadı, deney durduruluyor.")
        sys.exit(1)

    t1 = time.time()
    rec_ay, map_ay = run_experiment(lcm_ay, truth_ay, "ay", repeats=args.repeats, seed=args.seed)
    rec_yy, map_yy = run_experiment(lcm_yy, truth_yy, "yariyil", repeats=args.repeats, seed=args.seed)
    all_recs = rec_ay + rec_yy
    elapsed = time.time() - t1
    print(f"\nDeney tamamlandı: R={args.repeats}, süre={elapsed:.1f}s")

    # CSV çıktısı
    if all_recs:
        with open(args.out_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(all_recs[0].keys()))
            writer.writeheader()
            writer.writerows(all_recs)
        print(f"CSV kaydedildi: {args.out_csv}")

    # Özet tabloları yazdır (seyreltilmiş senaryo)
    def _wavg(rows, key):
        vals = [(r[key], r["ok"]) for r in rows if r["ok"] > 0 and not np.isnan(r[key])]
        if not vals:
            return float("nan")
        tot_w = sum(w for _, w in vals)
        return sum(v * w for v, w in vals) / tot_w

    print("\n=== ANA TABLO: PUAN MAE (SEYRELTİLMİŞ SENARYO) ===")
    methods = ("M0", "M1", "M2", "M3", "M3b", "M3c", "M4", "M5", "M6_15", "M6_30", "M6_60", "M7")
    for w_mode in ("ay", "yariyil"):
        print(f"\n-- Window: {w_mode} --")
        for m_name in methods:
            row_vals = []
            for n_o in (10, 15, 20, 30, 45, 60):
                sub = [r for r in all_recs if r["window"] == w_mode and r["scenario"] == "seyreltilmis" and r["method"] == m_name and r["n_own"] == n_o]
                v = _wavg(sub, "mae")
                row_vals.append(f"{v:5.2f}" if not np.isnan(v) else "  N/A")
            print(f"  {m_name:<6}: " + " | ".join(row_vals))

    print("\n=== YANLILIK VE RMSE (n_own=20, seyreltilmiş, ay) ===")
    for m_name in methods:
        sub = [r for r in rec_ay if r["scenario"] == "seyreltilmis" and r["method"] == m_name and r["n_own"] == 20 and r["ok"] > 0]
        if not sub:
            continue
        b50 = _wavg(sub, "bias50")
        b90 = _wavg(sub, "bias90")
        b95 = _wavg(sub, "bias95")
        rmse90 = math.sqrt(_wavg([{"rmse90": r["rmse90"] ** 2, "ok": r["ok"]} for r in sub], "rmse90"))
        mae90 = _wavg(sub, "mae90")
        gt5 = _wavg(sub, "gt5")
        fail_r = sum(r["failed"] for r in sub) / (sum(r["total"] for r in sub) or 1)
        print(f"  {m_name:<6}: bias50={b50:+.4f}, bias90={b90:+.4f}, bias95={b95:+.4f}, rmse90={rmse90:.4f}, mae90={mae90:.2f}, >5p=%{100*gt5:.1f}, fail=%{100*fail_r:.1f}")

    # Bootstrap CI örnekleri
    print("\n=== BOOTSTRAP %95 GA (n_own=20, seyreltilmiş, ay) ===")
    for m_a, m_b in (("M1", "M0"), ("M6_30", "M0"), ("M3", "M1")):
        mean_d, lo, hi = bootstrap_paired_ci(map_ay, "seyreltilmis", m_a, m_b, 20, seed=args.seed)
        print(f"  {m_a} - {m_b}: {mean_d:+.3f} [{lo:+.3f}, {hi:+.3f}]")

    # Yaş grubu kırılımı (n_own=20, seyreltilmiş, ay)
    print("\n=== YAŞ GRUBU KIRILIMI: PUAN MAE (n_own=20, seyreltilmiş, ay) ===")
    for ag in ("8-10", "11-14", "15-18"):
        vals = []
        for m_name in methods:
            sub = [r for r in rec_ay if r["scenario"] == "seyreltilmis" and r["method"] == m_name and r["n_own"] == 20 and r["age_grp"] == ag]
            v = _wavg(sub, "mae")
            vals.append(f"{m_name}:{v:.2f}" if not np.isnan(v) else f"{m_name}:N/A")
        print(f"  {ag:>5}: " + " | ".join(vals))

    # Ay vs Yarıyıl doluluk oranı
    tot_ay = len(lcm_ay)
    occ_ay_30 = sum(1 for v in lcm_ay.values() if len(v) >= 30)
    tot_yy = len(lcm_yy)
    occ_yy_30 = sum(1 for v in lcm_yy.values() if len(v) >= 30)
    print(f"\n=== AY vs YARIYIL HÜCRE DOLULUĞU (n>=30) ===")
    print(f"  ay: {occ_ay_30}/{tot_ay} (%{100*occ_ay_30/(tot_ay or 1):.1f}), yarıyıl: {occ_yy_30}/{tot_yy} (%{100*occ_yy_30/(tot_yy or 1):.1f})")

    # Madde 7: Otomatik karar kuralları
    print("\n=== MADDE 7: OTOMATİK KARAR KURALLARI ===")
    simplicity = {"M0": 0, "M1": 1, "M6_15": 2, "M6_30": 2, "M6_60": 2, "M3": 3, "M3b": 3, "M3c": 3, "M4": 4, "M7": 5, "M5": 6}
    for ag in ("8-10", "11-14", "15-18"):
        eligible = []
        m0_mae = _wavg([r for r in rec_ay if r["scenario"] == "seyreltilmis" and r["method"] == "M0" and r["n_own"] in (20, 30) and r["age_grp"] == ag], "mae")
        for m_name in methods:
            if m_name == "M2":
                continue
            sub20_30 = [r for r in rec_ay if r["scenario"] == "seyreltilmis" and r["method"] == m_name and r["n_own"] in (20, 30) and r["age_grp"] == ag and r["ok"] > 0]
            if not sub20_30:
                continue
            b50 = abs(_wavg(sub20_30, "bias50"))
            b90 = abs(_wavg(sub20_30, "bias90"))
            b95 = abs(_wavg(sub20_30, "bias95"))
            if b50 < 0.010 and b90 < 0.010 and b95 < 0.015:
                mae_20_30 = _wavg(sub20_30, "mae")
                eligible.append((mae_20_30, simplicity.get(m_name, 99), m_name))
        if not eligible:
            print(f"  {ag:>5}: Uygun yöntem bulunamadı (varsayılan M0/M1)")
            continue
        eligible.sort()
        best_mae, best_simp, best_m = eligible[0]
        if (m0_mae - best_mae) / (m0_mae or 1.0) < 0.15:
            chosen = "M1" if any(m == "M1" for _, _, m in eligible) else "M0"
        else:
            chosen = best_m
            if len(eligible) > 1 and (eligible[1][0] - best_mae) / (best_mae or 1.0) < 0.05:
                if eligible[1][1] < best_simp:
                    chosen = eligible[1][2]
        min_n_sel = None
        for n_o in (10, 15, 20, 30, 45, 60):
            sub_n = [r for r in rec_ay if r["scenario"] == "seyreltilmis" and r["method"] == chosen and r["n_own"] == n_o and r["age_grp"] == ag and r["ok"] > 0]
            if sub_n:
                mae_n = _wavg(sub_n, "mae")
                rmse90_n = math.sqrt(_wavg([{"rmse90": r["rmse90"] ** 2, "ok": r["ok"]} for r in sub_n], "rmse90"))
                if mae_n <= 3.0 and rmse90_n <= 0.015:
                    min_n_sel = n_o
                    break
        print(f"  {ag:>5}: Seçilen={chosen}, MIN_N={min_n_sel}, best_mae(20/30)={best_mae:.2f} (M0={m0_mae:.2f})")


if __name__ == "__main__":
    main()
