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
    scale_fast: Optional[float] = None
    scale_slow: Optional[float] = None


@dataclass
class PerformanceNormalizer:
    """Sürekli yaş-cinsiyet-branş-havuz performans normalizasyon modeli."""

    min_cell_obs: int = 30
    min_scale: float = 0.04
    cell_models: Dict[Tuple[str, str, str], CellNormModel] = field(default_factory=dict)
    fallback_models: Dict[Tuple[str, str], Tuple[float, np.ndarray, float]] = field(default_factory=dict)
    event_offsets: Dict[Tuple[str, str], float] = field(default_factory=dict)
    global_scale: float = 0.12

    def fit(self, train_df: pd.DataFrame) -> "PerformanceNormalizer":
        """Yalnızca eğitim verisi üzerinden sürekli yaş normlarını ve branş seçilim ofsetlerini öğrenir."""
        self.cell_models.clear()
        self.fallback_models.clear()
        self.event_offsets.clear()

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
            sc = max(self.min_scale, mad)
            pos = resid[resid >= 0.0]
            neg = -resid[resid < 0.0]
            sc_fast = max(self.min_scale, float(np.median(pos)) * 1.4826) if len(pos) >= 8 else sc
            sc_slow = max(self.min_scale, float(np.median(neg)) * 1.4826) if len(neg) >= 8 else sc
            self.fallback_models[(course, ev_key)] = (
                float(reg.intercept_),
                reg.coef_.copy(),
                sc,
                sc_fast,
                sc_slow,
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
            pos = resid[resid >= 0.0]
            neg = -resid[resid < 0.0]
            scale_fast = max(self.min_scale, float(np.median(pos)) * 1.4826) if len(pos) >= 10 else scale
            scale_slow = max(self.min_scale, float(np.median(neg)) * 1.4826) if len(neg) >= 10 else scale
            all_resids.append(scale)
            self.cell_models[(course, gender, ev_key)] = CellNormModel(
                intercept=intercept,
                coef=coef,
                scale=scale,
                n_obs=n_obs,
                n_athletes=n_ath,
                scale_fast=scale_fast,
                scale_slow=scale_slow,
            )

        if all_resids:
            self.global_scale = float(np.median(all_resids))

        # Sporcu-içi branş seçilim denkleştirmesi (within-athlete event equating)
        mu_tr, _sig_tr, sig_f_tr, sig_s_tr = self.predict_expected_and_scale(agg_df)
        eq_df = agg_df[["gender", "year", "sporcu_id", "ev_key"]].copy()
        diff_tr = agg_df["log_perf"].to_numpy(dtype=float) - mu_tr
        eq_df["z_raw"] = np.where(diff_tr >= 0.0, diff_tr / sig_f_tr, diff_tr / sig_s_tr)
        eq_df = eq_df.dropna(subset=["z_raw", "gender"])
        if not eq_df.empty:
            for g_lbl, g_sub in eq_df.groupby("gender"):
                # Aynı yıl >= 2 farklı branş yüzen sporcular üzerinden bağlı graf denkleştirmesi
                ev_cnt = g_sub.groupby(["year", "sporcu_id"])["ev_key"].transform("nunique")
                multi = g_sub[ev_cnt >= 2].copy()
                if len(multi) < 50 or multi["ev_key"].nunique() < 2:
                    continue
                ev_codes, ev_uniques = pd.factorize(multi["ev_key"], sort=False)
                ay_codes, _ = pd.factorize(
                    multi["year"].astype(str) + "_" + multi["sporcu_id"].astype(str), sort=False
                )
                z_arr = multi["z_raw"].to_numpy(dtype=float)
                n_ev = len(ev_uniques)
                n_ay = int(ay_codes.max()) + 1
                ev_counts = np.bincount(ev_codes, minlength=n_ev).astype(float)
                ay_counts = np.bincount(ay_codes, minlength=n_ay).astype(float)
                offsets = np.zeros(n_ev, dtype=float)
                for _ in range(12):
                    ath_mean = np.bincount(ay_codes, weights=z_arr - offsets[ev_codes], minlength=n_ay) / np.maximum(ay_counts, 1.0)
                    raw_off = -np.bincount(ev_codes, weights=z_arr - ath_mean[ay_codes], minlength=n_ev) / np.maximum(ev_counts, 1.0)
                    # Küçük branşlarda aşırı sapmayı önlemek için EB çekilmesi + [-1.5, 1.5] kırpma
                    offsets = np.clip(raw_off * (ev_counts / (ev_counts + 50.0)), -1.5, 1.5)
                    # Gözlem ağırlıklı ortalama ofseti 0'da tut
                    w_mean = float(np.sum(offsets * ev_counts) / np.maximum(np.sum(ev_counts), 1.0))
                    offsets -= w_mean
                for idx_e, ev_k in enumerate(ev_uniques):
                    self.event_offsets[(str(g_lbl), str(ev_k))] = float(offsets[idx_e])

        return self

    def predict_expected_and_scale(self, df: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Her satır için beklenen log-performans (mu), genel ölçek, hızlı-kuyruk ve yavaş-kuyruk ölçeklerini döner."""
        n = len(df)
        mu = np.full(n, np.nan, dtype=float)
        sigma = np.full(n, self.global_scale, dtype=float)
        sigma_fast = np.full(n, self.global_scale, dtype=float)
        sigma_slow = np.full(n, self.global_scale, dtype=float)

        X_all = _age_features(df["age_exact"].to_numpy(dtype=float))
        is_m_all = (df["gender"] == "M").to_numpy(dtype=float)

        for (course, gender, ev_key), idx in df.groupby(["course", "gender", "ev_key"]).groups.items():
            pos = df.index.get_indexer(idx)
            X_sub = X_all[pos]
            m = self.cell_models.get((course, gender, ev_key))
            if m is not None:
                mu[pos] = m.intercept + X_sub @ m.coef
                sigma[pos] = m.scale
                sigma_fast[pos] = m.scale_fast if m.scale_fast is not None else m.scale
                sigma_slow[pos] = m.scale_slow if m.scale_slow is not None else m.scale
            else:
                fb = self.fallback_models.get((course, ev_key))
                if fb is not None:
                    fb_int, fb_coef, fb_scale = fb[0], fb[1], fb[2]
                    fb_f = fb[3] if len(fb) > 3 else fb_scale
                    fb_s = fb[4] if len(fb) > 4 else fb_scale
                    Xf = np.column_stack([X_sub, is_m_all[pos]])
                    mu[pos] = fb_int + Xf @ fb_coef
                    sigma[pos] = fb_scale
                    sigma_fast[pos] = fb_f
                    sigma_slow[pos] = fb_s
        return mu, sigma, sigma_fast, sigma_slow

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        """DataFrame'e `expected_log_perf`, `norm_scale` ve `z_perf` (asimetrik + seçilim düzeltmeli) sütunlarını ekler."""
        out = df.copy()
        mu, sigma, sigma_fast, sigma_slow = self.predict_expected_and_scale(out)
        out["expected_log_perf"] = mu
        out["norm_scale"] = sigma
        diff = out["log_perf"].to_numpy(dtype=float) - mu
        z_raw = np.where(diff >= 0.0, diff / sigma_fast, diff / sigma_slow)
        if self.event_offsets and "gender" in out.columns and "ev_key" in out.columns:
            offs = np.array(
                [self.event_offsets.get((str(g), str(e)), 0.0) for g, e in zip(out["gender"], out["ev_key"])],
                dtype=float,
            )
            out["z_perf_raw"] = z_raw
            out["z_perf"] = z_raw + offs
        else:
            out["z_perf"] = z_raw
        return out
