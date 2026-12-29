# -*- coding: utf-8 -*-
"""
tyf_perf_engine/features/config.py
==================================
Feature engineering ve modelleme veri seti üretimi için sabit konfigürasyon.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
_COPY_DB = ROOT_DIR / "database" / "yuzme_server_copy.db"
_LIVE_DB = ROOT_DIR / "database" / "yuzme_veritabani.db"
DB_PATH = _COPY_DB if _COPY_DB.is_file() else _LIVE_DB
REF_DIR = ROOT_DIR / "output" / "reference"
OUT_DIR = ROOT_DIR / "output" / "features"

OLYMPIC_EVENTS: Dict[str, Tuple[int, ...]] = {
    "free": (50, 100, 200, 400, 800, 1500),
    "back": (50, 100, 200),
    "breast": (50, 100, 200),
    "fly": (50, 100, 200),
    "medley": (200, 400),
}

# 17 olimpik branş için deterministik ID ve indeks haritası
BRANCH_LIST: Tuple[str, ...] = tuple(
    f"{st}_{dist}" for st, dists in OLYMPIC_EVENTS.items() for dist in dists
)
BRANCH_TO_ID: Dict[str, int] = {b: i for i, b in enumerate(BRANCH_LIST)}
STROKE_TO_ID: Dict[str, int] = {st: i for i, st in enumerate(OLYMPIC_EVENTS.keys())}

# Türkiye -> 7 Coğrafi Bölge eşlemesi (küçük harf, Türkçe karaktersiz normalize anahtarlar)
PROVINCE_TO_REGION: Dict[str, str] = {
    # Marmara
    "istanbul": "marmara", "bursa": "marmara", "kocaeli": "marmara", "tekirdag": "marmara",
    "balikesir": "marmara", "canakkale": "marmara", "edirne": "marmara", "kirklareli": "marmara",
    "sakarya": "marmara", "yalova": "marmara", "bilecik": "marmara",
    # Ege
    "izmir": "ege", "aydin": "ege", "denizli": "ege", "manisa": "ege",
    "mugla": "ege", "afyonkarahisar": "ege", "afyon": "ege", "kutahya": "ege", "usak": "ege",
    # Akdeniz
    "antalya": "akdeniz", "adana": "akdeniz", "mersin": "akdeniz", "hatay": "akdeniz",
    "isparta": "akdeniz", "burdur": "akdeniz", "kahramanmaras": "akdeniz", "osmaniye": "akdeniz",
    # İç Anadolu
    "ankara": "ic_anadolu", "konya": "ic_anadolu", "kayseri": "ic_anadolu", "eskisehir": "ic_anadolu",
    "sivas": "ic_anadolu", "kirsehir": "ic_anadolu", "nevsehir": "ic_anadolu", "nigde": "ic_anadolu",
    "aksaray": "ic_anadolu", "karaman": "ic_anadolu", "kirikkale": "ic_anadolu",
    "yozgat": "ic_anadolu", "cankiri": "ic_anadolu",
    # Karadeniz
    "trabzon": "karadeniz", "samsun": "karadeniz", "ordu": "karadeniz", "giresun": "karadeniz",
    "rize": "karadeniz", "artvin": "karadeniz", "zonguldak": "karadeniz", "kastamonu": "karadeniz",
    "sinop": "karadeniz", "bolu": "karadeniz", "duzce": "karadeniz", "karabuk": "karadeniz",
    "bartin": "karadeniz", "amasya": "karadeniz", "tokat": "karadeniz", "corum": "karadeniz",
    "gumushane": "karadeniz", "bayburt": "karadeniz",
    # Doğu Anadolu
    "erzurum": "dogu_anadolu", "malatya": "dogu_anadolu", "elazig": "dogu_anadolu",
    "van": "dogu_anadolu", "erzincan": "dogu_anadolu", "kars": "dogu_anadolu",
    "agri": "dogu_anadolu", "bingol": "dogu_anadolu", "bitlis": "dogu_anadolu",
    "hakkari": "dogu_anadolu", "igdir": "dogu_anadolu", "mus": "dogu_anadolu",
    "tunceli": "dogu_anadolu", "ardahan": "dogu_anadolu",
    # Güneydoğu Anadolu
    "gaziantep": "guneydogu", "diyarbakir": "guneydogu", "sanliurfa": "guneydogu",
    "mardin": "guneydogu", "batman": "guneydogu", "adiyaman": "guneydogu",
    "siirt": "guneydogu", "sirnak": "guneydogu", "kilis": "guneydogu",
}


@dataclass(frozen=True)
class FeatureConfig:
    random_seed: int = 42
    min_date: str = "2023-01-01"
    max_date: str = "2026-12-31"
    temporal_train_end: str = "2024-12-31"
    temporal_val_start: str = "2025-01-01"
    temporal_val_end: str = "2025-12-31"
    temporal_test_start: str = "2026-01-01"
    unseen_holdout_frac: float = 0.20

    age_min: int = 7
    age_max: int = 20
    min_ref_cell_n: int = 30
    min_scale: float = 0.04
    mad_k_fast: float = 4.5
    mad_k_slow: float = 5.5

    # EB parametreleri
    eb_window_days: int = 365
    eb_k_region: float = 50.0
    eb_k_province: float = 30.0
    eb_k_club: float = 15.0

    # Trend / eğim eşikleri
    min_n_slope_3m: int = 3
    min_span_days_3m: int = 21
    min_n_slope_6m: int = 2
    min_span_days_6m: int = 30
    min_n_slope_12m: int = 2
    min_span_days_12m: int = 60

    # Ceiling damping: np.clip(gap_to_p05 / ceiling_gap_scale, 0.0, 1.0)
    ceiling_gap_scale: float = 1.5

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)
