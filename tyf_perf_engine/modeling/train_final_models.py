# -*- coding: utf-8 -*-
"""
tyf_perf_engine/modeling/train_final_models.py
==============================================
Final Üretim Modeli (LGBM_Huber), Quantile (p10/p50/p90) Belirsizlik Bantları
ve SHAP Açıklanabilirlik Pipeline'ı.

Çıktılar `output/models/final/` dizinine yazılır.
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
from sklearn.metrics import mean_absolute_error

from ..features.auditor import sha256_file
from ..features.build_features import P1_FEATURE_COLS, P2_EXTRA_COLS
from ..features.config import ROOT_DIR
from .run_experiments import RANDOM_SEED, _build_segments, _train_lgb, compute_metrics

FEAT_DIR = ROOT_DIR / "output" / "features"
FINAL_DIR = ROOT_DIR / "output" / "models" / "final"

P1_P2_CORE_COLS: List[str] = list(P1_FEATURE_COLS + P2_EXTRA_COLS)
SELECTED_P3_COLS: List[str] = [
    "is_lgs_age_band",
    "is_yks_age_band",
    "race_freq_drop_vs_prev_year",
    "season_gap_months",
    "same_meet_cross_branch_drop",
    "field_top3_mean_z_prev",
]
P1_P2_SEL_P3_COLS: List[str] = P1_P2_CORE_COLS + SELECTED_P3_COLS


def train_and_evaluate_final() -> Dict[str, object]:
    t0 = time.time()
    FINAL_DIR.mkdir(parents=True, exist_ok=True)

    leak_rep = json.loads((FEAT_DIR / "leakage_audit_report.json").read_text(encoding="utf-8"))
    assert leak_rep["status"] == "PASS", f"Leakage audit PASS değil: {leak_rep}"

    full_path = FEAT_DIR / "features_50m_7_20_full.parquet"
    full_df = pd.read_parquet(full_path)
    ds_sum = json.loads((FEAT_DIR / "dataset_summary.json").read_text(encoding="utf-8"))

    # 1. Aday Setlerin Karşılaştırılması (Temporal & Unseen Athlete)
    comp_rows = []
    trained_models: Dict[Tuple[str, str], lgb.LGBMRegressor] = {}
    test_preds: Dict[Tuple[str, str], np.ndarray] = {}

    for set_name, cols in (("P1_P2_Core", P1_P2_CORE_COLS), ("P1_P2_SelectedP3", P1_P2_SEL_P3_COLS)):
        for proto_name, split_col, target_col, test_label in (
            ("Temporal", "split_temporal", "z_perf_target", "test"),
            ("Unseen_Athlete", "split_unseen_athlete", "z_perf_target_unseen", "test_unseen"),
        ):
            tr_m = full_df[split_col] == "train"
            va_m = full_df[split_col] == "val"
            te_m = full_df[split_col] == test_label

            y_tr = full_df.loc[tr_m, target_col].to_numpy(dtype=np.float64)
            y_va = full_df.loc[va_m, target_col].to_numpy(dtype=np.float64)
            y_te = full_df.loc[te_m, target_col].to_numpy(dtype=np.float64)

            mdl = _train_lgb(full_df.loc[tr_m, cols], y_tr, full_df.loc[va_m, cols], y_va, objective="huber", alpha=1.0)
            p_va = mdl.predict(full_df.loc[va_m, cols])
            p_te = mdl.predict(full_df.loc[te_m, cols])

            comp_rows.append({"feature_set": set_name, "n_features": len(cols), "protocol": proto_name, "split": "val", **compute_metrics(y_va, p_va)})
            comp_rows.append({"feature_set": set_name, "n_features": len(cols), "protocol": proto_name, "split": "test", **compute_metrics(y_te, p_te)})
            trained_models[(set_name, proto_name)] = mdl
            test_preds[(set_name, proto_name)] = p_te

    comp_df = pd.DataFrame(comp_rows)
    comp_df.to_csv(FINAL_DIR / "final_model_comparison.csv", index=False, encoding="utf-8-sig")

    # Kabul kuralı: P1_P2_SelectedP3 her iki protokolde de P1_P2_Core'dan <= MAE ise seçilir
    def _get_test_mae(sname: str, pname: str) -> float:
        sub = comp_df[(comp_df["feature_set"] == sname) & (comp_df["protocol"] == pname) & (comp_df["split"] == "test")]
        return float(sub["mae"].iloc[0])

    sel_better_temp = _get_test_mae("P1_P2_SelectedP3", "Temporal") <= _get_test_mae("P1_P2_Core", "Temporal")
    sel_better_unseen = _get_test_mae("P1_P2_SelectedP3", "Unseen_Athlete") <= _get_test_mae("P1_P2_Core", "Unseen_Athlete")

    if sel_better_temp and sel_better_unseen:
        chosen_name = "P1_P2_SelectedP3"
        chosen_cols = P1_P2_SEL_P3_COLS
    else:
        chosen_name = "P1_P2_Core"
        chosen_cols = P1_P2_CORE_COLS

    final_temp_mdl = trained_models[(chosen_name, "Temporal")]
    final_temp_mdl.booster_.save_model(str(FINAL_DIR / "lgbm_huber_final.txt"))

    # 2. Final Segment Hata Raporu
    te_temp_df = full_df[full_df["split_temporal"] == "test"].copy()
    te_unseen_df = full_df[full_df["split_unseen_athlete"] == "test_unseen"].copy()
    seg_rows = []
    for proto_lbl, te_frame, y_true, y_pred in (
        ("Temporal_Test", te_temp_df, te_temp_df["z_perf_target"].to_numpy(dtype=np.float64), test_preds[(chosen_name, "Temporal")]),
        ("Unseen_Athlete_Test", te_unseen_df, te_unseen_df["z_perf_target_unseen"].to_numpy(dtype=np.float64), test_preds[(chosen_name, "Unseen_Athlete")]),
    ):
        segs = _build_segments(te_frame)
        for seg_col in segs.columns:
            for seg_val, idx in segs.groupby(seg_col).groups.items():
                pos = te_frame.index.get_indexer(idx)
                m = compute_metrics(y_true[pos], y_pred[pos])
                seg_rows.append({"feature_set": chosen_name, "protocol": proto_lbl, "segment_dim": seg_col, "segment_val": str(seg_val), **m})
    pd.DataFrame(seg_rows).to_csv(FINAL_DIR / "final_segment_error_report.csv", index=False, encoding="utf-8-sig")

    # 3. Quantile Regression (p10, p50, p90) + Conformalized Quantile Kalibrasyonu (val üzerinden)
    tr_m = full_df["split_temporal"] == "train"
    va_m = full_df["split_temporal"] == "val"
    te_m = full_df["split_temporal"] == "test"

    X_tr = full_df.loc[tr_m, chosen_cols]
    y_tr = full_df.loc[tr_m, "z_perf_target"].to_numpy(dtype=np.float64)
    X_va = full_df.loc[va_m, chosen_cols]
    y_va = full_df.loc[va_m, "z_perf_target"].to_numpy(dtype=np.float64)
    X_te = full_df.loc[te_m, chosen_cols]
    y_te = full_df.loc[te_m, "z_perf_target"].to_numpy(dtype=np.float64)

    mdl_q10 = _train_lgb(X_tr, y_tr, X_va, y_va, objective="quantile", alpha=0.10)
    mdl_q50 = _train_lgb(X_tr, y_tr, X_va, y_va, objective="quantile", alpha=0.50)
    mdl_q90 = _train_lgb(X_tr, y_tr, X_va, y_va, objective="quantile", alpha=0.90)

    mdl_q10.booster_.save_model(str(FINAL_DIR / "lgbm_q10.txt"))
    mdl_q50.booster_.save_model(str(FINAL_DIR / "lgbm_q50.txt"))
    mdl_q90.booster_.save_model(str(FINAL_DIR / "lgbm_q90.txt"))

    va_q10 = mdl_q10.predict(X_va)
    va_q90 = mdl_q90.predict(X_va)
    va_lo = np.minimum(va_q10, va_q90)
    va_hi = np.maximum(va_q10, va_q90)

    te_q10 = mdl_q10.predict(X_te)
    te_q50 = mdl_q50.predict(X_te)
    te_q90 = mdl_q90.predict(X_te)
    te_lo_raw = np.minimum(te_q10, te_q90)
    te_hi_raw = np.maximum(te_q10, te_q90)

    raw_cov = float(np.mean((y_te >= te_lo_raw) & (y_te <= te_hi_raw)))
    raw_bw = te_hi_raw - te_lo_raw

    # Conformalized Quantile Regression (CQR) kalibrasyonu: yalnızca val seti üzerinden
    cqr_scores = np.maximum(va_lo - y_va, y_va - va_hi)
    n_val = len(y_va)
    q_level = min(0.99, 0.80 * (1.0 + 1.0 / max(n_val, 1)))
    cqr_delta = float(np.quantile(cqr_scores, q_level))

    te_lo_cal = te_lo_raw - cqr_delta
    te_hi_cal = te_hi_raw + cqr_delta
    cal_cov = float(np.mean((y_te >= te_lo_cal) & (y_te <= te_hi_cal)))
    cal_bw = te_hi_cal - te_lo_cal

    te_segs = _build_segments(te_temp_df)

    def _seg_band_stats(mask_series: pd.Series) -> Dict[str, float]:
        m_arr = mask_series.to_numpy(dtype=bool)
        if not np.any(m_arr):
            return {}
        return {
            "n": int(np.sum(m_arr)),
            "raw_coverage_80pct": round(float(np.mean((y_te[m_arr] >= te_lo_raw[m_arr]) & (y_te[m_arr] <= te_hi_raw[m_arr]))), 4),
            "raw_mean_band_width": round(float(np.mean(raw_bw[m_arr])), 4),
            "cqr_coverage_80pct": round(float(np.mean((y_te[m_arr] >= te_lo_cal[m_arr]) & (y_te[m_arr] <= te_hi_cal[m_arr]))), 4),
            "cqr_mean_band_width": round(float(np.mean(cal_bw[m_arr])), 4),
        }

    quantile_rep = {
        "feature_set": chosen_name,
        "n_test": int(len(y_te)),
        "p50_mae": round(float(mean_absolute_error(y_te, te_q50)), 5),
        "raw": {
            "coverage_80pct": round(raw_cov, 4),
            "mean_band_width": round(float(np.mean(raw_bw)), 4),
        },
        "conformalized_cqr": {
            "val_cqr_delta": round(cqr_delta, 5),
            "coverage_80pct": round(cal_cov, 4),
            "mean_band_width": round(float(np.mean(cal_bw)), 4),
        },
        "by_brans_niyeti": {
            "baskin_brans": _seg_band_stats(te_segs["brans_niyeti"] == "baskin_brans"),
            "deneme_yan_brans": _seg_band_stats(te_segs["brans_niyeti"] == "deneme_yan_brans"),
        },
        "by_sporcu_seviyesi": {
            "tier_1_elit": _seg_band_stats(te_segs["sporcu_seviyesi"] == "tier_1_elit"),
            "tier_2_gelisen_rekabetci": _seg_band_stats(te_segs["sporcu_seviyesi"] == "tier_2_gelisen_rekabetci"),
            "tier_3_taban": _seg_band_stats(te_segs["sporcu_seviyesi"] == "tier_3_taban"),
        },
        "by_province_coverage_tier": {
            "yuksek": _seg_band_stats(te_segs["il_veri_kapsami"] == "yuksek"),
            "orta": _seg_band_stats(te_segs["il_veri_kapsami"] == "orta"),
            "dusuk": _seg_band_stats(te_segs["il_veri_kapsami"] == "dusuk"),
        },
    }
    (FINAL_DIR / "quantile_coverage_report.json").write_text(
        json.dumps(quantile_rep, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 4. SHAP Açıklanabilirlik (n = 20.000, seed = 42)
    rng = np.random.default_rng(RANDOM_SEED)
    n_shap = min(20000, len(te_temp_df))
    shap_pos = rng.choice(len(te_temp_df), size=n_shap, replace=False)
    X_shap = te_temp_df.iloc[shap_pos][chosen_cols]
    explainer = shap.TreeExplainer(final_temp_mdl)
    shap_vals = explainer.shap_values(X_shap)

    global_shap = pd.DataFrame({
        "feature": chosen_cols,
        "mean_abs_shap": np.mean(np.abs(shap_vals), axis=0),
        "mean_shap": np.mean(shap_vals, axis=0),
    }).sort_values("mean_abs_shap", ascending=False).reset_index(drop=True)
    global_shap.head(25).to_csv(FINAL_DIR / "shap_summary_global.csv", index=False, encoding="utf-8-sig")

    sub_meta = te_temp_df.iloc[shap_pos]
    sub_segs = _build_segments(sub_meta)
    seg_masks = {
        "kiz_11_14": (sub_meta["cinsiyet"] == "F") & sub_meta["age_int"].between(11, 14),
        "erkek_13_16": (sub_meta["cinsiyet"] == "M") & sub_meta["age_int"].between(13, 16),
        "tier_1_elit": sub_segs["sporcu_seviyesi"] == "tier_1_elit",
        "tier_3_taban": sub_segs["sporcu_seviyesi"] == "tier_3_taban",
        "baskin_brans": sub_segs["brans_niyeti"] == "baskin_brans",
        "deneme_yan_brans": sub_segs["brans_niyeti"] == "deneme_yan_brans",
    }
    seg_shap: Dict[str, List[Dict[str, object]]] = {}
    for s_name, s_mask in seg_masks.items():
        m_arr = s_mask.to_numpy(dtype=bool)
        if np.sum(m_arr) >= 20:
            imp = np.mean(np.abs(shap_vals[m_arr]), axis=0)
            top_idx = np.argsort(imp)[::-1][:15]
            seg_shap[s_name] = [
                {"feature": chosen_cols[j], "mean_abs_shap": round(float(imp[j]), 5)}
                for j in top_idx
            ]
    (FINAL_DIR / "shap_summary_segments.json").write_text(
        json.dumps(seg_shap, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 5. Best Model Metadata
    best_meta = {
        "selected_feature_set": chosen_name,
        "selected_features": chosen_cols,
        "n_features": len(chosen_cols),
        "selection_rule_passed_selected_p3": bool(sel_better_temp and sel_better_unseen),
        "model_type": "LGBMRegressor (objective=huber, alpha=1.0)",
        "best_iteration_temporal": int(final_temp_mdl.best_iteration_),
        "hyperparameters": final_temp_mdl.get_params(),
        "random_seed": RANDOM_SEED,
        "input_hashes": {
            "full_parquet_sha256": sha256_file(full_path),
            "dataset_summary_sha256": sha256_file(FEAT_DIR / "dataset_summary.json"),
        },
        "saved_models": [
            "lgbm_huber_final.txt",
            "lgbm_q10.txt",
            "lgbm_q50.txt",
            "lgbm_q90.txt",
        ],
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
    (FINAL_DIR / "best_model_metadata.json").write_text(
        json.dumps(best_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "chosen_feature_set": chosen_name,
        "comparison": comp_df[comp_df["split"] == "test"].to_dict("records"),
        "quantile": quantile_rep,
        "elapsed_seconds": best_meta["elapsed_seconds"],
    }


if __name__ == "__main__":
    res = train_and_evaluate_final()
    print("FINAL DONE in", res["elapsed_seconds"], "s | CHOSEN:", res["chosen_feature_set"])
    print("COMPARISON (TEST):", json.dumps(res["comparison"], indent=2))
    print("QUANTILE:", json.dumps(res["quantile"], indent=2))
