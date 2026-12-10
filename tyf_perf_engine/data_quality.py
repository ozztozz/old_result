# -*- coding: utf-8 -*-
"""
data_quality.py
===============
Veri kalitesi, bölgesel/dönemsel kapsam ve örneklem yeterliliği analizleri.
"""

from __future__ import annotations

from typing import Dict

import numpy as np
import pandas as pd


def compute_coverage_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Aylık müsabaka, il, sporcu, kulüp ve sonuç kapsam özetini üretir."""
    grp = df.groupby("ym", as_index=False).agg(
        events_cnt=("event_id", "nunique"),
        event_cities_cnt=("event_sehir", lambda x: x.dropna().astype(str).str.strip().replace("", np.nan).dropna().nunique()),
        club_ils_cnt=("kulup_il", lambda x: x.dropna().astype(str).str.strip().replace("", np.nan).dropna().nunique()),
        results_cnt=("result_id", "count"),
        athletes_cnt=("sporcu_id", "nunique"),
        clubs_cnt=("kulup_id", "nunique"),
        median_age=("age_int", "median"),
    )
    return grp.sort_values("ym").reset_index(drop=True)


def compute_sample_sufficiency_matrix(
    df: pd.DataFrame,
    course: str = "LCM",
    min_age: int = 8,
    max_age: int = 18,
) -> Dict[str, object]:
    """(cinsiyet × yaş × branş) hücreleri için tekil sporcu sayıları ve yeterlilik özeti."""
    sub = df[(df["course"] == course) & (df["age_int"].between(min_age, max_age))]
    cells = sub.groupby(["gender", "age_int", "ev_key"], as_index=False)["sporcu_id"].nunique()
    cells = cells.rename(columns={"sporcu_id": "n_athletes"})
    total_cells = len(cells)
    summary = {
        "total_cells": total_cells,
        "lt_15": int((cells["n_athletes"] < 15).sum()),
        "lt_30": int((cells["n_athletes"] < 30).sum()),
        "lt_60": int((cells["n_athletes"] < 60).sum()),
        "lt_150": int((cells["n_athletes"] < 150).sum()),
    }
    return {"cells": cells, "summary": summary}


def filter_log_time_outliers(
    df: pd.DataFrame,
    mad_k_fast: float = 4.5,
    mad_k_slow: float = 5.5,
) -> pd.DataFrame:
    """
    (course, gender, age_int, ev_key) grubunda medyan + MAD tabanlı
    imkansız/hatalı süre aykırı değerlerini temizler (10 yaş ve altında yavaş uç korunur).
    """
    if df.empty:
        return df
    g_cols = ["course", "gender", "age_int", "ev_key"]
    stats = df.groupby(g_cols)["log_perf"].agg(
        med="median",
        mad=lambda x: float(np.median(np.abs(x - np.median(x)))) * 1.4826,
    ).reset_index()
    merged = df.merge(stats, on=g_cols, how="left")
    scale = merged["mad"].clip(lower=0.04)  # en az %4 log-süre ölçeği
    too_fast = merged["log_perf"] > (merged["med"] + mad_k_fast * scale)
    too_slow = (merged["age_int"] > 10) & (merged["log_perf"] < (merged["med"] - mad_k_slow * scale))
    keep = ~(too_fast | too_slow)
    return df.loc[keep.values].reset_index(drop=True)
