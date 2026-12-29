# -*- coding: utf-8 -*-
"""
tyf_perf_engine/features/athlete_history.py
===========================================
Sporcu bazlı P1 / P2 / P3 geçmiş, PB, gürbüz Theil-Sen trend, şok ve
sezon/biyolojik faz özniteliklerini NumPy dilimleme + np.searchsorted ile üretir.

Kesin Kurallar:
- Tüm geçmiş dilimleri: `date_days < target_date` VEYA (aynı gün ise ve her iki
  tarafta `tahmini_saat` mevcutsa `event_timestamp_sec < target_ts`).
- `tahmini_saat` boş olduğunda aynı günkü diğer branş/yarış sonuçları da
  (`neighbor_distance_z_prev`, `same_meet_cross_branch_drop` dahil) bilinmiyor (`np.nan`) sayılır.
- Trend hesaplamalarında aynı gün aynı branş gözlemleri günlük medyanla tekilleştirilir.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import BRANCH_LIST, FeatureConfig


def _theil_sen_and_r2(t_years: np.ndarray, z_vals: np.ndarray) -> tuple[float, float]:
    """
    Saf NumPy Theil-Sen medyan eğimi ve açıklanan varyans (R^2).
    t_years sıralı ve en az 2 farklı gün içermelidir.
    """
    n = len(t_years)
    if n < 2:
        return np.nan, np.nan
    span = float(t_years[-1] - t_years[0])
    if span <= 1e-6:
        return np.nan, np.nan

    # Tüm (i < j) çiftlerinin eğimleri
    idx_i, idx_j = np.triu_indices(n, k=1)
    dt = t_years[idx_j] - t_years[idx_i]
    valid_dt = dt > 1e-6
    if not np.any(valid_dt):
        return np.nan, np.nan
    slopes = (z_vals[idx_j[valid_dt]] - z_vals[idx_i[valid_dt]]) / dt[valid_dt]
    slope = float(np.median(slopes))
    intercept = float(np.median(z_vals - slope * t_years))

    pred = intercept + slope * t_years
    ss_res = float(np.sum((z_vals - pred) ** 2))
    ss_tot = float(np.sum((z_vals - np.mean(z_vals)) ** 2))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-9 else 0.0
    return slope, float(np.clip(r2, -1.0, 1.0))


def _dedup_daily_branch(
    d_arr: np.ndarray,
    t_arr: np.ndarray,
    z_arr: np.ndarray,
    b_arr: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Aynı gün aynı branştaki çoklu yüzüşleri medyan ile tekilleştirir."""
    n = len(d_arr)
    if n <= 1:
        return t_arr, z_arr, d_arr
    # Sıralı olduğu için hızlı tekilleştirme
    out_t = []
    out_z = []
    out_d = []
    # (date_day, branch_id) grupları
    keys = d_arr.astype(np.int64) * 100 + b_arr.astype(np.int64)
    order = np.argsort(keys, kind="mergesort")
    sk = keys[order]
    sz = z_arr[order]
    st = t_arr[order]
    sd = d_arr[order]
    splits = np.flatnonzero(np.diff(sk) != 0) + 1
    starts = np.concatenate(([0], splits))
    ends = np.concatenate((splits, [n]))
    for s, e in zip(starts, ends):
        out_d.append(sd[s])
        out_t.append(st[s])
        out_z.append(float(np.median(sz[s:e])))
    res_d = np.array(out_d, dtype=np.int64)
    res_t = np.array(out_t, dtype=float)
    res_z = np.array(out_z, dtype=float)
    ord_d = np.argsort(res_d, kind="mergesort")
    return res_t[ord_d], res_z[ord_d], res_d[ord_d]


def _tier_from_z(z: float) -> int:
    if not np.isfinite(z):
        return -1
    if z >= 2.33:
        return 11  # İlk %1
    if z >= 1.645:
        return 10  # İlk %5
    if z >= 1.28:
        return 9   # İlk %10
    if z >= 0.84:
        return 8   # İlk %20
    if z >= 0.52:
        return 7   # İlk %30
    if z >= 0.25:
        return 6   # İlk %40
    if z >= 0.0:
        return 5   # İlk %50
    if z >= -0.25:
        return 4
    if z >= -0.52:
        return 3
    if z >= -0.84:
        return 2
    if z >= -1.28:
        return 1
    return 0


def compute_athlete_history_features(df: pd.DataFrame, cfg: FeatureConfig) -> pd.DataFrame:
    """
    DataFrame `["sporcu_id", "date_days", "event_timestamp_sec", "result_id"]` sırasıyla gelmelidir.
    Tüm P1, P2, P3 sporcu özniteliklerini üretir ve `max_source_date_ath` sütununu döner.
    """
    n = len(df)
    min_date_days = int((pd.Timestamp(cfg.min_date) - pd.Timestamp("1970-01-01")).days)

    # Çıktı dizileri (NaN başlatılır; eksik değerler asla 0 yapılmaz)
    cols_float = [
        # P1
        "z_rel_to_best_branch", "branch_share_12m", "branch_race_count_12m",
        "z_sprint_minus_endurance", "neighbor_distance_z_prev",
        "top3_mean_z_prev", "athlete_tier_prev", "son_3_medyan", "days_gap_before_race",
        "pb_z_12m", "days_since_pb", "last_vs_pb_z_prev",
        "slope_z_6m", "slope_z_12m", "months_since_growth",
        "z_volatilite_son_6", "trend_r2",
        # P2
        "gap_to_p05", "puberty_window_weight", "cinsiyet_x_puberty_window_weight",
        "is_first_attempt", "cross_stroke_breadth_12m", "best_other_stroke_z_prev",
        "dayaniklilik_katsayisi_100_50", "dayaniklilik_katsayisi_200_100", "dayaniklilik_katsayisi_400_200",
        "best_distance_log", "national_race_share_12m",
        "pb_z_observed_history", "pb_z_24m", "history_coverage_days", "history_coverage_years",
        "is_history_left_censored", "pb_improvement_count_12m", "pb_improvement_velocity",
        "season_best_vs_pb", "acceleration_z_3m", "deceleration_score", "growth_consistency",
        "positive_trend_streak", "negative_trend_streak",
        "pb_distance_mean_son_5", "is_negative_shock_prev",
        "is_club_transfer_prev", "days_in_current_club",
        "season_race_seq", "days_since_season_start", "is_summer_peak_window",
        # P3
        "is_lgs_age_band", "is_yks_age_band", "race_freq_drop_vs_prev_year", "season_gap_months",
        "lgs_x_freq_drop", "yks_x_freq_drop", "same_meet_cross_branch_drop",
        "slope_z_3m", "projected_6m_z", "profile_consistency_across_distances",
    ]
    out_arr = {c: np.full(n, np.nan, dtype=np.float64) for c in cols_float}
    max_src_days = np.full(n, -1, dtype=np.int64)
    max_src_ts = np.full(n, -1, dtype=np.int64)

    # Girdi NumPy dizileri
    ath_ids = df["sporcu_id"].to_numpy(dtype=np.int64)
    date_days = df["date_days"].to_numpy(dtype=np.int64)
    ts_sec = df["event_timestamp_sec"].to_numpy(dtype=np.int64)
    has_ts = df["has_start_time"].to_numpy(dtype=bool)
    t_years = df["time_years"].to_numpy(dtype=np.float64)
    z_vals = df["z_perf_target"].to_numpy(dtype=np.float64)
    sec_vals = df["derece_saniye"].to_numpy(dtype=np.float64)
    branch_ids = df["branch_id"].to_numpy(dtype=np.int32)
    stroke_ids = df["stroke_id"].to_numpy(dtype=np.int32)
    dist_vals = df["mesafe"].to_numpy(dtype=np.int32)
    event_ids = df["event_id"].to_numpy(dtype=np.int64)
    club_ids = df["kulup_id"].fillna(-1).to_numpy(dtype=np.int64)
    is_nat = (df["musabaka_seviyesi"] == "Ulusal").to_numpy(dtype=bool)
    age_exact = df["age_exact"].to_numpy(dtype=np.float64)
    is_female = (df["cinsiyet"] == "F").to_numpy(dtype=bool)
    z_p05_ref = df["z_p05_ref"].to_numpy(dtype=np.float64)
    months = df["month"].to_numpy(dtype=np.int32)
    years = df["year"].to_numpy(dtype=np.int32)

    # Komşu mesafe eşleme tablosu (her branch_id için aynı stildeki yakın mesafeler)
    neighbor_map = {}
    for b_idx, b_name in enumerate(BRANCH_LIST):
        st, d_str = b_name.split("_")
        d = int(d_str)
        nbrs = []
        for b2_idx, b2_name in enumerate(BRANCH_LIST):
            st2, d2_str = b2_name.split("_")
            if st2 == st and b2_idx != b_idx:
                d2 = int(d2_str)
                if (d2 == d * 2) or (d == d2 * 2) or (d == 800 and d2 == 1500) or (d == 1500 and d2 == 800):
                    nbrs.append(b2_idx)
        neighbor_map[b_idx] = tuple(nbrs)

    # Sporcu sınırlarını bul
    splits = np.flatnonzero(np.diff(ath_ids) != 0) + 1
    starts = np.concatenate(([0], splits))
    ends = np.concatenate((splits, [n]))

    for s, e in zip(starts, ends):
        m = e - s
        if m <= 1:
            # Tek yarışı olan sporcuda tarihçe yoktur; yalnızca left_censored & first_attempt işlenebilir
            i = s
            out_arr["is_first_attempt"][i] = 1.0
            out_arr["is_history_left_censored"][i] = 1.0 if (date_days[i] - min_date_days) <= 180 else 0.0
            continue

        a_d = date_days[s:e]
        a_ts = ts_sec[s:e]
        a_hts = has_ts[s:e]
        a_t = t_years[s:e]
        a_z = z_vals[s:e]
        a_sec = sec_vals[s:e]
        a_b = branch_ids[s:e]
        a_st = stroke_ids[s:e]
        a_dist = dist_vals[s:e]
        a_ev = event_ids[s:e]
        a_cl = club_ids[s:e]
        a_nat = is_nat[s:e]
        a_yr = years[s:e]
        a_mo = months[s:e]

        for loc_i in range(m):
            g_i = s + loc_i
            cur_d = a_d[loc_i]
            cur_ts = a_ts[loc_i]
            cur_hts = a_hts[loc_i]
            cur_b = a_b[loc_i]
            cur_st = a_st[loc_i]
            cur_ev = a_ev[loc_i]
            cur_cl = a_cl[loc_i]

            # Strictly prior index sınırları:
            # 1) Kesin önceki günler: date_days < cur_d
            prev_day_end = int(np.searchsorted(a_d, cur_d, side="left"))
            # 2) Aynı gün ama saati bilinenler için: a_hts & cur_hts & a_ts < cur_ts
            same_day_end = int(np.searchsorted(a_d, cur_d, side="right"))
            if cur_hts and same_day_end > prev_day_end:
                # Aynı gün içindeki indekslerden saati olup cur_ts'ten küçük olanları dahil et
                valid_sd = [
                    k for k in range(prev_day_end, same_day_end)
                    if a_hts[k] and a_ts[k] < cur_ts
                ]
            else:
                valid_sd = []

            if prev_day_end == 0 and not valid_sd:
                out_arr["is_first_attempt"][g_i] = 1.0
                out_arr["is_history_left_censored"][g_i] = 1.0 if (cur_d - min_date_days) <= 180 else 0.0
                continue

            if valid_sd:
                hist_idx = np.concatenate((np.arange(0, prev_day_end), np.array(valid_sd, dtype=np.int64)))
            else:
                hist_idx = np.arange(0, prev_day_end)

            h_d = a_d[hist_idx]
            h_ts = a_ts[hist_idx]
            h_t = a_t[hist_idx]
            h_z = a_z[hist_idx]
            h_sec = a_sec[hist_idx]
            h_b = a_b[hist_idx]
            h_st = a_st[hist_idx]
            h_dist = a_dist[hist_idx]
            h_ev = a_ev[hist_idx]
            h_cl = a_cl[hist_idx]
            h_nat = a_nat[hist_idx]
            h_yr = a_yr[hist_idx]

            max_src_days[g_i] = int(h_d[-1])
            max_src_ts[g_i] = int(h_ts[-1])

            # Genel geçmiş kapsamı
            cov_days = float(cur_d - h_d[0])
            out_arr["history_coverage_days"][g_i] = cov_days
            out_arr["history_coverage_years"][g_i] = cov_days / 365.25
            out_arr["is_history_left_censored"][g_i] = 1.0 if (h_d[0] - min_date_days) <= 180 else 0.0
            out_arr["days_gap_before_race"][g_i] = float(cur_d - h_d[-1])

            # Genel sporcu seviyesi & form
            n_hist = len(h_z)
            top3_k = min(3, n_hist)
            top3_mean = float(np.mean(np.partition(h_z, -top3_k)[-top3_k:]))
            out_arr["top3_mean_z_prev"][g_i] = top3_mean
            out_arr["athlete_tier_prev"][g_i] = float(_tier_from_z(top3_mean))
            last3 = h_z[-3:]
            out_arr["son_3_medyan"][g_i] = float(np.median(last3))
            if n_hist >= 2:
                last6 = h_z[-6:]
                med6 = float(np.median(last6))
                mad6 = float(np.median(np.abs(last6 - med6))) * 1.4826
                out_arr["z_volatilite_son_6"][g_i] = mad6
                out_arr["is_negative_shock_prev"][g_i] = 1.0 if (h_z[-1] < med6 - 2.0 * max(mad6, 0.04)) else 0.0

            # Gap to p05
            gap_p05 = float(z_p05_ref[g_i] - top3_mean)
            out_arr["gap_to_p05"][g_i] = gap_p05

            # 12m ve 24m pencereler
            d_12m = cur_d - 365
            d_24m = cur_d - 730
            d_6m = cur_d - 180
            d_3m = cur_d - 90
            m12 = h_d >= d_12m
            m24 = h_d >= d_24m
            m6 = h_d >= d_6m
            m3 = h_d >= d_3m

            n_12m = int(np.sum(m12))
            if n_12m > 0:
                out_arr["cross_stroke_breadth_12m"][g_i] = float(len(np.unique(h_st[m12])))
                out_arr["national_race_share_12m"][g_i] = float(np.mean(h_nat[m12]))

            # Akademik şok frekans düşüşü (son 365g vs önceki 365g)
            m_prev_yr = (h_d >= (cur_d - 730)) & (h_d < d_12m)
            n_prev_yr = int(np.sum(m_prev_yr))
            if n_prev_yr > 0:
                out_arr["race_freq_drop_vs_prev_year"][g_i] = float((n_prev_yr - n_12m) / max(n_prev_yr, 1))

            # Sezon dinamikleri (Eylül başlangıçlı yüzme sezonu)
            cur_mo_v = int(a_mo[loc_i])
            cur_yr_v = int(a_yr[loc_i])
            season_start_yr = cur_yr_v if cur_mo_v >= 9 else (cur_yr_v - 1)
            season_start_day = int((pd.Timestamp(f"{season_start_yr}-09-01") - pd.Timestamp("1970-01-01")).days)
            m_season = h_d >= season_start_day
            out_arr["season_race_seq"][g_i] = float(np.sum(m_season) + 1)
            out_arr["days_since_season_start"][g_i] = float(max(0, cur_d - season_start_day))
            out_arr["is_summer_peak_window"][g_i] = 1.0 if cur_mo_v in (6, 7, 8) else 0.0
            if np.any(m_season):
                out_arr["season_gap_months"][g_i] = float((cur_d - h_d[m_season][-1]) / 30.4375)

            # Kulüp transferi & mevcut kulüpte geçen gün
            if cur_cl > 0:
                valid_cl = h_cl[h_cl > 0]
                if len(valid_cl) > 0:
                    out_arr["is_club_transfer_prev"][g_i] = 1.0 if valid_cl[-1] != cur_cl else 0.0
                    same_cl_d = h_d[(h_cl == cur_cl)]
                    if len(same_cl_d) > 0:
                        out_arr["days_in_current_club"][g_i] = float(cur_d - same_cl_d[0])

            # Aynı müsabaka içi diğer branşlardaki eşzamanlı düşüş (same_meet_cross_branch_drop)
            # Not: hist_idx zaten strictly-prior (d < cur_d veya her iki tarafta saat olup ts < cur_ts) kuralına uyar!
            m_same_ev = (h_ev == cur_ev) & (h_b != cur_b)
            if np.any(m_same_ev):
                out_arr["same_meet_cross_branch_drop"][g_i] = float(np.median(h_z[m_same_ev]) - top3_mean)

            # Sprinter vs Dayanıklılık & Mesafe tutarlılığı
            spr_m = h_dist <= 100
            end_m = h_dist >= 400
            if np.any(spr_m) and np.any(end_m):
                out_arr["z_sprint_minus_endurance"][g_i] = float(np.median(h_z[spr_m]) - np.median(h_z[end_m]))

            # Diğer branş & stil karşılaştırmaları
            other_st = h_st != cur_st
            if np.any(other_st):
                out_arr["best_other_stroke_z_prev"][g_i] = float(np.max(h_z[other_st]))

            # Dayanıklılık katsayıları (aynı stil, geçmiş en iyi süre oranları)
            same_st = h_st == cur_st
            if np.any(same_st):
                st_dist = h_dist[same_st]
                st_sec = h_sec[same_st]
                for d1, d2, cname in (
                    (50, 100, "dayaniklilik_katsayisi_100_50"),
                    (100, 200, "dayaniklilik_katsayisi_200_100"),
                    (200, 400, "dayaniklilik_katsayisi_400_200"),
                ):
                    m_d1 = st_dist == d1
                    m_d2 = st_dist == d2
                    if np.any(m_d1) and np.any(m_d2):
                        b1 = float(np.min(st_sec[m_d1]))
                        b2 = float(np.min(st_sec[m_d2]))
                        out_arr[cname][g_i] = b2 / (2.0 * b1)

            # Komşu mesafe seviyesi (strictly prior hist_idx üzerinden)
            nbrs = neighbor_map.get(int(cur_b), ())
            if nbrs:
                nbr_mask = np.isin(h_b, nbrs)
                if np.any(nbr_mask):
                    out_arr["neighbor_distance_z_prev"][g_i] = float(np.median(h_z[nbr_mask][-3:]))

            # Branş bazında en iyi mesafe ve tutarlılık
            # Her branştaki geçmiş en iyi z_perf
            uniq_b = np.unique(h_b)
            if len(uniq_b) >= 2:
                b_bests = np.array([np.max(h_z[h_b == b_u]) for b_u in uniq_b], dtype=float)
                out_arr["profile_consistency_across_distances"][g_i] = float(np.std(b_bests))
                best_b_idx = int(uniq_b[int(np.argmax(b_bests))])
                best_d_val = int(BRANCH_LIST[best_b_idx].split("_")[1])
                out_arr["best_distance_log"][g_i] = float(np.log2(best_d_val))
                best_overall_z = float(np.max(b_bests))
            else:
                best_overall_z = float(np.max(h_z))
                best_d_val = int(BRANCH_LIST[int(uniq_b[0])].split("_")[1])
                out_arr["best_distance_log"][g_i] = float(np.log2(best_d_val))

            # Hedef branş geçmişi
            m_br = h_b == cur_b
            n_br = int(np.sum(m_br))
            out_arr["is_first_attempt"][g_i] = 1.0 if n_br == 0 else 0.0
            if n_12m > 0:
                n_br_12m = int(np.sum(m12 & m_br))
                out_arr["branch_race_count_12m"][g_i] = float(n_br_12m)
                out_arr["branch_share_12m"][g_i] = float(n_br_12m / n_12m)

            if n_br > 0:
                br_d = h_d[m_br]
                br_z = h_z[m_br]
                br_t = h_t[m_br]

                pb_all = float(np.max(br_z))
                pb_idx = int(np.argmax(br_z))
                out_arr["pb_z_observed_history"][g_i] = pb_all
                out_arr["days_since_pb"][g_i] = float(cur_d - br_d[pb_idx])
                out_arr["last_vs_pb_z_prev"][g_i] = float(br_z[-1] - pb_all)
                out_arr["z_rel_to_best_branch"][g_i] = float(pb_all - best_overall_z)
                out_arr["pb_distance_mean_son_5"][g_i] = float(np.mean(br_z[-5:] - pb_all))

                br_12m = br_d >= d_12m
                if np.any(br_12m):
                    out_arr["pb_z_12m"][g_i] = float(np.max(br_z[br_12m]))
                br_24m = br_d >= d_24m
                if np.any(br_24m):
                    out_arr["pb_z_24m"][g_i] = float(np.max(br_z[br_24m]))

                br_season = br_d >= season_start_day
                if np.any(br_season):
                    out_arr["season_best_vs_pb"][g_i] = float(np.max(br_z[br_season]) - pb_all)

                # Gerçek PB iyileşme sayısı ve hızı (son 12 ay)
                run_max = -1e9
                pb_imp_dates = []
                pb_imp_vals = []
                for kd, kz in zip(br_d, br_z):
                    if kz > run_max + 1e-9:
                        if run_max > -1e8:
                            pb_imp_dates.append(kd)
                            pb_imp_vals.append(kz - run_max)
                        run_max = kz
                if pb_imp_dates:
                    imp_d_arr = np.array(pb_imp_dates, dtype=np.int64)
                    imp_v_arr = np.array(pb_imp_vals, dtype=float)
                    out_arr["months_since_growth"][g_i] = float((cur_d - imp_d_arr[-1]) / 30.4375)
                    imp_12m = imp_d_arr >= d_12m
                    out_arr["pb_improvement_count_12m"][g_i] = float(np.sum(imp_12m))
                    if np.sum(imp_12m) >= 1 and len(imp_d_arr) >= 2:
                        dt_imp = (imp_d_arr[-1] - imp_d_arr[0]) / 365.25
                        if dt_imp > 0.05:
                            out_arr["pb_improvement_velocity"][g_i] = float(np.sum(imp_v_arr) / dt_imp)

                # Pozitif/negatif ardışık seri
                if n_br >= 2:
                    dz_seq = np.diff(br_z)
                    pos_streak = 0
                    neg_streak = 0
                    for v in dz_seq[::-1]:
                        if v > 0:
                            if neg_streak > 0:
                                break
                            pos_streak += 1
                        elif v < 0:
                            if pos_streak > 0:
                                break
                            neg_streak += 1
                        else:
                            break
                    out_arr["positive_trend_streak"][g_i] = float(pos_streak)
                    out_arr["negative_trend_streak"][g_i] = float(neg_streak)
                    out_arr["growth_consistency"][g_i] = float(np.mean(dz_seq > 0))

                # Günlük tekilleştirilmiş branş serisi üzerinden gürbüz Theil-Sen trendleri
                dedup_t, dedup_z, dedup_d = _dedup_daily_branch(br_d, br_t, br_z, np.zeros(n_br, dtype=np.int32))
                if len(dedup_d) >= cfg.min_n_slope_12m:
                    m_d12 = dedup_d >= d_12m
                    if np.sum(m_d12) >= cfg.min_n_slope_12m and (dedup_d[m_d12][-1] - dedup_d[m_d12][0]) >= cfg.min_span_days_12m:
                        sl12, r2_12 = _theil_sen_and_r2(dedup_t[m_d12], dedup_z[m_d12])
                        out_arr["slope_z_12m"][g_i] = sl12
                        out_arr["trend_r2"][g_i] = r2_12

                    m_d6 = dedup_d >= d_6m
                    if np.sum(m_d6) >= cfg.min_n_slope_6m and (dedup_d[m_d6][-1] - dedup_d[m_d6][0]) >= cfg.min_span_days_6m:
                        sl6, _ = _theil_sen_and_r2(dedup_t[m_d6], dedup_z[m_d6])
                        out_arr["slope_z_6m"][g_i] = sl6
                        # projected_6m_z: ceiling_damping = clip(gap_to_p05 / 1.5, 0, 1)
                        if np.isfinite(sl6):
                            c_damp = float(np.clip(gap_p05 / cfg.ceiling_gap_scale, 0.0, 1.0))
                            out_arr["projected_6m_z"][g_i] = float(br_z[-1] + 0.5 * sl6 * c_damp)

                    # slope_z_3m ve acceleration_z_3m: n >= 3 şartı
                    m_d3 = dedup_d >= d_3m
                    if np.sum(m_d3) >= cfg.min_n_slope_3m and (dedup_d[m_d3][-1] - dedup_d[m_d3][0]) >= cfg.min_span_days_3m:
                        sl3, _ = _theil_sen_and_r2(dedup_t[m_d3], dedup_z[m_d3])
                        out_arr["slope_z_3m"][g_i] = sl3
                        # İvme: son 3m eğim - önceki 6m (d_6m..d_3m veya d_6m..cur_d) eğimi
                        if np.isfinite(sl3) and np.isfinite(out_arr["slope_z_6m"][g_i]):
                            acc = float(sl3 - out_arr["slope_z_6m"][g_i])
                            out_arr["acceleration_z_3m"][g_i] = acc
                            out_arr["deceleration_score"][g_i] = max(0.0, -acc)

    res = pd.DataFrame(out_arr, index=df.index)
    # Vektörel P1 / P2 / P3 takvim ve yaş etkileşimleri
    res["age_exact"] = age_exact
    res["cinsiyet_num"] = np.where(is_female, 0.0, 1.0)
    res["cinsiyet_x_age_exact"] = res["cinsiyet_num"] * res["age_exact"]
    res["month_sin"] = np.sin(2.0 * np.pi * months / 12.0)
    res["month_cos"] = np.cos(2.0 * np.pi * months / 12.0)
    # Sezon fazı: Eylül=0 .. Ağustos=11/12
    res["season_phase"] = ((months - 9) % 12) / 11.0

    # Yumuşak ergenlik penceresi
    pub_center = np.where(is_female, 12.75, 14.75)
    pub_hw = 1.75
    pub_w = np.exp(-0.5 * ((age_exact - pub_center) / pub_hw) ** 2)
    res["puberty_window_weight"] = pub_w
    res["cinsiyet_x_puberty_window_weight"] = res["cinsiyet_num"] * pub_w

    # Akademik şok yumuşak pencereleri
    lgs_w = np.where((age_exact >= 12.5) & (age_exact <= 15.5), np.exp(-0.5 * ((age_exact - 14.0) / 0.8) ** 2), 0.0)
    yks_w = np.where((age_exact >= 16.5) & (age_exact <= 20.0), np.exp(-0.5 * ((age_exact - 18.25) / 0.9) ** 2), 0.0)
    res["is_lgs_age_band"] = lgs_w
    res["is_yks_age_band"] = yks_w
    res["lgs_x_freq_drop"] = lgs_w * res["race_freq_drop_vs_prev_year"]
    res["yks_x_freq_drop"] = yks_w * res["race_freq_drop_vs_prev_year"]

    lvl_map = {"Il": 0.0, "Bolge": 1.0, "Ulusal": 2.0}
    res["musabaka_seviyesi_num"] = df["musabaka_seviyesi"].map(lvl_map).astype(float)
    res["okul_mu"] = df["okul_mu"].astype(float)
    res["calendar_year"] = df["year"].astype(float)
    res["max_source_date_ath"] = max_src_days
    res["max_source_ts_ath"] = max_src_ts
    return res
