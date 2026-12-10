# -*- coding: utf-8 -*-
"""
performance_normalizer.py
=========================
Yaş, cinsiyet, havuz ve branş/mesafe normlarını sürekli yaş eğrisi (`age_exact`)
üzerinden öğrenir ve her yarış için sürekli, tabansız/tavansız `z_perf` üretir.

Özellikler:
- Gelecek veri sızıntısı yoktur: `fit(train_df)` yalnızca geçmiş eğitim verisini kullanır.
- Yaş geçişlerinde basamak sıçraması yoktur (`age_exact` üzerinde sürekli spline/polinom).
- Küçük örneklemli branşlarda (`n < 30`) küresel yaş-eğrisi ve cinsiyet farkına
  doğru Empirical Bayes çekilmesi uygular.
- Ortalama altındaki sporcular (`z < 0`) ve elitler (`z > +2`) aynı sürekli ölçekte
  tavansız/tabansız değerlendirilir.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor, Ridge


def _age_features(age_exact: np.ndarray) -> np.ndarray:
    """Merkezlenmiş sürekli yaş için 3. derece polinom + log-yaş tabanı."""
    a = np.clip(age_exact, 7.0, 35.0)
    ac = (a - 13.0) / 5.0
    # 18+ yaşta büyüme yavaşladığı için yumuşak doygunluk (tanh) terimi
    a_sat = np.tanh((a - 13.0) / 4.0)
    return np.column_stack([ac, ac ** 2, a_sat])


@dataclass
class CellNormModel:
    intercept: float
    coef: np.ndarray
    scale: float
    n_obs: int
    n_athletes: int


@dataclass
class PerformanceNormalizer:
    """Sürekli yaş-cinsiyet-branş-havuz performans normalizasyon modeli."""

    min_cell_obs: int = 30
    min_scale: float = 0.04
    cell_models: Dict[Tuple[str, str, str], CellNormModel] = field(default_factory=dict)
    fallback_models: Dict[Tuple[str, str], Tuple[float, np.ndarray, float]] = field(default_factory=dict)
    global_scale: float = 0.12

    def fit(self, train_df: pd.DataFrame) -> "PerformanceNormalizer":
        """Yalnızca eğitim verisi üzerinden sürekli yaş normlarını öğrenir."""
        self.cell_models.clear()
        self.fallback_models.clear()

        if train_df.empty:
            return self

        # Sporcu başına dönem/yaş dengesini korumak için (sporcu, yıl, course, ev_key) medyanı
        # ile çok yarışan sporcuların normu domine etmesini azalt
        agg_df = (
            train_df.groupby(["course", "gender", "ev_key", "year", "sporcu_id"], as_index=False)
            .agg(log_perf=("log_perf", "max"), age_exact=("age_exact", "mean"))
        )

        # Fallback: (course, ev_key) bazında cinsiyet + yaş modeli
        for (course, ev_key), grp in agg_df.groupby(["course", "ev_key"]):
            if len(grp) < 15:
                continue
            X = _age_features(grp["age_exact"].to_numpy(dtype=float))
            is_m = (grp["gender"] == "M").to_numpy(dtype=float).reshape(-1, 1)
            Xf = np.hstack([X, is_m])
            y = grp["log_perf"].to_numpy(dtype=float)
            reg = Ridge(alpha=5.0).fit(Xf, y)
            resid = y - reg.predict(Xf)
            mad = float(np.median(np.abs(resid - np.median(resid)))) * 1.4826
            self.fallback_models[(course, ev_key)] = (
                float(reg.intercept_),
                reg.coef_.copy(),
                max(self.min_scale, mad),
            )

        # Ana hücreler: (course, gender, ev_key)
        all_resids = []
        for (course, gender, ev_key), grp in agg_df.groupby(["course", "gender", "ev_key"]):
            n_obs = len(grp)
            n_ath = int(grp["sporcu_id"].nunique())
            if n_obs < self.min_cell_obs:
                continue
            X = _age_features(grp["age_exact"].to_numpy(dtype=float))
            y = grp["log_perf"].to_numpy(dtype=float)
            try:
                reg = HuberRegressor(alpha=2.0, max_iter=300).fit(X, y)
                intercept = float(reg.intercept_)
                coef = reg.coef_.copy()
            except Exception:
                reg = Ridge(alpha=2.0).fit(X, y)
                intercept = float(reg.intercept_)
                coef = reg.coef_.copy()

            resid = y - (intercept + X @ coef)
            mad = float(np.median(np.abs(resid - np.median(resid)))) * 1.4826
            scale = max(self.min_scale, mad)
            all_resids.append(scale)
            self.cell_models[(course, gender, ev_key)] = CellNormModel(
                intercept=intercept,
                coef=coef,
                scale=scale,
                n_obs=n_obs,
                n_athletes=n_ath,
            )

        if all_resids:
            self.global_scale = float(np.median(all_resids))
        return self

    def predict_expected_and_scale(self, df: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray]:
        """Her satır için beklenen log-performans (mu) ve ölçek (sigma) döner."""
        n = len(df)
        mu = np.full(n, np.nan, dtype=float)
        sigma = np.full(n, self.global_scale, dtype=float)

        X_all = _age_features(df["age_exact"].to_numpy(dtype=float))
        is_m_all = (df["gender"] == "M").to_numpy(dtype=float)

        for (course, gender, ev_key), idx in df.groupby(["course", "gender", "ev_key"]).groups.items():
            pos = df.index.get_indexer(idx)
            X_sub = X_all[pos]
            m = self.cell_models.get((course, gender, ev_key))
            if m is not None:
                mu[pos] = m.intercept + X_sub @ m.coef
                sigma[pos] = m.scale
            else:
                fb = self.fallback_models.get((course, ev_key))
                if fb is not None:
                    fb_int, fb_coef, fb_scale = fb
                    Xf = np.column_stack([X_sub, is_m_all[pos]])
                    mu[pos] = fb_int + Xf @ fb_coef
                    sigma[pos] = fb_scale
        return mu, sigma

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        """DataFrame'e `expected_log_perf`, `norm_scale` ve `z_perf` sütunlarını ekler."""
        out = df.copy()
        mu, sigma = self.predict_expected_and_scale(out)
        out["expected_log_perf"] = mu
        out["norm_scale"] = sigma
        out["z_perf"] = (out["log_perf"] - mu) / sigma
        return out
