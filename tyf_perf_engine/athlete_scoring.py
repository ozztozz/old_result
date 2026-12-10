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

from typing import Optional, Tuple

import numpy as np
import pandas as pd


TIER_ORDER = [
    ("%90–%100", 0.0),
    ("%80–%90", 10.0),
    ("%70–%80", 20.0),
    ("%60–%70", 30.0),
    ("%50–%60", 40.0),
    ("İlk %50", 50.0),
    ("İlk %40", 60.0),
    ("İlk %30", 70.0),
    ("İlk %20", 80.0),
    ("İlk %10", 90.0),
    ("İlk %5 (Elit)", 95.0),
    ("İlk %1 (Zirve)", 99.0),
]


def _assign_level_tier(pct: float) -> Tuple[str, int]:
    """Yüzdelik dilimden (0..100) antrenör dostu seviye dilimi ve sıra indeksi döner."""
    if not np.isfinite(pct):
        return ("Belirsiz", -1)
    for idx in range(len(TIER_ORDER) - 1, -1, -1):
        label, threshold = TIER_ORDER[idx]
        if pct >= threshold:
            return (label, idx)
    return (TIER_ORDER[0][0], 0)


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
    out["level_z"] = out["u_ath0"] if "u_ath0" in out.columns else out["mean_z"]
    out["level_percentile"] = np.nan
    out["level_tier"] = "Belirsiz"
    out["peer_dev_percentile"] = np.nan

    elig_mask = out["rank_eligible"]
    if elig_mask.any():
        out.loc[elig_mask, "dev_percentile"] = (
            out.loc[elig_mask, "dev_score"].rank(pct=True, method="average") * 100.0
        )

    lvl_mask = out["level_z"].notna() & (out["n_races"] >= 1)
    if lvl_mask.any():
        out.loc[lvl_mask, "level_percentile"] = (
            out.loc[lvl_mask, "level_z"].rank(pct=True, method="average") * 100.0
        )
        out.loc[lvl_mask, "level_tier"] = [
            _assign_level_tier(float(p))[0] for p in out.loc[lvl_mask, "level_percentile"]
        ]

    if elig_mask.any():
        # Kendi seviye dilimindeki rakiplere göre ilerleme yüzdeliği (peer_dev_percentile)
        for _tier, grp_idx in out[elig_mask].groupby("level_tier").groups.items():
            if len(grp_idx) >= 5:
                out.loc[grp_idx, "peer_dev_percentile"] = (
                    out.loc[grp_idx, "dev_score"].rank(pct=True, method="average") * 100.0
                )
            else:
                out.loc[grp_idx, "peer_dev_percentile"] = out.loc[grp_idx, "dev_percentile"]
    return out


def score_athletes_quarterly(
    z_df: pd.DataFrame,
    meet_effects_by_gender: Optional[dict[str, pd.DataFrame]] = None,
) -> pd.DataFrame:
    """
    3'er aylık dönemler (YYYY-Qn) için sporcu seviye, dilim, dilim atlama ve
    seviye-düzeltmeli dönemsel ilerleme (`adj_delta_z`) serisini üretir.
    """
    if z_df.empty or "event_dt" not in z_df.columns:
        return pd.DataFrame()

    work = z_df.dropna(subset=["z_perf", "sporcu_id", "event_dt"]).copy()
    if work.empty:
        return pd.DataFrame()

    # Müsabaka etkisini çıkar (varsa)
    meet_eff_map: dict[tuple[str, int], float] = {}
    if meet_effects_by_gender:
        for g_code, mdf in meet_effects_by_gender.items():
            if mdf is not None and not mdf.empty:
                for r in mdf.itertuples(index=False):
                    meet_eff_map[(str(g_code), int(r.event_id))] = float(r.meet_effect)

    work["z_clean"] = work["z_perf"].to_numpy(dtype=float) - np.array(
        [meet_eff_map.get((str(g), int(eid)), 0.0) for g, eid in zip(work["gender"], work["event_id"])],
        dtype=float,
    )
    work["quarter"] = pd.to_datetime(work["event_dt"]).dt.to_period("Q").astype(str)

    # Ana branş ağırlıklandırması (pencere içi start sayısına göre)
    ev_n = work.groupby(["sporcu_id", "ev_key"])["ev_key"].transform("count").to_numpy(dtype=float)
    work["w_obs"] = np.minimum(1.0, 0.35 + 0.65 * np.log1p(np.maximum(ev_n - 1.0, 0.0)) / np.log1p(4.0))
    work["_wz"] = work["z_clean"].to_numpy(dtype=float) * work["w_obs"].to_numpy(dtype=float)

    qdf = (
        work.groupby(["gender", "sporcu_id", "quarter"], as_index=False)
        .agg(
            n_races=("result_id", "count"),
            w_sum=("w_obs", "sum"),
            wz_sum=("_wz", "sum"),
            best_z=("z_clean", "max"),
        )
        .sort_values(["gender", "sporcu_id", "quarter"])
        .reset_index(drop=True)
    )
    qdf["level_z"] = qdf["wz_sum"] / np.maximum(qdf["w_sum"], 1e-6)
    qdf["index_50"] = np.clip(50.0 + 15.0 * qdf["level_z"], 1.0, 99.0)

    # Aynı cinsiyet ve çeyrek içindeki seviye yüzdeliği & dilimi
    qdf["level_percentile"] = (
        qdf.groupby(["gender", "quarter"])["level_z"].rank(pct=True, method="average") * 100.0
    )
    tiers = [_assign_level_tier(float(p)) for p in qdf["level_percentile"]]
    qdf["level_tier"] = [t[0] for t in tiers]
    qdf["tier_idx"] = [t[1] for t in tiers]

    # Önceki aktif çeyreğe göre ham fark ve seviye-düzeltmeli gelişim (adj_delta_z)
    qdf["prev_level_z"] = qdf.groupby(["gender", "sporcu_id"])["level_z"].shift(1)
    qdf["delta_z"] = qdf["level_z"] - qdf["prev_level_z"]
    qdf["cum_delta_z"] = qdf["level_z"] - qdf.groupby(["gender", "sporcu_id"])["level_z"].transform("first")

    qdf["adj_delta_z"] = np.nan
    for g_code, grp_idx in qdf.groupby("gender").groups.items():
        sub = qdf.loc[grp_idx].dropna(subset=["prev_level_z", "delta_z"])
        if len(sub) >= 30:
            slope, intercept = np.polyfit(
                sub["prev_level_z"].to_numpy(dtype=float),
                sub["delta_z"].to_numpy(dtype=float),
                1,
            )
            qdf.loc[sub.index, "adj_delta_z"] = sub["delta_z"] - (intercept + slope * sub["prev_level_z"])
        else:
            qdf.loc[sub.index, "adj_delta_z"] = sub["delta_z"]

    # Dilim atlama kontrolü: tek yarışlık (n_races < 2) sahte sıçramaları önle
    reliable = qdf[qdf["n_races"] >= 2].copy()
    reliable["prev_tier"] = reliable.groupby(["gender", "sporcu_id"])["level_tier"].shift(1)
    reliable["prev_tier_idx"] = reliable.groupby(["gender", "sporcu_id"])["tier_idx"].shift(1)
    reliable["tier_change_steps"] = (reliable["tier_idx"] - reliable["prev_tier_idx"]).astype("Int64")
    reliable["tier_jumped"] = reliable["tier_change_steps"].fillna(0) > 0
    reliable["tier_change_label"] = np.where(
        reliable["prev_tier"].notna() & (reliable["tier_change_steps"] != 0),
        reliable["prev_tier"].astype(str) + " → " + reliable["level_tier"].astype(str),
        "",
    )

    qdf = qdf.merge(
        reliable[["gender", "sporcu_id", "quarter", "prev_tier", "tier_change_steps", "tier_jumped", "tier_change_label"]],
        on=["gender", "sporcu_id", "quarter"],
        how="left",
    )
    qdf["tier_jumped"] = qdf["tier_jumped"].fillna(False).astype(bool)
    qdf["tier_change_label"] = qdf["tier_change_label"].fillna("")
    return qdf[[
        "sporcu_id", "gender", "quarter", "n_races", "level_z", "best_z",
        "index_50", "level_percentile", "level_tier", "delta_z", "adj_delta_z",
        "cum_delta_z", "prev_tier", "tier_change_steps", "tier_jumped", "tier_change_label",
    ]]
