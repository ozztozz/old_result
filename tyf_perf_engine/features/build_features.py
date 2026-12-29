# -*- coding: utf-8 -*-
"""
tyf_perf_engine/features/build_features.py
==========================================
P1 / P2 / P3 boylamsal ve yarış öncesi (pre-race) feature engineering
üretim pipeline'ı.

Çalıştırma:
    python -m tyf_perf_engine.features.build_features
"""

from __future__ import annotations

import json
import time
from typing import Dict, List

import numpy as np
import pandas as pd

from .athlete_history import compute_athlete_history_features
from .auditor import run_full_audit
from .base_loader import (
    apply_frozen_reference,
    fit_frozen_reference,
    load_clean_base_dataset,
)
from .config import DB_PATH, OUT_DIR, REF_DIR, FeatureConfig
from .field_context import compute_field_context_features
from .hierarchy_eb import compute_hierarchical_eb_features

ROW_KEY_COLS: List[str] = ["sporcu_id", "result_id", "event_id"]

META_COLS: List[str] = [
    "sporcu_id", "result_id", "event_id", "kulup_id",
    "event_date", "cinsiyet", "stil", "mesafe", "age_int",
    "derece_saniye", "log_perf", "yas_kaynagi", "is_ferdi",
    "z_perf_target", "z_perf_target_unseen",
    "split_temporal", "split_unseen_athlete",
]

P1_FEATURE_COLS: List[str] = [
    "age_exact", "cinsiyet_num", "cinsiyet_x_age_exact",
    "z_rel_to_best_branch", "branch_share_12m", "branch_race_count_12m",
    "z_sprint_minus_endurance", "neighbor_distance_z_prev",
    "top3_mean_z_prev", "athlete_tier_prev", "son_3_medyan", "days_gap_before_race",
    "pb_z_12m", "days_since_pb", "last_vs_pb_z_prev",
    "slope_z_6m", "slope_z_12m", "months_since_growth",
    "z_volatilite_son_6", "trend_r2",
    "club_median_z_12m_prev", "season_phase", "month_sin", "month_cos",
    "field_strength_median_z_prev",
]

P2_EXTRA_COLS: List[str] = [
    "gap_to_p05", "puberty_window_weight", "cinsiyet_x_puberty_window_weight",
    "is_first_attempt", "musabaka_seviyesi_num", "cross_stroke_breadth_12m", "best_other_stroke_z_prev",
    "dayaniklilik_katsayisi_100_50", "dayaniklilik_katsayisi_200_100", "dayaniklilik_katsayisi_400_200",
    "best_distance_log", "national_race_share_12m",
    "pb_z_observed_history", "pb_z_24m", "history_coverage_days", "history_coverage_years",
    "is_history_left_censored", "pb_improvement_count_12m", "pb_improvement_velocity",
    "season_best_vs_pb", "acceleration_z_3m", "deceleration_score", "growth_consistency",
    "positive_trend_streak", "negative_trend_streak",
    "pb_distance_mean_son_5", "is_negative_shock_prev",
    "club_n_athletes_12m", "is_club_transfer_prev", "days_in_current_club", "okul_mu",
    "province_median_z_12m_prev", "is_home_province",
    "field_size_branch", "rank_pct_in_field_prev",
    "season_race_seq", "days_since_season_start", "is_summer_peak_window",
]

P3_EXTRA_COLS: List[str] = [
    "is_lgs_age_band", "is_yks_age_band", "race_freq_drop_vs_prev_year", "season_gap_months",
    "lgs_x_freq_drop", "yks_x_freq_drop", "same_meet_cross_branch_drop",
    "province_expected_races_12m", "observed_vs_expected_race_ratio", "days_since_last_province_event",
    "calendar_year", "province_coverage_tier", "province_source_mix_live_pct",
    "club_shrinkage_weight", "province_shrinkage_weight",
    "slope_z_3m", "projected_6m_z", "field_top3_mean_z_prev", "profile_consistency_across_distances",
]


def build_all_features(cfg: FeatureConfig = FeatureConfig()) -> Dict[str, object]:
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Temiz temel veri seti
    df, dq_audit = load_clean_base_dataset(DB_PATH, cfg)

    # 2. Bölme protokolleri (Temporal & Unseen Athlete)
    ev_dates = df["event_date"].astype(str)
    split_temporal = np.where(
        ev_dates <= cfg.temporal_train_end,
        "train",
        np.where(ev_dates <= cfg.temporal_val_end, "val", "test"),
    )

    rng = np.random.default_rng(cfg.random_seed)
    uniq_athletes = df["sporcu_id"].unique()
    perm = rng.permutation(uniq_athletes)
    n_holdout = int(round(len(uniq_athletes) * cfg.unseen_holdout_frac))
    holdout_set = set(perm[:n_holdout].tolist())
    is_holdout = df["sporcu_id"].isin(holdout_set).to_numpy()
    split_unseen = np.where(
        is_holdout,
        "test_unseen",
        np.where(ev_dates <= cfg.temporal_train_end, "train", "val"),
    )

    # 3A. Temporal Fold-Bazlı Referans (yalnızca 2023-2024 train döneminden dondurulur)
    t_train_df = df[split_temporal == "train"]
    ref_t_df, curve_t, hash_t = fit_frozen_reference(t_train_df, cfg)
    applied_t = apply_frozen_reference(df, ref_t_df, curve_t, cfg, prefix="")

    # 3B. Unseen Athlete Fold-Bazlı Referans (holdout sporcular tamamen dışlanarak dondurulur)
    u_train_df = df[~is_holdout]
    ref_u_df, curve_u, hash_u = fit_frozen_reference(u_train_df, cfg)
    applied_u = apply_frozen_reference(df, ref_u_df, curve_u, cfg, prefix="unseen_")

    df["z_perf_target"] = applied_t["z_perf_target"]
    df["z_p05_ref"] = applied_t["z_p05_ref"]
    df["ref_n_results"] = applied_t["ref_n_results"]
    df["ref_used_fallback"] = applied_t["ref_used_fallback"]
    df["z_perf_target_unseen"] = applied_u["unseen_z_perf_target"]
    df["split_temporal"] = split_temporal
    df["split_unseen_athlete"] = split_unseen

    ref_audit = {
        "temporal_train_window": f"{cfg.min_date}..{cfg.temporal_train_end}",
        "temporal_train_rows": int(len(t_train_df)),
        "temporal_train_ref_cells": int(len(ref_t_df)),
        "temporal_train_ref_sha256": hash_t,
        "temporal_fallback_rows": int(df["ref_used_fallback"].sum()),
        "temporal_fallback_pct": round(100.0 * float(df["ref_used_fallback"].mean()), 3),
        "unseen_train_athletes": int(len(uniq_athletes) - n_holdout),
        "unseen_holdout_athletes": int(n_holdout),
        "unseen_train_rows": int(len(u_train_df)),
        "unseen_train_ref_cells": int(len(ref_u_df)),
        "unseen_train_ref_sha256": hash_u,
        "unseen_fallback_rows": int(applied_u["unseen_ref_used_fallback"].sum()),
    }

    split_audit = {
        "temporal": {
            "train_rows": int(np.sum(split_temporal == "train")),
            "val_rows": int(np.sum(split_temporal == "val")),
            "test_rows": int(np.sum(split_temporal == "test")),
        },
        "unseen_athlete": {
            "train_rows": int(np.sum(split_unseen == "train")),
            "val_rows": int(np.sum(split_unseen == "val")),
            "test_unseen_rows": int(np.sum(split_unseen == "test_unseen")),
        },
    }

    # 4. Sporcu Geçmişi (P1/P2/P3)
    ath_feats = compute_athlete_history_features(df, cfg)

    # 5. Hiyerarşik Leave-One-Out Empirical Bayes (Kulüp & İl)
    eb_feats = compute_hierarchical_eb_features(df, cfg)

    # 6. Yarış Öncesi Başlangıç Listesi Rakip Ortamı
    field_feats = compute_field_context_features(
        df, DB_PATH, ath_prior_z=ath_feats["son_3_medyan"].to_numpy(dtype=np.float64)
    )

    # 7. Birleştirme ve Parquet Çıktıları
    all_feat_cols = P1_FEATURE_COLS + P2_EXTRA_COLS + P3_EXTRA_COLS
    full_df = pd.concat(
        [
            df[META_COLS + ["date_days", "event_timestamp_sec", "has_start_time"]],
            ath_feats,
            eb_feats,
            field_feats,
        ],
        axis=1,
    )
    # Tekrarlanan sütun adlarını kontrol et
    full_df = full_df.loc[:, ~full_df.columns.duplicated()].copy()

    # Satır anahtarı ve P1/Full tutarlılığı
    p1_out = full_df[META_COLS + P1_FEATURE_COLS].copy()
    full_out = full_df[META_COLS + all_feat_cols].copy()

    assert len(p1_out) == len(full_out), "P1 ve Full satır sayıları eşit olmalıdır!"
    assert (p1_out[ROW_KEY_COLS].to_numpy() == full_out[ROW_KEY_COLS].to_numpy()).all(), "Satır anahtarları birebir eşleşmelidir!"

    p1_out.to_parquet(OUT_DIR / "features_50m_7_20_p1.parquet", index=False, compression="snappy")
    full_out.to_parquet(OUT_DIR / "features_50m_7_20_full.parquet", index=False, compression="snappy")

    # 8. Tam Audit
    summary = run_full_audit(
        full_df=full_df,
        p1_cols=P1_FEATURE_COLS,
        all_feature_cols=all_feat_cols,
        dq_audit=dq_audit,
        ref_audit=ref_audit,
        split_audit=split_audit,
        cfg=cfg,
        db_path=DB_PATH,
        ref_csv_path=REF_DIR / "reference_distribution_50m_7_20.csv",
        out_dir=OUT_DIR,
        elapsed_sec=time.time() - t0,
    )
    return summary


if __name__ == "__main__":
    res = build_all_features()
    print(json.dumps(res, ensure_ascii=False, indent=2))
