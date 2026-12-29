# -*- coding: utf-8 -*-
"""
tyf_perf_engine/features/auditor.py
===================================
Tam-veri leakage denetimi, yön doğrulaması, lineage tablosu ve
Bölüm 5.9 + 6.6 kapsamındaki tüm audit JSON/Parquet çıktılarını üretir.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd
import pyarrow as pa
import scipy
import sklearn

from .config import FeatureConfig


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run_full_audit(
    full_df: pd.DataFrame,
    p1_cols: List[str],
    all_feature_cols: List[str],
    dq_audit: Dict[str, object],
    ref_audit: Dict[str, object],
    split_audit: Dict[str, object],
    cfg: FeatureConfig,
    db_path: Path,
    ref_csv_path: Path,
    out_dir: Path,
    elapsed_sec: float,
) -> Dict[str, object]:
    out_dir.mkdir(parents=True, exist_ok=True)
    n_rows = int(len(full_df))

    # 1. Feature Audit Report (null_pct, min, median, max)
    feat_stats: Dict[str, Dict[str, object]] = {}
    for col in all_feature_cols:
        s = full_df[col]
        null_cnt = int(s.isna().sum())
        valid = s.dropna()
        if len(valid) > 0 and pd.api.types.is_numeric_dtype(valid):
            feat_stats[col] = {
                "null_count": null_cnt,
                "null_pct": round(100.0 * null_cnt / max(n_rows, 1), 3),
                "min": round(float(valid.min()), 5),
                "median": round(float(valid.median()), 5),
                "max": round(float(valid.max()), 5),
            }
        else:
            feat_stats[col] = {
                "null_count": null_cnt,
                "null_pct": round(100.0 * null_cnt / max(n_rows, 1), 3),
            }

    (out_dir / "feature_audit_report.json").write_text(
        json.dumps({"total_rows": n_rows, "features": feat_stats}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 2. Data Quality Report
    (out_dir / "data_quality_report.json").write_text(
        json.dumps(dq_audit, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 3. Reference Coverage Report
    (out_dir / "reference_coverage_report.json").write_text(
        json.dumps(ref_audit, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 4. Leakage & Direction Audit Report (tüm veri seti üzerinde)
    target_days = full_df["date_days"].to_numpy(dtype=np.int64)
    target_ts = full_df["event_timestamp_sec"].to_numpy(dtype=np.int64)
    target_has_ts = full_df["has_start_time"].to_numpy(dtype=bool)
    ath_max = full_df["max_source_date_ath"].to_numpy(dtype=np.int64)
    ath_max_ts = full_df["max_source_ts_ath"].to_numpy(dtype=np.int64)
    eb_max = full_df["max_source_date_eb"].to_numpy(dtype=np.int64)
    fld_max = full_df["max_source_date_field"].to_numpy(dtype=np.int64)

    same_day_ath = (ath_max >= 0) & (ath_max == target_days)
    same_day_bad = same_day_ath & ((~target_has_ts) | (ath_max_ts < 0) | (ath_max_ts >= target_ts))
    ath_viol = int(np.sum((ath_max > target_days) | same_day_bad))
    eb_viol = int(np.sum((eb_max >= 0) & (eb_max >= target_days)))
    fld_viol = int(np.sum((fld_max >= 0) & (fld_max >= target_days)))
    total_viol = ath_viol + eb_viol + fld_viol

    # Yön doğrulaması: yüksek z_perf = düşük derece_saniye (yüksek log_perf)
    corr_z_lp = float(np.corrcoef(full_df["z_perf_target"], full_df["log_perf"])[0, 1])
    corr_z_sec = float(np.corrcoef(full_df["z_perf_target"], full_df["derece_saniye"])[0, 1])
    direction_ok = bool(corr_z_lp > 0.0 and corr_z_sec < 0.0)

    # Hedef değişkenin feature listelerinde olmaması kontrolü
    target_in_features = ("z_perf_target" in p1_cols) or ("z_perf_target" in all_feature_cols)

    leakage_status = "PASS" if (total_viol == 0 and direction_ok and not target_in_features) else "FAIL"
    leakage_report = {
        "status": leakage_status,
        "total_rows_checked": n_rows,
        "athlete_history_date_violations": ath_viol,
        "athlete_history_same_day_valid_with_timestamp": int(np.sum(same_day_ath & (~same_day_bad))),
        "eb_hierarchy_date_violations": eb_viol,
        "field_context_date_violations": fld_viol,
        "target_in_feature_lists": target_in_features,
        "direction_check": {
            "passed": direction_ok,
            "corr_z_vs_log_perf": round(corr_z_lp, 4),
            "corr_z_vs_derece_saniye": round(corr_z_sec, 4),
        },
    }
    (out_dir / "leakage_audit_report.json").write_text(
        json.dumps(leakage_report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 5. Feature Lineage Parquet
    def _lineage_meta(col: str) -> tuple[str, str, str, int, int]:
        if col.startswith(("club_", "province_", "observed_vs_", "days_since_last_province", "is_home_province")):
            m_d = int(eb_max[eb_max >= 0].max()) if np.any(eb_max >= 0) else -1
            return ("yaris_sonuclari, kulupler", "kulup_id, kulup_il, derece_saniye", "365d_strictly_prior_LOO", m_d, int(full_df[col].notna().sum()))
        if col.startswith(("field_", "rank_pct_in_field")):
            m_d = int(fld_max[fld_max >= 0].max()) if np.any(fld_max >= 0) else -1
            return ("yaris_sonuclari, canli_yaris_dosyalari", "CANLI_START_LISTESI, olusturulma_tarihi", "pre_race_start_list_LOO", m_d, int(full_df[col].notna().sum()))
        if col in ("age_exact", "cinsiyet_num", "cinsiyet_x_age_exact", "month_sin", "month_cos", "season_phase", "musabaka_seviyesi_num", "okul_mu", "calendar_year", "puberty_window_weight", "cinsiyet_x_puberty_window_weight", "is_lgs_age_band", "is_yks_age_band"):
            m_d = int(target_days.max())
            return ("events, sporcular, kulupler", "dogum_yili, yaris_tarihi_baslangic, okul_mu", "target_race_metadata", m_d, int(full_df[col].notna().sum()))
        m_d = int(ath_max[ath_max >= 0].max()) if np.any(ath_max >= 0) else -1
        return ("yaris_sonuclari, events", "derece_saniye, event_date, tahmini_saat", "athlete_strictly_prior", m_d, int(full_df[col].notna().sum()))

    lin_rows = []
    for col in all_feature_cols:
        src_tbl, src_col, win_desc, m_day, rec_cnt = _lineage_meta(col)
        max_date_str = str((pd.Timestamp("1970-01-01") + pd.Timedelta(days=m_day)).date()) if m_day >= 0 else None
        lin_rows.append({
            "feature_name": col,
            "source_table": src_tbl,
            "source_columns": src_col,
            "calculation_window": win_desc,
            "max_source_date": max_date_str,
            "source_record_count": rec_cnt,
            "feature_calculation_status": "OK",
            "leakage_check_status": leakage_status,
        })
    pd.DataFrame(lin_rows).to_parquet(out_dir / "feature_lineage.parquet", index=False, compression="snappy")

    # 6. Dataset Summary JSON (Reproducibility + Splitler + Hashler)
    summary = {
        "total_rows": n_rows,
        "p1_feature_count": len(p1_cols),
        "full_feature_count": len(all_feature_cols),
        "row_key": ["sporcu_id", "result_id", "event_id"],
        "splits": split_audit,
        "reference_hashes": {
            "temporal_train_ref_sha256": ref_audit.get("temporal_train_ref_sha256"),
            "unseen_train_ref_sha256": ref_audit.get("unseen_train_ref_sha256"),
            "reference_csv_sha256": sha256_file(ref_csv_path) if ref_csv_path.is_file() else None,
        },
        "source_db_sha256": sha256_file(db_path),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scipy": scipy.__version__,
            "sklearn": sklearn.__version__,
            "pyarrow": pa.__version__,
        },
        "config": cfg.to_dict(),
        "leakage_audit_status": leakage_status,
        "elapsed_seconds": round(elapsed_sec, 2),
    }
    (out_dir / "dataset_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary
