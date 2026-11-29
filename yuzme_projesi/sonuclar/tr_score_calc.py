# -*- coding: utf-8 -*-
"""
Türkiye Yüzme Veritabanı (2024-2026, Sporcu Bazlı PB) Aylık 0-100 Puan Hesaplama Modülü.
"""

import json
import os
from typing import Optional

_JSON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tr_points_0_100.json")

try:
    with open(_JSON_PATH, "r", encoding="utf-8") as _f:
        _TR_TABLE = json.load(_f)
except Exception:
    _TR_TABLE = {}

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


def compute_tr_points(
    *,
    gender: Optional[str],
    age: Optional[int],
    stroke: Optional[str],
    distance: Optional[int],
    time_cs: Optional[int],
    month: Optional[int] = None,
) -> Optional[int]:
    """
    2024-2026 sporcu bazlı aylık dağılıma göre 0-100 arası Türkiye yüzdelik puanı döndürür.
    """
    if not _TR_TABLE or age is None or not distance or not time_cs or time_cs <= 0:
        return None
    if age < 8:
        return None

    g_raw = (gender or "").strip().upper()
    if g_raw in ("M", "E", "ERKEK", "MALE"):
        g_key = "M"
    elif g_raw in ("F", "K", "KADIN", "BAYAN", "FEMALE", "W"):
        g_key = "F"
    else:
        return None

    s_raw = (stroke or "").strip().lower()
    s_key = _STROKE_MAP.get(s_raw)
    if not s_key:
        return None

    ev_key = f"{s_key}_{int(distance)}"
    if age >= 19:
        thresholds = _TR_TABLE.get(g_key, {}).get("open", {}).get(ev_key)
    else:
        m_key = str(month if (month is not None and 1 <= month <= 12) else 6)
        thresholds = _TR_TABLE.get(g_key, {}).get(str(age), {}).get(m_key, {}).get(ev_key)

    if not thresholds:
        return None

    for pkt in range(100, 0, -1):
        limit_cs = thresholds.get(str(pkt))
        if limit_cs is not None and time_cs <= limit_cs:
            return pkt
    return 0
