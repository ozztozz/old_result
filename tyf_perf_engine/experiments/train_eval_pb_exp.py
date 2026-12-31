# -*- coding: utf-8 -*-
"""
tyf_perf_engine/experiments/train_eval_pb_exp.py
================================================
İzole PB Ablation (Deney A), PB Güvenilirliği (Deney B) ve PB x Güncel Form (Deney C).
Production modellerine ve canlı servise dokunmaz.
Sonuçlar: tyf_perf_engine/artifacts/pb_exp/pb_exp_results.json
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
from tyf_perf_engine.experiments.train_eval_v5_exp import _age_group, _assign_profiles, _dist_group
from tyf_perf_engine.modeling.train_v2_ablation import _apply_v2_reference, _fit_lgb_with_params, _z_to_sec_vec
from tyf_perf_engine.modeling.train_v3 import V2_BEST_HP, V3_COLS, _age_band, _z_band, compute_history_and_short_ref
from tyf_perf_engine.modeling.train_v4_bias_adj import SAME_BRANCH_Z_COLS, recompute_cross_branch_z_adj

FEAT_PQ = ROOT / "output" / "features" / "features_50m_7_20_full.parquet"
V4_DIR = ROOT / "tyf_perf_engine" / "artifacts" / "v4"
OUT_DIR = ROOT / "tyf_perf_engine" / "artifacts" / "pb_exp"


def compute_pb_reliability_features(df_sorted: pd.DataFrame, z_adj: np.ndarray) -> pd.DataFrame:
    """
    Sızıntısız (yarış tarihi öncesi) PB güvenilirliği öznitelikleri:
    - races_since_pb
    - last3_vs_pb_spread
    - last3_pb_gap_trend
    """
    n = len(df_sorted)
    races_since = np.full(n, np.nan, dtype=np.float64)
    spread_l3 = np.full(n, np.nan, dtype=np.float64)
    gap_trend = np.full(n, np.nan, dtype=np.float64)

    sids = df_sorted["sporcu_id"].to_numpy(dtype=np.int64)
    dates = pd.to_datetime(df_sorted["event_date"]).to_numpy(dtype="datetime64[D]").astype(np.int64)
    stils = df_sorted["stil"].astype(str).to_numpy()
    dists = df_sorted["mesafe"].to_numpy(dtype=np.int32)

    _, sp = np.unique(sids, return_index=True)
    sp = np.sort(sp)
    ends = np.append(sp[1:], n)

    for s, e in zip(sp, ends):
        # (stil, mesafe) -> {"vals": [...], "best_z": float, "races_since": int}
        state: Dict[Tuple[str, int], dict] = {}
        ds = s
        while ds < e:
            cd = dates[ds]
            de = ds + 1
            while de < e and dates[de] == cd:
                de += 1

            for i in range(ds, de):
                st = state.get((stils[i], int(dists[i])))
                if st is not None and st["vals"]:
                    races_since[i] = float(st["races_since"])
                    last3 = st["vals"][-3:]
                    if len(last3) >= 2:
                        arr = np.array(last3, dtype=np.float64)
                        spread_l3[i] = float(np.std(arr - st["best_z"], ddof=0))
                        gap_trend[i] = float(arr[-1] - np.mean(arr[:-1]))

            for i in range(ds, de):
                zv = float(z_adj[i])
                if not np.isfinite(zv):
                    continue
                key = (stils[i], int(dists[i]))
                st = state.get(key)
                if st is None:
                    state[key] = {"vals": [zv], "best_z": zv, "races_since": 0}
                else:
                    st["vals"].append(zv)
                    if zv > st["best_z"] + 1e-9:
                        st["best_z"] = zv
                        st["races_since"] = 0
                    else:
                        st["races_since"] += 1
            ds = de

    return pd.DataFrame(
        {
            "races_since_pb": races_since,
            "last3_vs_pb_spread": spread_l3,
            "last3_pb_gap_trend": gap_trend,
        },
        index=df_sorted.index,
    )


def _eval_model(
    tag: str,
    cols: List[str],
    b_hub,
    b_q10,
    b_q90,
    df_f: pd.DataFrame,
    z_adj: np.ndarray,
    va_m: pd.Series,
    te_m: pd.Series,
    row_offsets: np.ndarray,
    mu_v2: np.ndarray,
    scf_v2: np.ndarray,
    scs_v2: np.ndarray,
) -> dict:
    X_va, y_va = df_f.loc[va_m, cols], z_adj[va_m]
    X_te, y_te = df_f.loc[te_m, cols], z_adj[te_m]

    vp = b_hub.predict(X_va)
    vq10, vq90 = b_q10.predict(X_va), b_q90.predict(X_va)
    vscores = np.maximum(np.minimum(vq10, vq90) - y_va, y_va - np.maximum(vq10, vq90))
    delta = float(np.quantile(vscores, min(0.99, 0.80 * (1.0 + 1.0 / len(y_va)))))

    tp = b_hub.predict(X_te)
    tq10, tq90 = b_q10.predict(X_te), b_q90.predict(X_te)
    tlo = np.minimum(tq10, tq90) - delta
    thi = np.maximum(tq10, tq90) + delta

    te_offs = row_offsets[te_m]
    mu_t, scf_t, scs_t = mu_v2[te_m], scf_v2[te_m], scs_v2[te_m]
    sec_act = df_f.loc[te_m, "derece_saniye"].to_numpy(dtype=np.float64)
    sec_pred = _z_to_sec_vec(tp + te_offs, mu_t, scf_t, scs_t)
    bw_sec = _z_to_sec_vec(tlo + te_offs, mu_t, scf_t, scs_t) - _z_to_sec_vec(thi + te_offs, mu_t, scf_t, scs_t)

    ev = pd.DataFrame({
        "age_grp": [_age_group(a) for a in df_f.loc[te_m, "age_int"].to_numpy(dtype=int)],
        "dist_grp": [_dist_group(d) for d in df_f.loc[te_m, "mesafe"].to_numpy(dtype=int)],
        "slope_6m": df_f.loc[te_m, "slope_z_6m"].to_numpy(dtype=np.float64),
        "slope_12m": df_f.loc[te_m, "slope_z_12m"].to_numpy(dtype=np.float64),
        "last_vs_pb": df_f.loc[te_m, "last_vs_pb_z_prev"].to_numpy(dtype=np.float64),
        "pos_streak": df_f.loc[te_m, "positive_trend_streak"].to_numpy(dtype=np.float64),
        "neg_streak": df_f.loc[te_m, "negative_trend_streak"].to_numpy(dtype=np.float64),
        "actual_z": y_te,
        "pred_z": tp,
        "actual_sec": sec_act,
        "pred_sec": sec_pred,
        "in_cqr": (y_te >= tlo) & (y_te <= thi),
        "bw_sec": bw_sec,
    })
    ev["profile"] = _assign_profiles(ev)

    va_ev = pd.DataFrame({
        "age_grp": [_age_group(a) for a in df_f.loc[va_m, "age_int"].to_numpy(dtype=int)],
        "dist_grp": [_dist_group(d) for d in df_f.loc[va_m, "mesafe"].to_numpy(dtype=int)],
        "slope_6m": df_f.loc[va_m, "slope_z_6m"].to_numpy(dtype=np.float64),
        "slope_12m": df_f.loc[va_m, "slope_z_12m"].to_numpy(dtype=np.float64),
        "last_vs_pb": df_f.loc[va_m, "last_vs_pb_z_prev"].to_numpy(dtype=np.float64),
        "pos_streak": df_f.loc[va_m, "positive_trend_streak"].to_numpy(dtype=np.float64),
        "neg_streak": df_f.loc[va_m, "negative_trend_streak"].to_numpy(dtype=np.float64),
        "err_z": y_va - vp,
    })
    va_ev["profile"] = _assign_profiles(va_ev)

    segs = [
        ("Genel", np.ones(len(ev), dtype=bool), np.ones(len(va_ev), dtype=bool)),
        ("A — İstikrarlı", ev["profile"] == "A", va_ev["profile"] == "A"),
        ("B — Hızlı Gelişen", ev["profile"] == "B", va_ev["profile"] == "B"),
        ("C — Gerileyen", ev["profile"] == "C", va_ev["profile"] == "C"),
        ("16–18 × Uzun × C", (ev["age_grp"] == "16–18") & (ev["dist_grp"] == "Uzun") & (ev["profile"] == "C"),
         (va_ev["age_grp"] == "16–18") & (va_ev["dist_grp"] == "Uzun") & (va_ev["profile"] == "C")),
        ("19+ × Orta × C", (ev["age_grp"] == "19+") & (ev["dist_grp"] == "Orta") & (ev["profile"] == "C"),
         (va_ev["age_grp"] == "19+") & (va_ev["dist_grp"] == "Orta") & (va_ev["profile"] == "C")),
    ]

    seg_res = {}
    for sname, m_te, m_va in segs:
        sub = ev[m_te]
        ez = sub["actual_z"] - sub["pred_z"]
        es = sub["actual_sec"] - sub["pred_sec"]
        seg_res[sname] = {
            "n": int(len(sub)),
            "val_bias_z": round(float(va_ev.loc[m_va, "err_z"].mean()), 4),
            "bias_z": round(float(ez.mean()), 4),
            "bias_sec": round(float(es.mean()), 3),
            "mae_z": round(float(np.abs(ez).mean()), 4),
            "mae_sec": round(float(np.abs(es).mean()), 3),
            "mae_pct": round(float((np.abs(es) / sub["actual_sec"] * 100.0).mean()), 2),
            "cqr": round(100.0 * float(sub["in_cqr"].mean()), 1),
            "bw": round(float(sub["bw_sec"].mean()), 2),
        }

    return {"tag": tag, "n_features": len(cols), "val_cqr_delta": round(delta, 5), "segments": seg_res}


def main() -> None:
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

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

    # Deney B özellikleri
    rel_df = compute_pb_reliability_features(df_f, z_adj)
    for col in rel_df.columns:
        df_f[col] = rel_df[col].to_numpy(dtype=np.float64)

    # Deney C özellikleri
    pb_obs = df_f["pb_z_observed_history"].to_numpy(dtype=np.float64)
    dspb = np.clip(df_f["days_since_pb"].to_numpy(dtype=np.float64), 0.0, 3650.0)
    rspb = np.clip(df_f["races_since_pb"].to_numpy(dtype=np.float64), 0.0, 1000.0)
    gtrend = df_f["last3_pb_gap_trend"].to_numpy(dtype=np.float64)
    son3 = df_f["son_3_medyan"].to_numpy(dtype=np.float64)

    df_f["pb_decay_weight"] = pb_obs * np.exp(-dspb / 365.0)
    df_f["pb_x_races_since"] = pb_obs / (1.0 + np.log1p(rspb))
    df_f["pb_x_gap_trend"] = pb_obs * gtrend
    df_f["pb_x_last3_gap"] = pb_obs * (son3 - pb_obs)

    EXP_B_COLS = list(V3_COLS) + ["races_since_pb", "last3_vs_pb_spread", "last3_pb_gap_trend"]
    EXP_C_COLS = EXP_B_COLS + ["pb_decay_weight", "pb_x_races_since", "pb_x_gap_trend", "pb_x_last3_gap"]

    # v4_ref (kayıtlı model)
    v4_hub = lgb.Booster(model_file=str(V4_DIR / "lgbm_huber_v4.txt"))
    v4_q10 = lgb.Booster(model_file=str(V4_DIR / "lgbm_q10_v4.txt"))
    v4_q90 = lgb.Booster(model_file=str(V4_DIR / "lgbm_q90_v4.txt"))

    results = [
        _eval_model("v4_ref", V3_COLS, v4_hub, v4_q10, v4_q90, df_f, z_adj, va_m, te_m, row_offsets, mu_v2, scf_v2, scs_v2)
    ]

    configs = [
        ("abl_no_pb_hist", [c for c in V3_COLS if c != "pb_z_observed_history"]),
        ("abl_no_pb_12m", [c for c in V3_COLS if c != "pb_z_12m"]),
        ("abl_no_both_pb", [c for c in V3_COLS if c not in ("pb_z_observed_history", "pb_z_12m")]),
        ("exp_b_pb_reliability", EXP_B_COLS),
        ("exp_c_pb_form_int", EXP_C_COLS),
    ]

    trained_hubs = {"v4_ref": (v4_hub, V3_COLS)}
    y_tr, y_va = z_adj[tr_m], z_adj[va_m]

    for tag, cols in configs:
        print(f"Training {tag} ({len(cols)} features)...")
        X_tr, X_va = df_f.loc[tr_m, cols], df_f.loc[va_m, cols]
        m_hub = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="huber", alpha=1.0)
        m_q10 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.10)
        m_q90 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.90)
        results.append(
            _eval_model(
                tag, cols, m_hub.booster_, m_q10.booster_, m_q90.booster_,
                df_f, z_adj, va_m, te_m, row_offsets, mu_v2, scf_v2, scs_v2
            )
        )
        if tag in ("exp_b_pb_reliability", "exp_c_pb_form_int"):
            trained_hubs[tag] = (m_hub.booster_, cols)

    # SHAP kontrolü (C profili 10k örneklem + 16-18 Uzun C + 19+ Orta C)
    te_ev_meta = pd.DataFrame({
        "age_grp": [_age_group(a) for a in df_f.loc[te_m, "age_int"].to_numpy(dtype=int)],
        "dist_grp": [_dist_group(d) for d in df_f.loc[te_m, "mesafe"].to_numpy(dtype=int)],
        "slope_6m": df_f.loc[te_m, "slope_z_6m"].to_numpy(dtype=np.float64),
        "slope_12m": df_f.loc[te_m, "slope_z_12m"].to_numpy(dtype=np.float64),
        "last_vs_pb": df_f.loc[te_m, "last_vs_pb_z_prev"].to_numpy(dtype=np.float64),
        "pos_streak": df_f.loc[te_m, "positive_trend_streak"].to_numpy(dtype=np.float64),
        "neg_streak": df_f.loc[te_m, "negative_trend_streak"].to_numpy(dtype=np.float64),
    })
    te_ev_meta["profile"] = _assign_profiles(te_ev_meta)
    te_idx = np.flatnonzero(te_m.to_numpy())
    rng = np.random.default_rng(42)
    c_mask = (te_ev_meta["profile"] == "C").to_numpy()
    c_samp_idx = rng.choice(te_idx[c_mask], size=min(10000, int(c_mask.sum())), replace=False)

    shap_comp = {}
    watch_cols = [
        "pb_z_observed_history",
        "pb_z_12m",
        "son_3_medyan",
        "days_since_pb",
        "races_since_pb",
        "last3_vs_pb_spread",
        "last3_pb_gap_trend",
        "pb_decay_weight",
        "pb_x_races_since",
        "pb_x_gap_trend",
        "pb_x_last3_gap",
    ]
    for tag, (booster, cols) in trained_hubs.items():
        contrib = booster.predict(df_f.iloc[c_samp_idx][cols], pred_contrib=True)[:, :-1]
        c_idx = {c: i for i, c in enumerate(cols)}
        shap_comp[tag] = {
            c: {
                "mean_abs": round(float(np.abs(contrib[:, c_idx[c]]).mean()), 5),
                "mean": round(float(contrib[:, c_idx[c]].mean()), 5),
            }
            for c in watch_cols
            if c in c_idx
        }

    out = {"elapsed_sec": round(time.time() - t0, 1), "models": results, "shap_on_C_10k": shap_comp}
    (OUT_DIR / "pb_exp_results.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
