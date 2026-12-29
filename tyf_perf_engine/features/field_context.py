# -*- coding: utf-8 -*-
"""
tyf_perf_engine/features/field_context.py
=========================================
Yarış öncesi başlangıç listesi (`CANLI_START_LISTESI`) tabanlı rakip ortamı
(`field_strength_median_z_prev`, `field_top3_mean_z_prev`, `field_size_branch`,
`rank_pct_in_field_prev`) özniteliklerini üretir.

Kesin Kurallar (Bölüm 6.3 & 6.7):
- Yalnızca `start_list_available_at <= prediction_timestamp` koşulunu sağlayan
  başlangıç listeleri kullanılır; aksi halde `np.nan` bırakılır.
- Rakiplerin yalnızca `date_days < target_date` (strictly prior) en son geçerli
  `z_perf` değerleri kullanılır.
- Hedef sporcu rakip grubundan çıkarılır (Leave-One-Out).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import pandas as pd

from .base_loader import map_stroke, normalize_gender, resolve_course
from .config import BRANCH_TO_ID, OLYMPIC_EVENTS


def compute_field_context_features(
    df: pd.DataFrame,
    db_path: Path,
    ath_prior_z: np.ndarray,
) -> pd.DataFrame:
    """
    Başlangıç listesi bulunan yarışlar için yarış öncesi rakip gücü özelliklerini hesaplar.
    `ath_prior_z`: hedef sporcunun kendi geçmiş `son_3_medyan` (rank_pct hesabı için).
    """
    n = len(df)
    field_med = np.full(n, np.nan, dtype=np.float64)
    field_top3 = np.full(n, np.nan, dtype=np.float64)
    field_size = np.full(n, np.nan, dtype=np.float64)
    rank_pct = np.full(n, np.nan, dtype=np.float64)
    max_src_days_field = np.full(n, -1, dtype=np.int64)

    db_uri = f"file:{db_path.resolve()}?mode=ro"
    conn = sqlite3.connect(db_uri, uri=True)
    try:
        sl_df = pd.read_sql_query(
            """
            SELECT
                y.sporcu_id,
                y.event_id,
                y.stil,
                y.mesafe,
                COALESCE(NULLIF(TRIM(y.cinsiyet), ''), s.cinsiyet) AS raw_gender,
                e.musabaka_adi,
                e.havuz AS event_havuz,
                e.yaris_tarihi_baslangic AS event_date,
                COALESCE(d.olusturulma_tarihi, e.yaris_tarihi_baslangic) AS start_list_available_at
            FROM yaris_sonuclari y
            JOIN events e ON e.id = y.event_id
            JOIN sporcular s ON s.id = y.sporcu_id
            LEFT JOIN canli_yaris_dosyalari d ON d.id = y.canli_dosya_id
            WHERE y.kaynak_turu = 'CANLI_START_LISTESI'
              AND e.yaris_tarihi_baslangic >= '2023-01-01'
              AND e.yaris_tarihi_baslangic <= '2026-12-31'
            """,
            conn,
        )
    finally:
        conn.close()

    if sl_df.empty:
        return pd.DataFrame(
            {
                "field_strength_median_z_prev": field_med,
                "field_top3_mean_z_prev": field_top3,
                "field_size_branch": field_size,
                "rank_pct_in_field_prev": rank_pct,
                "max_source_date_field": max_src_days_field,
            },
            index=df.index,
        )

    sl_df["cinsiyet"] = sl_df["raw_gender"].apply(normalize_gender)
    sl_df["stil"] = sl_df["stil"].apply(lambda s: map_stroke(s) if pd.notna(s) else None)
    sl_df["mesafe_int"] = pd.to_numeric(sl_df["mesafe"], errors="coerce")
    valid_ol = sl_df.apply(
        lambda r: r["stil"] in OLYMPIC_EVENTS and pd.notna(r["mesafe_int"]) and int(r["mesafe_int"]) in OLYMPIC_EVENTS[r["stil"]],
        axis=1,
    )
    sl_df = sl_df[sl_df["cinsiyet"].isin(["M", "F"]) & valid_ol].copy()
    sl_df["branch_id"] = (sl_df["stil"] + "_" + sl_df["mesafe_int"].astype(int).astype(str)).map(BRANCH_TO_ID)
    sl_df["avail_dt"] = pd.to_datetime(sl_df["start_list_available_at"], errors="coerce")

    # (event_id, branch_id, cinsiyet) -> (set of athlete_ids, min_avail_ts_sec)
    sl_groups: Dict[Tuple[int, int, str], Tuple[np.ndarray, int]] = {}
    for (eid, bid, g_c), grp in sl_df.groupby(["event_id", "branch_id", "cinsiyet"], sort=False):
        avail_s = grp["avail_dt"].dropna()
        avail_sec = int(avail_s.min().timestamp()) if not avail_s.empty else 0
        sl_groups[(int(eid), int(bid), str(g_c))] = (
            grp["sporcu_id"].dropna().astype(np.int64).unique(),
            avail_sec,
        )

    # Sporcu bazında son geçerli z_perf araması için hızlı index (date_days, z_perf)
    ath_history_map: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}
    for aid, g in df.groupby("sporcu_id", sort=False):
        ath_history_map[int(aid)] = (
            g["date_days"].to_numpy(dtype=np.int64),
            g["z_perf_target"].to_numpy(dtype=np.float64),
        )

    eids = df["event_id"].to_numpy(dtype=np.int64)
    bids = df["branch_id"].to_numpy(dtype=np.int32)
    genders = df["cinsiyet"].to_numpy(dtype=object)
    ath_ids = df["sporcu_id"].to_numpy(dtype=np.int64)
    date_days = df["date_days"].to_numpy(dtype=np.int64)
    ts_sec = df["event_timestamp_sec"].to_numpy(dtype=np.int64)
    has_ts = df["has_start_time"].to_numpy(dtype=bool)

    for i in range(n):
        key = (int(eids[i]), int(bids[i]), str(genders[i]))
        entry = sl_groups.get(key)
        if entry is None:
            continue
        sl_athletes, avail_sec = entry
        pred_ts = int(ts_sec[i]) if has_ts[i] else int(date_days[i] * 86400 + 86399)
        if avail_sec > pred_ts:
            continue

        cur_d = int(date_days[i])
        cur_aid = int(ath_ids[i])
        comp_z = []
        comp_max_d = -1
        for comp_aid in sl_athletes:
            if int(comp_aid) == cur_aid:
                continue
            ah = ath_history_map.get(int(comp_aid))
            if ah is None:
                continue
            ad, az = ah
            pos = int(np.searchsorted(ad, cur_d, side="left"))
            if pos > 0:
                # Son 3 yarış medyanı (veya son geçerli performans)
                lo = max(0, pos - 3)
                comp_z.append(float(np.median(az[lo:pos])))
                if int(ad[pos - 1]) > comp_max_d:
                    comp_max_d = int(ad[pos - 1])

        field_size[i] = float(len(sl_athletes))
        if comp_z:
            arr_z = np.array(comp_z, dtype=float)
            field_med[i] = float(np.median(arr_z))
            top3_k = min(3, len(arr_z))
            field_top3[i] = float(np.mean(np.partition(arr_z, -top3_k)[-top3_k:]))
            max_src_days_field[i] = comp_max_d
            if np.isfinite(ath_prior_z[i]):
                rank_pct[i] = float(100.0 * np.mean(arr_z <= ath_prior_z[i]))

    return pd.DataFrame(
        {
            "field_strength_median_z_prev": field_med,
            "field_top3_mean_z_prev": field_top3,
            "field_size_branch": field_size,
            "rank_pct_in_field_prev": rank_pct,
            "max_source_date_field": max_src_days_field,
        },
        index=df.index,
    )
