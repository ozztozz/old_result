# -*- coding: utf-8 -*-
"""
empirical_bayes.py
==================
Sporcu ve kulüp düzeyinde Empirical Bayes (DerSimonian-Laird / James-Stein)
küçültme (shrinkage) ve güven aralığı hesaplamaları.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

import numpy as np


@dataclass(frozen=True)
class EBPrior:
    mu_pop: float
    tau_sq: float


def fit_eb_prior(estimates: np.ndarray, se_sq: np.ndarray) -> EBPrior:
    """
    DerSimonian-Laird moment kestiricisi ile popülasyon ortalaması (`mu_pop`)
    ve gerçek gruplar-arası varyans (`tau_sq`) tahmin eder.
    """
    valid = np.isfinite(estimates) & np.isfinite(se_sq) & (se_sq > 0)
    y = estimates[valid]
    v = se_sq[valid]
    if len(y) < 3:
        return EBPrior(mu_pop=float(np.nanmean(y)) if len(y) > 0 else 0.0, tau_sq=0.05)

    w = 1.0 / v
    sum_w = float(np.sum(w))
    mu_fe = float(np.sum(w * y) / sum_w)
    q = float(np.sum(w * (y - mu_fe) ** 2))
    df = len(y) - 1
    c = sum_w - float(np.sum(w ** 2)) / sum_w
    tau_sq = max(1e-6, (q - df) / max(c, 1e-9))

    w_re = 1.0 / (v + tau_sq)
    mu_re = float(np.sum(w_re * y) / np.sum(w_re))
    return EBPrior(mu_pop=mu_re, tau_sq=tau_sq)


def eb_shrink(
    estimates: np.ndarray,
    se_sq: np.ndarray,
    prior: EBPrior,
    z_crit: float = 1.96,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Empirical Bayes posterior kestirimleri:
    Döner: `(post_mean, post_sd, reliability_B, ci_low, ci_high)`
    """
    b = prior.tau_sq / (prior.tau_sq + np.maximum(se_sq, 1e-9))
    b = np.clip(b, 0.0, 1.0)
    post_mean = b * estimates + (1.0 - b) * prior.mu_pop
    post_var = b * np.maximum(se_sq, 1e-9)
    post_sd = np.sqrt(post_var)
    ci_low = post_mean - z_crit * post_sd
    ci_high = post_mean + z_crit * post_sd
    return post_mean, post_sd, b, ci_low, ci_high
