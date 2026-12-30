# -*- coding: utf-8 -*-
"""
tyf_perf_engine/modeling/train_v4_bias_adj.py
=============================================
Seçilim Yanlılığı (Selection Bias) Düzeltmeli v4 Referans Tablosu ve Model Kıyaslaması.
- Mevcut v2 ve v3 üretim artifaktlarına dokunulmaz.
- Tüm yeni çıktılar tyf_perf_engine/artifacts/v4/ ve audit_reports/selection_bias_v4_ablation.md olarak yazılır.
"""

from __future__ import annotations

import json
import time
from typing import Dict, List, Tuple

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, root_mean_squared_error

from ..build_reference_table_v2 import fit_v2_reference
from ..features.base_loader import load_clean_base_dataset
from ..features.config import DB_PATH, ROOT_DIR, FeatureConfig
from ..services.predict_service import TyfPredictService
from .train_v2_ablation import _apply_v2_reference, _fit_lgb_with_params, _z_to_sec_vec
from .train_v3 import (
    V2_BEST_HP,
    V3_COLS,
    V3_DIR,
    _age_band,
    _z_band,
    compute_history_and_short_ref,
)

FEAT_PQ = ROOT_DIR / "output" / "features" / "features_50m_7_20_full.parquet"
V4_DIR = ROOT_DIR / "tyf_perf_engine" / "artifacts" / "v4"
OUT_MD = ROOT_DIR / "audit_reports" / "selection_bias_v4_ablation.md"

SAME_BRANCH_Z_COLS = [
    "son_3_medyan",
    "pb_z_12m",
    "pb_z_24m",
    "pb_z_observed_history",
    "top3_mean_z_prev",
    "club_median_z_12m_prev",
    "province_median_z_12m_prev",
    "field_strength_median_z_prev",
]


def build_selection_bias_offset_table(df_feat: pd.DataFrame) -> pd.DataFrame:
    """11-18 yaş, 50m havuzda her (stil, mesafe) için 100m Serbest ile eşleşen sporcu-sezon medyan z farkını hesaplar."""
    sub = df_feat.loc[
        (df_feat["age_int"] >= 11) & (df_feat["age_int"] <= 18),
        ["sporcu_id", "event_date", "stil", "mesafe", "z_perf_target"],
    ].copy()
    sub["year"] = pd.to_datetime(sub["event_date"]).dt.year

    sb = sub.groupby(["sporcu_id", "year", "stil", "mesafe"], as_index=False)["z_perf_target"].max()
    piv = sb.pivot(index=["sporcu_id", "year"], columns=["stil", "mesafe"], values="z_perf_target")
    base = piv[("free", 100)]

    rows = []
    for st, dist in sorted(piv.columns):
        both = pd.concat([piv[(st, dist)], base], axis=1).dropna()
        diff = both.iloc[:, 0] - both.iloc[:, 1]
        rows.append({
            "stil": str(st),
            "mesafe": int(dist),
            "n_pairs": int(len(diff)),
            "median_paired_diff": round(float(diff.median()), 5),
            "mean_paired_diff": round(float(diff.mean()), 5),
            "std_paired_diff": round(float(diff.std()), 5),
        })
    return pd.DataFrame(rows).sort_values(["stil", "mesafe"]).reset_index(drop=True)


def build_v3_adj_reference_table(offset_df: pd.DataFrame) -> pd.DataFrame:
    """build_reference_table_v2.py mantığıyla referans tablosunu üretip selection_bias_offset sütununu ekler."""
    cfg = FeatureConfig()
    df_clean, _ = load_clean_base_dataset(DB_PATH, cfg)
    ref_v2, _ = fit_v2_reference(df_clean, min_scale=cfg.min_scale)

    ref_adj = ref_v2.merge(
        offset_df[["stil", "mesafe", "median_paired_diff", "n_pairs"]].rename(
            columns={"median_paired_diff": "selection_bias_offset", "n_pairs": "offset_n_pairs"}
        ),
        on=["stil", "mesafe"],
        how="left",
    )
    ref_adj["selection_bias_offset"] = ref_adj["selection_bias_offset"].fillna(0.0)
    sc = np.where(
        ref_adj["selection_bias_offset"] >= 0.0,
        ref_adj["scale_fast"],
        ref_adj["scale_slow"],
    )
    ref_adj["mu_adj_log_perf"] = (ref_adj["mu_log_perf"] + ref_adj["selection_bias_offset"] * sc).round(5)
    ref_adj["median_adj_sec"] = np.exp(-ref_adj["mu_adj_log_perf"]).round(2)
    return ref_adj


def compute_endurance_profile_distribution(
    df_feat: pd.DataFrame, offset_map: Dict[Tuple[str, int], float], adjusted: bool
) -> Dict[str, Dict[str, float]]:
    """11-18 yaş sporcular için Tablo 3 (endurance_profile dağılımı) hesaplar."""
    sub = df_feat.loc[
        (df_feat["age_int"] >= 11) & (df_feat["age_int"] <= 18),
        ["sporcu_id", "age_int", "age_exact", "stil", "mesafe", "z_perf_target"],
    ].copy()
    if adjusted:
        offs = np.array(
            [offset_map.get((str(st), int(d)), 0.0) for st, d in zip(sub["stil"], sub["mesafe"])],
            dtype=np.float64,
        )
        sub["z_perf_target"] = sub["z_perf_target"].to_numpy(dtype=np.float64) - offs

    sub["age_band"] = pd.cut(
        sub["age_int"],
        bins=[10, 12, 14, 16, 20],
        labels=["11-12", "13-14", "15-16", "17+"],
    )
    band_scores: Dict[str, List[float]] = {"11-12": [], "13-14": [], "15-16": [], "17+": []}
    for (_, ab), grp in sub.groupby(["sporcu_id", "age_band"], observed=True):
        if len(grp) < 4:
            continue
        age_ex = float(grp["age_exact"].iloc[-1])
        res = TyfPredictService._compute_endurance_window(grp, age_ex, min_per_side=2)
        if res is not None:
            band_scores[str(ab)].append(float(res["score"]))

    out: Dict[str, Dict[str, float]] = {}
    for ab in ["11-12", "13-14", "15-16", "17+"]:
        arr = np.array(band_scores[ab], dtype=float)
        n_ab = len(arr)
        out[ab] = {
            "n": n_ab,
            "sprinter": 100.0 * float((arr > 0.50).mean()) if n_ab else 0.0,
            "sprinter_egilimli": 100.0 * float(((arr > 0.15) & (arr <= 0.50)).mean()) if n_ab else 0.0,
            "dengeli": 100.0 * float(((arr >= -0.15) & (arr <= 0.15)).mean()) if n_ab else 0.0,
            "dayaniklilik_egilimli": 100.0 * float(((arr >= -0.50) & (arr < -0.15)).mean()) if n_ab else 0.0,
            "dayaniklilik": 100.0 * float((arr < -0.50).mean()) if n_ab else 0.0,
        }
    return out


def recompute_cross_branch_z_adj(df_sorted: pd.DataFrame, z_adj: np.ndarray) -> pd.DataFrame:
    """
    Sızıntısız (aynı gün hariç) z_adj tabanlı çapraz branş özniteliklerini hesaplar:
    - z_rel_to_best_branch
    - z_sprint_minus_endurance
    - neighbor_distance_z_prev
    - best_other_stroke_z_prev
    """
    n = len(df_sorted)
    z_rel_best = np.full(n, np.nan, dtype=np.float64)
    z_sp_minus_end = np.full(n, np.nan, dtype=np.float64)
    neigh_z = np.full(n, np.nan, dtype=np.float64)
    best_other_st = np.full(n, np.nan, dtype=np.float64)

    sids = df_sorted["sporcu_id"].to_numpy(dtype=np.int64)
    dates = pd.to_datetime(df_sorted["event_date"]).to_numpy(dtype="datetime64[D]").astype(np.int64)
    stils = df_sorted["stil"].astype(str).to_numpy()
    dists = df_sorted["mesafe"].to_numpy(dtype=np.int32)

    _, sp = np.unique(sids, return_index=True)
    sp = np.sort(sp)
    ends = np.append(sp[1:], n)

    for s, e in zip(sp, ends):
        # Sporcunun geçmiş yarışları: (stil, mesafe) -> son/pb z_adj
        hist_by_branch: Dict[Tuple[str, int], List[float]] = {}
        hist_by_stil: Dict[str, List[float]] = {}
        sprint_vals: List[float] = []
        endur_vals: List[float] = []

        ds = s
        while ds < e:
            cd = dates[ds]
            de = ds + 1
            while de < e and dates[de] == cd:
                de += 1

            # Mevcut gün öncesi öznitelikler
            best_all_branch_pb = np.nan
            if hist_by_branch:
                best_all_branch_pb = max(max(v) for v in hist_by_branch.values())

            sp_med = float(np.median(sprint_vals)) if sprint_vals else np.nan
            en_med = float(np.median(endur_vals)) if endur_vals else np.nan
            sp_end_diff = (sp_med - en_med) if (np.isfinite(sp_med) and np.isfinite(en_med)) else np.nan

            for i in range(ds, de):
                st_i, d_i = stils[i], int(dists[i])
                br_vals = hist_by_branch.get((st_i, d_i))
                if br_vals and np.isfinite(best_all_branch_pb):
                    z_rel_best[i] = max(br_vals) - best_all_branch_pb
                z_sp_minus_end[i] = sp_end_diff

                # Komşu mesafe (aynı stil, farklı mesafe, en yakın log-mesafe)
                same_st_cands = [
                    (abs(np.log2(d_i) - np.log2(dd)), max(vals))
                    for (sst, dd), vals in hist_by_branch.items()
                    if sst == st_i and dd != d_i
                ]
                if same_st_cands:
                    same_st_cands.sort(key=lambda x: x[0])
                    neigh_z[i] = same_st_cands[0][1]

                # Diğer stillerdeki en iyi derece
                other_st_cands = [max(vals) for sst, vals in hist_by_stil.items() if sst != st_i]
                if other_st_cands:
                    best_other_st[i] = max(other_st_cands)

            # Gün sonu geçmişe ekle
            for i in range(ds, de):
                zv = float(z_adj[i])
                if not np.isfinite(zv):
                    continue
                st_i, d_i = stils[i], int(dists[i])
                hist_by_branch.setdefault((st_i, d_i), []).append(zv)
                hist_by_stil.setdefault(st_i, []).append(zv)
                if d_i <= 100:
                    sprint_vals.append(zv)
                elif d_i >= 400:
                    endur_vals.append(zv)

            ds = de

    return pd.DataFrame(
        {
            "z_rel_to_best_branch": z_rel_best,
            "z_sprint_minus_endurance": z_sp_minus_end,
            "neighbor_distance_z_prev": neigh_z,
            "best_other_stroke_z_prev": best_other_st,
        },
        index=df_sorted.index,
    )


def main() -> None:
    t0 = time.time()
    V4_DIR.mkdir(parents=True, exist_ok=True)
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)

    full_df = pd.read_parquet(FEAT_PQ)
    full_df["year"] = pd.to_datetime(full_df["event_date"]).dt.year
    full_df = full_df.sort_values(["sporcu_id", "event_date", "result_id"]).reset_index(drop=True)

    # 1. Eşleştirilmiş Seçilim Ofset Tablosu
    offset_df = build_selection_bias_offset_table(full_df)
    offset_pq = V4_DIR / "selection_bias_offset_table.parquet"
    offset_df.to_parquet(offset_pq, index=False, compression="snappy")
    offset_map: Dict[Tuple[str, int], float] = {
        (str(r.stil), int(r.mesafe)): float(r.median_paired_diff)
        for r in offset_df.itertuples(index=False)
    }

    # 2. v3_adj Referans Tablosu & Tablo 3 (endurance_profile)
    ref_adj = build_v3_adj_reference_table(offset_df)
    ref_adj_pq = V4_DIR / "reference_distribution_50m_7_20_v3_adj.parquet"
    ref_adj.to_parquet(ref_adj_pq, index=False, compression="snappy")

    dist_old = compute_endurance_profile_distribution(full_df, offset_map, adjusted=False)
    dist_new = compute_endurance_profile_distribution(full_df, offset_map, adjusted=True)

    # 3. v3 vs v4 Model Eğitimi ve Ablation
    tr_m = full_df["split_temporal"] == "train"
    va_m = full_df["split_temporal"] == "val"
    te_m = full_df["split_temporal"] == "test"

    ref_v2, curve_v2 = fit_v2_reference(full_df.loc[tr_m])
    app_v2 = _apply_v2_reference(full_df, ref_v2, curve_v2)
    z_v2 = app_v2["z_v2"].to_numpy(dtype=np.float64)
    mu_v2 = app_v2["mu_v2"].to_numpy(dtype=np.float64)
    scf_v2 = app_v2["sc_f_v2"].to_numpy(dtype=np.float64)
    scs_v2 = app_v2["sc_s_v2"].to_numpy(dtype=np.float64)

    row_offsets = np.array(
        [offset_map.get((str(st), int(d)), 0.0) for st, d in zip(full_df["stil"], full_df["mesafe"])],
        dtype=np.float64,
    )
    z_adj = z_v2 - row_offsets

    # v3 öznitelikleri (karşılaştırma için)
    df_v3 = full_df.copy()
    hist_v3 = compute_history_and_short_ref(df_v3, z_v2)
    df_v3["total_prev_races"] = hist_v3["total_prev_races"]
    df_v3["branch_prev_count"] = hist_v3["branch_prev_count"]
    df_v3["is_first_attempt_in_branch"] = (df_v3["branch_prev_count"] == 0).astype(np.float64)
    df_v3["is_major_meet"] = (df_v3["musabaka_seviyesi_num"].fillna(0) >= 1.0).astype(np.float64)
    v3_lut = json.loads((V3_DIR / "peer_first_time_delta_z_lut.json").read_text(encoding="utf-8"))

    # v3 peer_first_time_delta_z lookup
    ab_arr = np.array([_age_band(a) for a in df_v3["age_exact"].to_numpy(dtype=float)])
    zb_v3 = np.array([_z_band(z) if np.isfinite(z) else None for z in hist_v3["z_short_ref"].to_numpy(dtype=float)], dtype=object)
    fa_arr = df_v3["is_first_attempt_in_branch"].to_numpy() == 1.0
    d_arr = df_v3["mesafe"].to_numpy(dtype=int)
    peer_v3 = np.full(len(df_v3), np.nan, dtype=np.float64)
    for i in range(len(df_v3)):
        if not fa_arr[i] or zb_v3[i] is None:
            continue
        di = int(d_arr[i])
        val = v3_lut["by_age_z_dist"].get(f"{ab_arr[i]}|{zb_v3[i]}|{di}")
        if val is None:
            val = v3_lut["by_dist_z"].get(f"{di}|{zb_v3[i]}")
        if val is None:
            val = v3_lut["by_dist"].get(str(di))
        if val is not None:
            peer_v3[i] = float(val)
    df_v3["peer_first_time_delta_z"] = peer_v3

    # v4 öznitelikleri (z_adj uzayında)
    df_v4 = full_df.copy()
    for col in SAME_BRANCH_Z_COLS:
        if col in df_v4.columns:
            df_v4[col] = df_v4[col].to_numpy(dtype=np.float64) - row_offsets

    cross_v4 = recompute_cross_branch_z_adj(df_v4, z_adj)
    for col in cross_v4.columns:
        df_v4[col] = cross_v4[col].to_numpy(dtype=np.float64)

    hist_v4 = compute_history_and_short_ref(df_v4, z_adj)
    df_v4["total_prev_races"] = hist_v4["total_prev_races"]
    df_v4["branch_prev_count"] = hist_v4["branch_prev_count"]
    df_v4["z_short_ref"] = hist_v4["z_short_ref"]
    df_v4["is_first_attempt_in_branch"] = (df_v4["branch_prev_count"] == 0).astype(np.float64)
    df_v4["is_major_meet"] = (df_v4["musabaka_seviyesi_num"].fillna(0) >= 1.0).astype(np.float64)
    df_v4["age_band_tmp"] = ab_arr
    zb_v4 = np.array([_z_band(z) if np.isfinite(z) else None for z in df_v4["z_short_ref"].to_numpy(dtype=float)], dtype=object)
    df_v4["z_band_tmp"] = zb_v4

    ga_tr_v4 = df_v4.loc[
        tr_m
        & (df_v4["branch_prev_count"] == 0)
        & (df_v4["total_prev_races"] >= 3)
        & df_v4["z_short_ref"].notna()
    ].copy()
    ga_tr_v4["dz"] = z_adj[ga_tr_v4.index] - ga_tr_v4["z_short_ref"]
    lut_3 = ga_tr_v4.groupby(["age_band_tmp", "z_band_tmp", "mesafe"])["dz"].agg(["count", "median"]).to_dict("index")
    lut_2 = ga_tr_v4.groupby(["mesafe", "z_band_tmp"])["dz"].agg(["count", "median"]).to_dict("index")
    lut_1 = ga_tr_v4.groupby("mesafe")["dz"].median().to_dict()

    peer_v4 = np.full(len(df_v4), np.nan, dtype=np.float64)
    for i in range(len(df_v4)):
        if not fa_arr[i] or zb_v4[i] is None:
            continue
        di = int(d_arr[i])
        e3 = lut_3.get((ab_arr[i], zb_v4[i], di))
        if e3 is not None and e3["count"] >= 20:
            peer_v4[i] = float(e3["median"])
            continue
        e2 = lut_2.get((di, zb_v4[i]))
        if e2 is not None and e2["count"] >= 20:
            peer_v4[i] = float(e2["median"])
            continue
        if di in lut_1:
            peer_v4[i] = float(lut_1[di])
    df_v4["peer_first_time_delta_z"] = peer_v4

    # v4 modelleri eğit
    X_tr_v4, y_tr_v4 = df_v4.loc[tr_m, V3_COLS], z_adj[tr_m]
    X_va_v4, y_va_v4 = df_v4.loc[va_m, V3_COLS], z_adj[va_m]
    X_te_v4, y_te_v4 = df_v4.loc[te_m, V3_COLS], z_adj[te_m]

    m_huber_v4 = _fit_lgb_with_params(X_tr_v4, y_tr_v4, X_va_v4, y_va_v4, V2_BEST_HP, objective="huber", alpha=1.0)
    m_q10_v4 = _fit_lgb_with_params(X_tr_v4, y_tr_v4, X_va_v4, y_va_v4, V2_BEST_HP, objective="quantile", alpha=0.10)
    m_q50_v4 = _fit_lgb_with_params(X_tr_v4, y_tr_v4, X_va_v4, y_va_v4, V2_BEST_HP, objective="quantile", alpha=0.50)
    m_q90_v4 = _fit_lgb_with_params(X_tr_v4, y_tr_v4, X_va_v4, y_va_v4, V2_BEST_HP, objective="quantile", alpha=0.90)

    m_huber_v4.booster_.save_model(str(V4_DIR / "lgbm_huber_v4.txt"))
    m_q10_v4.booster_.save_model(str(V4_DIR / "lgbm_q10_v4.txt"))
    m_q50_v4.booster_.save_model(str(V4_DIR / "lgbm_q50_v4.txt"))
    m_q90_v4.booster_.save_model(str(V4_DIR / "lgbm_q90_v4.txt"))

    # Değerlendirme (v3 vs v4) Temporal Test 2026 üzerinde
    v3_huber = lgb.Booster(model_file=str(V3_DIR / "lgbm_huber_v3.txt"))
    v3_q10 = lgb.Booster(model_file=str(V3_DIR / "lgbm_q10_v3.txt"))
    v3_q50 = lgb.Booster(model_file=str(V3_DIR / "lgbm_q50_v3.txt"))
    v3_q90 = lgb.Booster(model_file=str(V3_DIR / "lgbm_q90_v3.txt"))

    def _eval_preds(
        tag: str,
        X_v: pd.DataFrame,
        y_v: np.ndarray,
        X_t: pd.DataFrame,
        y_t: np.ndarray,
        b_hub,
        b_q10,
        b_q50,
        b_q90,
        te_offsets: np.ndarray,
    ) -> Tuple[pd.DataFrame, float]:
        vq10, vq90 = b_q10.predict(X_v), b_q90.predict(X_v)
        vlo, vhi = np.minimum(vq10, vq90), np.maximum(vq10, vq90)
        delta = float(np.quantile(np.maximum(vlo - y_v, y_v - vhi), min(0.99, 0.80 * (1.0 + 1.0 / len(y_v)))))

        thub = b_hub.predict(X_t)
        tq10, tq50, tq90 = b_q10.predict(X_t), b_q50.predict(X_t), b_q90.predict(X_t)
        tlo, thi = np.minimum(tq10, tq90) - delta, np.maximum(tq10, tq90) + delta
        tp50 = np.clip(tq50, tlo, thi)

        mu_t, scf_t, scs_t = mu_v2[te_m], scf_v2[te_m], scs_v2[te_m]
        sec_hub = _z_to_sec_vec(thub + te_offsets, mu_t, scf_t, scs_t)
        sec_p50 = _z_to_sec_vec(tp50 + te_offsets, mu_t, scf_t, scs_t)
        in_cqr = (y_t >= tlo) & (y_t <= thi)

        out_df = full_df.loc[te_m, ["stil", "mesafe", "derece_saniye"]].copy()
        out_df["sec_hub"] = sec_hub
        out_df["sec_p50"] = sec_p50
        out_df["in_cqr"] = in_cqr
        out_df["tag"] = tag
        return out_df, delta

    te_offs_zero = np.zeros(int(te_m.sum()), dtype=np.float64)
    te_offs_v4 = row_offsets[te_m]

    ev_v3, delta_v3 = _eval_preds(
        "v3", df_v3.loc[va_m, V3_COLS], z_v2[va_m], df_v3.loc[te_m, V3_COLS], z_v2[te_m],
        v3_huber, v3_q10, v3_q50, v3_q90, te_offs_zero
    )
    ev_v4, delta_v4 = _eval_preds(
        "v4", X_va_v4, y_va_v4, X_te_v4, y_te_v4,
        m_huber_v4.booster_, m_q10_v4.booster_, m_q50_v4.booster_, m_q90_v4.booster_, te_offs_v4
    )

    segments = [
        ("Tüm Temporal Test (2026)", lambda d: np.ones(len(d), dtype=bool)),
        ("50m–100m Serbest", lambda d: (d["stil"] == "free") & (d["mesafe"].isin([50, 100]))),
        ("400m / 800m / 1500m Serbest", lambda d: (d["stil"] == "free") & (d["mesafe"].isin([400, 800, 1500]))),
        ("200m IM", lambda d: (d["stil"] == "medley") & (d["mesafe"] == 200)),
        ("400m IM", lambda d: (d["stil"] == "medley") & (d["mesafe"] == 400)),
    ]

    # Rapor oluştur
    lines = [
        "# Seçilim Yanlılığı (Selection Bias) Düzeltmeli `v4` Referans Tablosu ve Model Kıyaslaması",
        "",
        f"- **Üretim Süresi:** `{time.time() - t0:.1f}s`",
        f"- **Çıktılar:** `tyf_perf_engine/artifacts/v4/selection_bias_offset_table.parquet`, `reference_distribution_50m_7_20_v3_adj.parquet`, `lgbm_*_v4.txt`",
        f"- **CQR Delta (`val`):** `v3 = {delta_v3:.5f}`, `v4 = {delta_v4:.5f}`",
        "",
        "## 1. Eşleştirilmiş Seçilim Ofsetleri (`100m Serbest` Referanslı, 11–18 Yaş)",
        "| Stil | Mesafe | `n` (Eşleşen Sporcu-Sezon) | Medyan Fark (`SD`) | Ortalama Fark (`SD`) | Std. Sapma |",
        "| :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in offset_df.itertuples(index=False):
        lines.append(f"| {r.stil} | {r.mesafe} | {r.n_pairs:,} | {r.median_paired_diff:+.4f} | {r.mean_paired_diff:+.4f} | {r.std_paired_diff:.4f} |")

    lines += [
        "",
        "## 2. `endurance_profile` Dağılımı: Eski (`v3` Ham) vs. Yeni (`v3_adj` Seçilim Düzeltmeli)",
        "| Yaş Bandı | Versiyon | `n` | Sprinter (`>+0.50`) | Sprinter Eğilimli (`+0.15..+0.50`) | Dengeli (`-0.15..+0.15`) | Dayanıklılık Eğilimli (`-0.50..-0.15`) | Dayanıklılık (`<-0.50`) |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for ab in ["11-12", "13-14", "15-16", "17+"]:
        for lbl, dmap in [("Eski (Ham)", dist_old[ab]), ("Yeni (z_adj)", dist_new[ab])]:
            lines.append(
                f"| {ab} | {lbl} | {dmap['n']:,} | %{dmap['sprinter']:.1f} | %{dmap['sprinter_egilimli']:.1f} | %{dmap['dengeli']:.1f} | %{dmap['dayaniklilik_egilimli']:.1f} | %{dmap['dayaniklilik']:.1f} |"
            )

    lines += [
        "",
        "## 3. `v3` vs. `v4` Temporal Test (2026) Kıyaslaması (`LGBM_Huber` + `CQR`)",
        "| Segment | `n` | v3 MAE (sn) | v4 MAE (sn) | Fark (MAE) | v3 RMSE (sn) | v4 RMSE (sn) | v3 Bias (sn) | v4 Bias (sn) | v3 CQR %80 | v4 CQR %80 |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for seg_name, fn in segments:
        m3 = ev_v3[fn(ev_v3)]
        m4 = ev_v4[fn(ev_v4)]
        mae3 = float(mean_absolute_error(m3["derece_saniye"], m3["sec_hub"]))
        mae4 = float(mean_absolute_error(m4["derece_saniye"], m4["sec_hub"]))
        rmse3 = float(root_mean_squared_error(m3["derece_saniye"], m3["sec_hub"]))
        rmse4 = float(root_mean_squared_error(m4["derece_saniye"], m4["sec_hub"]))
        bias3 = float(np.mean(m3["sec_hub"] - m3["derece_saniye"]))
        bias4 = float(np.mean(m4["sec_hub"] - m4["derece_saniye"]))
        cqr3 = 100.0 * float(m3["in_cqr"].mean())
        cqr4 = 100.0 * float(m4["in_cqr"].mean())
        lines.append(
            f"| {seg_name} | {len(m3):,} | {mae3:.3f} | {mae4:.3f} | {mae4 - mae3:+.3f} | {rmse3:.3f} | {rmse4:.3f} | {bias3:+.3f} | {bias4:+.3f} | %{cqr3:.1f} | %{cqr4:.1f} |"
        )

    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
