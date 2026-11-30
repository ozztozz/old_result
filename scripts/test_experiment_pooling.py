# -*- coding: utf-8 -*-
import os
import sys

import numpy as np

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from experiment_pooling import filter_aux_no_leakage, weighted_quantiles


def test_weighted_quantiles_matches_numpy_weibull():
    rng = np.random.default_rng(42)
    qs = np.clip(1.0 - np.linspace(0.005, 0.995, 100), 0.005, 0.995)
    for n in (5, 15, 30, 120):
        vals = rng.normal(3400.0, 250.0, size=n)
        expected = np.quantile(vals, qs, method="weibull")
        actual = weighted_quantiles(vals, np.ones(n, dtype=np.float64), qs)
        assert np.allclose(actual, expected, atol=1e-9)


def test_leakage_control_excludes_truth_athletes():
    cells = {
        ("M", 2024, 12, 6, "FREE_50"): {1: 3000, 2: 3100, 3: 3200},
        ("M", 2024, 12, 5, "FREE_50"): {2: 3150, 4: 3300},
        ("M", 2025, 13, 6, "FREE_50"): {2: 2950, 5: 3050},
    }
    truth_ids = {2, 3}
    aux = filter_aux_no_leakage(cells, truth_ids)
    for pb in aux.values():
        assert 2 not in pb
        assert 3 not in pb
    assert aux[("M", 2024, 12, 6, "FREE_50")] == {1: 3000}
    assert aux[("M", 2024, 12, 5, "FREE_50")] == {4: 3300}
    assert aux[("M", 2025, 13, 6, "FREE_50")] == {5: 3050}
