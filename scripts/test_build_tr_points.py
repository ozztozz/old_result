# -*- coding: utf-8 -*-
import math
import os
import sys

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from build_tr_points_0_100 import (
    _check_distance_signature,
    _compute_percentiles,
    _find_excluded_events,
    _is_course_event_allowed,
    _is_valid_age,
    _normalize_course,
    _outlier_bounds,
    _should_apply_slow_outlier,
)


def test_normalize_course():
    assert _normalize_course("50m") == "LCM"
    assert _normalize_course("50 m") == "LCM"
    assert _normalize_course("LCM") == "LCM"
    assert _normalize_course("Uzun Kulvar") == "LCM"

    assert _normalize_course("25m") == "SCM"
    assert _normalize_course("25 m") == "SCM"
    assert _normalize_course("scm") == "SCM"
    assert _normalize_course("Kısa Kulvar") == "SCM"

    assert _normalize_course("25m/50m") is None
    assert _normalize_course("") is None
    assert _normalize_course(None) is None


def test_outlier_bounds_fast_and_slow():
    assert _outlier_bounds([3000] * 19, k=5.0) == (None, None)

    normal = [3400 + (i % 10) * 20 for i in range(30)]
    lo, hi = _outlier_bounds(normal + [500, 15000], k=5.0)
    assert lo is not None and hi is not None
    assert 500 < lo < 3400
    assert 3600 < hi < 15000

    assert _outlier_bounds([3000] * 25, k=5.0) == (None, None)


def test_compute_percentiles_monotonic():
    times = [2700 + i * 25 for i in range(200)]
    res = _compute_percentiles(times)
    assert len(res) == 100
    assert res["1"] >= res["50"] >= res["100"]
    for p in range(2, 101):
        assert res[str(p)] <= res[str(p - 1)]


def test_medley_100_exclusion():
    assert _is_course_event_allowed("LCM", "MEDLEY_100") is False
    assert _is_course_event_allowed("SCM", "MEDLEY_100") is True
    assert _is_course_event_allowed("LCM", "FREE_100") is True


def test_distance_signature():
    refs = {"FREE_50": math.log(3400), "FREE_100": math.log(7500)}
    # FREE_50 grubunun medyanı FREE_100 referansına 0.15 log içinde yakınsa -> imza hatası
    assert _check_distance_signature(math.log(7400), 0.78, "FREE_50", refs) is True
    # 50m için d = -0.75 ± 0.15 (25m şüphesi) -> imza hatası
    assert _check_distance_signature(math.log(1600), -0.75, "FREE_50", refs) is True
    # Normal 50m grubu
    assert _check_distance_signature(math.log(3450), 0.01, "FREE_50", refs) is False


def test_age_limit_19_30():
    assert _is_valid_age(7) is False
    assert _is_valid_age(8) is True
    assert _is_valid_age(19) is True
    assert _is_valid_age(30) is True
    assert _is_valid_age(31) is False


def test_event_level_exclusion():
    ev_tot = {6: 100, 10: 100, 20: 100}
    ev_exc = {6: 45, 10: 30, 20: 5}
    excluded = _find_excluded_events(ev_tot, ev_exc, threshold=0.30)
    assert 6 in excluded
    assert 10 not in excluded  # tam %30 (> %30 değil)
    assert 20 not in excluded


def test_slow_outlier_exemption_under_10():
    assert _should_apply_slow_outlier(8) is False
    assert _should_apply_slow_outlier(9) is False
    assert _should_apply_slow_outlier(10) is False
    assert _should_apply_slow_outlier(11) is True
    assert _should_apply_slow_outlier(18) is True
    assert _should_apply_slow_outlier("open") is True
