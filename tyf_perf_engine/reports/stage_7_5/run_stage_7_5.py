# -*- coding: utf-8 -*-
"""
tyf_perf_engine/reports/stage_7_5/run_stage_7_5.py
==================================================
Aşama 7.5: Model C Kalibrasyon Analizi (mevcut A/B/C kodlarına dokunmadan).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.linear_model import HuberRegressor

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tyf_perf_engine.backtesting import run_temporal_backtest
from tyf_perf_engine.data_loader import load_race_results
from tyf_perf_engine.data_quality import filter_log_time_outliers
from tyf_perf_engine.development_models import ModelC


def cluster_boot_stats(
    sub: pd.DataFrame,
    y_col: str,
    pred_col: str,
    cluster_col: str = "sporcu_id",
    n_boot: int = 300,
    seed: int = 42,
) -> dict:
    rng = np.random.default_rng(seed)
    clusters = sub[cluster_col].unique()
    n_c = len(clusters)
    grouped = {k: v for k, v in sub.groupby(cluster_col)}

    means, pos_pcts, maes, rmses = [], [], [], []
    for _ in range(n_boot):
        samp = rng.choice(clusters, size=n_c, replace=True)
        bdf = pd.concat([grouped[c] for c in samp], ignore_index=True)
        yp = bdf[pred_col].to_numpy(dtype=float)
        yt = bdf[y_col].to_numpy(dtype=float)
        means.append(float(np.mean(yp)))
        pos_pcts.append(float(np.mean(yp > 0) * 100.0))
        maes.append(float(np.mean(np.abs(yt - yp))))
        rmses.append(float(np.sqrt(np.mean((yt - yp) ** 2))))

    def _s(a):
        return {
            "val": round(float(np.mean(a)), 4),
            "ci_low": round(float(np.percentile(a, 2.5)), 4),
            "ci_high": round(float(np.percentile(a, 97.5)), 4),
        }

    return {"mean": _s(means), "pos_pct": _s(pos_pcts), "mae": _s(maes), "rmse": _s(rmses)}


def main():
    t0 = time.time()
    out_dir = Path(__file__).resolve().parent
    db_path = _REPO_ROOT / "database" / "yuzme_server_copy.db"

    df_raw = load_race_results(db_path=db_path, min_date="2020-01-01", max_date="2026-12-31")
    df_clean = filter_log_time_outliers(df_raw)
    bt = run_temporal_backtest(df_clean)

    ath_eval = bt["ath_eval"]
    common = ath_eval.dropna(subset=["z_0_mean", "score_a", "score_b", "score_c", "fut_z", "t1_z"]).copy()
    slope_f, int_f = np.polyfit(common["t1_z"], common["fut_z"], 1)
    common["fut_resid"] = common["fut_z"] - (int_f + slope_f * common["t1_z"])

    # 10 yüzdelik dilim (D1 = 0-10% en yavaş ... D10 = 90-100% elit)
    common["decile"] = pd.qcut(common["z_0_mean"], q=10, labels=[f"D{i}" for i in range(1, 11)])

    decile_rows = []
    for dec, grp in common.groupby("decile", observed=False):
        row = {
            "decile": str(dec),
            "n": int(len(grp)),
            "z0_mean": round(float(grp["z_0_mean"].mean()), 4),
            "fut_resid_mean": round(float(grp["fut_resid"].mean()), 4),
            "fut_delta_z_mean": round(float(grp["fut_delta_z"].mean()), 4),
        }
        for m, col in [("A", "score_a"), ("B", "score_b"), ("C", "score_c")]:
            st = cluster_boot_stats(grp, "fut_resid", col, cluster_col="sporcu_id", n_boot=300)
            row[f"{m}_mean"] = st["mean"]["val"]
            row[f"{m}_mean_ci"] = [st["mean"]["ci_low"], st["mean"]["ci_high"]]
            row[f"{m}_pos_pct"] = st["pos_pct"]["val"]
            row[f"{m}_mae"] = st["mae"]["val"]
            row[f"{m}_rmse"] = st["rmse"]["val"]
            row[f"{m}_spearman"] = round(float(spearmanr(grp[col], grp["fut_resid"]).statistic), 4)
        decile_rows.append(row)

    # Ek olarak 0-25% ve 90-100% özel inceleme + kulüp kümelemeli CI
    common["special_grp"] = np.where(
        common["z_0_mean"] <= common["z_0_mean"].quantile(0.25),
        "Slowest_25pct",
        np.where(common["z_0_mean"] >= common["z_0_mean"].quantile(0.90), "Elite_10pct", "Middle_65pct"),
    )
    special_analysis = {}
    for sgrp, grp in common.groupby("special_grp"):
        s_entry = {
            "n": int(len(grp)),
            "fut_resid_mean": round(float(grp["fut_resid"].mean()), 4),
            "fut_delta_z_mean": round(float(grp["fut_delta_z"].mean()), 4),
        }
        for m, col in [("A", "score_a"), ("B", "score_b"), ("C", "score_c")]:
            st_ath = cluster_boot_stats(grp, "fut_resid", col, cluster_col="sporcu_id", n_boot=300)
            grp_c = grp.dropna(subset=["latest_kulup_id"])
            st_club = cluster_boot_stats(grp_c, "fut_resid", col, cluster_col="latest_kulup_id", n_boot=300)
            s_entry[m] = {
                "mean": st_ath["mean"],
                "mean_club_ci": [st_club["mean"]["ci_low"], st_club["mean"]["ci_high"]],
                "pos_pct": st_ath["pos_pct"]["val"],
                "mae": st_ath["mae"],
                "rmse": st_ath["rmse"],
                "spearman": round(float(spearmanr(grp[col], grp["fut_resid"]).statistic), 4),
            }
        special_analysis[sgrp] = s_entry

    # 4. Model C elit -0.0429 kök neden analizi
    mc = bt["model_c"]
    root_cause = {
        "model_c_beta_rtm": round(float(mc.beta_rtm_), 4),
        "model_c_beta_0": round(float(mc.beta_0_), 4),
        "elite_actual_fut_resid_mean": special_analysis["Elite_10pct"]["fut_resid_mean"],
        "elite_actual_fut_delta_z_mean": special_analysis["Elite_10pct"]["fut_delta_z_mean"],
        "elite_score_c_vs_fut_resid_bias": round(float((common[common["special_grp"] == "Elite_10pct"]["score_c"] - common[common["special_grp"] == "Elite_10pct"]["fut_resid"]).mean()), 4),
        "elite_score_b_vs_fut_resid_bias": round(float((common[common["special_grp"] == "Elite_10pct"]["score_b"] - common[common["special_grp"] == "Elite_10pct"]["fut_resid"]).mean()), 4),
    }

    # 6. Zaman bazlı sızıntısız kalibrasyon testi:
    # Eğitim: 2023-01-01..2024-12-31 Model C -> 2025 fut_resid üzerine kalibrasyon öğrenilir,
    # Test: 2024-01-01..2025-12-31 Model C -> 2026 fut_resid üzerinde değerlendirilir.
    z_all = bt["z_all"]
    z_23_24 = z_all[(z_all["event_date"] >= "2023-01-01") & (z_all["event_date"] <= "2024-12-31")].copy()
    mc_past = ModelC(n_iter=20)
    ath_c_23_24, _ = mc_past.fit_transform(z_23_24)

    z_24 = z_23_24[z_23_24["event_date"] >= "2024-01-01"].groupby("sporcu_id", as_index=False)["z_perf"].max().rename(columns={"z_perf": "z24"})
    z_23 = z_23_24[z_23_23_mask := (z_23_24["event_date"] <= "2023-12-31")].groupby("sporcu_id", as_index=False)["z_perf"].mean().rename(columns={"z_perf": "z0_23"})
    z_25 = z_all[(z_all["event_date"] >= "2025-01-01") & (z_all["event_date"] <= "2025-12-31")].groupby("sporcu_id", as_index=False)["z_perf"].max().rename(columns={"z_perf": "z25"})

    cal_train = ath_c_23_24.merge(z_23, on="sporcu_id").merge(z_24, on="sporcu_id").merge(z_25, on="sporcu_id")
    s_p, i_p = np.polyfit(cal_train["z24"], cal_train["z25"], 1)
    cal_train["target_resid"] = cal_train["z25"] - (i_p + s_p * cal_train["z24"])

    # Kalibrasyon 1: Afin (a + b * score_c)
    reg_cal1 = HuberRegressor(max_iter=300).fit(cal_train[["score_c"]].to_numpy(), cal_train["target_resid"].to_numpy())
    # Kalibrasyon 2: Baslangıç z_0 ekli (a + b * score_c + c * z0)
    reg_cal2 = HuberRegressor(max_iter=300).fit(cal_train[["score_c", "z0_23"]].to_numpy(), cal_train["target_resid"].to_numpy())

    common["score_c_cal1"] = reg_cal1.predict(common[["score_c"]].to_numpy())
    common["score_c_cal2"] = reg_cal2.predict(common[["score_c", "z_0_mean"]].to_numpy())

    cal_eval = {}
    elite_mask = common["special_grp"] == "Elite_10pct"
    for label, col in [("Uncalibrated_C", "score_c"), ("Cal1_Affine", "score_c_cal1"), ("Cal2_Z0_Adjusted", "score_c_cal2")]:
        yp = common[col].to_numpy(dtype=float)
        yt = common["fut_resid"].to_numpy(dtype=float)
        yp_e = common.loc[elite_mask, col].to_numpy(dtype=float)
        yt_e = common.loc[elite_mask, "fut_resid"].to_numpy(dtype=float)
        cal_eval[label] = {
            "overall_spearman": round(float(spearmanr(yp, yt).statistic), 4),
            "overall_mae": round(float(np.mean(np.abs(yt - yp))), 4),
            "overall_rmse": round(float(np.sqrt(np.mean((yt - yp) ** 2))), 4),
            "overall_bias_vs_z0": round(float(np.corrcoef(common["z_0_mean"], yp)[0, 1]), 4),
            "elite_mean": round(float(np.mean(yp_e)), 4),
            "elite_mae": round(float(np.mean(np.abs(yt_e - yp_e))), 4),
            "elite_rmse": round(float(np.sqrt(np.mean((yt_e - yp_e) ** 2))), 4),
        }

    payload = {
        "elapsed_sec": round(time.time() - t0, 2),
        "n_common": int(len(common)),
        "deciles": decile_rows,
        "special_groups": special_analysis,
        "root_cause": root_cause,
        "calibration_test": cal_eval,
        "cal1_params": {"intercept": round(float(reg_cal1.intercept_), 4), "coef_c": round(float(reg_cal1.coef_[0]), 4)},
        "cal2_params": {"intercept": round(float(reg_cal2.intercept_), 4), "coef_c": round(float(reg_cal2.coef_[0]), 4), "coef_z0": round(float(reg_cal2.coef_[1]), 4)},
    }
    with open(out_dir / "stage_7_5_results.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("STAGE 7.5 COMPLETED in", payload["elapsed_sec"], "s")
    print("\n--- DECILES SUMMARY ---")
    print(pd.DataFrame([{k: v for k, v in r.items() if not k.endswith("_ci")} for r in decile_rows]).to_string(index=False))
    print("\n--- ROOT CAUSE ---")
    print(json.dumps(root_cause, indent=2))
    print("\n--- CALIBRATION TEST (2026 OUT-OF-SAMPLE) ---")
    print(json.dumps(cal_eval, indent=2))


if __name__ == "__main__":
    main()
