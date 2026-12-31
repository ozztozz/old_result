# -*- coding: utf-8 -*-
"""
tyf_perf_engine/services/predict_service.py
===========================================
Thread-safe Singleton tahmin, CQR belirsizlik bandı, SHAP açıklama ve
14-17 Nisan 2027 Milli Takım Seçmesi hedef merdiveni servisi.

Kurallar:
- Mevcut final üretim modeli (LGBM_Huber P1_P2_Core 63 öznitelik + CQR p10/p50/p90)
  değiştirilmeden ve yeniden eğitilmeden doğrudan yüklenir.
- `baraj_kurallari` / `gap_to_milli_takim` modele girdi olarak verilmez;
  yalnızca Sporcu Profili "Hedef Basamakları" (goal_ladder) katmanında kullanılır.
"""

from __future__ import annotations

import json
import math
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import lightgbm as lgb
import numpy as np
import pandas as pd
import shap

from ..features.base_loader import map_stroke, normalize_gender
from ..features.config import DB_PATH, OLYMPIC_EVENTS, REF_DIR, ROOT_DIR
from .tier_classifier import classify_tier_from_z, get_next_tier_goal

FEAT_DIR = ROOT_DIR / "output" / "features"
FINAL_DIR = ROOT_DIR / "output" / "models" / "final"
V3_DIR = ROOT_DIR / "tyf_perf_engine" / "artifacts" / "v3"
V4_DIR = ROOT_DIR / "tyf_perf_engine" / "artifacts" / "v4"
V5_PB_DIR = ROOT_DIR / "tyf_perf_engine" / "artifacts" / "v5_pb"
V5_PB_CAL_DIR = ROOT_DIR / "tyf_perf_engine" / "artifacts" / "v5_pb_cal"
V3_EXTRA_COLS: List[str] = [
    "peer_first_time_delta_z",
    "is_first_attempt_in_branch",
    "is_major_meet",
]
V5_PB_EXTRA_COLS: List[str] = [
    "races_since_pb",
    "last3_vs_pb_spread",
    "last3_pb_gap_trend",
    "pb_decay_weight",
    "pb_x_races_since",
    "pb_x_gap_trend",
    "pb_x_last3_gap",
]
V5_PB_CAL_EXTRA_COLS: List[str] = V5_PB_EXTRA_COLS + [
    "same_yr_prev_races",
    "days_since_jan1",
]
SAME_BRANCH_Z_COLS: List[str] = [
    "son_3_medyan",
    "pb_z_12m",
    "pb_z_24m",
    "pb_z_observed_history",
    "top3_mean_z_prev",
    "club_median_z_12m_prev",
    "province_median_z_12m_prev",
    "field_strength_median_z_prev",
]
IM_RATIO_400_BY_AGE: Dict[str, float] = {
    "<12": 1.0877,
    "12-13": 1.1060,
    "14-15": 1.1188,
    "16+": 1.1261,
    "default": 1.1106,
}

FEATURE_TR_LABELS: Dict[str, str] = {
    "pb_z_observed_history": "Tarihsel en iyi derecesi (PB)",
    "pb_z_12m": "Son 12 aydaki en iyi derecesi",
    "pb_z_24m": "Son 24 aydaki en iyi derecesi",
    "son_3_medyan": "Son 3 yarıştaki güncel formu",
    "top3_mean_z_prev": "Kariyerdeki en iyi 3 yarış ortalaması",
    "age_exact": "Yaş ve biyolojik gelişim eğrisi",
    "puberty_window_weight": "Ergenlik gelişim penceresi etkisi",
    "club_median_z_12m_prev": "Kulüp antrenman ortamı seviyesi",
    "province_median_z_12m_prev": "İl geneli rekabet ortamı",
    "last_vs_pb_z_prev": "Son yarışının kendi PB'sine yakınlığı",
    "neighbor_distance_z_prev": "Aynı stildeki komşu mesafe seviyesi",
    "gap_to_p05": "Elit %5 tavanına olan mesafesi",
    "days_since_season_start": "Sezon içi dönem ilerlemesi",
    "days_since_pb": "Son PB'den bu yana geçen süre",
    "days_gap_before_race": "Yarış öncesi dinlenme/ara süresi",
    "slope_z_6m": "Son 6 aylık gelişim ivmesi",
    "slope_z_12m": "Son 12 aylık gelişim trendi",
    "z_volatilite_son_6": "Son yarışlardaki istikrar düzeyi",
    "branch_share_12m": "Branş odaklanma oranı",
    "z_rel_to_best_branch": "Ana branşına göre seviye farkı",
    "dayaniklilik_katsayisi_100_50": "100m/50m dayanıklılık katsayısı",
    "dayaniklilik_katsayisi_200_100": "200m/100m dayanıklılık katsayısı",
    "dayaniklilik_katsayisi_400_200": "400m/200m dayanıklılık katsayısı",
    "pb_distance_mean_son_5": "Son 5 yarışın PB'ye ortalama uzaklığı",
    "is_home_province": "Ev sahibi il avantajı/etkisi",
    "musabaka_seviyesi_num": "Müsabaka seviyesi (İl/Bölge/Ulusal)",
    "field_strength_median_z_prev": "Başlangıç listesindeki rakip gücü",
    "is_first_attempt": "Bu branştaki ilk resmi denemesi",
    "is_history_left_censored": "Uzun süreli geçmiş veri derinliği",
    "history_coverage_years": "Sistemdeki yarış geçmişi süresi",
    "history_coverage_days": "Sistemdeki yarış geçmişi süresi (gün)",
    "month_sin": "Mevsimsel takvim etkisi",
    "month_cos": "Mevsimsel takvim etkisi",
    "season_phase": "Sezon içi dönem fazı",
    "season_race_seq": "Sezon içi yarış sırası",
    "is_summer_peak_window": "Yaz zirve müsabaka dönemi",
    "is_club_transfer_prev": "Kulüp değişikliği geçmişi",
    "days_in_current_club": "Mevcut kulüpteki süresi",
    "okul_mu": "Okul/kulüp takımı bağlamı",
    "cross_stroke_breadth_12m": "Farklı stillerdeki yarış çeşitliliği",
    "best_other_stroke_z_prev": "Diğer stillerdeki en iyi seviyesi",
    "best_distance_log": "En güçlü olduğu mesafe profili",
    "national_race_share_12m": "Ulusal seviye müsabaka oranı",
    "pb_improvement_count_12m": "Son 12 aydaki PB geliştirme sayısı",
    "pb_improvement_velocity": "Kişisel rekor geliştirme hızı",
    "season_best_vs_pb": "Sezon en iyisinin kariyer PB'sine yakınlığı",
    "acceleration_z_3m": "Son 3 aylık gelişim ivmelenmesi",
    "deceleration_score": "Son dönem yavaşlama/yorgunluk sinyali",
    "growth_consistency": "Gelişim istikrarı oranı",
    "positive_trend_streak": "Art arda gelişim serisi",
    "negative_trend_streak": "Art arda gerileme serisi",
    "is_negative_shock_prev": "Son yarıştaki ani form düşüşü",
    "cinsiyet_num": "Cinsiyet normu etkisi",
    "cinsiyet_x_age_exact": "Cinsiyet ve yaş gelişim etkileşimi",
    "cinsiyet_x_puberty_window_weight": "Cinsiyet ve ergenlik fazı etkileşimi",
    "z_sprint_minus_endurance": "Sürat ve dayanıklılık dengesi",
    "branch_race_count_12m": "Son 12 aydaki branş yarış sayısı",
    "trend_r2": "Gelişim trendinin tutarlılık düzeyi",
    "months_since_growth": "Son PB gelişiminden bu yana geçen süre",
    "athlete_tier_prev": "Sporcunun mevcut seviye dilimi",
    "club_n_athletes_12m": "Kulüpteki aktif sporcu yoğunluğu",
    "peer_first_time_delta_z": "Benzer sporcu ilk deneme referansı",
    "is_first_attempt_in_branch": "Bu branşta ilk resmi deneme",
    "is_major_meet": "Büyük seçme / final yarışı etkisi",
    "races_since_pb": "Son PB'den sonraki yarış sayısı",
    "last3_vs_pb_spread": "Son 3 yarışın PB'ye göre dalgalanması",
    "last3_pb_gap_trend": "Son 3 yarışta PB farkı değişim yönü",
    "pb_decay_weight": "Zamanla sönümlenen tarihsel PB etkisi",
    "pb_x_races_since": "Tarihsel en iyi derecesi (PB) ve sonrasındaki yarış sıklığı",
    "pb_x_gap_trend": "Son form trendiyle dengelenmiş PB etkisi",
    "pb_x_last3_gap": "Son 3 yarış farkıyla dengelenmiş PB etkisi",
    "same_yr_prev_races": "Bu yıl içindeki önceki yarış sayısı",
    "days_since_jan1": "Yıl içi yarış dönemi olgunluğu",
}

FEATURE_GROUP_MAP: Dict[str, str] = {
    "age_exact": "Yaş Gelişimi",
    "puberty_window_weight": "Yaş Gelişimi",
    "cinsiyet_num": "Yaş Gelişimi",
    "cinsiyet_x_age_exact": "Yaş Gelişimi",
    "cinsiyet_x_puberty_window_weight": "Yaş Gelişimi",
    "pb_z_observed_history": "Kişisel En İyi Derece (PB)",
    "pb_z_12m": "Kişisel En İyi Derece (PB)",
    "pb_z_24m": "Kişisel En İyi Derece (PB)",
    "top3_mean_z_prev": "Kişisel En İyi Derece (PB)",
    "season_best_vs_pb": "Kişisel En İyi Derece (PB)",
    "gap_to_p05": "Kişisel En İyi Derece (PB)",
    "athlete_tier_prev": "Kişisel En İyi Derece (PB)",
    "days_since_pb": "Kişisel En İyi Derece (PB)",
    "races_since_pb": "Kişisel En İyi Derece (PB)",
    "pb_decay_weight": "Kişisel En İyi Derece (PB)",
    "pb_x_races_since": "Kişisel En İyi Derece (PB)",
    "pb_x_gap_trend": "Kişisel En İyi Derece (PB)",
    "pb_x_last3_gap": "Kişisel En İyi Derece (PB)",
    "last_vs_pb_z_prev": "Kişisel En İyi Derece (PB)",
    "pb_distance_mean_son_5": "Kişisel En İyi Derece (PB)",
    "son_3_medyan": "Güncel Form (Son Yarışlar)",
    "last3_vs_pb_spread": "Güncel Form (Son Yarışlar)",
    "last3_pb_gap_trend": "Güncel Form (Son Yarışlar)",
    "z_volatilite_son_6": "Güncel Form (Son Yarışlar)",
    "is_negative_shock_prev": "Güncel Form (Son Yarışlar)",
    "deceleration_score": "Güncel Form (Son Yarışlar)",
    "z_rel_to_best_branch": "Güncel Form (Son Yarışlar)",
    "neighbor_distance_z_prev": "Güncel Form (Son Yarışlar)",
    "best_other_stroke_z_prev": "Güncel Form (Son Yarışlar)",
    "best_distance_log": "Güncel Form (Son Yarışlar)",
    "z_sprint_minus_endurance": "Güncel Form (Son Yarışlar)",
    "dayaniklilik_katsayisi_100_50": "Güncel Form (Son Yarışlar)",
    "dayaniklilik_katsayisi_200_100": "Güncel Form (Son Yarışlar)",
    "dayaniklilik_katsayisi_400_200": "Güncel Form (Son Yarışlar)",
    "slope_z_6m": "Gelişim İvmesi (12 Ay)",
    "slope_z_12m": "Gelişim İvmesi (12 Ay)",
    "acceleration_z_3m": "Gelişim İvmesi (12 Ay)",
    "trend_r2": "Gelişim İvmesi (12 Ay)",
    "growth_consistency": "Gelişim İvmesi (12 Ay)",
    "positive_trend_streak": "Gelişim İvmesi (12 Ay)",
    "negative_trend_streak": "Gelişim İvmesi (12 Ay)",
    "pb_improvement_count_12m": "Gelişim İvmesi (12 Ay)",
    "pb_improvement_velocity": "Gelişim İvmesi (12 Ay)",
    "months_since_growth": "Gelişim İvmesi (12 Ay)",
    "days_gap_before_race": "Yarış Sıklığı & Dinlenme",
    "branch_race_count_12m": "Yarış Sıklığı & Dinlenme",
    "branch_share_12m": "Yarış Sıklığı & Dinlenme",
    "season_race_seq": "Yarış Sıklığı & Dinlenme",
    "days_since_season_start": "Yarış Sıklığı & Dinlenme",
    "same_yr_prev_races": "Yarış Sıklığı & Dinlenme",
    "days_since_jan1": "Yarış Sıklığı & Dinlenme",
    "season_phase": "Yarış Sıklığı & Dinlenme",
    "month_sin": "Yarış Sıklığı & Dinlenme",
    "month_cos": "Yarış Sıklığı & Dinlenme",
    "is_summer_peak_window": "Yarış Sıklığı & Dinlenme",
    "cross_stroke_breadth_12m": "Yarış Sıklığı & Dinlenme",
    "is_first_attempt": "Yarış Sıklığı & Dinlenme",
    "is_history_left_censored": "Yarış Sıklığı & Dinlenme",
    "history_coverage_years": "Yarış Sıklığı & Dinlenme",
    "history_coverage_days": "Yarış Sıklığı & Dinlenme",
    "club_median_z_12m_prev": "Kulüp & Müsabaka Ortamı",
    "province_median_z_12m_prev": "Kulüp & Müsabaka Ortamı",
    "is_home_province": "Kulüp & Müsabaka Ortamı",
    "musabaka_seviyesi_num": "Kulüp & Müsabaka Ortamı",
    "field_strength_median_z_prev": "Kulüp & Müsabaka Ortamı",
    "is_club_transfer_prev": "Kulüp & Müsabaka Ortamı",
    "days_in_current_club": "Kulüp & Müsabaka Ortamı",
    "okul_mu": "Kulüp & Müsabaka Ortamı",
    "national_race_share_12m": "Kulüp & Müsabaka Ortamı",
    "club_n_athletes_12m": "Kulüp & Müsabaka Ortamı",
    "peer_first_time_delta_z": "Güncel Form (Son Yarışlar)",
    "is_first_attempt_in_branch": "Yarış Sıklığı & Dinlenme",
    "is_major_meet": "Kulüp & Müsabaka Ortamı",
}


def load_active_milli_baraj_map(db_path: Path = DB_PATH) -> Dict[Tuple[str, str, int, int], Tuple[float, float, str]]:
    """
    14-17 Nisan 2027 Milli Takım Seçmesi (belge_id = 6 veya event_id = 827) için
    50m (LCM) barajlarını (cinsiyet, stil, mesafe, age_int) -> (sure_saniye, log_perf, milli_source)
    olarak yükler.
    Öncelik: Katılım Barajı ('official_katilim') > Harcırah Barajı ('official_harcirah').
    """
    if not db_path.is_file():
        return {}
    db_uri = f"file:{db_path.resolve()}?mode=ro"
    conn = sqlite3.connect(db_uri, uri=True)
    try:
        bdf = pd.read_sql_query(
            """
            SELECT b.baraj_adi, b.baraj_turu, b.havuz, b.cinsiyet,
                   b.min_yas, b.max_yas, b.mesafe, b.stil, b.sure_saniye
            FROM baraj_kurallari b
            LEFT JOIN tyf_belgeler t ON t.id = b.belge_id
            WHERE b.havuz = '50m'
              AND b.sure_saniye > 0
              AND (b.belge_id = 6 OR b.event_id = 827)
            """,
            conn,
        )
    finally:
        conn.close()

    if bdf.empty:
        return {}

    bdf["cinsiyet_n"] = bdf["cinsiyet"].apply(normalize_gender)
    bdf["stil_n"] = bdf["stil"].apply(lambda s: map_stroke(s) if pd.notna(s) else None)
    bdf["mesafe_n"] = pd.to_numeric(bdf["mesafe"], errors="coerce")
    bdf = bdf[
        bdf["cinsiyet_n"].isin(["M", "F"])
        & bdf["stil_n"].isin(OLYMPIC_EVENTS.keys())
        & bdf["mesafe_n"].notna()
    ].copy()
    bdf["mesafe_n"] = bdf["mesafe_n"].astype(int)

    is_katilim = bdf["baraj_turu"].astype(str).str.contains("Katılım", case=False)
    bdf["prio"] = np.where(is_katilim, 0, 1)
    bdf["milli_src"] = np.where(is_katilim, "official_katilim", "official_harcirah")
    bdf = bdf.sort_values(["prio", "sure_saniye"])

    out: Dict[Tuple[str, str, int, int], Tuple[float, float, str]] = {}
    for r in bdf.itertuples(index=False):
        a_min = int(r.min_yas) if pd.notna(r.min_yas) else 7
        a_max = int(r.max_yas) if pd.notna(r.max_yas) else 20
        sec = float(r.sure_saniye)
        lp = float(-np.log(sec))
        msrc = str(r.milli_src)
        for age_i in range(max(7, a_min), min(20, a_max) + 1):
            key = (str(r.cinsiyet_n), str(r.stil_n), int(r.mesafe_n), age_i)
            if key not in out:
                out[key] = (sec, lp, msrc)
    return out


def load_active_milli_target_year(db_path: Path = DB_PATH) -> int:
    """Aktif seçme belgesinin (belge_id=6 / event_id=827) hedef yılını okur; yoksa 2027 döner."""
    if not db_path.is_file():
        return 2027
    db_uri = f"file:{db_path.resolve()}?mode=ro"
    conn = sqlite3.connect(db_uri, uri=True)
    try:
        cur = conn.execute(
            """
            SELECT COALESCE(t.baslangic_tarihi, e.yaris_tarihi_baslangic)
            FROM baraj_kurallari b
            LEFT JOIN tyf_belgeler t ON t.id = b.belge_id
            LEFT JOIN events e ON e.id = b.event_id
            WHERE b.havuz = '50m' AND b.sure_saniye > 0
              AND (b.belge_id = 6 OR b.event_id = 827)
            LIMIT 1
            """
        )
        row = cur.fetchone()
        if row and row[0]:
            ts = pd.to_datetime(row[0], errors="coerce")
            if pd.notna(ts):
                return int(ts.year)
    finally:
        conn.close()
    return 2027


def load_athlete_birth_years(db_path: Path = DB_PATH) -> Dict[int, int]:
    """sporcular tablosundan sporcu_id -> dogum_yili haritasını salt-okunur yükler."""
    if not db_path.is_file():
        return {}
    db_uri = f"file:{db_path.resolve()}?mode=ro"
    conn = sqlite3.connect(db_uri, uri=True)
    try:
        df = pd.read_sql_query(
            "SELECT id, dogum_yili FROM sporcular WHERE dogum_yili IS NOT NULL",
            conn,
        )
    finally:
        conn.close()
    out: Dict[int, int] = {}
    for r in df.itertuples(index=False):
        try:
            by = int(r.dogum_yili)
            if 1970 <= by <= 2025:
                out[int(r.id)] = by
        except (TypeError, ValueError):
            continue
    return out


class TyfPredictService:
    """Thread-safe Singleton tahmin ve sporcu profil servisi."""

    _instance: Optional["TyfPredictService"] = None
    _lock: threading.Lock = threading.Lock()

    def __init__(self) -> None:
        meta = json.loads((FINAL_DIR / "best_model_metadata.json").read_text(encoding="utf-8"))

        self.feature_cols: List[str] = list(meta["selected_features"]) + V3_EXTRA_COLS + V5_PB_CAL_EXTRA_COLS
        v5_cal_res_path = V5_PB_CAL_DIR / "v5_pb_cal_results.json"
        if v5_cal_res_path.is_file():
            v5_cal_res = json.loads(v5_cal_res_path.read_text(encoding="utf-8"))
            self.val_cqr_delta: float = float(v5_cal_res.get("delta_v5_pb_cal", 0.04144))
        else:
            self.val_cqr_delta = 0.04144

        # 75 öznitelikli v5_pb_cal üretim modelleri (v4 ve v5_pb dosyaları _backup_* altında korunur)
        self.huber_model = lgb.Booster(model_file=str(V5_PB_CAL_DIR / "lgbm_huber_v5_pb_cal.txt"))
        self.q10_model = lgb.Booster(model_file=str(V5_PB_CAL_DIR / "lgbm_q10_v5_pb_cal.txt"))
        self.q50_model = lgb.Booster(model_file=str(V5_PB_CAL_DIR / "lgbm_q50_v5_pb_cal.txt"))
        self.q90_model = lgb.Booster(model_file=str(V5_PB_CAL_DIR / "lgbm_q90_v5_pb_cal.txt"))
        self.explainer = shap.TreeExplainer(self.huber_model)

        lut_path = V3_DIR / "peer_first_time_delta_z_lut.json"
        self.peer_lut: Dict[str, Dict[str, float]] = (
            json.loads(lut_path.read_text(encoding="utf-8"))
            if lut_path.is_file()
            else {}
        )

        # Yaş bandı bazlı seçilim ofsetleri (z_adj_age) ve genel (11-18) ofsetler
        ab_pq = V4_DIR / "selection_bias_offset_ageband.parquet"
        self.ageband_offset_map: Dict[Tuple[str, str, int], float] = {}
        if ab_pq.is_file():
            for r in pd.read_parquet(ab_pq).itertuples(index=False):
                self.ageband_offset_map[(str(r.age_band), str(r.stil), int(r.mesafe))] = float(r.shrunk_offset)

        gl_pq = V4_DIR / "selection_bias_offset_table.parquet"
        self.global_offset_map: Dict[Tuple[str, int], float] = {}
        if gl_pq.is_file():
            for r in pd.read_parquet(gl_pq).itertuples(index=False):
                self.global_offset_map[(str(r.stil), int(r.mesafe))] = float(r.median_paired_diff)

        # v3_adj Referans dağılımı (+ fallback milli_takim_sec için eski referans)
        ref_v1_pq = REF_DIR / "reference_distribution_50m_7_20.parquet"
        ref_v1_csv = REF_DIR / "reference_distribution_50m_7_20.csv"
        ref_v1_df = pd.read_parquet(ref_v1_pq) if ref_v1_pq.is_file() else pd.read_csv(ref_v1_csv)
        v1_milli_map: Dict[Tuple[str, int, str, int], Tuple[Any, Any]] = {}
        for r in ref_v1_df.to_dict("records"):
            k1 = (str(r["cinsiyet"]), int(r["age_int"]), str(r["stil"]), int(r["mesafe"]))
            v1_milli_map[k1] = (r.get("milli_takim_sec"), r.get("milli_source", "top3_proxy"))

        ref_adj_pq = V4_DIR / "reference_distribution_50m_7_20_v3_adj.parquet"
        ref_df = pd.read_parquet(ref_adj_pq) if ref_adj_pq.is_file() else ref_v1_df
        self.ref_lookup: Dict[Tuple[str, int, str, int], Dict[str, Any]] = {}
        for r in ref_df.to_dict("records"):
            key = (str(r["cinsiyet"]), int(r["age_int"]), str(r["stil"]), int(r["mesafe"]))
            if "median_log_perf" not in r and "mu_log_perf" in r:
                r["median_log_perf"] = r["mu_log_perf"]
            for base_k, sec_k in (("p25", "p25_sec"), ("p10", "p10_sec"), ("p05", "p05_sec"), ("p01", "p01_sec")):
                if base_k not in r and sec_k in r:
                    r[base_k] = r[sec_k]
            if "milli_takim_sec" not in r:
                m_sec_fb, m_src_fb = v1_milli_map.get(key, (None, "top3_proxy"))
                if m_sec_fb is None and "top3_mean_log_perf" in r and pd.notna(r["top3_mean_log_perf"]):
                    m_sec_fb = round(float(np.exp(-float(r["top3_mean_log_perf"]))), 2)
                r["milli_takim_sec"] = m_sec_fb
                r["milli_source"] = m_src_fb
            self.ref_lookup[key] = r

        # Aktif 14-17 Nisan 2027 Milli Takım Seçmesi baraj haritası & sporcu doğum yılları
        self.active_milli_map = load_active_milli_baraj_map(DB_PATH)
        self.milli_target_year: int = load_active_milli_target_year(DB_PATH)
        self.athlete_birth_years: Dict[int, int] = load_athlete_birth_years(DB_PATH)

        # Sporcu profil & son yarış özellik indeksi (lazy-loaded veya warm-up ile RAM'de)
        self._athlete_latest_df: Optional[pd.DataFrame] = None
        self._athlete_index: Dict[int, pd.DataFrame] = {}
        self._peer_group_index: Dict[Tuple[str, int, str, int], Dict[str, np.ndarray]] = {}
        self._load_athlete_index()

    def _load_athlete_index(self) -> None:
        feat_pq = FEAT_DIR / "features_50m_7_20_full.parquet"
        if not feat_pq.is_file():
            return
        df = pd.read_parquet(feat_pq)
        df = df.sort_values(["sporcu_id", "event_date", "result_id"])
        self._athlete_latest_df = df
        for aid, grp in df.groupby("sporcu_id", sort=False):
            self._athlete_index[int(aid)] = grp

        # Dinamik benzer seviye yaşıt bandı için O(1) hücre indeksi: (cinsiyet, age_int, stil, mesafe)
        dt_days = (
            pd.to_datetime(df["event_date"], errors="coerce") - pd.Timestamp("1970-01-01")
        ).dt.days.fillna(-1).to_numpy(dtype=np.int32)
        cins_arr = df["cinsiyet"].astype(str).str.upper().to_numpy()
        age_arr = pd.to_numeric(df["age_int"], errors="coerce").fillna(-1).to_numpy(dtype=np.int32)
        stil_arr = df["stil"].astype(str).str.lower().to_numpy()
        dist_arr = pd.to_numeric(df["mesafe"], errors="coerce").fillna(-1).to_numpy(dtype=np.int32)
        sid_arr = df["sporcu_id"].to_numpy(dtype=np.int64)
        sec_arr = pd.to_numeric(df["derece_saniye"], errors="coerce").to_numpy(dtype=np.float32)
        z_arr = pd.to_numeric(df["z_perf_target"], errors="coerce").to_numpy(dtype=np.float32)

        tmp_df = pd.DataFrame({
            "c": cins_arr,
            "a": age_arr,
            "s": stil_arr,
            "d": dist_arr,
            "sid": sid_arr,
            "day": dt_days,
            "sec": sec_arr,
            "z": z_arr,
        })
        tmp_df = tmp_df[(tmp_df["a"] >= 7) & (tmp_df["a"] <= 20) & (tmp_df["day"] > 0) & np.isfinite(tmp_df["sec"]) & np.isfinite(tmp_df["z"])]
        for (ck, ak, sk, dk), g in tmp_df.groupby(["c", "a", "s", "d"], sort=False):
            c_norm = normalize_gender(str(ck)) or str(ck)
            self._peer_group_index[(c_norm, int(ak), str(sk), int(dk))] = {
                "sid": g["sid"].to_numpy(dtype=np.int64),
                "day": g["day"].to_numpy(dtype=np.int32),
                "sec": g["sec"].to_numpy(dtype=np.float32),
                "z": g["z"].to_numpy(dtype=np.float32),
            }

    @classmethod
    def get_instance(cls) -> "TyfPredictService":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @staticmethod
    def _safe_round(val: Any, digits: int = 3) -> Optional[float]:
        if val is None or pd.isna(val):
            return None
        fval = float(val)
        return round(fval, digits) if np.isfinite(fval) else None

    @staticmethod
    def _latest_non_null(df: pd.DataFrame, col: str) -> Any:
        if col not in df.columns or df.empty:
            return None
        s = df[col].dropna()
        return s.iloc[-1] if not s.empty else None

    @staticmethod
    def _get_dq_rate_pct(sporcu_id: int, stil_sel: str, mesafe_sel: int) -> Optional[float]:
        if not DB_PATH.is_file():
            return None
        db_uri = f"file:{DB_PATH.resolve()}?mode=ro"
        conn = sqlite3.connect(db_uri, uri=True)
        try:
            q = (
                "SELECT stil, zaman_kontrolu, sira, derece_saniye "
                "FROM yaris_sonuclari WHERE sporcu_id = ? AND mesafe = ?"
            )
            rdf = pd.read_sql_query(q, conn, params=(int(sporcu_id), int(mesafe_sel)))
        finally:
            conn.close()
        if rdf.empty:
            return None
        rdf["stil_n"] = rdf["stil"].apply(lambda s: map_stroke(s) if pd.notna(s) else None)
        rdf = rdf[rdf["stil_n"] == stil_sel]
        if rdf.empty:
            return None
        zk = rdf["zaman_kontrolu"].fillna("").astype(str).str.upper().str.strip()
        sira_str = rdf["sira"].fillna("").astype(str).str.lower()
        is_dq = zk.isin(["DSQ", "DISK"]) | sira_str.str.contains("disk", na=False)
        is_valid_or_finished = (
            zk.isin(["GEÇERLİ", "BERABERLİK", "DNF", "DSQ", "DISK", "TASNİF_DIŞI"])
            | (pd.to_numeric(rdf["derece_saniye"], errors="coerce").fillna(0) > 0)
        )
        total_n = int((is_valid_or_finished | is_dq).sum())
        if total_n <= 0:
            return None
        return round(100.0 * int(is_dq.sum()) / total_n, 1)

    def _build_development_signals(
        self,
        ath_df: pd.DataFrame,
        latest_row: pd.Series,
        cinsiyet: str,
        age_exact: float,
        slope_12m: Any,
        days_since_pb_val: Optional[int],
    ) -> Dict[str, Any]:
        c_norm = normalize_gender(cinsiyet) or str(cinsiyet).upper()
        if c_norm == "F":
            growth_window = 10.5 <= age_exact <= 13.5
        else:
            growth_window = 12.0 <= age_exact <= 15.5

        growth_note: Optional[str] = None
        if growth_window:
            slope_neg = pd.notna(slope_12m) and float(slope_12m) < -0.10
            pb_stale = days_since_pb_val is not None and days_since_pb_val > 240
            if slope_neg or pb_stale:
                growth_note = (
                    "Hızlı fiziksel değişim ve boy/kas kütlesi artışına bağlı geçici koordinasyon "
                    "dalgalanmaları veya performans platolarının sık görüldüğü bir yaş penceresindedir; "
                    "bu dönemde teknik süreklilik ve düzenli yarış takibi öne çıkar."
                )
            else:
                growth_note = (
                    "Hızlı fiziksel gelişim penceresindedir; mevcut gelişim ivmesini korurken "
                    "sakatlık önleyici temel antrenman ve teknik verimlilik önceliklidir."
                )

        r100_50 = latest_row.get("dayaniklilik_katsayisi_100_50")
        if pd.isna(r100_50):
            r100_50 = self._latest_non_null(ath_df, "dayaniklilik_katsayisi_100_50")
        r200_100 = latest_row.get("dayaniklilik_katsayisi_200_100")
        if pd.isna(r200_100):
            r200_100 = self._latest_non_null(ath_df, "dayaniklilik_katsayisi_200_100")

        return {
            "growth_phase_window": bool(growth_window),
            "growth_phase_note_tr": growth_note,
            "endurance_ratio_100_50": self._safe_round(r100_50, 3),
            "endurance_ratio_200_100": self._safe_round(r200_100, 3),
            "club_environment_z": self._safe_round(latest_row.get("club_median_z_12m_prev"), 3),
            "total_50m_races_all_branches": int(len(ath_df)),
        }

    def _build_branch_analysis(
        self,
        br_df: pd.DataFrame,
        latest_row: pd.Series,
        sporcu_id: int,
        stil_sel: str,
        mesafe_sel: int,
        cur_best_sec: float,
        days_since_pb_val: Optional[int],
        slope_12m: Any,
    ) -> Dict[str, Any]:
        last3_med = (
            round(float(br_df.tail(3)["derece_saniye"].median()), 2)
            if not br_df.empty
            else None
        )
        spread_5: Optional[float] = None
        if len(br_df) >= 2:
            s_val = float(br_df.tail(5)["derece_saniye"].std(ddof=1))
            if np.isfinite(s_val):
                spread_5 = round(s_val, 2)

        z_vol = latest_row.get("z_volatilite_son_6")
        cons_level: Optional[str] = None
        cons_label: Optional[str] = None
        cons_note: Optional[str] = None
        if pd.notna(z_vol) and np.isfinite(float(z_vol)):
            zv = float(z_vol)
            if zv <= 0.15:
                cons_level = "high"
            elif zv <= 0.35:
                cons_level = "medium"
            else:
                cons_level = "variable"
        elif spread_5 is not None and cur_best_sec > 0:
            cv = spread_5 / cur_best_sec
            if cv <= 0.015:
                cons_level = "high"
            elif cv <= 0.035:
                cons_level = "medium"
            else:
                cons_level = "variable"

        if cons_level == "high":
            cons_label = "Yüksek Tutarlılık"
            cons_note = "Son yarışlarında kendi performans bandına çok yakın, istikrarlı dereceler üretiyor."
        elif cons_level == "medium":
            cons_label = "Orta Tutarlılık"
            cons_note = "Son yarışlarında genel olarak dengeli bir seyir izlese de zaman zaman küçük dalgalanmalar görülüyor."
        elif cons_level == "variable":
            cons_label = "Değişken Seyir"
            cons_note = (
                "Yarıştan yarışa derece aralığı geniş seyrediyor; müsabaka rutini ve "
                "yarış öncesi hazırlık standardı bu bandı daraltmaya yardımcı olabilir."
            )

        delta_big: Optional[float] = None
        big_label: Optional[str] = None
        if not br_df.empty and "musabaka_seviyesi_num" in br_df.columns and "z_perf_target" in br_df.columns:
            big_mask = br_df["musabaka_seviyesi_num"].fillna(0) >= 1.0
            norm_mask = br_df["musabaka_seviyesi_num"].fillna(0) == 0.0
            if big_mask.any() and norm_mask.any():
                big_med = float(br_df.loc[big_mask, "z_perf_target"].median())
                norm_med = float(br_df.loc[norm_mask, "z_perf_target"].median())
                if np.isfinite(big_med) and np.isfinite(norm_med):
                    delta_big = round(big_med - norm_med, 3)
                    if delta_big > 0.08:
                        big_label = "Kritik Yarışlarda Yükselen"
                    elif delta_big < -0.08:
                        big_label = "Kritik Yarışlarda Baskı Altında"
                    else:
                        big_label = "Dengeli Müsabaka Tepkisi"

        return {
            "days_since_pb": days_since_pb_val,
            "slope_z_12m": self._safe_round(slope_12m, 3),
            "trend_r2": self._safe_round(latest_row.get("trend_r2"), 3),
            "last_3_median_seconds": last3_med,
            "branch_races_count": int(len(br_df)),
            "consistency": {
                "spread_sec_last5": spread_5,
                "level": cons_level,
                "label_tr": cons_label,
                "note_tr": cons_note,
            },
            "big_meet_response": {
                "delta_vs_normal_z": delta_big,
                "label_tr": big_label,
            },
            "dq_rate_pct": self._get_dq_rate_pct(sporcu_id, stil_sel, mesafe_sel),
            "field_strength_z": self._safe_round(latest_row.get("field_strength_median_z_prev"), 3),
        }

    @staticmethod
    def _parse_branch(branch: str) -> Tuple[str, int]:
        parts = str(branch).strip().lower().split("_")
        return parts[0], int(parts[1])

    def get_ref_cell(self, cinsiyet: str, age_int: int, branch: str) -> Optional[Dict[str, Any]]:
        stil, mesafe = self._parse_branch(branch)
        c_norm = normalize_gender(cinsiyet) or str(cinsiyet).upper()
        age_c = int(np.clip(int(age_int), 7, 20))
        return self.ref_lookup.get((c_norm, age_c, stil, mesafe))

    def z_to_seconds(self, z: float, cinsiyet: str, age_int: int, branch: str, is_adjusted_z: bool = True) -> Optional[float]:
        """Asimetrik ölçek kullanarak (z >= 0 -> scale_fast, z < 0 -> scale_slow) saniye dönüşümü yapar."""
        cell = self.get_ref_cell(cinsiyet, age_int, branch)
        if cell is None or not np.isfinite(z):
            return None
        z_raw = float(z)
        if is_adjusted_z:
            z_raw += float(cell.get("selection_bias_offset", 0.0) or 0.0)
        mu = float(cell["median_log_perf"])
        sc = float(cell["scale_fast"]) if z_raw >= 0.0 else float(cell["scale_slow"])
        lp = mu + z_raw * sc
        return round(float(np.exp(-lp)), 2)

    @staticmethod
    def _format_shap_tr(feat_name: str, shap_val: float) -> str:
        label = FEATURE_TR_LABELS.get(feat_name)
        if not label:
            label = "Performans geçmişi bağlamı"
        direction = "yukarı (hızlı yöne)" if shap_val > 0 else "aşağı (yavaş yöne)"
        return f"{label} tahmini {direction} çekiyor ({shap_val:+.2f} SD)."

    def predict_pre_race(
        self,
        features: Dict[str, Any],
        cinsiyet: str,
        age_int: int,
        branch: str,
        include_shap: bool = True,
    ) -> Dict[str, Any]:
        row_dict = {col: features.get(col, np.nan) for col in self.feature_cols}
        X_row = pd.DataFrame([row_dict], columns=self.feature_cols).astype(np.float64)

        z_huber = float(self.huber_model.predict(X_row)[0])
        q10 = float(self.q10_model.predict(X_row)[0])
        q50 = float(self.q50_model.predict(X_row)[0])
        q90 = float(self.q90_model.predict(X_row)[0])

        z_cqr_low = min(q10, q90) - self.val_cqr_delta
        z_cqr_high = max(q10, q90) + self.val_cqr_delta
        z_p50 = float(np.clip(q50, z_cqr_low, z_cqr_high))

        # Yüksek z -> düşük saniye
        sec_p50 = self.z_to_seconds(z_p50, cinsiyet, age_int, branch)
        sec_low = self.z_to_seconds(z_cqr_high, cinsiyet, age_int, branch)
        sec_high = self.z_to_seconds(z_cqr_low, cinsiyet, age_int, branch)
        band_w_sec = round(float(sec_high - sec_low), 2) if (sec_low is not None and sec_high is not None) else None

        # Belirsizlik uyarı bayrağı (is_history_left_censored == 1 kesinlikle düşük güven uyarısı yapılmaz!)
        tier_val = features.get("athlete_tier_prev", -1)
        is_tier3 = (tier_val is None) or (not np.isfinite(tier_val)) or (float(tier_val) < 5.0)
        prov_cov = features.get("province_coverage_tier", 2.0)
        is_low_prov = (prov_cov is None) or (not np.isfinite(prov_cov)) or (float(prov_cov) < 2.0)
        b_share = float(features.get("branch_share_12m") or 0.0) if np.isfinite(features.get("branch_share_12m") or np.nan) else 0.0
        z_rel = float(features.get("z_rel_to_best_branch") or -99.0) if np.isfinite(features.get("z_rel_to_best_branch") or np.nan) else -99.0
        is_dominant = (b_share >= 0.25) or (z_rel >= -0.5)

        show_wide_badge = bool(is_tier3 or is_low_prov or (not is_dominant))
        band_w_z = z_cqr_high - z_cqr_low
        if show_wide_badge or band_w_z >= 1.5:
            conf_label = "genis_belirsizlik"
        elif band_w_z <= 1.0:
            conf_label = "yuksek_tutarlilik"
        else:
            conf_label = "normal_bant"

        base_ref_sec = self.z_to_seconds(0.0, cinsiyet, age_int, branch, is_adjusted_z=False)
        cell = self.get_ref_cell(cinsiyet, age_int, branch)

        ui_explanations_tr: List[str] = []
        top_shap_factors: List[Dict[str, Any]] = []
        factor_breakdown_seconds: List[Dict[str, Any]] = []
        if include_shap:
            sv = self.explainer.shap_values(X_row)[0]
            top3 = np.argsort(np.abs(sv))[::-1][:3]
            ui_explanations_tr = [self._format_shap_tr(self.feature_cols[j], float(sv[j])) for j in top3]
            for j in top3:
                fname = self.feature_cols[j]
                sval = float(sv[j])
                short_lbl = FEATURE_TR_LABELS.get(fname, "Performans geçmişi")
                top_shap_factors.append({
                    "feature": fname,
                    "label": short_lbl,
                    "shap_z": round(sval, 2),
                    "direction": "faster" if sval >= 0.0 else "slower",
                })

            if cell is not None and sec_p50 is not None and np.isfinite(sec_p50):
                sc = float(cell["scale_fast"]) if z_p50 >= 0.0 else float(cell["scale_slow"])
                grouped: Dict[str, Dict[str, Any]] = {}
                for j, fname in enumerate(self.feature_cols):
                    sval = float(sv[j])
                    if not np.isfinite(sval):
                        continue
                    # Yüksek z -> düşük saniye; dolayısıyla pozitif SHAP hızlandırır (negatif delta_seconds)
                    d_sec = -sval * sc * float(sec_p50)
                    grp_name = FEATURE_GROUP_MAP.get(fname, "Kulüp & Müsabaka Ortamı")
                    entry = grouped.get(grp_name)
                    if entry is None:
                        grouped[grp_name] = {
                            "delta_sum": d_sec,
                            "top_feat": fname,
                            "top_abs": abs(d_sec),
                            "top_fast_feat": fname if d_sec < 0 else None,
                            "top_fast_abs": abs(d_sec) if d_sec < 0 else -1.0,
                            "top_slow_feat": fname if d_sec > 0 else None,
                            "top_slow_abs": abs(d_sec) if d_sec > 0 else -1.0,
                        }
                    else:
                        entry["delta_sum"] += d_sec
                        if abs(d_sec) > entry["top_abs"]:
                            entry["top_feat"] = fname
                            entry["top_abs"] = abs(d_sec)
                        if d_sec < 0 and abs(d_sec) > entry["top_fast_abs"]:
                            entry["top_fast_feat"] = fname
                            entry["top_fast_abs"] = abs(d_sec)
                        if d_sec > 0 and abs(d_sec) > entry["top_slow_abs"]:
                            entry["top_slow_feat"] = fname
                            entry["top_slow_abs"] = abs(d_sec)

                items: List[Dict[str, Any]] = []
                for grp_name, info in grouped.items():
                    d_round = round(float(info["delta_sum"]), 2)
                    if d_round <= -0.01:
                        direction = "faster"
                    elif d_round >= 0.01:
                        direction = "slower"
                    else:
                        direction = "neutral"
                    chosen_feat = info["top_feat"]
                    if direction == "faster" and info["top_fast_feat"] is not None:
                        chosen_feat = info["top_fast_feat"]
                    elif direction == "slower" and info["top_slow_feat"] is not None:
                        chosen_feat = info["top_slow_feat"]
                    detail_tr = FEATURE_TR_LABELS.get(chosen_feat, "Performans geçmişi bağlamı")
                    items.append({
                        "label": grp_name,
                        "delta_seconds": d_round,
                        "direction": direction,
                        "detail_tr": detail_tr,
                    })
                items.sort(key=lambda x: abs(float(x["delta_seconds"])), reverse=True)
                non_zero = [it for it in items if abs(float(it["delta_seconds"])) >= 0.01]
                factor_breakdown_seconds = (non_zero if len(non_zero) >= 4 else items)[:5]

        return {
            "z_huber": round(z_huber, 4),
            "z_p50": round(z_p50, 4),
            "z_cqr_low": round(z_cqr_low, 4),
            "z_cqr_high": round(z_cqr_high, 4),
            "base_reference_seconds": base_ref_sec,
            "expected_seconds_p50": sec_p50,
            "cqr_low_seconds_p10": sec_low,
            "cqr_high_seconds_p90": sec_high,
            "band_width_seconds": band_w_sec,
            "confidence_label": conf_label,
            "show_wide_uncertainty_badge": show_wide_badge,
            "ui_explanations_tr": ui_explanations_tr,
            "top_shap_factors": top_shap_factors,
            "factor_breakdown_seconds": factor_breakdown_seconds,
        }

    @staticmethod
    def _format_branch_tr(stil: str, mesafe: int) -> str:
        stroke_tr = {
            "free": "Serbest",
            "back": "Sırtüstü",
            "breast": "Kurbağalama",
            "fly": "Kelebek",
            "medley": "Karışık",
        }
        return f"{int(mesafe)}m {stroke_tr.get(str(stil).lower(), str(stil))}"

    @staticmethod
    def _compute_endurance_window(
        rows: pd.DataFrame,
        age_exact: float,
        min_per_side: int = 2,
    ) -> Optional[Dict[str, Any]]:
        if rows is None or rows.empty:
            return None
        dists = pd.to_numeric(rows["mesafe"], errors="coerce")
        z_vals = pd.to_numeric(rows["z_perf_target"], errors="coerce")
        valid = dists.notna() & z_vals.notna() & np.isfinite(z_vals)
        if not valid.any():
            return None
        d_sub = dists[valid]
        z_sub = z_vals[valid]

        if age_exact < 12.0:
            spr_mask = d_sub == 50
            end_mask = d_sub >= 100
        elif age_exact < 13.5:
            spr_mask = d_sub == 50
            end_mask = d_sub >= 200
        else:
            spr_mask = d_sub <= 100
            end_mask = d_sub >= 200

        spr_z = z_sub[spr_mask]
        end_z = z_sub[end_mask]
        if len(spr_z) < min_per_side or len(end_z) < min_per_side:
            return None

        spr_med = float(spr_z.median())
        end_med = float(end_z.median())
        score = round(spr_med - end_med, 3)
        if score > 0.15:
            label_tr = "Sprinter Eğilimli"
        elif score < -0.15:
            label_tr = "Dayanıklılık Eğilimli"
        else:
            label_tr = "Dengeli Profil"

        return {
            "score": score,
            "label_tr": label_tr,
            "sprint_n": int(len(spr_z)),
            "endurance_n": int(len(end_z)),
            "sprint_median_z": round(spr_med, 3),
            "endurance_median_z": round(end_med, 3),
        }

    def _lookup_peer_first_time_delta_z(
        self,
        ath_df: pd.DataFrame,
        stil_sel: str,
        mesafe_sel: int,
        age_exact: float,
    ) -> float:
        if not self.peer_lut or ath_df.empty:
            return float("nan")
        dists = pd.to_numeric(ath_df["mesafe"], errors="coerce")
        z_vals = pd.to_numeric(ath_df["z_perf_target"], errors="coerce")
        ev_dt = pd.to_datetime(ath_df["event_date"], errors="coerce")
        max_dt = ev_dt.max()
        if stil_sel == "medley":
            base_m = (dists <= 100) & z_vals.notna() & np.isfinite(z_vals)
        else:
            base_m = (ath_df["stil"] == stil_sel) & (dists <= 200) & z_vals.notna() & np.isfinite(z_vals)
        if not base_m.any():
            return float("nan")
        if pd.notna(max_dt):
            m365 = base_m & (ev_dt >= (max_dt - pd.Timedelta(days=365)))
            cands = z_vals[m365] if m365.any() else z_vals[base_m]
        else:
            cands = z_vals[base_m]
        z_short = float(cands.median())
        if not np.isfinite(z_short):
            return float("nan")

        age_band = "<12" if age_exact < 12.0 else ("12-13" if age_exact < 14.0 else ("14-15" if age_exact < 16.0 else "16+"))
        z_band = "lt_-0.5" if z_short < -0.5 else ("-0.5_0.5" if z_short < 0.5 else ("0.5_1.0" if z_short < 1.0 else "ge_1.0"))
        d_int = int(mesafe_sel)

        v = self.peer_lut.get("by_age_z_dist", {}).get(f"{age_band}|{z_band}|{d_int}")
        if v is None:
            v = self.peer_lut.get("by_dist_z", {}).get(f"{d_int}|{z_band}")
        if v is None:
            v = self.peer_lut.get("by_dist", {}).get(str(d_int))
        return float(v) if v is not None else float("nan")

    @staticmethod
    def _compute_composite_im_400(ath_df: pd.DataFrame, age_exact: float) -> Optional[Dict[str, Any]]:
        if ath_df is None or ath_df.empty:
            return None
        ev_dt = pd.to_datetime(ath_df["event_date"], errors="coerce")
        max_dt = ev_dt.max()
        best_secs: Dict[str, float] = {}
        for sk in ("fly", "back", "breast", "free"):
            m = (ath_df["stil"] == sk) & (pd.to_numeric(ath_df["mesafe"], errors="coerce") == 100)
            m = m & (pd.to_numeric(ath_df["derece_saniye"], errors="coerce") > 0)
            if not m.any():
                return None
            if pd.notna(max_dt):
                m365 = m & (ev_dt >= (max_dt - pd.Timedelta(days=365)))
                pool = ath_df.loc[m365, "derece_saniye"] if m365.any() else ath_df.loc[m, "derece_saniye"]
            else:
                pool = ath_df.loc[m, "derece_saniye"]
            best_secs[sk] = float(pool.min())

        sum_4_100 = float(sum(best_secs.values()))
        age_band = "<12" if age_exact < 12.0 else ("12-13" if age_exact < 14.0 else ("14-15" if age_exact < 16.0 else "16+"))
        ratio = IM_RATIO_400_BY_AGE.get(age_band, IM_RATIO_400_BY_AGE["default"])
        return {
            "pred_comp_seconds": round(sum_4_100 * ratio, 2),
            "sum_4_100_seconds": round(sum_4_100, 2),
            "im_ratio": ratio,
            "age_band": age_band,
        }

    def get_athlete_profile_card(
        self,
        sporcu_id: int,
        branch: Optional[str] = None,
        include_shap: bool = True,
        is_major_meet: int = 0,
    ) -> Optional[Dict[str, Any]]:
        ath_df = self._athlete_index.get(int(sporcu_id))
        if ath_df is None or ath_df.empty:
            return None

        overall_latest = ath_df.iloc[-1]
        cinsiyet = str(overall_latest["cinsiyet"])
        age_int = int(overall_latest["age_int"])
        age_exact = round(float(overall_latest["age_exact"]), 2)

        # Resmi 50m yarışlarını son_yaris_tarihi - 365 gün ile recent_rows / career_rows olarak ayır
        # ve dominant_branch + _compute_endurance_window öncesi z_adj_age uygula
        ath_adj = ath_df.copy()
        if self.ageband_offset_map or self.global_offset_map:
            age_ints = pd.to_numeric(ath_adj["age_int"], errors="coerce").fillna(age_int).astype(int)
            offs_age = []
            for ai, st_r, d_r in zip(age_ints, ath_adj["stil"], ath_adj["mesafe"]):
                ab = "11-12" if ai <= 12 else ("13-14" if ai <= 14 else ("15-16" if ai <= 16 else "17+"))
                st_s, d_i = str(st_r), int(d_r)
                off_v = self.ageband_offset_map.get((ab, st_s, d_i), self.global_offset_map.get((st_s, d_i), 0.0))
                offs_age.append(off_v)
            ath_adj["z_perf_target"] = pd.to_numeric(ath_adj["z_perf_target"], errors="coerce") - np.array(offs_age, dtype=float)

        career_rows = ath_adj
        event_dates = pd.to_datetime(ath_adj["event_date"], errors="coerce")
        max_dt = event_dates.max()
        if pd.notna(max_dt):
            recent_rows_3m = ath_adj[event_dates >= (max_dt - pd.Timedelta(days=90))]
            recent_rows_6m = ath_adj[event_dates >= (max_dt - pd.Timedelta(days=180))]
            recent_rows = ath_adj[event_dates >= (max_dt - pd.Timedelta(days=365))]
        else:
            recent_rows_3m = ath_adj.iloc[0:0]
            recent_rows_6m = ath_adj.iloc[0:0]
            recent_rows = ath_adj.iloc[0:0]

        # 01 & 02 Kartları: 6 ay (180 gün) öncelikli, n < 3 ise 12 ay (365 gün) fallback
        if len(recent_rows_6m) >= 3:
            profile_recent_rows = recent_rows_6m
            profile_window_months = 6
        else:
            profile_recent_rows = recent_rows
            profile_window_months = 12

        # A. Baskın Branş Tarihsel Ayrımı (median_z_adj öncelikli: n>=3 -> n>=2 -> max_z_adj)
        def _select_dom(rows_df: pd.DataFrame) -> Tuple[Optional[str], Optional[str], Optional[float]]:
            if rows_df.empty:
                return None, None, None
            st_df = rows_df.groupby(["stil", "mesafe"], as_index=False).agg(
                n=("result_id", "count"),
                median_z_adj=("z_perf_target", "median"),
                max_z_adj=("z_perf_target", "max"),
            )
            elig = st_df[st_df["n"] >= 3]
            if not elig.empty:
                elig_sorted = elig.sort_values(["median_z_adj", "n"], ascending=[False, False])
                best = elig_sorted.iloc[0]
                ref_z = float(best["median_z_adj"])
                code = f"{best['stil']}_{int(best['mesafe'])}"
                tr_lbl = self._format_branch_tr(str(best["stil"]), int(best["mesafe"]))
                if len(elig_sorted) >= 2:
                    second = elig_sorted.iloc[1]
                    if float(second["median_z_adj"]) >= ref_z - 0.05:
                        st1, d1 = str(best["stil"]), int(best["mesafe"])
                        st2, d2 = str(second["stil"]), int(second["mesafe"])
                        if st1 == st2:
                            stroke_only = self._format_branch_tr(st1, d1).split(" ", 1)[1]
                            tr_lbl = f"{d1}m / {d2}m {stroke_only}"
                        else:
                            tr_lbl = f"{tr_lbl} & {self._format_branch_tr(st2, d2)}"
                return code, tr_lbl, ref_z
            elig2 = st_df[st_df["n"] >= 2]
            if not elig2.empty:
                best = elig2.sort_values(["median_z_adj", "n"], ascending=[False, False]).iloc[0]
                ref_z = float(best["median_z_adj"])
            else:
                best = st_df.sort_values(["max_z_adj", "n"], ascending=[False, False]).iloc[0]
                ref_z = float(best["max_z_adj"])
            code = f"{best['stil']}_{int(best['mesafe'])}"
            tr_lbl = self._format_branch_tr(str(best["stil"]), int(best["mesafe"]))
            return code, tr_lbl, ref_z

        dominant_branch_career_code, dominant_branch_career_tr, dom_career_z = _select_dom(career_rows)
        dominant_branch_recent_code, dominant_branch_recent_tr, dom_recent_z = _select_dom(profile_recent_rows)

        dominant_branch = dominant_branch_recent_code or dominant_branch_career_code
        dominant_branch_tr = dominant_branch_recent_tr or dominant_branch_career_tr
        branch_shift_note_tr = (
            f"Tarihsel olarak {dominant_branch_career_tr} öne çıkarken, son {profile_window_months} ayda {dominant_branch_recent_tr} daha güçlü."
            if (dominant_branch_recent_tr and dominant_branch_recent_tr != dominant_branch_career_tr)
            else None
        )

        # B. Dayanıklılık Eğilimi Tarihsel Ayrımı (02 kartı: 6 ay öncelikli, gerekirse 12 ay fallback)
        endurance_profile_recent = self._compute_endurance_window(profile_recent_rows, age_exact, min_per_side=2)
        if endurance_profile_recent is None and profile_window_months == 6 and len(recent_rows) >= 4:
            endurance_profile_recent = self._compute_endurance_window(recent_rows, age_exact, min_per_side=2)
            if endurance_profile_recent is not None:
                profile_window_months = 12
        if endurance_profile_recent is not None:
            endurance_profile_recent["window_days"] = 180 if profile_window_months == 6 else 365
        endurance_profile_career = self._compute_endurance_window(career_rows, age_exact, min_per_side=2)
        endurance_shift_note_tr = (
            f"Tarihsel profil {endurance_profile_career['label_tr'].lower()} görünürken, "
            f"son {profile_window_months} ayda {endurance_profile_recent['label_tr'].lower()} öne çıkıyor."
            if (
                endurance_profile_recent is not None
                and endurance_profile_career is not None
                and endurance_profile_recent["label_tr"] != endurance_profile_career["label_tr"]
            )
            else None
        )

        selected_branch = str(branch).strip().lower() if branch else dominant_branch
        stil_sel, mesafe_sel = self._parse_branch(selected_branch)
        br_df = ath_df[(ath_df["stil"] == stil_sel) & (ath_df["mesafe"] == mesafe_sel)]
        latest_row = br_df.iloc[-1] if not br_df.empty else ath_df.iloc[-1]
        if br_df.empty:
            selected_branch = f"{latest_row['stil']}_{int(latest_row['mesafe'])}"
            stil_sel, mesafe_sel = str(latest_row["stil"]), int(latest_row["mesafe"])

        tier_val = self._latest_non_null(ath_df, "athlete_tier_prev")
        if pd.isna(tier_val):
            athlete_tier = "tier_3_taban"
        elif float(tier_val) >= 9.0:
            athlete_tier = "tier_1_elit"
        elif float(tier_val) >= 5.0:
            athlete_tier = "tier_2_gelisen_rekabetci"
        else:
            athlete_tier = "tier_3_taban"

        sp_end = latest_row.get("z_sprint_minus_endurance")
        sp_end_val = round(float(sp_end), 3) if pd.notna(sp_end) else None
        if sp_end_val is None:
            end_label_legacy = None
        elif sp_end_val > 0.15:
            end_label_legacy = "Sprinter Eğilimli"
        elif sp_end_val < -0.15:
            end_label_legacy = "Dayanıklılık Eğilimli"
        else:
            end_label_legacy = "Dengeli Profil"

        cur_best_sec = float(br_df["derece_saniye"].min()) if not br_df.empty else float(latest_row["derece_saniye"])

        # Profil kartı KPI'ı için: seçili branştaki gerçek en hızlı saniye (cur_best_sec) tarihinden bugüne geçen gün
        days_since_pb_val: Optional[int] = None
        if not br_df.empty and "event_date" in br_df.columns:
            pb_dates = pd.to_datetime(br_df.loc[br_df["derece_saniye"] <= cur_best_sec + 1e-9, "event_date"], errors="coerce").dropna()
            if not pb_dates.empty:
                latest_pb_dt = pb_dates.max().normalize()
                days_since_pb_val = max(0, int((pd.Timestamp.today().normalize() - latest_pb_dt).days))
        if days_since_pb_val is None:
            days_pb = latest_row.get("days_since_pb")
            days_since_pb_val = int(round(float(days_pb))) if pd.notna(days_pb) else None

        slope_12m = latest_row.get("slope_z_12m")
        br_adj = ath_adj[(ath_adj["stil"] == stil_sel) & (ath_adj["mesafe"] == mesafe_sel)]
        if (slope_12m is None or pd.isna(slope_12m)) and not br_adj.empty and pd.notna(max_dt):
            br_12m = br_adj[pd.to_datetime(br_adj["event_date"], errors="coerce") >= (max_dt - pd.Timedelta(days=365))]
            if len(br_12m) >= 2:
                b_dt = pd.to_datetime(br_12m["event_date"], errors="coerce")
                b_z = pd.to_numeric(br_12m["z_perf_target"], errors="coerce")
                m_b = b_dt.notna() & b_z.notna() & np.isfinite(b_z)
                if int(m_b.sum()) >= 2 and int(b_dt[m_b].dt.normalize().nunique()) >= 2:
                    t_d = (b_dt[m_b] - b_dt[m_b].min()).dt.total_seconds() / 86400.0
                    if float(t_d.max()) >= 14.0:
                        t_y = t_d.to_numpy(dtype=float) / 365.25
                        if np.std(t_y) > 1e-6:
                            slope_12m = float(np.polyfit(t_y, b_z[m_b].to_numpy(dtype=float), 1)[0])
        trend_r2_val = latest_row.get("trend_r2")

        # Kart 03: Son 12 aydaki yarış sayısı, yeni PB sayısı ve sade istikrar etiketi
        recent_race_count = int(len(recent_rows))
        recent_pb_count = 0
        if pd.notna(max_dt):
            cutoff_365 = max_dt - pd.Timedelta(days=365)
            best_by_br: Dict[Tuple[str, int], float] = {}
            for r_row in ath_df.itertuples(index=False):
                sec_v = getattr(r_row, "derece_saniye", None)
                if sec_v is None or not np.isfinite(float(sec_v)) or float(sec_v) <= 0:
                    continue
                sec_f = float(sec_v)
                b_key = (str(getattr(r_row, "stil")), int(getattr(r_row, "mesafe")))
                prev_b = best_by_br.get(b_key)
                ev_d = pd.to_datetime(getattr(r_row, "event_date"), errors="coerce")
                if prev_b is None:
                    best_by_br[b_key] = sec_f
                elif sec_f < prev_b - 1e-9:
                    best_by_br[b_key] = sec_f
                    if pd.notna(ev_d) and ev_d >= cutoff_365:
                        recent_pb_count += 1

        # Kart 03: Kısa dönem eğilimi 3 ay (90 gün) -> 6 ay -> 12 ay fallback; branş kariyer medyanından arındırılmış z_rel
        branch_median_map: Dict[Tuple[str, int], float] = {
            (str(st_k), int(d_k)): float(med_v)
            for (st_k, d_k), med_v in career_rows.groupby(["stil", "mesafe"])["z_perf_target"].median().items()
            if pd.notna(med_v) and np.isfinite(float(med_v))
        }

        def _compute_slope_r2(sub_df: pd.DataFrame, min_rows: int, min_span_days: float) -> Tuple[Optional[float], Optional[float]]:
            if sub_df.empty or len(sub_df) < min_rows:
                return None, None
            s_dt = pd.to_datetime(sub_df["event_date"], errors="coerce")
            s_z = pd.to_numeric(sub_df["z_perf_target"], errors="coerce")
            m_s = s_dt.notna() & s_z.notna() & np.isfinite(s_z)
            if int(m_s.sum()) < min_rows:
                return None, None
            if int(s_dt[m_s].dt.normalize().nunique()) < 2:
                return None, None
            t_d = (s_dt[m_s] - s_dt[m_s].min()).dt.total_seconds() / 86400.0
            if float(t_d.max()) < min_span_days:
                return None, None
            t_y = t_d.to_numpy(dtype=float) / 365.25
            b_meds = np.array(
                [branch_median_map.get((str(st_r), int(d_r)), 0.0)
                 for st_r, d_r in zip(sub_df.loc[m_s, "stil"], sub_df.loc[m_s, "mesafe"])],
                dtype=float,
            )
            z_a = s_z[m_s].to_numpy(dtype=float) - b_meds
            if np.std(t_y) <= 1e-6:
                return None, None
            cf = np.polyfit(t_y, z_a, 1)
            sl = float(cf[0])
            zh = cf[0] * t_y + cf[1]
            ss_t = float(np.sum((z_a - np.mean(z_a)) ** 2))
            r2_v = max(0.0, 1.0 - float(np.sum((z_a - zh) ** 2)) / ss_t) if ss_t > 1e-9 else None
            return sl, r2_v

        form_slope_z, form_r2 = _compute_slope_r2(recent_rows_3m, min_rows=3, min_span_days=14.0)
        form_window_months = 3
        if form_slope_z is None:
            form_slope_z, form_r2 = _compute_slope_r2(recent_rows_6m, min_rows=3, min_span_days=21.0)
            form_window_months = 6
        if form_slope_z is None:
            form_slope_z, form_r2 = _compute_slope_r2(recent_rows, min_rows=2, min_span_days=30.0)
            form_window_months = 12

        overall_slope_z_12m, overall_r2 = _compute_slope_r2(recent_rows, min_rows=2, min_span_days=30.0)

        if overall_slope_z_12m is not None and overall_slope_z_12m >= 0.25 and (overall_r2 is None or overall_r2 >= 0.35):
            consistency_label = "Hızlı Yükseliş"
        elif (overall_slope_z_12m is not None and overall_slope_z_12m > 0.05 and (overall_r2 is None or overall_r2 >= 0.25)) or recent_pb_count >= 2:
            consistency_label = "İstikrarlı Gelişim"
        elif (overall_r2 is not None and overall_r2 < 0.15) or (overall_slope_z_12m is not None and overall_slope_z_12m < -0.10):
            consistency_label = "Dönemsel Dalgalanma"
        else:
            consistency_label = "Teknik İstikrar"

        if form_slope_z is not None:
            if form_slope_z >= 0.15:
                recent_form_status = "up"
                recent_form_label = "Yükselişte"
            elif form_slope_z >= -0.10:
                recent_form_status = "flat"
                recent_form_label = "Dengeli"
            else:
                recent_form_status = "down"
                recent_form_label = "Gerileme"
        elif recent_race_count >= 2 and recent_pb_count >= 1:
            if recent_pb_count >= 2 or (recent_pb_count / max(1, recent_race_count)) >= 0.30:
                recent_form_status = "up"
                recent_form_label = "Yükselişte"
            else:
                recent_form_status = "flat"
                recent_form_label = "Dengeli"
        else:
            recent_form_status = "unknown"
            recent_form_label = "Veri Yetersiz"

        # Kart 05: Son 12 aydaki tarih bazlı z_rel ortalamaları (form_timeline)
        form_timeline: List[Dict[str, Any]] = []
        if not recent_rows.empty and pd.notna(max_dt):
            form_win_days = 90 if form_window_months == 3 else (180 if form_window_months == 6 else 365)
            form_cutoff = max_dt - pd.Timedelta(days=form_win_days)
            tl_df = recent_rows[["event_date", "stil", "mesafe", "z_perf_target"]].copy()
            tl_df["dt"] = pd.to_datetime(tl_df["event_date"], errors="coerce")
            tl_df["z_v"] = pd.to_numeric(tl_df["z_perf_target"], errors="coerce")
            tl_df = tl_df[tl_df["dt"].notna() & tl_df["z_v"].notna() & np.isfinite(tl_df["z_v"])].copy()
            if not tl_df.empty:
                tl_df["date_str"] = tl_df["dt"].dt.strftime("%Y-%m-%d")
                tl_df["z_rel"] = tl_df["z_v"].to_numpy(dtype=float) - np.array(
                    [branch_median_map.get((str(st_r), int(d_r)), 0.0)
                     for st_r, d_r in zip(tl_df["stil"], tl_df["mesafe"])],
                    dtype=float,
                )
                for d_str, grp_d in tl_df.groupby("date_str", sort=True):
                    d_ts = pd.Timestamp(d_str)
                    form_timeline.append({
                        "date": str(d_str),
                        "z_rel_mean": round(float(grp_d["z_rel"].mean()), 3),
                        "race_count": int(len(grp_d)),
                        "in_form_window": bool(d_ts >= form_cutoff.normalize()),
                    })

        # Kart 04: 3 ay (90 gün) -> 6 ay -> 12 ay fallback ile seviye & z_adj_age dilimi
        if not recent_rows_3m.empty:
            tier_rows = recent_rows_3m
            tier_window_months = 3
        elif not recent_rows_6m.empty:
            tier_rows = recent_rows_6m
            tier_window_months = 6
        else:
            tier_rows = recent_rows if not recent_rows.empty else ath_adj
            tier_window_months = 12

        _, _, tier_dom_z = _select_dom(tier_rows)
        peer_z_ref = tier_dom_z if tier_dom_z is not None else (dom_recent_z if dom_recent_z is not None else dom_career_z)
        tier_info = classify_tier_from_z(peer_z_ref)
        athlete_tier = str(tier_info["athlete_tier"])
        tier_label_tr = str(tier_info["tier_label_tr"])
        tier_desc_tr = str(tier_info["tier_desc_tr"])
        tier_index = int(tier_info["tier_index"])
        tier_bar_level = int(tier_info["tier_bar_level"])
        tier_total = int(tier_info["tier_total"])
        tier_percentile = int(tier_info["percentile"])
        peer_percentile_label = tier_info["peer_percentile_label"]

        dev_signals = self._build_development_signals(
            ath_df=ath_df,
            latest_row=latest_row,
            cinsiyet=cinsiyet,
            age_exact=age_exact,
            slope_12m=slope_12m,
            days_since_pb_val=days_since_pb_val,
        )
        br_adj = ath_adj[(ath_adj["stil"] == stil_sel) & (ath_adj["mesafe"] == mesafe_sel)]
        branch_pb_z_adj = (
            float(pd.to_numeric(br_adj["z_perf_target"], errors="coerce").max())
            if not br_adj.empty
            else None
        )
        next_tier_goal_tr = get_next_tier_goal(branch_pb_z_adj)
        branch_percentile: Optional[int] = (
            int(classify_tier_from_z(branch_pb_z_adj)["percentile"])
            if branch_pb_z_adj is not None and np.isfinite(branch_pb_z_adj)
            else None
        )

        branch_analysis = self._build_branch_analysis(
            br_df=br_df,
            latest_row=latest_row,
            sporcu_id=int(sporcu_id),
            stil_sel=stil_sel,
            mesafe_sel=mesafe_sel,
            cur_best_sec=cur_best_sec,
            days_since_pb_val=days_since_pb_val,
            slope_12m=slope_12m,
        )
        branch_analysis["next_tier_goal_tr"] = next_tier_goal_tr
        branch_analysis["branch_percentile"] = branch_percentile
        if not br_df.empty:
            last_br_row = br_df.iloc[-1]
            branch_analysis["last_race_sec"] = round(float(last_br_row["derece_saniye"]), 2)
            branch_analysis["last_race_date"] = str(last_br_row["event_date"])[:10]
        else:
            branch_analysis["last_race_sec"] = None
            branch_analysis["last_race_date"] = None

        # Kademeli branş eğimi: 3 ay -> 6 ay -> 12 ay -> son 3 yarış (dönem içi SD değişimi)
        def _branch_window_sd_delta(sub_df: pd.DataFrame, require_two_dates: bool = True) -> Optional[float]:
            if sub_df.empty or len(sub_df) < 2:
                return None
            b_dt = pd.to_datetime(sub_df["event_date"], errors="coerce")
            b_z = pd.to_numeric(sub_df["z_perf_target"], errors="coerce")
            m_b = b_dt.notna() & b_z.notna() & np.isfinite(b_z)
            if int(m_b.sum()) < 2:
                return None
            n_dates = int(b_dt[m_b].dt.normalize().nunique())
            if require_two_dates and n_dates < 2:
                return None
            z_arr = b_z[m_b].to_numpy(dtype=float)
            if n_dates < 2:
                return float(z_arr[-1] - z_arr[0])
            t_d = (b_dt[m_b] - b_dt[m_b].min()).dt.total_seconds() / 86400.0
            t_np = t_d.to_numpy(dtype=float)
            span_d = float(t_np.max())
            if span_d <= 1e-6 or np.std(t_np) <= 1e-6:
                return float(z_arr[-1] - z_arr[0])
            sl_per_day = float(np.polyfit(t_np, z_arr, 1)[0])
            return sl_per_day * span_d

        slope_val: Optional[float] = None
        slope_window: Optional[str] = None
        if not br_adj.empty and len(br_adj) >= 2:
            br_adj_dt = pd.to_datetime(br_adj["event_date"], errors="coerce")
            if pd.notna(max_dt):
                for w_days, w_lbl in ((90, "3 ay"), (180, "6 ay"), (365, "12 ay")):
                    sub_w = br_adj[br_adj_dt >= (max_dt - pd.Timedelta(days=w_days))]
                    d_sd = _branch_window_sd_delta(sub_w, require_two_dates=True)
                    if d_sd is not None:
                        slope_val = round(d_sd, 2)
                        slope_window = w_lbl
                        break
            if slope_val is None:
                sub_last3 = br_adj.tail(3)
                d_sd = _branch_window_sd_delta(sub_last3, require_two_dates=False)
                if d_sd is not None:
                    slope_val = round(d_sd, 2)
                    slope_window = "son 3 yarış"

        branch_analysis["slope_val"] = slope_val
        branch_analysis["slope_window"] = slope_window
        profile_block = {
            "sporcu_id": int(sporcu_id),
            "selected_branch": selected_branch,
            "age_exact": age_exact,
            "cinsiyet": cinsiyet,
            "athlete_tier": athlete_tier,
            "tier_label_tr": tier_label_tr,
            "tier_desc_tr": tier_desc_tr,
            "tier_index": tier_index,
            "tier_bar_level": tier_bar_level,
            "tier_total": tier_total,
            "percentile": tier_percentile,
            "peer_percentile_label": peer_percentile_label,
            "dominant_branch": dominant_branch,
            "dominant_branch_tr": dominant_branch_tr,
            "dominant_branch_recent_tr": dominant_branch_recent_tr,
            "dominant_branch_career_tr": dominant_branch_career_tr,
            "branch_shift_note_tr": branch_shift_note_tr,
            "is_history_left_censored": bool(float(latest_row.get("is_history_left_censored") or 0.0) == 1.0),
            "sprinter_endurance_score": sp_end_val,
            "endurance_profile_label": end_label_legacy,
            "endurance_profile_recent": endurance_profile_recent,
            "endurance_profile_career": endurance_profile_career,
            "endurance_shift_note_tr": endurance_shift_note_tr,
            "days_since_pb": days_since_pb_val,
            "slope_z_12m": round(float(slope_12m), 3) if pd.notna(slope_12m) else None,
            "total_races_count": int(len(ath_df)),
            "recent_race_count": recent_race_count,
            "recent_pb_count": recent_pb_count,
            "consistency_label": consistency_label,
            "recent_form_status": recent_form_status,
            "recent_form_label": recent_form_label,
            "form_slope_z": round(float(form_slope_z), 3) if form_slope_z is not None else None,
            "profile_window_months": profile_window_months,
            "form_window_months": form_window_months,
            "tier_window_months": tier_window_months,
            "form_timeline": form_timeline,
            "development_signals": dev_signals,
        }

        # Hedef basamakları (goal_ladder): p25 -> p10 -> p05 -> p01 -> milli_takim
        cell = self.get_ref_cell(cinsiyet, age_int, selected_branch)
        goal_ladder: List[Dict[str, Any]] = []
        if cell is not None:
            for step_key, col_sec, src_str in (
                ("p25", "p25", "reference_table"),
                ("p10", "p10", "reference_table"),
                ("p05", "p05", "reference_table"),
                ("p01", "p01", str(cell.get("p01_source", "exact_p01"))),
            ):
                t_sec = round(float(cell[col_sec]), 2)
                gap_sec = round(cur_best_sec - t_sec, 2)
                goal_ladder.append({
                    "step": step_key,
                    "target_seconds": t_sec,
                    "gap_seconds": gap_sec,
                    "reached": bool(cur_best_sec <= t_sec),
                    "source": src_str,
                })

            # Milli Takım basamağı: 14-17 Nisan 2027 Seçmesi (hedef yıl takvim yaşı) öncelikli -> yoksa reference fallback
            birth_year = self.athlete_birth_years.get(int(sporcu_id))
            milli_age = (self.milli_target_year - int(birth_year)) if birth_year is not None else age_int
            m_entry = (
                self.active_milli_map.get((cinsiyet, stil_sel, mesafe_sel, milli_age))
                if milli_age >= 13
                else None
            )
            if m_entry is not None:
                m_sec, _m_lp, m_src = m_entry
                m_sec = round(float(m_sec), 2)
            else:
                m_sec = round(float(cell["milli_takim_sec"]), 2)
                m_src = str(cell.get("milli_source", "top3_proxy"))
                if m_src in ("official_katilim", "official_harcirah"):
                    m_src = "top3_proxy"
            goal_ladder.append({
                "step": "milli_takim",
                "target_seconds": m_sec,
                "gap_seconds": round(cur_best_sec - m_sec, 2),
                "reached": bool(cur_best_sec <= m_sec),
                "source": m_src,
                "target_age": int(milli_age),
                "target_year": int(self.milli_target_year),
                "baraj_event": (
                    f"14-17 Nisan {self.milli_target_year} Seçmesi ({milli_age} Yaş)"
                    if m_entry is not None
                    else f"14-17 Nisan {self.milli_target_year} Seçmesi"
                ),
            })

            # Yavaştan hızlıya (target_seconds azalan) sırala ve ilk ulaşılmamış hedefi işaretle
            goal_ladder.sort(key=lambda x: float(x["target_seconds"]), reverse=True)
            next_assigned = False
            for step_item in goal_ladder:
                if not step_item["reached"] and not next_assigned:
                    step_item["is_next_target"] = True
                    next_assigned = True
                else:
                    step_item["is_next_target"] = False

        # Bir sonraki yarış tahmini (son yarış özellikleriyle pre-race inference, v4 z_adj uzayı)
        feat_dict = {col: latest_row.get(col, np.nan) for col in self.feature_cols}
        sel_off = self.global_offset_map.get((stil_sel, int(mesafe_sel)), 0.0)
        for zcol in SAME_BRANCH_Z_COLS:
            val_z = feat_dict.get(zcol)
            if val_z is not None and pd.notna(val_z) and np.isfinite(float(val_z)):
                feat_dict[zcol] = float(val_z) - sel_off
        is_first_flag = 1.0 if br_df.empty else 0.0
        feat_dict["is_first_attempt_in_branch"] = is_first_flag
        feat_dict["is_major_meet"] = float(int(is_major_meet))
        feat_dict["peer_first_time_delta_z"] = (
            self._lookup_peer_first_time_delta_z(ath_adj, stil_sel, mesafe_sel, age_exact)
            if is_first_flag == 1.0
            else np.nan
        )

        # v5_pb: PB güvenilirliği ve PB × güncel form etkileşim öznitelikleri (sızıntısız)
        races_since_pb_val = np.nan
        last3_spread_val = np.nan
        last3_gap_trend_val = np.nan
        if not br_df.empty and "z_perf_target" in br_df.columns:
            z_br_arr = pd.to_numeric(br_df["z_perf_target"], errors="coerce").dropna().to_numpy(dtype=float) - sel_off
            if len(z_br_arr) >= 1:
                best_z_run = float(z_br_arr[0])
                r_since = 0
                for zv in z_br_arr[1:]:
                    if float(zv) > best_z_run + 1e-9:
                        best_z_run = float(zv)
                        r_since = 0
                    else:
                        r_since += 1
                races_since_pb_val = float(r_since)
                last3_z = z_br_arr[-3:]
                if len(last3_z) >= 2:
                    last3_spread_val = float(np.std(last3_z - best_z_run, ddof=0))
                    last3_gap_trend_val = float(last3_z[-1] - np.mean(last3_z[:-1]))
        feat_dict["races_since_pb"] = races_since_pb_val
        feat_dict["last3_vs_pb_spread"] = last3_spread_val
        feat_dict["last3_pb_gap_trend"] = last3_gap_trend_val

        def _finite_or_none(v: Any) -> Optional[float]:
            if v is None or pd.isna(v):
                return None
            fv = float(v)
            return fv if np.isfinite(fv) else None

        pb_obs_v = _finite_or_none(feat_dict.get("pb_z_observed_history"))
        dspb_v = _finite_or_none(feat_dict.get("days_since_pb"))
        son3_v = _finite_or_none(feat_dict.get("son_3_medyan"))
        rspb_v = _finite_or_none(races_since_pb_val)
        gtrend_v = _finite_or_none(last3_gap_trend_val)

        feat_dict["pb_decay_weight"] = (
            pb_obs_v * float(np.exp(-min(max(dspb_v, 0.0), 3650.0) / 365.0))
            if (pb_obs_v is not None and dspb_v is not None)
            else np.nan
        )
        feat_dict["pb_x_races_since"] = (
            pb_obs_v / (1.0 + float(np.log1p(min(max(rspb_v, 0.0), 1000.0))))
            if (pb_obs_v is not None and rspb_v is not None)
            else np.nan
        )
        feat_dict["pb_x_gap_trend"] = (
            pb_obs_v * gtrend_v
            if (pb_obs_v is not None and gtrend_v is not None)
            else np.nan
        )
        feat_dict["pb_x_last3_gap"] = (
            pb_obs_v * (son3_v - pb_obs_v)
            if (pb_obs_v is not None and son3_v is not None)
            else np.nan
        )

        # v5_pb_cal: Takvim yılı başlangıç / 1 Ocak geçiş öznitelikleri (sızıntısız)
        ref_dt = pd.Timestamp.now().normalize()
        if pd.notna(max_dt) and max_dt > ref_dt:
            ref_dt = max_dt.normalize()
        cur_year = int(ref_dt.year)
        ath_dts = pd.to_datetime(ath_df["event_date"], errors="coerce")
        feat_dict["same_yr_prev_races"] = float(
            int(((ath_dts.dt.year == cur_year) & (ath_dts < ref_dt)).sum())
        )
        feat_dict["days_since_jan1"] = float(
            max(0, (ref_dt - pd.Timestamp(f"{cur_year}-01-01")).days)
        )
        # Raporlama / badge kontrolü için ek bağlam sütunları
        feat_dict["province_coverage_tier"] = latest_row.get("province_coverage_tier", np.nan)
        next_pred = self.predict_pre_race(
            feat_dict, cinsiyet=cinsiyet, age_int=age_int, branch=selected_branch, include_shap=include_shap
        )

        # Yalnızca 400m Karışık (medley_400 / im_400) ve 4x100m stilinin tamamı mevcutsa 50/50 hibrit uygula
        if selected_branch in ("medley_400", "im_400") and next_pred.get("expected_seconds_p50") is not None:
            comp_info = self._compute_composite_im_400(ath_df, age_exact)
            if comp_info is not None:
                v3_p50 = float(next_pred["expected_seconds_p50"])
                comp_sec = float(comp_info["pred_comp_seconds"])
                hybrid_p50 = round(0.5 * v3_p50 + 0.5 * comp_sec, 2)
                shift = hybrid_p50 - v3_p50
                next_pred["expected_seconds_p50"] = hybrid_p50
                if next_pred.get("cqr_low_seconds_p10") is not None:
                    next_pred["cqr_low_seconds_p10"] = round(float(next_pred["cqr_low_seconds_p10"]) + shift, 2)
                if next_pred.get("cqr_high_seconds_p90") is not None:
                    next_pred["cqr_high_seconds_p90"] = round(float(next_pred["cqr_high_seconds_p90"]) + shift, 2)
                next_pred["prediction_method"] = "hybrid_50_50_im400"
                next_pred["v3_p50_seconds"] = v3_p50
                next_pred["composite_im_seconds"] = comp_sec

        # Genel Branş Güç Profili (tüm branşlar x mesafeler üzerinde z_adj_age bazlı en iyi branch_percentile)
        stroke_tr_map = {
            "free": "Serbest",
            "medley": "Karışık",
            "fly": "Kelebek",
            "breast": "Kurbağalama",
            "back": "Sırtüstü",
        }
        stroke_best_pct: Dict[str, Optional[int]] = {k: None for k in stroke_tr_map}
        dist_best_pct: Dict[str, Optional[int]] = {"sprint": None, "middle": None, "long": None}

        if not ath_adj.empty and "z_perf_target" in ath_adj.columns:
            for (st_k, d_k), grp in ath_adj.groupby(["stil", "mesafe"]):
                st_s = str(st_k).strip().lower()
                d_i = int(d_k)
                z_s = pd.to_numeric(grp["z_perf_target"], errors="coerce").dropna()
                if z_s.empty:
                    continue
                pct_v = int(classify_tier_from_z(float(z_s.max()))["percentile"])
                if st_s in stroke_best_pct:
                    cur_st = stroke_best_pct[st_s]
                    if cur_st is None or pct_v < cur_st:
                        stroke_best_pct[st_s] = pct_v
                dg_key = "sprint" if d_i <= 100 else ("middle" if d_i == 200 else "long")
                cur_dg = dist_best_pct[dg_key]
                if cur_dg is None or pct_v < cur_dg:
                    dist_best_pct[dg_key] = pct_v

        raced_strokes = [(k, v) for k, v in stroke_best_pct.items() if v is not None]
        raced_strokes.sort(key=lambda x: x[1])  # type: ignore[arg-type]
        unraced_strokes = [(k, None) for k, v in stroke_best_pct.items() if v is None]
        best_stroke_key = raced_strokes[0][0] if raced_strokes else None
        best_stroke_tr = stroke_tr_map[best_stroke_key] if best_stroke_key else None

        strokes_list = [
            {
                "stroke": k,
                "label": stroke_tr_map[k],
                "percentile": v,
                "is_best": (k == best_stroke_key),
            }
            for k, v in (raced_strokes + unraced_strokes)
        ]

        dg_defs = [
            ("sprint", "Sprint (50–100m)"),
            ("middle", "Orta Mesafe (200m)"),
            ("long", "Uzun Mesafe (400m+)"),
        ]
        valid_dg = [(k, v) for k, v in dist_best_pct.items() if v is not None]
        best_dg_key = min(valid_dg, key=lambda x: x[1])[0] if valid_dg else None  # type: ignore[arg-type]
        dist_groups_list = [
            {
                "key": k,
                "label": lbl,
                "percentile": dist_best_pct[k],
                "is_best": (k == best_dg_key),
            }
            for k, lbl in dg_defs
        ]

        branch_power_profile = {
            "best_stroke": best_stroke_tr,
            "strokes": strokes_list,
            "distance_groups": dist_groups_list,
        }

        return {
            "profile": profile_block,
            "current_best_seconds": round(cur_best_sec, 2),
            "branch_analysis": branch_analysis,
            "goal_ladder": goal_ladder,
            "next_race_prediction": next_pred,
            "branch_power_profile": branch_power_profile,
            "peer_comparison_chart": self._build_peer_comparison_chart(
                sporcu_id=int(sporcu_id),
                cinsiyet=cinsiyet,
                age_int=age_int,
                age_exact=age_exact,
                selected_branch=selected_branch,
                stil_sel=stil_sel,
                mesafe_sel=mesafe_sel,
                br_df=br_df,
                branch_percentile=branch_percentile,
                next_pred=next_pred,
            ),
        }

    def _build_peer_comparison_chart(
        self,
        sporcu_id: int,
        cinsiyet: str,
        age_int: int,
        age_exact: float,
        selected_branch: str,
        stil_sel: str,
        mesafe_sel: int,
        br_df: pd.DataFrame,
        branch_percentile: Optional[int],
        next_pred: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        if br_df.empty or branch_percentile is None:
            return None

        br_clean = br_df[["event_date", "derece_saniye", "age_int", "z_perf_target"]].copy()
        br_clean["dt"] = pd.to_datetime(br_clean["event_date"], errors="coerce")
        br_clean["sec"] = pd.to_numeric(br_clean["derece_saniye"], errors="coerce")
        br_clean["age_r"] = pd.to_numeric(br_clean["age_int"], errors="coerce").fillna(age_int).astype(int)
        br_clean["z_r"] = pd.to_numeric(br_clean["z_perf_target"], errors="coerce")
        br_clean = br_clean[br_clean["dt"].notna() & br_clean["sec"].notna() & np.isfinite(br_clean["sec"])].sort_values("dt")
        if br_clean.empty:
            return None

        # Son 18 ay (548 gün)
        max_dt = br_clean["dt"].max()
        cutoff_dt = max_dt - pd.Timedelta(days=548)

        # Kümülatif PB takibi tüm branş geçmişi üzerinden
        best_so_far = float("inf")
        athlete_series: List[Dict[str, Any]] = []
        ath_days: List[int] = []
        ath_ages: List[int] = []
        recent_z_adj: List[float] = []
        epoch = pd.Timestamp("1970-01-01")
        for r in br_clean.itertuples(index=False):
            sec_v = float(r.sec)
            is_pb = sec_v < best_so_far - 1e-6
            if is_pb:
                best_so_far = sec_v
            if r.dt >= cutoff_dt:
                athlete_series.append({
                    "date": r.dt.strftime("%Y-%m-%d"),
                    "sec": round(sec_v, 2),
                    "is_pb": bool(is_pb),
                })
                ath_days.append(int((r.dt - epoch).days))
                ar = int(np.clip(int(r.age_r), 7, 20))
                ath_ages.append(ar)
                if pd.notna(r.z_r) and np.isfinite(float(r.z_r)):
                    ab_r = "11-12" if ar <= 12 else ("13-14" if ar <= 14 else ("15-16" if ar <= 16 else "17+"))
                    off_r = self.ageband_offset_map.get(
                        (ab_r, str(stil_sel).lower(), int(mesafe_sel)),
                        self.global_offset_map.get((str(stil_sel).lower(), int(mesafe_sel)), 0.0),
                    )
                    recent_z_adj.append(float(r.z_r) - off_r)

        if not athlete_series:
            return None

        c_norm = normalize_gender(cinsiyet) or str(cinsiyet).upper()
        age_c = int(np.clip(int(age_int), 7, 20))

        # Son 18 aylık seviyeyi merkez al (yoksa tüm kariyer branch_percentile fallback)
        if recent_z_adj:
            max_rec_z = max(recent_z_adj)
            p_center = float(classify_tier_from_z(max_rec_z)["percentile"])
        else:
            p_center = float(branch_percentile)

        cutoff_day = int((cutoff_dt - epoch).days)

        def _get_peer_sids_in_cell(age_key: int, lp: float, hp: float) -> Tuple[Optional[Dict[str, np.ndarray]], np.ndarray]:
            cd = self._peer_group_index.get((c_norm, age_key, str(stil_sel).lower(), int(mesafe_sel)))
            if cd is None or len(cd["sid"]) == 0:
                return None, np.array([], dtype=np.int64)
            sids = cd["sid"]
            days = cd["day"]
            zs = cd["z"]
            ab_k = "11-12" if age_key <= 12 else ("13-14" if age_key <= 14 else ("15-16" if age_key <= 16 else "17+"))
            off_k = self.ageband_offset_map.get(
                (ab_k, str(stil_sel).lower(), int(mesafe_sel)),
                self.global_offset_map.get((str(stil_sel).lower(), int(mesafe_sel)), 0.0),
            )
            m_rec = (days >= cutoff_day) & (sids != int(sporcu_id))
            if not np.any(m_rec):
                return cd, np.array([], dtype=np.int64)
            rec_df = pd.DataFrame({
                "sid": sids[m_rec],
                "z_adj": zs[m_rec].astype(np.float64) - off_k,
            })
            peer_best_z = rec_df.groupby("sid", sort=False)["z_adj"].max()
            peer_sids_all = peer_best_z.index.to_numpy(dtype=np.int64)
            z_vals = peer_best_z.to_numpy(dtype=np.float64)
            cdf_vals = 0.5 * (1.0 + np.array([math.erf(zv / math.sqrt(2.0)) for zv in z_vals]))
            pct_vals = np.clip(np.rint((1.0 - cdf_vals) * 100.0), 1.0, 100.0)
            return cd, peer_sids_all[(pct_vals >= lp) & (pct_vals <= hp)]

        half_widths = [1, 2, 3, 5, 7.5, 10]
        used_hw: float = 10
        cohort_n = 0
        low_sample = True
        lo_p = max(1.0, p_center - 10.0)
        hi_p = min(99.0, p_center + 10.0)

        for hw in half_widths:
            lp = max(1.0, p_center - float(hw))
            hp = min(99.0, p_center + float(hw))
            _, sel_sids = _get_peer_sids_in_cell(age_c, lp, hp)
            if len(sel_sids) >= 30:
                used_hw = hw
                lo_p, hi_p = lp, hp
                cohort_n = int(len(sel_sids))
                low_sample = False
                break
        if low_sample:
            _, sel_sids = _get_peer_sids_in_cell(age_c, lo_p, hi_p)
            cohort_n = int(len(sel_sids))

        # İlk ve son yarış arasında aylık örnekleme (en fazla 13 nokta, başlangıç ve bitiş dahil)
        first_day = ath_days[0]
        last_day = ath_days[-1]
        span_days = max(0, last_day - first_day)
        if span_days <= 0 or len(ath_days) < 2:
            sample_days = [first_day]
        else:
            n_steps = min(13, max(2, int(round(span_days / 30.4375)) + 1))
            sample_days = [
                int(round(first_day + (i / (n_steps - 1)) * span_days))
                for i in range(n_steps)
            ]

        # Her aylık nokta için LOCF (o tarihe kadarki son yarış / son 2 yarış medyanı; < 5 yaşıtsa interpolasyon)
        cell_cache: Dict[int, Optional[pd.DataFrame]] = {}
        raw_band: List[Optional[Tuple[float, float, float]]] = []
        sample_dates: List[str] = []

        for d_m in sample_days:
            dt_m = epoch + pd.Timedelta(days=int(d_m))
            sample_dates.append(dt_m.strftime("%Y-%m-%d"))

            # O tarihteki sporcu yaşı (en son geçmiş yarışın age_r değeri)
            age_r = ath_ages[0]
            for ad_i, ag_i in zip(ath_days, ath_ages):
                if ad_i <= d_m:
                    age_r = ag_i
                else:
                    break

            if age_r not in cell_cache:
                cd_r, sids_r = _get_peer_sids_in_cell(age_r, lo_p, hi_p)
                if cd_r is not None and len(sids_r) > 0:
                    m_r = np.isin(cd_r["sid"], sids_r)
                    cdf_r = pd.DataFrame({
                        "sid": cd_r["sid"][m_r],
                        "day": cd_r["day"][m_r],
                        "sec": cd_r["sec"][m_r].astype(np.float64),
                    }).sort_values(["sid", "day"])
                    cell_cache[age_r] = cdf_r
                else:
                    cell_cache[age_r] = None

            sub_df = cell_cache[age_r]
            if sub_df is None or sub_df.empty:
                raw_band.append(None)
                continue

            # LOCF: Her yaşıtın d_m tarihine kadar yüzmüş olduğu en son 2 yarışının medyanı
            up_to = sub_df[sub_df["day"] <= d_m]
            if up_to.empty:
                raw_band.append(None)
                continue
            locf_secs = up_to.groupby("sid", sort=False)["sec"].apply(lambda s: float(s.tail(2).median())).to_numpy(dtype=np.float64)
            if len(locf_secs) >= 5:
                q25, q50, q75 = np.percentile(locf_secs, [25, 50, 75])
                raw_band.append((float(q25), float(q50), float(q75)))
            else:
                raw_band.append(None)

        # Seyrek ara ayları lineer interpolasyon ile doldur (kenarları en yakın geçerli noktayla tamamla)
        valid_idx = [idx for idx, val in enumerate(raw_band) if val is not None]
        peer_band_series: List[Dict[str, Any]] = []
        if valid_idx:
            n_b = len(raw_band)
            lows = np.full(n_b, np.nan, dtype=float)
            meds = np.full(n_b, np.nan, dtype=float)
            highs = np.full(n_b, np.nan, dtype=float)
            for idx in valid_idx:
                lows[idx], meds[idx], highs[idx] = raw_band[idx]  # type: ignore[misc]
            x_all = np.arange(n_b, dtype=float)
            x_val = np.array(valid_idx, dtype=float)
            lows = np.interp(x_all, x_val, lows[valid_idx])
            meds = np.interp(x_all, x_val, meds[valid_idx])
            highs = np.interp(x_all, x_val, highs[valid_idx])
            for idx, d_str in enumerate(sample_dates):
                if np.isfinite(lows[idx]) and np.isfinite(meds[idx]) and np.isfinite(highs[idx]):
                    peer_band_series.append({
                        "date": d_str,
                        "low_sec": round(float(lows[idx]), 2),
                        "med_sec": round(float(meds[idx]), 2),
                        "high_sec": round(float(highs[idx]), 2),
                    })

        lo_i = int(round(lo_p))
        hi_i = int(round(hi_p))
        forecast_point = {
            "p50_sec": next_pred.get("expected_seconds_p50"),
            "cqr_low_sec": next_pred.get("cqr_low_seconds_p10"),
            "cqr_high_sec": next_pred.get("cqr_high_seconds_p90"),
        }

        return {
            "branch": selected_branch,
            "cohort_label": f"Benzer seviye yaşıtlar (%{lo_i}–%{hi_i} dilimi)",
            "cohort_pct_range": [lo_i, hi_i],
            "used_half_width": used_hw,
            "cohort_n": cohort_n,
            "low_sample": low_sample,
            "athlete_series": athlete_series,
            "peer_band_series": peer_band_series,
            "forecast_point": forecast_point,
        }
