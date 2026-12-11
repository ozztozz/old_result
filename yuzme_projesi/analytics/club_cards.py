# -*- coding: utf-8 -*-
"""
analytics/club_cards.py
=======================
Türkiye Yüzme Federasyonu (TYF) resmi müsabaka sonuçları üzerinde çalışan
Adil Kulüp Başarı Kartı Motoru (Fair Club Achievement Engine).

Mimari & İstatistiksel Kurallar:
- Tüm şema/veritabanı erişimi yalnızca `analytics/schema_adapter.py` üzerindendir.
- Tekil Lig Tanımı: Müsabaka tarihinden geriye 180 gün içinde en az 1 resmi startı olan,
  lisansı o tarihte geçerli sporcu sayısı (Gelişim: 1–25, Yükselen: 26–75, Elit: 76+).
- Minimum Örneklem & Grup Eşiği:
    * Min. 8 geçerli start (Kategori A için min. 8 PB karşılaştırılabilir start;
      Kategori B için min. 5 bazalı sporcu; Kategori D için min. 5 puanlayan sporcu).
    * Kırılım (Türkiye Genel / Lig / İl) < 5 kulüp ise `rank_available=False`.
- Küçük Örneklem Düzeltmeleri (hesap içi yuvarlama YOK; yuvarlama yalnızca gösterimde):
    * Oran metrikleri: Wilson alt güven sınırı (z=1.96).
    * Ortalama metrikleri: Empirical-Bayes shrinkage (n/(n+k), k=8 varsayılan).
- 6 Objektif Kategori (A–E + H); ham madalya sayısı asla ana metrik değildir.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
import pandas as pd

try:
    from scipy.stats import percentileofscore as _scipy_percentileofscore
except ImportError:  # pragma: no cover - scipy opsiyonel
    _scipy_percentileofscore = None

try:
    from sklearn.linear_model import HuberRegressor as _HuberRegressor
except ImportError:  # pragma: no cover - sklearn opsiyonel
    _HuberRegressor = None

from analytics.perf_engine_bridge import (
    get_athlete_development as _get_engine_athlete_dev,
    get_athlete_quarterly_trend as _get_engine_athlete_quarterly_trend,
    get_club_development as _get_engine_club_dev,
    is_perf_engine_available as _is_perf_engine_available,
)
from analytics.schema_adapter import MeetInfo, SchemaFieldMapping, SwimmingSchemaAdapter
from mobile_api.utils import detect_course, map_result_status, map_stroke, seconds_to_cs
from sonuclar.rudolph_calc import compute_rudolph_points
from sonuclar.sqlite_tr import is_ferdi_club
from sonuclar.tr_score_calc import compute_tr_points_detail


logger = logging.getLogger(__name__)
_DEFAULT_CAT_B_MODEL_PATH = Path(__file__).resolve().parent / "cache" / "cat_b_baseline_model.json"
_CAT_B_MODEL_MEM_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}

MIN_VALID_STARTS: int = 8
MIN_RANK_GROUP_SIZE: int = 5
WILSON_Z_DEFAULT: float = 1.96
EB_SHRINKAGE_K_DEFAULT: float = 8.0


@dataclass(frozen=True)
class EngineConfig:
    """Motorun tüm istatistiksel eşik ve ağırlık parametreleri (Django settings'ten okunabilir)."""

    min_valid_starts: int = MIN_VALID_STARTS
    min_rank_group_size: int = MIN_RANK_GROUP_SIZE
    min_pb_athletes: int = 4
    min_baseline_athletes: int = 3
    min_depth_athletes: int = 5
    min_z_prior_races: int = 3
    z_lookback_races: int = 5
    z_threshold: float = 1.5
    prediction_recency_days: int = 365
    prediction_min_fresh_races: int = 3
    # Tahmin ile giriş derecesi arasındaki göreli fark bu eşiği aşarsa tahmin üretilmez
    prediction_entry_conflict_pct: float = 30.0
    mad_outlier_multiplier: float = 4.0
    wilson_z: float = WILSON_Z_DEFAULT
    eb_shrinkage_k: float = EB_SHRINKAGE_K_DEFAULT
    pb_eb_shrinkage_k: float = 3.0
    pb_athlete_weight_cap: int = 3
    b_eb_shrinkage_k: float = 3.0
    b_athlete_weight_cap: int = 3
    b_baseline_days: int = 365
    b_use_unified_age_interp: bool = True
    b_use_baseline_adjustment: bool = True
    b_use_hierarchical_model_c: bool = True
    b_regression_min_obs: int = 200
    b_baseline_model_path: Optional[str] = None
    baseline_days: int = 180
    depth_weight: float = 0.6
    stability_weight: float = 0.4
    depth_athlete_score_mode: str = "sum"  # "sum" veya "best"
    youth_share_weight: float = 0.5
    youth_rudolph_weight: float = 0.5
    max_cards_per_club: int = 2
    include_schools: bool = False
    league_mode: str = "dynamic_meet_athletes"  # "dynamic_meet_athletes" | "fixed_180d"

    @classmethod
    def from_django_settings(cls, **overrides: Any) -> "EngineConfig":
        cfg: Dict[str, Any] = {}
        try:
            from django.conf import settings as dj_settings

            if dj_settings.configured:
                raw = getattr(dj_settings, "CLUB_CARDS_CONFIG", None)
                if isinstance(raw, dict):
                    cfg.update(raw)
        except Exception:
            pass
        cfg.update({k: v for k, v in overrides.items() if v is not None})
        valid_fields = cls.__dataclass_fields__.keys()
        filtered = {k: v for k, v in cfg.items() if k in valid_fields}
        return cls(**filtered)


class LeagueTier(str, Enum):
    GELISIM = "gelisim"
    YUKSELEN = "yukselen"
    ELIT = "elit"


@dataclass(frozen=True)
class LeagueSpec:
    code: str
    name: str
    short_name: str
    range_label: str
    min_athletes: int
    max_athletes: Optional[int]


LEAGUE_SPECS: Dict[LeagueTier, LeagueSpec] = {
    LeagueTier.GELISIM: LeagueSpec(
        code="gelisim",
        name="Gelişim Ligi",
        short_name="Gelişim",
        range_label="1–25 Aktif Sporcu",
        min_athletes=1,
        max_athletes=25,
    ),
    LeagueTier.YUKSELEN: LeagueSpec(
        code="yukselen",
        name="Yükselen Kulüpler Ligi",
        short_name="Yükselen Kulüpler",
        range_label="26–75 Aktif Sporcu",
        min_athletes=26,
        max_athletes=75,
    ),
    LeagueTier.ELIT: LeagueSpec(
        code="elit",
        name="Elit Kadro Ligi",
        short_name="Elit Kadro",
        range_label="76+ Aktif Sporcu",
        min_athletes=76,
        max_athletes=None,
    ),
}

CATEGORY_META: Dict[str, Dict[str, str]] = {
    "category_a": {
        "code": "A",
        "key": "category_a",
        "badge": "KATEGORİ A · KİŞİSEL REKOR (PB)",
        "title": "Kişisel Rekor Oranı (PB)",
        "subtitle": "Her sporcuya eşit ağırlıkla kişisel rekor oranı",
        "plain_explanation": "Yarışa katılan sporcular ortalama hangi oranda best time yaptı?",
        "primary_metric_label": "Sporcu Ort. Rekor Oranı",
        "n_label": "sporcu",
    },
    "category_b": {
        "code": "B",
        "key": "category_b",
        "badge": "KATEGORİ B · PUAN YÜKSELİŞİ",
        "title": "Puan Yükselişi (TR-Rudolph)",
        "subtitle": "Son 1 yıla göre ortalama puan artışı",
        "plain_explanation": "Sporcuların puanı son 1 yıldaki kendi ortalamasına göre kaç puan arttı?",
        "primary_metric_label": "Ortalama Puan Artışı",
        "n_label": "sporcu",
    },
    "category_c": {
        "code": "C",
        "key": "category_c",
        "badge": "KATEGORİ C · SÜRPRİZ HIZLI YARIŞLAR",
        "title": "Sürpriz Hızlı Yarışlar",
        "subtitle": "Beklenenden çok daha hızlı yüzülen yarışlar",
        "plain_explanation": "Sporcular beklenen sürelerinden çok daha hızlı ne kadar yarıştı?",
        "primary_metric_label": "Sürpriz Yarış Oranı",
        "n_label": "yarış",
    },
    "category_d": {
        "code": "D",
        "key": "category_d",
        "badge": "KATEGORİ D · TAKIM DENGESİ",
        "title": "Takım Dengesi ve Temiz Yarış",
        "subtitle": "Dengeli takım katkısı ve diskalifiyesiz yarış",
        "plain_explanation": "Başarı tek bir sporcuda mı, yoksa tüm takıma dengeli mi dağılmış?",
        "primary_metric_label": "Takım Dengesi Puanı",
        "n_label": "sporcu",
    },
    "category_e": {
        "code": "E",
        "key": "category_e",
        "badge": "KATEGORİ E · BARAJ & FİNAL",
        "title": "Baraj ve Final Başarısı",
        "subtitle": "Baraj geçme ve finale kalma oranı",
        "plain_explanation": "Yarışların yüzde kaçında baraj geçildi veya finale kalındı?",
        "primary_metric_label": "Baraj / Final Oranı",
        "n_label": "yarış",
    },
    "category_h": {
        "code": "H",
        "key": "category_h",
        "badge": "KATEGORİ H · GENÇ YETENEKLER",
        "title": "Genç ve Yeni Sporcu Başarısı",
        "subtitle": "Küçük yaş grubu ve yeni sporcuların katkısı",
        "plain_explanation": "Küçük yaş grubu ve ilk kez yarışan sporcular takıma ne kadar katkı verdi?",
        "primary_metric_label": "Genç Yetenek Puanı",
        "n_label": "genç sporcu",
    },
    "club_summary": {
        "code": "S",
        "key": "club_summary",
        "badge": "KULÜP İÇİ TAKIM ÖZETİ",
        "title": "Kulüp İçi Takım Özeti",
        "subtitle": "8 yarış altı — sıralamasız takım özeti",
        "plain_explanation": "Bu kulüp 8 geçerli yarışın altında kaldığı için sıralamaya girmez; sadece yarış özeti gösterilir.",
        "primary_metric_label": "Geçerli Yarış",
        "n_label": "geçerli yarış",
    },
}

ALL_RANKED_CATEGORIES: Tuple[str, ...] = (
    "category_a",
    "category_b",
    "category_c",
    "category_d",
    "category_e",
    "category_h",
)


# ------------------------------------------------------------------
# Temel İstatistiksel Yardımcı Fonksiyonlar (Tam Hassasiyet, Yuvarlama YOK)
# ------------------------------------------------------------------
def classify_league(active_athletes: int) -> LeagueSpec:
    """Sabit 180g aktif sporcu sıklet ligini döner (1–25 | 26–75 | 76+)."""
    count = max(1, int(active_athletes))
    if count <= 25:
        return LEAGUE_SPECS[LeagueTier.GELISIM]
    if count <= 75:
        return LEAGUE_SPECS[LeagueTier.YUKSELEN]
    return LEAGUE_SPECS[LeagueTier.ELIT]


def compute_dynamic_league_specs(
    eligible_meet_athletes: Sequence[int],
    *,
    min_group_size: int = MIN_RANK_GROUP_SIZE,
) -> Tuple[List[LeagueSpec], str]:
    """
    Müsabakada sıralamaya giren kulüplerin yarışa katılan benzersiz sporcu sayısına göre
    dinamik, dengeli ve en az `min_group_size` (5) kulüp içeren lig sınırlarını üretir:
      - N >= 15 (ve 3 dengeli grup mümkünse) -> 3 lig: Gelişim / Yükselen / Elit
      - 10 <= N < 15 (veya eşitlikler nedeniyle 3'lü bölünemiyorsa) -> 2 lig: Gelişim / Elit
      - N < 10 (veya 2'li bölünemiyorsa) -> tek grup: Müsabaka Geneli
    """
    counts = sorted(max(1, int(x)) for x in eligible_meet_athletes if x is not None)
    n = len(counts)
    uniq = sorted(set(counts))

    # 1) Dengeli 3 lig (her ligde >= min_group_size kulüp)
    if n >= 3 * min_group_size and len(uniq) >= 3:
        target = n / 3.0
        best_3: Optional[Tuple[Tuple[float, float], int, int]] = None
        for i, c1 in enumerate(uniq[:-2]):
            n_g = sum(1 for x in counts if x <= c1)
            if n_g < min_group_size:
                continue
            for c2 in uniq[i + 1 : -1]:
                n_y = sum(1 for x in counts if c1 < x <= c2)
                n_e = n - n_g - n_y
                if n_y < min_group_size or n_e < min_group_size:
                    continue
                score = (
                    max(abs(n_g - target), abs(n_y - target), abs(n_e - target)),
                    (n_g - target) ** 2 + (n_y - target) ** 2 + (n_e - target) ** 2,
                )
                if best_3 is None or score < best_3[0]:
                    best_3 = (score, c1, c2)
        if best_3 is not None:
            _, c1, c2 = best_3
            g_lbl = f"1–{c1} Sporcu" if c1 > 1 else "1 Sporcu"
            y_lo = c1 + 1
            y_lbl = f"{y_lo}–{c2} Sporcu" if c2 > y_lo else f"{y_lo} Sporcu"
            e_lo = c2 + 1
            e_lbl = f"{e_lo}+ Sporcu"
            specs = [
                LeagueSpec(
                    code="gelisim",
                    name="Gelişim Ligi",
                    short_name="Gelişim",
                    range_label=g_lbl,
                    min_athletes=1,
                    max_athletes=c1,
                ),
                LeagueSpec(
                    code="yukselen",
                    name="Yükselen Kulüpler Ligi",
                    short_name="Yükselen",
                    range_label=y_lbl,
                    min_athletes=y_lo,
                    max_athletes=c2,
                ),
                LeagueSpec(
                    code="elit",
                    name="Elit Kadro Ligi",
                    short_name="Elit Kadro",
                    range_label=e_lbl,
                    min_athletes=e_lo,
                    max_athletes=None,
                ),
            ]
            basis = (
                f"Bu müsabakaya katılan benzersiz sporcu sayısına göre dinamik 3 lig "
                f"(Gelişim: {g_lbl}, Yükselen: {y_lbl}, Elit: {e_lbl})"
            )
            return (specs, basis)

    # 2) Dengeli 2 lig (her ligde >= min_group_size kulüp)
    if n >= 2 * min_group_size and len(uniq) >= 2:
        target = n / 2.0
        best_2: Optional[Tuple[float, int]] = None
        for c1 in uniq[:-1]:
            n_g = sum(1 for x in counts if x <= c1)
            n_e = n - n_g
            if n_g < min_group_size or n_e < min_group_size:
                continue
            diff = abs(n_g - target)
            if best_2 is None or diff < best_2[0]:
                best_2 = (diff, c1)
        if best_2 is not None:
            _, c1 = best_2
            g_lbl = f"1–{c1} Sporcu" if c1 > 1 else "1 Sporcu"
            e_lo = c1 + 1
            e_lbl = f"{e_lo}+ Sporcu"
            specs = [
                LeagueSpec(
                    code="gelisim",
                    name="Gelişim Ligi",
                    short_name="Gelişim",
                    range_label=g_lbl,
                    min_athletes=1,
                    max_athletes=c1,
                ),
                LeagueSpec(
                    code="elit",
                    name="Elit Kadro Ligi",
                    short_name="Elit Kadro",
                    range_label=e_lbl,
                    min_athletes=e_lo,
                    max_athletes=None,
                ),
            ]
            basis = (
                f"Bu müsabakaya katılan benzersiz sporcu sayısına göre dinamik 2 lig "
                f"(Gelişim: {g_lbl}, Elit: {e_lbl})"
            )
            return (specs, basis)

    # 3) Tek grup (sıralamaya giren kulüp sayısı 2 dengeli lige yetmiyorsa)
    range_lbl = (
        f"{counts[0]}–{counts[-1]} Sporcu"
        if counts and counts[0] != counts[-1]
        else (f"{counts[0]} Sporcu" if counts else "Tüm Takımlar")
    )
    specs = [
        LeagueSpec(
            code="genel",
            name="Müsabaka Geneli",
            short_name="Genel",
            range_label=range_lbl,
            min_athletes=1,
            max_athletes=None,
        )
    ]
    basis = (
        "Bu müsabakada sıralamaya giren kulüp sayısı dengeli alt ligler için yetersiz olduğundan "
        "tüm takımlar tek grupta (Müsabaka Geneli) değerlendirilir"
    )
    return (specs, basis)


def classify_club_in_specs(athlete_count: int, specs: Sequence[LeagueSpec]) -> LeagueSpec:
    """Verilen sporcu sayısını dinamik (veya sabit) `LeagueSpec` listesinde uygun lige atar."""
    cnt = max(1, int(athlete_count))
    for spec in specs:
        if spec.max_athletes is None or cnt <= spec.max_athletes:
            return spec
    return specs[-1]


def detect_meet_age_scope(
    meet_name: str,
    athlete_ages: Sequence[Optional[int]],
) -> Dict[str, Any]:
    """
    Müsabakaya fiilen katılan benzersiz sporcuların yaş dağılımı ve müsabaka adından
    yarışın yaş sınırını çıkarır (hatalı tekil doğum yılı kayıtlarını dışlar).

    Bu sayede yaş sınırlı müsabakalarda (ör. 11–12 Yaş, 15+ Yaş, 8 Yaş) takım katılım oranı (F),
    kadro devamlılığı (I) ve alt yaş grubu hesabı (H) yalnızca yarışa katılabilecek yaş grubu
    üzerinden adil biçimde hesaplanır.
    """
    valid = [int(a) for a in athlete_ages if a is not None and 5 <= int(a) <= 80]
    if not valid:
        return {
            "min_age": None,
            "max_age": None,
            "is_age_restricted": False,
            "is_single_age": False,
            "core_ages": [],
            "label": "Tüm Yaşlar",
            "note": "Bu müsabakada yaş kısıtı tespit edilmedi.",
        }

    n = len(valid)
    counts = Counter(valid)
    # ASSUMPTION: Doğum yılı yazım hatalarının (ör. 13-14 yaş yarışında tekil 8 veya 25 yaş kaydı)
    # yaş sınırını bozmaması için sporcuların en az %3'ünü (veya büyük yarışta en az 10 sporcu ve %1.5)
    # oluşturan yaşlar çekirdek yaş aralığı olarak alınır.
    core = sorted(
        a for a, c in counts.items() if (c / n) >= 0.03 or (c >= 10 and (c / n) >= 0.015)
    )
    if not core:
        core = sorted(counts.keys())

    min_age = int(core[0])
    low = (meet_name or "").replace("\u0307", "").replace("İ", "i").replace("I", "ı").lower()
    name_open = bool(
        re.search(
            r"\d+\s*\+\s*ya[şs]|a[çc][ıi]k\s*ya[şs]|b[uü]y[uü]kler|\bopen\b|\bmaster",
            low,
        )
    )
    n_adult = sum(c for a, c in counts.items() if a >= 18)
    empirical_open = n_adult >= 3 and (max(counts.keys()) - min_age) >= 6
    max_age: Optional[int] = None if (name_open or empirical_open) else int(core[-1])

    is_restricted = (max_age is not None) or (min_age > 7)
    is_single = max_age is not None and min_age == max_age

    if is_single:
        label = f"{min_age} Yaş"
    elif max_age is not None:
        label = f"{min_age}–{max_age} Yaş"
    elif min_age > 7:
        label = f"{min_age}+ Yaş"
    else:
        label = "Tüm Yaşlar"

    if is_restricted:
        note = (
            f"Bu müsabakada yaş sınırı ({label}) vardır. Alt yaş grubu ve katılım özetleri "
            f"yalnızca bu yaş grubundaki aktif sporcular üzerinden hesaplanır."
        )
    else:
        note = "Bu müsabakada yaş kısıtı tespit edilmedi."

    return {
        "min_age": min_age,
        "max_age": max_age,
        "is_age_restricted": is_restricted,
        "is_single_age": is_single,
        "core_ages": core,
        "label": label,
        "note": note,
    }


def wilson_lower_bound(successes: int, trials: int, z: float = WILSON_Z_DEFAULT) -> float:
    """
    Binom oranı için Wilson alt güven sınırı (0.0 – 1.0, yuvarlamasız).
    Küçük örneklemdeki yapay %100'leri istatistiksel olarak cezalandırır.
    """
    if trials <= 0 or successes <= 0:
        return 0.0
    k = min(float(successes), float(trials))
    n = float(trials)
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = p + z2 / (2.0 * n)
    margin = z * math.sqrt((p * (1.0 - p) / n) + (z2 / (4.0 * n * n)))
    return max(0.0, min(1.0, (center - margin) / denom))


def empirical_bayes_shrinkage(
    club_mean: float,
    n: int,
    league_mean: float,
    k: float = EB_SHRINKAGE_K_DEFAULT,
) -> float:
    """
    Ortalama tipi metriklerde lig ortalamasına doğru Empirical-Bayes büzüştürme:
        theta_hat = (n / (n + k)) * club_mean + (k / (n + k)) * league_mean
    """
    if n <= 0:
        return float(league_mean)
    nf = float(n)
    kf = max(0.0, float(k))
    weight = nf / (nf + kf)
    return weight * float(club_mean) + (1.0 - weight) * float(league_mean)


def compute_inverse_gini(
    contributions: Sequence[float],
    min_athletes: int = 5,
) -> Optional[Tuple[float, float]]:
    """
    Sonlu örneklem düzeltmeli (n / (n - 1)) Gini ve Ters Gini (1 - Gini) hesabı.
    En az `min_athletes` (varsayılan 5) puanlayan sporcu gerektirir; sağlamazsa None döner.
    Yuvarlama yapmaz.
    """
    arr = np.asarray(
        [float(v) for v in contributions if v is not None and float(v) >= 0.0],
        dtype=np.float64,
    )
    n = int(arr.size)
    if n < max(2, int(min_athletes)):
        return None
    total = float(np.sum(arr))
    if total <= 0.0:
        return None

    sorted_vals = np.sort(arr)
    idx = np.arange(1, n + 1, dtype=np.float64)
    raw_gini = float(np.sum((2.0 * idx - n - 1.0) * sorted_vals) / (n * total))
    adj_gini = min(1.0, max(0.0, raw_gini * (n / (n - 1.0))))
    inverse_gini = max(0.0, min(1.0, 1.0 - adj_gini))
    return (adj_gini, inverse_gini)


def compute_normalized_shannon_entropy(
    counts: Sequence[int],
    alphabet_size: int,
) -> Optional[float]:
    """
    Startların stil/mesafe dağılımının normalize Shannon entropisi (0.0 – 1.0).
    H_norm = -sum(p_i * ln(p_i)) / ln(K), burada K müsabakadaki toplam benzersiz branş sayısıdır.
    """
    if alphabet_size < 2:
        return None
    arr = np.asarray([int(c) for c in counts if int(c) > 0], dtype=np.float64)
    total = float(np.sum(arr))
    if total <= 0.0:
        return None
    probs = arr / total
    entropy = float(-np.sum(probs * np.log(probs)))
    max_entropy = math.log(float(alphabet_size))
    if max_entropy <= 0.0:
        return None
    return max(0.0, min(1.0, entropy / max_entropy))


def filter_mad_outliers(
    times: Sequence[float],
    multiplier: float = 4.0,
) -> Tuple[List[int], List[int]]:
    """
    Sporcunun geçmiş derecelerinde medyanından ±4 MAD dışındaki aykırı/hatalı kayıtları işaretler.
    Dönüş: (kept_indices, excluded_indices)
    """
    n = len(times)
    if n < 3:
        return (list(range(n)), [])
    arr = np.asarray(times, dtype=np.float64)
    med = float(np.median(arr))
    abs_dev = np.abs(arr - med)
    mad = float(np.median(abs_dev))
    if mad <= 0.0:
        # Tüm medyan çevresi özdeşse yalnız fiziksel olarak imkânsız sapmaları (> %25) dışla
        # ASSUMPTION: MAD=0 olduğunda geçerli küçük gelişimlerin dışlanmaması için %25 güvenlik tabanı kullanılır.
        threshold = 0.25 * med
    else:
        threshold = multiplier * mad
    kept = [i for i in range(n) if abs_dev[i] <= threshold]
    excluded = [i for i in range(n) if abs_dev[i] > threshold]
    return (kept, excluded)


def build_methodology_footnote(
    league_name: str,
    *,
    eligible_for_ranking: bool = True,
    n_starts: int = 0,
    percentile: Optional[float] = None,
    computed_date: Optional[str] = None,
    min_valid_starts: int = MIN_VALID_STARTS,
    league_basis: Optional[str] = None,
) -> Dict[str, str]:
    """
    Sabit 2 satırlı metodoloji dipnotunu ve lig tanımı bilgisini üretir.
    Dönüş: {"line1": ..., "line2": ..., "league_basis": ..., "full_text": ...}
    """
    calc_dt = computed_date or date.today().isoformat()
    basis_txt = (league_basis or "").strip()
    if eligible_for_ranking:
        line1 = (
            f"TYF resmi sonuçları üzerinden {league_name} kategorisinde, "
            f"yaş/branş normalize TR-Rudolph ve min. {min_valid_starts} start filtresiyle hesaplanmıştır."
        )
        pct_str = f"%{percentile:.1f}" if percentile is not None else "yok"
        line2 = f"n={n_starts}, yüzdelik={pct_str}, hesap tarihi={calc_dt}."
    else:
        line1 = (
            f"TYF resmi sonuçları üzerinden {league_name} kategorisinde derlenmiştir; "
            f"min. {min_valid_starts} geçerli start eşiği sağlanmadığından sıralama üretilmemiştir."
        )
        line2 = f"n={n_starts}, hesap tarihi={calc_dt}."
    full_text = f"{line1}\n{line2} Lig tanımı: {basis_txt}."
    return {
        "line1": line1,
        "line2": line2,
        "league_basis": basis_txt,
        "full_text": full_text,
    }


def _compute_hazen_percentile(values: np.ndarray, target: float) -> float:
    if values.size == 0:
        return 0.0
    if _scipy_percentileofscore is not None:
        return float(_scipy_percentileofscore(values, target, kind="mean"))
    below = float(np.sum(values < target))
    equal = float(np.sum(values == target))
    return ((below + 0.5 * equal) / float(values.size)) * 100.0


def compute_scope_rankings(
    club_scores: Dict[int, Tuple[float, float, int]],
    *,
    min_group_size: int = MIN_RANK_GROUP_SIZE,
) -> Dict[int, Dict[str, Any]]:
    """
    {club_id: (primary_score, tie_breaker, sample_n)} sözlüğü için sıralama ve yüzdelik üretir.
    Kural: Grup büyüklüğü < `min_group_size` (5) ise `rank_available=False` ve gerekçesi döner.
    """
    n_total = len(club_scores)
    if n_total == 0:
        return {}

    if n_total < min_group_size:
        reason = (
            f"Kırılımda eşiği geçen kulüp sayısı {min_group_size}'in altında (n_kulup={n_total})."
        )
        return {
            cid: {
                "rank_available": False,
                "reason": reason,
                "rank": None,
                "total_clubs": n_total,
                "percentile": None,
            }
            for cid in club_scores
        }

    primary_arr = np.asarray([v[0] for v in club_scores.values()], dtype=np.float64)
    # Tam hassasiyetli sıralama (eşitlikte ikincil metrik, sonra daha büyük örneklem n kazanır)
    ordered = sorted(
        club_scores.items(),
        key=lambda item: (-item[1][0], -item[1][1], -item[1][2], item[0]),
    )

    out: Dict[int, Dict[str, Any]] = {}
    prev_key: Optional[Tuple[float, float]] = None
    current_rank = 0
    for idx, (cid, (primary_val, tie_val, _n_val)) in enumerate(ordered, start=1):
        comp_key = (primary_val, tie_val)
        if prev_key is None or comp_key != prev_key:
            current_rank = idx
            prev_key = comp_key

        pct = _compute_hazen_percentile(primary_arr, primary_val)
        out[cid] = {
            "rank_available": True,
            "reason": None,
            "rank": current_rank,
            "total_clubs": n_total,
            "percentile": pct,
        }
    return out


def _is_school_team(club_name: str) -> bool:
    if not club_name:
        return False
    name_lower = club_name.strip().replace("\u0307", "").replace("İ", "i").replace("I", "ı").lower()
    if name_lower in ("ferdi", "bireysel"):
        return False
    if re.search(
        r"(?:spor\s*kul[uü]b[uü]|(?:\b|[_\s])sk\b|(?:\b|[_\s])gsk\b|(?:\b|[_\s])skd\b|"
        r"y[uü]zme\s*kul[uü]b[uü]|ihtisas|derne[gğ]i|belediye\s*spor|belediyespor|"
        r"kolejliler|su\s*sporlar[ıi]|gen[çc]lik\s*ve\s*spor)",
        name_lower,
    ):
        return False
    if re.search(
        r"(?:[iı]lkokul|ortaokul|l[iı]se|imam\s*hatip|i\.?[oö]\.?okulu|a\.?i\.?h\.?l\.?|"
        r"i\.?h\.?[ol]\.?|kolej|okull?ar[ıi]|anaokul|bilfen|bilsen|bilsem|kamp[uü]s|bilimler\s*akademisi)",
        name_lower,
    ):
        return True
    return bool(
        re.search(r"(?:okulu|l[iı]ses[iı]|koleji|\bok|\bo\.?o\.?|\ba\.?l\.?|\bf\.?l\.?)$", name_lower)
    )


def _parse_iso_date(date_str: Optional[str]) -> Optional[date]:
    if not date_str:
        return None
    s = str(date_str).strip()
    if len(s) >= 10:
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def _safe_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and math.isnan(val):
        return ""
    return str(val).strip()


def _normalize_gender(raw_gender: Any) -> Optional[str]:
    g = _safe_str(raw_gender).upper()
    if g in ("M", "E", "ERKEK", "ERKEKLER", "MALE"):
        return "M"
    if g in ("F", "K", "KADIN", "KADİN", "KADINLAR", "KIZLAR", "BAYAN", "FEMALE", "W"):
        return "F"
    return None


def _detect_status(time_raw: Any, rank_raw: Any, time_check: Any) -> str:
    st = map_result_status(_safe_str(time_raw), _safe_str(rank_raw))
    if st != "OK":
        return st
    zk = _safe_str(time_check).upper()
    if any(tok in zk for tok in ("DQ", "DSQ", "DISK", "DİSK")):
        return "DQ"
    if "DNS" in zk:
        return "DNS"
    if "DNF" in zk:
        return "DNF"
    return "OK"


def _is_baraj_or_final_converted(
    baraj_raw: Any,
    heat_raw: Any,
    source_file: Any,
) -> bool:
    """
    Kategori E için baraj geçme veya finale kalma durumunu belirler.
    """
    b = _safe_str(baraj_raw).upper()
    if b and b not in ("-", "HAYIR", "GEÇMEDİ", "GECMEDI", "YOK", "0", "NONE", "NULL"):
        return True
    # ASSUMPTION: Şemada ayrı bir `is_final` kolonu olmadığından `seri` veya `dosya_adi`
    # içinde açıkça FINAL/FİNAL geçmesi final startı olarak kabul edilir.
    h = _safe_str(heat_raw).upper()
    sf = _safe_str(source_file).upper()
    if "FINAL" in h or "FİNAL" in h or "FINAL" in sf or "FİNAL" in sf:
        return True
    return False


def _format_swim_time(seconds: float) -> str:
    cs = int(round(seconds * 100))
    mins = cs // 6000
    secs = (cs % 6000) // 100
    rem = cs % 100
    if mins > 0:
        return f"{mins}:{secs:02d}.{rem:02d}"
    return f"{secs}.{rem:02d}"


def _parse_swim_time_sec(raw: Optional[str]) -> Optional[float]:
    """'1:35.47' veya '39.95' biçimindeki giriş derecesini saniyeye çevirir."""
    if not raw:
        return None
    s = str(raw).strip().replace(",", ".")
    if not s or s.upper() in ("NT", "NS", "DSQ", "DQ", "DNS", "DNF", "NAN", "NONE"):
        return None
    try:
        if ":" in s:
            parts = s.split(":")
            if len(parts) == 2:
                val = int(parts[0]) * 60.0 + float(parts[1])
                return val if val > 0.0 else None
            return None
        val = float(s)
        return val if val > 0.0 else None
    except ValueError:
        return None


def load_category_b_baseline_model(
    model_path: Optional[Union[str, Path]] = None,
) -> Optional[Dict[str, Any]]:
    """Önceden uydurulup önbelleğe kaydedilmiş Kategori B beklenen-Δ OLS modelini yükler."""
    path = Path(model_path) if model_path is not None else _DEFAULT_CAT_B_MODEL_PATH
    if not path.is_file():
        return None
    try:
        mtime = path.stat().st_mtime
        cache_key = str(path.resolve())
        cached = _CAT_B_MODEL_MEM_CACHE.get(cache_key)
        if cached is not None and cached[0] == mtime:
            return cached[1]
        with path.open("r", encoding="utf-8") as fh:
            model = json.load(fh)
        if not isinstance(model, dict) or "coefficients" not in model:
            return None
        _CAT_B_MODEL_MEM_CACHE[cache_key] = (mtime, model)
        return model
    except (OSError, ValueError, TypeError):
        return None


def predict_category_b_expected_delta(
    model: Dict[str, Any],
    *,
    b_mean: float,
    age: float,
    gender: Optional[str] = None,
) -> float:
    """Önbelleğe alınmış cinsiyete özel OLS katsayılarıyla sporcu-branş beklenen Δ değerini hesaplar."""
    by_gender = model.get("by_gender") or {}
    g_key = str(gender or "").strip().upper()
    if g_key in by_gender and isinstance(by_gender[g_key], dict):
        coeffs = by_gender[g_key].get("coefficients") or {}
    else:
        coeffs = model.get("coefficients") or {}
    return (
        float(coeffs.get("intercept", 0.0))
        + float(coeffs.get("b_mean", 0.0)) * float(b_mean)
        + float(coeffs.get("b_mean_sq", 0.0)) * (float(b_mean) ** 2)
        + float(coeffs.get("age", 0.0)) * float(age)
    )


def fit_category_b_baseline_model(
    *,
    db_path: Optional[str] = None,
    max_meets: int = 80,
    min_obs: int = 200,
    cache_path: Optional[Union[str, Path]] = None,
    use_unified_age_interp: bool = True,
) -> Dict[str, Any]:
    """
    Tüm uygun müsabakalardaki sporcu-branş gözlemleri üzerinden
        Δ_adj ~ 1 + b_mean + b_mean^2 + age + is_female + is_scm
    beklenen-Δ OLS modelini ayrı bir kalibrasyon adımı olarak uydurur ve JSON'a kaydeder.

    Veri sızıntısı notu: Modeli kulüp sıralamasının yapıldığı havuzla aynı tarihsel
    veri üzerinde uydurmak, yalnızca sporcunun başlangıç seviyesine (b_mean) ve yaşına
    bağlı ortalamaya-dönüş / tavan etkisini arındıran global kalibrasyon amaçlıdır;
    kulüp kimliği modelde yer almaz.
    """
    import sqlite3

    engine = ClubAchievementEngine(
        db_path=db_path,
        config=EngineConfig(
            b_use_unified_age_interp=use_unified_age_interp,
            b_use_baseline_adjustment=False,
        ),
    )

    def _collect_from_cursor(cur: Any) -> List[Dict[str, float]]:
        m = engine.adapter.m
        cur.execute(
            f"""
            SELECT e.{m.event_id}, COUNT(r.{m.result_id}) AS cnt
            FROM {m.events_table} e
            JOIN {m.results_table} r ON r.{m.result_event_fk} = e.{m.event_id}
            WHERE e.{m.event_start_date} IS NOT NULL
            GROUP BY e.{m.event_id}
            HAVING cnt >= 100
            ORDER BY e.{m.event_start_date} DESC
            LIMIT ?
            """,
            [int(max_meets)],
        )
        meet_ids = [int(row[0]) for row in cur.fetchall()]
        rows: List[Dict[str, float]] = []
        for mid in meet_ids:
            meet_info = engine.adapter.load_meet(cur, mid)
            raw_df = engine.adapter.load_meet_results_df(cur, mid)
            if raw_df.empty:
                continue
            meet_dt = pd.to_datetime(meet_info.start_date, errors="coerce")
            if pd.isna(meet_dt):
                continue
            meet_date = meet_dt.date()
            meet_year, meet_month = meet_date.year, meet_date.month
            meet_course = detect_course(meet_info.course or meet_info.name or "")
            if meet_course == "SCM":
                continue

            work_df = raw_df.copy()
            work_df["status"] = [
                _detect_status(t, r, zk)
                for t, r, zk in zip(work_df["time_raw"], work_df["rank_raw"], work_df["time_check"])
            ]
            work_df["stroke"] = [
                map_stroke(s if isinstance(s, str) else "") for s in work_df["stroke_raw"]
            ]
            work_df["time_sec_num"] = pd.to_numeric(work_df["time_sec"], errors="coerce")
            work_df["gender_norm"] = [
                _normalize_gender(g if isinstance(g, str) else "") for g in work_df["gender"]
            ]
            valid_df = work_df[
                (work_df["status"] == "OK")
                & work_df["time_sec_num"].notna()
                & (work_df["time_sec_num"] > 0.0)
                & (work_df["stroke"] != "other")
            ].copy()
            if valid_df.empty:
                continue

            tr_pts: List[Optional[float]] = []
            ages: List[Optional[int]] = []
            for by, comp_age, g_norm, st, dist, sec in zip(
                valid_df["birth_year"],
                valid_df["computed_age"],
                valid_df["gender_norm"],
                valid_df["stroke"],
                valid_df["distance"],
                valid_df["time_sec_num"],
            ):
                by_int = int(by) if (pd.notna(by) and int(by) > 1900) else None
                comp_int = int(comp_age) if (pd.notna(comp_age) and int(comp_age) > 0) else None
                age_val = (meet_year - by_int) if by_int is not None else comp_int
                ages.append(age_val)
                g_pass = g_norm if isinstance(g_norm, str) else None
                if use_unified_age_interp:
                    tr_p, _ = engine._score_with_age_interpolation(
                        gender=g_pass,
                        birth_year=by_int,
                        computed_age=comp_int,
                        stroke=st,
                        distance=int(dist),
                        time_sec=float(sec),
                        course=meet_course,
                        event_year=meet_year,
                        event_month=meet_month,
                        ref_year=meet_year,
                        ref_month=meet_month,
                    )
                else:
                    tr_raw, _ = engine._compute_race_scores(
                        gender=g_pass,
                        age=age_val,
                        stroke=st,
                        distance=int(dist),
                        time_sec=float(sec),
                        course=meet_course,
                        ref_year=meet_year,
                        ref_month=meet_month,
                    )
                    tr_p = float(tr_raw) if tr_raw is not None else None
                tr_pts.append(tr_p)

            valid_df["age"] = ages
            valid_df["tr_score"] = tr_pts
            valid_df = valid_df[valid_df["tr_score"].notna() & valid_df["age"].notna()].copy()
            if valid_df.empty:
                continue

            unique_aids = sorted({int(a) for a in valid_df["athlete_id"].dropna().unique()})
            ath_meta: Dict[int, Tuple[Optional[int], Optional[str]]] = {}
            for row in (
                valid_df[["athlete_id", "birth_year", "gender_norm"]]
                .drop_duplicates("athlete_id")
                .itertuples(index=False)
            ):
                by_val = int(row.birth_year) if pd.notna(row.birth_year) and int(row.birth_year) > 1900 else None
                g_val = row.gender_norm if isinstance(row.gender_norm, str) else None
                ath_meta[int(row.athlete_id)] = (by_val, g_val)

            hist_df = engine.adapter.load_athletes_history_df(cur, unique_aids, mid, meet_date)
            if hist_df.empty:
                continue
            hist_df["status"] = [
                _detect_status(t, r, zk)
                for t, r, zk in zip(hist_df["time_raw"], hist_df["rank_raw"], hist_df["time_check"])
            ]
            hist_df["stroke"] = [
                map_stroke(s if isinstance(s, str) else "") for s in hist_df["stroke_raw"]
            ]
            hist_df["time_sec_num"] = pd.to_numeric(hist_df["time_sec"], errors="coerce")
            hist_df["course"] = [
                detect_course(hc or en or st or "")
                for hc, en, st in zip(hist_df["event_course"], hist_df["event_name"], hist_df["source_type"])
            ]
            hist_df["event_dt"] = pd.to_datetime(hist_df["event_date"], errors="coerce")
            hist_valid = hist_df[
                (hist_df["status"] == "OK")
                & hist_df["time_sec_num"].notna()
                & (hist_df["time_sec_num"] > 0.0)
                & (hist_df["stroke"] != "other")
            ].copy()

            base_start = meet_date - timedelta(days=engine.cfg.b_baseline_days)
            base_map: Dict[Tuple[int, str, str, int], List[float]] = defaultdict(list)
            for hr in hist_valid.itertuples(index=False):
                if pd.isna(hr.event_dt):
                    continue
                ev_d = hr.event_dt.date()
                if not (base_start <= ev_d < meet_date):
                    continue
                aid = int(hr.athlete_id)
                by_val, g_norm = ath_meta.get(aid, (None, None))
                g_use = g_norm or _normalize_gender(hr.gender if isinstance(hr.gender, str) else "")
                comp_int = int(hr.computed_age) if pd.notna(hr.computed_age) else None
                if use_unified_age_interp:
                    tr_p, _ = engine._score_with_age_interpolation(
                        gender=g_use,
                        birth_year=by_val,
                        computed_age=comp_int,
                        stroke=hr.stroke,
                        distance=int(hr.distance),
                        time_sec=float(hr.time_sec_num),
                        course=hr.course,
                        event_year=ev_d.year,
                        event_month=ev_d.month,
                        ref_year=meet_year,
                        ref_month=meet_month,
                    )
                else:
                    ref_age = (ev_d.year - by_val) if (by_val is not None and by_val > 1900) else comp_int
                    tr_p, _ = engine._compute_age_interpolated_scores(
                        gender=g_use,
                        age=ref_age,
                        stroke=hr.stroke,
                        distance=int(hr.distance),
                        time_sec=float(hr.time_sec_num),
                        course=hr.course,
                        ref_year=meet_year,
                        ref_month=meet_month,
                        ev_month=ev_d.month,
                    )
                if tr_p is not None:
                    base_map[(aid, str(hr.course), str(hr.stroke), int(hr.distance))].append(float(tr_p))
            base_means = {k: float(np.mean(v)) for k, v in base_map.items() if v}

            meet_obs: List[Dict[str, float]] = []
            for vr in valid_df.itertuples(index=False):
                aid = int(vr.athlete_id)
                bm = base_means.get((aid, meet_course, str(vr.stroke), int(vr.distance)))
                if bm is None:
                    continue
                delta = float(vr.tr_score) - bm
                if vr.gender_norm not in ("M", "F"):
                    continue
                meet_obs.append({
                    "meet_id": float(mid),
                    "gender": str(vr.gender_norm),
                    "b_mean": bm,
                    "age": float(vr.age),
                    "delta": delta,
                })
            if meet_obs:
                med = float(np.median([o["delta"] for o in meet_obs]))
                for o in meet_obs:
                    o["delta_adj"] = o["delta"] - med
                rows.extend(meet_obs)
        return rows

    if db_path:
        with sqlite3.connect(db_path) as conn:
            obs_rows = _collect_from_cursor(conn.cursor())
    else:
        from django.db import connection
        with connection.cursor() as cur:
            obs_rows = _collect_from_cursor(cur)

    n_obs = len(obs_rows)
    n_meets = len({int(r["meet_id"]) for r in obs_rows})
    if n_obs < min_obs:
        logger.warning(
            "Kategori B bazal regresyon modeli için yetersiz gözlem (n=%d < %d); model kaydedilmedi.",
            n_obs,
            min_obs,
        )
        return {"fitted": False, "n_obs": n_obs, "n_meets": n_meets, "min_obs": min_obs}

    def _fit_subset(sub_rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        n_sub = len(sub_rows)
        if n_sub < min_obs:
            return None
        b_arr = np.array([r["b_mean"] for r in sub_rows], dtype=np.float64)
        age_arr = np.array([r["age"] for r in sub_rows], dtype=np.float64)
        y_arr = np.array([r["delta_adj"] for r in sub_rows], dtype=np.float64)

        X = np.column_stack([np.ones(n_sub), b_arr, b_arr ** 2, age_arr])
        beta, _, _, _ = np.linalg.lstsq(X, y_arr, rcond=None)
        yhat = X @ beta
        res = y_arr - yhat
        ss_res = float(np.sum(res ** 2))
        ss_tot = float(np.sum((y_arr - np.mean(y_arr)) ** 2))
        r2_sub = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
        return {
            "n_obs": n_sub,
            "r2": r2_sub,
            "coefficients": {
                "intercept": float(beta[0]),
                "b_mean": float(beta[1]),
                "b_mean_sq": float(beta[2]),
                "age": float(beta[3]),
            },
        }

    by_gender: Dict[str, Dict[str, Any]] = {}
    for g_key in ("M", "F"):
        g_rows = [r for r in obs_rows if r.get("gender") == g_key]
        g_fit = _fit_subset(g_rows)
        if g_fit is not None:
            by_gender[g_key] = g_fit
        else:
            logger.warning(
                "Kategori B %s regresyon alt kümesi yetersiz (n=%d < %d).",
                g_key,
                len(g_rows),
                min_obs,
            )

    all_fit = _fit_subset(obs_rows)
    if all_fit is None:
        return {"fitted": False, "n_obs": n_obs, "n_meets": n_meets, "min_obs": min_obs}

    model = {
        "fitted": True,
        "formula": "delta_adj ~ 1 + b_mean + b_mean^2 + age (ayri M/F)",
        "feature_names": ["intercept", "b_mean", "b_mean_sq", "age"],
        "coefficients": all_fit["coefficients"],
        "by_gender": by_gender,
        "r2": all_fit["r2"],
        "n_obs": n_obs,
        "n_meets": n_meets,
        "fitted_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "use_unified_age_interp": bool(use_unified_age_interp),
    }

    out_path = Path(cache_path) if cache_path is not None else _DEFAULT_CAT_B_MODEL_PATH
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        json.dump(model, fh, ensure_ascii=False, indent=2)
    _CAT_B_MODEL_MEM_CACHE.pop(str(out_path.resolve()), None)
    return model


def _level_curve_features(log_ratio: np.ndarray) -> np.ndarray:
    """Elit kuyrukta ekstra bükülme sağlayan 3 terimli seviye bazlı özellik matrisi."""
    lr_c = np.clip(log_ratio, -0.40, 0.40)
    return np.column_stack([lr_c, lr_c ** 2, np.minimum(0.0, lr_c) ** 2])


def _fit_robust_level_curve(lr: np.ndarray, y: np.ndarray) -> Tuple[float, np.ndarray]:
    """`seasonal_rel ~ 1 + lr + lr^2 + min(0, lr)^2` eğrisini dayanıklı biçimde uydurur."""
    X = _level_curve_features(lr)
    if _HuberRegressor is not None and len(lr) >= 15:
        try:
            reg = _HuberRegressor(alpha=2.0, max_iter=300).fit(X, y)
            return float(reg.intercept_), reg.coef_.copy()
        except Exception:
            pass
    # Yedek: L2 düzenlileştirilmiş en küçük kareler
    X_aug = np.column_stack([np.ones(len(X)), X])
    reg_mat = np.diag([0.0, 2.0, 2.0, 2.0])
    beta = np.linalg.solve(X_aug.T @ X_aug + reg_mat, X_aug.T @ y)
    return float(beta[0]), beta[1:].copy()


def _predict_level_seasonal_rel(
    ref_sec: float,
    group_level_model: Optional[Tuple[float, Optional[np.ndarray], float]],
    global_level_model: Optional[Tuple[float, np.ndarray]],
    fallback_rel: float,
) -> float:
    """Sporcunun kendi seviyesine göre 180 günlük beklenen oransal değişimi hesaplar."""
    if ref_sec <= 0.0:
        return float(np.clip(fallback_rel, -0.08, 0.02))
    if group_level_model is not None and global_level_model is not None:
        gi, gc, med_p = group_level_model
        if med_p > 0.0:
            fx = _level_curve_features(np.array([math.log(ref_sec / med_p)], dtype=float))[0]
            coef = gc if gc is not None else global_level_model[1]
            return float(np.clip(gi + float(fx @ coef), -0.08, 0.02))
    if global_level_model is not None:
        return float(np.clip(global_level_model[0], -0.08, 0.02))
    return float(np.clip(fallback_rel, -0.08, 0.02))


def _augment_prior_with_entry(
    prior_points: Sequence[Tuple[date, float]],
    entry_sec: Optional[float],
    actual_sec: Optional[float],
    meet_date: Optional[date],
    recency_days: Optional[int] = None,
) -> Tuple[List[Tuple[date, float]], bool]:
    """DB geçmişinde olmayan geçerli giriş derecesini tekrarsız yapay gözlem olarak ekler."""
    pts = list(prior_points)
    if entry_sec is None or entry_sec <= 0.0:
        return pts, False
    if pts:
        # Giriş derecesini yalnızca taze (veya recency_days verilmemişse tüm) geçmişle kıyasla;
        # çok eski/hatalı PB'ler geçerli güncel giriş derecesini reddetmemelidir.
        if meet_date is not None and recency_days is not None:
            ref_pts = [p for p in pts if (meet_date - p[0]).days <= recency_days]
        else:
            ref_pts = pts
        if ref_pts:
            vals = [p[1] for p in ref_pts]
            if entry_sec < 0.70 * min(vals) or entry_sec > 1.40 * max(vals):
                return pts, False
        if any(abs(s - entry_sec) <= 0.15 for _, s in pts):
            return pts, False
    elif actual_sec is not None and entry_sec < 0.5 * actual_sec:
        return pts, False

    ref_meet = meet_date or date.today()
    last_dt = max(d for d, _ in pts) if pts else (ref_meet - timedelta(days=45))
    syn_dt = max(last_dt, ref_meet - timedelta(days=45))
    if syn_dt >= ref_meet:
        syn_dt = ref_meet - timedelta(days=14)
    pts.append((syn_dt, float(entry_sec)))
    return pts, True


class ClubAchievementEngine:
    """
    TYF müsabaka sonuçları için Adil Kulüp Başarı Kartı Motoru.
    Tüm DB/model erişimini `SwimmingSchemaAdapter` üzerinden yapar.
    """

    def __init__(
        self,
        *,
        adapter: Optional[SwimmingSchemaAdapter] = None,
        db_connection: Any = None,
        db_path: Optional[str] = None,
        field_mapping: Optional[SchemaFieldMapping] = None,
        config: Optional[EngineConfig] = None,
        computed_date: Optional[str] = None,
        **config_overrides: Any,
    ) -> None:
        self.adapter = adapter or SwimmingSchemaAdapter(
            db_connection=db_connection,
            db_path=db_path,
            mapping=field_mapping,
        )
        self.cfg = config or EngineConfig.from_django_settings(**config_overrides)
        self.computed_date = computed_date or date.today().isoformat()

    @staticmethod
    def _compute_race_scores(
        *,
        gender: Optional[str],
        age: Optional[int],
        stroke: str,
        distance: Optional[int],
        time_sec: Optional[float],
        course: str,
        ref_year: Optional[int],
        ref_month: Optional[int],
    ) -> Tuple[Optional[int], Optional[int]]:
        if not distance or not time_sec or time_sec <= 0 or age is None:
            return (None, None)
        time_cs = seconds_to_cs(time_sec)
        if not time_cs or time_cs <= 0:
            return (None, None)
        tr_detail = compute_tr_points_detail(
            gender=gender,
            age=age,
            stroke=stroke,
            distance=int(distance),
            time_cs=time_cs,
            month=ref_month,
            course=course,
            year=ref_year,
        )
        tr_pts = tr_detail.get("points")
        dsv_pts = compute_rudolph_points(
            gender=gender,
            age=age,
            stroke=stroke,
            distance=int(distance),
            time_cs=time_cs,
            month=ref_month,
        )
        return (tr_pts, dsv_pts)

    @classmethod
    def _score_with_age_interpolation(
        cls,
        *,
        gender: Optional[str],
        birth_year: Optional[int],
        computed_age: Optional[int],
        stroke: str,
        distance: Optional[int],
        time_sec: Optional[float],
        course: str,
        event_year: Optional[int],
        event_month: Optional[int],
        ref_year: Optional[int],
        ref_month: Optional[int],
    ) -> Tuple[Optional[float], Optional[float]]:
        """
        Müsabaka startları ve bazal yarışlar için ortak aylık yaş enterpolasyonlu puanlama.
        Referans tablosu ref_month kalibrasyonuna göre göreli yaş:
            t = (event_year - birth_year) + (event_month - ref_month) / 12.0
        """
        if birth_year is not None and birth_year > 1900 and event_year is not None:
            sport_age = int(event_year) - int(birth_year)
            if (
                event_month is not None
                and ref_month is not None
                and 1 <= int(event_month) <= 12
                and 1 <= int(ref_month) <= 12
            ):
                expected_age = float(sport_age) + float(int(event_month) - int(ref_month)) / 12.0
            else:
                expected_age = float(sport_age)
        elif computed_age is not None and int(computed_age) > 0:
            expected_age = float(computed_age)
        else:
            return (None, None)

        age_low = int(math.floor(expected_age))
        frac = expected_age - float(age_low)

        tr_low, dsv_low = cls._compute_race_scores(
            gender=gender,
            age=age_low,
            stroke=stroke,
            distance=distance,
            time_sec=time_sec,
            course=course,
            ref_year=ref_year,
            ref_month=ref_month,
        )
        if frac <= 1e-6:
            return (
                float(tr_low) if tr_low is not None else None,
                float(dsv_low) if dsv_low is not None else None,
            )

        tr_high, dsv_high = cls._compute_race_scores(
            gender=gender,
            age=age_low + 1,
            stroke=stroke,
            distance=distance,
            time_sec=time_sec,
            course=course,
            ref_year=ref_year,
            ref_month=ref_month,
        )

        def _interp(low_v: Optional[int], high_v: Optional[int]) -> Optional[float]:
            if low_v is not None and high_v is not None:
                return (1.0 - frac) * float(low_v) + frac * float(high_v)
            if low_v is not None:
                return float(low_v)
            if high_v is not None:
                return float(high_v)
            return None

        return (_interp(tr_low, tr_high), _interp(dsv_low, dsv_high))

    @classmethod
    def _compute_age_interpolated_scores(
        cls,
        *,
        gender: Optional[str],
        age: Optional[int],
        stroke: str,
        distance: Optional[int],
        time_sec: Optional[float],
        course: str,
        ref_year: Optional[int],
        ref_month: Optional[int],
        ev_month: Optional[int],
    ) -> Tuple[Optional[float], Optional[float]]:
        """
        Eski yarışın yapıldığı aya göre (age-1 ile age arası ev_month/12 oranında)
        aylık yaş enterpolasyonu yaparak yıl içi yaş kaymasını önler.
        """
        tr_curr, dsv_curr = cls._compute_race_scores(
            gender=gender,
            age=age,
            stroke=stroke,
            distance=distance,
            time_sec=time_sec,
            course=course,
            ref_year=ref_year,
            ref_month=ref_month,
        )
        if ev_month is None or not (1 <= int(ev_month) < 12) or age is None or int(age) <= 8:
            return (
                float(tr_curr) if tr_curr is not None else None,
                float(dsv_curr) if dsv_curr is not None else None,
            )

        tr_prev, dsv_prev = cls._compute_race_scores(
            gender=gender,
            age=int(age) - 1,
            stroke=stroke,
            distance=distance,
            time_sec=time_sec,
            course=course,
            ref_year=ref_year,
            ref_month=ref_month,
        )
        w = float(ev_month) / 12.0

        def _interp(prev_v: Optional[int], curr_v: Optional[int]) -> Optional[float]:
            if prev_v is not None and curr_v is not None:
                return (1.0 - w) * float(prev_v) + w * float(curr_v)
            if curr_v is not None:
                return float(curr_v)
            if prev_v is not None:
                return float(prev_v)
            return None

        return (_interp(tr_prev, tr_curr), _interp(dsv_prev, dsv_curr))

    @staticmethod
    def _age_bucket(age: Optional[int]) -> int:
        if age is None:
            return 0
        if age <= 10:
            return 10
        if age <= 12:
            return 12
        if age <= 14:
            return 14
        if age <= 16:
            return 16
        return 18

    def _estimate_age_event_seasonal_stats(
        self,
        hist_valid: pd.DataFrame,
        athlete_meta: Dict[int, Tuple[Optional[int], Optional[str]]],
    ) -> Tuple[
        Dict[Tuple[str, str, int, str, int], Tuple[float, float]],
        float,
        float,
    ]:
        """
        Yaş-branş-havuz grubu içi sezonluk ortalama zaman farkını (sn/sezon, 180g)
        ve grup içi zaman standart sapmasını (sigma_group, saniye cinsinden) vektörize hesaplar.
        """
        default_seasonal_delta = -0.35  # Sezonluk ~0.35 sn hızlanma öncülü
        default_rel_sigma = 0.03        # Sürenin %3'ü yedek oynaklık

        if hist_valid.empty:
            return ({}, default_seasonal_delta, default_rel_sigma)

        work = hist_valid[
            ["athlete_id", "course", "stroke", "distance", "time_sec_num", "event_dt"]
        ].dropna(subset=["event_dt", "time_sec_num"])
        if work.empty:
            return ({}, default_seasonal_delta, default_rel_sigma)

        work = work.sort_values(["athlete_id", "course", "stroke", "distance", "event_dt"])

        prev_aid = work["athlete_id"].shift(1)
        prev_crs = work["course"].shift(1)
        prev_st = work["stroke"].shift(1)
        prev_dist = work["distance"].shift(1)
        prev_dt = work["event_dt"].shift(1)
        prev_sec = work["time_sec_num"].shift(1)

        same = (
            (work["athlete_id"] == prev_aid)
            & (work["course"] == prev_crs)
            & (work["stroke"] == prev_st)
            & (work["distance"] == prev_dist)
        )
        pairs = work[same].copy()
        if pairs.empty:
            return ({}, default_seasonal_delta, default_rel_sigma)

        pairs["prev_dt"] = prev_dt[same]
        pairs["prev_sec"] = prev_sec[same]
        pairs["dt_days"] = (pairs["event_dt"] - pairs["prev_dt"]).dt.days
        pairs = pairs[(pairs["dt_days"] >= 21) & (pairs["dt_days"] <= 365)].copy()
        if pairs.empty:
            return ({}, default_seasonal_delta, default_rel_sigma)

        pairs["sec_diff"] = pairs["time_sec_num"].astype(float) - pairs["prev_sec"].astype(float)
        pairs["rel_diff"] = pairs["sec_diff"] / pairs["prev_sec"].astype(float)
        # Hatalı veri kaymalarını (%25'ten fazla tek seferde fark) dışla
        pairs = pairs[pairs["rel_diff"].abs() <= 0.25].copy()
        if pairs.empty:
            return ({}, default_seasonal_delta, default_rel_sigma)

        # Sezon = 180 gün ölçeğine normalize fark
        pairs["seasonal_diff"] = pairs["sec_diff"] * (180.0 / pairs["dt_days"].astype(float))
        pairs["seasonal_rel"] = pairs["rel_diff"] * (180.0 / pairs["dt_days"].astype(float))

        genders: List[str] = []
        buckets: List[int] = []
        for aid, dt_ts in zip(pairs["athlete_id"].tolist(), pairs["event_dt"].tolist()):
            by, g = athlete_meta.get(int(aid), (None, None))
            genders.append(g or "U")
            age = (int(dt_ts.year) - int(by)) if (by and by > 1900 and pd.notna(dt_ts)) else None
            buckets.append(self._age_bucket(age))
        pairs["gender"] = genders
        pairs["age_bucket"] = buckets

        global_seasonal_rel = float(
            np.clip(
                np.mean(pairs["rel_diff"].to_numpy() * (180.0 / pairs["dt_days"].to_numpy())),
                -0.08,
                0.02,
            )
        )
        rel_diffs_arr = pairs["rel_diff"].to_numpy()
        global_rel_sigma = (
            float(np.clip(np.std(rel_diffs_arr, ddof=1), 0.015, 0.08))
            if rel_diffs_arr.size >= 2
            else default_rel_sigma
        )

        group_stats: Dict[Tuple[str, str, int, str, int], Tuple[float, float]] = {}
        group_level_models: Dict[
            Tuple[str, str, int, str, int], Tuple[float, Optional[np.ndarray], float]
        ] = {}
        all_lr: List[np.ndarray] = []
        all_y: List[np.ndarray] = []
        lr_by_gender: Dict[str, List[np.ndarray]] = defaultdict(list)
        y_by_gender: Dict[str, List[np.ndarray]] = defaultdict(list)
        for key, grp in pairs.groupby(["course", "gender", "age_bucket", "stroke", "distance"]):
            if len(grp) < 10:
                continue
            mean_seasonal_sec = float(np.mean(grp["seasonal_diff"].to_numpy()))
            sig_sec = float(np.std(grp["sec_diff"].to_numpy(), ddof=1))
            if sig_sec > 0.0:
                c_k, g_k, a_k, st_k, d_k = key
                gk_tuple = (str(c_k), str(g_k), int(a_k), str(st_k), int(d_k))
                group_stats[gk_tuple] = (mean_seasonal_sec, sig_sec)

                prev_arr = grp["prev_sec"].to_numpy(dtype=float)
                med_prev = float(np.median(prev_arr))
                if med_prev > 0.0:
                    lr_arr = np.log(prev_arr / med_prev)
                    y_arr = np.clip(grp["seasonal_rel"].to_numpy(dtype=float), -0.15, 0.15)
                    all_lr.append(lr_arr)
                    all_y.append(y_arr)
                    if str(g_k) in ("F", "M"):
                        lr_by_gender[str(g_k)].append(lr_arr)
                        y_by_gender[str(g_k)].append(y_arr)
                    if len(grp) >= 40 and float(np.std(lr_arr)) > 0.03:
                        g_int, g_coef = _fit_robust_level_curve(lr_arr, y_arr)
                        group_level_models[gk_tuple] = (g_int, g_coef, med_prev)
                    else:
                        group_level_models[gk_tuple] = (float(np.median(y_arr)), None, med_prev)

        global_level_model: Optional[Tuple[float, np.ndarray]] = None
        if all_lr:
            global_level_model = _fit_robust_level_curve(
                np.concatenate(all_lr), np.concatenate(all_y)
            )
        gender_level_models: Dict[str, Tuple[float, np.ndarray]] = {}
        gender_seasonal_rel: Dict[str, float] = {}
        gender_rel_sigma: Dict[str, float] = {}
        for g_lbl in ("F", "M"):
            if lr_by_gender.get(g_lbl):
                lr_g = np.concatenate(lr_by_gender[g_lbl])
                y_g = np.concatenate(y_by_gender[g_lbl])
                if len(lr_g) >= 20:
                    gender_level_models[g_lbl] = _fit_robust_level_curve(lr_g, y_g)
            g_pairs = pairs[pairs["gender"] == g_lbl]
            if len(g_pairs) >= 10:
                gender_seasonal_rel[g_lbl] = float(
                    np.clip(
                        np.mean(g_pairs["rel_diff"].to_numpy() * (180.0 / g_pairs["dt_days"].to_numpy())),
                        -0.08,
                        0.02,
                    )
                )
                g_rel_arr = g_pairs["rel_diff"].to_numpy()
                if g_rel_arr.size >= 2:
                    gender_rel_sigma[g_lbl] = float(np.clip(np.std(g_rel_arr, ddof=1), 0.015, 0.08))

        self._last_group_level_models = group_level_models
        self._last_global_level_model = global_level_model
        self._last_gender_level_models = gender_level_models
        self._last_gender_seasonal_rel = gender_seasonal_rel
        self._last_gender_rel_sigma = gender_rel_sigma

        return (group_stats, global_seasonal_rel, global_rel_sigma)

    def _evaluate_surprise_start(
        self,
        *,
        prior_points: Sequence[Tuple[date, float]],
        meet_date: Optional[date],
        actual_sec: float,
        group_stat: Optional[Tuple[float, float]],
        global_seasonal_rel: float,
        global_rel_sigma: float,
        group_level_model: Optional[Tuple[float, Optional[np.ndarray], float]] = None,
        global_level_model: Optional[Tuple[float, np.ndarray]] = None,
    ) -> Tuple[Optional[Tuple[float, float, float, str]], int]:
        """
        Kategori C değerlendirmesi:
        1) Sporcunun geçmiş kayıtlarında medyan ± 4 MAD aykırı/hatalı süre filtresi.
        2) Temizlenmiş kayıtlardan en az `min_z_prior_races` (3) varsa son `z_lookback_races` (5)
           yarış ortalaması + yaş-branş sezonluk trendi = beklenen süre.
        3) Z = (beklenen - gerçek) / sigma (`sigma_source`: "athlete" | "age_event_group" | "global_event_fallback").
        Dönüş: ((expected_sec, sigma, z_score, sigma_source) | None, excluded_outlier_count)
        """
        if not prior_points or actual_sec <= 0.0:
            return (None, 0)

        ordered = sorted(prior_points, key=lambda x: x[0])
        times = [p[1] for p in ordered]
        kept_idx, excluded_idx = filter_mad_outliers(
            times, multiplier=self.cfg.mad_outlier_multiplier
        )
        excluded_count = len(excluded_idx)
        clean_pts = [ordered[i] for i in kept_idx]

        if len(clean_pts) < self.cfg.min_z_prior_races:
            return (None, excluded_count)

        # Son 5 temiz yarış (müsabaka tarihine yakınlığa göre 120g zaman ağırlıklı ortalama)
        recent = clean_pts[-self.cfg.z_lookback_races :]
        recent_times = np.asarray([p[1] for p in recent], dtype=np.float64)
        if meet_date is not None:
            days_arr = np.asarray([max(0, (meet_date - p[0]).days) for p in recent], dtype=np.float64)
            w_rec = np.exp(-days_arr / 120.0)
            w_sum = float(np.sum(w_rec))
            w_rec = (w_rec / w_sum) if w_sum > 0.0 else np.full(len(recent_times), 1.0 / len(recent_times))
            mean_recent = float(np.sum(w_rec * recent_times))
            mean_days = float(np.sum(w_rec * days_arr))
            season_frac = max(0.0, min(2.0, mean_days / 180.0))
        else:
            mean_recent = float(np.mean(recent_times))
            season_frac = 0.5

        if group_level_model is not None or global_level_model is not None:
            rel_rate = _predict_level_seasonal_rel(
                mean_recent,
                group_level_model,
                global_level_model,
                global_seasonal_rel,
            )
            seasonal_delta_sec = mean_recent * rel_rate
            group_sigma = group_stat[1] if group_stat is not None else (mean_recent * global_rel_sigma)
        elif group_stat is not None:
            seasonal_delta_sec, group_sigma = group_stat
        else:
            seasonal_delta_sec = mean_recent * global_seasonal_rel
            group_sigma = mean_recent * global_rel_sigma

        # Beklenen süreyi aşırı uçlara savurmamak için trend düzeltmesini ±%10 ile sınırla
        trend_adj = float(
            np.clip(seasonal_delta_sec * season_frac, -0.10 * mean_recent, 0.05 * mean_recent)
        )
        expected_sec = mean_recent + trend_adj

        # Sporcunun kendi sigma'sı yeterliyse onu kullan; yetersiz/sıfırsa yaş-branş grubu sigma'sına düş
        athlete_sigma = float(np.std(recent_times, ddof=1)) if recent_times.size >= 3 else 0.0
        min_plausible_sigma = max(0.05, 0.005 * expected_sec)
        if athlete_sigma >= min_plausible_sigma:
            sigma = athlete_sigma
            sigma_source = "athlete"
        elif group_stat is not None and group_sigma >= min_plausible_sigma:
            sigma = group_sigma
            sigma_source = "age_event_group"
        else:
            sigma = max(min_plausible_sigma, mean_recent * global_rel_sigma)
            sigma_source = "global_event_fallback"

        z_score = (expected_sec - actual_sec) / sigma
        return ((expected_sec, sigma, z_score, sigma_source), excluded_count)

    # ------------------------------------------------------------------
    # Ana Analiz Akışı
    # ------------------------------------------------------------------
    def analyze_meet(self, meet_id: int) -> Dict[str, Any]:
        """Verilen `meet_id` için tüm kulüplerin A–I kategorilerini, kırılımlarını ve kartlarını hesaplar."""
        cur, should_close = self.adapter.open_cursor()
        try:
            schema_caps = self.adapter.get_schema_capabilities(cur)
            meet_info = self.adapter.load_meet(cur, meet_id)
            meet_date = _parse_iso_date(meet_info.start_date)
            meet_year = meet_date.year if meet_date else None
            meet_month = meet_date.month if meet_date else None
            meet_course = meet_info.course

            df = self.adapter.load_meet_results_df(cur, meet_id)
            if df.empty:
                return self._build_empty_report(meet_info, schema_caps)

            # 1. Vektörize temizlik ve durum sınıflandırması
            df["status"] = [
                _detect_status(t, r, zk)
                for t, r, zk in zip(df["time_raw"], df["rank_raw"], df["time_check"])
            ]
            df["stroke"] = [map_stroke(st) for st in df["stroke_raw"]]
            df["gender_norm"] = [_normalize_gender(g) for g in df["gender"]]
            df["time_sec_num"] = pd.to_numeric(df["time_sec"], errors="coerce")
            df["is_valid_start"] = (
                (df["status"] == "OK")
                & df["time_sec_num"].notna()
                & (df["time_sec_num"] > 0.0)
                & df["distance"].notna()
                & (df["stroke"] != "other")
            )
            df["is_started"] = df["status"].isin(["OK", "DQ", "DNF"])
            df["is_converted"] = [
                _is_baraj_or_final_converted(b, h, sf)
                for b, h, sf in zip(df["baraj_raw"], df["heat_raw"], df["source_file"])
            ]

            club_rows = df[df["club_id"].notna()].copy()
            if club_rows.empty:
                return self._build_empty_report(meet_info, schema_caps)

            club_rows["is_ferdi"] = [is_ferdi_club(str(n or "")) for n in club_rows["club_name"]]
            club_rows["is_school"] = [
                (int(o or 0) == 1) or _is_school_team(str(n or ""))
                for o, n in zip(club_rows["is_school_flag"], club_rows["club_name"])
            ]

            non_ferdi = club_rows[~club_rows["is_ferdi"]].copy()
            if non_ferdi.empty:
                return self._build_empty_report(meet_info, schema_caps)

            non_school_ratio = float((~non_ferdi["is_school"]).mean())
            include_schools_effective = self.cfg.include_schools or (non_school_ratio < 0.25)
            work_df = (
                non_ferdi.copy()
                if include_schools_effective
                else non_ferdi[~non_ferdi["is_school"]].copy()
            )
            if work_df.empty:
                return self._build_empty_report(meet_info, schema_caps)

            # 2. Yaş ve TR-Rudolph puanlaması
            ages: List[Optional[int]] = []
            tr_pts: List[Optional[float]] = []
            dsv_pts: List[Optional[float]] = []
            for by, comp_age, g_norm, st, dist, sec, is_val in zip(
                work_df["birth_year"],
                work_df["computed_age"],
                work_df["gender_norm"],
                work_df["stroke"],
                work_df["distance"],
                work_df["time_sec_num"],
                work_df["is_valid_start"],
            ):
                by_int = int(by) if (pd.notna(by) and int(by) > 1900) else None
                comp_int = int(comp_age) if (pd.notna(comp_age) and int(comp_age) > 0) else None
                age_val: Optional[int] = None
                if by_int is not None and meet_year is not None:
                    age_val = meet_year - by_int
                elif comp_int is not None:
                    age_val = comp_int
                ages.append(age_val)

                if is_val and age_val is not None:
                    if self.cfg.b_use_unified_age_interp:
                        tr_p, dsv_p = self._score_with_age_interpolation(
                            gender=g_norm,
                            birth_year=by_int,
                            computed_age=comp_int,
                            stroke=st,
                            distance=int(dist),
                            time_sec=float(sec),
                            course=meet_course,
                            event_year=meet_year,
                            event_month=meet_month,
                            ref_year=meet_year,
                            ref_month=meet_month,
                        )
                    else:
                        tr_raw, dsv_raw = self._compute_race_scores(
                            gender=g_norm,
                            age=age_val,
                            stroke=st,
                            distance=int(dist),
                            time_sec=float(sec),
                            course=meet_course,
                            ref_year=meet_year,
                            ref_month=meet_month,
                        )
                        tr_p = float(tr_raw) if tr_raw is not None else None
                        dsv_p = float(dsv_raw) if dsv_raw is not None else None
                else:
                    tr_p, dsv_p = (None, None)
                tr_pts.append(tr_p)
                dsv_pts.append(dsv_p)

            work_df["age"] = ages
            work_df["tr_points"] = tr_pts
            work_df["dsv_rudolph"] = dsv_pts

            valid_mask = work_df["is_valid_start"]
            n_valid_total = int(valid_mask.sum())
            tr_cov = float(work_df.loc[valid_mask, "tr_points"].notna().sum()) / max(1, n_valid_total)
            use_dsv_fallback = tr_cov < 0.20 and (
                int(work_df.loc[valid_mask, "dsv_rudolph"].notna().sum()) > 0
            )
            score_system_label = (
                "DSV-Rudolph (0-20)" if use_dsv_fallback else "TR-Rudolph (0-100)"
            )
            rudolph_scale_max = 20.0 if use_dsv_fallback else 100.0
            work_df["rudolph_score"] = (
                work_df["dsv_rudolph"] if use_dsv_fallback else work_df["tr_points"]
            )

            # 2b. Müsabakanın yaş sınırını fiili sporcu yaş dağılımından ve adından çıkar
            distinct_ath_ages = [
                int(a)
                for a in work_df.drop_duplicates("athlete_id")["age"].dropna().tolist()
            ]
            age_scope = detect_meet_age_scope(meet_info.name, distinct_ath_ages)

            # 3. Tekil lig tanımı (180g tüm aktif lisanslı sporcu), yaş-uygun aktif kadro (Kategori F),
            #    il bilgisi ve aynı yaş grubundaki önceki müsabaka (Kategori I)
            unique_club_ids = sorted({int(c) for c in work_df["club_id"].dropna().unique()})
            active_180d_map = self.adapter.load_club_active_athletes_180d(
                cur, unique_club_ids, meet_date, window_days=self.cfg.baseline_days
            )
            eligible_active_180d_sets = self.adapter.load_club_eligible_active_athletes_180d(
                cur,
                unique_club_ids,
                meet_date,
                window_days=self.cfg.baseline_days,
                min_age=age_scope["min_age"],
                max_age=age_scope["max_age"],
            )
            club_province_map = self.adapter.load_club_provinces(
                cur, work_df, fallback_city=meet_info.city
            )

            # 4. Sporcuların geçmiş sonuçları (tek toplu sorgu)
            unique_athlete_ids = sorted({int(a) for a in work_df["athlete_id"].dropna().unique()})
            athlete_meta: Dict[int, Tuple[Optional[int], Optional[str]]] = {}
            for row in (
                work_df[["athlete_id", "birth_year", "gender_norm"]]
                .drop_duplicates("athlete_id")
                .itertuples(index=False)
            ):
                by_val = (
                    int(row.birth_year)
                    if pd.notna(row.birth_year) and int(row.birth_year) > 1900
                    else None
                )
                athlete_meta[int(row.athlete_id)] = (by_val, row.gender_norm)

            hist_df = self.adapter.load_athletes_history_df(
                cur, unique_athlete_ids, meet_id, meet_date
            )
        finally:
            if should_close:
                cur.connection.close()

        # 5. Geçmiş veriden PB haritası, 180g bazal TR-Rudolph, Z-skoru geçmiş noktaları
        prior_pb_map: Dict[Tuple[int, str, str, int], float] = {}
        prior_history_series: Dict[Tuple[int, str, str, int], List[Tuple[date, float]]] = defaultdict(
            list
        )
        baseline_scores_by_event: Dict[Tuple[int, str, str, int], List[float]] = defaultdict(list)
        athletes_with_any_prior_race: Set[int] = set()

        baseline_start = (
            (meet_date - timedelta(days=self.cfg.b_baseline_days)) if meet_date is not None else None
        )

        hist_valid = pd.DataFrame()
        if not hist_df.empty:
            hist_df["status"] = [
                _detect_status(t, r, zk)
                for t, r, zk in zip(hist_df["time_raw"], hist_df["rank_raw"], hist_df["time_check"])
            ]
            hist_df["stroke"] = [map_stroke(st) for st in hist_df["stroke_raw"]]
            hist_df["time_sec_num"] = pd.to_numeric(hist_df["time_sec"], errors="coerce")
            hist_df["course"] = [
                detect_course(hc or en or st or "")
                for hc, en, st in zip(
                    hist_df["event_course"], hist_df["event_name"], hist_df["source_type"]
                )
            ]
            hist_df["event_dt"] = pd.to_datetime(hist_df["event_date"], errors="coerce")

            hist_valid = hist_df[
                (hist_df["status"] == "OK")
                & hist_df["time_sec_num"].notna()
                & (hist_df["time_sec_num"] > 0.0)
                & (hist_df["stroke"] != "other")
            ].copy()

            if not hist_valid.empty:
                athletes_with_any_prior_race = {
                    int(a) for a in hist_valid["athlete_id"].dropna().unique()
                }
                pb_grp = hist_valid.groupby(["athlete_id", "course", "stroke", "distance"])[
                    "time_sec_num"
                ].min()
                for (aid, crs, st, dist), min_sec in pb_grp.items():
                    prior_pb_map[(int(aid), str(crs), str(st), int(dist))] = float(min_sec)

                for row in hist_valid.itertuples(index=False):
                    aid = int(row.athlete_id)
                    sec_val = float(row.time_sec_num)
                    dt_ts = row.event_dt
                    ev_date_obj = dt_ts.date() if pd.notna(dt_ts) else None
                    if ev_date_obj is not None:
                        prior_history_series[(aid, row.course, row.stroke, int(row.distance))].append(
                            (ev_date_obj, sec_val)
                        )

                    if (
                        baseline_start is not None
                        and meet_date is not None
                        and ev_date_obj is not None
                        and baseline_start <= ev_date_obj < meet_date
                    ):
                        by_val, g_norm = athlete_meta.get(aid, (None, None))
                        g_use = g_norm or _normalize_gender(row.gender)
                        comp_age_val = int(row.computed_age) if pd.notna(row.computed_age) else None
                        if self.cfg.b_use_unified_age_interp:
                            tr_p, dsv_p = self._score_with_age_interpolation(
                                gender=g_use,
                                birth_year=by_val,
                                computed_age=comp_age_val,
                                stroke=row.stroke,
                                distance=int(row.distance),
                                time_sec=sec_val,
                                course=row.course,
                                event_year=ev_date_obj.year,
                                event_month=ev_date_obj.month,
                                ref_year=meet_year or ev_date_obj.year,
                                ref_month=meet_month or ev_date_obj.month,
                            )
                        else:
                            # Eski davranış: age-1 ile age arası ev_month/12 enterpolasyonu
                            ref_age = (
                                (ev_date_obj.year - by_val)
                                if (by_val is not None and by_val > 1900)
                                else comp_age_val
                            )
                            tr_p, dsv_p = self._compute_age_interpolated_scores(
                                gender=g_use,
                                age=ref_age,
                                stroke=row.stroke,
                                distance=int(row.distance),
                                time_sec=sec_val,
                                course=row.course,
                                ref_year=meet_year or ev_date_obj.year,
                                ref_month=meet_month or ev_date_obj.month,
                                ev_month=ev_date_obj.month,
                            )
                        chosen_p = dsv_p if use_dsv_fallback else tr_p
                        if chosen_p is not None:
                            baseline_scores_by_event[
                                (aid, str(row.course), str(row.stroke), int(row.distance))
                            ].append(float(chosen_p))

        athlete_event_baseline_mean: Dict[Tuple[int, str, str, int], float] = {
            ev_k: float(np.mean(vals)) for ev_k, vals in baseline_scores_by_event.items() if vals
        }

        # Yaş-branş sezonluk trend ve grup sigma'sı (Kategori C)
        self._last_group_level_models = {}
        self._last_global_level_model = None
        self._last_gender_level_models = {}
        self._last_gender_seasonal_rel = {}
        self._last_gender_rel_sigma = {}
        group_seasonal_stats, global_seasonal_rel, global_rel_sigma = (
            self._estimate_age_event_seasonal_stats(hist_valid, athlete_meta)
        )
        group_level_models = getattr(self, "_last_group_level_models", {})
        global_level_model = getattr(self, "_last_global_level_model", None)
        gender_level_models = getattr(self, "_last_gender_level_models", {})
        gender_seasonal_rel = getattr(self, "_last_gender_seasonal_rel", {})
        gender_rel_sigma = getattr(self, "_last_gender_rel_sigma", {})

        # 6. Satır bazlı PB, debutant, Z-skoru ve MAD aykırı değer hesabı
        running_pb = dict(prior_pb_map)
        is_comparable_pb: List[bool] = []
        is_debutant_start: List[bool] = []
        is_pb_improved: List[bool] = []

        is_z_eligible: List[bool] = []
        z_scores_col: List[Optional[float]] = []
        expected_sec_col: List[Optional[float]] = []
        sigma_source_col: List[Optional[str]] = []
        is_surprise_col: List[bool] = []
        mad_excluded_col: List[int] = []

        for row in work_df.itertuples(index=False):
            if not row.is_valid_start:
                is_comparable_pb.append(False)
                is_debutant_start.append(False)
                is_pb_improved.append(False)
                is_z_eligible.append(False)
                z_scores_col.append(None)
                expected_sec_col.append(None)
                sigma_source_col.append(None)
                is_surprise_col.append(False)
                mad_excluded_col.append(0)
                continue

            aid = int(row.athlete_id)
            dist = int(row.distance)
            st = str(row.stroke)
            sec = float(row.time_sec_num)
            ev_key = (aid, meet_course, st, dist)

            # Kategori A: İlk kez yüzülen branş PB paydasına GİRMEZ, debutant sayacına yazılır
            prev_pb = running_pb.get(ev_key)
            if prev_pb is not None and prev_pb > 0.0:
                is_comparable_pb.append(True)
                is_debutant_start.append(False)
                if sec < prev_pb:
                    is_pb_improved.append(True)
                    running_pb[ev_key] = sec
                else:
                    is_pb_improved.append(False)
            else:
                is_comparable_pb.append(False)
                is_debutant_start.append(True)
                is_pb_improved.append(False)

            # Kategori C: Son 5 temiz yarış (min 3) + yaş-branş seviye eğrisi + tekrarsız giriş derecesi
            raw_pts = prior_history_series.get(ev_key) or []
            _raw_ent = getattr(row, "entry_time", None)
            _ent_str = str(_raw_ent).strip() if (pd.notna(_raw_ent) and str(_raw_ent).strip().lower() not in ("", "nan", "none")) else None
            _ent_sec = _parse_swim_time_sec(_ent_str)
            prior_pts, _ = _augment_prior_with_entry(raw_pts, _ent_sec, sec, meet_date)
            if prior_pts:
                g_key = row.gender_norm or "U"
                a_bucket = self._age_bucket(row.age if pd.notna(row.age) else None)
                cell_k = (meet_course, g_key, a_bucket, st, dist)
                g_stat = group_seasonal_stats.get(cell_k)
                g_lvl = group_level_models.get(cell_k)
                eval_res, excl_cnt = self._evaluate_surprise_start(
                    prior_points=prior_pts,
                    meet_date=meet_date,
                    actual_sec=sec,
                    group_stat=g_stat,
                    global_seasonal_rel=gender_seasonal_rel.get(g_key, global_seasonal_rel),
                    global_rel_sigma=gender_rel_sigma.get(g_key, global_rel_sigma),
                    group_level_model=g_lvl,
                    global_level_model=gender_level_models.get(g_key, global_level_model),
                )
                mad_excluded_col.append(excl_cnt)
                if eval_res is not None:
                    exp_s, _sig, z_val, sig_src = eval_res
                    is_z_eligible.append(True)
                    z_scores_col.append(z_val)
                    expected_sec_col.append(exp_s)
                    sigma_source_col.append(sig_src)
                    is_surprise_col.append(z_val >= self.cfg.z_threshold)
                else:
                    is_z_eligible.append(False)
                    z_scores_col.append(None)
                    expected_sec_col.append(None)
                    sigma_source_col.append(None)
                    is_surprise_col.append(False)
            else:
                mad_excluded_col.append(0)
                is_z_eligible.append(False)
                z_scores_col.append(None)
                expected_sec_col.append(None)
                sigma_source_col.append(None)
                is_surprise_col.append(False)

        work_df["is_comparable_pb"] = is_comparable_pb
        work_df["is_debutant_start"] = is_debutant_start
        work_df["is_pb_improved"] = is_pb_improved
        work_df["is_z_eligible"] = is_z_eligible
        work_df["z_score"] = z_scores_col
        work_df["expected_sec"] = expected_sec_col
        work_df["sigma_source"] = sigma_source_col
        work_df["is_surprise"] = is_surprise_col
        work_df["mad_excluded_count"] = mad_excluded_col

        # Müsabaka düzeyi yardımcı sabitler (Kategori E, G, H)
        meet_has_baraj_or_final = bool(work_df["is_converted"].any())
        valid_all_df = work_df[work_df["is_valid_start"]]
        meet_distinct_events = int(
            valid_all_df[["stroke", "distance"]].drop_duplicates().shape[0]
        )
        core_ages = age_scope["core_ages"]
        if age_scope["is_single_age"] or len(core_ages) < 2:
            # Tek yaş grubuna özel müsabakalarda (ör. 8 Yaş, 11 Yaş) herkes aynı yaştadır;
            # tüm sporcuları yapay biçimde "alt yaş" saymamak için yalnız ilk kez yarışanlar (debutant) ölçülür.
            lower_age_cutoff: Optional[int] = None
        else:
            core_age_set = set(core_ages)
            distinct_core_ages = np.asarray(
                [a for a in distinct_ath_ages if a in core_age_set], dtype=np.int64
            )
            if distinct_core_ages.size > 0:
                p35_age = int(math.floor(float(np.percentile(distinct_core_ages, 35))))
                # Alt yaş sınırı her zaman çekirdek üst yaştan kesin olarak küçük kalır
                lower_age_cutoff = min(p35_age, int(max(core_ages)) - 1)
            else:
                lower_age_cutoff = None

        # 6b. Lig segmentasyon kurallarını belirle (varsayılan: bu müsabakaya katılan benzersiz sporcu sayısına göre dinamik)
        if self.cfg.league_mode == "fixed_180d":
            active_league_specs: List[LeagueSpec] = list(LEAGUE_SPECS.values())
            active_league_basis: str = ""
        else:
            eligible_meet_ath_counts = [
                int(g["athlete_id"].dropna().nunique())
                for _cid, g in work_df.groupby("club_id")
                if int(g["is_valid_start"].sum()) >= self.cfg.min_valid_starts
            ]
            active_league_specs, active_league_basis = compute_dynamic_league_specs(
                eligible_meet_ath_counts,
                min_group_size=self.cfg.min_rank_group_size,
            )

        # 6c. Kategori B beklenen-Δ (ortalamaya dönüş / tavan arındırma) hazırlığı:
        #     Sıra: Δ -> Δ_adj (müsabaka medyanı çıkarılır) -> Δ_res (regresyon kalıntısı) -> Δ_res_c (yeniden ortalanır)
        meet_obs_b_cache: List[Tuple[float, float, float, Optional[str]]] = []
        for r_row in work_df[work_df["is_valid_start"] & work_df["rudolph_score"].notna()].itertuples(index=False):
            aid_int = int(r_row.athlete_id)
            ev_k = (aid_int, meet_course, str(r_row.stroke), int(r_row.distance))
            bv = athlete_event_baseline_mean.get(ev_k)
            if bv is not None:
                age_ev = float(r_row.age) if pd.notna(r_row.age) else 14.0
                g_ev = str(r_row.gender_norm) if r_row.gender_norm in ("M", "F") else None
                meet_obs_b_cache.append((float(r_row.rudolph_score) - bv, bv, age_ev, g_ev))
        meet_median_delta: Optional[float] = (
            float(np.median([o[0] for o in meet_obs_b_cache])) if meet_obs_b_cache else None
        )

        cat_b_model: Optional[Dict[str, Any]] = None
        cat_b_adjustment_active = False
        meet_median_delta_res: float = 0.0
        if self.cfg.b_use_baseline_adjustment and meet_course != "SCM":
            loaded_model = load_category_b_baseline_model(self.cfg.b_baseline_model_path)
            if loaded_model is None:
                logger.warning(
                    "Kategori B bazal regresyon modeli bulunamadı; b_use_baseline_adjustment uygulanmadı."
                )
            elif int(loaded_model.get("n_obs", 0)) < int(self.cfg.b_regression_min_obs):
                logger.warning(
                    "Kategori B bazal regresyon modeli yetersiz gözlemle (n=%s < %s) reddedildi.",
                    loaded_model.get("n_obs"),
                    self.cfg.b_regression_min_obs,
                )
            elif meet_median_delta is not None:
                cat_b_model = loaded_model
                cat_b_adjustment_active = True
                meet_res_all = [
                    (d_raw - meet_median_delta)
                    - predict_category_b_expected_delta(
                        cat_b_model,
                        b_mean=bv,
                        age=age_ev,
                        gender=g_ev,
                    )
                    for d_raw, bv, age_ev, g_ev in meet_obs_b_cache
                ]
                if meet_res_all:
                    meet_median_delta_res = float(np.median(meet_res_all))

        # 7. Kulüp bazlı ham metrik hesapları (1. geçiş: henüz EB lig ortalamaları yok)
        club_records: Dict[int, Dict[str, Any]] = {}
        total_mad_excluded_meet = int(work_df["mad_excluded_count"].sum())

        for cid, grp in work_df.groupby("club_id"):
            cid_int = int(cid)
            club_name = str(grp["club_name"].iloc[0] or "").strip()
            province = club_province_map.get(cid_int, "")

            meet_athletes_set = {int(a) for a in grp["athlete_id"].dropna().unique()}
            meet_athletes = len(meet_athletes_set)
            active_180d = max(meet_athletes, int(active_180d_map.get(cid_int, meet_athletes)))
            if self.cfg.league_mode == "fixed_180d":
                league = classify_league(active_180d)
            else:
                league = classify_club_in_specs(meet_athletes, active_league_specs)
            # Katılım oranı (Kategori F) için YALNIZCA bu yarışın yaş sınırına uyan 180g aktif sporcular sayılır
            eligible_180d_set = eligible_active_180d_sets.get(cid_int, set()) | meet_athletes_set
            eligible_active_180d = len(eligible_180d_set)

            valid_df = grp[grp["is_valid_start"]]
            total_starts = int(len(grp))
            valid_starts = int(len(valid_df))
            dsq_count = int((grp["status"] == "DQ").sum())
            dns_count = int((grp["status"] == "DNS").sum())
            dnf_count = int((grp["status"] == "DNF").sum())
            started_starts = valid_starts + dsq_count + dnf_count
            meets_min_valid = valid_starts >= self.cfg.min_valid_starts

            # Bilgi satırı için ham madalya sayıları (ASLA ana metrik değil)
            rank_norm = valid_df["rank_raw"].astype(str).str.strip().str.rstrip(".")
            medals = {
                "gold": int((rank_norm == "1").sum()),
                "silver": int((rank_norm == "2").sum()),
                "bronze": int((rank_norm == "3").sum()),
            }
            medals["total"] = medals["gold"] + medals["silver"] + medals["bronze"]

            # --- Kategori A: Sporcu Bazlı Eşit Ağırlıklı PB Oranı + Empirical-Bayes ---
            comp_df_a = valid_df[valid_df["is_comparable_pb"]]
            pb_comp = int(len(comp_df_a))
            debutant_starts = int(valid_df["is_debutant_start"].sum())
            pb_imp = int(comp_df_a["is_pb_improved"].sum())
            cap = max(1, int(self.cfg.pb_athlete_weight_cap))
            weighted_pb_sum = 0.0
            pb_weight_total = 0.0
            pb_athletes = 0
            for _aid_val, ath_grp in comp_df_a.groupby("athlete_id"):
                n_i = len(ath_grp)
                if n_i <= 0:
                    continue
                pb_athletes += 1
                r_i = float(ath_grp["is_pb_improved"].sum()) / float(n_i)
                w_i = float(min(n_i, cap))
                weighted_pb_sum += w_i * r_i
                pb_weight_total += w_i
            pb_rate = (weighted_pb_sum / pb_weight_total) if pb_weight_total > 0.0 else None
            cat_a_eligible = meets_min_valid and pb_athletes >= self.cfg.min_pb_athletes

            cat_a = {
                "eligible": cat_a_eligible,
                "has_positive_signal": pb_imp > 0,
                "n": pb_athletes,
                "raw_value": pb_rate,
                "ci_lower_bound": None,  # 2. geçişte Empirical-Bayes shrinkage ile doldurulur
                "ranking_score": None,
                "tie_breaker": 0.0,
                "adjustment_method": f"Tavanlı sporcu ağırlığı (max {cap}) + Empirical-Bayes (k={self.cfg.pb_eb_shrinkage_k})",
                "league_prior_mean": None,
                "pb_eb_shrinkage_k": self.cfg.pb_eb_shrinkage_k,
                "pb_athletes": pb_athletes,
                "pb_improved_starts": pb_imp,
                "pb_comparable_starts": pb_comp,
                "debutant_starts": debutant_starts,
                "rankings": {},
            }

            # --- Kategori B: Aşama 8 Hiyerarşik Model C (fallback: ΔRudolph) ---
            b_cap = max(1, int(self.cfg.b_athlete_weight_cap))
            scored_df = valid_df[valid_df["rudolph_score"].notna()]
            all_meet_avg_rudolph = (
                float(scored_df["rudolph_score"].mean()) if not scored_df.empty else None
            )
            use_model_c_b = bool(self.cfg.b_use_hierarchical_model_c and _is_perf_engine_available())
            mc_weighted_sum = 0.0
            mc_weight_total = 0.0
            mc_rel_sum = 0.0
            mc_cal1_sum = 0.0
            mc_cal1_cnt = 0
            mc_matched = 0
            mc_breakdown: List[Dict[str, Any]] = []

            if use_model_c_b:
                for aid_val, ath_grp in valid_df.groupby("athlete_id"):
                    aid_int = int(aid_val)
                    edev = _get_engine_athlete_dev(aid_int)
                    if not edev:
                        continue
                    rel = edev.get("reliability", {})
                    if not rel.get("rank_eligible"):
                        continue
                    d_score = float(edev["development"]["dev_score"])
                    n_i = int(len(ath_grp))
                    w_i = min(1.0 + 0.5 * math.log1p(max(0, n_i - 1)), float(b_cap))
                    mc_weighted_sum += w_i * d_score
                    mc_weight_total += w_i
                    mc_rel_sum += w_i * float(rel.get("reliability_score", 0.0))
                    c1 = edev.get("prediction_cal1", {}).get("cal1_pred")
                    if c1 is not None:
                        mc_cal1_sum += w_i * float(c1)
                        mc_cal1_cnt += 1
                    mc_matched += 1
                    mc_breakdown.append({
                        "athlete_id": aid_int,
                        "n_events": n_i,
                        "weight": w_i,
                        "dev_score_c": d_score,
                        "cal1_pred": c1,
                        "reliability_score": rel.get("reliability_score"),
                        "ci_low": rel.get("ci_low"),
                        "ci_high": rel.get("ci_high"),
                    })

            if use_model_c_b and mc_matched >= self.cfg.min_baseline_athletes and mc_weight_total > 0.0:
                raw_delta_b = mc_weighted_sum / mc_weight_total
                cat_b_eligible = bool(meets_min_valid and mc_matched >= self.cfg.min_baseline_athletes)
                club_eng = _get_engine_club_dev(int(cid))
                cat_b = {
                    "eligible": cat_b_eligible,
                    "has_positive_signal": raw_delta_b > 0.0,
                    "n": mc_matched,
                    "raw_value": raw_delta_b,
                    "ci_lower_bound": None,  # 2. geçişte Empirical-Bayes shrinkage ile doldurulur
                    "ranking_score": None,
                    "tie_breaker": 0.0,
                    "adjustment_method": (
                        f"Model C Hiyerarşik Gelişim + Marginal-Cap Ağırlık (max {b_cap}) "
                        f"+ Empirical-Bayes (k={self.cfg.b_eb_shrinkage_k})"
                    ),
                    "league_prior_mean": None,
                    "eb_shrinkage_k": self.cfg.b_eb_shrinkage_k,
                    "model_c_applied": True,
                    "mean_reliability": (mc_rel_sum / mc_weight_total),
                    "cal1_pred_mean": (mc_cal1_sum / mc_weight_total) if mc_cal1_cnt > 0 else None,
                    "club_engine_ci": (
                        [club_eng["ci_low"], club_eng["ci_high"]] if club_eng else None
                    ),
                    "matched_meet_avg_rudolph": None,
                    "baseline_180d_avg_rudolph": None,
                    "excluded_no_baseline_athletes": max(0, int(valid_df["athlete_id"].nunique()) - mc_matched),
                    "baseline_adjustment_applied": True,
                    "meet_median_delta": None,
                    "baseline_model_summary": None,
                    "athlete_breakdown": mc_breakdown[:25],
                    "score_system": "model_c_hierarchical",
                    "rankings": {},
                }
            else:
                # Fallback: Klasik ΔRudolph (sporcu başına tek değer, bazalı olmayan dışarıda, n >= 5)
                b_weighted_delta_sum = 0.0
                b_weighted_meet_sum = 0.0
                b_weighted_base_sum = 0.0
                b_weight_total = 0.0
                matched_athletes_b = 0
                excluded_no_baseline_athletes = 0
                athlete_breakdown_b: List[Dict[str, Any]] = []

                for aid_val, ath_grp in scored_df.groupby("athlete_id"):
                    aid_int = int(aid_val)
                    matched_meet_pts: List[float] = []
                    matched_base_pts: List[float] = []
                    matched_exp_pts: List[float] = []
                    matched_res_pts: List[float] = []
                    for r_row in ath_grp.itertuples(index=False):
                        ev_k = (aid_int, meet_course, str(r_row.stroke), int(r_row.distance))
                        base_val = athlete_event_baseline_mean.get(ev_k)
                        if base_val is None:
                            continue
                        m_sc = float(r_row.rudolph_score)
                        matched_meet_pts.append(m_sc)
                        matched_base_pts.append(base_val)
                        if cat_b_adjustment_active and cat_b_model is not None and meet_median_delta is not None:
                            delta_adj_ev = (m_sc - base_val) - meet_median_delta
                            age_ev = float(r_row.age) if pd.notna(r_row.age) else 14.0
                            g_ev = str(r_row.gender_norm) if r_row.gender_norm in ("M", "F") else None
                            exp_ev = predict_category_b_expected_delta(
                                cat_b_model,
                                b_mean=base_val,
                                age=age_ev,
                                gender=g_ev,
                            )
                            matched_exp_pts.append(exp_ev)
                            matched_res_pts.append((delta_adj_ev - exp_ev) - meet_median_delta_res)

                    n_i = len(matched_meet_pts)
                    if n_i <= 0:
                        excluded_no_baseline_athletes += 1
                        continue
                    matched_athletes_b += 1
                    m_mean = float(np.mean(matched_meet_pts))
                    b_mean = float(np.mean(matched_base_pts))
                    delta_raw_i = m_mean - b_mean
                    delta_adj_i = (delta_raw_i - meet_median_delta) if meet_median_delta is not None else delta_raw_i
                    delta_exp_i = float(np.mean(matched_exp_pts)) if matched_exp_pts else 0.0
                    delta_res_i = float(np.mean(matched_res_pts)) if matched_res_pts else delta_raw_i
                    contrib_i = delta_res_i if cat_b_adjustment_active else delta_raw_i

                    w_i = float(min(n_i, b_cap))
                    b_weighted_delta_sum += w_i * contrib_i
                    b_weighted_meet_sum += w_i * m_mean
                    b_weighted_base_sum += w_i * b_mean
                    b_weight_total += w_i

                    athlete_breakdown_b.append({
                        "athlete_id": aid_int,
                        "n_events": n_i,
                        "weight": w_i,
                        "m_mean": m_mean,
                        "b_mean": b_mean,
                        "delta_raw": delta_raw_i,
                        "delta_adj": delta_adj_i,
                        "delta_expected_b": delta_exp_i if cat_b_adjustment_active else None,
                        "delta_residual_b": delta_res_i if cat_b_adjustment_active else None,
                    })

                raw_delta_b = (b_weighted_delta_sum / b_weight_total) if b_weight_total > 0.0 else None
                cat_b_eligible = (
                    meets_min_valid and matched_athletes_b >= self.cfg.min_baseline_athletes
                )
                adj_method_str = f"Tavanlı sporcu ağırlığı (max {b_cap}) + Empirical-Bayes (k={self.cfg.b_eb_shrinkage_k})"
                if cat_b_adjustment_active:
                    adj_method_str = "Medyan-merkezleme + OLS bazal/yaş arındırma + " + adj_method_str
                cat_b = {
                    "eligible": cat_b_eligible,
                    "has_positive_signal": raw_delta_b is not None and raw_delta_b > 0.0,
                    "n": matched_athletes_b,
                    "raw_value": raw_delta_b,
                    "ci_lower_bound": None,  # 2. geçişte Empirical-Bayes shrinkage ile doldurulur
                    "ranking_score": None,
                    "tie_breaker": 0.0,
                    "adjustment_method": adj_method_str,
                    "league_prior_mean": None,
                    "eb_shrinkage_k": self.cfg.b_eb_shrinkage_k,
                    "matched_meet_avg_rudolph": (
                        (b_weighted_meet_sum / b_weight_total) if b_weight_total > 0.0 else None
                    ),
                    "baseline_180d_avg_rudolph": (
                        (b_weighted_base_sum / b_weight_total) if b_weight_total > 0.0 else None
                    ),
                    "excluded_no_baseline_athletes": excluded_no_baseline_athletes,
                    "baseline_adjustment_applied": cat_b_adjustment_active,
                    "meet_median_delta": meet_median_delta,
                    "baseline_model_summary": (
                        {
                            "n_obs": cat_b_model.get("n_obs"),
                            "n_meets": cat_b_model.get("n_meets"),
                            "r2": cat_b_model.get("r2"),
                            "fitted_at": cat_b_model.get("fitted_at"),
                            "coefficients": cat_b_model.get("coefficients"),
                            "by_gender": cat_b_model.get("by_gender"),
                        }
                        if cat_b_adjustment_active and cat_b_model is not None
                        else None
                    ),
                    "athlete_breakdown": athlete_breakdown_b,
                    "score_system": score_system_label,
                    "rankings": {},
                }

            # --- Kategori C: Sürpriz Performans (Z >= 1.5, MAD aykırı filtresi, Wilson) ---
            z_df = valid_df[valid_df["is_z_eligible"]]
            z_eligible_cnt = int(len(z_df))
            surp_df = z_df[z_df["is_surprise"]]
            surp_cnt = int(len(surp_df))
            surp_rate = (surp_cnt / z_eligible_cnt) if z_eligible_cnt > 0 else None
            surp_wilson = (
                wilson_lower_bound(surp_cnt, z_eligible_cnt, z=self.cfg.wilson_z)
                if z_eligible_cnt > 0
                else None
            )
            club_mad_excluded = int(valid_df["mad_excluded_count"].sum())
            sig_src_counts: Dict[str, int] = (
                z_df["sigma_source"].value_counts().to_dict() if z_eligible_cnt > 0 else {}
            )
            dominant_sigma_src = (
                max(sig_src_counts.items(), key=lambda kv: kv[1])[0] if sig_src_counts else None
            )
            max_z = float(z_df["z_score"].max()) if z_eligible_cnt > 0 else None
            avg_surp_z = float(surp_df["z_score"].mean()) if surp_cnt > 0 else None
            cat_c_eligible = meets_min_valid and z_eligible_cnt >= self.cfg.min_valid_starts

            top_highlights: List[Dict[str, Any]] = []
            if surp_cnt > 0:
                for br in surp_df.sort_values("z_score", ascending=False).head(3).itertuples(index=False):
                    exp_s = float(br.expected_sec)
                    act_s = float(br.time_sec_num)
                    top_highlights.append(
                        {
                            "event": f"{int(br.distance)}m {str(br.stroke_raw or '').strip()}",
                            "expected_time": _format_swim_time(exp_s),
                            "actual_time": _format_swim_time(act_s),
                            "z_score": float(br.z_score),
                            "sigma_source": str(br.sigma_source),
                        }
                    )

            cat_c = {
                "eligible": cat_c_eligible,
                "has_positive_signal": surp_cnt > 0,
                "n": z_eligible_cnt,
                "raw_value": surp_rate,
                "ci_lower_bound": surp_wilson,
                "ranking_score": surp_wilson if cat_c_eligible else None,
                "tie_breaker": avg_surp_z or 0.0,
                "adjustment_method": f"Wilson alt güven sınırı (z={self.cfg.wilson_z})",
                "surprise_starts": surp_cnt,
                "eligible_z_starts": z_eligible_cnt,
                "z_threshold": self.cfg.z_threshold,
                "max_z_score": max_z,
                "avg_surprise_z": avg_surp_z,
                "sigma_source": dominant_sigma_src,
                "sigma_source_counts": sig_src_counts,
                "mad_outlier_excluded_count": club_mad_excluded,
                "top_highlights": top_highlights,
                "rankings": {},
            }

            # --- Kategori D: Takım Derinliği (1 - Gini_adj, n >= 5) & Teknik İstikrar (Wilson) ---
            ath_scores_d: List[float] = []
            for _aid_val, ath_grp in scored_df.groupby("athlete_id"):
                pts = ath_grp["rudolph_score"].astype(float)
                if self.cfg.depth_athlete_score_mode == "best":
                    val = float(pts.max())
                else:
                    val = float(pts.sum())
                if val > 0.0:
                    ath_scores_d.append(val)

            scoring_athletes_d = len(ath_scores_d)
            gini_pair = compute_inverse_gini(
                ath_scores_d, min_athletes=self.cfg.min_depth_athletes
            )
            gini_val = gini_pair[0] if gini_pair is not None else None
            depth_val = gini_pair[1] if gini_pair is not None else None

            clean_starts = max(0, started_starts - dsq_count)
            tech_raw = (clean_starts / started_starts) if started_starts > 0 else None
            tech_wilson = (
                wilson_lower_bound(clean_starts, started_starts, z=self.cfg.wilson_z)
                if started_starts > 0
                else None
            )
            dsq_rate = (dsq_count / started_starts) if started_starts > 0 else 0.0

            w_d = float(self.cfg.depth_weight)
            w_s = float(self.cfg.stability_weight)
            if depth_val is not None and tech_wilson is not None and tech_raw is not None:
                comp_adjusted = w_d * depth_val + w_s * tech_wilson
                comp_raw = w_d * depth_val + w_s * tech_raw
            else:
                comp_adjusted = None
                comp_raw = None

            cat_d_eligible = (
                meets_min_valid
                and comp_adjusted is not None
                and scoring_athletes_d >= self.cfg.min_depth_athletes
            )
            cat_d = {
                "eligible": cat_d_eligible,
                "has_positive_signal": cat_d_eligible,
                "n": scoring_athletes_d,
                "raw_value": comp_raw,
                "ci_lower_bound": comp_adjusted,
                "ranking_score": comp_adjusted if cat_d_eligible else None,
                "tie_breaker": depth_val or 0.0,
                "adjustment_method": (
                    f"{w_d:.2f}*(1−Gini_adj) + {w_s:.2f}*Wilson(1−DSQ, z={self.cfg.wilson_z})"
                ),
                "depth_inverse_gini": depth_val,
                "gini_adjusted": gini_val,
                "technical_stability_raw": tech_raw,
                "technical_stability_wilson": tech_wilson,
                "dsq_count": dsq_count,
                "dsq_rate": dsq_rate,
                "started_starts": started_starts,
                "scoring_athletes": scoring_athletes_d,
                "weights": {"depth": w_d, "stability": w_s},
                "rankings": {},
            }

            # --- Kategori E: Barem / Final Dönüşüm Oranı ---
            converted_cnt = int(grp.loc[grp["is_started"], "is_converted"].sum())
            conv_rate = (
                (converted_cnt / started_starts)
                if (meet_has_baraj_or_final and started_starts > 0)
                else None
            )
            conv_wilson = (
                wilson_lower_bound(converted_cnt, started_starts, z=self.cfg.wilson_z)
                if (meet_has_baraj_or_final and started_starts > 0)
                else None
            )
            cat_e_eligible = (
                meet_has_baraj_or_final
                and meets_min_valid
                and started_starts >= self.cfg.min_valid_starts
            )
            cat_e = {
                "available": meet_has_baraj_or_final,
                "eligible": cat_e_eligible,
                "has_positive_signal": converted_cnt > 0,
                "n": started_starts,
                "raw_value": conv_rate,
                "ci_lower_bound": conv_wilson,
                "ranking_score": conv_wilson if cat_e_eligible else None,
                "tie_breaker": float(converted_cnt),
                "adjustment_method": f"Wilson alt güven sınırı (z={self.cfg.wilson_z})",
                "converted_starts": converted_cnt,
                "started_starts": started_starts,
                "rankings": {},
            }

            distinct_club_events = int(valid_df.groupby(["stroke", "distance"]).ngroups)

            # --- Kategori H: Genç Yetenek Akışı (Debutant + Alt Yaş Grubu Payı & Rudolph) ---
            debutant_ath_ids = {
                int(a)
                for a in valid_df.loc[valid_df["is_debutant_start"], "athlete_id"].dropna().unique()
            } | (meet_athletes_set - athletes_with_any_prior_race)
            lower_age_ath_ids: Set[int] = set()
            if lower_age_cutoff is not None:
                lower_age_ath_ids = {
                    int(a)
                    for a in valid_df.loc[
                        valid_df["age"].notna() & (valid_df["age"] <= lower_age_cutoff),
                        "athlete_id",
                    ]
                    .dropna()
                    .unique()
                }
            pipeline_ath_ids = debutant_ath_ids | lower_age_ath_ids
            pipeline_cnt = len(pipeline_ath_ids)
            pipeline_share_raw = (pipeline_cnt / meet_athletes) if meet_athletes > 0 else None
            pipeline_share_wilson = (
                wilson_lower_bound(pipeline_cnt, meet_athletes, z=self.cfg.wilson_z)
                if meet_athletes > 0
                else None
            )
            pipe_scored_df = scored_df[scored_df["athlete_id"].isin(pipeline_ath_ids)]
            pipe_ath_rudolph = [
                float(g["rudolph_score"].mean()) for _a, g in pipe_scored_df.groupby("athlete_id")
            ]
            pipe_rudolph_n = len(pipe_ath_rudolph)
            pipe_rudolph_raw = float(np.mean(pipe_ath_rudolph)) if pipe_rudolph_n > 0 else None

            cat_h_eligible = (
                meets_min_valid
                and pipeline_cnt >= 3
                and pipe_rudolph_n >= 3
                and pipeline_share_wilson is not None
            )
            cat_h = {
                "eligible": cat_h_eligible,
                "has_positive_signal": pipeline_cnt > 0 and pipe_rudolph_raw is not None,
                "n": pipe_rudolph_n,
                "raw_value": None,  # 2. geçişte EB ile tamamlanır
                "ci_lower_bound": None,
                "ranking_score": None,
                "tie_breaker": pipe_rudolph_raw or 0.0,
                "adjustment_method": (
                    f"Wilson(pay, z={self.cfg.wilson_z}) + Empirical-Bayes(Rudolph, k={self.cfg.eb_shrinkage_k})"
                ),
                "pipeline_athletes": pipeline_cnt,
                "debutant_athletes": len(debutant_ath_ids),
                "lower_age_athletes": len(lower_age_ath_ids),
                "lower_age_cutoff": lower_age_cutoff,
                "is_single_age_meet": age_scope["is_single_age"],
                "age_scope_label": age_scope["label"],
                "pipeline_share_raw": pipeline_share_raw,
                "pipeline_share_wilson": pipeline_share_wilson,
                "pipeline_avg_rudolph_raw": pipe_rudolph_raw,
                "pipeline_avg_rudolph_eb": None,
                "score_system": score_system_label,
                "rankings": {},
            }

            # Kulüp içi takım özeti (yalnızca ham tanımlayıcı veriler — sıralama/yüzdelik YOK)
            max_rudolph_val = (
                int(scored_df["rudolph_score"].max()) if not scored_df.empty else None
            )
            team_summary = {
                "meet_athletes": meet_athletes,
                "eligible_active_athletes_180d": eligible_active_180d,
                "active_athletes_180d": active_180d,
                "age_scope_label": age_scope["label"],
                "league_basis": active_league_basis,
                "total_starts": total_starts,
                "valid_starts": valid_starts,
                "started_starts": started_starts,
                "dsq_count": dsq_count,
                "dns_count": dns_count,
                "dnf_count": dnf_count,
                "debutant_starts": debutant_starts,
                "pb_comparable_starts": pb_comp,
                "pb_improved_starts": pb_imp,
                "pb_rate_raw": pb_rate,
                "avg_rudolph_raw": all_meet_avg_rudolph,
                "max_rudolph": max_rudolph_val,
                "score_system": score_system_label,
                "distinct_events": distinct_club_events,
                "clean_start_rate_raw": tech_raw,
                "medals_info": medals,  # Yalnızca bilgi satırı; hiçbir kartta ana metrik değil
            }

            # Kulüp sporcu detayları (Aşama 8 Model C + müsabaka içi performans)
            meet_club_athletes: List[Dict[str, Any]] = []
            for aid_val, ath_grp in valid_df.groupby("athlete_id"):
                aid_int = int(aid_val)
                first_row = ath_grp.iloc[0]
                a_name = str(first_row.get("athlete_name") or "").strip() or f"Sporcu #{aid_int}"
                a_age = int(first_row["age"]) if pd.notna(first_row.get("age")) else None
                a_gender = str(first_row.get("gender_norm") or "")
                # Müsabakadaki en iyi derece (en yüksek rudolph veya en kısa süre)
                best_row = ath_grp.sort_values(
                    by=["rudolph_score", "time_sec_num"],
                    ascending=[False, True],
                    na_position="last",
                ).iloc[0]
                best_ev_str = f"{int(best_row['distance'])}m {best_row['stroke']}"
                best_time_str = (
                    _format_swim_time(float(best_row["time_sec_num"]))
                    if pd.notna(best_row.get("time_sec_num"))
                    else None
                )
                edev = _get_engine_athlete_dev(aid_int) if use_model_c_b else None
                dev_blk = (edev or {}).get("development", {})
                cal_blk = (edev or {}).get("prediction_cal1", {})
                rel_blk = (edev or {}).get("reliability", {})
                coach_blk = (edev or {}).get("coach_summary", {})
                q_trend = _get_engine_athlete_quarterly_trend(aid_int)[-8:] if use_model_c_b else []

                _STROKE_TR_LABELS = {
                    "free": "Serbest",
                    "back": "Sırtüstü",
                    "breast": "Kurbağalama",
                    "fly": "Kelebek",
                    "medley": "Karışık",
                }
                meet_races_list: List[Dict[str, Any]] = []
                for r_row in ath_grp.itertuples(index=False):
                    r_dist = int(r_row.distance)
                    r_st = str(r_row.stroke)
                    r_sec = float(r_row.time_sec_num) if pd.notna(getattr(r_row, "time_sec_num", None)) else None
                    if r_sec is None or r_sec <= 0.0:
                        continue
                    r_exp = float(r_row.expected_sec) if pd.notna(getattr(r_row, "expected_sec", None)) else None
                    r_pb = prior_pb_map.get((aid_int, meet_course, r_st, r_dist))
                    _raw_entry = getattr(r_row, "entry_time", None)
                    r_entry = str(_raw_entry).strip() if (pd.notna(_raw_entry) and str(_raw_entry).strip().lower() not in ("", "nan", "none")) else None
                    r_entry_sec = _parse_swim_time_sec(r_entry)

                    hist_pts_raw = prior_history_series.get((aid_int, meet_course, r_st, r_dist)) or []
                    if meet_date is not None:
                        fresh_pts = [
                            (d, s)
                            for d, s in hist_pts_raw
                            if (meet_date - d).days <= self.cfg.prediction_recency_days
                        ]
                    else:
                        fresh_pts = list(hist_pts_raw)
                    fresh_pb = min((s for _, s in fresh_pts), default=None)
                    has_valid_entry = (
                        r_entry_sec is not None
                        and 0.0 < r_entry_sec < 3600.0
                        and r_entry_sec >= 0.5 * r_sec
                    )

                    pred_sec: Optional[float] = None
                    prediction_confidence = "insufficient"

                    if len(fresh_pts) >= self.cfg.prediction_min_fresh_races and r_exp is not None and r_exp > 0.0:
                        # Yeterli ve taze (<=365g) geçmiş var: expected_sec + taze etkin PB harmanlaması
                        eff_pb = fresh_pb
                        if has_valid_entry and r_entry_sec is not None:
                            if eff_pb is None or r_entry_sec < eff_pb:
                                eff_pb = r_entry_sec
                        pred_sec = (0.50 * r_exp + 0.50 * eff_pb) if eff_pb is not None else r_exp
                        prediction_confidence = "high"
                    elif fresh_pts or has_valid_entry:
                        # Taze geçmiş seyrek (1-2 yarış) veya yok: taze veriyi/giriş derecesini baz al,
                        # 1 yıldan eski DB kayıtlarını kesinlikle tahmin bazı yapma.
                        if fresh_pts:
                            hist_pts, ent_used = _augment_prior_with_entry(
                                fresh_pts,
                                r_entry_sec,
                                r_sec,
                                meet_date,
                                recency_days=self.cfg.prediction_recency_days,
                            )
                            if ent_used and (fresh_pb is None or (r_entry_sec is not None and r_entry_sec < fresh_pb)):
                                base_ref = r_entry_sec
                                ref_date: Optional[date] = max(d for d, _ in hist_pts) if hist_pts else None
                            elif fresh_pb is not None and fresh_pb > 0.0:
                                base_ref = fresh_pb
                                ref_date = max(d for d, _ in fresh_pts)
                            elif has_valid_entry:
                                base_ref = r_entry_sec
                                ref_date = None
                            else:
                                base_ref = None
                                ref_date = None
                            prediction_confidence = "medium" if (len(fresh_pts) >= 2 or has_valid_entry) else "low"
                        else:
                            # Taze geçmiş yok, ancak geçerli giriş derecesi var
                            base_ref = r_entry_sec
                            ref_date = None
                            prediction_confidence = "low"

                        pred_sec = base_ref
                        if base_ref is not None and base_ref > 0.0:
                            if ref_date is not None and meet_date is not None and meet_date > ref_date:
                                dt_years = max(0.02, min(1.0, (meet_date - ref_date).days / 365.25))
                            else:
                                dt_years = 0.25  # Tarih eşleşmezse muhafazakâr ~3 ay varsayımı

                            g_k = getattr(r_row, "gender_norm", None) or "U"
                            a_b = self._age_bucket(r_row.age if pd.notna(getattr(r_row, "age", None)) else None)
                            cell_k = (meet_course, g_k, a_b, r_st, r_dist)
                            rel_rate = _predict_level_seasonal_rel(
                                base_ref,
                                group_level_models.get(cell_k),
                                gender_level_models.get(g_k, global_level_model),
                                gender_seasonal_rel.get(g_k, global_seasonal_rel),
                            )
                            base_annual_rate = max(-0.03, min(0.12, -rel_rate * (365.25 / 180.0)))
                            ath_dev = float(dev_blk.get("dev_score") or 0.0)
                            # 1 SD gelişim ≈ %8 yıllık ek hızlanma (aşırı uçları [-0.03, +0.15] bandında tut)
                            annual_imp_rate = max(-0.03, min(0.15, base_annual_rate + ath_dev * 0.08))
                            pred_sec = base_ref * math.exp(-annual_imp_rate * dt_years)

                    # Giriş derecesi çatışma kapısı: tahmin, geçerli giriş derecesinden çok uzaksa
                    # (veri tutarsızlığı işareti) tahmin üretme.
                    prediction_suppressed_reason: Optional[str] = None
                    if (
                        pred_sec is not None
                        and pred_sec > 0.0
                        and r_entry_sec is not None
                        and 0.0 < r_entry_sec < 3600.0
                        and abs(pred_sec - r_entry_sec) / r_entry_sec * 100.0
                        >= self.cfg.prediction_entry_conflict_pct
                    ):
                        pred_sec = None
                        prediction_confidence = "insufficient"
                        prediction_suppressed_reason = "entry_conflict"

                    d_sec = round(r_sec - pred_sec, 2) if pred_sec is not None else None
                    d_pct = round(((pred_sec - r_sec) / pred_sec) * 100.0, 2) if pred_sec is not None else None
                    r_z = round(float(r_row.z_score), 2) if pd.notna(getattr(r_row, "z_score", None)) else None
                    r_rank = str(getattr(r_row, "rank_raw", "") or "").strip() or None
                    meet_races_list.append({
                        "event_label": f"{r_dist}m {_STROKE_TR_LABELS.get(r_st, r_st)}",
                        "entry_time": r_entry,
                        "actual_time": _format_swim_time(r_sec),
                        "predicted_time": _format_swim_time(pred_sec) if (pred_sec is not None and pred_sec > 0.0) else None,
                        "prediction_confidence": prediction_confidence,
                        "prediction_suppressed_reason": prediction_suppressed_reason,
                        "prev_pb_time": _format_swim_time(r_pb) if (r_pb is not None and r_pb > 0.0) else None,
                        "delta_sec": d_sec,
                        "delta_pct": d_pct,
                        "z_score": r_z,
                        "is_pb_improved": bool(getattr(r_row, "is_pb_improved", False)),
                        "rank": r_rank,
                    })

                meet_club_athletes.append({
                    "athlete_id": aid_int,
                    "athlete_name": a_name,
                    "age": a_age,
                    "gender": a_gender,
                    "starts_in_meet": int(len(ath_grp)),
                    "best_event": best_ev_str,
                    "best_time": best_time_str,
                    "dev_score": dev_blk.get("dev_score"),
                    "dev_index_50": dev_blk.get("dev_index_50"),
                    "dev_percentile": dev_blk.get("dev_percentile"),
                    "cal1_pred": cal_blk.get("cal1_pred"),
                    "dev_se": rel_blk.get("dev_se"),
                    "ci_low": rel_blk.get("ci_low"),
                    "ci_high": rel_blk.get("ci_high"),
                    "reliability_score": rel_blk.get("reliability_score"),
                    "reliability_label": rel_blk.get("reliability_label", "insufficient"),
                    "rank_eligible": bool(rel_blk.get("rank_eligible", False)),
                    "level_percentile": coach_blk.get("level_percentile"),
                    "level_tier": coach_blk.get("level_tier"),
                    "peer_dev_percentile": coach_blk.get("peer_dev_percentile"),
                    "tier_jumped": bool(coach_blk.get("tier_jumped", False)),
                    "tier_change_label": coach_blk.get("tier_change_label") or "",
                    "latest_adj_delta_z": coach_blk.get("latest_adj_delta_z"),
                    "quarterly_trend": q_trend,
                    "meet_races": meet_races_list,
                })
            meet_club_athletes.sort(
                key=lambda x: (
                    0 if x["rank_eligible"] else 1,
                    -(x["dev_score"] if x["dev_score"] is not None else -999.0),
                )
            )

            club_records[cid_int] = {
                "club_id": cid_int,
                "club_name": club_name,
                "province": province,
                "athletes": meet_club_athletes,
                "league": {
                    "code": league.code,
                    "name": league.name,
                    "short_name": league.short_name,
                    "range_label": league.range_label,
                },
                "league_basis": active_league_basis,
                "active_athletes_180d": active_180d,
                "eligible_active_athletes_180d": eligible_active_180d,
                "meet_athletes": meet_athletes,
                "total_starts": total_starts,
                "valid_starts": valid_starts,
                "dsq_count": dsq_count,
                "dns_count": dns_count,
                "dnf_count": dnf_count,
                "debutant_starts": debutant_starts,
                "eligible_for_ranking": meets_min_valid,
                "metrics": {
                    "category_a": cat_a,
                    "category_b": cat_b,
                    "category_c": cat_c,
                    "category_d": cat_d,
                    "category_e": cat_e,
                    "category_h": cat_h,
                },
                "team_summary": team_summary,
                "primary_card": None,
                "achievement_cards": [],
            }

        # 8. İkinci geçiş: Ortalama tipi metriklerde (Kategori B ve H) lig ortalamasına doğru EB shrinkage
        self._apply_empirical_bayes_shrinkage(club_records, rudolph_scale_max=rudolph_scale_max)

        # 9. Tüm kırılımlarda (Türkiye Genel, Lig Bazlı, İl Bazlı) sıralama ve yüzdelik (`<5 -> rank_available=False`)
        for cat_key in ALL_RANKED_CATEGORIES:
            nat_scores: Dict[int, Tuple[float, float, int]] = {}
            by_league: Dict[str, Dict[int, Tuple[float, float, int]]] = defaultdict(dict)
            by_province: Dict[str, Dict[int, Tuple[float, float, int]]] = defaultdict(dict)

            for cid_int, rec in club_records.items():
                m = rec["metrics"][cat_key]
                if not m["eligible"] or m["ranking_score"] is None:
                    continue
                triple = (float(m["ranking_score"]), float(m["tie_breaker"]), int(m["n"]))
                nat_scores[cid_int] = triple
                by_league[rec["league"]["code"]][cid_int] = triple
                if rec["province"]:
                    by_province[rec["province"]][cid_int] = triple

            nat_ranks = compute_scope_rankings(
                nat_scores, min_group_size=self.cfg.min_rank_group_size
            )
            lg_ranks = {
                lg: compute_scope_rankings(sc, min_group_size=self.cfg.min_rank_group_size)
                for lg, sc in by_league.items()
            }
            prov_ranks = {
                pv: compute_scope_rankings(sc, min_group_size=self.cfg.min_rank_group_size)
                for pv, sc in by_province.items()
            }

            for cid_int in nat_scores:
                rec = club_records[cid_int]
                lg_code = rec["league"]["code"]
                prov = rec["province"]
                rankings_dict: Dict[str, Any] = {
                    "turkiye_genel": nat_ranks[cid_int],
                    "lig_bazli": lg_ranks[lg_code][cid_int],
                }
                if prov and cid_int in prov_ranks.get(prov, {}):
                    rankings_dict["il_bazli"] = prov_ranks[prov][cid_int]
                else:
                    rankings_dict["il_bazli"] = {
                        "rank_available": False,
                        "reason": "Kulüp il bilgisi belirlenemedi.",
                        "rank": None,
                        "total_clubs": 0,
                        "percentile": None,
                    }
                rec["metrics"][cat_key]["rankings"] = rankings_dict

        # 10. Her kulüp için en yüksek lig yüzdelikli en az 1, en fazla 2 kart seçimi + tek kartlık tüm metrik satırları
        for rec in club_records.values():
            self._assign_club_cards(rec, meet_info)
            rec["unified_metrics"] = self._build_club_unified_metrics(rec, age_scope=age_scope)

        sorted_clubs = sorted(
            club_records.values(),
            key=lambda r: (
                0 if (r["primary_card"] and r["primary_card"]["card_type"] == "achievement") else 1,
                -(
                    r["primary_card"]["transparency"]["percentile"]
                    if (
                        r["primary_card"]
                        and r["primary_card"].get("transparency")
                        and r["primary_card"]["transparency"].get("percentile") is not None
                    )
                    else -1.0
                ),
                -r["valid_starts"],
                r["club_name"],
            ),
        )

        league_summary: Dict[str, Dict[str, Any]] = {}
        for spec in active_league_specs:
            tier_clubs = [c for c in sorted_clubs if c["league"]["code"] == spec.code]
            league_summary[spec.code] = {
                "name": spec.name,
                "short_name": spec.short_name,
                "range_label": spec.range_label,
                "min_athletes": spec.min_athletes,
                "max_athletes": spec.max_athletes,
                "total_clubs": len(tier_clubs),
                "eligible_clubs": sum(1 for c in tier_clubs if c["eligible_for_ranking"]),
                "summary_only_clubs": sum(1 for c in tier_clubs if not c["eligible_for_ranking"]),
            }

        return {
            "meet": {
                "id": meet_info.meet_id,
                "name": meet_info.name,
                "city": meet_info.city,
                "start_date": meet_info.start_date,
                "end_date": meet_info.end_date,
                "course": meet_info.course,
                "course_label": meet_info.course_label,
                "age_scope": age_scope,
                "score_system": score_system_label,
                "league_mode": self.cfg.league_mode,
                "league_basis": active_league_basis,
                "computed_at": self.computed_date,
                "total_results": int(len(df)),
                "valid_starts": n_valid_total,
                "total_clubs": len(sorted_clubs),
                "eligible_clubs": sum(1 for c in sorted_clubs if c["eligible_for_ranking"]),
                "summary_only_clubs": sum(1 for c in sorted_clubs if not c["eligible_for_ranking"]),
                "mad_outlier_excluded_count": total_mad_excluded_meet,
                "has_baraj_or_final_data": meet_has_baraj_or_final,
            },
            "parameters": {
                "league_mode": self.cfg.league_mode,
                "league_basis": active_league_basis,
                "min_valid_starts": self.cfg.min_valid_starts,
                "min_rank_group_size": self.cfg.min_rank_group_size,
                "min_baseline_athletes": self.cfg.min_baseline_athletes,
                "min_depth_athletes": self.cfg.min_depth_athletes,
                "min_z_prior_races": self.cfg.min_z_prior_races,
                "z_lookback_races": self.cfg.z_lookback_races,
                "z_threshold": self.cfg.z_threshold,
                "mad_outlier_multiplier": self.cfg.mad_outlier_multiplier,
                "wilson_z": self.cfg.wilson_z,
                "eb_shrinkage_k": self.cfg.eb_shrinkage_k,
                "baseline_days": self.cfg.baseline_days,
                "depth_weight": self.cfg.depth_weight,
                "stability_weight": self.cfg.stability_weight,
                "max_cards_per_club": self.cfg.max_cards_per_club,
                "include_schools": include_schools_effective,
                "schema_capabilities": schema_caps,
            },
            "league_summary": league_summary,
            "metric_summaries": self._build_meet_metric_summaries(
                sorted_clubs,
                meet_distinct_events=meet_distinct_events,
                meet_has_baraj_or_final=meet_has_baraj_or_final,
                age_scope=age_scope,
            ),
            "clubs": sorted_clubs,
            "leaderboards": self._build_leaderboards(sorted_clubs, active_league_specs),
        }

    # ------------------------------------------------------------------
    # Empirical-Bayes Shrinkage (Ortalama Tipi Metrikler: Kategori A, B & H)
    # ------------------------------------------------------------------
    def _apply_empirical_bayes_shrinkage(
        self,
        club_records: Dict[int, Dict[str, Any]],
        *,
        rudolph_scale_max: float,
    ) -> None:
        # Kategori A: Lig bazlı öncül (prior) sporcu ortalama PB oranı
        a_by_league: Dict[str, List[float]] = defaultdict(list)
        a_all: List[float] = []
        for rec in club_records.values():
            ma = rec["metrics"]["category_a"]
            if ma["eligible"] and ma["raw_value"] is not None:
                val = float(ma["raw_value"])
                a_by_league[rec["league"]["code"]].append(val)
                a_all.append(val)
        a_global_prior = float(np.mean(a_all)) if a_all else 0.0

        for rec in club_records.values():
            ma = rec["metrics"]["category_a"]
            if not ma["eligible"] or ma["raw_value"] is None:
                continue
            lg_vals = a_by_league.get(rec["league"]["code"])
            prior_mean = float(np.mean(lg_vals)) if lg_vals else a_global_prior
            eb_val = empirical_bayes_shrinkage(
                float(ma["raw_value"]),
                int(ma["n"]),
                prior_mean,
                k=self.cfg.pb_eb_shrinkage_k,
            )
            ma["league_prior_mean"] = prior_mean
            ma["ci_lower_bound"] = eb_val
            ma["ranking_score"] = eb_val

        # Kategori B: Lig bazlı öncül (prior) ortalama ΔRudolph
        b_by_league: Dict[str, List[float]] = defaultdict(list)
        b_all: List[float] = []
        for rec in club_records.values():
            mb = rec["metrics"]["category_b"]
            if mb["eligible"] and mb["raw_value"] is not None:
                val = float(mb["raw_value"])
                b_by_league[rec["league"]["code"]].append(val)
                b_all.append(val)
        b_global_prior = float(np.mean(b_all)) if b_all else 0.0

        for rec in club_records.values():
            mb = rec["metrics"]["category_b"]
            if not mb["eligible"] or mb["raw_value"] is None:
                continue
            if mb.get("model_c_applied"):
                prior_mean = b_global_prior
            else:
                lg_vals = b_by_league.get(rec["league"]["code"])
                prior_mean = float(np.mean(lg_vals)) if lg_vals else b_global_prior
            eb_val = empirical_bayes_shrinkage(
                float(mb["raw_value"]),
                int(mb["n"]),
                prior_mean,
                k=self.cfg.b_eb_shrinkage_k,
            )
            mb["league_prior_mean"] = prior_mean
            mb["ci_lower_bound"] = eb_val
            mb["ranking_score"] = eb_val

        # Kategori H: Lig bazlı öncül (prior) genç/debutant ortalama Rudolph
        h_by_league: Dict[str, List[float]] = defaultdict(list)
        h_all: List[float] = []
        for rec in club_records.values():
            mh = rec["metrics"]["category_h"]
            if mh["eligible"] and mh["pipeline_avg_rudolph_raw"] is not None:
                val = float(mh["pipeline_avg_rudolph_raw"])
                h_by_league[rec["league"]["code"]].append(val)
                h_all.append(val)
        h_global_prior = float(np.mean(h_all)) if h_all else 0.0

        w_share = float(self.cfg.youth_share_weight)
        w_rud = float(self.cfg.youth_rudolph_weight)
        for rec in club_records.values():
            mh = rec["metrics"]["category_h"]
            if not mh["eligible"] or mh["pipeline_avg_rudolph_raw"] is None:
                continue
            lg_vals = h_by_league.get(rec["league"]["code"])
            prior_mean = float(np.mean(lg_vals)) if lg_vals else h_global_prior
            eb_rud = empirical_bayes_shrinkage(
                float(mh["pipeline_avg_rudolph_raw"]),
                int(mh["n"]),
                prior_mean,
                k=self.cfg.eb_shrinkage_k,
            )
            share_raw = float(mh["pipeline_share_raw"] or 0.0)
            share_wilson = float(mh["pipeline_share_wilson"] or 0.0)
            rud_norm_raw = min(1.0, max(0.0, float(mh["pipeline_avg_rudolph_raw"]) / rudolph_scale_max))
            rud_norm_eb = min(1.0, max(0.0, eb_rud / rudolph_scale_max))

            raw_comp = w_share * share_raw + w_rud * rud_norm_raw
            adj_comp = w_share * share_wilson + w_rud * rud_norm_eb
            mh["league_prior_mean"] = prior_mean
            mh["pipeline_avg_rudolph_eb"] = eb_rud
            mh["raw_value"] = raw_comp
            mh["ci_lower_bound"] = adj_comp
            mh["ranking_score"] = adj_comp

    # ------------------------------------------------------------------
    # Kart Seçimi (En Az 1, En Fazla 2; Eşitlikte Yüksek n Kazanır)
    # ------------------------------------------------------------------
    def _assign_club_cards(self, rec: Dict[str, Any], meet_info: MeetInfo) -> None:
        if not rec["eligible_for_ranking"]:
            summary = self._build_summary_card(rec, meet_info)
            rec["primary_card"] = summary
            rec["achievement_cards"] = [summary]
            return

        # Kural 5: Her kulüp için uygun tüm kategorilerde LİGİ İÇİNDEKİ yüzdelik dilimi hesapla
        league_candidates: List[Tuple[float, int, str, Dict[str, Any]]] = []
        national_fallback: List[Tuple[float, int, str, Dict[str, Any]]] = []

        for cat_key in ALL_RANKED_CATEGORIES:
            m = rec["metrics"][cat_key]
            if not m["eligible"] or not m["has_positive_signal"]:
                continue
            lg_rk = m["rankings"].get("lig_bazli") or {}
            nat_rk = m["rankings"].get("turkiye_genel") or {}
            sample_n = int(m["n"])

            if lg_rk.get("rank_available"):
                league_candidates.append(
                    (
                        float(lg_rk["percentile"]),
                        sample_n,
                        cat_key,
                        {"scope": "lig_bazli", "scope_label": rec["league"]["name"], **lg_rk},
                    )
                )
            elif nat_rk.get("rank_available"):
                national_fallback.append(
                    (
                        float(nat_rk["percentile"]),
                        sample_n,
                        cat_key,
                        {"scope": "turkiye_genel", "scope_label": "Yarış Geneli", **nat_rk},
                    )
                )

        pool = league_candidates if league_candidates else national_fallback
        if not pool:
            # Hiçbir kategoride `rank_available=True` yoksa sahte sıralama kartı üretme -> Takım Özeti
            summary = self._build_summary_card(rec, meet_info)
            rec["primary_card"] = summary
            rec["achievement_cards"] = [summary]
            return

        # En yüksek yüzdelik dilim; eşitlikte örneklem büyüklüğü (n) yüksek olan kazanır
        pool.sort(key=lambda item: (-item[0], -item[1], item[2]))

        max_cards = max(1, min(2, int(self.cfg.max_cards_per_club)))
        selected_items = [pool[0]]
        if max_cards >= 2 and len(pool) >= 2:
            second = pool[1]
            # İkinci kart yalnızca lig/kırılım içi üst yarıda veya güçlü pozisyonda ise eklenir
            if second[0] >= 65.0 or (second[3].get("rank") is not None and second[3]["rank"] <= 3):
                selected_items.append(second)

        cards = [
            self._build_achievement_card(rec, meet_info, cat_key, scope_info)
            for _pct, _n, cat_key, scope_info in selected_items
        ]
        rec["primary_card"] = cards[0]
        rec["achievement_cards"] = cards

    def _build_achievement_card(
        self,
        rec: Dict[str, Any],
        meet_info: MeetInfo,
        cat_key: str,
        highlight_rank: Dict[str, Any],
    ) -> Dict[str, Any]:
        meta = CATEGORY_META[cat_key]
        m = rec["metrics"][cat_key]
        raw_val = m["raw_value"]
        ci_val = m["ci_lower_bound"]
        sample_n = int(m["n"])

        # Gösterim metinleri (yuvarlama YALNIZCA burada gösterim amaçlı yapılır;
        # istatistiksel terimler antrenör, sporcu ve veliler için sade Türkçeyle sunulur)
        if cat_key == "category_a":
            hero_val_str = f"%{raw_val * 100.0:.1f}" if raw_val is not None else "—"
            ci_str = f"Adil Sıra Puanı: %{ci_val * 100.0:.1f}" if ci_val is not None else "—"
            hero_sub = (
                f"{sample_n} sporcunun {m['pb_improved_starts']}/{m['pb_comparable_starts']} yarışında yeni rekor kırıldı "
                f"(her sporcu eşit ağırlık)"
            )
            secondary = [
                {"label": "Adil Sıra Puanı", "value": f"%{ci_val * 100.0:.1f}" if ci_val is not None else "—"},
                {"label": "Rekor Kırılan", "value": f"{m['pb_improved_starts']}/{m['pb_comparable_starts']}"},
                {"label": "Sporcu Sayısı", "value": str(sample_n)},
            ]
        elif cat_key == "category_b":
            if m.get("model_c_applied"):
                idx_raw = max(1.0, min(99.0, 50.0 + 40.0 * raw_val)) if raw_val is not None else None
                idx_ci = max(1.0, min(99.0, 50.0 + 40.0 * ci_val)) if ci_val is not None else None
                hero_val_str = f"{idx_raw:.1f}" if idx_raw is not None else "—"
                ci_str = (
                    f"Adil Gelişim Puanı: {idx_ci:.1f} / 100 (50 = normal)"
                    if idx_ci is not None
                    else "—"
                )
                hero_sub = f"Yaşıtlarına göre gelişim puanı ({sample_n} sporcu · 50 = normal)"
                rel_val = m.get("mean_reliability")
                rel_pct = f"%{rel_val * 100.0:.0f}" if rel_val is not None else "—"
                secondary = [
                    {"label": "Adil Puan", "value": f"{idx_ci:.1f}" if idx_ci is not None else "—"},
                    {"label": "Veri Güveni", "value": rel_pct},
                    {"label": "Sporcu", "value": str(sample_n)},
                ]
            else:
                sign = "+" if (raw_val is not None and raw_val > 0) else ""
                hero_val_str = f"{sign}{raw_val:.2f}" if raw_val is not None else "—"
                eb_sign = "+" if (ci_val is not None and ci_val > 0) else ""
                ci_str = f"Adil Artış: {eb_sign}{ci_val:.2f} puan" if ci_val is not None else "—"
                hero_sub = f"Son 1 yıla göre ortalama puan artışı ({sample_n} sporcu)"
                mid_stat = {
                    "label": "Şimdi / 1 Yıl",
                    "value": (
                        f"{m['matched_meet_avg_rudolph']:.1f} / {m['baseline_180d_avg_rudolph']:.1f}"
                        if m.get("matched_meet_avg_rudolph") is not None
                        else "—"
                    ),
                }
                secondary = [
                    {"label": "Adil Artış", "value": f"{eb_sign}{ci_val:.2f}" if ci_val is not None else "—"},
                    mid_stat,
                    {"label": "Sporcu Sayısı", "value": str(sample_n)},
                ]
        elif cat_key == "category_c":
            hero_val_str = f"%{raw_val * 100.0:.1f}" if raw_val is not None else "—"
            ci_str = f"Adil Sıra Puanı: %{ci_val * 100.0:.1f}" if ci_val is not None else "—"
            hero_sub = (
                f"{m['eligible_z_starts']} yarışın {m['surprise_starts']} tanesinde beklenenden çok daha hızlı yüzüldü"
            )
            secondary = [
                {"label": "Adil Sıra Puanı", "value": f"%{ci_val * 100.0:.1f}" if ci_val is not None else "—"},
                {"label": "En İyi Çıkış", "value": f"+{m['max_z_score']:.1f}σ" if m["max_z_score"] is not None else "—"},
                {"label": "Yarış Sayısı", "value": str(sample_n)},
            ]
        elif cat_key == "category_d":
            hero_val_str = f"{raw_val * 100.0:.1f}" if raw_val is not None else "—"
            ci_str = f"Adil Sıra Puanı: {ci_val * 100.0:.1f} / 100" if ci_val is not None else "—"
            hero_sub = (
                f"Takım dengesi %{m['depth_inverse_gini'] * 100.0:.0f} · "
                f"Diskalifiyesiz yarış %{(1.0 - m['dsq_rate']) * 100.0:.1f} ({m['scoring_athletes']} sporcu)"
            )
            secondary = [
                {"label": "Takım Dengesi", "value": f"%{m['depth_inverse_gini'] * 100.0:.0f}" if m["depth_inverse_gini"] is not None else "—"},
                {"label": "Temiz Yarış", "value": f"%{m['technical_stability_wilson'] * 100.0:.1f}" if m["technical_stability_wilson"] is not None else "—"},
                {"label": "Sporcu Sayısı", "value": str(sample_n)},
            ]
        elif cat_key == "category_e":
            hero_val_str = f"%{raw_val * 100.0:.1f}" if raw_val is not None else "—"
            ci_str = f"Adil Sıra Puanı: %{ci_val * 100.0:.1f}" if ci_val is not None else "—"
            hero_sub = f"{m['started_starts']} yarışın {m['converted_starts']} tanesinde baraj geçildi veya finale kalındı"
            secondary = [
                {"label": "Adil Sıra Puanı", "value": f"%{ci_val * 100.0:.1f}" if ci_val is not None else "—"},
                {"label": "Geçen Yarış", "value": str(m["converted_starts"])},
                {"label": "Toplam Yarış", "value": str(sample_n)},
            ]
        else:  # category_h
            hero_val_str = f"{raw_val * 100.0:.1f}" if raw_val is not None else "—"
            ci_str = f"Adil Sıra Puanı: {ci_val * 100.0:.1f} / 100" if ci_val is not None else "—"
            if m.get("is_single_age_meet"):
                hero_sub = (
                    f"İlk kez yarışan sporcu payı %{m['pipeline_share_raw'] * 100.0:.1f} · "
                    f"Ort. puan {m['pipeline_avg_rudolph_raw']:.1f}"
                )
            else:
                hero_sub = (
                    f"Genç ve yeni sporcu payı %{m['pipeline_share_raw'] * 100.0:.1f} · "
                    f"Ort. puan {m['pipeline_avg_rudolph_raw']:.1f}"
                )
            secondary = [
                {"label": "Genç Payı", "value": f"%{m['pipeline_share_raw'] * 100.0:.1f}"},
                {"label": "Ort. Puan", "value": f"{m['pipeline_avg_rudolph_eb']:.1f}" if m["pipeline_avg_rudolph_eb"] is not None else "—"},
                {"label": "Genç Sporcu", "value": str(sample_n)},
            ]

        plain_exp = self._resolve_plain_explanation(cat_key, m)
        league_basis_txt = str(rec.get("league_basis") or "")

        footnote = build_methodology_footnote(
            rec["league"]["name"],
            eligible_for_ranking=True,
            n_starts=rec["valid_starts"],
            percentile=highlight_rank.get("percentile"),
            computed_date=self.computed_date,
            min_valid_starts=self.cfg.min_valid_starts,
            league_basis=league_basis_txt,
        )

        return {
            "card_type": "achievement",
            "category": cat_key,
            "category_code": meta["code"],
            "badge": meta["badge"],
            "title": meta["title"],
            "subtitle": meta["subtitle"],
            "plain_explanation": plain_exp,
            "club_id": rec["club_id"],
            "club_name": rec["club_name"],
            "province": rec["province"],
            "league": rec["league"],
            "league_basis": league_basis_txt,
            "meet": {
                "id": meet_info.meet_id,
                "name": meet_info.name,
                "city": meet_info.city,
                "start_date": meet_info.start_date,
                "course": meet_info.course,
                "course_label": meet_info.course_label,
            },
            "hero_metric": {
                "label": meta["primary_metric_label"],
                "value": hero_val_str,
                "ci_display": ci_str,
                "subtitle": hero_sub,
            },
            "transparency": {
                "percentile": highlight_rank.get("percentile"),
                "n": sample_n,
                "n_label": meta["n_label"],
                "valid_starts": rec["valid_starts"],
                "scope": highlight_rank["scope"],
                "scope_label": highlight_rank["scope_label"],
                "raw_value": raw_val,
                "ci_lower_bound": ci_val,
                "adjustment_method": m["adjustment_method"],
                "league_basis": league_basis_txt,
                "computed_at": self.computed_date,
                "model_c_applied": bool(m.get("model_c_applied")),
                "mean_reliability": m.get("mean_reliability"),
                "cal1_pred_mean": m.get("cal1_pred_mean"),
                "club_engine_ci": m.get("club_engine_ci"),
            },
            "highlight_rank": highlight_rank,
            "rankings": m["rankings"],
            "secondary_stats": secondary,
            "medals_info": rec["team_summary"]["medals_info"],
            "methodology_footnote": footnote["full_text"],
            "methodology_footnote_lines": footnote,
        }

    def _build_summary_card(
        self,
        rec: Dict[str, Any],
        meet_info: MeetInfo,
    ) -> Dict[str, Any]:
        meta = CATEGORY_META["club_summary"]
        ts = rec["team_summary"]

        pb_str = (
            f"%{ts['pb_rate_raw'] * 100.0:.1f} ({ts['pb_improved_starts']}/{ts['pb_comparable_starts']})"
            if ts["pb_rate_raw"] is not None
            else f"İlk Yarış: {ts['debutant_starts']}"
        )
        rud_str = f"{ts['avg_rudolph_raw']:.1f}" if ts["avg_rudolph_raw"] is not None else "—"
        clean_str = (
            f"%{ts['clean_start_rate_raw'] * 100.0:.1f}"
            if ts["clean_start_rate_raw"] is not None
            else "—"
        )
        secondary = [
            {"label": "Katılan Sporcu", "value": str(ts["meet_athletes"])},
            {"label": "Kişisel Rekor (PB)", "value": pb_str},
            {"label": f"Ort. {ts['score_system'].split()[0]}", "value": rud_str},
            {"label": "Diskalifiyesiz Yarış", "value": clean_str},
        ]

        league_basis_txt = str(rec.get("league_basis") or "")
        footnote = build_methodology_footnote(
            rec["league"]["name"],
            eligible_for_ranking=False,
            n_starts=ts["valid_starts"],
            percentile=None,
            computed_date=self.computed_date,
            min_valid_starts=self.cfg.min_valid_starts,
            league_basis=league_basis_txt,
        )

        return {
            "card_type": "club_summary",
            "category": "club_summary",
            "category_code": meta["code"],
            "badge": meta["badge"],
            "title": meta["title"],
            "subtitle": meta["subtitle"],
            "plain_explanation": meta["plain_explanation"],
            "club_id": rec["club_id"],
            "club_name": rec["club_name"],
            "province": rec["province"],
            "league": rec["league"],
            "league_basis": league_basis_txt,
            "meet": {
                "id": meet_info.meet_id,
                "name": meet_info.name,
                "city": meet_info.city,
                "start_date": meet_info.start_date,
                "course": meet_info.course,
                "course_label": meet_info.course_label,
            },
            "hero_metric": {
                "label": "Geçerli Resmi Yarış",
                "value": str(ts["valid_starts"]),
                "ci_display": f"{ts['meet_athletes']} Sporcu · {ts['distinct_events']} Branş",
                "subtitle": (
                    f"{ts['pb_improved_starts']} kişisel rekor (PB) · "
                    f"{ts['debutant_starts']} ilk kez yüzülen branş · {ts['dsq_count']} DSQ"
                ),
            },
            "transparency": None,  # Sıralama/yüzdelik İÇERMEZ
            "highlight_rank": None,
            "rankings": None,
            "secondary_stats": secondary,
            "medals_info": ts["medals_info"],
            "methodology_footnote": footnote["full_text"],
            "methodology_footnote_lines": footnote,
        }

    @staticmethod
    def _build_leaderboards(
        sorted_clubs: Sequence[Dict[str, Any]],
        league_specs: Optional[Sequence[LeagueSpec]] = None,
    ) -> Dict[str, Any]:
        active_specs = list(league_specs) if league_specs is not None else list(LEAGUE_SPECS.values())
        boards: Dict[str, Any] = {}
        for cat_key in ALL_RANKED_CATEGORIES:
            cat_board: Dict[str, List[Dict[str, Any]]] = {"turkiye_genel": []}
            for spec in active_specs:
                cat_board[spec.code] = []

            nat_list = [
                c
                for c in sorted_clubs
                if c["metrics"][cat_key]["eligible"]
                and (c["metrics"][cat_key]["rankings"].get("turkiye_genel") or {}).get("rank_available")
            ]
            nat_list.sort(
                key=lambda c: (
                    c["metrics"][cat_key]["rankings"]["turkiye_genel"]["rank"],
                    -c["metrics"][cat_key]["n"],
                    c["club_name"],
                )
            )
            for c in nat_list[:10]:
                m = c["metrics"][cat_key]
                rk = m["rankings"]["turkiye_genel"]
                cat_board["turkiye_genel"].append(
                    {
                        "club_id": c["club_id"],
                        "club_name": c["club_name"],
                        "province": c["province"],
                        "league": c["league"]["name"],
                        "raw_value": m["raw_value"],
                        "ci_lower_bound": m["ci_lower_bound"],
                        "n": m["n"],
                        "rank": rk["rank"],
                        "percentile": rk["percentile"],
                    }
                )

            for spec in active_specs:
                lg_list = [
                    c
                    for c in sorted_clubs
                    if c["league"]["code"] == spec.code
                    and c["metrics"][cat_key]["eligible"]
                    and (c["metrics"][cat_key]["rankings"].get("lig_bazli") or {}).get("rank_available")
                ]
                lg_list.sort(
                    key=lambda c: (
                        c["metrics"][cat_key]["rankings"]["lig_bazli"]["rank"],
                        -c["metrics"][cat_key]["n"],
                        c["club_name"],
                    )
                )
                for c in lg_list[:5]:
                    m = c["metrics"][cat_key]
                    rk = m["rankings"]["lig_bazli"]
                    cat_board[spec.code].append(
                        {
                            "club_id": c["club_id"],
                            "club_name": c["club_name"],
                            "province": c["province"],
                            "raw_value": m["raw_value"],
                            "ci_lower_bound": m["ci_lower_bound"],
                            "n": m["n"],
                            "rank": rk["rank"],
                            "percentile": rk["percentile"],
                        }
                    )
            boards[cat_key] = cat_board
        return boards

    def _build_empty_report(
        self,
        meet_info: MeetInfo,
        schema_caps: Dict[str, bool],
    ) -> Dict[str, Any]:
        return {
            "meet": {
                "id": meet_info.meet_id,
                "name": meet_info.name,
                "city": meet_info.city,
                "start_date": meet_info.start_date,
                "end_date": meet_info.end_date,
                "course": meet_info.course,
                "course_label": meet_info.course_label,
                "age_scope": detect_meet_age_scope(meet_info.name, []),
                "score_system": "TR-Rudolph (0-100)",
                "league_basis": "",
                "computed_at": self.computed_date,
                "total_results": 0,
                "valid_starts": 0,
                "total_clubs": 0,
                "eligible_clubs": 0,
                "summary_only_clubs": 0,
                "mad_outlier_excluded_count": 0,
                "has_baraj_or_final_data": False,
            },
            "parameters": {
                "league_basis": "",
                "min_valid_starts": self.cfg.min_valid_starts,
                "min_rank_group_size": self.cfg.min_rank_group_size,
                "wilson_z": self.cfg.wilson_z,
                "eb_shrinkage_k": self.cfg.eb_shrinkage_k,
                "schema_capabilities": schema_caps,
            },
            "league_summary": {
                spec.code: {
                    "name": spec.name,
                    "range_label": spec.range_label,
                    "total_clubs": 0,
                    "eligible_clubs": 0,
                    "summary_only_clubs": 0,
                }
                for spec in LEAGUE_SPECS.values()
            },
            "metric_summaries": [],
            "clubs": [],
            "leaderboards": {},
        }

    # ------------------------------------------------------------------
    # Kulüp Tek-Kart Tüm Metrik Satırları + Müsabaka Geneli Metrik Özeti
    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_plain_explanation(
        cat_key: str,
        m: Optional[Dict[str, Any]] = None,
        age_scope: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Müsabakanın yaş sınırı varsa Kategori H açıklamasını yaş grubuna göre netleştirir."""
        meta = CATEGORY_META[cat_key]
        is_single = bool(
            (age_scope or {}).get("is_single_age")
            or (m or {}).get("is_single_age_meet")
        )

        if cat_key == "category_a" and m is not None and m.get("raw_value") is not None:
            return (
                f"Yarışa katılan {int(m['n'])} sporcu ortalama "
                f"%{float(m['raw_value']) * 100.0:.1f} oranında best time yaptı."
            )
        if cat_key == "category_b" and m is not None and m.get("raw_value") is not None:
            raw_b = float(m["raw_value"])
            sign_b = "+" if raw_b > 0 else ""
            if m.get("model_c_applied"):
                idx_b = max(1.0, min(99.0, 50.0 + 40.0 * raw_b))
                durum = (
                    "yaşıtlarından hızlı gelişiyor"
                    if raw_b >= 0.05
                    else ("normal gelişim çizgisinde" if raw_b >= -0.05 else "gelişim takibi gerektiriyor")
                )
                rel_b = m.get("mean_reliability")
                rel_txt = f" (veri güveni %{rel_b * 100.0:.0f})" if rel_b is not None else ""
                return (
                    f"Yarışa katılan {int(m['n'])} sporcu {durum}: "
                    f"gelişim puanı {idx_b:.1f}/100 (50 = normal){rel_txt}."
                )
            return (
                f"Yarışa katılan {int(m['n'])} sporcunun puanı son 1 yıldaki ortalamasına göre "
                f"ortalama {sign_b}{raw_b:.2f} puan değişti."
            )
        if cat_key == "category_h" and is_single:
            return (
                "Tek yaş grubundaki bu yarışta ilk kez yarışan sporcular "
                "takıma ne kadar katkı verdi?"
            )
        return meta["plain_explanation"]

    @staticmethod
    def _format_metric_display(cat_key: str, m: Dict[str, Any]) -> Tuple[str, str, str]:
        """(deger_metni, kisa_detay, adil_skor_metni) üçlüsünü döner."""
        raw = m.get("raw_value")
        ci = m.get("ci_lower_bound")
        if raw is None:
            return ("—", "", "")

        if cat_key == "category_a":
            val = f"%{raw * 100.0:.1f}"
            detail = f"{m['n']} sporcu · {m['pb_improved_starts']}/{m['pb_comparable_starts']} rekor"
            adj = f"Adil: %{ci * 100.0:.1f}" if ci is not None else ""
            return (val, detail, adj)
        if cat_key == "category_b":
            sign = "+" if raw > 0 else ""
            val = f"{sign}{raw:.2f}"
            detail = f"{m['n']} sporcu · 1 yıl kıyası"
            eb_sign = "+" if (ci is not None and ci > 0) else ""
            adj = f"Adil: {eb_sign}{ci:.2f}" if ci is not None else ""
            return (val, detail, adj)
        if cat_key == "category_c":
            val = f"%{raw * 100.0:.1f}"
            detail = f"{m['surprise_starts']}/{m['eligible_z_starts']} hızlı çıkış"
            adj = f"Adil: %{ci * 100.0:.1f}" if ci is not None else ""
            return (val, detail, adj)
        if cat_key == "category_d":
            val = f"{raw * 100.0:.1f}"
            d_pct = m["depth_inverse_gini"] * 100.0 if m.get("depth_inverse_gini") is not None else 0.0
            c_pct = (1.0 - float(m.get("dsq_rate") or 0.0)) * 100.0
            detail = f"Denge %{d_pct:.0f} · Temiz %{c_pct:.1f}"
            adj = f"Adil: {ci * 100.0:.1f}" if ci is not None else ""
            return (val, detail, adj)
        if cat_key == "category_e":
            val = f"%{raw * 100.0:.1f}"
            detail = f"{m['converted_starts']}/{m['started_starts']} baraj/final"
            adj = f"Adil: %{ci * 100.0:.1f}" if ci is not None else ""
            return (val, detail, adj)
        # category_h
        val = f"{raw * 100.0:.1f}"
        share = float(m.get("pipeline_share_raw") or 0.0) * 100.0
        rud = float(m.get("pipeline_avg_rudolph_raw") or 0.0)
        detail = f"Pay %{share:.0f} · Ort. {rud:.1f} puan"
        adj = f"Adil: {ci * 100.0:.1f}" if ci is not None else ""
        return (val, detail, adj)

    def _build_club_unified_metrics(
        self,
        rec: Dict[str, Any],
        *,
        age_scope: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Bir kulübün uygun tüm metriklerini tek kartta gösterilecek düzenli satır listesine çevirir."""
        featured_cats = {
            card["category"]
            for card in rec.get("achievement_cards", [])
            if card.get("card_type") == "achievement"
        }
        primary_cat = (
            rec["primary_card"]["category"]
            if rec.get("primary_card") and rec["primary_card"].get("card_type") == "achievement"
            else None
        )

        rows: List[Dict[str, Any]] = []
        for cat_key in ALL_RANKED_CATEGORIES:
            m = rec["metrics"][cat_key]
            if not m.get("eligible") or m.get("raw_value") is None:
                continue
            meta = CATEGORY_META[cat_key]
            val_str, detail_str, adj_str = self._format_metric_display(cat_key, m)
            rankings = m.get("rankings") or {}
            lg_rk = rankings.get("lig_bazli") or {}
            nat_rk = rankings.get("turkiye_genel") or {}
            il_rk = rankings.get("il_bazli") or {}

            # Gösterilecek öncelikli sıralama: kendi ligi (rank_available ise), yoksa Türkiye Geneli
            if lg_rk.get("rank_available"):
                active_rk = {"scope": "lig_bazli", "scope_label": rec["league"]["short_name"], **lg_rk}
            elif nat_rk.get("rank_available"):
                active_rk = {"scope": "turkiye_genel", "scope_label": "Yarış", **nat_rk}
            else:
                active_rk = {
                    "scope": "lig_bazli",
                    "scope_label": rec["league"]["short_name"],
                    "rank_available": False,
                    "reason": lg_rk.get("reason") or "Kırılımda 5 kulüpten az takım var.",
                    "rank": None,
                    "total_clubs": lg_rk.get("total_clubs", 0),
                    "percentile": None,
                }

            rows.append(
                {
                    "category": cat_key,
                    "code": meta["code"],
                    "title": meta["title"],
                    "plain_explanation": self._resolve_plain_explanation(
                        cat_key, m=m, age_scope=age_scope
                    ),
                    "value_display": val_str,
                    "detail_display": detail_str,
                    "adjusted_display": adj_str,
                    "n": int(m.get("n") or 0),
                    "raw_value": m.get("raw_value"),
                    "ci_lower_bound": m.get("ci_lower_bound"),
                    "is_primary": cat_key == primary_cat,
                    "is_featured": cat_key in featured_cats,
                    "active_rank": active_rk,
                    "rankings": {
                        "turkiye_genel": nat_rk,
                        "lig_bazli": lg_rk,
                        "il_bazli": il_rk,
                    },
                }
            )

        # Önce birincil kart metriği, sonra lig yüzdeliğine göre en güçlüler
        rows.sort(
            key=lambda r: (
                0 if r["is_primary"] else (1 if r["is_featured"] else 2),
                -(
                    float(r["active_rank"]["percentile"])
                    if r["active_rank"].get("rank_available")
                    and r["active_rank"].get("percentile") is not None
                    else -1.0
                ),
                r["code"],
            )
        )
        return rows

    def _build_meet_metric_summaries(
        self,
        sorted_clubs: Sequence[Dict[str, Any]],
        *,
        meet_distinct_events: int,
        meet_has_baraj_or_final: bool,
        age_scope: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Her metrik (A–I) için yarışın genel özetini ve lider kulübünü üretir."""
        summaries: List[Dict[str, Any]] = []
        is_age_restricted = bool((age_scope or {}).get("is_age_restricted"))
        age_lbl = str((age_scope or {}).get("label") or "").strip()

        for cat_key in ALL_RANKED_CATEGORIES:
            meta = CATEGORY_META[cat_key]
            elig = [
                c
                for c in sorted_clubs
                if c["metrics"][cat_key].get("eligible")
                and c["metrics"][cat_key].get("raw_value") is not None
            ]
            if cat_key == "category_e" and not meet_has_baraj_or_final:
                continue
            if not elig:
                continue

            # Lider kulüp (Türkiye geneli rank_available=True olan en yüksek #1)
            ranked_nat = [
                c
                for c in elig
                if (c["metrics"][cat_key].get("rankings", {}).get("turkiye_genel") or {}).get(
                    "rank_available"
                )
            ]
            leader_obj: Optional[Dict[str, Any]] = None
            if ranked_nat:
                best_club = min(
                    ranked_nat,
                    key=lambda c: (
                        c["metrics"][cat_key]["rankings"]["turkiye_genel"]["rank"],
                        -int(c["metrics"][cat_key].get("n") or 0),
                        c["club_name"],
                    ),
                )
                b_val, b_det, _ = self._format_metric_display(
                    cat_key, best_club["metrics"][cat_key]
                )
                leader_obj = {
                    "club_id": best_club["club_id"],
                    "club_name": best_club["club_name"],
                    "league": best_club["league"]["short_name"],
                    "value_display": b_val,
                    "detail_display": b_det,
                }

            # Yarış geneli sade özet hesapları (yalnızca gerçek veriler, sahte yuvarlama yok)
            if cat_key == "category_a":
                vals = [float(c["metrics"]["category_a"]["raw_value"]) * 100.0 for c in elig]
                avg_pb = float(np.mean(vals))
                tot_imp = sum(int(c["metrics"]["category_a"]["pb_improved_starts"]) for c in elig)
                tot_comp = sum(int(c["metrics"]["category_a"]["pb_comparable_starts"]) for c in elig)
                headline = f"%{avg_pb:.1f}"
                summary_txt = (
                    f"Kulüplerde sporcu başına ortalama %{avg_pb:.1f} oranında rekor kırıldı "
                    f"({tot_imp}/{tot_comp} yarış)."
                )
            elif cat_key == "category_b":
                vals = [float(c["metrics"]["category_b"]["raw_value"]) for c in elig]
                avg_d = float(np.mean(vals))
                pos_cnt = sum(1 for v in vals if v > 0)
                sign = "+" if avg_d > 0 else ""
                headline = f"{sign}{avg_d:.2f} puan"
                summary_txt = (
                    f"{len(elig)} kulüpten {pos_cnt} tanesi son 1 yıl ortalamasının üstüne çıktı."
                )
            elif cat_key == "category_c":
                tot_surp = sum(int(c["metrics"]["category_c"]["surprise_starts"]) for c in elig)
                tot_z = sum(int(c["metrics"]["category_c"]["eligible_z_starts"]) for c in elig)
                overall = (tot_surp / tot_z) * 100.0 if tot_z > 0 else 0.0
                headline = f"%{overall:.1f}"
                summary_txt = f"{tot_z} yarışın {tot_surp} tanesinde beklenenden çok hızlı yüzüldü."
            elif cat_key == "category_d":
                depths = [
                    float(c["metrics"]["category_d"]["depth_inverse_gini"])
                    for c in elig
                    if c["metrics"]["category_d"].get("depth_inverse_gini") is not None
                ]
                tot_dsq = sum(int(c["metrics"]["category_d"]["dsq_count"]) for c in elig)
                tot_st = sum(int(c["metrics"]["category_d"]["started_starts"]) for c in elig)
                avg_depth = float(np.mean(depths)) * 100.0 if depths else 0.0
                clean_pct = ((tot_st - tot_dsq) / tot_st) * 100.0 if tot_st > 0 else 100.0
                headline = f"%{avg_depth:.0f} denge"
                summary_txt = f"Yarışların %{clean_pct:.1f}'i diskalifiyesiz bitti ({tot_dsq} DSQ)."
            elif cat_key == "category_e":
                tot_conv = sum(int(c["metrics"]["category_e"]["converted_starts"]) for c in elig)
                tot_st = sum(int(c["metrics"]["category_e"]["started_starts"]) for c in elig)
                overall = (tot_conv / tot_st) * 100.0 if tot_st > 0 else 0.0
                headline = f"%{overall:.1f}"
                summary_txt = f"{tot_st} yarışın {tot_conv} tanesinde baraj geçildi veya finale kalındı."
            else:  # category_h
                shares = [
                    float(c["metrics"]["category_h"]["pipeline_share_raw"] or 0.0) * 100.0
                    for c in elig
                ]
                ruds = [
                    float(c["metrics"]["category_h"]["pipeline_avg_rudolph_raw"] or 0.0)
                    for c in elig
                ]
                avg_sh = float(np.mean(shares))
                avg_r = float(np.mean(ruds))
                headline = f"%{avg_sh:.0f} pay"
                if (age_scope or {}).get("is_single_age"):
                    summary_txt = f"İlk kez yarışan sporcuların ortalama puanı {avg_r:.1f}."
                else:
                    summary_txt = f"Genç ve yeni sporcuların ortalama puanı {avg_r:.1f}."

            summaries.append(
                {
                    "category": cat_key,
                    "code": meta["code"],
                    "title": meta["title"],
                    "plain_explanation": self._resolve_plain_explanation(
                        cat_key, age_scope=age_scope
                    ),
                    "eligible_clubs": len(elig),
                    "headline_value": headline,
                    "summary_text": summary_txt,
                    "leader": leader_obj,
                }
            )
        return summaries
