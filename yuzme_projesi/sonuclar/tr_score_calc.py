# -*- coding: utf-8 -*-
"""
Türkiye Yüzme Veritabanı (2018-2026, Sporcu Bazlı PB, Yıl Bazlı) 0-100 Puan Hesaplama Modülü.
"""

import json
import os
from typing import Any, Dict, Optional

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_json(filename: str) -> dict:
    path = os.path.join(_BASE_DIR, filename)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


_TR_TABLES: Dict[str, dict] = {
    "LCM": _load_json("tr_points_0_100_lcm.json"),
    "SCM": _load_json("tr_points_0_100_scm.json"),
}

_TR_METAS: Dict[str, dict] = {
    "LCM": _load_json("tr_points_0_100_lcm_meta.json"),
    "SCM": _load_json("tr_points_0_100_scm_meta.json"),
}

_TR_POOLED_TABLES: Dict[str, dict] = {
    "LCM": _load_json("tr_points_0_100_lcm_pooled_years.json"),
    "SCM": _load_json("tr_points_0_100_scm_pooled_years.json"),
}

_TR_ROLLING3M_TABLES: Dict[str, dict] = {
    "LCM": _load_json("tr_points_0_100_lcm_rolling3m.json"),
    "SCM": _load_json("tr_points_0_100_scm_rolling3m.json"),
}

_TR_SELECTION_FLOORS: Dict[str, dict] = _load_json("tr_points_selection_floors.json")

_AGE_8_10_LOW_TAIL_NOTE = (
    "8-10 yaşta yavaş uç filtresi uygulanmadığı için alt uç puanlar (1-10) geniş olabilir."
)

_STROKE_MAP = {
    "free": "FREE",
    "serbest": "FREE",
    "freestyle": "FREE",
    "back": "BACK",
    "sirt": "BACK",
    "sırt": "BACK",
    "sirtustu": "BACK",
    "sırtüstü": "BACK",
    "backstroke": "BACK",
    "breast": "BREAST",
    "kurbaga": "BREAST",
    "kurbağalama": "BREAST",
    "breaststroke": "BREAST",
    "fly": "FLY",
    "kelebek": "FLY",
    "butterfly": "FLY",
    "medley": "MEDLEY",
    "karisik": "MEDLEY",
    "karışık": "MEDLEY",
    "im": "MEDLEY",
}


def _normalize_course_key(course: Optional[str]) -> str:
    c = (course or "").strip().upper()
    if c in ("SC", "SCM", "25", "25M"):
        return "SCM"
    return "LCM"


def _blend_thresholds(
    prev_thr: Dict[str, Any],
    curr_thr: Dict[str, Any],
    w_curr: float,
) -> Dict[str, float]:
    """Önceki dönem eşiğinden güncel dönem eşiğine (curr - prev) * w_curr adımıyla geçer."""
    blended: Dict[str, float] = {}
    for pkt in range(1, 101):
        k = str(pkt)
        p_val = prev_thr.get(k)
        c_val = curr_thr.get(k)
        if p_val is not None and c_val is not None:
            blended[k] = p_val + w_curr * (c_val - p_val)
        elif c_val is not None:
            blended[k] = c_val
    return blended


def _score_from_thresholds(thresholds: Optional[dict], time_cs: int) -> Optional[int]:
    if not thresholds:
        return None
    for pkt in range(100, 0, -1):
        limit_cs = thresholds.get(str(pkt))
        if limit_cs is not None and time_cs <= limit_cs:
            return pkt
    return 0


def _score_from_threshold_list(thrs: Optional[list], time_cs: int) -> Optional[int]:
    if not thrs or len(thrs) < 100:
        return None
    for idx in range(99, -1, -1):
        limit_cs = thrs[idx]
        if limit_cs is not None and time_cs <= limit_cs:
            return idx + 1
    return 0


def _apply_selection_floor(raw_pts: Optional[int], floor_pts: int) -> Optional[int]:
    """Seçici/elit branşlarda (200m Kelebek, 800m/1500m Serbest vb.) alt tabanı havuz kalitesine göre ölçekler."""
    if raw_pts is None or floor_pts <= 0 or raw_pts <= 0:
        return raw_pts
    scaled = floor_pts + (100.0 - float(floor_pts)) * (float(raw_pts) / 100.0)
    return max(0, min(100, int(round(scaled))))


def compute_tr_points_detail(
    *,
    gender: Optional[str],
    age: Optional[int],
    stroke: Optional[str],
    distance: Optional[int],
    time_cs: Optional[int],
    month: Optional[int] = None,
    course: Optional[str] = None,
    year: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Yarış yılına göre 0-100 Türkiye yüzdelik puanını ve güven/uyarı meta bilgisini döndürür.
    2018 öncesi, open (19+) veya boş hücrelerde points=None, status='veri_yok' döner.
    Birleşik-yıl tablo varsa ayrı tr_points_pooled_years alanında sunulur.
    """
    c_key = _normalize_course_key(course)
    table = _TR_TABLES.get(c_key, {})
    meta_root = _TR_METAS.get(c_key, {})
    pooled_table = _TR_POOLED_TABLES.get(c_key, {})

    empty_resp: Dict[str, Any] = {
        "points": None,
        "status": "veri_yok",
        "label": "veri yok",
        "course": c_key,
        "confidence": "low" if c_key == "SCM" else "normal",
        "confidence_flag": None,
        "low_confidence": c_key == "SCM",
        "method_used": None,
        "n_own": None,
        "n_effective": None,
        "partial_year": False,
        "note": None,
        "pooled_years_points": None,
        "pooled_years_label": None,
    }

    if not table or age is None or not distance or not time_cs or time_cs <= 0:
        return empty_resp
    if age < 8 or age > 18:
        return empty_resp

    g_raw = (gender or "").strip().upper()
    if g_raw in ("M", "E", "ERKEK", "MALE"):
        g_key = "M"
    elif g_raw in ("F", "K", "KADIN", "KADİN", "BAYAN", "FEMALE", "W"):
        g_key = "F"
    else:
        return empty_resp

    s_raw = (stroke or "").strip().lower()
    s_key = _STROKE_MAP.get(s_raw)
    if not s_key:
        return empty_resp

    ev_key = f"{s_key}_{int(distance)}"
    hy_key = "H1" if (month is None or not (1 <= month <= 12) or month <= 6) else "H2"
    age_str = str(int(age))
    sel_floor = int(
        _TR_SELECTION_FLOORS.get(c_key, {}).get(g_key, {}).get(age_str, {}).get(ev_key, 0) or 0
    )

    # Birleşik-yıl referansı (ayrı alan, otomatik olarak tr_points yerine geçmez)
    pooled_thr = pooled_table.get(g_key, {}).get(age_str, {}).get(hy_key, {}).get(ev_key)
    pooled_pts = _apply_selection_floor(_score_from_thresholds(pooled_thr, time_cs), sel_floor)

    if year is None or int(year) < 2018:
        empty_resp["pooled_years_points"] = pooled_pts
        empty_resp["pooled_years_label"] = "yıllar birleşik referans" if pooled_pts is not None else None
        return empty_resp

    yr_str = str(int(year))
    note = _AGE_8_10_LOW_TAIL_NOTE if 8 <= age <= 10 else None

    # 1. Tercih: Hareketli 3 aylık (yıl-içi [m-2, m-1, m], n >= 30) dağılım
    if month is not None and 1 <= int(month) <= 12:
        r3_table = _TR_ROLLING3M_TABLES.get(c_key, {})
        r3_cell = (
            r3_table.get(g_key, {})
            .get(yr_str, {})
            .get(age_str, {})
            .get(str(int(month)), {})
            .get(ev_key)
        )
        if isinstance(r3_cell, list) and len(r3_cell) == 2:
            r3_n, r3_thrs = r3_cell
            r3_pts = _apply_selection_floor(_score_from_threshold_list(r3_thrs, time_cs), sel_floor)
            if r3_pts is not None:
                r3_conf = "high" if int(r3_n) >= 100 else "medium"
                return {
                    "points": r3_pts,
                    "status": "ok",
                    "label": f"{r3_pts}/100",
                    "course": c_key,
                    "confidence": "normal",
                    "confidence_flag": r3_conf,
                    "low_confidence": False,
                    "method_used": "rolling_3m",
                    "n_own": int(r3_n),
                    "n_effective": float(r3_n),
                    "partial_year": False,
                    "selection_floor": sel_floor,
                    "note": note,
                    "pooled_years_points": pooled_pts,
                    "pooled_years_label": "yıllar birleşik referans" if pooled_pts is not None else None,
                }

    # 2. Tercih (Fallback): H1 / H2 6 aylık dağılım
    thresholds = table.get(g_key, {}).get(yr_str, {}).get(age_str, {}).get(hy_key, {}).get(ev_key)
    cell_meta = meta_root.get(g_key, {}).get(yr_str, {}).get(age_str, {}).get(hy_key, {}).get(ev_key, {})

    conf_flag = cell_meta.get("confidence_flag", "low" if c_key == "SCM" else "medium")
    low_conf = conf_flag == "low"
    partial_yr = bool(cell_meta.get("partial_year", False))

    # Geriye dönük 6 aylık yayma: dönem başındaki sıçramayı (önceki -> güncel) 6 aya yayar
    effective_thresholds = thresholds
    if (
        thresholds
        and month is not None
        and 1 <= month <= 12
        and not partial_yr
        and not low_conf
    ):
        m_in_half = month if month <= 6 else month - 6
        if m_in_half < 6:
            if month <= 6:
                prev_yr, prev_age, prev_hy = int(year) - 1, int(age) - 1, "H2"
            else:
                prev_yr, prev_age, prev_hy = int(year), int(age), "H1"
            if prev_yr >= 2018 and prev_age >= 8:
                prev_thr = table.get(g_key, {}).get(str(prev_yr), {}).get(str(prev_age), {}).get(prev_hy, {}).get(ev_key)
                prev_meta = meta_root.get(g_key, {}).get(str(prev_yr), {}).get(str(prev_age), {}).get(prev_hy, {}).get(ev_key, {})
                if prev_thr and prev_meta.get("confidence_flag") != "low":
                    effective_thresholds = _blend_thresholds(prev_thr, thresholds, m_in_half / 6.0)

    pts = _apply_selection_floor(_score_from_thresholds(effective_thresholds, time_cs), sel_floor)
    if pts is None:
        empty_resp["pooled_years_points"] = pooled_pts
        empty_resp["pooled_years_label"] = "yıllar birleşik referans" if pooled_pts is not None else None
        return empty_resp

    return {
        "points": pts,
        "status": "ok",
        "label": f"{pts}/100",
        "course": c_key,
        "confidence": "low" if low_conf else "normal",
        "confidence_flag": conf_flag,
        "low_confidence": low_conf,
        "method_used": cell_meta.get("method_used"),
        "n_own": cell_meta.get("n_own"),
        "n_effective": cell_meta.get("n_effective"),
        "partial_year": partial_yr,
        "selection_floor": sel_floor,
        "note": note,
        "pooled_years_points": pooled_pts,
        "pooled_years_label": "yıllar birleşik referans" if pooled_pts is not None else None,
    }


def compute_tr_points(
    *,
    gender: Optional[str],
    age: Optional[int],
    stroke: Optional[str],
    distance: Optional[int],
    time_cs: Optional[int],
    month: Optional[int] = None,
    course: Optional[str] = None,
    year: Optional[int] = None,
) -> Optional[int]:
    """
    2018-2026 yıl bazlı dağılıma göre 0-100 arası Türkiye yüzdelik puanı döndürür.
    """
    return compute_tr_points_detail(
        gender=gender,
        age=age,
        stroke=stroke,
        distance=distance,
        time_cs=time_cs,
        month=month,
        course=course,
        year=year,
    )["points"]
