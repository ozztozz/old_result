# -*- coding: utf-8 -*-
"""
athlete_scoring.py
==================
Aşama 8 Üretim Sporcu Puanlama Modülü:
- Ana gelişim puanı: Model C (`score_c`, yıllıklandırılmış SD/yıl ve `dev_index_50`).
- Ayrı tahmin ölçeklemesi: `cal1_pred` (gelecek dönem artık birimi, `cal1_intercept + cal1_coef * score_c`).
- Gelişim puanı ile güvenilirlik kesin olarak ayrı tutulur:
  `dev_se`, `ci_low`, `ci_high`, `reliability_score` (0..1), `reliability_label`, `rank_eligible`.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd


def score_athletes_summary(
    ath_ab_df: pd.DataFrame,
    ath_c_df: pd.DataFrame,
    z_df: pd.DataFrame,
    tau_ath1_sq: float = 0.0728,
    cal1_intercept: Optional[float] = None,
    cal1_coef: Optional[float] = None,
) -> pd.DataFrame:
    """
    Model C ana gelişim puanını, Cal1 ölçeklenmiş tahminini ve
    ayrı güvenilirlik / %95 güven aralığı metriklerini üretir.
    """
    if ath_c_df.empty and ath_ab_df.empty:
        return pd.DataFrame()

    meta = (
        z_df.sort_values("event_date")
        .groupby("sporcu_id", as_index=False)
        .agg(
            latest_kulup_id=("kulup_id", "last"),
            is_club_evaluable=("is_club_evaluable", "last"),
            n_races=("result_id", "count"),
            n_events=("ev_key", "nunique"),
            mean_z=("z_perf", "mean"),
        )
    )

    out = meta.copy()
    if not ath_c_df.empty:
        out = out.merge(
            ath_c_df[["sporcu_id", "u_ath0", "score_c", "se_c", "ci_low_c", "ci_high_c", "n_obs", "dt_info"]],
            on="sporcu_id",
            how="left",
        )
    if not ath_ab_df.empty:
        out = out.merge(
            ath_ab_df[["sporcu_id", "score_a", "se_a", "n_pairs", "z_0_mean", "score_b", "se_b", "reliability_b", "ci_low_b", "ci_high_b"]],
            on="sporcu_id",
            how="left",
        )

    # 1. Ana gelişim puanı: Model C (ham yıllıklandırılmış SD/yıl)
    has_c = "score_c" in out.columns
    dev_score = out["score_c"] if has_c else out["score_b"]
    dev_se = out["se_c"] if has_c else out["se_b"]

    out["dev_score"] = dev_score
    out["dev_se"] = dev_se
    out["ci_low"] = dev_score - 1.96 * dev_se
    out["ci_high"] = dev_score + 1.96 * dev_se
    out["dev_index_50"] = np.clip(50.0 + 40.0 * dev_score, 1.0, 99.0)

    # 2. Ayrı tutulan Cal1 gelecek dönem tahmini (birim dönüşümü; sıralamayı değiştirmez)
    if cal1_intercept is not None and cal1_coef is not None:
        out["cal1_pred"] = cal1_intercept + cal1_coef * dev_score
        out["cal1_ci_low"] = cal1_intercept + cal1_coef * out["ci_low"]
        out["cal1_ci_high"] = cal1_intercept + cal1_coef * out["ci_high"]
    else:
        out["cal1_pred"] = np.nan
        out["cal1_ci_low"] = np.nan
        out["cal1_ci_high"] = np.nan

    # 3. Güvenilirlik skoru (0..1) ve veri yeterliliği (puandan tamamen ayrı!)
    tau_sq = max(float(tau_ath1_sq), 1e-6)
    se_sq = np.square(dev_se.to_numpy(dtype=float))
    rel_score = np.where(np.isfinite(se_sq), tau_sq / (tau_sq + se_sq), 0.0)
    # Tek zamanlı (dt_info <= 0.01) gözlemlerde güvenilirlik sıfırlanır
    dt_info = out["dt_info"].fillna(0.0).to_numpy(dtype=float) if "dt_info" in out.columns else np.ones(len(out))
    rel_score = np.where(dt_info > 0.01, rel_score, 0.0)
    out["reliability_score"] = np.clip(rel_score, 0.0, 1.0)

    out["reliability_label"] = np.where(
        out["dev_score"].isna() | (dt_info <= 0.01),
        "insufficient",
        np.where(
            out["reliability_score"] >= 0.65,
            "high",
            np.where(out["reliability_score"] >= 0.35, "medium", "low"),
        ),
    )
    # Sıralama yeterliliği: en az 3 yarış ve birden fazla zaman noktası
    out["rank_eligible"] = (out["n_races"] >= 3) & (dt_info > 0.01) & out["dev_score"].notna()
    # Yeterli veriye sahip sporcular arasında yüzdelik dilim (0..100, büyük = daha iyi)
    out["dev_percentile"] = np.nan
    elig_mask = out["rank_eligible"]
    if elig_mask.any():
        out.loc[elig_mask, "dev_percentile"] = (
            out.loc[elig_mask, "dev_score"].rank(pct=True, method="average") * 100.0
        )
    return out
