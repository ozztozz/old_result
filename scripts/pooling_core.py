# -*- coding: utf-8 -*-
"""
Ortak İstatistiksel Havuzlama Çekirdeği (scripts/pooling_core.py).

`build_tr_points_0_100.py` ve `experiment_pooling.py` tarafından paylaşılır:
  - Ağırlıklı Weibull kuantil hesabı ve monotonluk zorlaması
  - Sporcu-çifti log-süre yaş kaydırması (M3b) ve bias clamping
  - Gerçek PB öncelikli birleştirme (merge_weighted_pb)
  - Kademeli Karar Ağacı (Tier 1 / 2 / 3) ve güven etiketi
"""

import math
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

import numpy as np

_QS_1_100 = np.clip(1.0 - np.linspace(0.005, 0.995, 100), 0.005, 0.995)


def weighted_quantiles(
    values: np.ndarray,
    weights: np.ndarray,
    qs: np.ndarray,
) -> np.ndarray:
    """
    Ağırlıklı kuantil hesaplar (sıralı değerler, kümülatif ağırlık, doğrusal interpolasyon).
    Ağırlıksız (tüm ağırlıklar=1) durumda np.quantile(values, qs, method='weibull') ile birebir eşleşir.
    """
    order = np.argsort(values, kind="mergesort")
    v = np.asarray(values, dtype=np.float64)[order]
    w = np.asarray(weights, dtype=np.float64)[order]
    total_w = float(w.sum())
    if total_w <= 0.0 or len(v) == 0:
        return np.full(len(qs), np.nan, dtype=np.float64)
    p = np.cumsum(w) / (total_w + 1.0)
    return np.interp(qs, p, v)


def thresholds_array_from_weighted(values: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """1..100 puan eşiklerini (cs, int) monoton azalan numpy dizisi olarak döner."""
    vals = weighted_quantiles(values, weights, _QS_1_100)
    vals = np.minimum.accumulate(vals)
    rounded = np.rint(vals).astype(np.int64)
    return np.minimum.accumulate(rounded)


def thresholds_dict_from_weighted(values: np.ndarray, weights: np.ndarray) -> Dict[str, int]:
    """1..100 puan eşiklerini JSON uyumlu dict {'1': cs, ..., '100': cs} olarak döner."""
    arr = thresholds_array_from_weighted(values, weights)
    return {str(pkt): int(arr[pkt - 1]) for pkt in range(1, 101)}


def estimate_pair_age_shifts(
    by_sid_age: Dict[Tuple[str, str, str, int], Dict[int, int]],
    min_pairs: int = 5,
    clamp_range: Tuple[float, float] = (-0.35, 0.35),
) -> Tuple[Dict[Tuple[str, str, str, int, int], float], Dict[Tuple[str, str, str, int, int], int]]:
    """
    Aynı sporcunun ardışık yaşlardaki log(süre) farklarından M3b kaydırmasını tahmin eder.
    by_sid_age: (course, gender, ev_key, sid) -> {age: best_time_cs}
    Dönüş: (pair_shifts, pair_counts) -> anahtar: (course, gender, ev_key, target_age, neighbor_age)
    """
    diffs: Dict[Tuple[str, str, str, int, int], List[float]] = defaultdict(list)
    for (course, gender, ev_key, _sid), age_map in by_sid_age.items():
        for a_tgt in range(8, 19):
            if a_tgt not in age_map:
                continue
            for delta in (-1, 1):
                a_nbr = a_tgt + delta
                if 8 <= a_nbr <= 18 and a_nbr in age_map:
                    d_log = math.log(age_map[a_tgt]) - math.log(age_map[a_nbr])
                    diffs[(course, gender, ev_key, a_tgt, a_nbr)].append(d_log)

    lo_c, hi_c = clamp_range
    shifts: Dict[Tuple[str, str, str, int, int], float] = {}
    counts: Dict[Tuple[str, str, str, int, int], int] = {}
    for key, vals in diffs.items():
        counts[key] = len(vals)
        if len(vals) >= min_pairs:
            med = float(np.median(vals))
            shifts[key] = max(lo_c, min(hi_c, med))
    return shifts, counts


def merge_weighted_pb(
    own_pb: Dict[int, int],
    neighbor_sources: List[Tuple[Dict[int, int], float, float]],
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Gerçek PB öncelikli birleştirme:
      - own_pb içindeki sporcular kendi gerçek süreleriyle (w=1.0) alınır.
      - neighbor_sources = [(nbr_dict, nbr_weight, log_shift), ...]:
        Sporcu own_pb içinde zaten varsa komşu yaştan dönüştürülmüş süre ALINMAZ;
        yalnızca own_pb'de olmayan sporcular dahil edilir (birden çok komşuda varsa en iyi süre alınır).
    """
    own_sids = set(own_pb.keys())
    nbr_best: Dict[int, Tuple[float, float]] = {}

    for nbr_dict, w, shift in neighbor_sources:
        for sid, t_cs in nbr_dict.items():
            if sid in own_sids:
                continue
            t_adj = float(t_cs) if shift == 0.0 else math.exp(math.log(t_cs) + shift)
            prev = nbr_best.get(sid)
            if prev is None or t_adj < prev[0]:
                nbr_best[sid] = (t_adj, w)
            elif t_adj == prev[0] and w > prev[1]:
                nbr_best[sid] = (t_adj, w)

    total_n = len(own_pb) + len(nbr_best)
    if total_n == 0:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)

    vals = np.empty(total_n, dtype=np.float64)
    wts = np.empty(total_n, dtype=np.float64)
    idx = 0
    for t_cs in own_pb.values():
        vals[idx] = float(t_cs)
        wts[idx] = 1.0
        idx += 1
    for t_adj, w in nbr_best.values():
        vals[idx] = t_adj
        wts[idx] = w
        idx += 1
    return vals, wts


def _confidence_flag(course: str, method_used: str, age: int, n_own: int, n_eff: float) -> str:
    if course == "SCM":
        if n_own >= 90:
            return "high"
        if method_used != "M0" and n_eff >= 45.0:
            return "medium"
        return "low"
    # LCM
    if n_own >= 60:
        return "high"
    if method_used == "M3b_pooled":
        return "medium"
    return "medium_low"


def resolve_cell_thresholds(
    *,
    course: str,
    gender: str,
    age_b: object,
    ev_key: str,
    own_pb: Dict[int, int],
    neighbor_pbs: Dict[int, Dict[int, int]],
    pair_shifts: Dict[Tuple[str, str, str, int, int], float],
    pair_counts: Dict[Tuple[str, str, str, int, int], int],
) -> Optional[Tuple[Dict[str, int], dict]]:
    """
    Kademeli Karar Ağacı (Tier 1 / 2 / 3):
      - Kademe 3: open veya n_own < 15 -> None (veri yok / uluslararası fallback)
      - Kademe 1: n_own >= 60 -> M0
      - Kademe 2 (15 <= n_own < 60):
          * 8-10 yaş: n_own >= 25 -> M0; 15 <= n_own < 25 -> sıkı M3b (w=0.35, min_pairs=15)
          * 11-14 yaş: M3b (w=0.50, min_pairs=5)
          * 15-18 yaş: M3b (w=0.50; 18 yaş tek komşuda w=0.35), n_eff < 30 -> Kademe 3
          * 8 yaş (tek komşu): w=0.35
    """
    if age_b == "open":
        return None
    age = int(age_b)
    n_own = len(own_pb)
    if n_own < 15:
        return None

    # Kademe 1: n_own >= 60 -> M0 (8-10 yaşta Alt Kural A kaldırıldı; 15..59 arası M3b_tight)
    if n_own >= 60:
        vals, wts = merge_weighted_pb(own_pb, [])
        n_eff = float(wts.sum())
        thr = thresholds_dict_from_weighted(vals, wts)
        meta = {
            "method_used": "M0",
            "n_own": n_own,
            "n_effective": round(n_eff, 1),
            "confidence_flag": _confidence_flag(course, "M0", age, n_own, n_eff),
        }
        return thr, meta

    # 15-18 yaş: bağımsız doğrulamada |b90|=0.0102 >= 0.010 nedeniyle M3b uygun değil -> M0 + Kademe 3 boş
    if age >= 15:
        return None

    # Kademe 2: M3b düzeltmeli komşu yaş havuzlaması
    is_tight = (age <= 10) or (age in (8, 18))
    nbr_weight = 0.35 if is_tight else 0.50
    min_pairs_req = 15 if age <= 10 else 5

    nbr_sources: List[Tuple[Dict[int, int], float, float]] = []
    for delta in (-1, 1):
        na = age + delta
        if not (8 <= na <= 18):
            continue
        nbr_dict = neighbor_pbs.get(na)
        if not nbr_dict:
            continue
        key = (course, gender, ev_key, age, na)
        if pair_counts.get(key, 0) < min_pairs_req or key not in pair_shifts:
            continue
        nbr_sources.append((nbr_dict, nbr_weight, pair_shifts[key]))

    vals, wts = merge_weighted_pb(own_pb, nbr_sources)
    n_eff = float(wts.sum())

    min_eff_req = 30.0 if age >= 15 else 25.0
    if n_eff < min_eff_req:
        return None

    method_used = "M3b_pooled_tight" if is_tight else "M3b_pooled"
    thr = thresholds_dict_from_weighted(vals, wts)
    meta = {
        "method_used": method_used,
        "n_own": n_own,
        "n_effective": round(n_eff, 1),
        "confidence_flag": _confidence_flag(course, method_used, age, n_own, n_eff),
    }
    return thr, meta
