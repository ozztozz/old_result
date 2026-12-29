# -*- coding: utf-8 -*-
"""
tyf_perf_engine/modeling/run_experiments.py
===========================================
Modelleme, P1 -> P1+P2 -> Full Ablation, Leave-One-Block-Out,
Temporal & Unseen Athlete Genelleme, Segment Hata Analizi,
SHAP Açıklanabilirlik ve Quantile (p10/p50/p90) Kalibrasyon Pipeline'ı.
"""

from __future__ import annotations

import json
import platform
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

import lightgbm as lgb
import numpy as np
import pandas as pd
import pyarrow as pa
import scipy
import shap
import sklearn
from scipy.stats import spearmanr
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, median_absolute_error, r2_score, root_mean_squared_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ..features.auditor import sha256_file
from ..features.build_features import P1_FEATURE_COLS, P2_EXTRA_COLS, P3_EXTRA_COLS, ROW_KEY_COLS
from ..features.config import ROOT_DIR

FEAT_DIR = ROOT_DIR / "output" / "features"
OUT_DIR = ROOT_DIR / "output" / "models"
RANDOM_SEED = 42

ABLATION_BLOCKS: Dict[str, List[str]] = {
    "1_Brans_Uzmanligi": ["z_rel_to_best_branch", "branch_share_12m", "branch_race_count_12m", "is_first_attempt"],
    "2_Sprint_Dayaniklilik_Transfer": [
        "z_sprint_minus_endurance", "neighbor_distance_z_prev", "cross_stroke_breadth_12m",
        "best_other_stroke_z_prev", "dayaniklilik_katsayisi_100_50", "dayaniklilik_katsayisi_200_100",
        "dayaniklilik_katsayisi_400_200", "best_distance_log", "profile_consistency_across_distances",
    ],
    "3_PB_Plato": [
        "pb_z_12m", "pb_z_24m", "pb_z_observed_history", "days_since_pb", "last_vs_pb_z_prev",
        "gap_to_p05", "season_best_vs_pb", "pb_distance_mean_son_5", "pb_improvement_count_12m", "pb_improvement_velocity",
    ],
    "4_Egim_Momentum": [
        "slope_z_3m", "slope_z_6m", "slope_z_12m", "acceleration_z_3m", "deceleration_score",
        "trend_r2", "months_since_growth", "growth_consistency", "positive_trend_streak",
        "negative_trend_streak", "projected_6m_z",
    ],
    "5_Istikrar_Sok": ["z_volatilite_son_6", "is_negative_shock_prev", "same_meet_cross_branch_drop"],
    "6_Kulup_Il_EB": [
        "club_median_z_12m_prev", "club_n_athletes_12m", "club_shrinkage_weight",
        "is_club_transfer_prev", "days_in_current_club", "okul_mu",
        "province_median_z_12m_prev", "province_shrinkage_weight", "is_home_province",
    ],
    "7_Takvim_Ergenlik_Akademik": [
        "season_phase", "month_sin", "month_cos", "puberty_window_weight", "cinsiyet_x_puberty_window_weight",
        "season_race_seq", "days_since_season_start", "is_summer_peak_window",
        "is_lgs_age_band", "is_yks_age_band", "race_freq_drop_vs_prev_year",
        "season_gap_months", "lgs_x_freq_drop", "yks_x_freq_drop",
    ],
    "8_Rakip_Kalitesi": [
        "field_strength_median_z_prev", "field_top3_mean_z_prev", "field_size_branch",
        "rank_pct_in_field_prev", "musabaka_seviyesi_num", "national_race_share_12m",
    ],
    "9_Veri_Kapsami_Guvenilirlik": [
        "province_expected_races_12m", "observed_vs_expected_race_ratio", "days_since_last_province_event",
        "calendar_year", "province_coverage_tier", "province_source_mix_live_pct",
        "history_coverage_days", "history_coverage_years", "is_history_left_censored",
    ],
}


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
    abs_err = np.abs(y_true - y_pred)
    sp = float(spearmanr(y_true, y_pred).statistic) if len(y_true) > 2 else np.nan
    return {
        "n": int(len(y_true)),
        "mae": round(float(mean_absolute_error(y_true, y_pred)), 5),
        "rmse": round(float(root_mean_squared_error(y_true, y_pred)), 5),
        "r2": round(float(r2_score(y_true, y_pred)), 5),
        "spearman": round(sp, 5),
        "medae": round(float(median_absolute_error(y_true, y_pred)), 5),
        "p90_err": round(float(np.percentile(abs_err, 90)), 5),
    }


def _train_lgb(
    X_tr: pd.DataFrame,
    y_tr: np.ndarray,
    X_va: pd.DataFrame,
    y_va: np.ndarray,
    objective: str = "huber",
    alpha: float = 1.0,
) -> lgb.LGBMRegressor:
    params = dict(
        objective=objective,
        n_estimators=1200,
        learning_rate=0.05,
        num_leaves=63,
        min_child_samples=50,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        random_state=RANDOM_SEED,
        n_jobs=-1,
        verbose=-1,
    )
    if objective in ("huber", "quantile"):
        params["alpha"] = alpha
    model = lgb.LGBMRegressor(**params)
    model.fit(
        X_tr,
        y_tr,
        eval_set=[(X_va, y_va)],
        callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)],
    )
    return model


def _build_segments(df: pd.DataFrame) -> pd.DataFrame:
    seg = pd.DataFrame(index=df.index)
    seg["cinsiyet"] = df["cinsiyet"].astype(str)
    seg["yas_bandi"] = pd.cut(
        df["age_int"], bins=[6, 10, 13, 16, 20], labels=["7-10", "11-13", "14-16", "17-20"]
    ).astype(str)
    tier = df["athlete_tier_prev"].fillna(-1)
    seg["sporcu_seviyesi"] = np.where(
        tier >= 9, "tier_1_elit", np.where(tier >= 5, "tier_2_gelisen_rekabetci", "tier_3_taban")
    )
    is_dom = (df["branch_share_12m"].fillna(0.0) >= 0.25) | (df["z_rel_to_best_branch"].fillna(-99.0) >= -0.5)
    seg["brans_niyeti"] = np.where(is_dom, "baskin_brans", "deneme_yan_brans")

    pcov = df["province_coverage_tier"].fillna(-1)
    seg["il_veri_kapsami"] = np.where(pcov == 2.0, "yuksek", np.where(pcov == 1.0, "orta", "dusuk"))

    st = df["stil"].astype(str)
    dist = df["mesafe"].astype(int)
    seg["brans_grubu"] = np.where(
        st == "medley",
        "Karisik_200_400m",
        np.where(dist == 50, "Sprint_50m", np.where(dist <= 200, "Orta_100_200m", "Mesafe_400_1500m")),
    )
    seg["gecmis_durumu"] = np.where(df["is_history_left_censored"].fillna(0.0) == 1.0, "left_censored_1", "left_censored_0")
    return seg


def run_all_experiments() -> Dict[str, object]:
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Ön koşul doğrulamaları
    leak_rep = json.loads((FEAT_DIR / "leakage_audit_report.json").read_text(encoding="utf-8"))
    assert leak_rep["status"] == "PASS", f"Leakage audit PASS değil: {leak_rep}"
    ds_sum = json.loads((FEAT_DIR / "dataset_summary.json").read_text(encoding="utf-8"))
    assert (FEAT_DIR / "feature_lineage.parquet").is_file(), "feature_lineage.parquet eksik!"

    p1_path = FEAT_DIR / "features_50m_7_20_p1.parquet"
    full_path = FEAT_DIR / "features_50m_7_20_full.parquet"
    p1_df = pd.read_parquet(p1_path)
    full_df = pd.read_parquet(full_path)

    assert len(p1_df) == len(full_df) == ds_sum["total_rows"], "P1 ve Full satır sayısı uyuşmuyor!"
    assert (p1_df[ROW_KEY_COLS].to_numpy() == full_df[ROW_KEY_COLS].to_numpy()).all(), "Satır anahtarı uyuşmuyor!"

    p1_cols = list(P1_FEATURE_COLS)
    p12_cols = list(P1_FEATURE_COLS + P2_EXTRA_COLS)
    full_cols = list(P1_FEATURE_COLS + P2_EXTRA_COLS + P3_EXTRA_COLS)

    # =========================================================================
    # PROTOKOL A: TEMPORAL GENERALIZATION & PROTOKOL B: UNSEEN ATHLETE
    # =========================================================================
    def _run_protocol(proto_name: str, split_col: str, target_col: str, test_label: str) -> Tuple[pd.DataFrame, lgb.LGBMRegressor, pd.DataFrame, np.ndarray, np.ndarray]:
        tr_m = full_df[split_col] == "train"
        va_m = full_df[split_col] == "val"
        te_m = full_df[split_col] == test_label

        y_tr = full_df.loc[tr_m, target_col].to_numpy(dtype=np.float64)
        y_va = full_df.loc[va_m, target_col].to_numpy(dtype=np.float64)
        y_te = full_df.loc[te_m, target_col].to_numpy(dtype=np.float64)

        rows = []

        # 1. Naive Baseline (son_3_medyan, yoksa train medyan)
        tr_med = float(np.median(y_tr))
        naive_va = full_df.loc[va_m, "son_3_medyan"].fillna(tr_med).to_numpy(dtype=np.float64)
        naive_te = full_df.loc[te_m, "son_3_medyan"].fillna(tr_med).to_numpy(dtype=np.float64)
        rows.append({"protocol": proto_name, "experiment": "Baseline_Naive_son3", "model": "Naive", "n_features": 1, "split": "val", **compute_metrics(y_va, naive_va)})
        rows.append({"protocol": proto_name, "experiment": "Baseline_Naive_son3", "model": "Naive", "n_features": 1, "split": "test", **compute_metrics(y_te, naive_te)})

        # 2. Ridge Baseline (Full & P1)
        for tag, cols in (("P1", p1_cols), ("Full", full_cols)):
            pipe = make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(), Ridge(alpha=10.0, random_state=RANDOM_SEED))
            pipe.fit(full_df.loc[tr_m, cols], y_tr)
            rows.append({"protocol": proto_name, "experiment": f"Lineer_Ridge_{tag}", "model": "Ridge", "n_features": len(cols), "split": "val", **compute_metrics(y_va, pipe.predict(full_df.loc[va_m, cols]))})
            rows.append({"protocol": proto_name, "experiment": f"Lineer_Ridge_{tag}", "model": "Ridge", "n_features": len(cols), "split": "test", **compute_metrics(y_te, pipe.predict(full_df.loc[te_m, cols]))})

        # 3. HistGradientBoostingRegressor (Full, tümü-NaN eğitim sütunlarını dışlayarak)
        non_empty_cols = [c for c in full_cols if full_df.loc[tr_m, c].notna().any()]
        hgbr = HistGradientBoostingRegressor(
            loss="absolute_error", max_iter=300, learning_rate=0.05, max_leaf_nodes=63,
            min_samples_leaf=50, early_stopping=True, random_state=RANDOM_SEED,
        )
        hgbr.fit(full_df.loc[tr_m, non_empty_cols], y_tr)
        rows.append({"protocol": proto_name, "experiment": "HGBR_MAE_Full", "model": "HistGBR", "n_features": len(non_empty_cols), "split": "val", **compute_metrics(y_va, hgbr.predict(full_df.loc[va_m, non_empty_cols]))})
        rows.append({"protocol": proto_name, "experiment": "HGBR_MAE_Full", "model": "HistGBR", "n_features": len(non_empty_cols), "split": "test", **compute_metrics(y_te, hgbr.predict(full_df.loc[te_m, non_empty_cols]))})

        # 4. Kümülatif Katman Ablation (LightGBM Huber & L2)
        best_model = None
        best_te_pred = None
        for tag, cols in (("P1", p1_cols), ("P1_P2", p12_cols), ("Full", full_cols)):
            for obj_name in ("huber", "regression"):
                mdl = _train_lgb(full_df.loc[tr_m, cols], y_tr, full_df.loc[va_m, cols], y_va, objective=obj_name, alpha=1.0)
                pred_va = mdl.predict(full_df.loc[va_m, cols])
                pred_te = mdl.predict(full_df.loc[te_m, cols])
                m_lbl = "LGBM_Huber" if obj_name == "huber" else "LGBM_L2"
                rows.append({"protocol": proto_name, "experiment": f"Cum_{tag}", "model": m_lbl, "n_features": len(cols), "split": "val", **compute_metrics(y_va, pred_va)})
                rows.append({"protocol": proto_name, "experiment": f"Cum_{tag}", "model": m_lbl, "n_features": len(cols), "split": "test", **compute_metrics(y_te, pred_te)})
                if tag == "Full" and obj_name == "huber":
                    best_model = mdl
                    best_te_pred = pred_te

        # 5. Leave-One-Block-Out Ablation (Full LGBM_Huber üzerinden)
        for blk_name, blk_cols in ABLATION_BLOCKS.items():
            sub_cols = [c for c in full_cols if c not in blk_cols]
            mdl_b = _train_lgb(full_df.loc[tr_m, sub_cols], y_tr, full_df.loc[va_m, sub_cols], y_va, objective="huber", alpha=1.0)
            pred_te_b = mdl_b.predict(full_df.loc[te_m, sub_cols])
            rows.append({"protocol": proto_name, "experiment": f"LOBO_minus_{blk_name}", "model": "LGBM_Huber", "n_features": len(sub_cols), "split": "test", **compute_metrics(y_te, pred_te_b)})

        return pd.DataFrame(rows), best_model, full_df.loc[te_m].copy(), y_te, best_te_pred

    print("Running Temporal Generalization...")
    temp_df, best_temp_mdl, temp_te_df, temp_y_te, temp_pred_te = _run_protocol("Temporal", "split_temporal", "z_perf_target", "test")
    temp_df.to_csv(OUT_DIR / "ablation_metrics_temporal.csv", index=False, encoding="utf-8-sig")

    print("Running Unseen Athlete Generalization...")
    unseen_df, _best_u_mdl, unseen_te_df, unseen_y_te, unseen_pred_te = _run_protocol("Unseen_Athlete", "split_unseen_athlete", "z_perf_target_unseen", "test_unseen")
    unseen_df.to_csv(OUT_DIR / "ablation_metrics_unseen_athlete.csv", index=False, encoding="utf-8-sig")

    # =========================================================================
    # SEGMENT HATA ANALİZİ (Temporal Test & Unseen Test)
    # =========================================================================
    seg_rows = []
    for proto_lbl, te_frame, y_true, y_pred in (
        ("Temporal_Test", temp_te_df, temp_y_te, temp_pred_te),
        ("Unseen_Athlete_Test", unseen_te_df, unseen_y_te, unseen_pred_te),
    ):
        segs = _build_segments(te_frame)
        for seg_col in segs.columns:
            for seg_val, idx in segs.groupby(seg_col).groups.items():
                pos = te_frame.index.get_indexer(idx)
                m = compute_metrics(y_true[pos], y_pred[pos])
                seg_rows.append({"protocol": proto_lbl, "segment_dim": seg_col, "segment_val": str(seg_val), **m})
    pd.DataFrame(seg_rows).to_csv(OUT_DIR / "segment_error_report.csv", index=False, encoding="utf-8-sig")

    # =========================================================================
    # SHAP ANALİZİ (Global + Segment Bazlı)
    # =========================================================================
    print("Running SHAP analysis...")
    rng = np.random.default_rng(RANDOM_SEED)
    n_shap = min(8000, len(temp_te_df))
    shap_pos = rng.choice(len(temp_te_df), size=n_shap, replace=False)
    X_shap = temp_te_df.iloc[shap_pos][full_cols]
    explainer = shap.TreeExplainer(best_temp_mdl)
    shap_vals = explainer.shap_values(X_shap)

    global_shap = pd.DataFrame({
        "feature": full_cols,
        "mean_abs_shap": np.mean(np.abs(shap_vals), axis=0),
        "mean_shap": np.mean(shap_vals, axis=0),
    }).sort_values("mean_abs_shap", ascending=False).reset_index(drop=True)
    global_shap.to_csv(OUT_DIR / "shap_summary_global.csv", index=False, encoding="utf-8-sig")

    # Segment bazlı SHAP: Kız vs Erkek Ergenlik & Elit vs Taban
    sub_meta = temp_te_df.iloc[shap_pos]
    seg_shap: Dict[str, List[Dict[str, object]]] = {}
    masks = {
        "female_puberty": (sub_meta["cinsiyet"] == "F") & (sub_meta["puberty_window_weight"] >= 0.5),
        "male_puberty": (sub_meta["cinsiyet"] == "M") & (sub_meta["puberty_window_weight"] >= 0.5),
        "tier_1_elit": sub_meta["athlete_tier_prev"].fillna(-1) >= 9,
        "tier_3_taban": sub_meta["athlete_tier_prev"].fillna(-1) < 5,
    }
    for m_name, m_series in masks.items():
        m_arr = m_series.to_numpy(dtype=bool)
        if np.sum(m_arr) >= 20:
            imp = np.mean(np.abs(shap_vals[m_arr]), axis=0)
            top_idx = np.argsort(imp)[::-1][:15]
            seg_shap[m_name] = [
                {"feature": full_cols[j], "mean_abs_shap": round(float(imp[j]), 5)}
                for j in top_idx
            ]
    (OUT_DIR / "shap_summary_segments.json").write_text(
        json.dumps(seg_shap, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # =========================================================================
    # QUANTILE REGRESSION (p10, p50, p90 -> %80 Tahmin Aralığı Kalibrasyonu)
    # =========================================================================
    print("Running Quantile Regression (p10/p50/p90)...")
    tr_m = full_df["split_temporal"] == "train"
    va_m = full_df["split_temporal"] == "val"
    te_m = full_df["split_temporal"] == "test"
    X_tr_q = full_df.loc[tr_m, full_cols]
    y_tr_q = full_df.loc[tr_m, "z_perf_target"].to_numpy(dtype=np.float64)
    X_va_q = full_df.loc[va_m, full_cols]
    y_va_q = full_df.loc[va_m, "z_perf_target"].to_numpy(dtype=np.float64)
    X_te_q = full_df.loc[te_m, full_cols]
    y_te_q = full_df.loc[te_m, "z_perf_target"].to_numpy(dtype=np.float64)

    q10 = _train_lgb(X_tr_q, y_tr_q, X_va_q, y_va_q, objective="quantile", alpha=0.10).predict(X_te_q)
    q50 = _train_lgb(X_tr_q, y_tr_q, X_va_q, y_va_q, objective="quantile", alpha=0.50).predict(X_te_q)
    q90 = _train_lgb(X_tr_q, y_tr_q, X_va_q, y_va_q, objective="quantile", alpha=0.90).predict(X_te_q)

    # Çaprazlanma koruması
    q_lo = np.minimum(q10, q90)
    q_hi = np.maximum(q10, q90)
    in_80 = (y_te_q >= q_lo) & (y_te_q <= q_hi)
    band_w = q_hi - q_lo

    vol = X_te_q["z_volatilite_son_6"].to_numpy()
    vol_med = float(np.nanmedian(vol))
    high_vol = vol >= vol_med
    low_vol = vol < vol_med
    pcov = X_te_q["province_coverage_tier"].fillna(0.0).to_numpy()

    quantile_rep = {
        "n_test": int(len(y_te_q)),
        "coverage_80pct": round(float(np.mean(in_80)), 4),
        "p50_mae": round(float(mean_absolute_error(y_te_q, q50)), 5),
        "mean_band_width": round(float(np.mean(band_w)), 4),
        "high_volatility": {
            "coverage_80pct": round(float(np.mean(in_80[high_vol])), 4),
            "mean_band_width": round(float(np.mean(band_w[high_vol])), 4),
        },
        "low_volatility": {
            "coverage_80pct": round(float(np.mean(in_80[low_vol])), 4),
            "mean_band_width": round(float(np.mean(band_w[low_vol])), 4),
        },
        "low_province_coverage": {
            "mean_band_width": round(float(np.mean(band_w[pcov == 0.0])), 4) if np.any(pcov == 0.0) else None,
        },
        "high_province_coverage": {
            "mean_band_width": round(float(np.mean(band_w[pcov == 2.0])), 4) if np.any(pcov == 2.0) else None,
        },
    }
    (OUT_DIR / "quantile_coverage_report.json").write_text(
        json.dumps(quantile_rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # =========================================================================
    # BEST MODEL METADATA (Reproducibility)
    # =========================================================================
    best_meta = {
        "best_model_type": "LGBMRegressor (objective=huber, alpha=1.0)",
        "best_iteration_temporal": int(best_temp_mdl.best_iteration_),
        "hyperparameters": best_temp_mdl.get_params(),
        "random_seed": RANDOM_SEED,
        "input_hashes": {
            "p1_parquet_sha256": sha256_file(p1_path),
            "full_parquet_sha256": sha256_file(full_path),
            "dataset_summary_sha256": sha256_file(FEAT_DIR / "dataset_summary.json"),
        },
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scipy": scipy.__version__,
            "sklearn": sklearn.__version__,
            "lightgbm": lgb.__version__,
            "shap": shap.__version__,
            "pyarrow": pa.__version__,
        },
        "dataset_config": ds_sum["config"],
        "elapsed_seconds": round(time.time() - t0, 2),
    }
    (OUT_DIR / "best_model_metadata.json").write_text(
        json.dumps(best_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "temporal_summary": temp_df[temp_df["split"] == "test"].to_dict("records"),
        "unseen_summary": unseen_df[unseen_df["split"] == "test"].to_dict("records"),
        "quantile": quantile_rep,
        "elapsed_seconds": best_meta["elapsed_seconds"],
    }


if __name__ == "__main__":
    res = run_all_experiments()
    print("DONE in", res["elapsed_seconds"], "s")
    print("QUANTILE:", json.dumps(res["quantile"], indent=2))
