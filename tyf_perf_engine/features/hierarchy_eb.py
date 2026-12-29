# -*- coding: utf-8 -*-
"""
tyf_perf_engine/features/hierarchy_eb.py
========================================
Türkiye -> Bölge -> İl -> Kulüp hiyerarşik Leave-One-Out Empirical Bayes
özelliklerini ve il kapsam güvenilirliği metriklerini üretir.

Kesin Kurallar:
- Yalnızca `date_days < target_date` (strictly prior) kayıtlar kullanılır.
- Hedef sporcunun kendi gözlemleri her seviyede hariç tutulur (Leave-One-Out).
"""

from __future__ import annotations

from typing import Dict, Tuple

import numpy as np
import pandas as pd

from .config import FeatureConfig


def _build_group_prefix_index(
    grp_keys: np.ndarray,
    date_days: np.ndarray,
    z_vals: np.ndarray,
) -> Dict[object, Tuple[np.ndarray, np.ndarray]]:
    """Her grup anahtarı için sıralı (date_days, prefix_sum_z) dizileri oluşturur."""
    order = np.argsort(date_days, kind="mergesort")
    sd = date_days[order]
    sz = z_vals[order]
    sk = grp_keys[order]

    # Grup bazında ayır
    # Not: string/int anahtarları için pandas groupby veya dict
    tmp = pd.DataFrame({"k": sk, "d": sd, "z": sz})
    idx_map: Dict[object, Tuple[np.ndarray, np.ndarray]] = {}
    for k, g in tmp.groupby("k", sort=False):
        gd = g["d"].to_numpy(dtype=np.int64)
        gz = g["z"].to_numpy(dtype=float)
        ps = np.concatenate(([0.0], np.cumsum(gz)))
        idx_map[k] = (gd, ps)
    return idx_map


def _query_window_sum_cnt(
    idx_map: Dict[object, Tuple[np.ndarray, np.ndarray]],
    key: object,
    d_start: int,
    d_end: int,
) -> Tuple[float, int]:
    """[d_start, d_end) aralığındaki toplam z ve gözlem sayısını O(log N) döner."""
    entry = idx_map.get(key)
    if entry is None:
        return 0.0, 0
    gd, ps = entry
    lo = int(np.searchsorted(gd, d_start, side="left"))
    hi = int(np.searchsorted(gd, d_end, side="left"))
    if hi <= lo:
        return 0.0, 0
    return float(ps[hi] - ps[lo]), int(hi - lo)


def compute_hierarchical_eb_features(df: pd.DataFrame, cfg: FeatureConfig) -> pd.DataFrame:
    """
    Hiyerarşik Leave-One-Out EB (Kulüp / İl / Bölge / Türkiye) ve
    il kapsam güvenilirliği özelliklerini üretir.
    """
    n = len(df)
    win = cfg.eb_window_days
    date_days = df["date_days"].to_numpy(dtype=np.int64)
    z_vals = df["z_perf_target"].to_numpy(dtype=np.float64)
    ath_ids = df["sporcu_id"].to_numpy(dtype=np.int64)

    # Kulüp sadece okul_mu == 0 ve is_ferdi == False ve kulup_id notna ise geçerli
    valid_club = (
        df["kulup_id"].notna()
        & (df["okul_mu"] == 0)
        & (~df["is_ferdi"])
    ).to_numpy(dtype=bool)
    club_keys = np.where(valid_club, df["kulup_id"].fillna(-1).astype(np.int64), -1)
    prov_keys = df["province_norm"].fillna("").to_numpy(dtype=object)
    reg_keys = df["region_norm"].fillna("diger").to_numpy(dtype=object)
    tr_keys = np.ones(n, dtype=np.int8)

    # Prefix indeksleri
    tr_idx = _build_group_prefix_index(tr_keys, date_days, z_vals)
    reg_idx = _build_group_prefix_index(reg_keys, date_days, z_vals)
    prov_idx = _build_group_prefix_index(prov_keys, date_days, z_vals)
    club_idx = _build_group_prefix_index(club_keys, date_days, z_vals)

    # Leave-one-out için (sporcu_id, grup) prefix indeksleri
    ath_tr_idx = _build_group_prefix_index(ath_ids, date_days, z_vals)
    ath_reg_keys = np.array([f"{a}|{r}" for a, r in zip(ath_ids, reg_keys)], dtype=object)
    ath_reg_idx = _build_group_prefix_index(ath_reg_keys, date_days, z_vals)
    ath_prov_keys = np.array([f"{a}|{p}" for a, p in zip(ath_ids, prov_keys)], dtype=object)
    ath_prov_idx = _build_group_prefix_index(ath_prov_keys, date_days, z_vals)
    ath_club_keys = np.array([f"{a}|{c}" for a, c in zip(ath_ids, club_keys)], dtype=object)
    ath_club_idx = _build_group_prefix_index(ath_club_keys, date_days, z_vals)

    # İl bazlı kapsam güvenilirliği indeksleri (event_date, canlı kaynak, benzersiz müsabaka)
    is_live_src = df["y_kaynak_turu"].isin(["CANLI_SONUC", "CANLI_CS", "CANLI_CS_OCR"]).to_numpy(dtype=float)
    prov_live_idx = _build_group_prefix_index(prov_keys, date_days, is_live_src)

    # Kulüp bazlı benzersiz sporcu sayısı (son 12m) ve il müsabaka sayısı için ön gruplama
    prov_ev_df = (
        df[df["province_norm"] != ""]
        .groupby(["province_norm", "event_id"], as_index=False)["date_days"]
        .min()
        .sort_values("date_days")
    )
    prov_ev_map: Dict[str, np.ndarray] = {
        p: g["date_days"].to_numpy(dtype=np.int64)
        for p, g in prov_ev_df.groupby("province_norm", sort=False)
    }

    club_ath_df = (
        df[valid_club]
        .groupby(["kulup_id", "sporcu_id"], as_index=False)["date_days"]
        .agg(["min", "max"])
        .reset_index()
    )
    # Hızlı yaklaşık için kulüp-gün-sporcu ilk/son görünüm yerine kulüp kayıtları üzerinden:
    club_ath_map: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}
    for cid, g in df[valid_club].groupby("kulup_id", sort=False):
        gd = g["date_days"].to_numpy(dtype=np.int64)
        ga = g["sporcu_id"].to_numpy(dtype=np.int64)
        ord_c = np.argsort(gd, kind="mergesort")
        club_ath_map[int(cid)] = (gd[ord_c], ga[ord_c])

    # Çıktı dizileri
    club_med_z = np.full(n, np.nan, dtype=np.float64)
    club_n_ath = np.full(n, np.nan, dtype=np.float64)
    club_shrink_w = np.full(n, np.nan, dtype=np.float64)
    prov_med_z = np.full(n, np.nan, dtype=np.float64)
    prov_shrink_w = np.full(n, np.nan, dtype=np.float64)
    prov_obs_ratio = np.full(n, np.nan, dtype=np.float64)
    prov_exp_races = np.full(n, np.nan, dtype=np.float64)
    days_last_prov_ev = np.full(n, np.nan, dtype=np.float64)
    prov_live_pct = np.full(n, np.nan, dtype=np.float64)
    max_src_days_eb = np.full(n, -1, dtype=np.int64)

    # Türkiye genel 12m ortalaması (yavaş olmayan hızlı önbellek: d_end bazlı)
    tr_cache: Dict[int, Tuple[float, int]] = {}
    tr_gd = tr_idx[1][0]

    for i in range(n):
        d_end = int(date_days[i])
        d_start = d_end - win
        aid = int(ath_ids[i])

        # Türkiye LOO
        if d_end not in tr_cache:
            tr_cache[d_end] = _query_window_sum_cnt(tr_idx, 1, d_start, d_end)
        s_tr, c_tr = tr_cache[d_end]
        sa_tr, ca_tr = _query_window_sum_cnt(ath_tr_idx, aid, d_start, d_end)
        c_tr_loo = c_tr - ca_tr
        if c_tr_loo <= 0:
            continue
        mu_tr = (s_tr - sa_tr) / c_tr_loo

        # max_source_date_eb (Türkiye penceresindeki en son gün)
        pos_tr = int(np.searchsorted(tr_gd, d_end, side="left"))
        if pos_tr > 0:
            max_src_days_eb[i] = int(tr_gd[pos_tr - 1])

        # Bölge LOO
        rk = reg_keys[i]
        s_reg, c_reg = _query_window_sum_cnt(reg_idx, rk, d_start, d_end)
        sa_reg, ca_reg = _query_window_sum_cnt(ath_reg_idx, f"{aid}|{rk}", d_start, d_end)
        c_reg_loo = c_reg - ca_reg
        if c_reg_loo > 0:
            w_reg = c_reg_loo / (c_reg_loo + cfg.eb_k_region)
            mu_reg = w_reg * ((s_reg - sa_reg) / c_reg_loo) + (1.0 - w_reg) * mu_tr
        else:
            mu_reg = mu_tr

        # İl LOO
        pk = prov_keys[i]
        if pk:
            s_p, c_p = _query_window_sum_cnt(prov_idx, pk, d_start, d_end)
            sa_p, ca_p = _query_window_sum_cnt(ath_prov_idx, f"{aid}|{pk}", d_start, d_end)
            c_p_loo = c_p - ca_p
            if c_p_loo > 0:
                w_p = c_p_loo / (c_p_loo + cfg.eb_k_province)
                mu_prov = w_p * ((s_p - sa_p) / c_p_loo) + (1.0 - w_p) * mu_reg
            else:
                w_p = 0.0
                mu_prov = mu_reg
            prov_med_z[i] = mu_prov
            prov_shrink_w[i] = w_p

            # İl kapsam metrikleri
            if c_p > 0:
                s_live, _ = _query_window_sum_cnt(prov_live_idx, pk, d_start, d_end)
                prov_live_pct[i] = float(100.0 * s_live / c_p)
            ev_arr = prov_ev_map.get(pk)
            if ev_arr is not None:
                hi_ev = int(np.searchsorted(ev_arr, d_end, side="left"))
                if hi_ev > 0:
                    days_last_prov_ev[i] = float(d_end - ev_arr[hi_ev - 1])
                lo_ev = int(np.searchsorted(ev_arr, d_start, side="left"))
                n_ev_12m = hi_ev - lo_ev
                # Önceki yıl (d_start-365 .. d_start) ile beklenen müsabaka/yarış oranı
                lo_prev = int(np.searchsorted(ev_arr, d_start - win, side="left"))
                n_ev_prev = lo_ev - lo_prev
                prov_exp_races[i] = float(n_ev_prev) if n_ev_prev > 0 else np.nan
                if n_ev_prev > 0:
                    prov_obs_ratio[i] = float(n_ev_12m / n_ev_prev)
        else:
            mu_prov = mu_reg

        # Kulüp LOO
        ck = int(club_keys[i])
        if ck > 0:
            s_c, c_c = _query_window_sum_cnt(club_idx, ck, d_start, d_end)
            sa_c, ca_c = _query_window_sum_cnt(ath_club_idx, f"{aid}|{ck}", d_start, d_end)
            c_c_loo = c_c - ca_c
            if c_c_loo > 0:
                w_c = c_c_loo / (c_c_loo + cfg.eb_k_club)
                mu_club = w_c * ((s_c - sa_c) / c_c_loo) + (1.0 - w_c) * mu_prov
            else:
                w_c = 0.0
                mu_club = mu_prov
            club_med_z[i] = mu_club
            club_shrink_w[i] = w_c

            ca_entry = club_ath_map.get(ck)
            if ca_entry is not None:
                cgd, cga = ca_entry
                lo_c = int(np.searchsorted(cgd, d_start, side="left"))
                hi_c = int(np.searchsorted(cgd, d_end, side="left"))
                if hi_c > lo_c:
                    uniq_ath = np.unique(cga[lo_c:hi_c])
                    club_n_ath[i] = float(np.sum(uniq_ath != aid))
                else:
                    club_n_ath[i] = 0.0

    # İl kapsam seviyesi (prov_obs_ratio ve gün boşluğuna göre 0/1/2)
    prov_tier = np.where(
        np.isnan(prov_med_z),
        np.nan,
        np.where((prov_shrink_w >= 0.7) & (np.nan_to_num(days_last_prov_ev, nan=999.0) <= 90.0), 2.0,
                 np.where(prov_shrink_w >= 0.3, 1.0, 0.0)),
    )

    return pd.DataFrame(
        {
            "club_median_z_12m_prev": club_med_z,
            "club_n_athletes_12m": club_n_ath,
            "club_shrinkage_weight": club_shrink_w,
            "province_median_z_12m_prev": prov_med_z,
            "province_shrinkage_weight": prov_shrink_w,
            "province_expected_races_12m": prov_exp_races,
            "observed_vs_expected_race_ratio": prov_obs_ratio,
            "days_since_last_province_event": days_last_prov_ev,
            "province_coverage_tier": prov_tier,
            "province_source_mix_live_pct": prov_live_pct,
            "is_home_province": df["is_home_province"].to_numpy(dtype=np.float64),
            "max_source_date_eb": max_src_days_eb,
        },
        index=df.index,
    )
