# -*- coding: utf-8 -*-
"""
tyf_perf_engine/build_reference_table_v2.py
===========================================
v2 Referans Dağılım Tablosu:
- mu_log_perf, scale_fast, scale_slow: sporcu başına medyan (groupby("sporcu_id").median())
- p25, p10, p05, p01: sporcu başına tekil PB (groupby("sporcu_id").min() / max log_perf)
- Tarih-sızıntısız Milli Takım Seçmesi baraj haritası (baraj_gecerlilik_baslangic <= event_date)

Çıktılar `tyf_perf_engine/artifacts/v2/` altına yazılır.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor, Ridge

from .build_reference_table import age_features, normalize_gender
from .features.base_loader import load_clean_base_dataset, map_stroke
from .features.config import DB_PATH, OLYMPIC_EVENTS, ROOT_DIR, FeatureConfig

V2_DIR = ROOT_DIR / "tyf_perf_engine" / "artifacts" / "v2"


def load_point_in_time_milli_rules(db_path: Path = DB_PATH) -> Dict[Tuple[str, str, int, int], List[Tuple[str, int, float, str]]]:
    """
    baraj_kurallari + tyf_belgeler üzerinden 50m Milli Takım Seçmesi barajlarını
    (cinsiyet, stil, mesafe, age_int) -> [(valid_from, prio, log_perf, milli_source), ...]
    olarak yükler (valid_from artan sıralı).
    """
    db_uri = f"file:{db_path.resolve()}?mode=ro"
    conn = sqlite3.connect(db_uri, uri=True)
    try:
        bdf = pd.read_sql_query(
            """
            SELECT b.baraj_adi, b.baraj_turu, b.havuz, b.cinsiyet,
                   b.min_yas, b.max_yas, b.mesafe, b.stil, b.sure_saniye,
                   COALESCE(t.baraj_gecerlilik_baslangic, t.baslangic_tarihi, '2020-01-01') AS valid_from
            FROM baraj_kurallari b
            LEFT JOIN tyf_belgeler t ON t.id = b.belge_id
            WHERE b.havuz = '50m'
              AND b.sure_saniye > 0
              AND (UPPER(b.baraj_adi) LIKE '%MİLLİ%' OR UPPER(b.baraj_adi) LIKE '%MILLI%')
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
    bdf = bdf[
        bdf["cinsiyet_n"].isin(["M", "F"])
        & bdf["stil_n"].isin(OLYMPIC_EVENTS.keys())
        & bdf["mesafe_n"].notna()
    ].copy()
    bdf["mesafe_n"] = bdf["mesafe_n"].astype(int)

    is_katilim = bdf["baraj_turu"].astype(str).str.contains("Katılım", case=False)
    # Katılım Barajı = prio 0, Harcırah Barajı = prio 1
    bdf["prio"] = np.where(is_katilim, 0, 1)
    bdf["milli_src"] = np.where(is_katilim, "official_katilim", "official_harcirah")

    rules_map: Dict[Tuple[str, str, int, int], List[Tuple[str, int, float, str]]] = {}
    for r in bdf.itertuples(index=False):
        a_min = int(r.min_yas) if pd.notna(r.min_yas) else 7
        a_max = int(r.max_yas) if pd.notna(r.max_yas) else 20
        lp = float(-np.log(float(r.sure_saniye)))
        vf = str(r.valid_from)[:10]
        pr = int(r.prio)
        ms = str(r.milli_src)
        for age_i in range(max(7, a_min), min(20, a_max) + 1):
            key = (str(r.cinsiyet_n), str(r.stil_n), int(r.mesafe_n), age_i)
            rules_map.setdefault(key, []).append((vf, pr, lp, ms))

    return rules_map


def lookup_pit_milli_log_perf(
    rules_map: Dict[Tuple[str, str, int, int], List[Tuple[str, int, float, str]]],
    key: Tuple[str, str, int, int],
    event_date: str,
) -> Optional[Tuple[float, str]]:
    """
    Yalnızca `valid_from <= event_date` koşulunu sağlayan kurallar içinden
    en güncel `valid_from` (ve Katılım Barajı öncelikli, en hızlı) barajı döner.
    """
    entries = rules_map.get(key)
    if not entries:
        return None
    elig = [e for e in entries if e[0] <= event_date]
    if not elig:
        return None
    # Önce Katılım Barajı (prio=0 < 1), sonra en güncel valid_from (büyük tarih), sonra en hızlı log_perf (büyük lp)
    elig.sort(key=lambda e: (e[1], -int(e[0].replace("-", "")), -e[2]))
    best = elig[0]
    return best[2], best[3]


def fit_v2_reference(
    df: pd.DataFrame,
    min_scale: float = 0.04,
) -> Tuple[pd.DataFrame, Dict[str, Dict[str, float]]]:
    """
    Verilen (sızıntısız) veri seti üzerinden sporcu-tekilleştirilmiş v2 referans
    tablosunu ve sürekli yaş eğrilerini hesaplar.
    """
    curve_params: Dict[str, Dict[str, float]] = {}
    for (g_c, st, dist), grp in df.groupby(["cinsiyet", "stil", "mesafe"]):
        agg = grp.groupby(["year", "sporcu_id"], as_index=False).agg(
            log_perf=("log_perf", "median"), age_exact=("age_exact", "mean")
        )
        X = age_features(agg["age_exact"].to_numpy(dtype=float))
        y = agg["log_perf"].to_numpy(dtype=float)
        if len(agg) >= 20:
            try:
                reg = HuberRegressor(alpha=2.0, max_iter=300).fit(X, y)
                intercept, coef = float(reg.intercept_), reg.coef_.copy()
            except Exception:
                reg = Ridge(alpha=2.0).fit(X, y)
                intercept, coef = float(reg.intercept_), reg.coef_.copy()
        else:
            reg = Ridge(alpha=5.0).fit(X, y)
            intercept, coef = float(reg.intercept_), reg.coef_.copy()

        resid = y - (intercept + X @ coef)
        mad_all = max(min_scale, float(np.median(np.abs(resid - np.median(resid)))) * 1.4826)
        pos = resid[resid >= 0.0]
        neg = -resid[resid < 0.0]
        sc_fast = max(min_scale, float(np.median(pos)) * 1.4826) if len(pos) >= 10 else mad_all
        sc_slow = max(min_scale, float(np.median(neg)) * 1.4826) if len(neg) >= 10 else mad_all
        curve_params[f"{g_c}|{st}|{dist}"] = {
            "intercept": intercept,
            "coef_ac": float(coef[0]),
            "coef_ac2": float(coef[1]),
            "coef_tanh": float(coef[2]),
            "scale_fast": sc_fast,
            "scale_slow": sc_slow,
        }

    ref_rows = []
    for (g_c, st, dist, age_i), grp in df.groupby(["cinsiyet", "stil", "mesafe", "age_int"]):
        # Sporcu başına medyan -> mu_log_perf, scale_fast, scale_slow
        ath_med_lp = grp.groupby("sporcu_id")["log_perf"].median().to_numpy(dtype=float)
        # Sporcu başına tekil PB -> p25, p10, p05, p01
        ath_pb_sec = grp.groupby("sporcu_id")["derece_saniye"].min().to_numpy(dtype=float)
        ath_pb_lp = grp.groupby("sporcu_id")["log_perf"].max().to_numpy(dtype=float)

        n_res = int(len(grp))
        n_ath = int(len(ath_med_lp))
        n_ev = int(grp["event_id"].nunique())

        mu_lp = float(np.median(ath_med_lp))
        diff = ath_med_lp - mu_lp
        pos = diff[diff >= 0.0]
        neg = -diff[diff < 0.0]
        mad_lp = max(min_scale, float(np.median(np.abs(diff))) * 1.4826)
        sc_fast = max(min_scale, float(np.median(pos)) * 1.4826) if len(pos) >= 10 else mad_lp
        sc_slow = max(min_scale, float(np.median(neg)) * 1.4826) if len(neg) >= 10 else mad_lp

        pcts_sec = np.percentile(ath_pb_sec, [5, 10, 25, 50, 75, 90, 95])
        p05_lp = float(np.percentile(ath_pb_lp, 95))
        p10_lp = float(np.percentile(ath_pb_lp, 90))
        p25_lp = float(np.percentile(ath_pb_lp, 75))

        top3_lp = float(np.mean(np.sort(ath_pb_lp)[-min(3, n_ath):]))
        if n_ath >= 300:
            p01_lp = float(np.percentile(ath_pb_lp, 99))
            p01_src = "exact_p01"
        elif n_ath >= 10:
            p01_lp = top3_lp
            p01_src = "top3_fallback"
        else:
            p01_lp = p05_lp
            p01_src = "p05_fallback"

        ref_rows.append({
            "cinsiyet": g_c,
            "stil": st,
            "mesafe": int(dist),
            "age_int": int(age_i),
            "n_results": n_res,
            "n_athletes": n_ath,
            "n_events": n_ev,
            "sufficiency_flag": "yeterli" if n_ath >= 30 else ("sinirda" if n_ath >= 10 else "yetersiz"),
            "mu_log_perf": round(mu_lp, 5),
            "median_sec": round(float(np.exp(-mu_lp)), 2),
            "scale_fast": round(sc_fast, 5),
            "scale_slow": round(sc_slow, 5),
            "p25_sec": round(float(pcts_sec[2]), 2),
            "p10_sec": round(float(pcts_sec[1]), 2),
            "p05_sec": round(float(pcts_sec[0]), 2),
            "p01_sec": round(float(np.exp(-p01_lp)), 2),
            "p25_log_perf": round(p25_lp, 5),
            "p10_log_perf": round(p10_lp, 5),
            "p05_log_perf": round(p05_lp, 5),
            "p01_log_perf": round(p01_lp, 5),
            "p01_source": p01_src,
            "top3_mean_log_perf": round(top3_lp, 5),
        })

    ref_df = pd.DataFrame(ref_rows).sort_values(["cinsiyet", "stil", "mesafe", "age_int"]).reset_index(drop=True)
    return ref_df, curve_params


def build_reference_v2() -> Dict[str, object]:
    t0 = time.time()
    V2_DIR.mkdir(parents=True, exist_ok=True)
    cfg = FeatureConfig()
    df, dq = load_clean_base_dataset(DB_PATH, cfg)
    ref_df, curve_params = fit_v2_reference(df, min_scale=cfg.min_scale)

    out_pq = V2_DIR / "reference_distribution_50m_7_20_v2.parquet"
    ref_df.to_parquet(out_pq, index=False, compression="snappy")

    audit = {
        "n_clean_rows": int(len(df)),
        "n_cells": int(len(ref_df)),
        "yeterli_n_athletes_ge_30": int((ref_df["n_athletes"] >= 30).sum()),
        "sinirda_10_29": int(((ref_df["n_athletes"] >= 10) & (ref_df["n_athletes"] < 30)).sum()),
        "yetersiz_lt_10": int((ref_df["n_athletes"] < 10).sum()),
        "p01_source_counts": ref_df["p01_source"].value_counts().to_dict(),
        "elapsed_seconds": round(time.time() - t0, 2),
    }
    (V2_DIR / "reference_v2_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return audit


if __name__ == "__main__":
    print(json.dumps(build_reference_v2(), ensure_ascii=False, indent=2))
