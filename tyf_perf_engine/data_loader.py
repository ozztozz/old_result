# -*- coding: utf-8 -*-
"""
data_loader.py
==============
`yuzme_server_copy.db` SQLite veritabanından salt-okunur (`?mode=ro`) olarak
yarış, sporcu, kulüp ve müsabaka verilerini yükler ve standartlaştırır.

Kurallar:
- Veritabanında hiçbir değişiklik yapılmaz.
- `yaris_sonuclari.sporcu_kulup_tarihce_id` yerine doğrudan `yaris_sonuclari.kulup_id`
  kullanılır (tarihçe ID'leri %79.4 oranında tutarsız olduğu için).
- Okul takımları (`okul_mu = 1`) ve ferdi kayıtlar işaretlenir; kulüp puanlamasında
  okul takımları hariç tutulur.
"""

from __future__ import annotations

import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = _REPO_ROOT / "database" / "yuzme_server_copy.db"

_YUZME_PROJESI = _REPO_ROOT / "yuzme_projesi"
if str(_YUZME_PROJESI) not in sys.path:
    sys.path.insert(0, str(_YUZME_PROJESI))

from mobile_api.utils import detect_course, map_stroke  # noqa: E402
from sonuclar.sqlite_tr import is_ferdi_club  # noqa: E402


def normalize_gender(raw: object) -> Optional[str]:
    """Türkçe büyük/küçük harf duyarsız cinsiyet normalizasyonu ('M' / 'F')."""
    if raw is None or (isinstance(raw, float) and np.isnan(raw)):
        return None
    s = unicodedata.normalize("NFC", str(raw)).strip().upper()
    if not s:
        return None
    if s in ("M", "E", "MALE") or "ERKEK" in s:
        return "M"
    if s in ("F", "K", "FEMALE", "W") or "KADIN" in s or "KADİN" in s or "KIZ" in s or "BAYAN" in s:
        return "F"
    return None


def load_race_results(
    db_path: Path | str = DEFAULT_DB_PATH,
    min_date: str = "2020-01-01",
    max_date: str = "2026-12-31",
    valid_only: bool = True,
    exclude_schools_from_club_flag: bool = True,
) -> pd.DataFrame:
    """
    Müsabaka sonuçlarını salt-okunur modda yükler ve temel temizlik sütunlarını üretir.

    Parametreler
    ------------
    db_path : SQLite dosya yolu.
    min_date, max_date : Müsabaka başlangıç tarihi aralığı (YYYY-MM-DD).
    valid_only : True ise yalnızca GEÇERLİ/BERABERLİK ve derece_saniye > 0 kayıtları döner.
    exclude_schools_from_club_flag : `is_club_evaluable` sütununu okul ve ferdi hariç işaretler.
    """
    db_uri = f"file:{Path(db_path).resolve()}?mode=ro"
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
            y.mesafe,
            y.stil,
            y.derece_saniye,
            y.puan AS fina_puan,
            y.zaman_kontrolu,
            y.sira,
            y.baraj,
            e.musabaka_adi,
            e.sehir AS event_sehir,
            e.yaris_tarihi_baslangic AS event_date,
            e.havuz AS event_havuz,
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
        df = pd.read_sql_query(query, conn, params=(min_date, max_date))
    finally:
        conn.close()

    if df.empty:
        return df

    # Tarih ve sürekli yaş hesabı
    dt = pd.to_datetime(df["event_date"], errors="coerce")
    df = df[dt.notna()].copy()
    dt = dt.loc[df.index]
    df["event_dt"] = dt
    df["year"] = dt.dt.year.astype(int)
    df["month"] = dt.dt.month.astype(int)
    df["ym"] = dt.dt.strftime("%Y-%m")
    # Sürekli zaman (yıl cinsinden, ör. 2025.50) ve sürekli yaş
    df["time_years"] = df["year"] + (dt.dt.dayofyear - 0.5) / 365.25

    df["dogum_yili"] = pd.to_numeric(df["dogum_yili"], errors="coerce")
    df = df[df["dogum_yili"].between(1930, 2021)].copy()
    df["dogum_yili"] = df["dogum_yili"].astype(int)
    df["age_int"] = df["year"] - df["dogum_yili"]
    # Takvim yılı başlangıcına göre sürekli yaş (yaş geçişlerinde basamak sıçramasını önler)
    df["age_exact"] = df["time_years"] - df["dogum_yili"]

    # Cinsiyet, branş ve havuz normalizasyonu
    df["gender"] = df["raw_gender"].apply(normalize_gender)
    df["stroke"] = df["stil"].apply(lambda s: map_stroke(s) if pd.notna(s) else None)
    df["mesafe"] = pd.to_numeric(df["mesafe"], errors="coerce")
    df = df[df["gender"].isin(["M", "F"]) & df["stroke"].notna() & df["mesafe"].notna()].copy()
    df["mesafe"] = df["mesafe"].astype(int)
    df["ev_key"] = df["stroke"].str.upper() + "_" + df["mesafe"].astype(str)

    # Havuz ayrımı: events.havuz çoğu zaman NULL olduğu için müsabaka adından tespit edilir
    event_course_map = (
        df[["event_id", "musabaka_adi", "event_havuz"]]
        .drop_duplicates("event_id")
        .set_index("event_id")
    )
    def _resolve_course(row: pd.Series) -> str:
        c = detect_course(row["musabaka_adi"])
        if c in ("LC", "SC"):
            return "LCM" if c == "LC" else "SCM"
        h = str(row["event_havuz"] or "").lower()
        if "25" in h and "50" not in h:
            return "SCM"
        return "LCM"

    course_lookup = event_course_map.apply(_resolve_course, axis=1).to_dict()
    df["course"] = df["event_id"].map(course_lookup)

    # 100m karışık yalnızca kısa kulvarda (SCM) geçerlidir
    df = df[~((df["course"] == "LCM") & (df["ev_key"] == "MEDLEY_100"))].copy()

    # Kulüp değerlendirme uygunluğu (okul takımları ve ferdi hariç)
    ferdi_mask = df["kulup_adi"].fillna("").apply(is_ferdi_club)
    df["is_ferdi"] = ferdi_mask
    if exclude_schools_from_club_flag:
        df["is_club_evaluable"] = (df["okul_mu"] == 0) & (~df["is_ferdi"]) & df["kulup_id"].notna()
    else:
        df["is_club_evaluable"] = (~df["is_ferdi"]) & df["kulup_id"].notna()

    # Geçerlilik filtresi (`2026-12` canlı kayıtlarında zaman_kontrolu NULL olabildiği için sira kontrolü eklenir)
    if valid_only:
        zk_norm = df["zaman_kontrolu"].fillna("").astype(str).str.strip().str.upper()
        sira_norm = df["sira"].fillna("").astype(str).str.strip().str.upper()
        bad_sira = sira_norm.isin(["DQ", "DSQ", "DİSKALİFİYE", "DNS", "DNF", "NS", "NT"])
        valid_zk = zk_norm.isin(["GEÇERLİ", "BERABERLİK"]) | ((zk_norm == "") & (~bad_sira))
        df = df[
            valid_zk
            & df["derece_saniye"].notna()
            & (df["derece_saniye"] > 0)
        ].copy()

    # Log-süre dönüşümü: y = -ln(t) -> büyük değer = daha hızlı, farkı = % gelişim
    df["derece_saniye"] = df["derece_saniye"].astype(float)
    df["log_perf"] = -np.log(df["derece_saniye"])

    return df.reset_index(drop=True)
