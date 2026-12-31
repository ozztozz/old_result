# -*- coding: utf-8 -*-
"""
tyf_perf_engine/experiments/train_eval_v5_exp.py
================================================
v5 Deneysel Eğitim ve v4 vs v5 Geçiş Kapısı (2026 Temporal Test) Değerlendirmesi.
- Mevcut v4 dosyalarına dokunmaz; v5 çıktılarını tyf_perf_engine/artifacts/v5/ altına yazar.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

import lightgbm as lgb
import numpy as np
import pandas as pd

ROOT = Path(r"c:\Users\OZDEN\Desktop\old_result")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tyf_perf_engine.build_reference_table_v2 import fit_v2_reference
from tyf_perf_engine.modeling.train_v2_ablation import _apply_v2_reference, _fit_lgb_with_params, _z_to_sec_vec
from tyf_perf_engine.modeling.train_v3 import V2_BEST_HP, V3_COLS, _age_band, _z_band, compute_history_and_short_ref
from tyf_perf_engine.modeling.train_v4_bias_adj import SAME_BRANCH_Z_COLS, recompute_cross_branch_z_adj

FEAT_PQ = ROOT / "output" / "features" / "features_50m_7_20_full.parquet"
V4_DIR = ROOT / "tyf_perf_engine" / "artifacts" / "v4"
V5_DIR = ROOT / "tyf_perf_engine" / "artifacts" / "v5"

V5_EXTRA_COLS = [
    "slope_last3_z",
    "age_x_slope_6m",
    "dist_log_x_slope_6m",
    "age_x_last_vs_pb",
    "slope_6m_x_days_pb",
]
V5_COLS = list(V3_COLS) + V5_EXTRA_COLS


def _age_group(age_int: int) -> str:
    if age_int <= 12:
        return "10–12"
    if age_int <= 15:
        return "13–15"
    if age_int <= 18:
        return "16–18"
    return "19+"


def _dist_group(mesafe: int) -> str:
    if mesafe in (50, 100):
        return "Kısa"
    if mesafe in (200, 400):
        return "Orta"
    return "Uzun"


def compute_slope_last3_z(df_sorted: pd.DataFrame, z_adj: np.ndarray) -> np.ndarray:
    """
    Her satır için aynı (sporcu_id, stil, mesafe) içinde yarış tarihi ÖNCESİNDEKİ
    son 3 yarışın tarih aralığına göre doğrusal z-eğimi (SD/yıl, >=7 gün aralıklı).
    """
    n = len(df_sorted)
    out = np.full(n, np.nan, dtype=np.float64)

    sids = df_sorted["sporcu_id"].to_numpy(dtype=np.int64)
    dates = pd.to_datetime(df_sorted["event_date"]).to_numpy(dtype="datetime64[D]").astype(np.int64)
    stils = df_sorted["stil"].astype(str).to_numpy()
    dists = df_sorted["mesafe"].to_numpy(dtype=np.int32)

    _, sp = np.unique(sids, return_index=True)
    sp = np.sort(sp)
    ends = np.append(sp[1:], n)

    for s, e in zip(sp, ends):
        hist_br: Dict[Tuple[str, int], List[Tuple[int, float]]] = {}
        ds = s
        while ds < e:
            cd = dates[ds]
            de = ds + 1
            while de < e and dates[de] == cd:
                de += 1

            for i in range(ds, de):
                pts = hist_br.get((stils[i], int(dists[i])))
                if pts and len(pts) >= 2:
                    last3 = pts[-3:]
                    t0 = last3[0][0]
                    span = last3[-1][0] - t0
                    if span >= 7:
                        t_arr = np.array([p[0] - t0 for p in last3], dtype=np.float64)
                        z_arr = np.array([p[1] for p in last3], dtype=np.float64)
                        if np.std(t_arr) > 1e-6:
                            sl = float(np.polyfit(t_arr, z_arr, 1)[0]) * 365.25
                            out[i] = float(np.clip(sl, -10.0, 10.0))

            for i in range(ds, de):
                zv = float(z_adj[i])
                if np.isfinite(zv):
                    hist_br.setdefault((stils[i], int(dists[i])), []).append((int(cd), zv))
            ds = de

    return out


def _assign_profiles(df: pd.DataFrame) -> np.ndarray:
    slope_eff = np.where(np.isfinite(df["slope_6m"]), df["slope_6m"], df["slope_12m"])
    mask_a = (
        np.isfinite(slope_eff)
        & (slope_eff >= -0.05)
        & (slope_eff <= 0.05)
        & np.isfinite(df["last_vs_pb"])
        & (np.abs(df["last_vs_pb"]) <= 0.15)
    )
    mask_b = ((df["slope_6m"] > 0.15) | (df["pos_streak"] >= 2)) & (~mask_a)
    mask_c = (
        (df["slope_6m"] < -0.15)
        | (df["neg_streak"] >= 2)
        | (df["last_vs_pb"] < -0.25)
    ) & (~mask_a) & (~mask_b)
    prof = np.full(len(df), "Diğer", dtype=object)
    prof[mask_a] = "A"
    prof[mask_b] = "B"
    prof[mask_c] = "C"
    return prof


def _metrics(sub: pd.DataFrame, pred_col: str, cqr_col: str, bw_col: str) -> dict:
    err_z = sub["actual_z"] - sub[pred_col]
    pred_sec = sub[f"{pred_col}_sec"]
    err_sec = sub["actual_sec"] - pred_sec
    return {
        "n": int(len(sub)),
        "bias_z": round(float(err_z.mean()), 4),
        "bias_sec": round(float(err_sec.mean()), 3),
        "mae_z": round(float(np.abs(err_z).mean()), 4),
        "mae_sec": round(float(np.abs(err_sec).mean()), 3),
        "mae_pct": round(float((np.abs(err_sec) / sub["actual_sec"] * 100.0).mean()), 2),
        "cqr": round(100.0 * float(sub[cqr_col].mean()), 1),
        "bw": round(float(sub[bw_col].mean()), 2),
    }


def main() -> None:
    t0 = time.time()
    V5_DIR.mkdir(parents=True, exist_ok=True)

    full_df = pd.read_parquet(FEAT_PQ)
    full_df["year"] = pd.to_datetime(full_df["event_date"]).dt.year
    full_df = full_df.sort_values(["sporcu_id", "event_date", "result_id"]).reset_index(drop=True)

    offset_df = pd.read_parquet(V4_DIR / "selection_bias_offset_table.parquet")
    offset_map = {
        (str(r.stil), int(r.mesafe)): float(r.median_paired_diff)
        for r in offset_df.itertuples(index=False)
    }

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

    # v4 taban öznitelikleri
    df_v5 = full_df.copy()
    for col in SAME_BRANCH_Z_COLS:
        if col in df_v5.columns:
            df_v5[col] = df_v5[col].to_numpy(dtype=np.float64) - row_offsets

    cross_v4 = recompute_cross_branch_z_adj(df_v5, z_adj)
    for col in cross_v4.columns:
        df_v5[col] = cross_v4[col].to_numpy(dtype=np.float64)

    hist_v4 = compute_history_and_short_ref(df_v5, z_adj)
    df_v5["total_prev_races"] = hist_v4["total_prev_races"]
    df_v5["branch_prev_count"] = hist_v4["branch_prev_count"]
    df_v5["z_short_ref"] = hist_v4["z_short_ref"]
    df_v5["is_first_attempt_in_branch"] = (df_v5["branch_prev_count"] == 0).astype(np.float64)
    df_v5["is_major_meet"] = (df_v5["musabaka_seviyesi_num"].fillna(0) >= 1.0).astype(np.float64)

    ab_arr = np.array([_age_band(a) for a in df_v5["age_exact"].to_numpy(dtype=float)])
    zb_v4 = np.array(
        [_z_band(z) if np.isfinite(z) else None for z in df_v5["z_short_ref"].to_numpy(dtype=float)],
        dtype=object,
    )
    df_v5["age_band_tmp"] = ab_arr
    df_v5["z_band_tmp"] = zb_v4
    fa_arr = df_v5["is_first_attempt_in_branch"].to_numpy() == 1.0
    d_arr = df_v5["mesafe"].to_numpy(dtype=int)

    ga_tr = df_v5.loc[
        tr_m & (df_v5["branch_prev_count"] == 0) & (df_v5["total_prev_races"] >= 3) & df_v5["z_short_ref"].notna()
    ].copy()
    ga_tr["dz"] = z_adj[ga_tr.index] - ga_tr["z_short_ref"]
    lut_3 = ga_tr.groupby(["age_band_tmp", "z_band_tmp", "mesafe"])["dz"].agg(["count", "median"]).to_dict("index")
    lut_2 = ga_tr.groupby(["mesafe", "z_band_tmp"])["dz"].agg(["count", "median"]).to_dict("index")
    lut_1 = ga_tr.groupby("mesafe")["dz"].median().to_dict()

    peer_v4 = np.full(len(df_v5), np.nan, dtype=np.float64)
    for i in range(len(df_v5)):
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
    df_v5["peer_first_time_delta_z"] = peer_v4

    # 5 yeni v5 özniteliği
    df_v5["slope_last3_z"] = compute_slope_last3_z(df_v5, z_adj)
    age_ex = df_v5["age_exact"].to_numpy(dtype=np.float64)
    sl6 = df_v5["slope_z_6m"].to_numpy(dtype=np.float64)
    dist_log = np.log(df_v5["mesafe"].to_numpy(dtype=np.float64))
    lvpb = df_v5["last_vs_pb_z_prev"].to_numpy(dtype=np.float64)
    dspb = df_v5["days_since_pb"].to_numpy(dtype=np.float64)

    df_v5["age_x_slope_6m"] = age_ex * sl6
    df_v5["dist_log_x_slope_6m"] = dist_log * sl6
    df_v5["age_x_last_vs_pb"] = age_ex * lvpb
    df_v5["slope_6m_x_days_pb"] = sl6 * dspb

    # v5 modelleri eğit
    X_tr, y_tr = df_v5.loc[tr_m, V5_COLS], z_adj[tr_m]
    X_va, y_va = df_v5.loc[va_m, V5_COLS], z_adj[va_m]
    X_te, y_te = df_v5.loc[te_m, V5_COLS], z_adj[te_m]

    print(f"Training v5 models ({len(V5_COLS)} features)...")
    m_hub = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="huber", alpha=1.0)
    m_q10 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.10)
    m_q50 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.50)
    m_q90 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.90)

    m_hub.booster_.save_model(str(V5_DIR / "lgbm_huber_v5.txt"))
    m_q10.booster_.save_model(str(V5_DIR / "lgbm_q10_v5.txt"))
    m_q50.booster_.save_model(str(V5_DIR / "lgbm_q50_v5.txt"))
    m_q90.booster_.save_model(str(V5_DIR / "lgbm_q90_v5.txt"))

    # v4 modelleri yükle
    v4_hub = lgb.Booster(model_file=str(V4_DIR / "lgbm_huber_v4.txt"))
    v4_q10 = lgb.Booster(model_file=str(V4_DIR / "lgbm_q10_v4.txt"))
    v4_q90 = lgb.Booster(model_file=str(V4_DIR / "lgbm_q90_v4.txt"))

    # Val CQR deltaları (v4 global, v5 global, v5 koşullu n_val>=200)
    v4_vq10, v4_vq90 = v4_q10.predict(df_v5.loc[va_m, V3_COLS]), v4_q90.predict(df_v5.loc[va_m, V3_COLS])
    v4_vscores = np.maximum(np.minimum(v4_vq10, v4_vq90) - y_va, y_va - np.maximum(v4_vq10, v4_vq90))
    delta_v4_g = float(np.quantile(v4_vscores, min(0.99, 0.80 * (1.0 + 1.0 / len(y_va)))))

    v5_vq10, v5_vq90 = m_q10.booster_.predict(X_va), m_q90.booster_.predict(X_va)
    v5_vscores = np.maximum(np.minimum(v5_vq10, v5_vq90) - y_va, y_va - np.maximum(v5_vq10, v5_vq90))
    delta_v5_g = float(np.quantile(v5_vscores, min(0.99, 0.80 * (1.0 + 1.0 / len(y_va)))))

    va_ag = np.array([_age_group(a) for a in df_v5.loc[va_m, "age_int"].to_numpy(dtype=int)])
    va_dg = np.array([_dist_group(d) for d in df_v5.loc[va_m, "mesafe"].to_numpy(dtype=int)])
    cond_deltas_v5: Dict[str, float] = {}
    for ag in ["10–12", "13–15", "16–18", "19+"]:
        for dg in ["Kısa", "Orta", "Uzun"]:
            mc = (va_ag == ag) & (va_dg == dg)
            nc = int(mc.sum())
            if nc >= 200:
                cond_deltas_v5[f"{ag}|{dg}"] = round(
                    float(np.quantile(v5_vscores[mc], min(0.99, 0.80 * (1.0 + 1.0 / nc)))), 5
                )
            else:
                cond_deltas_v5[f"{ag}|{dg}"] = round(delta_v5_g, 5)

    meta = {
        "v5_features": V5_COLS,
        "val_cqr_delta_global": round(delta_v5_g, 5),
        "val_cqr_delta_cond": cond_deltas_v5,
        "train_seconds": round(time.time() - t0, 1),
    }
    (V5_DIR / "v5_meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    # Val bias stability check
    v4_vp = v4_hub.predict(df_v5.loc[va_m, V3_COLS])
    v5_vp = m_hub.booster_.predict(X_va)

    # Test tahminleri
    te_offs = row_offsets[te_m]
    mu_t, scf_t, scs_t = mu_v2[te_m], scf_v2[te_m], scs_v2[te_m]
    te_ag = np.array([_age_group(a) for a in df_v5.loc[te_m, "age_int"].to_numpy(dtype=int)])
    te_dg = np.array([_dist_group(d) for d in df_v5.loc[te_m, "mesafe"].to_numpy(dtype=int)])

    v4_tp = v4_hub.predict(df_v5.loc[te_m, V3_COLS])
    v4_tq10, v4_tq90 = v4_q10.predict(df_v5.loc[te_m, V3_COLS]), v4_q90.predict(df_v5.loc[te_m, V3_COLS])
    v4_lo = np.minimum(v4_tq10, v4_tq90) - delta_v4_g
    v4_hi = np.maximum(v4_tq10, v4_tq90) + delta_v4_g

    v5_tp = m_hub.booster_.predict(X_te)
    v5_tq10, v5_tq90 = m_q10.booster_.predict(X_te), m_q90.booster_.predict(X_te)
    v5_lo_g = np.minimum(v5_tq10, v5_tq90) - delta_v5_g
    v5_hi_g = np.maximum(v5_tq10, v5_tq90) + delta_v5_g
    te_cd = np.array([cond_deltas_v5[f"{ag}|{dg}"] for ag, dg in zip(te_ag, te_dg)], dtype=np.float64)
    v5_lo_c = np.minimum(v5_tq10, v5_tq90) - te_cd
    v5_hi_c = np.maximum(v5_tq10, v5_tq90) + te_cd

    eval_df = pd.DataFrame({
        "age_grp": te_ag,
        "dist_grp": te_dg,
        "slope_6m": df_v5.loc[te_m, "slope_z_6m"].to_numpy(dtype=np.float64),
        "slope_12m": df_v5.loc[te_m, "slope_z_12m"].to_numpy(dtype=np.float64),
        "last_vs_pb": df_v5.loc[te_m, "last_vs_pb_z_prev"].to_numpy(dtype=np.float64),
        "pos_streak": df_v5.loc[te_m, "positive_trend_streak"].to_numpy(dtype=np.float64),
        "neg_streak": df_v5.loc[te_m, "negative_trend_streak"].to_numpy(dtype=np.float64),
        "actual_z": y_te,
        "actual_sec": df_v5.loc[te_m, "derece_saniye"].to_numpy(dtype=np.float64),
        "v4": v4_tp,
        "v4_sec": _z_to_sec_vec(v4_tp + te_offs, mu_t, scf_t, scs_t),
        "v4_cqr": (y_te >= v4_lo) & (y_te <= v4_hi),
        "v4_bw": _z_to_sec_vec(v4_lo + te_offs, mu_t, scf_t, scs_t) - _z_to_sec_vec(v4_hi + te_offs, mu_t, scf_t, scs_t),
        "v5": v5_tp,
        "v5_sec": _z_to_sec_vec(v5_tp + te_offs, mu_t, scf_t, scs_t),
        "v5_cqr_g": (y_te >= v5_lo_g) & (y_te <= v5_hi_g),
        "v5_bw_g": _z_to_sec_vec(v5_lo_g + te_offs, mu_t, scf_t, scs_t) - _z_to_sec_vec(v5_hi_g + te_offs, mu_t, scf_t, scs_t),
        "v5_cqr_c": (y_te >= v5_lo_c) & (y_te <= v5_hi_c),
        "v5_bw_c": _z_to_sec_vec(v5_lo_c + te_offs, mu_t, scf_t, scs_t) - _z_to_sec_vec(v5_hi_c + te_offs, mu_t, scf_t, scs_t),
    })
    eval_df["profile"] = _assign_profiles(eval_df)

    val_eval = pd.DataFrame({
        "age_grp": va_ag,
        "dist_grp": va_dg,
        "slope_6m": df_v5.loc[va_m, "slope_z_6m"].to_numpy(dtype=np.float64),
        "slope_12m": df_v5.loc[va_m, "slope_z_12m"].to_numpy(dtype=np.float64),
        "last_vs_pb": df_v5.loc[va_m, "last_vs_pb_z_prev"].to_numpy(dtype=np.float64),
        "pos_streak": df_v5.loc[va_m, "positive_trend_streak"].to_numpy(dtype=np.float64),
        "neg_streak": df_v5.loc[va_m, "negative_trend_streak"].to_numpy(dtype=np.float64),
        "actual_z": y_va,
        "v4": v4_vp,
        "v5": v5_vp,
    })
    val_eval["profile"] = _assign_profiles(val_eval)

    segments = [
        ("Genel (2026 Test)", np.ones(len(eval_df), dtype=bool), np.ones(len(val_eval), dtype=bool)),
        ("A — İstikrarlı", eval_df["profile"] == "A", val_eval["profile"] == "A"),
        ("B — Hızlı Gelişen", eval_df["profile"] == "B", val_eval["profile"] == "B"),
        ("C — Gerileyen", eval_df["profile"] == "C", val_eval["profile"] == "C"),
        ("16–18 × Uzun × C", (eval_df["age_grp"] == "16–18") & (eval_df["dist_grp"] == "Uzun") & (eval_df["profile"] == "C"),
         (val_eval["age_grp"] == "16–18") & (val_eval["dist_grp"] == "Uzun") & (val_eval["profile"] == "C")),
        ("19+ × Orta × C", (eval_df["age_grp"] == "19+") & (eval_df["dist_grp"] == "Orta") & (eval_df["profile"] == "C"),
         (val_eval["age_grp"] == "19+") & (val_eval["dist_grp"] == "Orta") & (val_eval["profile"] == "C")),
    ]

    comp = []
    for name, m_te, m_va in segments:
        sub = eval_df[m_te]
        vsub = val_eval[m_va]
        comp.append({
            "segment": name,
            "val_bias_v4": round(float((vsub["actual_z"] - vsub["v4"]).mean()), 4),
            "val_bias_v5": round(float((vsub["actual_z"] - vsub["v5"]).mean()), 4),
            "v4": _metrics(sub, "v4", "v4_cqr", "v4_bw"),
            "v5_global": _metrics(sub, "v5", "v5_cqr_g", "v5_bw_g"),
            "v5_cond": _metrics(sub, "v5", "v5_cqr_c", "v5_bw_c"),
        })

    print(json.dumps({"meta": meta, "comparison": comp}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
