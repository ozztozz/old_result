# -*- coding: utf-8 -*-
"""
api_bridge.py
=============
Üretilen `tyf_perf_engine/output/` önbellek dosyalarından (CSV/JSON)
sporcu ve kulüp gelişim skorlarını O(1) sürede okuyan salt-okunur servis katmanı.
Mevcut `yuzme_projesi` API uç noktalarını bozmadan entegre edilebilir.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

_DEFAULT_OUT_DIR = Path(__file__).resolve().parent / "output"
_PERF_REDIS_TTL = 86400
_REDIS_CLIENT_SENTINEL = object()
_REDIS_CLIENT: Any = _REDIS_CLIENT_SENTINEL


def _get_redis_client():
    global _REDIS_CLIENT
    if _REDIS_CLIENT is not _REDIS_CLIENT_SENTINEL:
        return _REDIS_CLIENT
    try:
        import redis
        redis_url = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
        client = redis.Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
            retry_on_timeout=False,
        )
        _REDIS_CLIENT = client
        return client
    except Exception:
        _REDIS_CLIENT = None
        return None


def _is_na(val: Any) -> bool:
    if val is None:
        return True
    s = str(val).strip()
    return s in ("", "nan", "NaN", "None", "null", "NULL")


def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if _is_na(val):
        return False
    return str(val).strip().lower() in ("true", "1", "yes", "evet")


def _parse_int(val: Any, default: int = 0) -> int:
    if _is_na(val):
        return default
    return int(float(val))


def _parse_float(val: Any, digits: int) -> Optional[float]:
    if _is_na(val):
        return None
    return round(float(val), digits)


def _file_sig(path: Path) -> str:
    st = path.stat()
    return f"{st.st_mtime_ns}:{st.st_size}"


def _redis_scope(out_dir_str: str) -> str:
    try:
        if out_dir_str == str(_DEFAULT_OUT_DIR.resolve()):
            return "default"
    except Exception:
        pass
    return hashlib.md5(out_dir_str.encode("utf-8")).hexdigest()[:10]


def _write_hash_to_redis(
    client,
    hash_key: str,
    sig_key: str,
    sig: str,
    records: Dict[int, Any],
) -> None:
    try:
        client.delete(sig_key, hash_key)
        batch: Dict[str, str] = {}
        for k, v in records.items():
            batch[str(k)] = json.dumps(v, ensure_ascii=False)
            if len(batch) >= 2000:
                client.hset(hash_key, mapping=batch)
                batch = {}
        if batch:
            client.hset(hash_key, mapping=batch)
        pipe = client.pipeline(transaction=False)
        pipe.expire(hash_key, _PERF_REDIS_TTL)
        pipe.set(sig_key, sig, ex=_PERF_REDIS_TTL)
        pipe.execute()
    except Exception:
        pass


@lru_cache(maxsize=2)
def _load_club_map(out_dir_str: str) -> Dict[int, Dict[str, Any]]:
    path = Path(out_dir_str) / "club_development.csv"
    if not path.is_file():
        return {}
    records: Dict[int, Dict[str, Any]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            cid = _parse_int(r.get("kulup_id"))
            records[cid] = {
                "club_id": cid,
                "club_name": r.get("kulup_adi") or None,
                "province": r.get("kulup_il") or None,
                "athlete_count": _parse_int(r.get("athlete_count")),
                "event_count": _parse_int(r.get("event_count")),
                "data_sufficiency": r.get("data_sufficiency") or "",
                "rank_eligible": _parse_bool(r.get("rank_eligible")),
                "raw_dev_score": _parse_float(r.get("raw_dev_score"), 4) or 0.0,
                "eb_dev_score": _parse_float(r.get("eb_dev_score"), 4) or 0.0,
                "conservative_dev_score": _parse_float(r.get("conservative_dev_score"), 4) or 0.0,
                "club_dev_index_50": _parse_float(r.get("club_dev_index_50"), 2) or 0.0,
                "eb_se": _parse_float(r.get("eb_se"), 4) or 0.0,
                "ci_low": _parse_float(r.get("ci_low"), 4) or 0.0,
                "ci_high": _parse_float(r.get("ci_high"), 4) or 0.0,
                "club_slope_c": _parse_float(r.get("club_slope_c"), 4),
            }
    return records


@lru_cache(maxsize=2)
def _load_athlete_map(out_dir_str: str) -> Dict[int, Dict[str, Any]]:
    path = Path(out_dir_str) / "athlete_development.csv"
    if not path.is_file():
        return {}
    records: Dict[int, Dict[str, Any]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            dev_raw = r.get("dev_score")
            if _is_na(dev_raw):
                continue
            aid = _parse_int(r.get("sporcu_id"))
            level_tier = r.get("level_tier")
            latest_quarter = r.get("latest_quarter")
            tier_change_label = r.get("tier_change_label")
            records[aid] = {
                "athlete_id": aid,
                # 1. Ana Gelişim Puanı (Model C)
                "development": {
                    "dev_score": round(float(dev_raw), 4),
                    "dev_index_50": _parse_float(r.get("dev_index_50"), 2) or 0.0,
                    "dev_percentile": _parse_float(r.get("dev_percentile"), 1),
                },
                # 2. Ayrı Tutulan Gelecek Dönem Tahmini (Cal1)
                "prediction_cal1": {
                    "cal1_pred": _parse_float(r.get("cal1_pred"), 4),
                    "cal1_ci_low": _parse_float(r.get("cal1_ci_low"), 4),
                    "cal1_ci_high": _parse_float(r.get("cal1_ci_high"), 4),
                },
                # 3. Ayrı Tutulan Güvenilirlik ve %95 Güven Aralığı
                "reliability": {
                    "dev_se": _parse_float(r.get("dev_se"), 4) or 0.0,
                    "ci_low": _parse_float(r.get("ci_low"), 4) or 0.0,
                    "ci_high": _parse_float(r.get("ci_high"), 4) or 0.0,
                    "reliability_score": _parse_float(r.get("reliability_score"), 4) or 0.0,
                    "reliability_label": str(r.get("reliability_label") or ""),
                    "rank_eligible": _parse_bool(r.get("rank_eligible")),
                },
                "n_races": _parse_int(r.get("n_races")),
                "n_events": _parse_int(r.get("n_events")),
                "score_b": _parse_float(r.get("score_b"), 4),
                "score_c": _parse_float(r.get("score_c"), 4),
                "coach_summary": {
                    "level_percentile": _parse_float(r.get("level_percentile"), 1),
                    "level_tier": None if _is_na(level_tier) else str(level_tier),
                    "peer_dev_percentile": _parse_float(r.get("peer_dev_percentile"), 1),
                    "latest_quarter": None if _is_na(latest_quarter) else str(latest_quarter),
                    "tier_jumped": _parse_bool(r.get("tier_jumped")),
                    "tier_change_label": "" if _is_na(tier_change_label) else str(tier_change_label),
                    "latest_adj_delta_z": _parse_float(r.get("latest_adj_delta_z"), 4),
                },
            }
    return records


@lru_cache(maxsize=2)
def _load_quarterly_map(out_dir_str: str) -> Dict[int, List[Dict[str, Any]]]:
    path = Path(out_dir_str) / "athlete_quarterly_development.csv"
    if not path.is_file():
        return {}
    records: Dict[int, List[Dict[str, Any]]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            aid = _parse_int(r.get("sporcu_id"))
            tier_change_label = r.get("tier_change_label")
            records.setdefault(aid, []).append({
                "quarter": str(r.get("quarter") or ""),
                "n_races": _parse_int(r.get("n_races")),
                "level_z": _parse_float(r.get("level_z"), 3) or 0.0,
                "best_z": _parse_float(r.get("best_z"), 3) or 0.0,
                "index_50": _parse_float(r.get("index_50"), 1) or 0.0,
                "level_percentile": _parse_float(r.get("level_percentile"), 1) or 0.0,
                "level_tier": str(r.get("level_tier") or ""),
                "delta_z": _parse_float(r.get("delta_z"), 3),
                "adj_delta_z": _parse_float(r.get("adj_delta_z"), 3),
                "cum_delta_z": _parse_float(r.get("cum_delta_z"), 3),
                "tier_jumped": _parse_bool(r.get("tier_jumped")),
                "tier_change_label": "" if _is_na(tier_change_label) else str(tier_change_label),
            })
    return records


def warm_perf_engine_redis(out_dir: Path | str = _DEFAULT_OUT_DIR) -> Dict[str, int]:
    """Performans motoru sporcu haritalarını Redis Hash'lerine yükler."""
    out_dir_str = str(Path(out_dir).resolve())
    client = _get_redis_client()
    if client is None:
        return {"athlete_dev": 0, "athlete_quarterly": 0}

    scope = _redis_scope(out_dir_str)
    counts = {"athlete_dev": 0, "athlete_quarterly": 0}

    ath_path = Path(out_dir_str) / "athlete_development.csv"
    if ath_path.is_file():
        sig = _file_sig(ath_path)
        sig_key = f"yuzme:perf:{scope}:athlete_dev:sig"
        hash_key = f"yuzme:perf:{scope}:athlete_dev"
        if client.get(sig_key) != sig:
            amap = _load_athlete_map(out_dir_str)
            _write_hash_to_redis(client, hash_key, sig_key, sig, amap)
            counts["athlete_dev"] = len(amap)
        else:
            counts["athlete_dev"] = int(client.hlen(hash_key) or 0)

    q_path = Path(out_dir_str) / "athlete_quarterly_development.csv"
    if q_path.is_file():
        sig = _file_sig(q_path)
        sig_key = f"yuzme:perf:{scope}:athlete_quarterly:sig"
        hash_key = f"yuzme:perf:{scope}:athlete_quarterly"
        if client.get(sig_key) != sig:
            qmap = _load_quarterly_map(out_dir_str)
            _write_hash_to_redis(client, hash_key, sig_key, sig, qmap)
            counts["athlete_quarterly"] = len(qmap)
        else:
            counts["athlete_quarterly"] = int(client.hlen(hash_key) or 0)

    return counts


def get_athlete_quarterly_trend(athlete_id: int, out_dir: Path | str = _DEFAULT_OUT_DIR) -> List[Dict[str, Any]]:
    """Sporcunun 3'er aylık dönemlik seviye, dilim, dilim atlama ve gelişim serisini döner."""
    out_dir_str = str(Path(out_dir).resolve())
    aid = int(athlete_id)
    path = Path(out_dir_str) / "athlete_quarterly_development.csv"
    if not path.is_file():
        return []

    client = _get_redis_client()
    if client is not None:
        try:
            scope = _redis_scope(out_dir_str)
            sig = _file_sig(path)
            sig_key = f"yuzme:perf:{scope}:athlete_quarterly:sig"
            hash_key = f"yuzme:perf:{scope}:athlete_quarterly"
            if client.get(sig_key) == sig:
                raw = client.hget(hash_key, str(aid))
                return json.loads(raw) if raw else []
            qmap = _load_quarterly_map(out_dir_str)
            _write_hash_to_redis(client, hash_key, sig_key, sig, qmap)
            return qmap.get(aid, [])
        except Exception:
            pass

    return _load_quarterly_map(out_dir_str).get(aid, [])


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
    out_dir_str = str(Path(out_dir).resolve())
    aid = int(athlete_id)
    path = Path(out_dir_str) / "athlete_development.csv"
    if not path.is_file():
        return None

    client = _get_redis_client()
    if client is not None:
        try:
            scope = _redis_scope(out_dir_str)
            sig = _file_sig(path)
            sig_key = f"yuzme:perf:{scope}:athlete_dev:sig"
            hash_key = f"yuzme:perf:{scope}:athlete_dev"
            if client.get(sig_key) == sig:
                raw = client.hget(hash_key, str(aid))
                return json.loads(raw) if raw else None
            amap = _load_athlete_map(out_dir_str)
            _write_hash_to_redis(client, hash_key, sig_key, sig, amap)
            return amap.get(aid)
        except Exception:
            pass

    return _load_athlete_map(out_dir_str).get(aid)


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
