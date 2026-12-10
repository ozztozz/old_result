# -*- coding: utf-8 -*-
"""
backtesting.py
==============
Gelecek veri sızıntısı (data leakage) olmadan zamana dayalı geriye dönük test
ve Bölüm 8'deki 10 kritik senaryo doğrulaması.
"""

from __future__ import annotations

from typing import Dict

import numpy as np
import pandas as pd

from .athlete_scoring import score_athletes_summary
from .club_scoring import score_clubs
from .development_models import ModelA, ModelB, ModelC, build_longitudinal_pairs
from .performance_normalizer import PerformanceNormalizer


def run_temporal_backtest(
    df: pd.DataFrame,
    norm_end: str = "2024-12-31",
    eval_t0_start: str = "2024-01-01",
    eval_t0_end: str = "2024-12-31",
    eval_t1_start: str = "2025-01-01",
    eval_t1_end: str = "2025-12-31",
    future_start: str = "2026-01-01",
    future_end: str = "2026-12-31",
) -> Dict[str, object]:
    """
    3 dönemli zamana dayalı backtest:
      1) Geçmiş (<= norm_end): Performans normları + Model A/B parametreleri eğitilir.
      2) Değerlendirme (eval_t0 -> eval_t1): Sporcu ve kulüp gelişim puanları üretilir.
      3) Gelecek (future_start -> future_end): Gerçekleşen performansla karşılaştırılır.
    """
    train_norm_df = df[df["event_date"] <= norm_end].copy()
    normalizer = PerformanceNormalizer(min_cell_obs=30).fit(train_norm_df)

    # Sızıntısız dönüşüm: tüm veri geçmiş normlarla dönüştürülür
    z_all = normalizer.transform(df)
    z_up_to_t1 = z_all[z_all["event_date"] <= eval_t1_end].copy()
    z_future = z_all[(z_all["event_date"] >= future_start) & (z_all["event_date"] <= future_end)].copy()

    # Model A & B eğitimi (yalnızca <= norm_end çiftleri üzerinde: 2023 -> 2024)
    train_pairs = build_longitudinal_pairs(
        z_all[z_all["event_date"] <= norm_end],
        t0_start="2023-01-01",
        t0_end="2023-12-31",
        t1_start="2024-01-01",
        t1_end="2024-12-31",
    )
    model_a = ModelA().fit(train_pairs)
    train_scored_pairs = model_a.score_pairs(train_pairs)
    train_ath_a = model_a.aggregate_athletes(train_scored_pairs)
    model_b = ModelB().fit(train_ath_a, within_var=model_a.within_var_)

    # Değerlendirme dönemi çiftleri (2024 -> 2025)
    eval_pairs = build_longitudinal_pairs(
        z_up_to_t1,
        t0_start=eval_t0_start,
        t0_end=eval_t0_end,
        t1_start=eval_t1_start,
        t1_end=eval_t1_end,
    )
    eval_scored_pairs = model_a.score_pairs(eval_pairs)
    eval_ath_ab = model_b.transform(model_a.aggregate_athletes(eval_scored_pairs))

    # Model C: değerlendirme dönemi boyuna gözlemleri (2024-01-01 .. 2025-12-31)
    z_eval_window = z_up_to_t1[z_up_to_t1["event_date"] >= eval_t0_start].copy()
    model_c = ModelC(n_iter=18)
    ath_c_df, club_c_df = model_c.fit_transform(z_eval_window)

    # Sporcu özeti (t1 penceresi meta verisiyle)
    z_t1 = z_up_to_t1[(z_up_to_t1["event_date"] >= eval_t1_start) & (z_up_to_t1["event_date"] <= eval_t1_end)]
    ath_summary = score_athletes_summary(eval_ath_ab, ath_c_df, z_t1)

    # Kulüp puanlaması (tüm ağırlık modları karşılaştırması için varsayılan marginal_cap)
    clubs_b = score_clubs(ath_summary, z_t1, club_c_df=club_c_df, score_col="score_b", se_col="se_b", weight_mode="marginal_cap")
    clubs_c = score_clubs(ath_summary, z_t1, club_c_df=club_c_df, score_col="score_c", se_col="se_c", weight_mode="marginal_cap")

    # Gelecek dönem (2026) gerçekleşen gelişimle eşleştirme
    t1_best = z_t1.groupby(["sporcu_id", "course", "ev_key"], as_index=False)["z_perf"].max()
    fut_best = z_future.groupby(["sporcu_id", "course", "ev_key"], as_index=False)["z_perf"].max()
    fut_pairs = t1_best.merge(fut_best, on=["sporcu_id", "course", "ev_key"], suffixes=("_t1", "_fut"))
    fut_pairs["fut_delta_z"] = fut_pairs["z_perf_fut"] - fut_pairs["z_perf_t1"]
    fut_ath = fut_pairs.groupby("sporcu_id", as_index=False).agg(
        fut_z=("z_perf_fut", "mean"),
        t1_z=("z_perf_t1", "mean"),
        fut_delta_z=("fut_delta_z", "mean"),
    )
    ath_eval = ath_summary.merge(fut_ath, on="sporcu_id", how="left")

    return {
        "normalizer": normalizer,
        "model_a": model_a,
        "model_b": model_b,
        "model_c": model_c,
        "eval_pairs": eval_scored_pairs,
        "ath_eval": ath_eval,
        "clubs_b": clubs_b,
        "clubs_c": clubs_c,
        "z_all": z_all,
        "z_t1": z_t1,
        "z_future": z_future,
    }
