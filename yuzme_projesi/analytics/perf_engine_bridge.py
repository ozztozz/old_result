# -*- coding: utf-8 -*-
"""
analytics/perf_engine_bridge.py
===============================
`tyf_perf_engine` Aşama 8 üretim çıktılarını (`athlete_development.csv`,
`club_development.csv`, `model_audit.json`) `yuzme_projesi/analytics`
için O(1) bellek önbelleğiyle sunar.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Optional

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

try:
    from tyf_perf_engine.api_bridge import (  # type: ignore
        get_athlete_development,
        get_athlete_quarterly_trend,
        get_club_development,
        get_model_audit,
    )
    _ENGINE_AVAILABLE = True
except Exception:  # pragma: no cover
    _ENGINE_AVAILABLE = False

    def get_athlete_development(athlete_id: int) -> Optional[Dict[str, Any]]:
        return None

    def get_athlete_quarterly_trend(athlete_id: int) -> list:
        return []

    def get_club_development(club_id: int) -> Optional[Dict[str, Any]]:
        return None

    def get_model_audit() -> Dict[str, Any]:
        return {}


def is_perf_engine_available() -> bool:
    return _ENGINE_AVAILABLE and bool(get_model_audit().get("athletes_scored", 0) > 0)
