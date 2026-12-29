# -*- coding: utf-8 -*-
"""
tyf_perf_engine/features/base_loader.py
=======================================
Salt-okunur (?mode=ro) veri yükleme, temizlik, yaş kurtarma, MAD filtresi
ve fold-bazlı dondurulmuş referans dağılımı normalizasyonu.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import unicodedata
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor, Ridge

from .config import BRANCH_TO_ID, OLYMPIC_EVENTS, PROVINCE_TO_REGION, ROOT_DIR, STROKE_TO_ID, FeatureConfig

sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))
from mobile_api.utils import detect_course, map_stroke  # noqa: E402
from sonuclar.sqlite_tr import is_ferdi_club  # noqa: E402


def normalize_tr_ascii(text: object) -> str:
    if text is None or (isinstance(text, float) and np.isnan(text)):
        return ""
    s = unicodedata.normalize("NFC", str(text)).strip().lower()
    tr_map = str.maketrans("çğıöşüâîû", "cgiosuaiu")
    return s.translate(tr_map)


def map_province_to_region(province: object) -> str:
    key = normalize_tr_ascii(province)
    if not key:
        return "diger"
    for p_key, reg in PROVINCE_TO_REGION.items():
        if p_key in key:
            return reg
    return "diger"


def normalize_gender(raw: object) -> Optional[str]:
    if raw is None or (isinstance(raw, float) and np.isnan(raw)):
        return None
    s = unicodedata.normalize("NFC", str(raw)).strip().upper()
    if not s or "KARMA" in s:
        return None
    if s in ("M", "E", "MALE") or "ERKEK" in s:
        return "M"
    if s in ("F", "K", "FEMALE", "W") or "KADIN" in s or "KADİN" in s or "KIZ" in s or "BAYAN" in s:
        return "F"
    return None


def resolve_course(musabaka_adi: object, event_havuz: object) -> str:
    c = detect_course(str(musabaka_adi or ""))
    if c == "LC":
        return "LCM"
    if c == "SC":
        return "SCM"
    h = str(event_havuz or "").lower()
    if "25" in h and "50" not in h:
        return "SCM"
    return "LCM"


def classify_event_level(musabaka_adi: object, kaynak_turu: object) -> str:
    name = unicodedata.normalize("NFC", str(musabaka_adi or "")).upper()
    src = str(kaynak_turu or "").upper()
    if any(
        kw in name
        for kw in (
            "TÜRKİYE", "TURKIYE", "MİLLİ TAKIM", "MILLI TAKIM",
            "ŞAMPİYONASI", "SAMPIYONASI", "KULÜPLER ARASI", "KULUPLER ARASI",
            "ULUSAL GELİŞİM", "ULUSAL GELISIM", "ANADOLU YILDIZLAR", "OKUL SPORLARI TÜRKİYE",
        )
    ) or src.startswith("TYF_"):
        if any(ikw in name for ikw in ("İL VİZE", "IL VIZE", "İL BİRİNCİLİĞİ", "IL BIRINCILIGI", "İL ELEME", "IL ELEME", "MAHALLİ", "MAHALLI")):
            return "Il"
        return "Ulusal"
    if any(kw in name for kw in ("BÖLGE", "BOLGE", "GRUP", "MARMARA", "EGE", "AKDENİZ", "AKDENIZ", "KARADENİZ", "KARADENIZ", "İÇ ANADOLU", "DOĞU ANADOLU", "GÜNEYDOĞU")):
        return "Bolge"
    return "Il"


def _age_features(age_exact: np.ndarray) -> np.ndarray:
    a = np.clip(age_exact, 7.0, 35.0)
    ac = (a - 13.0) / 5.0
    a_sat = np.tanh((a - 13.0) / 4.0)
    return np.column_stack([ac, ac ** 2, a_sat])


def fit_frozen_reference(train_df: pd.DataFrame, cfg: FeatureConfig) -> Tuple[pd.DataFrame, Dict[str, Dict[str, float]], str]:
    """
    Yalnızca eğitim verisinden referans hücre istatistiklerini ve sürekli yaş eğrilerini dondurur.
    Döner: (ref_cells_df, curve_params_dict, sha256_hash)
    """
    curve_params: Dict[str, Dict[str, float]] = {}
    for (g_code, st, dist), grp in train_df.groupby(["cinsiyet", "stil", "mesafe"]):
        agg = grp.groupby(["year", "sporcu_id"], as_index=False).agg(
            log_perf=("log_perf", "max"), age_exact=("age_exact", "mean")
        )
        X = _age_features(agg["age_exact"].to_numpy(dtype=float))
        y = agg["log_perf"].to_numpy(dtype=float)
        if len(agg) >= 20:
            try:
                reg = HuberRegressor(alpha=2.0, max_iter=300).fit(X, y)
                intercept, coef = float(reg.intercept_), reg.coef_.copy()
            except Exception:
                reg = Ridge(alpha=2.0).fit(X, y)
                intercept, coef = float(reg.intercept_), reg.coef_.copy()
        else:
            reg = Ridge(alpha=5.0).fit(X, y)
            intercept, coef = float(reg.intercept_), reg.coef_.copy()

        resid = y - (intercept + X @ coef)
        mad_all = max(cfg.min_scale, float(np.median(np.abs(resid - np.median(resid)))) * 1.4826)
        pos = resid[resid >= 0.0]
        neg = -resid[resid < 0.0]
        sc_fast = max(cfg.min_scale, float(np.median(pos)) * 1.4826) if len(pos) >= 10 else mad_all
        sc_slow = max(cfg.min_scale, float(np.median(neg)) * 1.4826) if len(neg) >= 10 else mad_all
        curve_params[f"{g_code}|{st}|{dist}"] = {
            "intercept": intercept,
            "coef_ac": float(coef[0]),
            "coef_ac2": float(coef[1]),
            "coef_tanh": float(coef[2]),
            "scale_fast": sc_fast,
            "scale_slow": sc_slow,
        }

    ref_rows = []
    for (g_code, st, dist, age_i), grp in train_df.groupby(["cinsiyet", "stil", "mesafe", "age_int"]):
        lp = grp["log_perf"].to_numpy(dtype=float)
        n_res = int(len(grp))
        med_lp = float(np.median(lp))
        diff = lp - med_lp
        pos = diff[diff >= 0.0]
        neg = -diff[diff < 0.0]
        mad_lp = max(cfg.min_scale, float(np.median(np.abs(diff))) * 1.4826)
        sc_fast = max(cfg.min_scale, float(np.median(pos)) * 1.4826) if len(pos) >= 10 else mad_lp
        sc_slow = max(cfg.min_scale, float(np.median(neg)) * 1.4826) if len(neg) >= 10 else mad_lp
        # p05 saniye (en hızlı %5 -> log_perf'te 95. yüzdelik)
        p05_lp = float(np.percentile(lp, 95))
        ref_rows.append({
            "cinsiyet": g_code,
            "stil": st,
            "mesafe": int(dist),
            "age_int": int(age_i),
            "ref_n_results": n_res,
            "ref_med_lp": med_lp,
            "ref_scale_fast": sc_fast,
            "ref_scale_slow": sc_slow,
            "ref_p05_lp": p05_lp,
        })

    ref_df = pd.DataFrame(ref_rows).sort_values(["cinsiyet", "stil", "mesafe", "age_int"]).reset_index(drop=True)
    payload = json.dumps({"curve": curve_params, "n_cells": len(ref_df)}, sort_keys=True).encode("utf-8")
    ref_hash = hashlib.sha256(payload).hexdigest()
    return ref_df, curve_params, ref_hash


def apply_frozen_reference(
    df: pd.DataFrame,
    ref_df: pd.DataFrame,
    curve_params: Dict[str, Dict[str, float]],
    cfg: FeatureConfig,
    prefix: str = "",
) -> pd.DataFrame:
    """Dondurulmuş referansı tüm satırlara uygular (yetersiz hücrelerde sürekli eğri fallback)."""
    merged = df.merge(
        ref_df,
        on=["cinsiyet", "stil", "mesafe", "age_int"],
        how="left",
    )
    n = len(merged)
    mu = np.empty(n, dtype=float)
    sc_f = np.empty(n, dtype=float)
    sc_s = np.empty(n, dtype=float)
    p05_lp = np.empty(n, dtype=float)

    ref_n = merged["ref_n_results"].fillna(0).to_numpy(dtype=int)
    use_cell = ref_n >= cfg.min_ref_cell_n

    # Hücre yeterli olanlar
    mu[use_cell] = merged.loc[use_cell, "ref_med_lp"].to_numpy(dtype=float)
    sc_f[use_cell] = merged.loc[use_cell, "ref_scale_fast"].to_numpy(dtype=float)
    sc_s[use_cell] = merged.loc[use_cell, "ref_scale_slow"].to_numpy(dtype=float)
    p05_lp[use_cell] = merged.loc[use_cell, "ref_p05_lp"].to_numpy(dtype=float)

    # Fallback: sürekli yaş eğrisi
    fb_mask = ~use_cell
    if fb_mask.any():
        X_all = _age_features(merged["age_exact"].to_numpy(dtype=float))
        for (g_code, st, dist), idx in merged.loc[fb_mask].groupby(["cinsiyet", "stil", "mesafe"]).groups.items():
            pos = merged.index.get_indexer(idx)
            cp = curve_params.get(f"{g_code}|{st}|{dist}")
            if cp is not None:
                Xf = X_all[pos]
                mu_v = cp["intercept"] + cp["coef_ac"] * Xf[:, 0] + cp["coef_ac2"] * Xf[:, 1] + cp["coef_tanh"] * Xf[:, 2]
                mu[pos] = mu_v
                sc_f[pos] = cp["scale_fast"]
                sc_s[pos] = cp["scale_slow"]
                p05_lp[pos] = mu_v + 1.64485 * cp["scale_fast"]
            else:
                mu[pos] = float(merged["log_perf"].median())
                sc_f[pos] = 0.12
                sc_s[pos] = 0.12
                p05_lp[pos] = mu[pos] + 1.64485 * 0.12

    lp = merged["log_perf"].to_numpy(dtype=float)
    diff = lp - mu
    z_perf = np.where(diff >= 0.0, diff / sc_f, diff / sc_s)
    z_p05 = (p05_lp - mu) / sc_f

    out = pd.DataFrame(index=df.index)
    out[f"{prefix}z_perf_target"] = z_perf
    out[f"{prefix}z_p05_ref"] = z_p05
    out[f"{prefix}ref_n_results"] = ref_n
    out[f"{prefix}ref_used_fallback"] = ~use_cell
    return out


def load_clean_base_dataset(db_path: Path, cfg: FeatureConfig) -> Tuple[pd.DataFrame, Dict[str, object]]:
    """
    Salt-okunur DB'den temizlenmiş 50m (LCM) 7-20 yaş 17 olimpik branş veri setini yükler.
    """
    dq_audit: Dict[str, object] = {}
    db_uri = f"file:{db_path.resolve()}?mode=ro"
    conn = sqlite3.connect(db_uri, uri=True)
    try:
        query = """
        SELECT
            y.id AS result_id,
            y.sporcu_id,
            y.kulup_id,
            y.event_id,
            COALESCE(NULLIF(TRIM(y.cinsiyet), ''), s.cinsiyet) AS raw_gender,
            s.dogum_yili,
            y.hesaplanan_yas,
            y.mesafe,
            y.stil,
            y.derece_saniye,
            y.sira,
            y.zaman_kontrolu,
            y.kaynak_turu AS y_kaynak_turu,
            y.sporcu_maskeli,
            y.tahmini_saat,
            e.musabaka_adi,
            e.sehir AS event_sehir,
            e.yaris_tarihi_baslangic AS event_date,
            e.havuz AS event_havuz,
            e.kaynak_turu AS e_kaynak_turu,
            k.kulup_adi,
            k.il AS kulup_il,
            COALESCE(k.okul_mu, 0) AS okul_mu
        FROM yaris_sonuclari y
        JOIN events e ON e.id = y.event_id
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN kulupler k ON k.id = y.kulup_id
        WHERE e.yaris_tarihi_baslangic IS NOT NULL
          AND e.yaris_tarihi_baslangic >= ?
          AND e.yaris_tarihi_baslangic <= ?
        """
        df = pd.read_sql_query(query, conn, params=(cfg.min_date, cfg.max_date))
    finally:
        conn.close()

    dq_audit["01_window_raw_rows"] = int(len(df))

    # 1. 50m LCM filtresi
    ev_meta = df[["event_id", "musabaka_adi", "event_havuz", "e_kaynak_turu"]].drop_duplicates("event_id").copy()
    ev_meta["course"] = ev_meta.apply(lambda r: resolve_course(r["musabaka_adi"], r["event_havuz"]), axis=1)
    ev_meta["musabaka_seviyesi"] = ev_meta.apply(lambda r: classify_event_level(r["musabaka_adi"], r["e_kaynak_turu"]), axis=1)
    df = df.merge(ev_meta[["event_id", "course", "musabaka_seviyesi"]], on="event_id", how="left")
    df = df[df["course"] == "LCM"].copy()
    dq_audit["02_after_50m_lcm"] = int(len(df))

    # 2. 17 olimpik branş + M/F + bireysel
    df["cinsiyet"] = df["raw_gender"].apply(normalize_gender)
    is_bayrak = df["stil"].fillna("").str.upper().str.contains("BAYRAK")
    df["stil"] = df["stil"].apply(lambda s: map_stroke(s) if pd.notna(s) else None)
    df["mesafe_int"] = pd.to_numeric(df["mesafe"], errors="coerce")
    valid_ol = df.apply(
        lambda r: r["stil"] in OLYMPIC_EVENTS and pd.notna(r["mesafe_int"]) and int(r["mesafe_int"]) in OLYMPIC_EVENTS[r["stil"]],
        axis=1,
    )
    df = df[df["cinsiyet"].isin(["M", "F"]) & (~is_bayrak) & valid_ol].copy()
    df["mesafe"] = df["mesafe_int"].astype(int)
    df["ev_key"] = df["stil"] + "_" + df["mesafe"].astype(str)
    df["branch_id"] = df["ev_key"].map(BRANCH_TO_ID).astype(int)
    df["stroke_id"] = df["stil"].map(STROKE_TO_ID).astype(int)
    dq_audit["03_after_olympic_17_mf"] = int(len(df))

    # 3. Geçerlilik
    zk = df["zaman_kontrolu"].fillna("").astype(str).str.strip().str.upper()
    sira = df["sira"].fillna("").astype(str).str.strip().str.upper()
    kt = df["y_kaynak_turu"].fillna("").astype(str).str.strip().str.upper()
    has_time = df["derece_saniye"].notna() & (df["derece_saniye"] > 0)
    bad_sira = sira.isin(["DISK.", "DISK", "DİSK", "DİSK.", "DQ", "DSQ", "DİSKALİFİYE", "DNS", "DNF", "NS", "NT", "EXH"])
    df = df[(zk.isin(["GEÇERLİ", "BERABERLİK"]) & has_time) | ((zk == "") & (kt == "CANLI_SONUC") & has_time & (~bad_sira))].copy()
    df["derece_saniye"] = df["derece_saniye"].astype(float)
    dq_audit["04_after_validity"] = int(len(df))

    # 4. Yaş kurtarma ve 7-20 sınırı
    dt = pd.to_datetime(df["event_date"], errors="coerce")
    df = df[dt.notna()].copy()
    dt = dt.loc[df.index]
    df["event_dt"] = dt
    df["date_days"] = (dt - pd.Timestamp("1970-01-01")).dt.days.astype(np.int64)
    df["year"] = dt.dt.year.astype(int)
    df["month"] = dt.dt.month.astype(int)
    df["time_years"] = df["year"] + (dt.dt.dayofyear - 0.5) / 365.25

    # tahmini_saat parsing (HH:MM)
    saat_str = df["tahmini_saat"].fillna("").astype(str).str.strip()
    saat_match = saat_str.str.extract(r"^(\d{1,2}):(\d{2})")
    hh = pd.to_numeric(saat_match[0], errors="coerce")
    mm = pd.to_numeric(saat_match[1], errors="coerce")
    valid_hm = hh.between(0, 23) & mm.between(0, 59)
    df["has_start_time"] = valid_hm.to_numpy()
    df["event_timestamp_sec"] = np.where(
        valid_hm,
        df["date_days"] * 86400 + hh.fillna(0).astype(np.int64) * 3600 + mm.fillna(0).astype(np.int64) * 60,
        -1,
    )

    df["dogum_yili"] = pd.to_numeric(df["dogum_yili"], errors="coerce")
    hy = pd.to_numeric(df["hesaplanan_yas"], errors="coerce")
    df["yas_kaynagi"] = np.where(hy.notna(), "ham", "kurtarildi")
    df["age_int"] = np.where(hy.notna(), hy, df["year"] - df["dogum_yili"])
    df = df[df["age_int"].notna() & df["age_int"].between(cfg.age_min, cfg.age_max)].copy()
    df["age_int"] = df["age_int"].astype(int)
    df["age_exact"] = np.where(df["dogum_yili"].notna(), df["time_years"] - df["dogum_yili"], df["age_int"] + 0.5)
    dq_audit["05_after_age_7_20"] = int(len(df))

    # 5. Log-perf ve MAD filtresi
    df["log_perf"] = -np.log(df["derece_saniye"])
    g_cols = ["cinsiyet", "stil", "mesafe", "age_int"]
    stats = df.groupby(g_cols)["log_perf"].agg(
        med="median", mad=lambda x: float(np.median(np.abs(x - np.median(x)))) * 1.4826
    ).reset_index()
    m_mad = df.merge(stats, on=g_cols, how="left")
    scale = m_mad["mad"].clip(lower=cfg.min_scale)
    too_fast = m_mad["log_perf"] > (m_mad["med"] + cfg.mad_k_fast * scale)
    too_slow = (m_mad["age_int"] > 10) & (m_mad["log_perf"] < (m_mad["med"] - cfg.mad_k_slow * scale))
    keep = ~(too_fast | too_slow)
    df = df.loc[keep.values].reset_index(drop=True)
    dq_audit["06_after_mad_filter"] = int(len(df))
    dq_audit["06a_mad_fast_removed"] = int(too_fast.sum())
    dq_audit["06b_mad_slow_removed"] = int(too_slow.sum())

    # 6. Mükerrer (sporcu_id, event_id, branch_id) kontrolü
    # Aynı müsabakada aynı branşta birden fazla yüzüş varsa (ör. eleme+final) her yüzüşü koruyoruz
    # ancak birebir aynı (sporcu_id, event_id, branch_id, derece_saniye) mükerrerlerini sayıp temizliyoruz
    n_before_dedup = len(df)
    df = df.drop_duplicates(subset=["sporcu_id", "event_id", "branch_id", "derece_saniye"]).reset_index(drop=True)
    dq_audit["07_exact_duplicates_removed"] = int(n_before_dedup - len(df))
    dq_audit["08_final_clean_rows"] = int(len(df))

    # 7. İl / Bölge / Ferdi normalize alanları
    df["is_ferdi"] = df["kulup_adi"].fillna("").apply(is_ferdi_club)
    df["province_norm"] = df["kulup_il"].apply(normalize_tr_ascii)
    df["event_province_norm"] = df["event_sehir"].apply(normalize_tr_ascii)
    df["region_norm"] = df["province_norm"].apply(map_province_to_region)
    df["is_home_province"] = np.where(
        (df["province_norm"] != "") & (df["event_province_norm"] != ""),
        (df["province_norm"] == df["event_province_norm"]).astype(float),
        np.nan,
    )

    # Deterministik sıralama
    df = df.sort_values(["sporcu_id", "date_days", "event_timestamp_sec", "result_id"]).reset_index(drop=True)
    return df, dq_audit
