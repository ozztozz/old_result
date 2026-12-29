# -*- coding: utf-8 -*-
"""
tyf_perf_engine/modeling/tiered_gap_ablation.py
===============================================
Kademeli Elit (p25, p10, p05, p01) + Milli Takım Tavana Uzaklık özniteliklerini
sızıntısız (fold bazlı) hesaplar ve P1_P2_Core (63) vs P1_P2_Core_TieredGap_Milli (67)
ablation doğrulamasını Temporal ve Unseen Athlete protokollerinde çalıştırır.
"""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Dict, Tuple

import numpy as np
import pandas as pd

from ..features.base_loader import fit_frozen_reference, map_stroke, normalize_gender
from ..features.config import DB_PATH, OLYMPIC_EVENTS, ROOT_DIR, FeatureConfig
from .run_experiments import _build_segments, _train_lgb, compute_metrics
from .train_final_models import P1_P2_CORE_COLS

FEAT_DIR = ROOT_DIR / "output" / "features"
FINAL_DIR = ROOT_DIR / "output" / "models" / "final"

TIERED_NEW_COLS = [
    "gap_to_p25",
    "gap_to_p10",
    "gap_to_p01",
    "gap_to_milli_takim",
]
TIERED_FEATURE_COLS = P1_P2_CORE_COLS + TIERED_NEW_COLS


def load_official_milli_baraj_map() -> Dict[Tuple[str, str, int, int], Tuple[float, str]]:
    """
    baraj_kurallari tablosundan 50m (LCM) Milli Takım Seçmesi barajlarını
    (cinsiyet, stil, mesafe, age_int) -> (log_perf, milli_source) olarak yükler.
    Öncelik: Katılım Barajı ('official_katilim') > Harcırah Barajı ('official_harcirah').
    """
    db_uri = f"file:{DB_PATH.resolve()}?mode=ro"
    conn = sqlite3.connect(db_uri, uri=True)
    try:
        bdf = pd.read_sql_query(
            """
            SELECT baraj_adi, baraj_turu, havuz, cinsiyet, min_yas, max_yas, mesafe, stil, sure_saniye
            FROM baraj_kurallari
            WHERE havuz = '50m'
              AND sure_saniye > 0
              AND (UPPER(baraj_adi) LIKE '%MİLLİ%' OR UPPER(baraj_adi) LIKE '%MILLI%')
            """,
            conn,
        )
    finally:
        conn.close()

    if bdf.empty:
        return {}

    bdf["cinsiyet_n"] = bdf["cinsiyet"].apply(normalize_gender)
    bdf["stil_n"] = bdf["stil"].apply(lambda s: map_stroke(s) if pd.notna(s) else None)
    bdf["mesafe_n"] = pd.to_numeric(bdf["mesafe"], errors="coerce")
    bdf = bdf[bdf["cinsiyet_n"].isin(["M", "F"]) & bdf["stil_n"].isin(OLYMPIC_EVENTS.keys()) & bdf["mesafe_n"].notna()].copy()
    bdf["mesafe_n"] = bdf["mesafe_n"].astype(int)
    # Katılım Barajı > Harcırah Barajı önceliği; aynı hücrede en hızlı sure_saniye al
    is_katilim = bdf["baraj_turu"].astype(str).str.contains("Katılım", case=False)
    bdf["prio"] = np.where(is_katilim, 0, 1)
    bdf["milli_src"] = np.where(is_katilim, "official_katilim", "official_harcirah")
    bdf = bdf.sort_values(["prio", "sure_saniye"])

    out: Dict[Tuple[str, str, int, int], Tuple[float, str]] = {}
    for r in bdf.itertuples(index=False):
        a_min = int(r.min_yas) if pd.notna(r.min_yas) else 7
        a_max = int(r.max_yas) if pd.notna(r.max_yas) else 20
        lp = float(-np.log(float(r.sure_saniye)))
        msrc = str(r.milli_src)
        for age_i in range(max(7, a_min), min(20, a_max) + 1):
            key = (str(r.cinsiyet_n), str(r.stil_n), int(r.mesafe_n), age_i)
            if key not in out:
                out[key] = (lp, msrc)
    return out


def build_tiered_thresholds(
    train_df: pd.DataFrame,
    ref_df: pd.DataFrame,
    milli_map: Dict[Tuple[str, str, int, int], Tuple[float, str]],
) -> Tuple[pd.DataFrame, Dict[str, Dict[str, int]]]:
    """
    Yalnızca eğitim verisi üzerinden her (cinsiyet, stil, mesafe, age_int) hücresi için
    p25, p10, p05, p01 ve milli_takim eşiklerini z-biriminde üretir.
    """
    ref_lookup = ref_df.set_index(["cinsiyet", "stil", "mesafe", "age_int"]).to_dict("index")
    rows = []
    p01_src_counts: Dict[str, int] = {}
    milli_src_counts: Dict[str, int] = {}

    for (g_c, st, dist, age_i), grp in train_df.groupby(["cinsiyet", "stil", "mesafe", "age_int"]):
        lp = grp["log_perf"].to_numpy(dtype=float)
        n_res = int(len(lp))
        n_ath = int(grp["sporcu_id"].nunique())

        p25_lp = float(np.percentile(lp, 75))
        p10_lp = float(np.percentile(lp, 90))
        p05_lp = float(np.percentile(lp, 95))

        # En hızlı 3 farklı sporcunun ortalaması (top3_mean)
        top3_ath_lp = grp.groupby("sporcu_id")["log_perf"].max().nlargest(3).to_numpy(dtype=float)
        top3_mean_lp = float(np.mean(top3_ath_lp)) if len(top3_ath_lp) > 0 else p05_lp

        if n_res >= 300:
            p01_lp = float(np.percentile(lp, 99))
            p01_src = "exact_p01"
        elif n_ath >= 10:
            p01_lp = top3_mean_lp
            p01_src = "top3_fallback"
        else:
            p01_lp = p05_lp
            p01_src = "p05_fallback"

        off_entry = milli_map.get((str(g_c), str(st), int(dist), int(age_i)))
        if off_entry is not None:
            milli_lp, milli_src = off_entry
        elif n_ath >= 10:
            milli_lp = top3_mean_lp
            milli_src = "top3_proxy"
        else:
            milli_lp = p01_lp
            milli_src = "p01_fallback"

        p01_src_counts[p01_src] = p01_src_counts.get(p01_src, 0) + 1
        milli_src_counts[milli_src] = milli_src_counts.get(milli_src, 0) + 1

        ref_entry = ref_lookup.get((g_c, st, int(dist), int(age_i)))
        if ref_entry is not None:
            mu = float(ref_entry["ref_med_lp"])
            sc_f = float(ref_entry["ref_scale_fast"])
            sc_s = float(ref_entry["ref_scale_slow"])
        else:
            mu = float(np.median(lp))
            sc_f, sc_s = 0.12, 0.12

        def _to_z(val: float) -> float:
            d = val - mu
            return d / sc_f if d >= 0.0 else d / sc_s

        rows.append({
            "cinsiyet": g_c,
            "stil": st,
            "mesafe": int(dist),
            "age_int": int(age_i),
            "z_p25": _to_z(p25_lp),
            "z_p10": _to_z(p10_lp),
            "z_p01": _to_z(p01_lp),
            "z_milli_takim": _to_z(milli_lp),
        })

    return pd.DataFrame(rows), {"p01_source": p01_src_counts, "milli_source": milli_src_counts}


def run_tiered_ablation() -> Dict[str, object]:
    t0 = time.time()
    FINAL_DIR.mkdir(parents=True, exist_ok=True)
    full_df = pd.read_parquet(FEAT_DIR / "features_50m_7_20_full.parquet")
    full_df["year"] = pd.to_datetime(full_df["event_date"]).dt.year
    milli_map = load_official_milli_baraj_map()
    cfg = FeatureConfig()

    comp_rows = []
    coverage_summary = {}

    for proto_name, split_col, target_col, test_label in (
        ("Temporal", "split_temporal", "z_perf_target", "test"),
        ("Unseen_Athlete", "split_unseen_athlete", "z_perf_target_unseen", "test_unseen"),
    ):
        tr_m = full_df[split_col] == "train"
        va_m = full_df[split_col] == "val"
        te_m = full_df[split_col] == test_label

        # Fold-bazlı sızıntısız referans ve 5 kademeli eşikler
        tr_sub = full_df.loc[tr_m]
        ref_df, _, _ = fit_frozen_reference(tr_sub, cfg)
        th_df, cov_counts = build_tiered_thresholds(tr_sub, ref_df, milli_map)
        coverage_summary[proto_name] = cov_counts

        merged_th = full_df[["cinsiyet", "stil", "mesafe", "age_int"]].merge(
            th_df, on=["cinsiyet", "stil", "mesafe", "age_int"], how="left"
        )
        cur_z = full_df["top3_mean_z_prev"].to_numpy(dtype=np.float64)
        work_df = full_df[P1_P2_CORE_COLS].copy()
        work_df["gap_to_p25"] = cur_z - merged_th["z_p25"].to_numpy(dtype=np.float64)
        work_df["gap_to_p10"] = cur_z - merged_th["z_p10"].to_numpy(dtype=np.float64)
        work_df["gap_to_p01"] = cur_z - merged_th["z_p01"].to_numpy(dtype=np.float64)
        work_df["gap_to_milli_takim"] = cur_z - merged_th["z_milli_takim"].to_numpy(dtype=np.float64)

        y_tr = full_df.loc[tr_m, target_col].to_numpy(dtype=np.float64)
        y_va = full_df.loc[va_m, target_col].to_numpy(dtype=np.float64)
        y_te = full_df.loc[te_m, target_col].to_numpy(dtype=np.float64)

        te_frame = full_df.loc[te_m].copy()
        te_segs = _build_segments(te_frame)

        for set_name, cols in (
            ("P1_P2_Core", P1_P2_CORE_COLS),
            ("P1_P2_Core_TieredGap_Milli", TIERED_FEATURE_COLS),
        ):
            mdl = _train_lgb(
                work_df.loc[tr_m, cols], y_tr,
                work_df.loc[va_m, cols], y_va,
                objective="huber", alpha=1.0,
            )
            p_te = mdl.predict(work_df.loc[te_m, cols])

            # Genel metrikler
            comp_rows.append({
                "protocol": proto_name,
                "feature_set": set_name,
                "n_features": len(cols),
                "segment": "ALL",
                **compute_metrics(y_te, p_te),
            })
            # tier_1_elit / tier_2 / tier_3 kırılımı
            for t_val in ("tier_1_elit", "tier_2_gelisen_rekabetci", "tier_3_taban"):
                m_idx = te_segs["sporcu_seviyesi"] == t_val
                if m_idx.any():
                    pos = m_idx.to_numpy(dtype=bool)
                    comp_rows.append({
                        "protocol": proto_name,
                        "feature_set": set_name,
                        "n_features": len(cols),
                        "segment": t_val,
                        **compute_metrics(y_te[pos], p_te[pos]),
                    })

    comp_df = pd.DataFrame(comp_rows)
    comp_df.to_csv(FINAL_DIR / "tiered_gap_ablation_comparison.csv", index=False, encoding="utf-8-sig")
    (FINAL_DIR / "tiered_reference_coverage.json").write_text(
        json.dumps(coverage_summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "elapsed_seconds": round(time.time() - t0, 2),
        "coverage": coverage_summary,
        "comparison": comp_df.to_dict("records"),
    }


if __name__ == "__main__":
    res = run_tiered_ablation()
    print("DONE in", res["elapsed_seconds"], "s")
    print("COVERAGE:", json.dumps(res["coverage"], indent=2))
    df_c = pd.DataFrame(res["comparison"])
    print("\nCOMPARISON:\n", df_c[["protocol", "segment", "feature_set", "n", "mae", "rmse", "r2"]].to_string(index=False))
