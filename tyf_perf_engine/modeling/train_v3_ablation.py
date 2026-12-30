# -*- coding: utf-8 -*-
"""
tyf_perf_engine/modeling/train_v3_ablation.py
=============================================
Optimize v3 Dayanıklılık & 200m Karışık Ablation Testi:
- v2 (P1_P2_Core, 63 öznitelik) vs v3 (P1_P2_Core + P3_Verified_Endurance, 67 öznitelik)
- Üretimdeki v2 dosyalarına ve predict_service.py'ye dokunulmaz.
- Çıktılar tyf_perf_engine/artifacts/v3/ altına kaydedilir.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List, Tuple

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error

from ..build_reference_table_v2 import fit_v2_reference
from ..features.config import ROOT_DIR
from .run_experiments import RANDOM_SEED, compute_metrics
from .train_final_models import P1_P2_CORE_COLS
from .train_v2_ablation import (
    HP_CANDIDATES,
    _apply_v2_reference,
    _fit_lgb_with_params,
    _z_to_sec_vec,
)

FEAT_DIR = ROOT_DIR / "output" / "features"
V3_DIR = ROOT_DIR / "tyf_perf_engine" / "artifacts" / "v3"

P3_ENDURANCE_COLS = [
    "endurance_threshold_regime",
    "age_adjusted_endurance_score",
    "delta_z_im_prev",
    "long_dist_transition_ratio_400_200",
]
V3_FEATURE_COLS = P1_P2_CORE_COLS + P3_ENDURANCE_COLS


def compute_p3_endurance_features(df_sorted: pd.DataFrame, z_vals: np.ndarray) -> pd.DataFrame:
    """
    Her satır için yalnızca date < current_race_date (kesin geçmiş) kayıtlarından
    P3_Verified_Endurance (4 öznitelik) + has_prior_200_400 bayrağını hesaplar.
    """
    n = len(df_sorted)
    age_arr = df_sorted["age_exact"].to_numpy(dtype=np.float64)
    regime = np.where(age_arr < 12.0, 0.0, np.where(age_arr < 13.5, 1.0, 2.0))

    adj_score = np.full(n, np.nan, dtype=np.float64)
    delta_z_im = np.full(n, np.nan, dtype=np.float64)
    ratio_400_200 = np.full(n, np.nan, dtype=np.float64)
    has_prior_200_400 = np.zeros(n, dtype=bool)

    sids = df_sorted["sporcu_id"].to_numpy(dtype=np.int64)
    dates = pd.to_datetime(df_sorted["event_date"]).to_numpy(dtype="datetime64[D]").astype(np.int64)
    stils = df_sorted["stil"].astype(str).to_numpy()
    dists = df_sorted["mesafe"].to_numpy(dtype=np.int32)
    secs = df_sorted["derece_saniye"].to_numpy(dtype=np.float64)

    # Stil kodları: free=0, back=1, breast=2, fly=3, medley=4
    stil_map = {"free": 0, "back": 1, "breast": 2, "fly": 3, "medley": 4}
    stil_code = np.array([stil_map.get(s, -1) for s in stils], dtype=np.int8)

    # Sporcu sınırlarını bul (df_sorted sporcu_id, event_date, result_id sıralı olmalı)
    _, split_idx = np.unique(sids, return_index=True)
    split_idx = np.sort(split_idx)
    ends = np.append(split_idx[1:], n)

    for start, end in zip(split_idx, ends):
        # Geçmiş birikimli durumlar (yalnızca gün değiştiğinde güncellenir -> date < cur_date garantisi)
        best_50_z = [-np.inf, -np.inf, -np.inf, -np.inf]  # free, back, breast, fly
        best_200im_z = -np.inf
        pb_200_sec = [np.inf, np.inf, np.inf, np.inf, np.inf]
        pb_400_sec = [np.inf, np.inf, np.inf, np.inf, np.inf]
        z_50_list: List[float] = []
        z_le100_list: List[float] = []
        z_ge100_list: List[float] = []
        z_ge200_list: List[float] = []
        prior_200_400_any = False

        day_start = start
        while day_start < end:
            cur_d = dates[day_start]
            day_end = day_start + 1
            while day_end < end and dates[day_end] == cur_d:
                day_end += 1

            # Aynı gün içindeki tüm yarışlar için geçmişten (0..day_start-1) hesapla
            med_50 = float(np.median(z_50_list)) if z_50_list else np.nan
            med_le100 = float(np.median(z_le100_list)) if z_le100_list else np.nan
            med_ge100 = float(np.median(z_ge100_list)) if z_ge100_list else np.nan
            med_ge200 = float(np.median(z_ge200_list)) if z_ge200_list else np.nan

            valid_50_styles = [v for v in best_50_z if np.isfinite(v)]
            if np.isfinite(best_200im_z) and len(valid_50_styles) >= 3:
                d_im_val = best_200im_z - float(np.mean(valid_50_styles))
            else:
                d_im_val = np.nan

            for idx in range(day_start, day_end):
                reg = regime[idx]
                if reg == 0.0 and np.isfinite(med_50) and np.isfinite(med_ge100):
                    adj_score[idx] = med_50 - med_ge100
                elif reg == 1.0 and np.isfinite(med_50) and np.isfinite(med_ge200):
                    adj_score[idx] = med_50 - med_ge200
                elif reg == 2.0 and np.isfinite(med_le100) and np.isfinite(med_ge200):
                    adj_score[idx] = med_le100 - med_ge200

                delta_z_im[idx] = d_im_val
                has_prior_200_400[idx] = prior_200_400_any

                sc_i = int(stil_code[idx])
                if 0 <= sc_i <= 4:
                    b2 = pb_200_sec[sc_i]
                    b4 = pb_400_sec[sc_i]
                    if np.isfinite(b2) and np.isfinite(b4) and b2 > 0:
                        ratio_400_200[idx] = b4 / b2

            # Gün bitince bu günün yarışlarını geçmişe ekle
            for idx in range(day_start, day_end):
                zv = float(z_vals[idx])
                di = int(dists[idx])
                sc_i = int(stil_code[idx])
                sec_i = float(secs[idx])

                if np.isfinite(zv):
                    if di == 50:
                        z_50_list.append(zv)
                        if 0 <= sc_i <= 3 and zv > best_50_z[sc_i]:
                            best_50_z[sc_i] = zv
                    if di <= 100:
                        z_le100_list.append(zv)
                    if di >= 100:
                        z_ge100_list.append(zv)
                    if di >= 200:
                        z_ge200_list.append(zv)
                    if sc_i == 4 and di == 200 and zv > best_200im_z:
                        best_200im_z = zv

                if di in (200, 400):
                    prior_200_400_any = True
                if 0 <= sc_i <= 4 and np.isfinite(sec_i) and sec_i > 0:
                    if di == 200 and sec_i < pb_200_sec[sc_i]:
                        pb_200_sec[sc_i] = sec_i
                    elif di == 400 and sec_i < pb_400_sec[sc_i]:
                        pb_400_sec[sc_i] = sec_i

            day_start = day_end

    return pd.DataFrame({
        "endurance_threshold_regime": regime,
        "age_adjusted_endurance_score": adj_score,
        "delta_z_im_prev": delta_z_im,
        "long_dist_transition_ratio_400_200": ratio_400_200,
        "_has_prior_200_400": has_prior_200_400,
    }, index=df_sorted.index)


def _eval_slice(
    name: str,
    proto: str,
    group_dim: str,
    group_val: str,
    mask: np.ndarray,
    y_te: np.ndarray,
    y_pred: np.ndarray,
    sec_te: np.ndarray,
    sec_pred: np.ndarray,
    in_cqr: np.ndarray,
    bw_sec: np.ndarray,
) -> Dict[str, object]:
    n = int(mask.sum())
    if n == 0:
        return {
            "model": name, "protocol": proto, "group_dim": group_dim, "group_val": group_val,
            "n": 0, "mae_z": np.nan, "rmse_z": np.nan, "mae_sec": np.nan, "rmse_sec": np.nan,
            "cqr_cov": np.nan, "cqr_width_sec": np.nan,
        }
    mz = compute_metrics(y_te[mask], y_pred[mask])
    mae_s = float(mean_absolute_error(sec_te[mask], sec_pred[mask]))
    rmse_s = float(np.sqrt(mean_squared_error(sec_te[mask], sec_pred[mask])))
    return {
        "model": name,
        "protocol": proto,
        "group_dim": group_dim,
        "group_val": group_val,
        "n": n,
        "mae_z": mz["mae"],
        "rmse_z": mz["rmse"],
        "mae_sec": round(mae_s, 3),
        "rmse_sec": round(rmse_s, 3),
        "cqr_cov": round(float(np.mean(in_cqr[mask])), 4),
        "cqr_width_sec": round(float(np.mean(bw_sec[mask])), 2),
    }


def run_v3_ablation() -> None:
    t0 = time.time()
    V3_DIR.mkdir(parents=True, exist_ok=True)
    full_df = pd.read_parquet(FEAT_DIR / "features_50m_7_20_full.parquet")
    full_df["year"] = pd.to_datetime(full_df["event_date"]).dt.year
    full_df = full_df.sort_values(["sporcu_id", "event_date", "result_id"]).reset_index(drop=True)

    all_rows: List[Dict[str, object]] = []
    fi_df_out: pd.DataFrame | None = None

    for proto_name, split_col, test_label in (
        ("Temporal", "split_temporal", "test"),
        ("Unseen_Athlete", "split_unseen_athlete", "test_unseen"),
    ):
        tr_m = (full_df[split_col] == "train").to_numpy()
        va_m = (full_df[split_col] == "val").to_numpy()
        te_m = (full_df[split_col] == test_label).to_numpy()

        ref_v2, curve_v2 = fit_v2_reference(full_df.loc[tr_m])
        app_v2 = _apply_v2_reference(full_df, ref_v2, curve_v2)

        z_all = app_v2["z_v2"].to_numpy(dtype=np.float64)
        p3_df = compute_p3_endurance_features(full_df, z_all)
        work_df = pd.concat([full_df, p3_df], axis=1)

        y_tr = z_all[tr_m]
        y_va = z_all[va_m]
        y_te = z_all[te_m]

        mu_te = app_v2.loc[te_m, "mu_v2"].to_numpy(dtype=np.float64)
        scf_te = app_v2.loc[te_m, "sc_f_v2"].to_numpy(dtype=np.float64)
        scs_te = app_v2.loc[te_m, "sc_s_v2"].to_numpy(dtype=np.float64)
        sec_te = work_df.loc[te_m, "derece_saniye"].to_numpy(dtype=np.float64)

        te_dist = work_df.loc[te_m, "mesafe"].to_numpy(dtype=int)
        te_age = work_df.loc[te_m, "age_exact"].to_numpy(dtype=float)
        te_no_200_400 = (~work_df.loc[te_m, "_has_prior_200_400"].to_numpy(dtype=bool)) & (
            work_df.loc[te_m, "delta_z_im_prev"].notna().to_numpy(dtype=bool)
        ) & (te_dist >= 200)

        for model_label, feat_cols in (("v2_core63", P1_P2_CORE_COLS), ("v3_endurance67", V3_FEATURE_COLS)):
            X_tr = work_df.loc[tr_m, feat_cols]
            X_va = work_df.loc[va_m, feat_cols]
            X_te = work_df.loc[te_m, feat_cols]

            best_hp = HP_CANDIDATES[0]
            best_val_mae = 1e9
            best_mdl = None
            for hp in HP_CANDIDATES:
                cand = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, hp, objective="huber", alpha=1.0)
                v_mae = float(mean_absolute_error(y_va, cand.predict(X_va)))
                if v_mae < best_val_mae:
                    best_val_mae = v_mae
                    best_hp = hp
                    best_mdl = cand

            p_te = best_mdl.predict(X_te)
            sec_pred = _z_to_sec_vec(p_te, mu_te, scf_te, scs_te)

            m_q10 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, best_hp, objective="quantile", alpha=0.10)
            m_q50 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, best_hp, objective="quantile", alpha=0.50)
            m_q90 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, best_hp, objective="quantile", alpha=0.90)

            va_q10, va_q90 = m_q10.predict(X_va), m_q90.predict(X_va)
            va_lo, va_hi = np.minimum(va_q10, va_q90), np.maximum(va_q10, va_q90)
            cqr_scores = np.maximum(va_lo - y_va, y_va - va_hi)
            cqr_delta = float(np.quantile(cqr_scores, min(0.99, 0.80 * (1.0 + 1.0 / len(y_va)))))

            te_q10, te_q90 = m_q10.predict(X_te), m_q90.predict(X_te)
            te_lo = np.minimum(te_q10, te_q90) - cqr_delta
            te_hi = np.maximum(te_q10, te_q90) + cqr_delta
            in_cqr = (y_te >= te_lo) & (y_te <= te_hi)
            bw_sec = _z_to_sec_vec(te_lo, mu_te, scf_te, scs_te) - _z_to_sec_vec(te_hi, mu_te, scf_te, scs_te)

            if proto_name == "Temporal" and model_label == "v3_endurance67":
                best_mdl.booster_.save_model(str(V3_DIR / "lgbm_huber_v3.txt"))
                m_q10.booster_.save_model(str(V3_DIR / "lgbm_q10_v3.txt"))
                m_q50.booster_.save_model(str(V3_DIR / "lgbm_q50_v3.txt"))
                m_q90.booster_.save_model(str(V3_DIR / "lgbm_q90_v3.txt"))

                gains = best_mdl.booster_.feature_importance(importance_type="gain")
                fi = pd.DataFrame({"feature": feat_cols, "gain": gains}).sort_values("gain", ascending=False).reset_index(drop=True)
                fi["rank"] = np.arange(1, len(fi) + 1)
                fi["gain_share_pct"] = 100.0 * fi["gain"] / fi["gain"].sum()
                fi_df_out = fi
                fi.to_csv(V3_DIR / "v3_feature_importance.csv", index=False)

            # 1. Genel
            all_rows.append(_eval_slice(model_label, proto_name, "ALL", "ALL", np.ones(len(y_te), dtype=bool), y_te, p_te, sec_te, sec_pred, in_cqr, bw_sec))
            # 2. Mesafe kırılımı
            for d_lbl, d_mask in (
                ("50m-100m", np.isin(te_dist, [50, 100])),
                ("200m", te_dist == 200),
                ("400m", te_dist == 400),
                ("800m-1500m", np.isin(te_dist, [800, 1500])),
            ):
                all_rows.append(_eval_slice(model_label, proto_name, "distance", d_lbl, d_mask, y_te, p_te, sec_te, sec_pred, in_cqr, bw_sec))
            # 3. Yaş kırılımı
            for a_lbl, a_mask in (
                ("< 12.0", te_age < 12.0),
                ("12.0-13.5", (te_age >= 12.0) & (te_age < 13.5)),
                (">= 13.5", te_age >= 13.5),
            ):
                all_rows.append(_eval_slice(model_label, proto_name, "age_band", a_lbl, a_mask, y_te, p_te, sec_te, sec_pred, in_cqr, bw_sec))
            # 4. Soğuk Başlangıç / Vekil Gücü Testi
            all_rows.append(_eval_slice(model_label, proto_name, "cold_start_proxy", "no_prior_200_400_with_delta_z_im_ge200m", te_no_200_400, y_te, p_te, sec_te, sec_pred, in_cqr, bw_sec))

    rep_df = pd.DataFrame(all_rows)
    rep_df.to_csv(V3_DIR / "v3_ablation_report.csv", index=False)

    print(f"=== V3 Ablation Tamamlandı ({time.time() - t0:.1f}s) ===")
    print(rep_df.to_string(index=False))
    if fi_df_out is not None:
        print("\n=== P3_Verified_Endurance Feature Importance (Gain) ===")
        print(fi_df_out[fi_df_out["feature"].isin(P3_ENDURANCE_COLS)].to_string(index=False))


if __name__ == "__main__":
    run_v3_ablation()
