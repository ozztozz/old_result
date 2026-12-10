# -*- coding: utf-8 -*-
"""
development_models.py
=====================
Üç istatistiksel gelişim modelini uygular:
  - MODEL A: Normalize Edilmiş Performans Değişimi (RTM & Başlangıç Seviyesi Düzeltmeli)
  - MODEL B: Empirical Bayes Gelişim Modeli (Güvenilirlik Ağırlıklı Posterior)
  - MODEL C: Hiyerarşik Karma Etkili Gelişim Modeli (Sporcu + Kulüp + Müsabaka/Dönem ayrıştırmalı)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor

from .empirical_bayes import EBPrior, eb_shrink, fit_eb_prior


def build_longitudinal_pairs(
    z_df: pd.DataFrame,
    t0_start: str,
    t0_end: str,
    t1_start: str,
    t1_end: str,
    min_dt_years: float = 0.15,
) -> pd.DataFrame:
    """
    `t0` (baz) ve `t1` (takip) pencereleri arasında aynı (sporcu, havuz, branş) için
    en iyi performansları eşleştirir (yalnızca geçmiş -> gelecek, veri sızıntısız).
    """
    b_df = z_df[(z_df["event_date"] >= t0_start) & (z_df["event_date"] <= t0_end)]
    f_df = z_df[(z_df["event_date"] >= t1_start) & (z_df["event_date"] <= t1_end)]

    if b_df.empty or f_df.empty:
        return pd.DataFrame()

    # Her pencerede (sporcu, havuz, branş) için en iyi z_perf
    b_best = (
        b_df.sort_values("z_perf", ascending=False)
        .groupby(["sporcu_id", "course", "ev_key"], as_index=False)
        .first()
    )
    f_best = (
        f_df.sort_values("z_perf", ascending=False)
        .groupby(["sporcu_id", "course", "ev_key"], as_index=False)
        .first()
    )

    pairs = b_best.merge(
        f_best,
        on=["sporcu_id", "course", "ev_key"],
        suffixes=("_0", "_1"),
    )
    pairs["dt_years"] = pairs["time_years_1"] - pairs["time_years_0"]
    pairs = pairs[pairs["dt_years"] >= min_dt_years].copy()
    pairs["delta_z"] = pairs["z_perf_1"] - pairs["z_perf_0"]
    return pairs.reset_index(drop=True)


# ==============================================================================
# MODEL A: Normalize Edilmiş Performans Değişimi (RTM & Başlangıç Düzeltmeli)
# ==============================================================================

@dataclass
class ModelA:
    """Başlangıç seviyesi (z_0), süre farkı (dt) ve yaşa (age_0) göre düzeltilmiş gelişim."""

    @staticmethod
    def _features(pairs: pd.DataFrame) -> np.ndarray:
        z0 = pairs["z_perf_0"].to_numpy(dtype=float)
        dt = np.clip(pairs["dt_years"].to_numpy(dtype=float), 0.1, 3.0)
        a0 = (pairs["age_exact_0"].to_numpy(dtype=float) - 13.0) / 5.0
        return np.column_stack([z0, dt, z0 * dt, a0, a0 ** 2])

    intercept_: float = 0.0
    coef_: np.ndarray = field(default_factory=lambda: np.zeros(5))

    def fit(self, train_pairs: pd.DataFrame) -> "ModelA":
        valid = train_pairs.dropna(subset=["z_perf_0", "z_perf_1", "dt_years", "age_exact_0"])
        if len(valid) < 30:
            return self
        X = self._features(valid)
        y = valid["delta_z"].to_numpy(dtype=float)
        reg = HuberRegressor(alpha=2.0, max_iter=300).fit(X, y)
        self.intercept_ = float(reg.intercept_)
        self.coef_ = reg.coef_.copy()
        resid = y - (self.intercept_ + X @ self.coef_)
        mad = float(np.median(np.abs(resid - np.median(resid)))) * 1.4826
        self.within_var_ = max(0.05, mad ** 2)
        return self

    def score_pairs(self, pairs: pd.DataFrame) -> pd.DataFrame:
        out = pairs.copy()
        valid_mask = out[["z_perf_0", "z_perf_1", "dt_years", "age_exact_0"]].notna().all(axis=1)
        out["expected_delta_z"] = np.nan
        out["dev_a"] = np.nan
        if valid_mask.any():
            X = self._features(out.loc[valid_mask])
            exp_dz = self.intercept_ + X @ self.coef_
            out.loc[valid_mask, "expected_delta_z"] = exp_dz
            out.loc[valid_mask, "dev_a"] = out.loc[valid_mask, "delta_z"] - exp_dz
        return out

    def aggregate_athletes(self, scored_pairs: pd.DataFrame) -> pd.DataFrame:
        sub = scored_pairs.dropna(subset=["dev_a"])
        if sub.empty:
            return pd.DataFrame(columns=["sporcu_id", "score_a", "se_a", "n_pairs"])
        ath = sub.groupby("sporcu_id", as_index=False).agg(
            score_a=("dev_a", "mean"),
            n_pairs=("dev_a", "count"),
            kulup_id=("kulup_id_1", "last"),
            is_club_evaluable=("is_club_evaluable_1", "last"),
            z_0_mean=("z_perf_0", "mean"),
            age_mean=("age_exact_1", "mean"),
        )
        ath["se_a"] = np.sqrt(self.within_var_ / ath["n_pairs"])
        return ath


# ==============================================================================
# MODEL B: Empirical Bayes Gelişim Modeli
# ==============================================================================

@dataclass
class ModelB:
    """Model A artık gelişimlerini Empirical Bayes güvenilirlik katsayısı ile dengeler."""

    prior_: EBPrior = field(default_factory=lambda: EBPrior(0.0, 0.10))
    within_var_: float = 0.25

    def fit(self, train_ath_df: pd.DataFrame, within_var: float) -> "ModelB":
        self.within_var_ = max(0.02, float(within_var))
        if train_ath_df.empty:
            return self
        est = train_ath_df["score_a"].to_numpy(dtype=float)
        se_sq = self.within_var_ / np.maximum(train_ath_df["n_pairs"].to_numpy(dtype=float), 1.0)
        self.prior_ = fit_eb_prior(est, se_sq)
        return self

    def transform(self, ath_df: pd.DataFrame) -> pd.DataFrame:
        out = ath_df.copy()
        if out.empty:
            return out
        est = out["score_a"].to_numpy(dtype=float)
        se_sq = self.within_var_ / np.maximum(out["n_pairs"].to_numpy(dtype=float), 1.0)
        post_mean, post_sd, rel_b, ci_low, ci_high = eb_shrink(est, se_sq, self.prior_)
        out["score_b"] = post_mean
        out["se_b"] = post_sd
        out["reliability_b"] = rel_b
        out["ci_low_b"] = ci_low
        out["ci_high_b"] = ci_high
        return out


# ==============================================================================
# MODEL C: Hiyerarşik Karma Etkili Gelişim Modeli (Sporcu + Kulüp + Müsabaka)
# ==============================================================================

@dataclass
class ModelC:
    """
    Boyuna yarış gözlemleri üzerinde:
      z_perf = mu_global + beta_age * (age - 13)
               + u_ath_0 (sporcu baz seviye)
               + u_ath_1 * dt_ath (sporcu bireysel gelişim hızı)
               + v_club_1 * dt_club (kulüp gelişim etkisi)
               + gamma_meet (müsabaka/dönem kapsam etkisi)
               + eps
    Alternating BLUP / Empirical Bayes EM ile sporcu, kulüp ve müsabaka etkilerini ayrıştırır.
    """

    n_iter: int = 20
    use_event_weights: bool = True
    beta_0_: float = 0.0
    beta_rtm_: float = 0.0
    sigma_eps_sq_: float = 0.18
    tau_ath0_sq_: float = 0.80
    tau_ath1_sq_: float = 0.12
    tau_club1_sq_: float = 0.04
    tau_meet_sq_: float = 0.06
    athlete_effects_: pd.DataFrame = field(default_factory=pd.DataFrame)
    club_effects_: pd.DataFrame = field(default_factory=pd.DataFrame)
    meet_effects_: pd.DataFrame = field(default_factory=pd.DataFrame)

    def fit_transform(self, z_df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        Verilen penceredeki tüm geçerli `z_perf` gözlemleri üzerinde hiyerarşik
        ayrıştırmayı çalıştırır ve `(athlete_df, club_df)` döner.
        """
        sub = z_df.dropna(subset=["z_perf", "time_years", "sporcu_id", "event_id"]).copy()
        if sub.empty:
            return pd.DataFrame(), pd.DataFrame()

        # Ana branş ağırlıklandırması: az denenen yan branşların (n=1 -> 0.35) ana branşları (n>=5 -> 1.0) bastırmasını azalt
        if self.use_event_weights and "ev_key" in sub.columns:
            ev_n = sub.groupby(["sporcu_id", "ev_key"])["ev_key"].transform("count").to_numpy(dtype=float)
            w_obs = np.minimum(1.0, 0.35 + 0.65 * np.log1p(np.maximum(ev_n - 1.0, 0.0)) / np.log1p(4.0))
        else:
            w_obs = np.ones(len(sub), dtype=float)
        sub["w_obs"] = w_obs

        # Her sporcu için başlangıç (ilk) z_perf ve ağırlıklı merkezlenmiş zaman (dt_ath)
        sub = sub.sort_values("event_date").copy()
        w_obs = sub["w_obs"].to_numpy(dtype=float)
        sub["_wt"] = sub["time_years"].to_numpy(dtype=float) * w_obs
        ath_w_sum_col = sub.groupby("sporcu_id")["w_obs"].transform("sum")
        ath_tbar = sub.groupby("sporcu_id")["_wt"].transform("sum") / np.maximum(ath_w_sum_col, 1e-6)
        sub["dt_ath"] = sub["time_years"] - ath_tbar
        ath_z_first = sub.groupby("sporcu_id")["z_perf"].transform("first")
        sub["z_first_ath"] = ath_z_first

        # Kulüp için kendi orta zamanına göre merkezlenmiş zaman (dt_club)
        sub["club_valid"] = sub["is_club_evaluable"] & sub["kulup_id"].notna()
        club_tbar = sub[sub["club_valid"]].groupby("kulup_id")["time_years"].transform("mean")
        sub["dt_club"] = 0.0
        sub.loc[sub["club_valid"], "dt_club"] = sub.loc[sub["club_valid"], "time_years"] - club_tbar

        y = sub["z_perf"].to_numpy(dtype=float)
        dt_ath = sub["dt_ath"].to_numpy(dtype=float)
        dt_club = sub["dt_club"].to_numpy(dtype=float)
        z_first = sub["z_first_ath"].to_numpy(dtype=float)

        # İndeksleme
        ath_codes, ath_uniques = pd.factorize(sub["sporcu_id"], sort=False)
        meet_codes, meet_uniques = pd.factorize(sub["event_id"], sort=False)

        club_mask = sub["club_valid"].to_numpy()
        club_codes = np.full(len(sub), -1, dtype=int)
        c_codes, club_uniques = pd.factorize(sub.loc[club_mask, "kulup_id"], sort=False)
        club_codes[club_mask] = c_codes

        n_ath = len(ath_uniques)
        n_meet = len(meet_uniques)
        n_club = len(club_uniques)

        u_ath0 = np.zeros(n_ath, dtype=float)
        u_ath1 = np.zeros(n_ath, dtype=float)
        v_club1 = np.zeros(n_club, dtype=float)
        g_meet = np.zeros(n_meet, dtype=float)
        self.beta_0_ = float(np.average(y, weights=w_obs))
        beta_rtm = 0.0

        # Önceden grup toplamları için paydalar (ana branş ağırlıklı)
        ath_raw_cnt = np.bincount(ath_codes, minlength=n_ath).astype(int)
        ath_cnt = np.bincount(ath_codes, weights=w_obs, minlength=n_ath)
        ath_dt2 = np.bincount(ath_codes, weights=w_obs * (dt_ath ** 2), minlength=n_ath)
        meet_cnt = np.bincount(meet_codes, weights=w_obs, minlength=n_meet)
        if n_club > 0:
            club_dt2 = np.bincount(club_codes[club_mask], weights=w_obs[club_mask] * (dt_club[club_mask] ** 2), minlength=n_club)
        else:
            club_dt2 = np.array([], dtype=float)

        s_eps = self.sigma_eps_sq_
        t_a0 = self.tau_ath0_sq_
        t_a1 = self.tau_ath1_sq_
        t_c1 = self.tau_club1_sq_
        t_m = self.tau_meet_sq_

        for _ in range(self.n_iter):
            club_contrib = np.where(club_codes >= 0, v_club1[np.maximum(club_codes, 0)] * dt_club, 0.0)
            rtm_term = beta_rtm * z_first * dt_ath

            # 1) Müsabaka/dönem rastgele etkisi (kapsam ve havuz farklarını emer)
            r_meet = y - self.beta_0_ - u_ath0[ath_codes] - (u_ath1[ath_codes] * dt_ath + rtm_term) - club_contrib
            sum_m = np.bincount(meet_codes, weights=w_obs * r_meet, minlength=n_meet)
            lam_m = s_eps / max(t_m, 1e-6)
            g_meet = sum_m / (meet_cnt + lam_m)

            # 2) Sporcu baz seviyesi (u_ath0)
            r_a0 = y - self.beta_0_ - g_meet[meet_codes] - (u_ath1[ath_codes] * dt_ath + rtm_term) - club_contrib
            sum_a0 = np.bincount(ath_codes, weights=w_obs * r_a0, minlength=n_ath)
            lam_a0 = s_eps / max(t_a0, 1e-6)
            u_ath0 = sum_a0 / (ath_cnt + lam_a0)

            # 2b) RTM & tavan düzeltme katsayısı: beta_rtm * (z_first * dt_ath)
            x_rtm = z_first * dt_ath
            r_rtm = y - self.beta_0_ - g_meet[meet_codes] - u_ath0[ath_codes] - club_contrib
            denom_rtm = float(np.sum(w_obs * (x_rtm ** 2)))
            if denom_rtm > 1.0:
                beta_rtm = float(np.clip(np.sum(w_obs * x_rtm * r_rtm) / denom_rtm, -1.0, 0.2))
            rtm_term = beta_rtm * z_first * dt_ath

            # 3) Sporcu bireysel gelişim hızı (u_ath1) — başlangıç seviyesinden arındırılmış!
            r_a1 = y - self.beta_0_ - g_meet[meet_codes] - u_ath0[ath_codes] - rtm_term - club_contrib
            sum_a1 = np.bincount(ath_codes, weights=w_obs * r_a1 * dt_ath, minlength=n_ath)
            lam_a1 = s_eps / max(t_a1, 1e-6)
            u_ath1 = sum_a1 / (ath_dt2 + lam_a1)

            # 4) Kulüp gelişim etkisi (v_club1)
            if n_club > 0:
                r_c1 = (
                    y[club_mask]
                    - self.beta_0_
                    - g_meet[meet_codes[club_mask]]
                    - u_ath0[ath_codes[club_mask]]
                    - rtm_term[club_mask]
                    - u_ath1[ath_codes[club_mask]] * dt_ath[club_mask]
                )
                sum_c1 = np.bincount(club_codes[club_mask], weights=w_obs[club_mask] * r_c1 * dt_club[club_mask], minlength=n_club)
                lam_c1 = s_eps / max(t_c1, 1e-6)
                v_club1 = sum_c1 / (club_dt2 + lam_c1)

            # 5) Varyans bileşenlerinin EM/Empirical Bayes güncellemesi
            club_contrib = np.where(club_codes >= 0, v_club1[np.maximum(club_codes, 0)] * dt_club, 0.0)
            eps = y - self.beta_0_ - g_meet[meet_codes] - u_ath0[ath_codes] - rtm_term - u_ath1[ath_codes] * dt_ath - club_contrib
            s_eps = float(np.clip(np.average(eps ** 2, weights=w_obs), 0.04, 1.5))

            se_a0_sq = s_eps / (ath_cnt + lam_a0)
            t_a0 = float(np.clip(np.mean(u_ath0 ** 2 + se_a0_sq), 0.05, 3.0))

            # Yalnızca en az 2 farklı zamanda yarışan sporcularla tau_ath1 güncelle
            multi_t = ath_dt2 > 0.01
            if np.sum(multi_t) > 20:
                se_a1_sq = s_eps / (ath_dt2[multi_t] + lam_a1)
                t_a1 = float(np.clip(np.mean(u_ath1[multi_t] ** 2 + se_a1_sq), 0.01, 1.5))

            if n_club > 0:
                multi_c = club_dt2 > 0.05
                if np.sum(multi_c) > 10:
                    se_c1_sq = s_eps / (club_dt2[multi_c] + lam_c1)
                    t_c1 = float(np.clip(np.mean(v_club1[multi_c] ** 2 + se_c1_sq), 0.005, 0.8))

            se_m_sq = s_eps / (meet_cnt + lam_m)
            t_m = float(np.clip(np.mean(g_meet ** 2 + se_m_sq), 0.005, 1.0))

        self.beta_rtm_ = beta_rtm

        self.sigma_eps_sq_ = s_eps
        self.tau_ath0_sq_ = t_a0
        self.tau_ath1_sq_ = t_a1
        self.tau_club1_sq_ = t_c1
        self.tau_meet_sq_ = t_m

        # Posterior SE'ler
        se_a1 = np.sqrt(s_eps / (ath_dt2 + s_eps / max(t_a1, 1e-6)))
        ath_df = pd.DataFrame({
            "sporcu_id": ath_uniques,
            "u_ath0": u_ath0,
            "score_c": u_ath1,
            "se_c": se_a1,
            "ci_low_c": u_ath1 - 1.96 * se_a1,
            "ci_high_c": u_ath1 + 1.96 * se_a1,
            "n_obs": ath_raw_cnt,
            "dt_info": ath_dt2,
        })

        if n_club > 0:
            se_c1 = np.sqrt(s_eps / (club_dt2 + s_eps / max(t_c1, 1e-6)))
            club_df = pd.DataFrame({
                "kulup_id": club_uniques,
                "club_slope_c": v_club1,
                "club_slope_se_c": se_c1,
                "club_slope_ci_low": v_club1 - 1.96 * se_c1,
                "club_slope_ci_high": v_club1 + 1.96 * se_c1,
                "club_dt_info": club_dt2,
            })
        else:
            club_df = pd.DataFrame(columns=["kulup_id", "club_slope_c", "club_slope_se_c"])

        meet_df = pd.DataFrame({
            "event_id": meet_uniques,
            "meet_effect": g_meet,
            "n_obs": meet_cnt.astype(int),
        })

        self.athlete_effects_ = ath_df
        self.club_effects_ = club_df
        self.meet_effects_ = meet_df
        return ath_df, club_df
