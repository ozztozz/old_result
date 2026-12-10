# -*- coding: utf-8 -*-
"""
club_scoring.py
===============
Kulüp gelişim puanlaması:
- Okul takımları (`okul_mu = 1`) ve ferdi kayıtlar hariç tutulur.
- Sporcu sayısı doğrudan avantaj yaratmaz: tavanlı/azalan marjinal sporcu ağırlığı
  (`log`, `sqrt`, `winsorized`, `marginal_cap`) desteklenir.
- Empirical Bayes kulüp düzeltmesi ile küçük kulüplerin aşırı oynaklığı dengelenir.
- Çıktı: sporcu sayısı, değerlendirilen branş sayısı, veri yeterliliği,
  ham gelişim puanı, düzeltilmiş gelişim puanı (EB), güven aralığı.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd

from .empirical_bayes import eb_shrink, fit_eb_prior

WeightMode = Literal["log", "sqrt", "winsorized", "marginal_cap"]


def compute_athlete_weights(
    n_obs: np.ndarray,
    mode: WeightMode = "marginal_cap",
    cap: float = 2.5,
) -> np.ndarray:
    """Farklı sporcu ağırlıklandırma fonksiyonları."""
    n = np.maximum(n_obs.astype(float), 1.0)
    if mode == "log":
        return np.minimum(np.log1p(n), cap)
    if mode == "sqrt":
        return np.minimum(np.sqrt(n), cap)
    if mode == "winsorized":
        return np.minimum(n, cap)
    if mode == "marginal_cap":
        # İlk yarış 1.0 taban + azalan marjinal katkı, tavan `cap`
        return np.minimum(1.0 + 0.5 * np.log1p(n - 1.0), cap)
    raise ValueError(f"Bilinmeyen ağırlık modu: {mode}")


def score_clubs(
    ath_df: pd.DataFrame,
    z_df: pd.DataFrame,
    club_c_df: pd.DataFrame | None = None,
    score_col: str = "score_b",
    se_col: str = "se_b",
    weight_mode: WeightMode = "marginal_cap",
    weight_cap: float = 2.5,
) -> pd.DataFrame:
    """
    Sporcu gelişim puanlarından kulüp gelişim puanlarını ve belirsizlik aralıklarını hesaplar.
    """
    # Yalnızca okul olmayan ve ferdi olmayan kulüp kayıtları
    valid_z = z_df[z_df["is_club_evaluable"] & z_df["kulup_id"].notna()].copy()
    if valid_z.empty or ath_df.empty:
        return pd.DataFrame()

    # Sporcunun değerlendirme penceresindeki ana kulübü (en sık/son geçerli kulüp)
    ath_sub = ath_df[ath_df["is_club_evaluable"] & ath_df["latest_kulup_id"].notna() & ath_df[score_col].notna()].copy()
    if ath_sub.empty:
        return pd.DataFrame()

    ath_sub["w"] = compute_athlete_weights(ath_sub["n_races"].to_numpy(), mode=weight_mode, cap=weight_cap)
    # Tavanlı ağırlık x ters-varyans duyarlılığı (çok gürültülü sporcuları aşırı büyütmemek için)
    ath_sub["w_eff"] = ath_sub["w"] / np.maximum(ath_sub[se_col].to_numpy() ** 2 + 0.05, 0.05)

    # Sporcu bazlı ham istatistikler
    club_meta = (
        valid_z.groupby("kulup_id", as_index=False)
        .agg(
            kulup_adi=("kulup_adi", "first"),
            kulup_il=("kulup_il", "first"),
            total_races=("result_id", "count"),
            event_count=("ev_key", "nunique"),
        )
    )

    # Küçük kulüplerin aşırı bastırılmaması için küresel medyan kulüp-içi varyansı veri üzerinden hesapla
    tmp_var = ath_sub.groupby("latest_kulup_id")[score_col].var().dropna()
    global_within_var = float(np.clip(tmp_var.median(), 0.02, 0.15)) if len(tmp_var) >= 10 else 0.05

    def _agg_club(g: pd.DataFrame) -> pd.Series:
        w = g["w_eff"].to_numpy(dtype=float)
        s = g[score_col].to_numpy(dtype=float)
        w_sum = float(np.sum(w))
        raw_mean = float(np.sum(w * s) / w_sum) if w_sum > 0 else np.nan
        # Etkin sporcu sayısı (Kish effective sample size)
        n_eff = (w_sum ** 2) / float(np.sum(w ** 2)) if np.sum(w ** 2) > 0 else 0.0
        n_ath = int(g["sporcu_id"].nunique())
        if n_ath >= 3:
            within_var = float(np.average((s - raw_mean) ** 2, weights=w))
            # Küçük ama homojen kulüplerde sıfır varyans tuzağını önlemek için global_within_var ile yumuşak harman
            blended_var = 0.7 * within_var + 0.3 * global_within_var
            se_sq = max(0.001, blended_var / max(n_eff - 1.0, 1.0))
        else:
            se_sq = max(0.01, global_within_var / max(n_eff, 1.0))
        return pd.Series({
            "athlete_count": n_ath,
            "n_eff_athletes": n_eff,
            "raw_dev_score": raw_mean,
            "club_se_sq": se_sq,
        })

    c_agg = ath_sub.groupby("latest_kulup_id").apply(_agg_club, include_groups=False).reset_index()
    c_agg = c_agg.rename(columns={"latest_kulup_id": "kulup_id"})
    c_df = c_agg.merge(club_meta, on="kulup_id", how="left")

    # Empirical Bayes kulüp düzeltmesi (prior'ı n >= 3 sporculu kulüplerden öğren)
    fit_sub = c_df[c_df["athlete_count"] >= 3]
    if len(fit_sub) < 10:
        fit_sub = c_df
    prior = fit_eb_prior(
        fit_sub["raw_dev_score"].to_numpy(dtype=float),
        fit_sub["club_se_sq"].to_numpy(dtype=float),
    )
    eb_mean, eb_sd, rel_b, ci_low, ci_high = eb_shrink(
        c_df["raw_dev_score"].to_numpy(dtype=float),
        c_df["club_se_sq"].to_numpy(dtype=float),
        prior,
    )
    c_df["eb_dev_score"] = eb_mean
    c_df["eb_se"] = eb_sd
    c_df["eb_reliability"] = rel_b
    c_df["ci_low"] = ci_low
    c_df["ci_high"] = ci_high

    if club_c_df is not None and not club_c_df.empty:
        c_df = c_df.merge(
            club_c_df[["kulup_id", "club_slope_c", "club_slope_se_c"]],
            on="kulup_id",
            how="left",
        )

    c_df["data_sufficiency"] = np.where(
        c_df["athlete_count"] >= 15,
        "high",
        np.where(c_df["athlete_count"] >= 5, "medium", np.where(c_df["athlete_count"] >= 2, "low", "insufficient")),
    )
    c_df["rank_eligible"] = (c_df["athlete_count"] >= 5) & (c_df["event_count"] >= 3)
    # Muhafazakâr alt güven skoru (küçük kulüp oynaklığını sıralamada da bastırır)
    c_df["conservative_dev_score"] = c_df["eb_dev_score"] - 1.0 * c_df["eb_se"]
    c_df["club_dev_index_50"] = np.clip(50.0 + 40.0 * c_df["eb_dev_score"], 1.0, 99.0)
    return c_df.sort_values(["rank_eligible", "conservative_dev_score"], ascending=[False, False]).reset_index(drop=True)
