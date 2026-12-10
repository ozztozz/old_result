# -*- coding: utf-8 -*-
"""
tyf_perf_engine/reports/meet_857/score_meet_857.py
==================================================
`event_id = 857` (ANKARA - 14+ YAŞ (2012+) BARAJ GEÇME YARIŞMALARI, 2026-12-01..03)
için Aşama 8 üretim motoruyla detaylı sporcu ve kulüp puanlama tablolarını üretir.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tyf_perf_engine.athlete_scoring import score_athletes_summary
from tyf_perf_engine.club_scoring import score_clubs
from tyf_perf_engine.data_loader import DEFAULT_DB_PATH, load_race_results
from tyf_perf_engine.data_quality import filter_log_time_outliers
from tyf_perf_engine.development_models import ModelA, ModelB, ModelC, build_longitudinal_pairs
from tyf_perf_engine.performance_normalizer import PerformanceNormalizer


def main():
    out_dir = Path(__file__).resolve().parent
    db_path = DEFAULT_DB_PATH

    # 1. Müsabaka bitiş tarihine (2026-12-03) kadar olan tüm veriyi yükle (gelecek sızıntısız)
    df_raw = load_race_results(db_path=db_path, min_date="2020-01-01", max_date="2026-12-03")
    df = filter_log_time_outliers(df_raw)

    # 2. Sürekli yaş normları (<= 2025-12-31)
    norm_end = "2025-12-31"
    normalizer = PerformanceNormalizer(min_cell_obs=30).fit(df[df["event_date"] <= norm_end])
    z_all = normalizer.transform(df)

    # 3. Model A & B ve Cal1 katsayıları (<= 2025-12-31)
    train_pairs = build_longitudinal_pairs(
        z_all[z_all["event_date"] <= norm_end],
        t0_start="2024-01-01", t0_end="2024-12-31",
        t1_start="2025-01-01", t1_end="2025-12-31",
    )
    model_a = ModelA().fit(train_pairs)
    train_ath_a = model_a.aggregate_athletes(model_a.score_pairs(train_pairs))
    model_b = ModelB().fit(train_ath_a, within_var=model_a.within_var_)

    z_23_24 = z_all[(z_all["event_date"] >= "2023-01-01") & (z_all["event_date"] <= "2024-12-31")].copy()
    mc_cal = ModelC(n_iter=18)
    ath_c_past, _ = mc_cal.fit_transform(z_23_24)
    z_24_b = z_23_24[z_23_24["event_date"] >= "2024-01-01"].groupby("sporcu_id", as_index=False)["z_perf"].max().rename(columns={"z_perf": "z24"})
    z_25_b = z_all[(z_all["event_date"] >= "2025-01-01") & (z_all["event_date"] <= "2025-12-31")].groupby("sporcu_id", as_index=False)["z_perf"].max().rename(columns={"z_perf": "z25"})
    cal_df = ath_c_past.merge(z_24_b, on="sporcu_id").merge(z_25_b, on="sporcu_id")
    s_p, i_p = np.polyfit(cal_df["z24"], cal_df["z25"], 1)
    cal_df["target_resid"] = cal_df["z25"] - (i_p + s_p * cal_df["z24"])
    reg_cal = HuberRegressor(max_iter=300).fit(cal_df[["score_c"]].to_numpy(), cal_df["target_resid"].to_numpy())
    cal1_int, cal1_coef = float(reg_cal.intercept_), float(reg_cal.coef_[0])

    # 4. Değerlendirme penceresi: 2025-01-01 .. 2026-12-03 (event 857 dahil)
    eval_pairs = build_longitudinal_pairs(
        z_all,
        t0_start="2025-01-01", t0_end="2025-12-31",
        t1_start="2026-01-01", t1_end="2026-12-03",
    )
    eval_ath_ab = model_b.transform(model_a.aggregate_athletes(model_a.score_pairs(eval_pairs)))

    z_eval_win = z_all[z_all["event_date"] >= "2025-01-01"].copy()
    model_c = ModelC(n_iter=20)
    ath_c_df, club_c_df = model_c.fit_transform(z_eval_win)

    # Event 857 katılımcıları ve yarış kayıtları
    z_857 = z_all[z_all["event_id"] == 857].copy()
    z_t1 = z_all[(z_all["event_date"] >= "2026-01-01") & (z_all["event_date"] <= "2026-12-03")].copy()

    ath_summary = score_athletes_summary(
        eval_ath_ab, ath_c_df, z_t1,
        tau_ath1_sq=model_c.tau_ath1_sq_,
        cal1_intercept=cal1_int,
        cal1_coef=cal1_coef,
    )

    # Sporcu isimlerini salt-okunur DB'den al
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    names_df = pd.read_sql_query("SELECT id AS sporcu_id, sporcu_adi, dogum_yili FROM sporcular", conn)
    conn.close()

    # Event 857 sporcu özeti
    m857_ath_meta = (
        z_857.sort_values("z_perf", ascending=False)
        .groupby("sporcu_id", as_index=False)
        .agg(
            kulup_id_857=("kulup_id", "first"),
            kulup_adi_857=("kulup_adi", "first"),
            starts_857=("result_id", "count"),
            best_ev_857=("ev_key", "first"),
            best_time_857=("derece_saniye", "first"),
            best_z_857=("z_perf", "first"),
        )
    )
    m857_ath = (
        m857_ath_meta
        .merge(names_df, on="sporcu_id", how="left")
        .merge(ath_summary, on="sporcu_id", how="left")
        .sort_values(["rank_eligible", "dev_score"], ascending=[False, False])
        .reset_index(drop=True)
    )
    m857_ath.to_csv(out_dir / "meet_857_athletes.csv", index=False, encoding="utf-8-sig")

    # Event 857'ye katılan kulüpler (okul hariç) için Stage 8 kulüp puanlaması
    clubs_all = score_clubs(
        ath_summary, z_t1, club_c_df=club_c_df,
        score_col="score_b", se_col="se_b", weight_mode="marginal_cap",
    )
    club_857_ids = set(z_857[z_857["is_club_evaluable"]]["kulup_id"].dropna().unique())
    club_857_starts = (
        z_857[z_857["is_club_evaluable"]]
        .groupby("kulup_id", as_index=False)
        .agg(athletes_857=("sporcu_id", "nunique"), starts_857=("result_id", "count"))
    )
    m857_clubs = (
        clubs_all[clubs_all["kulup_id"].isin(club_857_ids)]
        .merge(club_857_starts, on="kulup_id", how="left")
        .sort_values(["rank_eligible", "conservative_dev_score"], ascending=[False, False])
        .reset_index(drop=True)
    )
    m857_clubs.to_csv(out_dir / "meet_857_clubs.csv", index=False, encoding="utf-8-sig")

    print(f"EVENT 857 VALID RESULTS: {len(z_857):,}, ATHLETES: {len(m857_ath):,}, CLUBS (non-school): {len(m857_clubs):,}")
    print("\n=== EVENT 857: KULÜP PUANLAMA TABLOSU (İLK 20) ===")
    c_cols = ["kulup_adi", "kulup_il", "athletes_857", "athlete_count", "event_count", "data_sufficiency", "rank_eligible", "raw_dev_score", "eb_dev_score", "club_dev_index_50", "ci_low", "ci_high"]
    print(m857_clubs[c_cols].head(20).round(4).to_string(index=False))

    print("\n=== EVENT 857: SPORCU GELİŞİM TABLOSU (RANK ELIGIBLE İLK 20) ===")
    a_elig = m857_ath[m857_ath["rank_eligible"] == True]
    a_cols = ["sporcu_adi", "dogum_yili", "kulup_adi_857", "best_ev_857", "best_z_857", "dev_score", "dev_index_50", "cal1_pred", "ci_low", "ci_high", "reliability_score", "reliability_label", "n_races"]
    print(a_elig[a_cols].head(20).round(4).to_string(index=False))


if __name__ == "__main__":
    main()
