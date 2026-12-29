# -*- coding: utf-8 -*-
"""
tyf_perf_engine/modeling/train_v2_ablation.py
=============================================
TYF Performans Modeli v2 Yeniden Eğitim ve İyileştirme Hattı:
- v1_baseline (raporlama referansı)
- v2_core_dedup (63 öznitelik, sporcu-tekilleştirilmiş v2 referans + CQR + HP arama)
- v2_tier_aware_gap (tier_1_elit için PIT baraj + kademeli gap uzman modeli)

Tüm çıktılar `tyf_perf_engine/artifacts/v2/` altına yazılır.
"""

from __future__ import annotations

import json
import time
from typing import Dict, List, Tuple

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error

from ..build_reference_table import age_features
from ..build_reference_table_v2 import (
    V2_DIR,
    fit_v2_reference,
    load_point_in_time_milli_rules,
    lookup_pit_milli_log_perf,
)
from ..features.config import ROOT_DIR
from .run_experiments import RANDOM_SEED, _build_segments, compute_metrics
from .train_final_models import P1_P2_CORE_COLS

FEAT_DIR = ROOT_DIR / "output" / "features"
V1_FINAL_DIR = ROOT_DIR / "output" / "models" / "final"

ELIT_EXTRA_COLS = [
    "gap_to_p10_v2",
    "gap_to_p05_v2",
    "gap_to_p01_v2",
    "gap_to_milli_takim_pit",
]
ELIT_FEATURE_COLS = P1_P2_CORE_COLS + ELIT_EXTRA_COLS

HP_CANDIDATES = [
    {"num_leaves": 63, "min_child_samples": 50, "learning_rate": 0.05, "colsample_bytree": 0.80, "reg_alpha": 0.0, "reg_lambda": 0.0},
    {"num_leaves": 63, "min_child_samples": 80, "learning_rate": 0.04, "colsample_bytree": 0.75, "reg_alpha": 0.2, "reg_lambda": 2.0},
    {"num_leaves": 95, "min_child_samples": 100, "learning_rate": 0.03, "colsample_bytree": 0.75, "reg_alpha": 0.5, "reg_lambda": 2.0},
    {"num_leaves": 48, "min_child_samples": 60, "learning_rate": 0.05, "colsample_bytree": 0.85, "reg_alpha": 0.1, "reg_lambda": 1.0},
]


def _apply_v2_reference(
    df: pd.DataFrame,
    ref_v2: pd.DataFrame,
    curve_params: Dict[str, Dict[str, float]],
) -> pd.DataFrame:
    merged = df[["cinsiyet", "stil", "mesafe", "age_int", "age_exact", "log_perf"]].merge(
        ref_v2, on=["cinsiyet", "stil", "mesafe", "age_int"], how="left"
    )
    n = len(merged)
    mu = np.empty(n, dtype=np.float64)
    sc_f = np.empty(n, dtype=np.float64)
    sc_s = np.empty(n, dtype=np.float64)

    n_ath = merged["n_athletes"].fillna(0).to_numpy(dtype=int)
    use_cell = n_ath >= 30

    mu[use_cell] = merged.loc[use_cell, "mu_log_perf"].to_numpy(dtype=np.float64)
    sc_f[use_cell] = merged.loc[use_cell, "scale_fast"].to_numpy(dtype=np.float64)
    sc_s[use_cell] = merged.loc[use_cell, "scale_slow"].to_numpy(dtype=np.float64)

    fb = ~use_cell
    if fb.any():
        X_all = age_features(merged["age_exact"].to_numpy(dtype=np.float64))
        for (g_c, st, dist), idx in merged.loc[fb].groupby(["cinsiyet", "stil", "mesafe"]).groups.items():
            pos = merged.index.get_indexer(idx)
            cp = curve_params.get(f"{g_c}|{st}|{dist}")
            if cp is not None:
                Xf = X_all[pos]
                mu[pos] = cp["intercept"] + cp["coef_ac"] * Xf[:, 0] + cp["coef_ac2"] * Xf[:, 1] + cp["coef_tanh"] * Xf[:, 2]
                sc_f[pos] = cp["scale_fast"]
                sc_s[pos] = cp["scale_slow"]
            else:
                mu[pos] = float(merged["log_perf"].median())
                sc_f[pos] = 0.12
                sc_s[pos] = 0.12

    lp = merged["log_perf"].to_numpy(dtype=np.float64)
    diff = lp - mu
    z_v2 = np.where(diff >= 0.0, diff / sc_f, diff / sc_s)

    return pd.DataFrame({
        "z_v2": z_v2,
        "mu_v2": mu,
        "sc_f_v2": sc_f,
        "sc_s_v2": sc_s,
        "p10_lp": merged["p10_log_perf"].to_numpy(dtype=np.float64),
        "p05_lp": merged["p05_log_perf"].to_numpy(dtype=np.float64),
        "p01_lp": merged["p01_log_perf"].to_numpy(dtype=np.float64),
    }, index=df.index)


def _z_to_sec_vec(z_arr: np.ndarray, mu: np.ndarray, sc_f: np.ndarray, sc_s: np.ndarray) -> np.ndarray:
    sc = np.where(z_arr >= 0.0, sc_f, sc_s)
    return np.exp(-(mu + z_arr * sc))


def _fit_lgb_with_params(
    X_tr: pd.DataFrame,
    y_tr: np.ndarray,
    X_va: pd.DataFrame,
    y_va: np.ndarray,
    hp: Dict[str, object],
    objective: str = "huber",
    alpha: float = 1.0,
) -> lgb.LGBMRegressor:
    mdl = lgb.LGBMRegressor(
        objective=objective,
        alpha=alpha,
        n_estimators=1500,
        subsample=0.8,
        subsample_freq=1,
        random_state=RANDOM_SEED,
        n_jobs=-1,
        verbose=-1,
        **hp,
    )
    mdl.fit(
        X_tr, y_tr,
        eval_set=[(X_va, y_va)],
        callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)],
    )
    return mdl


def run_v2_ablation() -> Dict[str, object]:
    t0 = time.time()
    V2_DIR.mkdir(parents=True, exist_ok=True)
    full_df = pd.read_parquet(FEAT_DIR / "features_50m_7_20_full.parquet")
    full_df["year"] = pd.to_datetime(full_df["event_date"]).dt.year
    pit_rules = load_point_in_time_milli_rules()

    report_rows: List[Dict[str, object]] = []

    # 1. v1_baseline metriklerini mevcut v1 artifaktlarından (dokunmadan) oku
    v1_comp = pd.read_csv(V1_FINAL_DIR / "final_model_comparison.csv")
    v1_seg = pd.read_csv(V1_FINAL_DIR / "final_segment_error_report.csv")
    v1_q = json.loads((V1_FINAL_DIR / "quantile_coverage_report.json").read_text(encoding="utf-8"))
    for proto_c, proto_s in (("Temporal", "Temporal_Test"), ("Unseen_Athlete", "Unseen_Athlete_Test")):
        r_all = v1_comp[(v1_comp["feature_set"] == "P1_P2_Core") & (v1_comp["protocol"] == proto_c) & (v1_comp["split"] == "test")].iloc[0]
        report_rows.append({
            "model_name": "v1_baseline",
            "protocol": proto_c,
            "segment": "ALL",
            "n": int(r_all["n"]),
            "mae": float(r_all["mae"]),
            "rmse": float(r_all["rmse"]),
            "r2": float(r_all["r2"]),
            "spearman": float(r_all["spearman"]),
            "cqr_coverage_80": v1_q["conformalized_cqr"]["coverage_80pct"] if proto_c == "Temporal" else np.nan,
            "cqr_mean_width_sec": np.nan,
        })
        for t_val in ("tier_1_elit", "tier_2_gelisen_rekabetci", "tier_3_taban"):
            rs = v1_seg[(v1_seg["protocol"] == proto_s) & (v1_seg["segment_dim"] == "sporcu_seviyesi") & (v1_seg["segment_val"] == t_val)].iloc[0]
            cov_seg = v1_q["by_sporcu_seviyesi"][t_val]["cqr_coverage_80pct"] if proto_c == "Temporal" else np.nan
            report_rows.append({
                "model_name": "v1_baseline",
                "protocol": proto_c,
                "segment": t_val,
                "n": int(rs["n"]),
                "mae": float(rs["mae"]),
                "rmse": float(rs["rmse"]),
                "r2": float(rs["r2"]),
                "spearman": float(rs["spearman"]),
                "cqr_coverage_80": cov_seg,
                "cqr_mean_width_sec": np.nan,
            })

    best_hp_temporal = HP_CANDIDATES[0]
    saved_models = {}

    for proto_name, split_col, test_label in (
        ("Temporal", "split_temporal", "test"),
        ("Unseen_Athlete", "split_unseen_athlete", "test_unseen"),
    ):
        tr_m = full_df[split_col] == "train"
        va_m = full_df[split_col] == "val"
        te_m = full_df[split_col] == test_label

        # Fold-bazlı sızıntısız v2 referans
        ref_v2, curve_v2 = fit_v2_reference(full_df.loc[tr_m])
        app_v2 = _apply_v2_reference(full_df, ref_v2, curve_v2)

        y_tr = app_v2.loc[tr_m, "z_v2"].to_numpy(dtype=np.float64)
        y_va = app_v2.loc[va_m, "z_v2"].to_numpy(dtype=np.float64)
        y_te = app_v2.loc[te_m, "z_v2"].to_numpy(dtype=np.float64)

        X_tr_63 = full_df.loc[tr_m, P1_P2_CORE_COLS]
        X_va_63 = full_df.loc[va_m, P1_P2_CORE_COLS]
        X_te_63 = full_df.loc[te_m, P1_P2_CORE_COLS]

        # Hafif validasyon içi hiperparametre seçimi
        best_hp = HP_CANDIDATES[0]
        best_val_mae = 1e9
        best_core_mdl = None
        for hp in HP_CANDIDATES:
            m_cand = _fit_lgb_with_params(X_tr_63, y_tr, X_va_63, y_va, hp, objective="huber", alpha=1.0)
            v_mae = float(mean_absolute_error(y_va, m_cand.predict(X_va_63)))
            if v_mae < best_val_mae:
                best_val_mae = v_mae
                best_hp = hp
                best_core_mdl = m_cand

        if proto_name == "Temporal":
            best_hp_temporal = best_hp
            saved_models["lgbm_huber_v2"] = best_core_mdl

        p_te_core = best_core_mdl.predict(X_te_63)

        # Quantile (q10, q50, q90) + CQR
        m_q10 = _fit_lgb_with_params(X_tr_63, y_tr, X_va_63, y_va, best_hp, objective="quantile", alpha=0.10)
        m_q50 = _fit_lgb_with_params(X_tr_63, y_tr, X_va_63, y_va, best_hp, objective="quantile", alpha=0.50)
        m_q90 = _fit_lgb_with_params(X_tr_63, y_tr, X_va_63, y_va, best_hp, objective="quantile", alpha=0.90)
        if proto_name == "Temporal":
            saved_models["lgbm_q10_v2"] = m_q10
            saved_models["lgbm_q50_v2"] = m_q50
            saved_models["lgbm_q90_v2"] = m_q90

        va_q10 = m_q10.predict(X_va_63)
        va_q90 = m_q90.predict(X_va_63)
        va_lo = np.minimum(va_q10, va_q90)
        va_hi = np.maximum(va_q10, va_q90)
        cqr_scores = np.maximum(va_lo - y_va, y_va - va_hi)
        cqr_delta = float(np.quantile(cqr_scores, min(0.99, 0.80 * (1.0 + 1.0 / len(y_va)))))

        te_q10 = m_q10.predict(X_te_63)
        te_q90 = m_q90.predict(X_te_63)
        te_lo = np.minimum(te_q10, te_q90) - cqr_delta
        te_hi = np.maximum(te_q10, te_q90) + cqr_delta

        mu_te = app_v2.loc[te_m, "mu_v2"].to_numpy(dtype=np.float64)
        scf_te = app_v2.loc[te_m, "sc_f_v2"].to_numpy(dtype=np.float64)
        scs_te = app_v2.loc[te_m, "sc_s_v2"].to_numpy(dtype=np.float64)

        sec_lo = _z_to_sec_vec(te_hi, mu_te, scf_te, scs_te)
        sec_hi = _z_to_sec_vec(te_lo, mu_te, scf_te, scs_te)
        bw_sec = sec_hi - sec_lo
        in_cqr = (y_te >= te_lo) & (y_te <= te_hi)

        te_frame = full_df.loc[te_m].copy()
        te_segs = _build_segments(te_frame)

        def _append_model_rows(m_name: str, y_pred_arr: np.ndarray) -> None:
            m_all = compute_metrics(y_te, y_pred_arr)
            report_rows.append({
                "model_name": m_name,
                "protocol": proto_name,
                "segment": "ALL",
                "n": m_all["n"],
                "mae": m_all["mae"],
                "rmse": m_all["rmse"],
                "r2": m_all["r2"],
                "spearman": m_all["spearman"],
                "cqr_coverage_80": round(float(np.mean(in_cqr)), 4),
                "cqr_mean_width_sec": round(float(np.mean(bw_sec)), 2),
            })
            for t_val in ("tier_1_elit", "tier_2_gelisen_rekabetci", "tier_3_taban"):
                pos = (te_segs["sporcu_seviyesi"] == t_val).to_numpy(dtype=bool)
                ms = compute_metrics(y_te[pos], y_pred_arr[pos])
                report_rows.append({
                    "model_name": m_name,
                    "protocol": proto_name,
                    "segment": t_val,
                    "n": ms["n"],
                    "mae": ms["mae"],
                    "rmse": ms["rmse"],
                    "r2": ms["r2"],
                    "spearman": ms["spearman"],
                    "cqr_coverage_80": round(float(np.mean(in_cqr[pos])), 4),
                    "cqr_mean_width_sec": round(float(np.mean(bw_sec[pos])), 2),
                })

        _append_model_rows("v2_core_dedup", p_te_core)

        # 3. v2_tier_aware_gap: tier_1_elit için PIT baraj + kademeli gap uzman modeli
        # Hızlı PIT milli_takim_lp eşlemesi (event_date <= valid_from)
        pit_cache: Dict[Tuple[str, str, int, int, str], float] = {}
        c_arr = full_df["cinsiyet"].to_numpy()
        s_arr = full_df["stil"].to_numpy()
        d_arr = full_df["mesafe"].to_numpy(dtype=int)
        a_arr = full_df["age_int"].to_numpy(dtype=int)
        ed_arr = full_df["event_date"].astype(str).to_numpy()
        milli_lp_arr = np.full(len(full_df), np.nan, dtype=np.float64)

        for idx_i in range(len(full_df)):
            k_full = (str(c_arr[idx_i]), str(s_arr[idx_i]), int(d_arr[idx_i]), int(a_arr[idx_i]), ed_arr[idx_i])
            val = pit_cache.get(k_full)
            if val is None and k_full not in pit_cache:
                res_pit = lookup_pit_milli_log_perf(pit_rules, k_full[:4], k_full[4])
                val = res_pit[0] if res_pit is not None else np.nan
                pit_cache[k_full] = val
            milli_lp_arr[idx_i] = val

        mu_all = app_v2["mu_v2"].to_numpy(dtype=np.float64)
        scf_all = app_v2["sc_f_v2"].to_numpy(dtype=np.float64)
        scs_all = app_v2["sc_s_v2"].to_numpy(dtype=np.float64)

        def _lp_to_z_vec(lp_arr: np.ndarray) -> np.ndarray:
            d = lp_arr - mu_all
            return np.where(d >= 0.0, d / scf_all, d / scs_all)

        cur_z = full_df["top3_mean_z_prev"].to_numpy(dtype=np.float64)
        elit_df = full_df[P1_P2_CORE_COLS].copy()
        elit_df["gap_to_p10_v2"] = cur_z - _lp_to_z_vec(app_v2["p10_lp"].to_numpy(dtype=np.float64))
        elit_df["gap_to_p05_v2"] = cur_z - _lp_to_z_vec(app_v2["p05_lp"].to_numpy(dtype=np.float64))
        elit_df["gap_to_p01_v2"] = cur_z - _lp_to_z_vec(app_v2["p01_lp"].to_numpy(dtype=np.float64))
        elit_df["gap_to_milli_takim_pit"] = cur_z - _lp_to_z_vec(milli_lp_arr)

        is_elit = (full_df["athlete_tier_prev"].fillna(-1) >= 9).to_numpy(dtype=bool)
        tr_el = tr_m.to_numpy() & is_elit
        va_el = va_m.to_numpy() & is_elit
        te_el_local = (te_segs["sporcu_seviyesi"] == "tier_1_elit").to_numpy(dtype=bool)

        m_elit = _fit_lgb_with_params(
            elit_df.loc[tr_el, ELIT_FEATURE_COLS], app_v2.loc[tr_el, "z_v2"].to_numpy(dtype=np.float64),
            elit_df.loc[va_el, ELIT_FEATURE_COLS], app_v2.loc[va_el, "z_v2"].to_numpy(dtype=np.float64),
            best_hp, objective="huber", alpha=1.0,
        )
        if proto_name == "Temporal":
            saved_models["lgbm_huber_elit_v2"] = m_elit

        p_te_tier_aware = p_te_core.copy()
        p_te_tier_aware[te_el_local] = m_elit.predict(elit_df.loc[te_m].loc[te_el_local, ELIT_FEATURE_COLS])
        _append_model_rows("v2_tier_aware_gap", p_te_tier_aware)

    # Çıktıları kaydet
    rep_df = pd.DataFrame(report_rows)
    rep_df.to_csv(V2_DIR / "v2_ablation_report.csv", index=False, encoding="utf-8-sig")

    for m_key, mdl in saved_models.items():
        mdl.booster_.save_model(str(V2_DIR / f"{m_key}.txt"))

    meta_v2 = {
        "best_hyperparameters": best_hp_temporal,
        "random_seed": RANDOM_SEED,
        "core_features_count": len(P1_P2_CORE_COLS),
        "elit_specialist_features_count": len(ELIT_FEATURE_COLS),
        "elapsed_seconds": round(time.time() - t0, 2),
    }
    (V2_DIR / "v2_metadata.json").write_text(json.dumps(meta_v2, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"elapsed_seconds": meta_v2["elapsed_seconds"], "best_hp": best_hp_temporal, "report": report_rows}


if __name__ == "__main__":
    res = run_v2_ablation()
    print("DONE in", res["elapsed_seconds"], "s | BEST HP:", res["best_hp"])
    print(pd.DataFrame(res["report"]).to_string(index=False))
