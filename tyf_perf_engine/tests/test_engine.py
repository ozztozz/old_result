# -*- coding: utf-8 -*-
"""tyf_perf_engine birim ve doğrulama testleri."""

import numpy as np
import pandas as pd

from tyf_perf_engine.api_bridge import (
    get_athlete_development,
    get_club_development,
    get_model_audit,
    get_top_athletes,
    get_top_clubs,
)
from tyf_perf_engine.club_scoring import compute_athlete_weights, score_clubs
from tyf_perf_engine.data_loader import normalize_gender
from tyf_perf_engine.empirical_bayes import EBPrior, eb_shrink, fit_eb_prior
from tyf_perf_engine.performance_normalizer import PerformanceNormalizer


def test_normalize_gender_turkish():
    assert normalize_gender("Erkekler") == "M"
    assert normalize_gender("Kızlar") == "F"
    assert normalize_gender("Kadın") == "F"
    assert normalize_gender("ERKEK") == "M"
    assert normalize_gender("") is None
    assert normalize_gender(None) is None


def test_eb_shrink_bounds_and_monotonicity():
    est = np.array([1.0, 1.0, -1.0])
    se_sq = np.array([0.01, 0.50, 0.25])
    prior = EBPrior(mu_pop=0.0, tau_sq=0.25)
    post_m, post_sd, rel, ci_l, ci_h = eb_shrink(est, se_sq, prior)
    # Yüksek SE'li gözlem daha fazla 0'a çekilmeli
    assert post_m[0] > post_m[1] > 0.0
    assert rel[0] > rel[1]
    assert np.all(ci_l < post_m) and np.all(post_m < ci_h)


def test_athlete_weights_capped():
    n = np.array([1, 2, 5, 20, 100])
    for mode in ("log", "sqrt", "winsorized", "marginal_cap"):
        w = compute_athlete_weights(n, mode=mode, cap=2.5)
        assert np.all(w <= 2.5 + 1e-9)
        assert np.all(w > 0.0)
        if mode != "log":
            assert np.all(w >= 1.0 - 1e-9)
        assert np.all(np.diff(w) >= -1e-9)


def test_normalizer_continuous_across_age_transition():
    rng = np.random.default_rng(42)
    n = 400
    ages = rng.uniform(9.0, 16.0, size=n)
    # Yaş arttıkça log_perf artar (daha hızlı)
    log_perf = -3.5 + 0.06 * (ages - 12.0) + rng.normal(0, 0.08, size=n)
    df = pd.DataFrame({
        "course": ["LCM"] * n,
        "gender": ["M"] * n,
        "ev_key": ["FREE_50"] * n,
        "year": [2024] * n,
        "sporcu_id": np.arange(n),
        "log_perf": log_perf,
        "age_exact": ages,
    })
    norm = PerformanceNormalizer(min_cell_obs=30).fit(df)
    probe = pd.DataFrame({
        "course": ["LCM", "LCM"],
        "gender": ["M", "M"],
        "ev_key": ["FREE_50", "FREE_50"],
        "age_exact": [11.96, 12.04],
        "log_perf": [-3.50, -3.50],
    })
    out = norm.transform(probe)
    # 11.96 -> 12.04 geçişinde z_perf farkı çok küçük ve pürüzsüz olmalı (basamak sıçraması yok)
    assert abs(out["z_perf"].iloc[0] - out["z_perf"].iloc[1]) < 0.15


def test_api_bridge_reads_generated_outputs():
    audit = get_model_audit()
    assert audit.get("athletes_scored", 0) > 0
    top = get_top_clubs(limit=5)
    assert len(top) == 5
    assert all(c["rank_eligible"] for c in top)
    first = get_club_development(top[0]["club_id"])
    assert first is not None and first["ci_low"] <= first["eb_dev_score"] <= first["ci_high"]


def test_audit_results_zero_leakage():
    import json
    from pathlib import Path
    audit_path = Path(__file__).resolve().parents[1] / "reports" / "audit_stage_3_7" / "audit_results.json"
    if audit_path.is_file():
        data = json.loads(audit_path.read_text(encoding="utf-8"))
        assert data["leakage_checks"]["overlap_train_vs_2026_events"] == 0
        assert data["leakage_checks"]["norm_train_max_date"] <= "2024-12-31"
        assert data["leakage_checks"]["z_t1_max_date"] <= "2025-12-31"
        assert data["leakage_checks"]["z_future_min_date"] >= "2026-01-01"


def test_stage8_athlete_and_club_api_contracts():
    audit = get_model_audit()
    assert audit.get("athletes_rank_eligible", 0) > 0
    assert "cal1_params" in audit
    top_ath = get_top_athletes(limit=5)
    assert len(top_ath) == 5
    a0 = get_athlete_development(top_ath[0]["athlete_id"])
    assert a0 is not None
    # Gelişim puanı, Cal1 tahmini ve güvenilirlik ayrı bloklar olmalı
    assert "development" in a0 and "prediction_cal1" in a0 and "reliability" in a0
    rel = a0["reliability"]
    assert rel["ci_low"] <= a0["development"]["dev_score"] <= rel["ci_high"]
    assert 0.0 <= rel["reliability_score"] <= 1.0
    assert rel["rank_eligible"] is True
    top_clubs = get_top_clubs(limit=5)
    assert len(top_clubs) == 5
    assert all(c["rank_eligible"] and c["athlete_count"] >= 5 and c["event_count"] >= 3 for c in top_clubs)
