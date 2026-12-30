# -*- coding: utf-8 -*-
"""
tyf_perf_engine/modeling/train_v3.py
====================================
v3 Model Eğitimi (P1_P2_Core 63 + 3 yeni öznitelik = 66 öznitelik) ve v2 Kıyaslaması.
- Mevcut v2 modellerine ve predict_service.py'ye dokunulmaz.
- Çıktılar tyf_perf_engine/artifacts/v3/ altına kaydedilir.
"""

from __future__ import annotations

import json
import time
from typing import Dict, Tuple

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error

from ..build_reference_table_v2 import fit_v2_reference
from ..features.config import ROOT_DIR
from .train_final_models import P1_P2_CORE_COLS
from .train_v2_ablation import _apply_v2_reference, _fit_lgb_with_params, _z_to_sec_vec

FEAT_PQ = ROOT_DIR / "output" / "features" / "features_50m_7_20_full.parquet"
V2_DIR = ROOT_DIR / "tyf_perf_engine" / "artifacts" / "v2"
V3_DIR = ROOT_DIR / "tyf_perf_engine" / "artifacts" / "v3"

V3_EXTRA_COLS = [
    "peer_first_time_delta_z",
    "is_first_attempt_in_branch",
    "is_major_meet",
]
V3_COLS = P1_P2_CORE_COLS + V3_EXTRA_COLS

V2_BEST_HP = {
    "num_leaves": 95,
    "min_child_samples": 100,
    "learning_rate": 0.03,
    "colsample_bytree": 0.75,
    "reg_alpha": 0.5,
    "reg_lambda": 2.0,
}


def _age_band(age: float) -> str:
    if age < 12.0:
        return "<12"
    if age < 14.0:
        return "12-13"
    if age < 16.0:
        return "14-15"
    return "16+"


def _z_band(z: float) -> str:
    if z < -0.5:
        return "lt_-0.5"
    if z < 0.5:
        return "-0.5_0.5"
    if z < 1.0:
        return "0.5_1.0"
    return "ge_1.0"


def compute_history_and_short_ref(df_sorted: pd.DataFrame, z_arr: np.ndarray) -> pd.DataFrame:
    n = len(df_sorted)
    total_prev = np.zeros(n, dtype=int)
    branch_prev = np.zeros(n, dtype=int)
    z_short_ref = np.full(n, np.nan, dtype=np.float64)

    sids = df_sorted["sporcu_id"].to_numpy(dtype=np.int64)
    dates = pd.to_datetime(df_sorted["event_date"]).to_numpy(dtype="datetime64[D]").astype(np.int64)
    stils = df_sorted["stil"].astype(str).to_numpy()
    dists = df_sorted["mesafe"].to_numpy(dtype=np.int32)

    _, sp = np.unique(sids, return_index=True)
    sp = np.sort(sp)
    ends = np.append(sp[1:], n)

    for s, e in zip(sp, ends):
        cum_all = 0
        seen_br: Dict[Tuple[str, int], int] = {}
        short_hist = []
        ds = s
        while ds < e:
            cd = dates[ds]
            de = ds + 1
            while de < e and dates[de] == cd:
                de += 1

            for i in range(ds, de):
                total_prev[i] = cum_all
                st_i, d_i = stils[i], int(dists[i])
                branch_prev[i] = seen_br.get((st_i, d_i), 0)
                if branch_prev[i] == 0:
                    if st_i == "medley":
                        c365 = [zv for dt, _, dd, zv in short_hist if dd <= 100 and (cd - dt) <= 365]
                        call = [zv for _, _, dd, zv in short_hist if dd <= 100]
                        cands = c365 if c365 else call
                    else:
                        c365 = [zv for dt, sst, dd, zv in short_hist if sst == st_i and dd <= 200 and (cd - dt) <= 365]
                        call = [zv for _, sst, dd, zv in short_hist if sst == st_i and dd <= 200]
                        cands = c365 if c365 else call
                    if cands:
                        z_short_ref[i] = float(np.median(cands))

            for i in range(ds, de):
                st_i, d_i, zv = stils[i], int(dists[i]), float(z_arr[i])
                cum_all += 1
                seen_br[(st_i, d_i)] = seen_br.get((st_i, d_i), 0) + 1
                if d_i <= 200 and np.isfinite(zv):
                    short_hist.append((cd, st_i, d_i, zv))
            ds = de

    return pd.DataFrame({
        "total_prev_races": total_prev,
        "branch_prev_count": branch_prev,
        "z_short_ref": z_short_ref,
    }, index=df_sorted.index)


def main() -> None:
    t0 = time.time()
    V3_DIR.mkdir(parents=True, exist_ok=True)
    full_df = pd.read_parquet(FEAT_PQ)
    full_df["year"] = pd.to_datetime(full_df["event_date"]).dt.year
    full_df = full_df.sort_values(["sporcu_id", "event_date", "result_id"]).reset_index(drop=True)

    tr_m = full_df["split_temporal"] == "train"
    va_m = full_df["split_temporal"] == "val"
    te_m = full_df["split_temporal"] == "test"

    ref_v2, curve_v2 = fit_v2_reference(full_df.loc[tr_m])
    app_v2 = _apply_v2_reference(full_df, ref_v2, curve_v2)
    z_all = app_v2["z_v2"].to_numpy(dtype=np.float64)
    full_df["z_v2"] = z_all
    full_df["mu_v2"] = app_v2["mu_v2"].to_numpy(dtype=np.float64)
    full_df["sc_f_v2"] = app_v2["sc_f_v2"].to_numpy(dtype=np.float64)
    full_df["sc_s_v2"] = app_v2["sc_s_v2"].to_numpy(dtype=np.float64)

    hist_df = compute_history_and_short_ref(full_df, z_all)
    full_df["total_prev_races"] = hist_df["total_prev_races"]
    full_df["branch_prev_count"] = hist_df["branch_prev_count"]
    full_df["z_short_ref"] = hist_df["z_short_ref"]
    full_df["is_first_attempt_in_branch"] = (full_df["branch_prev_count"] == 0).astype(np.float64)
    full_df["is_major_meet"] = (full_df["musabaka_seviyesi_num"].fillna(0) >= 1.0).astype(np.float64)
    full_df["age_band_tmp"] = [_age_band(a) for a in full_df["age_exact"].to_numpy(dtype=float)]
    full_df["z_band_tmp"] = [_z_band(z) if np.isfinite(z) else None for z in full_df["z_short_ref"].to_numpy(dtype=float)]

    # Sızıntısız peer_first_time_delta_z yalnızca train (2023-2024) Grup A satırlarından hesaplanır
    ga_tr = full_df.loc[
        tr_m
        & (full_df["branch_prev_count"] == 0)
        & (full_df["total_prev_races"] >= 3)
        & full_df["z_short_ref"].notna()
    ].copy()
    ga_tr["dz"] = ga_tr["z_v2"] - ga_tr["z_short_ref"]

    lut_3 = ga_tr.groupby(["age_band_tmp", "z_band_tmp", "mesafe"])["dz"].agg(["count", "median"]).to_dict("index")
    lut_2 = ga_tr.groupby(["mesafe", "z_band_tmp"])["dz"].agg(["count", "median"]).to_dict("index")
    lut_1 = ga_tr.groupby("mesafe")["dz"].median().to_dict()

    peer_dz = np.full(len(full_df), np.nan, dtype=np.float64)
    fa_arr = full_df["is_first_attempt_in_branch"].to_numpy() == 1.0
    ab_arr = full_df["age_band_tmp"].to_numpy()
    zb_arr = full_df["z_band_tmp"].to_numpy()
    d_arr = full_df["mesafe"].to_numpy(dtype=int)

    for i in range(len(full_df)):
        if not fa_arr[i] or zb_arr[i] is None:
            continue
        di = int(d_arr[i])
        e3 = lut_3.get((ab_arr[i], zb_arr[i], di))
        if e3 is not None and e3["count"] >= 20:
            peer_dz[i] = float(e3["median"])
            continue
        e2 = lut_2.get((di, zb_arr[i]))
        if e2 is not None and e2["count"] >= 20:
            peer_dz[i] = float(e2["median"])
            continue
        if di in lut_1:
            peer_dz[i] = float(lut_1[di])

    full_df["peer_first_time_delta_z"] = peer_dz

    # Lookup tablosunu kaydet
    lut_export = {
        "by_age_z_dist": {f"{k[0]}|{k[1]}|{k[2]}": round(float(v["median"]), 4) for k, v in lut_3.items() if v["count"] >= 20},
        "by_dist_z": {f"{k[0]}|{k[1]}": round(float(v["median"]), 4) for k, v in lut_2.items() if v["count"] >= 20},
        "by_dist": {str(k): round(float(v), 4) for k, v in lut_1.items()},
    }
    (V3_DIR / "peer_first_time_delta_z_lut.json").write_text(json.dumps(lut_export, indent=2), encoding="utf-8")

    # v3 modelleri eğit (v2 hiperparametreleriyle)
    X_tr, y_tr = full_df.loc[tr_m, V3_COLS], z_all[tr_m]
    X_va, y_va = full_df.loc[va_m, V3_COLS], z_all[va_m]
    X_te, y_te = full_df.loc[te_m, V3_COLS], z_all[te_m]

    m_huber_v3 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="huber", alpha=1.0)
    m_q10_v3 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.10)
    m_q50_v3 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.50)
    m_q90_v3 = _fit_lgb_with_params(X_tr, y_tr, X_va, y_va, V2_BEST_HP, objective="quantile", alpha=0.90)

    m_huber_v3.booster_.save_model(str(V3_DIR / "lgbm_huber_v3.txt"))
    m_q10_v3.booster_.save_model(str(V3_DIR / "lgbm_q10_v3.txt"))
    m_q50_v3.booster_.save_model(str(V3_DIR / "lgbm_q50_v3.txt"))
    m_q90_v3.booster_.save_model(str(V3_DIR / "lgbm_q90_v3.txt"))

    def _eval_model(tag: str, m_q10_b, m_q50_b, m_q90_b, cols) -> dict:
        X_v = full_df.loc[va_m, cols]
        vq10, vq90 = m_q10_b.predict(X_v), m_q90_b.predict(X_v)
        vlo, vhi = np.minimum(vq10, vq90), np.maximum(vq10, vq90)
        delta = float(np.quantile(np.maximum(vlo - y_va, y_va - vhi), min(0.99, 0.80 * (1.0 + 1.0 / len(y_va)))))

        X_t = full_df.loc[te_m, cols]
        tq10, tq50, tq90 = m_q10_b.predict(X_t), m_q50_b.predict(X_t), m_q90_b.predict(X_t)
        tlo, thi = np.minimum(tq10, tq90) - delta, np.maximum(tq10, tq90) + delta
        tp50 = np.clip(tq50, tlo, thi)

        mu_t = full_df.loc[te_m, "mu_v2"].to_numpy()
        scf_t = full_df.loc[te_m, "sc_f_v2"].to_numpy()
        scs_t = full_df.loc[te_m, "sc_s_v2"].to_numpy()
        sec_t = full_df.loc[te_m, "derece_saniye"].to_numpy()
        sec_p = _z_to_sec_vec(tp50, mu_t, scf_t, scs_t)
        in_cqr = (y_te >= tlo) & (y_te <= thi)

        te_df = full_df.loc[te_m].copy()
        te_df["pred_z"] = tp50
        te_df["pred_sec"] = sec_p
        te_df["in_cqr"] = in_cqr

        def _row_stats(s: pd.DataFrame) -> dict:
            return {
                "n": len(s),
                "mae_z": float(mean_absolute_error(s["z_v2"], s["pred_z"])),
                "mae_sec": float(mean_absolute_error(s["derece_saniye"], s["pred_sec"])),
                "bias_sec": float(np.mean(s["pred_sec"] - s["derece_saniye"])),
                "cqr_cov": 100.0 * float(np.mean(s["in_cqr"])),
            }

        m_all = _row_stats(te_df)
        m_882_first = _row_stats(te_df[(te_df["event_id"] == 882) & (te_df["mesafe"].isin([400, 800, 1500])) & (te_df["branch_prev_count"] == 0)])
        m_1616_rep = _row_stats(te_df[(te_df["event_id"] == 1616) & (te_df["mesafe"].isin([400, 800, 1500])) & (te_df["branch_prev_count"] >= 1)])

        # Karışık 200m & 400m ilk deneme Gap (model_drop - actual_drop)
        im_gaps = {}
        for d_im in (200, 400):
            s_im = te_df[(te_df["stil"] == "medley") & (te_df["mesafe"] == d_im) & (te_df["branch_prev_count"] == 0) & te_df["z_short_ref"].notna()]
            if not s_im.empty:
                m_drop = float((s_im["pred_z"] - s_im["z_short_ref"]).median())
                a_drop = float((s_im["z_v2"] - s_im["z_short_ref"]).median())
                im_gaps[d_im] = (len(s_im), round(m_drop, 3), round(a_drop, 3), round(m_drop - a_drop, 3))

        return {"tag": tag, "cqr_delta": delta, "all": m_all, "882_first": m_882_first, "1616_rep": m_1616_rep, "im_gaps": im_gaps}

    v2_q10 = lgb.Booster(model_file=str(V2_DIR / "lgbm_q10_v2.txt"))
    v2_q50 = lgb.Booster(model_file=str(V2_DIR / "lgbm_q50_v2.txt"))
    v2_q90 = lgb.Booster(model_file=str(V2_DIR / "lgbm_q90_v2.txt"))

    res_v2 = _eval_model("v2 (63)", v2_q10, v2_q50, v2_q90, P1_P2_CORE_COLS)
    res_v3 = _eval_model("v3 (66)", m_q10_v3.booster_, m_q50_v3.booster_, m_q90_v3.booster_, V3_COLS)

    print(f"=== v3 Eğitimi Tamamlandı ({time.time() - t0:.1f}s) ===")
    for r in (res_v2, res_v3):
        print(f"\n--- {r['tag']} (val_cqr_delta={r['cqr_delta']:.5f}) ---")
        print("1. ALL Temporal 2026:", r["all"])
        print("2. 882 ilk_deneme (400+):", r["882_first"])
        print("3. 1616 tekrarli (400+):", r["1616_rep"])
        print("   Karışık İlk Deneme Gap (n, mod_drop, act_drop, gap):", r["im_gaps"])


if __name__ == "__main__":
    main()
