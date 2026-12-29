# -*- coding: utf-8 -*-
"""
build_reference_table.py
========================
50m (LCM) Referans Dağılım Tablosu (Norm Tablosu) Üretim Betiği.

Veritabanına yalnızca salt-okunur (?mode=ro) modda bağlanır.
Çıktılar `output/reference/` dizinine yazılır:
  1. reference_distribution_50m_7_20.csv
  2. reference_curve_params.json
  3. reference_build_audit.json
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
import unicodedata
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor, Ridge

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "database" / "yuzme_server_copy.db"
OUT_DIR = ROOT_DIR / "output" / "reference"

sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))
from mobile_api.utils import detect_course, map_stroke  # noqa: E402
from sonuclar.sqlite_tr import is_ferdi_club  # noqa: E402

OLYMPIC_EVENTS: Dict[str, Tuple[int, ...]] = {
    "free": (50, 100, 200, 400, 800, 1500),
    "back": (50, 100, 200),
    "breast": (50, 100, 200),
    "fly": (50, 100, 200),
    "medley": (200, 400),
}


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
            "TÜRKİYE",
            "TURKIYE",
            "MİLLİ TAKIM",
            "MILLI TAKIM",
            "ŞAMPİYONASI",
            "SAMPIYONASI",
            "KULÜPLER ARASI",
            "KULUPLER ARASI",
            "ULUSAL GELİŞİM",
            "ULUSAL GELISIM",
            "ANADOLU YILDIZLAR",
            "OKUL SPORLARI TÜRKİYE",
        )
    ) or src.startswith("TYF_"):
        if any(ikw in name for ikw in ("İL VİZE", "IL VIZE", "İL BİRİNCİLİĞİ", "IL BIRINCILIGI", "İL ELEME", "IL ELEME", "MAHALLİ", "MAHALLI")):
            return "Il"
        return "Ulusal"
    if any(kw in name for kw in ("BÖLGE", "BOLGE", "GRUP", "MARMARA", "EGE", "AKDENİZ", "AKDENIZ", "KARADENİZ", "KARADENIZ", "İÇ ANADOLU", "DOĞU ANADOLU", "GÜNEYDOĞU")):
        return "Bolge"
    return "Il"


def age_features(age_exact: np.ndarray) -> np.ndarray:
    a = np.clip(age_exact, 7.0, 35.0)
    ac = (a - 13.0) / 5.0
    a_sat = np.tanh((a - 13.0) / 4.0)
    return np.column_stack([ac, ac ** 2, a_sat])


def build_reference_tables(
    db_path: Path = DB_PATH,
    out_dir: Path = OUT_DIR,
    min_date: str = "2023-01-01",
    max_date: str = "2026-12-31",
) -> Dict[str, object]:
    t0 = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    audit_counts: Dict[str, int] = {}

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
            e.musabaka_adi,
            e.yaris_tarihi_baslangic AS event_date,
            e.havuz AS event_havuz,
            e.kaynak_turu AS e_kaynak_turu,
            k.kulup_adi,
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

    audit_counts["01_window_raw_rows"] = int(len(df))

    # 1. Havuz filtresi: yalnızca 50m (LCM)
    ev_meta = df[["event_id", "musabaka_adi", "event_havuz", "e_kaynak_turu"]].drop_duplicates("event_id").copy()
    ev_meta["course"] = ev_meta.apply(lambda r: resolve_course(r["musabaka_adi"], r["event_havuz"]), axis=1)
    ev_meta["musabaka_seviyesi"] = ev_meta.apply(
        lambda r: classify_event_level(r["musabaka_adi"], r["e_kaynak_turu"]), axis=1
    )
    df = df.merge(ev_meta[["event_id", "course", "musabaka_seviyesi"]], on="event_id", how="left")
    df = df[df["course"] == "LCM"].copy()
    audit_counts["02_after_50m_lcm_filter"] = int(len(df))

    # 2. Bireysel cinsiyet ve stil/mesafe filtresi (4 temel stil x 15 olimpik mesafe)
    df["cinsiyet"] = df["raw_gender"].apply(normalize_gender)
    is_bayrak = df["stil"].fillna("").str.upper().str.contains("BAYRAK")
    df["stil_norm"] = df["stil"].apply(lambda s: map_stroke(s) if pd.notna(s) else None)
    df["mesafe_int"] = pd.to_numeric(df["mesafe"], errors="coerce")
    valid_olympic = df.apply(
        lambda r: (
            r["stil_norm"] in OLYMPIC_EVENTS
            and pd.notna(r["mesafe_int"])
            and int(r["mesafe_int"]) in OLYMPIC_EVENTS[r["stil_norm"]]
        ),
        axis=1,
    )
    df = df[df["cinsiyet"].isin(["M", "F"]) & (~is_bayrak) & valid_olympic].copy()
    df["mesafe"] = df["mesafe_int"].astype(int)
    df["stil"] = df["stil_norm"]
    audit_counts["03_after_olympic_5stroke_17dist_mf"] = int(len(df))

    # 3. Geçerlilik filtresi (zaman_kontrolu + CANLI_SONUC kuralı)
    zk = df["zaman_kontrolu"].fillna("").astype(str).str.strip().str.upper()
    sira = df["sira"].fillna("").astype(str).str.strip().str.upper()
    kt = df["y_kaynak_turu"].fillna("").astype(str).str.strip().str.upper()
    has_time = df["derece_saniye"].notna() & (df["derece_saniye"] > 0)
    bad_sira = sira.isin(["DISK.", "DISK", "DİSK", "DİSK.", "DQ", "DSQ", "DİSKALİFİYE", "DNS", "DNF", "NS", "NT", "EXH"])
    valid_cond = (zk.isin(["GEÇERLİ", "BERABERLİK"]) & has_time) | (
        (zk == "") & (kt == "CANLI_SONUC") & has_time & (~bad_sira)
    )
    df = df[valid_cond].copy()
    df["derece_saniye"] = df["derece_saniye"].astype(float)
    audit_counts["04_after_validity_filter"] = int(len(df))

    # 4. Yaş kurtarma ve 7-20 yaş sınırı
    dt = pd.to_datetime(df["event_date"], errors="coerce")
    df = df[dt.notna()].copy()
    dt = dt.loc[df.index]
    df["year"] = dt.dt.year.astype(int)
    df["time_years"] = df["year"] + (dt.dt.dayofyear - 0.5) / 365.25

    df["dogum_yili"] = pd.to_numeric(df["dogum_yili"], errors="coerce")
    df["hesaplanan_yas_num"] = pd.to_numeric(df["hesaplanan_yas"], errors="coerce")
    ham_mask = df["hesaplanan_yas_num"].notna()
    df["yas_kaynagi"] = np.where(ham_mask, "ham", "kurtarildi")
    df["age_int"] = np.where(ham_mask, df["hesaplanan_yas_num"], df["year"] - df["dogum_yili"])
    df = df[df["age_int"].notna() & df["age_int"].between(7, 20)].copy()
    df["age_int"] = df["age_int"].astype(int)

    # Sürekli yaş (dogum_yili yoksa age_int + 0.5 ile yakınsama)
    df["age_exact"] = np.where(
        df["dogum_yili"].notna(),
        df["time_years"] - df["dogum_yili"],
        df["age_int"] + 0.5,
    )
    audit_counts["05_after_age_7_20_filter"] = int(len(df))
    audit_counts["05a_age_source_ham"] = int((df["yas_kaynagi"] == "ham").sum())
    audit_counts["05b_age_source_kurtarildi"] = int((df["yas_kaynagi"] == "kurtarildi").sum())
    audit_counts["05c_age_kurtarildi_2026_canli_sonuc"] = int(
        ((df["yas_kaynagi"] == "kurtarildi") & (df["year"] == 2026) & (df["y_kaynak_turu"] == "CANLI_SONUC")).sum()
    )

    # 5. Kulüp / ferdi etiketleri ve log_perf
    df["is_ferdi"] = df["kulup_adi"].fillna("").apply(is_ferdi_club)
    df["log_perf"] = -np.log(df["derece_saniye"])

    # 6. MAD Aykırı Değer Temizliği: (cinsiyet, stil, mesafe, age_int)
    g_cols = ["cinsiyet", "stil", "mesafe", "age_int"]
    stats = (
        df.groupby(g_cols)["log_perf"]
        .agg(
            med="median",
            mad=lambda x: float(np.median(np.abs(x - np.median(x)))) * 1.4826,
        )
        .reset_index()
    )
    merged = df.merge(stats, on=g_cols, how="left")
    scale = merged["mad"].clip(lower=0.04)
    too_fast = merged["log_perf"] > (merged["med"] + 4.5 * scale)
    too_slow = (merged["age_int"] > 10) & (merged["log_perf"] < (merged["med"] - 5.5 * scale))
    keep_mask = ~(too_fast | too_slow)

    audit_counts["06_mad_outliers_removed_total"] = int((~keep_mask).sum())
    audit_counts["06a_mad_too_fast_removed"] = int(too_fast.sum())
    audit_counts["06b_mad_too_slow_removed"] = int(too_slow.sum())

    clean_df = df.loc[keep_mask.values].reset_index(drop=True)
    audit_counts["07_final_clean_rows"] = int(len(clean_df))

    # 7. Sürekli Yaş Eğrisi ve Asimetrik Ölçek Parametreleri (cinsiyet, stil, mesafe bazında)
    curve_params: Dict[str, Dict[str, object]] = {}
    for (g_code, st, dist), grp in clean_df.groupby(["cinsiyet", "stil", "mesafe"]):
        # Sporcu-yıl başına en iyi dereceyle norm eğrisi öğren (çok yarışan sporcu ağırlığını dengele)
        agg = (
            grp.groupby(["year", "sporcu_id"], as_index=False)
            .agg(log_perf=("log_perf", "max"), age_exact=("age_exact", "mean"))
        )
        X = age_features(agg["age_exact"].to_numpy(dtype=float))
        y = agg["log_perf"].to_numpy(dtype=float)
        if len(agg) >= 20:
            try:
                reg = HuberRegressor(alpha=2.0, max_iter=300).fit(X, y)
                intercept = float(reg.intercept_)
                coef = reg.coef_.copy()
            except Exception:
                reg = Ridge(alpha=2.0).fit(X, y)
                intercept = float(reg.intercept_)
                coef = reg.coef_.copy()
        else:
            reg = Ridge(alpha=5.0).fit(X, y)
            intercept = float(reg.intercept_)
            coef = reg.coef_.copy()

        resid = y - (intercept + X @ coef)
        mad_all = float(np.median(np.abs(resid - np.median(resid)))) * 1.4826
        sc_all = max(0.04, mad_all)
        pos = resid[resid >= 0.0]
        neg = -resid[resid < 0.0]
        sc_fast = max(0.04, float(np.median(pos)) * 1.4826) if len(pos) >= 10 else sc_all
        sc_slow = max(0.04, float(np.median(neg)) * 1.4826) if len(neg) >= 10 else sc_all

        key = f"{g_code}|{st}|{dist}"
        curve_params[key] = {
            "cinsiyet": g_code,
            "stil": st,
            "mesafe": int(dist),
            "n_athlete_years": int(len(agg)),
            "intercept": round(intercept, 6),
            "coef_ac": round(float(coef[0]), 6),
            "coef_ac2": round(float(coef[1]), 6),
            "coef_tanh": round(float(coef[2]), 6),
            "scale_global": round(sc_all, 6),
            "scale_fast": round(sc_fast, 6),
            "scale_slow": round(sc_slow, 6),
        }

    # 8. Referans Dağılım Tablosu: (cinsiyet, stil, mesafe, age_int)
    from .modeling.tiered_gap_ablation import load_official_milli_baraj_map
    milli_map = load_official_milli_baraj_map()
    ref_rows = []
    for (g_code, st, dist, age_i), grp in clean_df.groupby(g_cols):
        sec = grp["derece_saniye"].to_numpy(dtype=float)
        lp = grp["log_perf"].to_numpy(dtype=float)
        n_res = int(len(grp))
        n_ath = int(grp["sporcu_id"].nunique())
        n_ev = int(grp["event_id"].nunique())
        suff = "yeterli" if n_res >= 30 else ("sinirda" if n_res >= 10 else "yetersiz")

        med_lp = float(np.median(lp))
        lp_diff = lp - med_lp
        pos_lp = lp_diff[lp_diff >= 0.0]
        neg_lp = -lp_diff[lp_diff < 0.0]
        mad_lp = max(0.04, float(np.median(np.abs(lp_diff))) * 1.4826)
        sc_fast = max(0.04, float(np.median(pos_lp)) * 1.4826) if len(pos_lp) >= 10 else mad_lp
        sc_slow = max(0.04, float(np.median(neg_lp)) * 1.4826) if len(neg_lp) >= 10 else mad_lp

        pcts = np.percentile(sec, [1, 5, 10, 25, 50, 75, 90, 95, 99])
        iqr_sec = float(pcts[5] - pcts[3])

        # p01 koruması + Milli Takım Seçme eşiği (Katılım Barajı öncelikli)
        top3_ath_lp = grp.groupby("sporcu_id")["log_perf"].max().nlargest(3).to_numpy(dtype=float)
        top3_mean_lp = float(np.mean(top3_ath_lp)) if len(top3_ath_lp) > 0 else float(np.percentile(lp, 95))
        if n_res >= 300:
            p01_lp = float(np.percentile(lp, 99))
            p01_src = "exact_p01"
        elif n_ath >= 10:
            p01_lp = top3_mean_lp
            p01_src = "top3_fallback"
        else:
            p01_lp = float(np.percentile(lp, 95))
            p01_src = "p05_fallback"

        off_entry = milli_map.get((str(g_code), str(st), int(dist), int(age_i)))
        if off_entry is not None:
            milli_lp, milli_src = off_entry
        elif n_ath >= 10:
            milli_lp = top3_mean_lp
            milli_src = "top3_proxy"
        else:
            milli_lp = p01_lp
            milli_src = "p01_fallback"

        # Sürekli yaş eğrisinden beklenen değer (tam yaş ortası age_int + 0.5)
        cp = curve_params[f"{g_code}|{st}|{dist}"]
        X_pt = age_features(np.array([float(age_i) + 0.5]))[0]
        mu_exp = (
            cp["intercept"]
            + cp["coef_ac"] * X_pt[0]
            + cp["coef_ac2"] * X_pt[1]
            + cp["coef_tanh"] * X_pt[2]
        )
        sec_exp = float(np.exp(-mu_exp))

        ref_rows.append({
            "cinsiyet": g_code,
            "stil": st,
            "mesafe": int(dist),
            "age_int": int(age_i),
            "n_results": n_res,
            "n_athletes": n_ath,
            "n_events": n_ev,
            "sufficiency_flag": suff,
            "median_sec": round(float(pcts[4]), 2),
            "mean_log_perf": round(float(np.mean(lp)), 5),
            "median_log_perf": round(med_lp, 5),
            "iqr_sec": round(iqr_sec, 2),
            "scale_fast": round(sc_fast, 5),
            "scale_slow": round(sc_slow, 5),
            "p01": round(float(np.exp(-p01_lp)), 2),
            "p01_source": p01_src,
            "p05": round(float(pcts[1]), 2),
            "p10": round(float(pcts[2]), 2),
            "p25": round(float(pcts[3]), 2),
            "p50": round(float(pcts[4]), 2),
            "p75": round(float(pcts[5]), 2),
            "p90": round(float(pcts[6]), 2),
            "p95": round(float(pcts[7]), 2),
            "p99": round(float(pcts[8]), 2),
            "milli_takim_sec": round(float(np.exp(-milli_lp)), 2),
            "milli_takim_log_perf": round(float(milli_lp), 5),
            "milli_source": milli_src,
            "mu_expected_log_perf": round(float(mu_exp), 5),
            "expected_sec": round(sec_exp, 2),
        })

    ref_df = pd.DataFrame(ref_rows).sort_values(["cinsiyet", "stil", "mesafe", "age_int"]).reset_index(drop=True)

    # Monotonluk kontrolü (yeterli hücrelerde p10 < p25 < p50 < p75 < p90)
    suf_df = ref_df[ref_df["sufficiency_flag"] == "yeterli"]
    mono_ok = bool(
        (
            (suf_df["p10"] < suf_df["p25"])
            & (suf_df["p25"] < suf_df["p50"])
            & (suf_df["p50"] < suf_df["p75"])
            & (suf_df["p75"] < suf_df["p90"])
        ).all()
    )

    n_total_cells = int(len(ref_df))
    n_suf = int((ref_df["sufficiency_flag"] == "yeterli").sum())
    n_bor = int((ref_df["sufficiency_flag"] == "sinirda").sum())
    n_ins = int((ref_df["sufficiency_flag"] == "yetersiz").sum())

    ref_df.to_csv(out_dir / "reference_distribution_50m_7_20.csv", index=False, encoding="utf-8-sig")
    (out_dir / "reference_curve_params.json").write_text(
        json.dumps(curve_params, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    build_audit = {
        "db_path": str(db_path),
        "window": f"{min_date}..{max_date}",
        "course": "50m (LCM)",
        "age_range": "7..20",
        "row_reconciliation": audit_counts,
        "cell_summary": {
            "total_cells": n_total_cells,
            "yeterli_ge_30": n_suf,
            "sinirda_10_29": n_bor,
            "yetersiz_lt_10": n_ins,
            "lt_30_total": n_bor + n_ins,
            "lt_30_pct": round(100.0 * (n_bor + n_ins) / max(n_total_cells, 1), 2),
        },
        "monotonicity_check_sufficient_cells": mono_ok,
        "elapsed_seconds": round(time.time() - t0, 2),
    }
    (out_dir / "reference_build_audit.json").write_text(
        json.dumps(build_audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return build_audit


if __name__ == "__main__":
    res = build_reference_tables()
    print(json.dumps(res, ensure_ascii=False, indent=2))
