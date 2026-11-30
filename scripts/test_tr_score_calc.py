# -*- coding: utf-8 -*-
import os
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO_ROOT, "yuzme_projesi"))

from sonuclar.tr_score_calc import compute_tr_points, compute_tr_points_detail


def test_year_based_lookup_and_contract():
    d23 = compute_tr_points_detail(
        gender="M", age=12, stroke="FREE", distance=50, time_cs=3450, month=3, course="LC", year=2023
    )
    assert d23["status"] == "ok"
    assert isinstance(d23["points"], int) and 1 <= d23["points"] <= 100
    assert d23["method_used"] == "M0"
    assert d23["n_own"] is not None and d23["n_effective"] is not None
    assert d23["confidence_flag"] == "high"
    assert d23["partial_year"] is False
    assert d23["low_confidence"] is False
    assert d23["pooled_years_label"] == "yıllar birleşik referans"
    assert compute_tr_points(
        gender="M", age=12, stroke="FREE", distance=50, time_cs=3450, month=3, course="LC", year=2023
    ) == d23["points"]


def test_2026_partial_year_and_15_18_low_confidence():
    d26 = compute_tr_points_detail(
        gender="M", age=16, stroke="FREE", distance=50, time_cs=2800, month=3, course="LC", year=2026
    )
    assert d26["status"] == "ok"
    assert d26["partial_year"] is True
    assert d26["confidence_flag"] == "low"
    assert d26["low_confidence"] is True


def test_pre_2018_returns_none():
    d17 = compute_tr_points_detail(
        gender="M", age=12, stroke="FREE", distance=50, time_cs=3450, month=3, course="LC", year=2017
    )
    assert d17["points"] is None
    assert d17["status"] == "veri_yok"


def test_open_returns_none():
    d_open = compute_tr_points_detail(
        gender="M", age=22, stroke="FREE", distance=50, time_cs=2400, month=3, course="LC", year=2024
    )
    assert d_open["points"] is None
    assert d_open["status"] == "veri_yok"
    assert d_open["pooled_years_points"] is None


def test_empty_cell_returns_none():
    d_empty = compute_tr_points_detail(
        gender="M", age=18, stroke="FREE", distance=1500, time_cs=95000, month=3, course="SC", year=2024
    )
    assert d_empty["points"] is None
    assert d_empty["status"] == "veri_yok"


def test_age_8_10_note():
    d9 = compute_tr_points_detail(
        gender="M", age=9, stroke="FREE", distance=50, time_cs=4500, month=3, course="LC", year=2024
    )
    assert d9["status"] == "ok"
    assert d9["note"] is not None


def test_causal_six_month_transition_spreads_step():
    # Aynı dereceyle H1'in başından (Ocak) sonuna (Haziran) doğru güncel H1 eşiğine yaklaşır;
    # Haziran (m=6) ve Aralık (m=12) tam güncel dönem eşiğine eşittir.
    jan = compute_tr_points_detail(
        gender="M", age=11, stroke="FREE", distance=50, time_cs=3897, month=1, course="LC", year=2023
    )
    apr = compute_tr_points_detail(
        gender="M", age=11, stroke="FREE", distance=50, time_cs=3897, month=4, course="LC", year=2023
    )
    jun = compute_tr_points_detail(
        gender="M", age=11, stroke="FREE", distance=50, time_cs=3897, month=6, course="LC", year=2023
    )
    assert jan["points"] > apr["points"] > jun["points"] == 36
    assert apr["points"] == 50  # 2022H2 (0.33) + 2023H1 (0.67)

    # 2026 partial_year veya low_confidence hücrelerde yayma uygulanmaz
    d26_m1 = compute_tr_points_detail(
        gender="M", age=14, stroke="FREE", distance=50, time_cs=2933, month=3, course="LC", year=2026
    )
    d26_m6 = compute_tr_points_detail(
        gender="M", age=14, stroke="FREE", distance=50, time_cs=2933, month=6, course="LC", year=2026
    )
    assert d26_m1["points"] == d26_m6["points"]
