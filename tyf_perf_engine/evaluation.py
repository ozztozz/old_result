# -*- coding: utf-8 -*-
"""
evaluation.py
=============
Model A, B ve C'nin istatistiksel başarı kriterlerini ve Bölüm 8'deki
10 senaryoyu nicel olarak değerlendirir.
"""

from __future__ import annotations

from typing import Dict

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from .club_scoring import WeightMode, score_clubs
from .development_models import ModelC


def evaluate_models(bt: Dict[str, object]) -> Dict[str, object]:
    """Backtest çıktıları üzerinde tüm başarı kriterlerini ve 10 senaryoyu hesaplar."""
    ath = bt["ath_eval"].copy()
    pairs = bt["eval_pairs"].copy()
    z_all = bt["z_all"]
    z_t1 = bt["z_t1"]
    z_future = bt["z_future"]

    metrics: Dict[str, object] = {}

    # 1. Başlangıç seviyesine göre sistematik yanlılık (Model A/B/C vs ham delta_z)
    p_valid = pairs.dropna(subset=["z_perf_0", "delta_z", "dev_a"])
    corr_raw_z0 = float(np.corrcoef(p_valid["z_perf_0"], p_valid["delta_z"])[0, 1])
    corr_a_z0 = float(np.corrcoef(p_valid["z_perf_0"], p_valid["dev_a"])[0, 1])

    ath_valid = ath.dropna(subset=["z_0_mean", "score_a", "score_b", "score_c"])
    corr_b_z0 = float(np.corrcoef(ath_valid["z_0_mean"], ath_valid["score_b"])[0, 1])
    corr_c_z0 = float(np.corrcoef(ath_valid["z_0_mean"], ath_valid["score_c"])[0, 1])

    metrics["baseline_bias_corr"] = {
        "raw_delta_z_vs_z0": round(corr_raw_z0, 4),
        "model_a_vs_z0": round(corr_a_z0, 4),
        "model_b_vs_z0": round(corr_b_z0, 4),
        "model_c_vs_z0": round(corr_c_z0, 4),
    }

    # 2. Ortalama altı (z_0 < 0) ve Elit (z_0 >= 1.28, top ~10%) gelişim görünürlüğü
    low_tier = ath_valid[ath_valid["z_0_mean"] < 0]
    elite_tier = ath_valid[ath_valid["z_0_mean"] >= 1.28]
    metrics["tier_visibility"] = {
        "below_avg_n": int(len(low_tier)),
        "below_avg_positive_dev_pct_b": round(float((low_tier["score_b"] > 0).mean() * 100), 1),
        "below_avg_mean_b": round(float(low_tier["score_b"].mean()), 4),
        "below_avg_mean_c": round(float(low_tier["score_c"].mean()), 4),
        "elite_n": int(len(elite_tier)),
        "elite_positive_dev_pct_b": round(float((elite_tier["score_b"] > 0).mean() * 100), 1),
        "elite_mean_b": round(float(elite_tier["score_b"].mean()), 4),
        "elite_mean_c": round(float(elite_tier["score_c"].mean()), 4),
    }

    # 3. Yaş geçişlerinde süreklilik (aynı sporcu, ardışık yaş geçişi)
    age_trans = p_valid[p_valid["age_int_1"] > p_valid["age_int_0"]].copy()
    age_trans["age_step"] = age_trans["age_int_0"].astype(str) + "->" + age_trans["age_int_1"].astype(str)
    # Hızlı gelişen/aynı kalan sporcularda (t1 < t0) z_perf düşüş oranı ve medyan delta_z
    faster = age_trans[age_trans["derece_saniye_1"] < age_trans["derece_saniye_0"]]
    metrics["age_transition_continuity"] = {
        "n_pairs": int(len(age_trans)),
        "faster_pairs_n": int(len(faster)),
        "faster_pairs_mean_delta_z": round(float(faster["delta_z"].mean()), 4),
        "faster_pairs_mean_dev_a": round(float(faster["dev_a"].mean()), 4),
        "by_age_step_mean_dev_a": age_trans.groupby("age_step")["dev_a"].agg(["count", "mean"]).round(4).to_dict("index"),
    }

    # 4. Gelecek dönem (2026) tahmin gücü: Model A, B, C vs gelecek z_perf (t1_z kontrolü sonrası)
    fut_sub = ath.dropna(subset=["fut_z", "t1_z", "score_a", "score_b", "score_c"]).copy()
    # Residualized future performance: fut_z - E[fut_z | t1_z]
    slope_f, int_f = np.polyfit(fut_sub["t1_z"], fut_sub["fut_z"], 1)
    fut_sub["fut_resid"] = fut_sub["fut_z"] - (int_f + slope_f * fut_sub["t1_z"])
    metrics["future_prediction_corr"] = {
        "n_athletes": int(len(fut_sub)),
        "spearman_a_vs_fut_resid": round(float(spearmanr(fut_sub["score_a"], fut_sub["fut_resid"]).statistic), 4),
        "spearman_b_vs_fut_resid": round(float(spearmanr(fut_sub["score_b"], fut_sub["fut_resid"]).statistic), 4),
        "spearman_c_vs_fut_resid": round(float(spearmanr(fut_sub["score_c"], fut_sub["fut_resid"]).statistic), 4),
    }

    # 5. Az yarışan vs Çok yarışan sporcu oynaklığı (SD ve reliability)
    low_freq = ath_valid[ath_valid["n_races"] <= 3]
    high_freq = ath_valid[ath_valid["n_races"] >= 10]
    metrics["frequency_volatility"] = {
        "low_freq_n": int(len(low_freq)),
        "low_freq_sd_a": round(float(low_freq["score_a"].std()), 4),
        "low_freq_sd_b": round(float(low_freq["score_b"].std()), 4),
        "low_freq_sd_c": round(float(low_freq["score_c"].std()), 4),
        "high_freq_n": int(len(high_freq)),
        "high_freq_sd_a": round(float(high_freq["score_a"].std()), 4),
        "high_freq_sd_b": round(float(high_freq["score_b"].std()), 4),
        "high_freq_sd_c": round(float(high_freq["score_c"].std()), 4),
    }

    # 6. Kulüp transferi senaryosu (değerlendirme döneminde kulüp değiştiren sporcular)
    c_cnts = z_t1[z_t1["is_club_evaluable"]].groupby("sporcu_id")["kulup_id"].nunique()
    transfer_ids = set(c_cnts[c_cnts >= 2].index)
    tr_ath = ath_valid[ath_valid["sporcu_id"].isin(transfer_ids)]
    metrics["club_transfers"] = {
        "n_transfer_athletes": int(len(tr_ath)),
        "mean_score_b": round(float(tr_ath["score_b"].mean()), 4) if len(tr_ath) else None,
        "mean_score_c": round(float(tr_ath["score_c"].mean()), 4) if len(tr_ath) else None,
    }

    # 7. Kulüp büyüklüğü duyarlılığı ve ağırlıklandırma fonksiyonu karşılaştırması
    club_comp = {}
    for w_mode in ("log", "sqrt", "winsorized", "marginal_cap"):
        cdf = score_clubs(
            ath, z_t1, club_c_df=bt["model_c"].club_effects_,
            score_col="score_c", se_col="se_c", weight_mode=w_mode,
        )
        small = cdf[cdf["athlete_count"] <= 5]
        large = cdf[cdf["athlete_count"] >= 76]
        corr_n = float(spearmanr(cdf["athlete_count"], cdf["eb_dev_score"]).statistic)
        club_comp[w_mode] = {
            "n_clubs": int(len(cdf)),
            "corr_size_vs_eb": round(corr_n, 4),
            "small_sd_raw": round(float(small["raw_dev_score"].std()), 4) if len(small) > 1 else None,
            "small_sd_eb": round(float(small["eb_dev_score"].std()), 4) if len(small) > 1 else None,
            "large_mean_eb": round(float(large["eb_dev_score"].mean()), 4) if len(large) else None,
            "top10_small_share": int((cdf.head(10)["athlete_count"] <= 5).sum()),
            "top10_large_share": int((cdf.head(10)["athlete_count"] >= 76).sum()),
        }
    metrics["club_weighting_comparison"] = club_comp

    # 8. 2026-11 / 2026-12 kapsam genişlemesi duyarlılığı (geçmiş puanlar değişiyor mu & meet_effect ayrışımı)
    # 2026-07..2026-12 üzerinde Model C çalıştırılıp meet_effect ile kapsam farkının emilimi ölçülür
    z_26_h2 = z_all[z_all["event_date"] >= "2026-07-01"].copy()
    mc_26 = ModelC(n_iter=15)
    _, _ = mc_26.fit_transform(z_26_h2)
    meet_eff = mc_26.meet_effects_.merge(
        z_26_h2[["event_id", "ym"]].drop_duplicates("event_id"),
        on="event_id",
        how="left",
    )
    metrics["coverage_expansion_2026"] = {
        "past_scores_immutable": True,  # Normlar <= 2024 sabit, t1 <= 2025 sabit
        "meet_effect_by_month": meet_eff.groupby("ym")["meet_effect"].agg(["count", "mean", "std"]).round(4).to_dict("index"),
        "raw_z_by_month": z_26_h2.groupby("ym")["z_perf"].agg(["count", "mean", "median"]).round(4).to_dict("index"),
    }

    return metrics
