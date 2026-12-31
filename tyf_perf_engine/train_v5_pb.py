# -*- coding: utf-8 -*-
"""
tyf_perf_engine/train_v5_pb.py
==============================
v5_pb (exp_c_pb_form_int, 73 öznitelik) tam paket eğitimi (Huber + q10/q50/q90)
ve 2026 Temporal Test üzerinde v4 vs v5_pb geçiş doğrulaması.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Dict, List

import lightgbm as lgb
import numpy as np
import pandas as pd

ROOT = Path(r"c:\Users\OZDEN\Desktop\old_result")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tyf_perf_engine.build_reference_table_v2 import fit_v2_reference
from tyf_perf_engine.experiments.train_eval_pb_exp import compute_pb_reliability_features
from tyf_perf_engine.experiments.train_eval_v5_exp import _age_group, _assign_profiles, _dist_group
from tyf_perf_engine.modeling.train_v2_ablation import _apply_v2_reference, _fit_lgb_with_params, _z_to_sec_vec
from tyf_perf_engine.modeling.train_v3 import V2_BEST_HP, V3_COLS, _age_band, _z_band, compute_history_and_short_ref
from tyf_perf_engine.modeling.train_v4_bias_adj import SAME_BRANCH_Z_COLS, recompute_cross_branch_z_adj

FEAT_PQ = ROOT / "output" / "features" / "features_50m_7_20_full.parquet"
V4_DIR = ROOT / "tyf_perf_engine" / "artifacts" / "v4"
V5_PB_DIR = ROOT / "tyf_perf_engine" / "artifacts" / "v5_pb"

V5_PB_EXTRA_COLS = [
    "races_since_pb",
    "last3_vs_pb_spread",
    "last3_pb_gap_trend",
    "pb_decay_weight",
    "pb_x_races_since",
    "pb_x_gap_trend",
    "pb_x_last3_gap",
]
V5_PB_COLS = list(V3_COLS) + V5_PB_EXTRA_COLS


def main() -> None:
    t0 = time.time()
    V5_PB_DIR.mkdir(parents=True, exist_ok=True)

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

    df_f = full_df.copy()
    for col in SAME_BRANCH_Z_COLS:
        if col in df_f.columns:
            df_f[col] = df_f[col].to_numpy(dtype=np.float64) - row_offsets

    cross_v4 = recompute_cross_branch_z_adj(df_f, z_adj)
    for col in cross_v4.columns:
        df_f[col] = cross_v4[col].to_numpy(dtype=np.float64)

    hist_v4 = compute_history_and_short_ref(df_f, z_adj)
    df_f["total_prev_races"] = hist_v4["total_prev_races"]
    df_f["branch_prev_count"] = hist_v4["branch_prev_count"]
    df_f["z_short_ref"] = hist_v4["z_short_ref"]
    df_f["is_first_attempt_in_branch"] = (df_f["branch_prev_count"] == 0).astype(np.float64)
    df_f["is_major_meet"] = (df_f["musabaka_seviyesi_num"].fillna(0) >= 1.0).astype(np.float64)

    ab_arr = np.array([_age_band(a) for a in df_f["age_exact"].to_numpy(dtype=float)])
    zb_v4 = np.array(
        [_z_band(z) if np.isfinite(z) else None for z in df_f["z_short_ref"].to_numpy(dtype=float)],
        dtype=object,
    )
    df_f["age_band_tmp"] = ab_arr
    df_f["z_band_tmp"] = zb_v4
    fa_arr = df_f["is_first_attempt_in_branch"].to_numpy() == 1.0
    d_arr = df_f["mesafe"].to_numpy(dtype=int)

    ga_tr = df_f.loc[
        tr_m & (df_f["branch_prev_count"] == 0) & (df_f["total_prev_races"] >= 3) & df_f["z_short_ref"].notna()
    ].copy()
    ga_tr["dz"] = z_adj[ga_tr.index] - ga_tr["z_short_ref"]
    lut_3 = ga_tr.groupby(["age_band_tmp", "z_band_tmp", "mesafe"])["dz"].agg(["count", "median"]).to_dict("index")
    lut_2 = ga_tr.groupby(["mesafe", "z_band_tmp"])["dz"].agg(["count", "median"]).to_dict("index")
    lut_1 = ga_tr.groupby("mesafe")["dz"].median().to_dict()

    peer_v4 = np.full(len(df_f), np.nan, dtype=np.float64)
    for i in range(len(df_f)):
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
    df_f["peer_first_time_delta_z"] = peer_v4

    # Deney B + Deney C öznitelikleri (73 öznitelik)
    rel_df = compute_pb_reliability_features(df_f, z_adj)
    for col in rel_df.columns:
        df_f[col] = rel_df[col].to_numpy(dtype=np.float64)

    pb_obs = df_f["pb_z_observed_history"].to_numpy(dtype=np.float64)
    dspb = np.clip(df_f["days_since_pb"].to_numpy(dtype=np.float64), 0.0, 3650.0)
    rspb = np.clip(df_f["races_since_pb"].to_numpy(dtype=np.float64), 0.0, 1000.0)
    gtrend = df_f["last3_pb_gap_trend"].to_numpy(dtype=np.float64)
    son3 = df_f["son_3_medyan"].to_numpy(dtype=np.float64)

    df_f["pb_decay_weight"] = pb_obs * np.exp(-dspb / 365.0)
    df_f["pb_x_races_since"] = pb_obs / (1.0 + np.log1p(rspb))
    df_f["pb_x_gap_trend"] = pb_obs * gtrend
    df_f["pb_x_last3_gap"] = pb_obs * (son3 - pb_obs)

    X_tr, y_tr = df_f.loc[tr_m, V5_PB_COLS], z_adj[tr_m]
    X_va, y_va = df_f.loc[va_m, V5_PB_COLS], z_adj[va_m]
    X_te, y_te = df_f.loc[te_m, V5_PB_COLS], z_adj[te_m]

    print(f"Training v5_pb full package ({len(V5_PB_COLS)} features)...")
    m_hub = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="huber", alpha=1.0)
    m_q10 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.10)
    m_q50 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.50)
    m_q90 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.90)

    m_hub.booster_.save_model(str(V5_PB_DIR / "lgbm_huber_v5_pb.txt"))
    m_q10.booster_.save_model(str(V5_PB_DIR / "lgbm_q10_v5_pb.txt"))
    m_q50.booster_.save_model(str(V5_PB_DIR / "lgbm_q50_v5_pb.txt"))
    m_q90.booster_.save_model(str(V5_PB_DIR / "lgbm_q90_v5_pb.txt"))

    vq10, vq90 = m_q10.booster_.predict(X_va), m_q90.booster_.predict(X_va)
    vscores = np.maximum(np.minimum(vq10, vq90) - y_va, y_va - np.maximum(vq10, vq90))
    delta_v5_pb = float(np.quantile(vscores, min(0.99, 0.80 * (1.0 + 1.0 / len(y_va)))))

    meta = {
        "model_version": "v5_pb",
        "n_features": len(V5_PB_COLS),
        "features": V5_PB_COLS,
        "extra_features": V5_PB_EXTRA_COLS,
        "val_cqr_delta": round(delta_v5_pb, 5),
        "train_seconds": round(time.time() - t0, 1),
    }
    (V5_PB_DIR / "v5_pb_meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    # v4 vs v5_pb (q50 dahil) doğrulama
    v4_hub = lgb.Booster(model_file=str(V4_DIR / "lgbm_huber_v4.txt"))
    v4_q10 = lgb.Booster(model_file=str(V4_DIR / "lgbm_q10_v4.txt"))
    v4_q50 = lgb.Booster(model_file=str(V4_DIR / "lgbm_q50_v4.txt"))
    v4_q90 = lgb.Booster(model_file=str(V4_DIR / "lgbm_q90_v4.txt"))

    v4_vq10, v4_vq90 = v4_q10.predict(df_f.loc[va_m, V3_COLS]), v4_q90.predict(df_f.loc[va_m, V3_COLS])
    delta_v4 = float(
        np.quantile(
            np.maximum(np.minimum(v4_vq10, v4_vq90) - y_va, y_va - np.maximum(v4_vq10, v4_vq90)),
            min(0.99, 0.80 * (1.0 + 1.0 / len(y_va))),
        )
    )

    te_offs = row_offsets[te_m]
    mu_t, scf_t, scs_t = mu_v2[te_m], scf_v2[te_m], scs_v2[te_m]
    sec_act = df_f.loc[te_m, "derece_saniye"].to_numpy(dtype=np.float64)

    def _eval(tag: str, p_hub: np.ndarray, p_q10: np.ndarray, p_q50: np.ndarray, p_q90: np.ndarray, delta: float) -> dict:
        lo = np.minimum(p_q10, p_q90) - delta
        hi = np.maximum(p_q10, p_q90) + delta
        p50_c = np.clip(p_q50, lo, hi)
        sec_h = _z_to_sec_vec(p_hub + te_offs, mu_t, scf_t, scs_t)
        sec_50 = _z_to_sec_vec(p50_c + te_offs, mu_t, scf_t, scs_t)
        bw = _z_to_sec_vec(lo + te_offs, mu_t, scf_t, scs_t) - _z_to_sec_vec(hi + te_offs, mu_t, scf_t, scs_t)

        ev = pd.DataFrame({
            "age_grp": [_age_group(a) for a in df_f.loc[te_m, "age_int"].to_numpy(dtype=int)],
            "dist_grp": [_dist_group(d) for d in df_f.loc[te_m, "mesafe"].to_numpy(dtype=int)],
            "slope_6m": df_f.loc[te_m, "slope_z_6m"].to_numpy(dtype=np.float64),
            "slope_12m": df_f.loc[te_m, "slope_z_12m"].to_numpy(dtype=np.float64),
            "last_vs_pb": df_f.loc[te_m, "last_vs_pb_z_prev"].to_numpy(dtype=np.float64),
            "pos_streak": df_f.loc[te_m, "positive_trend_streak"].to_numpy(dtype=np.float64),
            "neg_streak": df_f.loc[te_m, "negative_trend_streak"].to_numpy(dtype=np.float64),
            "ez": y_te - p_hub,
            "es": sec_act - sec_h,
            "es_p50": sec_act - sec_50,
            "in_cqr": (y_te >= lo) & (y_te <= hi),
            "bw": bw,
        })
        ev["profile"] = _assign_profiles(ev)

        segs = [
            ("Genel", np.ones(len(ev), dtype=bool)),
            ("A — İstikrarlı", ev["profile"] == "A"),
            ("B — Hızlı Gelişen", ev["profile"] == "B"),
            ("C — Gerileyen", ev["profile"] == "C"),
            ("16–18 × Uzun × C", (ev["age_grp"] == "16–18") & (ev["dist_grp"] == "Uzun") & (ev["profile"] == "C")),
            ("19+ × Orta × C", (ev["age_grp"] == "19+") & (ev["dist_grp"] == "Orta") & (ev["profile"] == "C")),
        ]
        out_s = {}
        for sname, m in segs:
            sub = ev[m]
            out_s[sname] = {
                "n": int(len(sub)),
                "bias_z": round(float(sub["ez"].mean()), 4),
                "bias_sec": round(float(sub["es"].mean()), 3),
                "mae_z": round(float(np.abs(sub["ez"]).mean()), 4),
                "mae_sec": round(float(np.abs(sub["es"]).mean()), 3),
                "mae_p50_sec": round(float(np.abs(sub["es_p50"]).mean()), 3),
                "cqr": round(100.0 * float(sub["in_cqr"].mean()), 1),
                "bw": round(float(sub["bw"].mean()), 2),
            }
        return {"tag": tag, "delta": round(delta, 5), "segments": out_s}

    res_v4 = _eval(
        "v4",
        v4_hub.predict(df_f.loc[te_m, V3_COLS]),
        v4_q10.predict(df_f.loc[te_m, V3_COLS]),
        v4_q50.predict(df_f.loc[te_m, V3_COLS]),
        v4_q90.predict(df_f.loc[te_m, V3_COLS]),
        delta_v4,
    )
    res_v5 = _eval(
        "v5_pb",
        m_hub.booster_.predict(X_te),
        m_q10.booster_.predict(X_te),
        m_q50.booster_.predict(X_te),
        m_q90.booster_.predict(X_te),
        delta_v5_pb,
    )

    report = {"meta": meta, "v4": res_v4, "v5_pb": res_v5}
    (V5_PB_DIR / "v5_pb_validation_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
