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
- 8+1 Objektif Kategori (A–H + opsiyonel I); ham madalya sayısı asla ana metrik değildir.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
import pandas as pd

try:
    from scipy.stats import percentileofscore as _scipy_percentileofscore
except ImportError:  # pragma: no cover - scipy opsiyonel
    _scipy_percentileofscore = None

from analytics.schema_adapter import MeetInfo, SchemaFieldMapping, SwimmingSchemaAdapter
from mobile_api.utils import detect_course, map_result_status, map_stroke, seconds_to_cs
from sonuclar.rudolph_calc import compute_rudolph_points
from sonuclar.sqlite_tr import is_ferdi_club
from sonuclar.tr_score_calc import compute_tr_points_detail


MIN_VALID_STARTS: int = 8
MIN_RANK_GROUP_SIZE: int = 5
WILSON_Z_DEFAULT: float = 1.96
EB_SHRINKAGE_K_DEFAULT: float = 8.0

LEAGUE_BASIS_TEXT: str = (
    "Müsabaka tarihinden geriye 180 gün içinde en az 1 resmi startı olan, "
    "lisansı o tarihte geçerli sporcu sayısı"
)


@dataclass(frozen=True)
class EngineConfig:
    """Motorun tüm istatistiksel eşik ve ağırlık parametreleri (Django settings'ten okunabilir)."""

    min_valid_starts: int = MIN_VALID_STARTS
    min_rank_group_size: int = MIN_RANK_GROUP_SIZE
    min_baseline_athletes: int = 5
    min_depth_athletes: int = 5
    min_z_prior_races: int = 3
    z_lookback_races: int = 5
    z_threshold: float = 1.5
    mad_outlier_multiplier: float = 4.0
    wilson_z: float = WILSON_Z_DEFAULT
    eb_shrinkage_k: float = EB_SHRINKAGE_K_DEFAULT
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
        "subtitle": "Sporcuların kendi rekorunu kırma oranı",
        "plain_explanation": "Sporcular daha önce yüzdükleri yarışların kaçında kendi rekorunu kırdı?",
        "primary_metric_label": "Rekor Kırma Oranı",
        "n_label": "yarış",
    },
    "category_b": {
        "code": "B",
        "key": "category_b",
        "badge": "KATEGORİ B · PUAN YÜKSELİŞİ",
        "title": "Puan Yükselişi (TR-Rudolph)",
        "subtitle": "Son 6 aya göre ortalama puan artışı",
        "plain_explanation": "Sporcuların puanı son 6 aydaki kendi ortalamasına göre kaç puan arttı?",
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
    "category_f": {
        "code": "F",
        "key": "category_f",
        "badge": "KATEGORİ F · TAKIM KATILIMI",
        "title": "Takım Katılım Oranı",
        "subtitle": "Aktif sporcuların yarışa katılma oranı",
        "plain_explanation": "Kulübün son 6 ayda aktif sporcularının kaçı bu yarışa katıldı?",
        "primary_metric_label": "Katılım Oranı",
        "n_label": "aktif sporcu",
    },
    "category_g": {
        "code": "G",
        "key": "category_g",
        "badge": "KATEGORİ G · BRANŞ ÇEŞİTLİLİĞİ",
        "title": "Branş Çeşitliliği",
        "subtitle": "Farklı stil ve mesafelere dengeli katılım",
        "plain_explanation": "Kulüp tek bir stilde mi yarıştı, yoksa tüm branşlara dengeli mi yayıldı?",
        "primary_metric_label": "Çeşitlilik Puanı",
        "n_label": "geçerli yarış",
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
    "category_i": {
        "code": "I",
        "key": "category_i",
        "badge": "KATEGORİ I · KADRO DEVAMLILIĞI",
        "title": "Kadro Devamlılığı",
        "subtitle": "Önceki yarıştan bu yarışa devam oranı",
        "plain_explanation": "Bir önceki yarıştaki sporcuların kaçı bu yarışta da takımda yer aldı?",
        "primary_metric_label": "Devam Oranı",
        "n_label": "sporcu",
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
    "category_f",
    "category_g",
    "category_h",
    "category_i",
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
            f"Bu müsabakada yaş sınırı ({label}) vardır. Katılım oranı (F) ve kadro devamlılığı (I) "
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
    basis_txt = (league_basis or LEAGUE_BASIS_TEXT).strip()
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
        for key, grp in pairs.groupby(["course", "gender", "age_bucket", "stroke", "distance"]):
            if len(grp) < 10:
                continue
            mean_seasonal_sec = float(np.mean(grp["seasonal_diff"].to_numpy()))
            sig_sec = float(np.std(grp["sec_diff"].to_numpy(), ddof=1))
            if sig_sec > 0.0:
                c_k, g_k, a_k, st_k, d_k = key
                group_stats[(str(c_k), str(g_k), int(a_k), str(st_k), int(d_k))] = (
                    mean_seasonal_sec,
                    sig_sec,
                )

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

        # Son 5 temiz yarış
        recent = clean_pts[-self.cfg.z_lookback_races :]
        recent_times = np.asarray([p[1] for p in recent], dtype=np.float64)
        mean_recent = float(np.mean(recent_times))

        # Ortalama referans tarihten müsabaka tarihine geçen sezon oranı (180g = 1 sezon)
        if meet_date is not None:
            mean_days = float(np.mean([(meet_date - p[0]).days for p in recent]))
            season_frac = max(0.0, min(2.0, mean_days / 180.0))
        else:
            season_frac = 0.5

        if group_stat is not None:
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
            tr_pts: List[Optional[int]] = []
            dsv_pts: List[Optional[int]] = []
            for by, comp_age, g_norm, st, dist, sec, is_val in zip(
                work_df["birth_year"],
                work_df["computed_age"],
                work_df["gender_norm"],
                work_df["stroke"],
                work_df["distance"],
                work_df["time_sec_num"],
                work_df["is_valid_start"],
            ):
                age_val: Optional[int] = None
                if pd.notna(by) and int(by) > 1900 and meet_year is not None:
                    age_val = meet_year - int(by)
                elif pd.notna(comp_age) and int(comp_age) > 0:
                    age_val = int(comp_age)
                ages.append(age_val)

                if is_val and age_val is not None:
                    tr_p, dsv_p = self._compute_race_scores(
                        gender=g_norm,
                        age=age_val,
                        stroke=st,
                        distance=int(dist),
                        time_sec=float(sec),
                        course=meet_course,
                        ref_year=meet_year,
                        ref_month=meet_month,
                    )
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
            prev_meet_athletes_map = self.adapter.load_club_previous_meet_athletes(
                cur,
                unique_club_ids,
                meet_id,
                meet_date,
                window_days=self.cfg.baseline_days,
                min_prev_athletes=5,
                min_age=age_scope["min_age"],
                max_age=age_scope["max_age"],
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
        baseline_scores_by_athlete: Dict[int, List[float]] = defaultdict(list)
        athletes_with_any_prior_race: Set[int] = set()

        baseline_start = (
            (meet_date - timedelta(days=self.cfg.baseline_days)) if meet_date is not None else None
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
                        # ASSUMPTION: Yarıyıl (H1/H2) tablo kırılmasından doğan yapay negatif deltayı
                        # önlemek için 180g bazal dereceler müsabakanın yaş/yıl/ay cetveli (kendi havuz tipi) ile puanlanır.
                        ref_age = (
                            (meet_year - by_val)
                            if (meet_year is not None and by_val is not None and by_val > 1900)
                            else (int(row.computed_age) if pd.notna(row.computed_age) else None)
                        )
                        tr_p, dsv_p = self._compute_race_scores(
                            gender=g_use,
                            age=ref_age,
                            stroke=row.stroke,
                            distance=int(row.distance),
                            time_sec=sec_val,
                            course=row.course,
                            ref_year=meet_year or ev_date_obj.year,
                            ref_month=meet_month or ev_date_obj.month,
                        )
                        chosen_p = dsv_p if use_dsv_fallback else tr_p
                        if chosen_p is not None:
                            baseline_scores_by_athlete[aid].append(float(chosen_p))

        athlete_baseline_mean: Dict[int, float] = {
            aid: float(np.mean(vals)) for aid, vals in baseline_scores_by_athlete.items() if vals
        }

        # Yaş-branş sezonluk trend ve grup sigma'sı (Kategori C)
        group_seasonal_stats, global_seasonal_rel, global_rel_sigma = (
            self._estimate_age_event_seasonal_stats(hist_valid, athlete_meta)
        )

        # 6. Satır bazlı PB, debutant, Z-skoru ve MAD aykırı değer hesabı
        running_pb = dict(prior_pb_map)
        is_comparable_pb: List[bool] = []
        is_debutant_start: List[bool] = []
        is_pb_improved: List[bool] = []
        pb_improvement_pct: List[Optional[float]] = []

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
                pb_improvement_pct.append(None)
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
                    imp_pct = ((prev_pb - sec) / prev_pb) * 100.0
                    is_pb_improved.append(True)
                    pb_improvement_pct.append(imp_pct)
                    running_pb[ev_key] = sec
                else:
                    is_pb_improved.append(False)
                    pb_improvement_pct.append(None)
            else:
                is_comparable_pb.append(False)
                is_debutant_start.append(True)
                is_pb_improved.append(False)
                pb_improvement_pct.append(None)

            # Kategori C: Son 5 temiz yarış (min 3) + yaş-branş trendi + MAD filtresi
            prior_pts = prior_history_series.get(ev_key)
            if prior_pts:
                g_key = row.gender_norm or "U"
                a_bucket = self._age_bucket(row.age if pd.notna(row.age) else None)
                g_stat = group_seasonal_stats.get((meet_course, g_key, a_bucket, st, dist))
                eval_res, excl_cnt = self._evaluate_surprise_start(
                    prior_points=prior_pts,
                    meet_date=meet_date,
                    actual_sec=sec,
                    group_stat=g_stat,
                    global_seasonal_rel=global_seasonal_rel,
                    global_rel_sigma=global_rel_sigma,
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
        work_df["pb_improvement_pct"] = pb_improvement_pct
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
            active_league_basis: str = LEAGUE_BASIS_TEXT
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

            # --- Kategori A: Gelişim İvmesi ---
            pb_comp = int(valid_df["is_comparable_pb"].sum())
            debutant_starts = int(valid_df["is_debutant_start"].sum())
            pb_imp = int(valid_df["is_pb_improved"].sum())
            pb_rate = (pb_imp / pb_comp) if pb_comp > 0 else None
            pb_wilson = (
                wilson_lower_bound(pb_imp, pb_comp, z=self.cfg.wilson_z) if pb_comp > 0 else None
            )
            imp_vals = valid_df.loc[valid_df["is_pb_improved"], "pb_improvement_pct"].dropna()
            avg_imp_pct = float(imp_vals.mean()) if not imp_vals.empty else 0.0
            cat_a_eligible = meets_min_valid and pb_comp >= self.cfg.min_valid_starts

            cat_a = {
                "eligible": cat_a_eligible,
                "has_positive_signal": pb_imp > 0,
                "n": pb_comp,
                "raw_value": pb_rate,
                "ci_lower_bound": pb_wilson,
                "ranking_score": pb_wilson if cat_a_eligible else None,
                "tie_breaker": avg_imp_pct,
                "adjustment_method": f"Wilson alt güven sınırı (z={self.cfg.wilson_z})",
                "pb_improved_starts": pb_imp,
                "pb_comparable_starts": pb_comp,
                "debutant_starts": debutant_starts,
                "avg_improvement_pct": avg_imp_pct if pb_imp > 0 else None,
                "rankings": {},
            }

            # --- Kategori B: ΔRudolph (sporcu başına tek değer, bazalı olmayan dışarıda, n >= 5) ---
            scored_df = valid_df[valid_df["rudolph_score"].notna()]
            all_meet_avg_rudolph = (
                float(scored_df["rudolph_score"].mean()) if not scored_df.empty else None
            )
            per_athlete_deltas: List[float] = []
            per_athlete_meet_means: List[float] = []
            per_athlete_base_means: List[float] = []
            excluded_no_baseline_athletes = 0

            for aid_val, ath_grp in scored_df.groupby("athlete_id"):
                base_val = athlete_baseline_mean.get(int(aid_val))
                if base_val is None:
                    excluded_no_baseline_athletes += 1
                    continue
                m_mean = float(ath_grp["rudolph_score"].mean())
                per_athlete_meet_means.append(m_mean)
                per_athlete_base_means.append(base_val)
                per_athlete_deltas.append(m_mean - base_val)

            matched_athletes_b = len(per_athlete_deltas)
            raw_delta_b = (
                float(np.mean(per_athlete_deltas)) if matched_athletes_b > 0 else None
            )
            cat_b_eligible = (
                meets_min_valid and matched_athletes_b >= self.cfg.min_baseline_athletes
            )
            cat_b = {
                "eligible": cat_b_eligible,
                "has_positive_signal": raw_delta_b is not None and raw_delta_b > 0.0,
                "n": matched_athletes_b,
                "raw_value": raw_delta_b,
                "ci_lower_bound": None,  # 2. geçişte Empirical-Bayes shrinkage ile doldurulur
                "ranking_score": None,
                "tie_breaker": float(np.mean(per_athlete_meet_means)) if per_athlete_meet_means else 0.0,
                "adjustment_method": f"Empirical-Bayes shrinkage (k={self.cfg.eb_shrinkage_k})",
                "league_prior_mean": None,
                "eb_shrinkage_k": self.cfg.eb_shrinkage_k,
                "matched_meet_avg_rudolph": (
                    float(np.mean(per_athlete_meet_means)) if per_athlete_meet_means else None
                ),
                "baseline_180d_avg_rudolph": (
                    float(np.mean(per_athlete_base_means)) if per_athlete_base_means else None
                ),
                "excluded_no_baseline_athletes": excluded_no_baseline_athletes,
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

            # --- Kategori F: Katılım Genişliği (meet_athletes / yaşa uygun eligible_active_180d) ---
            part_rate = (meet_athletes / eligible_active_180d) if eligible_active_180d > 0 else None
            part_wilson = (
                wilson_lower_bound(meet_athletes, eligible_active_180d, z=self.cfg.wilson_z)
                if eligible_active_180d > 0
                else None
            )
            cat_f_eligible = meets_min_valid and eligible_active_180d > 0
            cat_f = {
                "eligible": cat_f_eligible,
                "has_positive_signal": meet_athletes > 0,
                "n": eligible_active_180d,
                "raw_value": part_rate,
                "ci_lower_bound": part_wilson,
                "ranking_score": part_wilson if cat_f_eligible else None,
                "tie_breaker": float(meet_athletes),
                "adjustment_method": f"Wilson alt güven sınırı (z={self.cfg.wilson_z})",
                "meet_athletes": meet_athletes,
                "eligible_active_athletes_180d": eligible_active_180d,
                "active_athletes_180d": active_180d,
                "age_scope_label": age_scope["label"],
                "is_age_restricted": age_scope["is_age_restricted"],
                "rankings": {},
            }

            # --- Kategori G: Branş Çeşitliliği (Normalize Shannon Entropisi, 0–1) ---
            ev_counts = valid_df.groupby(["stroke", "distance"]).size().tolist()
            distinct_club_events = len(ev_counts)
            # ASSUMPTION: Entropi, müsabakada yüzülen toplam farklı (stil, mesafe) sayısına (K_meet) normalize edilir.
            norm_entropy = compute_normalized_shannon_entropy(ev_counts, meet_distinct_events)
            cat_g_eligible = meets_min_valid and norm_entropy is not None
            cat_g = {
                "eligible": cat_g_eligible,
                "has_positive_signal": norm_entropy is not None and norm_entropy > 0.0,
                "n": valid_starts,
                "raw_value": norm_entropy,
                "ci_lower_bound": norm_entropy,  # Deterministik dağılım ölçüsü (güven aralığı yok)
                "ranking_score": norm_entropy if cat_g_eligible else None,
                "tie_breaker": float(distinct_club_events),
                "adjustment_method": "Normalize Shannon Entropisi (H / ln(K_müsabaka))",
                "distinct_club_events": distinct_club_events,
                "meet_distinct_events": meet_distinct_events,
                "rankings": {},
            }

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

            # --- Kategori I (Opsiyonel): Sezonluk Sürdürülebilirlik (Retention — yaş-uygun sporcular) ---
            prev_info = prev_meet_athletes_map.get(cid_int)
            if prev_info is not None:
                prev_ev_id, prev_ath_set = prev_info
                retained_cnt = len(prev_ath_set & meet_athletes_set)
                prev_cnt = len(prev_ath_set)
                ret_rate = retained_cnt / prev_cnt if prev_cnt > 0 else None
                ret_wilson = wilson_lower_bound(retained_cnt, prev_cnt, z=self.cfg.wilson_z)
                cat_i_eligible = meets_min_valid and prev_cnt >= 5
            else:
                prev_ev_id = None
                retained_cnt = 0
                prev_cnt = 0
                ret_rate = None
                ret_wilson = None
                cat_i_eligible = False

            cat_i = {
                "available": prev_info is not None,
                "eligible": cat_i_eligible,
                "has_positive_signal": retained_cnt > 0,
                "n": prev_cnt,
                "raw_value": ret_rate,
                "ci_lower_bound": ret_wilson,
                "ranking_score": ret_wilson if cat_i_eligible else None,
                "tie_breaker": float(retained_cnt),
                "adjustment_method": f"Wilson alt güven sınırı (z={self.cfg.wilson_z})",
                "previous_meet_id": prev_ev_id,
                "previous_meet_athletes": prev_cnt,
                "retained_athletes": retained_cnt,
                "age_scope_label": age_scope["label"],
                "is_age_restricted": age_scope["is_age_restricted"],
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

            club_records[cid_int] = {
                "club_id": cid_int,
                "club_name": club_name,
                "province": province,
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
                    "category_f": cat_f,
                    "category_g": cat_g,
                    "category_h": cat_h,
                    "category_i": cat_i,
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
    # Empirical-Bayes Shrinkage (Ortalama Tipi Metrikler: Kategori B & H)
    # ------------------------------------------------------------------
    def _apply_empirical_bayes_shrinkage(
        self,
        club_records: Dict[int, Dict[str, Any]],
        *,
        rudolph_scale_max: float,
    ) -> None:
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
            lg_vals = b_by_league.get(rec["league"]["code"])
            prior_mean = float(np.mean(lg_vals)) if lg_vals else b_global_prior
            eb_val = empirical_bayes_shrinkage(
                float(mb["raw_value"]),
                int(mb["n"]),
                prior_mean,
                k=self.cfg.eb_shrinkage_k,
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
                        {"scope": "turkiye_genel", "scope_label": "Türkiye Genel", **nat_rk},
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
                f"{m['pb_comparable_starts']} yarışın {m['pb_improved_starts']} tanesinde yeni rekor kırıldı "
                f"({m['debutant_starts']} ilk yarış)"
            )
            imp_str = (
                f"-%{m['avg_improvement_pct']:.2f}" if m["avg_improvement_pct"] is not None else "—"
            )
            secondary = [
                {"label": "Adil Sıra Puanı", "value": f"%{ci_val * 100.0:.1f}" if ci_val is not None else "—"},
                {"label": "Ort. Hızlanma", "value": imp_str},
                {"label": "Yarış Sayısı", "value": str(sample_n)},
            ]
        elif cat_key == "category_b":
            sign = "+" if (raw_val is not None and raw_val > 0) else ""
            hero_val_str = f"{sign}{raw_val:.2f}" if raw_val is not None else "—"
            eb_sign = "+" if (ci_val is not None and ci_val > 0) else ""
            ci_str = f"Adil Artış: {eb_sign}{ci_val:.2f} puan" if ci_val is not None else "—"
            hero_sub = f"Son 6 aya göre ortalama puan artışı ({sample_n} sporcu)"
            secondary = [
                {"label": "Adil Artış", "value": f"{eb_sign}{ci_val:.2f}" if ci_val is not None else "—"},
                {
                    "label": "Şimdi / 6 Ay",
                    "value": (
                        f"{m['matched_meet_avg_rudolph']:.1f} / {m['baseline_180d_avg_rudolph']:.1f}"
                        if m["matched_meet_avg_rudolph"] is not None
                        else "—"
                    ),
                },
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
        elif cat_key == "category_f":
            hero_val_str = f"%{raw_val * 100.0:.1f}" if raw_val is not None else "—"
            ci_str = f"Adil Sıra Puanı: %{ci_val * 100.0:.1f}" if ci_val is not None else "—"
            elig_cnt = int(m.get("eligible_active_athletes_180d") or m["active_athletes_180d"])
            age_lbl = str(m.get("age_scope_label") or "").strip()
            if m.get("is_age_restricted") and age_lbl:
                hero_sub = (
                    f"{age_lbl} grubundaki {elig_cnt} aktif sporcudan "
                    f"{m['meet_athletes']} tanesi bu yarışta suya girdi"
                )
            else:
                hero_sub = f"{elig_cnt} aktif sporcudan {m['meet_athletes']} tanesi bu yarışta suya girdi"
            secondary = [
                {"label": "Adil Sıra Puanı", "value": f"%{ci_val * 100.0:.1f}" if ci_val is not None else "—"},
                {"label": "Katılan", "value": str(m["meet_athletes"])},
                {"label": "Yaşa Uygun", "value": str(elig_cnt)},
            ]
        elif cat_key == "category_g":
            hero_val_str = f"%{raw_val * 100.0:.1f}" if raw_val is not None else "—"
            ci_str = f"{m['meet_distinct_events']} branşın {m['distinct_club_events']} tanesinde yarışıldı"
            hero_sub = "Farklı stil ve mesafelere dengeli dağılım puanı"
            secondary = [
                {"label": "Kulüp Branşı", "value": str(m["distinct_club_events"])},
                {"label": "Toplam Branş", "value": str(m["meet_distinct_events"])},
                {"label": "Geçerli Yarış", "value": str(sample_n)},
            ]
        elif cat_key == "category_h":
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
        else:  # category_i
            hero_val_str = f"%{raw_val * 100.0:.1f}" if raw_val is not None else "—"
            ci_str = f"Adil Sıra Puanı: %{ci_val * 100.0:.1f}" if ci_val is not None else "—"
            age_lbl = str(m.get("age_scope_label") or "").strip()
            if m.get("is_age_restricted") and age_lbl:
                hero_sub = (
                    f"{age_lbl} grubunda önceki yarıştaki {m['previous_meet_athletes']} sporcudan "
                    f"{m['retained_athletes']} tanesi devam etti"
                )
            else:
                hero_sub = f"Önceki yarıştaki {m['previous_meet_athletes']} sporcudan {m['retained_athletes']} tanesi devam etti"
            secondary = [
                {"label": "Adil Sıra Puanı", "value": f"%{ci_val * 100.0:.1f}" if ci_val is not None else "—"},
                {"label": "Devam Eden", "value": str(m["retained_athletes"])},
                {"label": "Önceki Kadro", "value": str(sample_n)},
            ]

        plain_exp = self._resolve_plain_explanation(cat_key, m)
        league_basis_txt = str(rec.get("league_basis") or LEAGUE_BASIS_TEXT)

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

        league_basis_txt = str(rec.get("league_basis") or LEAGUE_BASIS_TEXT)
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
                "league_basis": LEAGUE_BASIS_TEXT,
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
                "league_basis": LEAGUE_BASIS_TEXT,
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
        """Müsabakanın yaş sınırı varsa F, H, I açıklamalarını yaş grubuna göre netleştirir."""
        meta = CATEGORY_META[cat_key]
        is_restricted = bool(
            (age_scope or {}).get("is_age_restricted")
            or (m or {}).get("is_age_restricted")
        )
        is_single = bool(
            (age_scope or {}).get("is_single_age")
            or (m or {}).get("is_single_age_meet")
        )
        age_lbl = str(
            (age_scope or {}).get("label")
            or (m or {}).get("age_scope_label")
            or ""
        ).strip()

        if cat_key == "category_f" and is_restricted and age_lbl:
            return (
                f"Kulübün bu yarışın yaş sınırına ({age_lbl}) uyan aktif "
                f"sporcularının kaçı bu yarışa katıldı?"
            )
        if cat_key == "category_h" and is_single:
            return (
                "Tek yaş grubundaki bu yarışta ilk kez yarışan sporcular "
                "takıma ne kadar katkı verdi?"
            )
        if cat_key == "category_i" and is_restricted and age_lbl:
            return (
                f"Bu yaş grubundaki ({age_lbl}) bir önceki yarıştaki sporcuların "
                f"kaçı bu yarışta da takımda yer aldı?"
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
            detail = f"{m['pb_improved_starts']}/{m['pb_comparable_starts']} yarışta rekor"
            adj = f"Adil: %{ci * 100.0:.1f}" if ci is not None else ""
            return (val, detail, adj)
        if cat_key == "category_b":
            sign = "+" if raw > 0 else ""
            val = f"{sign}{raw:.2f}"
            detail = f"{m['n']} sporcu · 6 ay kıyası"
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
        if cat_key == "category_f":
            val = f"%{raw * 100.0:.1f}"
            elig_cnt = int(m.get("eligible_active_athletes_180d") or m["active_athletes_180d"])
            age_lbl = str(m.get("age_scope_label") or "").strip()
            if m.get("is_age_restricted") and age_lbl:
                detail = f"{m['meet_athletes']}/{elig_cnt} uygun sporcu ({age_lbl})"
            else:
                detail = f"{m['meet_athletes']}/{elig_cnt} aktif sporcu"
            adj = f"Adil: %{ci * 100.0:.1f}" if ci is not None else ""
            return (val, detail, adj)
        if cat_key == "category_g":
            val = f"%{raw * 100.0:.1f}"
            detail = f"{m['distinct_club_events']}/{m['meet_distinct_events']} branş"
            return (val, detail, "")
        if cat_key == "category_h":
            val = f"{raw * 100.0:.1f}"
            share = float(m.get("pipeline_share_raw") or 0.0) * 100.0
            rud = float(m.get("pipeline_avg_rudolph_raw") or 0.0)
            detail = f"Pay %{share:.0f} · Ort. {rud:.1f} puan"
            adj = f"Adil: {ci * 100.0:.1f}" if ci is not None else ""
            return (val, detail, adj)
        # category_i
        val = f"%{raw * 100.0:.1f}"
        age_lbl = str(m.get("age_scope_label") or "").strip()
        if m.get("is_age_restricted") and age_lbl:
            detail = f"{m['retained_athletes']}/{m['previous_meet_athletes']} sporcu ({age_lbl})"
        else:
            detail = f"{m['retained_athletes']}/{m['previous_meet_athletes']} sporcu devam"
        adj = f"Adil: %{ci * 100.0:.1f}" if ci is not None else ""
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
                active_rk = {"scope": "turkiye_genel", "scope_label": "Türkiye", **nat_rk}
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
                tot_imp = sum(int(c["metrics"]["category_a"]["pb_improved_starts"]) for c in elig)
                tot_comp = sum(int(c["metrics"]["category_a"]["pb_comparable_starts"]) for c in elig)
                overall = (tot_imp / tot_comp) * 100.0 if tot_comp > 0 else 0.0
                headline = f"%{overall:.1f}"
                summary_txt = f"{tot_comp} yarışın {tot_imp} tanesinde yeni kişisel rekor kırıldı."
            elif cat_key == "category_b":
                vals = [float(c["metrics"]["category_b"]["raw_value"]) for c in elig]
                avg_d = float(np.mean(vals))
                pos_cnt = sum(1 for v in vals if v > 0)
                sign = "+" if avg_d > 0 else ""
                headline = f"{sign}{avg_d:.2f} puan"
                summary_txt = (
                    f"{len(elig)} kulüpten {pos_cnt} tanesi son 6 ay ortalamasının üstüne çıktı."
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
            elif cat_key == "category_f":
                tot_m = sum(int(c["metrics"]["category_f"]["meet_athletes"]) for c in elig)
                tot_a = sum(
                    int(
                        c["metrics"]["category_f"].get("eligible_active_athletes_180d")
                        or c["metrics"]["category_f"]["active_athletes_180d"]
                    )
                    for c in elig
                )
                overall = (tot_m / tot_a) * 100.0 if tot_a > 0 else 0.0
                headline = f"%{overall:.1f}"
                if is_age_restricted and age_lbl:
                    summary_txt = (
                        f"{age_lbl} grubundaki {tot_a} aktif sporcudan {tot_m} tanesi bu yarışa katıldı."
                    )
                else:
                    summary_txt = f"Aktif {tot_a} sporcudan {tot_m} tanesi bu müsabakaya katıldı."
            elif cat_key == "category_g":
                vals = [float(c["metrics"]["category_g"]["raw_value"]) * 100.0 for c in elig]
                avg_div = float(np.mean(vals))
                headline = f"%{avg_div:.1f}"
                summary_txt = (
                    f"Müsabakada {meet_distinct_events} farklı branş yüzüldü; kulüp ortalaması %{avg_div:.1f}."
                )
            elif cat_key == "category_h":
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
            else:  # category_i
                tot_ret = sum(int(c["metrics"]["category_i"]["retained_athletes"]) for c in elig)
                tot_prev = sum(int(c["metrics"]["category_i"]["previous_meet_athletes"]) for c in elig)
                overall = (tot_ret / tot_prev) * 100.0 if tot_prev > 0 else 0.0
                headline = f"%{overall:.1f}"
                if is_age_restricted and age_lbl:
                    summary_txt = (
                        f"{age_lbl} grubunda önceki yarıştaki {tot_prev} sporcudan "
                        f"{tot_ret} tanesi devam etti."
                    )
                else:
                    summary_txt = f"Önceki yarıştaki {tot_prev} sporcudan {tot_ret} tanesi devam etti."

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
