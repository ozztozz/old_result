# -*- coding: utf-8 -*-
"""
tyf_perf_engine/reports/audit_stage_3_7/run_audit.py
====================================================
Aşama 3–7 Teknik Denetim ve Doğrulama Betiği:
1. Mevcut kod ile sonuçların birebir yeniden üretimi
2. Data leakage denetimi (2026 sızıntı kontrolü + görülmemiş 2026 müsabakaları)
3. Model A/B/C adil karşılaştırması (aynı sporcu kümesi, yüzdelik dilimler, MAE/RMSE/Spearman)
4. Cluster bootstrap (sporcu ve kulüp kümelemeli güven aralıkları)
5. Kulüp puanlaması (winsorized vs marginal_cap vs log vs sqrt, ranking stability)
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tyf_perf_engine.backtesting import run_temporal_backtest
from tyf_perf_engine.club_scoring import score_clubs
from tyf_perf_engine.data_loader import load_race_results
from tyf_perf_engine.data_quality import filter_log_time_outliers
from tyf_perf_engine.evaluation import evaluate_models


def cluster_bootstrap_metrics(
    df: pd.DataFrame,
    cluster_col: str,
    y_true_col: str,
    pred_cols: list[str],
    z0_col: str,
    n_boot: int = 500,
    seed: int = 42,
) -> dict:
    """Sporcu/kulüp kümesi düzeyinde bootstrap ile Spearman, MAE, RMSE ve bias güven aralıkları."""
    rng = np.random.default_rng(seed)
    clusters = df[cluster_col].unique()
    n_c = len(clusters)
    grouped = {k: v for k, v in df.groupby(cluster_col)}

    out = {}
    for pcol in pred_cols:
        sp_list, mae_list, rmse_list, bias_z0_list = [], [], [], []
        for _ in range(n_boot):
            sampled = rng.choice(clusters, size=n_c, replace=True)
            bdf = pd.concat([grouped[c] for c in sampled], ignore_index=True)
            yt = bdf[y_true_col].to_numpy(dtype=float)
            yp = bdf[pcol].to_numpy(dtype=float)
            z0 = bdf[z0_col].to_numpy(dtype=float)
            sp_list.append(float(spearmanr(yp, yt).statistic))
            mae_list.append(float(np.mean(np.abs(yt - yp))))
            rmse_list.append(float(np.sqrt(np.mean((yt - yp) ** 2))))
            bias_z0_list.append(float(np.corrcoef(z0, yp)[0, 1]))

        def _ci(arr):
            return {
                "mean": round(float(np.mean(arr)), 4),
                "ci_low": round(float(np.percentile(arr, 2.5)), 4),
                "ci_high": round(float(np.percentile(arr, 97.5)), 4),
            }

        out[pcol] = {
            "spearman": _ci(sp_list),
            "mae": _ci(mae_list),
            "rmse": _ci(rmse_list),
            "bias_vs_z0": _ci(bias_z0_list),
        }
    return out


def club_split_half_stability(
    ath_df: pd.DataFrame,
    z_t1: pd.DataFrame,
    weight_mode: str,
    n_splits: int = 100,
    seed: int = 42,
) -> dict:
    """Kulüp içindeki sporcuları iki rastgele yarıya bölerek sıralama kararlılığını (Spearman) ölçer."""
    rng = np.random.default_rng(seed)
    valid_ath = ath_df[ath_df["is_club_evaluable"] & ath_df["latest_kulup_id"].notna() & ath_df["score_b"].notna()].copy()
    # En az 10 sporculu kulüplerde 5+5 yarıya bölme anlamlıdır
    c_sizes = valid_ath.groupby("latest_kulup_id")["sporcu_id"].nunique()
    elig_clubs = set(c_sizes[c_sizes >= 10].index)
    sub_ath = valid_ath[valid_ath["latest_kulup_id"].isin(elig_clubs)].copy()
    sub_z = z_t1[z_t1["kulup_id"].isin(elig_clubs)].copy()

    corrs_eb = []
    corrs_raw = []
    for _ in range(n_splits):
        mask_a = rng.random(len(sub_ath)) < 0.5
        a1 = sub_ath[mask_a]
        a2 = sub_ath[~mask_a]
        c1 = score_clubs(a1, sub_z, score_col="score_b", se_col="se_b", weight_mode=weight_mode)
        c2 = score_clubs(a2, sub_z, score_col="score_b", se_col="se_b", weight_mode=weight_mode)
        m = c1[["kulup_id", "raw_dev_score", "eb_dev_score"]].merge(
            c2[["kulup_id", "raw_dev_score", "eb_dev_score"]],
            on="kulup_id",
            suffixes=("_1", "_2"),
        )
        if len(m) >= 15:
            corrs_raw.append(float(spearmanr(m["raw_dev_score_1"], m["raw_dev_score_2"]).statistic))
            corrs_eb.append(float(spearmanr(m["eb_dev_score_1"], m["eb_dev_score_2"]).statistic))

    return {
        "n_clubs_ge10": len(elig_clubs),
        "raw_split_half_spearman": round(float(np.mean(corrs_raw)), 4) if corrs_raw else None,
        "eb_split_half_spearman": round(float(np.mean(corrs_eb)), 4) if corrs_eb else None,
    }


def main():
    t0 = time.time()
    out_dir = Path(__file__).resolve().parent
    db_path = _REPO_ROOT / "database" / "yuzme_server_copy.db"

    df_raw = load_race_results(db_path=db_path, min_date="2020-01-01", max_date="2026-12-31")
    df_clean = filter_log_time_outliers(df_raw)
    bt = run_temporal_backtest(df_clean)
    metrics = evaluate_models(bt)

    # 1. Data leakage doğrulamaları
    z_all = bt["z_all"]
    z_t1 = bt["z_t1"]
    z_fut = bt["z_future"]
    eval_pairs = bt["eval_pairs"]
    ath_eval = bt["ath_eval"]

    leakage_checks = {
        "norm_train_max_date": str(df_clean[df_clean["event_date"] <= "2024-12-31"]["event_date"].max()),
        "eval_pairs_max_date_0": str(eval_pairs["event_date_0"].max()),
        "eval_pairs_max_date_1": str(eval_pairs["event_date_1"].max()),
        "z_t1_max_date": str(z_t1["event_date"].max()),
        "z_future_min_date": str(z_fut["event_date"].min()),
        "z_future_max_date": str(z_fut["event_date"].max()),
        "model_c_train_events_count": int(len(bt["model_c"].meet_effects_)),
        "unseen_2026_events_count": int(z_fut["event_id"].nunique()),
        "overlap_train_vs_2026_events": int(len(set(bt["model_c"].meet_effects_["event_id"]) & set(z_fut["event_id"]))),
    }

    # 2. Adil A/B/C karşılaştırması (ortak küme)
    common = ath_eval.dropna(subset=["z_0_mean", "score_a", "score_b", "score_c", "fut_z", "t1_z"]).copy()
    slope_f, int_f = np.polyfit(common["t1_z"], common["fut_z"], 1)
    common["fut_resid"] = common["fut_z"] - (int_f + slope_f * common["t1_z"])

    # Yüzdelik dilimlere göre başlangıç seviyesi analizi
    common["z0_pct"] = common["z_0_mean"].rank(pct=True) * 100.0
    common["z0_tier"] = pd.cut(
        common["z0_pct"],
        bins=[0, 25, 50, 75, 90, 100],
        labels=["0-25% (En Yavaş)", "25-50%", "50-75%", "75-90%", "90-100% (Elit)"],
    )
    tier_table = {}
    for tier, grp in common.groupby("z0_tier", observed=False):
        tier_table[str(tier)] = {
            "n": int(len(grp)),
            "mean_a": round(float(grp["score_a"].mean()), 4),
            "mean_b": round(float(grp["score_b"].mean()), 4),
            "mean_c": round(float(grp["score_c"].mean()), 4),
            "pos_pct_a": round(float((grp["score_a"] > 0).mean() * 100), 1),
            "pos_pct_b": round(float((grp["score_b"] > 0).mean() * 100), 1),
            "pos_pct_c": round(float((grp["score_c"] > 0).mean() * 100), 1),
        }

    # Cluster bootstrap (sporcu kümesi, n_boot=500)
    boot_res = cluster_bootstrap_metrics(
        common,
        cluster_col="sporcu_id",
        y_true_col="fut_resid",
        pred_cols=["score_a", "score_b", "score_c"],
        z0_col="z_0_mean",
        n_boot=500,
    )

    # 3. Kulüp puanlaması derin denetimi (winsorized vs marginal_cap vs log vs sqrt)
    club_audit = {}
    for w_mode in ("winsorized", "marginal_cap", "log", "sqrt"):
        cdf = score_clubs(
            ath_eval, z_t1, club_c_df=bt["model_c"].club_effects_,
            score_col="score_b", se_col="se_b", weight_mode=w_mode,
        )
        elig = cdf[cdf["rank_eligible"]]
        small_elig = elig[elig["athlete_count"] <= 10]
        large_elig = elig[elig["athlete_count"] >= 76]
        stab = club_split_half_stability(ath_eval, z_t1, weight_mode=w_mode, n_splits=60)
        club_audit[w_mode] = {
            "total_clubs": int(len(cdf)),
            "rank_eligible_clubs": int(len(elig)),
            "corr_size_vs_raw_all": round(float(spearmanr(cdf["athlete_count"], cdf["raw_dev_score"]).statistic), 4),
            "corr_size_vs_eb_all": round(float(spearmanr(cdf["athlete_count"], cdf["eb_dev_score"]).statistic), 4),
            "corr_size_vs_cons_elig": round(float(spearmanr(elig["athlete_count"], elig["conservative_dev_score"]).statistic), 4),
            "small_elig_n": int(len(small_elig)),
            "small_elig_sd_raw": round(float(small_elig["raw_dev_score"].std()), 4) if len(small_elig) > 1 else None,
            "small_elig_sd_eb": round(float(small_elig["eb_dev_score"].std()), 4) if len(small_elig) > 1 else None,
            "large_elig_n": int(len(large_elig)),
            "large_elig_mean_eb": round(float(large_elig["eb_dev_score"].mean()), 4) if len(large_elig) else None,
            "top10_small_elig_cnt": int((elig.head(10)["athlete_count"] <= 10).sum()),
            "top10_large_elig_cnt": int((elig.head(10)["athlete_count"] >= 76).sum()),
            "split_half_stability": stab,
        }

    audit_payload = {
        "elapsed_sec": round(time.time() - t0, 2),
        "reproduced_metrics": metrics,
        "leakage_checks": leakage_checks,
        "common_cohort_n": int(len(common)),
        "z0_percentile_tiers": tier_table,
        "cluster_bootstrap_500": boot_res,
        "club_audit": club_audit,
    }

    with open(out_dir / "audit_results.json", "w", encoding="utf-8") as f:
        json.dump(audit_payload, f, ensure_ascii=False, indent=2, default=str)

    print("AUDIT COMPLETED in", audit_payload["elapsed_sec"], "s")
    print("\n--- LEAKAGE CHECKS ---")
    print(json.dumps(leakage_checks, indent=2))
    print("\n--- CLUSTER BOOTSTRAP (n_common =", len(common), ") ---")
    print(json.dumps(boot_res, indent=2))
    print("\n--- Z0 PERCENTILE TIERS ---")
    print(json.dumps(tier_table, indent=2, ensure_ascii=False))
    print("\n--- CLUB AUDIT ---")
    print(json.dumps(club_audit, indent=2))


if __name__ == "__main__":
    main()
