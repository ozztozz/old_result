# -*- coding: utf-8 -*-
"""
api_bridge.py
=============
Üretilen `tyf_perf_engine/output/` önbellek dosyalarından (CSV/JSON)
sporcu ve kulüp gelişim skorlarını O(1) sürede okuyan salt-okunur servis katmanı.
Mevcut `yuzme_projesi` API uç noktalarını bozmadan entegre edilebilir.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

_DEFAULT_OUT_DIR = Path(__file__).resolve().parent / "output"


@lru_cache(maxsize=2)
def _load_club_map(out_dir_str: str) -> Dict[int, Dict[str, Any]]:
    path = Path(out_dir_str) / "club_development.csv"
    if not path.is_file():
        return {}
    df = pd.read_csv(path)
    records: Dict[int, Dict[str, Any]] = {}
    for _, r in df.iterrows():
        cid = int(r["kulup_id"])
        records[cid] = {
            "club_id": cid,
            "club_name": r.get("kulup_adi"),
            "province": r.get("kulup_il"),
            "athlete_count": int(r["athlete_count"]),
            "event_count": int(r["event_count"]),
            "data_sufficiency": r["data_sufficiency"],
            "rank_eligible": bool(r["rank_eligible"]),
            "raw_dev_score": round(float(r["raw_dev_score"]), 4),
            "eb_dev_score": round(float(r["eb_dev_score"]), 4),
            "conservative_dev_score": round(float(r["conservative_dev_score"]), 4),
            "club_dev_index_50": round(float(r["club_dev_index_50"]), 2),
            "eb_se": round(float(r["eb_se"]), 4),
            "ci_low": round(float(r["ci_low"]), 4),
            "ci_high": round(float(r["ci_high"]), 4),
            "club_slope_c": round(float(r["club_slope_c"]), 4) if pd.notna(r.get("club_slope_c")) else None,
        }
    return records


@lru_cache(maxsize=2)
def _load_athlete_map(out_dir_str: str) -> Dict[int, Dict[str, Any]]:
    path = Path(out_dir_str) / "athlete_development.csv"
    if not path.is_file():
        return {}
    df = pd.read_csv(path)
    records: Dict[int, Dict[str, Any]] = {}
    for _, r in df.iterrows():
        aid = int(r["sporcu_id"])
        dev = r.get("dev_score")
        if pd.isna(dev):
            continue
        records[aid] = {
            "athlete_id": aid,
            # 1. Ana Gelişim Puanı (Model C)
            "development": {
                "dev_score": round(float(dev), 4),
                "dev_index_50": round(float(r["dev_index_50"]), 2),
                "dev_percentile": round(float(r["dev_percentile"]), 1) if pd.notna(r.get("dev_percentile")) else None,
            },
            # 2. Ayrı Tutulan Gelecek Dönem Tahmini (Cal1)
            "prediction_cal1": {
                "cal1_pred": round(float(r["cal1_pred"]), 4) if pd.notna(r.get("cal1_pred")) else None,
                "cal1_ci_low": round(float(r["cal1_ci_low"]), 4) if pd.notna(r.get("cal1_ci_low")) else None,
                "cal1_ci_high": round(float(r["cal1_ci_high"]), 4) if pd.notna(r.get("cal1_ci_high")) else None,
            },
            # 3. Ayrı Tutulan Güvenilirlik ve %95 Güven Aralığı
            "reliability": {
                "dev_se": round(float(r["dev_se"]), 4),
                "ci_low": round(float(r["ci_low"]), 4),
                "ci_high": round(float(r["ci_high"]), 4),
                "reliability_score": round(float(r["reliability_score"]), 4),
                "reliability_label": r["reliability_label"],
                "rank_eligible": bool(r["rank_eligible"]),
            },
            "n_races": int(r["n_races"]),
            "n_events": int(r["n_events"]),
            "score_b": round(float(r["score_b"]), 4) if pd.notna(r.get("score_b")) else None,
            "score_c": round(float(r["score_c"]), 4) if pd.notna(r.get("score_c")) else None,
            "coach_summary": {
                "level_percentile": round(float(r["level_percentile"]), 1) if pd.notna(r.get("level_percentile")) else None,
                "level_tier": r.get("level_tier") if pd.notna(r.get("level_tier")) else None,
                "peer_dev_percentile": round(float(r["peer_dev_percentile"]), 1) if pd.notna(r.get("peer_dev_percentile")) else None,
                "latest_quarter": r.get("latest_quarter") if pd.notna(r.get("latest_quarter")) else None,
                "tier_jumped": bool(r["tier_jumped"]) if pd.notna(r.get("tier_jumped")) else False,
                "tier_change_label": r.get("tier_change_label") if pd.notna(r.get("tier_change_label")) else "",
                "latest_adj_delta_z": round(float(r["latest_adj_delta_z"]), 4) if pd.notna(r.get("latest_adj_delta_z")) else None,
            },
        }
    return records


@lru_cache(maxsize=2)
def _load_quarterly_map(out_dir_str: str) -> Dict[int, List[Dict[str, Any]]]:
    path = Path(out_dir_str) / "athlete_quarterly_development.csv"
    if not path.is_file():
        return {}
    df = pd.read_csv(path)
    records: Dict[int, List[Dict[str, Any]]] = {}
    for _, r in df.iterrows():
        aid = int(r["sporcu_id"])
        records.setdefault(aid, []).append({
            "quarter": str(r["quarter"]),
            "n_races": int(r["n_races"]),
            "level_z": round(float(r["level_z"]), 3),
            "best_z": round(float(r["best_z"]), 3),
            "index_50": round(float(r["index_50"]), 1),
            "level_percentile": round(float(r["level_percentile"]), 1),
            "level_tier": str(r["level_tier"]),
            "delta_z": round(float(r["delta_z"]), 3) if pd.notna(r.get("delta_z")) else None,
            "adj_delta_z": round(float(r["adj_delta_z"]), 3) if pd.notna(r.get("adj_delta_z")) else None,
            "cum_delta_z": round(float(r["cum_delta_z"]), 3) if pd.notna(r.get("cum_delta_z")) else None,
            "tier_jumped": bool(r["tier_jumped"]) if pd.notna(r.get("tier_jumped")) else False,
            "tier_change_label": str(r["tier_change_label"]) if pd.notna(r.get("tier_change_label")) else "",
        })
    return records


def get_athlete_quarterly_trend(athlete_id: int, out_dir: Path | str = _DEFAULT_OUT_DIR) -> List[Dict[str, Any]]:
    """Sporcunun 3'er aylık dönemlik seviye, dilim, dilim atlama ve gelişim serisini döner."""
    return _load_quarterly_map(str(Path(out_dir).resolve())).get(int(athlete_id), [])


def get_club_development(club_id: int, out_dir: Path | str = _DEFAULT_OUT_DIR) -> Optional[Dict[str, Any]]:
    """Tekil kulüp gelişim skoru ve güven aralığını döner."""
    return _load_club_map(str(Path(out_dir).resolve())).get(int(club_id))


def get_top_clubs(limit: int = 20, province: Optional[str] = None, out_dir: Path | str = _DEFAULT_OUT_DIR) -> List[Dict[str, Any]]:
    """Sıralama yeterliliğine sahip (`rank_eligible=True`) kulüpleri döner."""
    cmap = _load_club_map(str(Path(out_dir).resolve()))
    items = [v for v in cmap.values() if v["rank_eligible"]]
    if province:
        p_norm = province.strip().lower()
        items = [v for v in items if str(v.get("province") or "").strip().lower() == p_norm]
    items.sort(key=lambda x: x["conservative_dev_score"], reverse=True)
    return items[:limit]


def get_athlete_development(athlete_id: int, out_dir: Path | str = _DEFAULT_OUT_DIR) -> Optional[Dict[str, Any]]:
    """Tekil sporcu gelişim skoru, Cal1 tahmini ve ayrı güvenilirlik özetini döner."""
    return _load_athlete_map(str(Path(out_dir).resolve())).get(int(athlete_id))


def get_top_athletes(limit: int = 20, out_dir: Path | str = _DEFAULT_OUT_DIR) -> List[Dict[str, Any]]:
    """Veri yeterliliğine sahip (`rank_eligible=True`) sporcuları Model C gelişim puanına göre döner."""
    amap = _load_athlete_map(str(Path(out_dir).resolve()))
    items = [v for v in amap.values() if v["reliability"]["rank_eligible"]]
    items.sort(key=lambda x: x["development"]["dev_score"], reverse=True)
    return items[:limit]


def get_model_audit(out_dir: Path | str = _DEFAULT_OUT_DIR) -> Dict[str, Any]:
    path = Path(out_dir) / "model_audit.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))
