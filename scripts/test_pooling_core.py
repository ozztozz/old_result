# -*- coding: utf-8 -*-
import os
import sys

import numpy as np

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from pooling_core import (
    estimate_pair_age_shifts,
    merge_weighted_pb,
    resolve_cell_thresholds,
    weighted_quantiles,
)


def test_weighted_quantiles_unweighted_exact():
    rng = np.random.default_rng(42)
    qs = np.clip(1.0 - np.linspace(0.005, 0.995, 100), 0.005, 0.995)
    vals = rng.normal(3400.0, 200.0, size=50)
    assert np.allclose(
        weighted_quantiles(vals, np.ones(50), qs),
        np.quantile(vals, qs, method="weibull"),
        atol=1e-9,
    )


def test_merge_weighted_pb_prioritizes_own_pb():
    own_pb = {1: 3000, 2: 3100}
    nbr_pb = {1: 2000, 2: 2100, 3: 3200}  # sid 1 & 2 already in own_pb -> must be skipped
    vals, wts = merge_weighted_pb(own_pb, [(nbr_pb, 0.5, 0.0)])
    assert len(vals) == 3
    assert np.allclose(sorted(vals.tolist()), [3000.0, 3100.0, 3200.0])
    assert wts.sum() == 2.5


def test_estimate_pair_age_shifts_clamping():
    # Extreme shift (3x slower/faster) must be clamped to [-0.35, 0.35]
    by_sid_age = {("LCM", "M", "FREE_50", i): {12: 6000, 11: 2000} for i in range(1, 10)}
    shifts, counts = estimate_pair_age_shifts(by_sid_age, min_pairs=5, clamp_range=(-0.35, 0.35))
    assert counts[("LCM", "M", "FREE_50", 12, 11)] == 9
    assert shifts[("LCM", "M", "FREE_50", 12, 11)] == 0.35


def test_resolve_cell_thresholds_tiers_and_rules():
    own_60 = {i: 3000 + i * 10 for i in range(1, 61)}
    res_t1 = resolve_cell_thresholds(
        course="LCM", gender="M", age_b=12, ev_key="FREE_50",
        own_pb=own_60, neighbor_pbs={}, pair_shifts={}, pair_counts={},
    )
    assert res_t1 is not None
    assert res_t1[1]["method_used"] == "M0"
    assert res_t1[1]["confidence_flag"] == "high"

    # open -> tüm tablolarda boş (no_data)
    assert resolve_cell_thresholds(
        course="LCM", gender="M", age_b="open", ev_key="FREE_50",
        own_pb=own_60, neighbor_pbs={}, pair_shifts={}, pair_counts={},
    ) is None

    # n_own < 15 -> Tier 3 (None)
    assert resolve_cell_thresholds(
        course="LCM", gender="M", age_b=12, ev_key="FREE_50",
        own_pb={i: 3000 + i for i in range(14)}, neighbor_pbs={}, pair_shifts={}, pair_counts={},
    ) is None

    # 8-10 yaş n_own=25 (yeterli komşu çifti yoksa Kademe 3 None; komşularla M3b_pooled_tight)
    own_25 = {i: 4000 + i * 10 for i in range(1, 26)}
    nbr_10 = {i: 3800 + i * 10 for i in range(100, 130)}
    res_9 = resolve_cell_thresholds(
        course="LCM", gender="M", age_b=9, ev_key="FREE_50",
        own_pb=own_25, neighbor_pbs={10: nbr_10},
        pair_shifts={("LCM", "M", "FREE_50", 9, 10): 0.05},
        pair_counts={("LCM", "M", "FREE_50", 9, 10): 20},
    )
    assert res_9 is not None
    assert res_9[1]["method_used"] == "M3b_pooled_tight"
    assert res_9[1]["confidence_flag"] == "medium_low"

    # 15-18 yaş: |b90| >= 0.010 nedeniyle M3b devre dışı -> n_own < 60 ise Tier 3 (None)
    own_20 = {i: 2600 + i * 10 for i in range(1, 21)}
    nbr_17 = {i: 2700 + i * 10 for i in range(100, 140)}
    shifts = {("LCM", "M", "FREE_50", 18, 17): -0.02}
    counts = {("LCM", "M", "FREE_50", 18, 17): 20}
    assert resolve_cell_thresholds(
        course="LCM", gender="M", age_b=18, ev_key="FREE_50",
        own_pb=own_20, neighbor_pbs={17: nbr_17}, pair_shifts=shifts, pair_counts=counts,
    ) is None

    # SCM güven eşikleri: n_own >= 90 -> high; M3b n_eff >= 45 -> medium; altı -> low
    own_90 = {i: 2900 + i * 5 for i in range(1, 91)}
    res_scm_hi = resolve_cell_thresholds(
        course="SCM", gender="M", age_b=12, ev_key="FREE_50",
        own_pb=own_90, neighbor_pbs={}, pair_shifts={}, pair_counts={},
    )
    assert res_scm_hi is not None and res_scm_hi[1]["confidence_flag"] == "high"

    own_25_scm = {i: 2900 + i * 10 for i in range(1, 26)}
    nbr_13_scm = {i: 2800 + i * 10 for i in range(100, 150)}  # 50 * 0.5 = 25 -> n_eff = 50 >= 45
    res_scm_med = resolve_cell_thresholds(
        course="SCM", gender="M", age_b=12, ev_key="FREE_50",
        own_pb=own_25_scm, neighbor_pbs={13: nbr_13_scm},
        pair_shifts={("SCM", "M", "FREE_50", 12, 13): 0.03},
        pair_counts={("SCM", "M", "FREE_50", 12, 13): 10},
    )
    assert res_scm_med is not None and res_scm_med[1]["confidence_flag"] == "medium"

    own_35_scm = {i: 2900 + i * 10 for i in range(1, 36)}
    res_scm_low = resolve_cell_thresholds(
        course="SCM", gender="M", age_b=12, ev_key="FREE_50",
        own_pb=own_35_scm, neighbor_pbs={}, pair_shifts={}, pair_counts={},
    )
    assert res_scm_low is not None and res_scm_low[1]["confidence_flag"] == "low"
