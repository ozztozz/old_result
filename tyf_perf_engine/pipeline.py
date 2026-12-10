# -*- coding: utf-8 -*-
"""
pipeline.py
===========
TYF Yüzme Performans ve Gelişim Değerlendirme Motoru — Üretim Pipeline'ı.

`yuzme_server_copy.db` üzerinden salt-okunur modda:
1. Veriyi yükler ve MAD aykırı değer temizliği yapar.
2. Sürekli yaş normlarını öğrenir (`PerformanceNormalizer`).
3. Model A + Model B (EB çiftli) ve Model C (Hiyerarşik Sporcu + Kulüp + Müsabaka)
   modellerini çalıştırır.
4. Sporcu ve Kulüp (`okul_mu = 0`, `Ferdi` hariç) gelişim puanlarını, güven
   aralıklarını ve yeterlilik etiketlerini JSON/CSV olarak üretir.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor

from .athlete_scoring import score_athletes_quarterly, score_athletes_summary
from .club_scoring import WeightMode, score_clubs
from .data_loader import DEFAULT_DB_PATH, load_race_results
from .data_quality import compute_coverage_summary, filter_log_time_outliers
from .development_models import ModelA, ModelB, ModelC, build_longitudinal_pairs
from .performance_normalizer import PerformanceNormalizer


def _fit_and_score_gender(
    z_g: pd.DataFrame,
    norm_end: str,
    eval_t0_start: str,
    eval_t0_end: str,
    eval_t1_start: str,
    eval_t1_end: str,
) -> Dict[str, object]:
    """Tek bir cinsiyet ('F' veya 'M') için Model A, B, C ve Cal1 adımlarını bağımsız çalıştırır."""
    train_pairs = build_longitudinal_pairs(
        z_g[z_g["event_date"] <= norm_end],
        t0_start="2024-01-01",
        t0_end="2024-12-31",
        t1_start="2025-01-01",
        t1_end="2025-12-31",
    )
    model_a = ModelA().fit(train_pairs)
    train_ath_a = model_a.aggregate_athletes(model_a.score_pairs(train_pairs))
    model_b = ModelB().fit(train_ath_a, within_var=model_a.within_var_)

    # Cal1 ölçekleme katsayıları (2023-2024 -> 2025, sızıntısız, cinsiyete özel)
    z_23_24 = z_g[(z_g["event_date"] >= "2023-01-01") & (z_g["event_date"] <= "2024-12-31")].copy()
    mc_cal = ModelC(n_iter=18)
    ath_c_past, _ = mc_cal.fit_transform(z_23_24)
    z_24_best = (
        z_23_24[z_23_24["event_date"] >= "2024-01-01"]
        .groupby("sporcu_id", as_index=False)["z_perf"]
        .max()
        .rename(columns={"z_perf": "z24"})
    )
    z_25_best = (
        z_g[(z_g["event_date"] >= "2025-01-01") & (z_g["event_date"] <= "2025-12-31")]
        .groupby("sporcu_id", as_index=False)["z_perf"]
        .max()
        .rename(columns={"z_perf": "z25"})
    )
    cal_df = ath_c_past.merge(z_24_best, on="sporcu_id").merge(z_25_best, on="sporcu_id")
    cal1_intercept, cal1_coef = 0.0, 1.0
    if len(cal_df) >= 100:
        s_p, i_p = np.polyfit(cal_df["z24"], cal_df["z25"], 1)
        cal_df["target_resid"] = cal_df["z25"] - (i_p + s_p * cal_df["z24"])
        reg_cal = HuberRegressor(max_iter=300).fit(
            cal_df[["score_c"]].to_numpy(), cal_df["target_resid"].to_numpy()
        )
        cal1_intercept = float(reg_cal.intercept_)
        cal1_coef = float(reg_cal.coef_[0])

    # Güncel değerlendirme dönemi (eval_t0 -> eval_t1)
    eval_pairs = build_longitudinal_pairs(
        z_g,
        t0_start=eval_t0_start,
        t0_end=eval_t0_end,
        t1_start=eval_t1_start,
        t1_end=eval_t1_end,
    )
    eval_ath_ab = model_b.transform(model_a.aggregate_athletes(model_a.score_pairs(eval_pairs)))

    z_eval_win = z_g[z_g["event_date"] >= eval_t0_start].copy()
    model_c = ModelC(n_iter=20)
    ath_c_df, club_c_df = model_c.fit_transform(z_eval_win)

    z_t1 = z_g[(z_g["event_date"] >= eval_t1_start) & (z_g["event_date"] <= eval_t1_end)]
    ath_summary = score_athletes_summary(
        eval_ath_ab,
        ath_c_df,
        z_t1,
        tau_ath1_sq=model_c.tau_ath1_sq_,
        cal1_intercept=cal1_intercept,
        cal1_coef=cal1_coef,
    )
    return {
        "ath_summary": ath_summary,
        "club_c_df": club_c_df,
        "meet_effects": model_c.meet_effects_,
        "cal1_params": {"intercept": round(cal1_intercept, 4), "coef": round(cal1_coef, 4)},
        "model_c_params": {
            "beta_0": round(model_c.beta_0_, 4),
            "beta_rtm": round(model_c.beta_rtm_, 4),
            "sigma_eps_sq": round(model_c.sigma_eps_sq_, 4),
            "tau_ath0_sq": round(model_c.tau_ath0_sq_, 4),
            "tau_ath1_sq": round(model_c.tau_ath1_sq_, 4),
            "tau_club1_sq": round(model_c.tau_club1_sq_, 4),
            "tau_meet_sq": round(model_c.tau_meet_sq_, 4),
        },
    }


def _combine_gender_club_effects(club_dfs: list[pd.DataFrame]) -> pd.DataFrame:
    """Kız ve erkek Model C kulüp etkilerini ters-varyans ağırlıklı birleştirir."""
    non_empty = [d for d in club_dfs if d is not None and not d.empty]
    if not non_empty:
        return pd.DataFrame(columns=["kulup_id", "club_slope_c", "club_slope_se_c"])
    if len(non_empty) == 1:
        return non_empty[0]
    comb = pd.concat(non_empty, ignore_index=True)
    comb["iv"] = 1.0 / np.maximum(comb["club_slope_se_c"].to_numpy(dtype=float) ** 2, 1e-6)
    comb["w_val"] = comb["club_slope_c"].to_numpy(dtype=float) * comb["iv"].to_numpy(dtype=float)
    agg = comb.groupby("kulup_id", as_index=False).agg(iv_sum=("iv", "sum"), w_sum=("w_val", "sum"))
    agg["club_slope_c"] = agg["w_sum"] / agg["iv_sum"]
    agg["club_slope_se_c"] = np.sqrt(1.0 / agg["iv_sum"])
    return agg[["kulup_id", "club_slope_c", "club_slope_se_c"]]


def run_production_pipeline(
    db_path: Path | str = DEFAULT_DB_PATH,
    out_dir: Path | str = Path(__file__).resolve().parent / "output",
    norm_end: str = "2025-12-31",
    eval_t0_start: str = "2025-01-01",
    eval_t0_end: str = "2025-12-31",
    eval_t1_start: str = "2026-01-01",
    eval_t1_end: str = "2026-12-31",
    weight_mode: WeightMode = "marginal_cap",
) -> Dict[str, object]:
    t_start = time.time()
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    df_raw = load_race_results(db_path=db_path, min_date="2020-01-01", max_date=eval_t1_end)
    df = filter_log_time_outliers(df_raw)

    # 1. Sürekli yaş normları (yalnızca <= norm_end geçmiş verisinden; cinsiyet bazlı hücreler)
    normalizer = PerformanceNormalizer(min_cell_obs=30).fit(df[df["event_date"] <= norm_end])
    z_all = normalizer.transform(df)

    # 2. Kızlar ('F') ve Erkekler ('M') için tamamen ayrı Model A/B/C ve Cal1 eğitimi & skorlaması
    ath_parts: list[pd.DataFrame] = []
    club_c_parts: list[pd.DataFrame] = []
    meet_eff_by_gender: Dict[str, pd.DataFrame] = {}
    by_gender_audit: Dict[str, Dict[str, object]] = {}
    for g_code in ("F", "M"):
        z_g = z_all[z_all["gender"] == g_code].copy()
        if z_g.empty:
            continue
        g_res = _fit_and_score_gender(
            z_g,
            norm_end=norm_end,
            eval_t0_start=eval_t0_start,
            eval_t0_end=eval_t0_end,
            eval_t1_start=eval_t1_start,
            eval_t1_end=eval_t1_end,
        )
        ath_g = g_res["ath_summary"]
        if not ath_g.empty:
            ath_g = ath_g.copy()
            ath_g["gender"] = g_code
            ath_parts.append(ath_g)
        club_c_parts.append(g_res["club_c_df"])
        meet_eff_by_gender[g_code] = g_res["meet_effects"]
        by_gender_audit[g_code] = {
            "athletes_scored": int(ath_g["dev_score"].notna().sum()) if not ath_g.empty else 0,
            "athletes_rank_eligible": int(ath_g["rank_eligible"].sum()) if not ath_g.empty else 0,
            "cal1_params": g_res["cal1_params"],
            "model_c_params": g_res["model_c_params"],
        }

    ath_summary = pd.concat(ath_parts, ignore_index=True) if ath_parts else pd.DataFrame()
    club_c_df = _combine_gender_club_effects(club_c_parts)

    z_t1 = z_all[(z_all["event_date"] >= eval_t1_start) & (z_all["event_date"] <= eval_t1_end)]
    clubs_df = score_clubs(
        ath_summary,
        z_t1,
        club_c_df=club_c_df,
        score_col="score_b",
        se_col="se_b",
        weight_mode=weight_mode,
    )

    # 3'er aylık dönemlik sporcu seviye, dilim, dilim atlama ve rakiplere göre ilerleme
    z_q_win = z_all[z_all["event_date"] >= "2024-01-01"].copy()
    quarterly_df = score_athletes_quarterly(z_q_win, meet_effects_by_gender=meet_eff_by_gender)
    if not quarterly_df.empty and not ath_summary.empty:
        # Güncel seviye dilimini son güvenilir çeyrekten (n_races >= 2, yoksa son çeyrek) al
        q_sorted = quarterly_df.sort_values(["sporcu_id", "quarter"]).copy()
        q_rel = q_sorted[q_sorted["n_races"] >= 2]
        latest_rel = q_rel.groupby("sporcu_id", as_index=False).last()
        latest_any = q_sorted.groupby("sporcu_id", as_index=False).last()
        latest_q = pd.concat([latest_rel, latest_any[~latest_any["sporcu_id"].isin(latest_rel["sporcu_id"])]], ignore_index=True)
        latest_q = latest_q[[
            "sporcu_id", "quarter", "level_z", "level_percentile", "level_tier",
            "tier_jumped", "tier_change_steps", "tier_change_label", "adj_delta_z",
        ]].rename(columns={
            "quarter": "latest_quarter",
            "level_z": "cur_level_z",
            "level_percentile": "cur_level_percentile",
            "level_tier": "cur_level_tier",
            "adj_delta_z": "latest_adj_delta_z",
        })
        ath_summary = ath_summary.merge(latest_q, on="sporcu_id", how="left")
        has_cur = ath_summary["cur_level_percentile"].notna()
        ath_summary.loc[has_cur, "level_z"] = ath_summary.loc[has_cur, "cur_level_z"]
        ath_summary.loc[has_cur, "level_percentile"] = ath_summary.loc[has_cur, "cur_level_percentile"]
        ath_summary.loc[has_cur, "level_tier"] = ath_summary.loc[has_cur, "cur_level_tier"]
        ath_summary = ath_summary.drop(columns=["cur_level_z", "cur_level_percentile", "cur_level_tier"])
        # Kendi güncel seviye dilimindeki rakiplere göre peer_dev_percentile yeniden hesapla
        elig = ath_summary["rank_eligible"] == True
        if elig.any():
            for (_g, _t), g_idx in ath_summary[elig].groupby(["gender", "level_tier"]).groups.items():
                if len(g_idx) >= 5:
                    ath_summary.loc[g_idx, "peer_dev_percentile"] = (
                        ath_summary.loc[g_idx, "dev_score"].rank(pct=True, method="average") * 100.0
                    )
                else:
                    ath_summary.loc[g_idx, "peer_dev_percentile"] = ath_summary.loc[g_idx, "dev_percentile"]

    # Çıktıları kaydet
    ath_summary.to_csv(out_path / "athlete_development.csv", index=False, encoding="utf-8-sig")
    quarterly_df.to_csv(out_path / "athlete_quarterly_development.csv", index=False, encoding="utf-8-sig")
    clubs_df.to_csv(out_path / "club_development.csv", index=False, encoding="utf-8-sig")

    cov_df = compute_coverage_summary(df)
    cov_df.to_csv(out_path / "monthly_coverage.csv", index=False, encoding="utf-8-sig")

    # API sözleşmesi uyumu için üst düzey özet parametreler (F/M mevcutsa 'M' veya ilk mevcut)
    rep_gender = by_gender_audit.get("M") or by_gender_audit.get("F") or {}
    audit = {
        "db_path": str(db_path),
        "raw_rows": int(len(df_raw)),
        "clean_rows": int(len(df)),
        "eval_window": f"{eval_t0_start}..{eval_t1_end}",
        "weight_mode": weight_mode,
        "gender_separated": True,
        "athletes_scored": int(ath_summary["dev_score"].notna().sum()) if not ath_summary.empty else 0,
        "athletes_rank_eligible": int(ath_summary["rank_eligible"].sum()) if not ath_summary.empty else 0,
        "clubs_scored": int(len(clubs_df)),
        "clubs_rank_eligible": int(clubs_df["rank_eligible"].sum()) if not clubs_df.empty else 0,
        "cal1_params": rep_gender.get("cal1_params", {"intercept": 0.0, "coef": 1.0}),
        "model_c_params": rep_gender.get("model_c_params", {}),
        "by_gender": by_gender_audit,
        "elapsed_seconds": round(time.time() - t_start, 2),
    }
    with open(out_path / "model_audit.json", "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)

    return {"audit": audit, "athletes": ath_summary, "clubs": clubs_df}


if __name__ == "__main__":
    res = run_production_pipeline()
    print("AUDIT:", json.dumps(res["audit"], ensure_ascii=False, indent=2))
    print("\nTOP 10 RANK-ELIGIBLE CLUBS:")
    c = res["clubs"]
    top_c = c[c["rank_eligible"]].head(10)[
        ["kulup_id", "kulup_adi", "kulup_il", "athlete_count", "event_count", "data_sufficiency", "raw_dev_score", "eb_dev_score", "club_dev_index_50", "ci_low", "ci_high"]
    ]
    print(top_c.round(4).to_string(index=False))
