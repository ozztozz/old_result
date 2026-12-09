# -*- coding: utf-8 -*-
"""
sonuclar/build_tr_rolling3m.py
==============================
Türkiye Yüzme Veritabanı üzerinden LCM ve SCM için
hareketli 3 aylık (yıl-içi [m-2, m-1, m], sporcu bazlı PB, n >= 30)
0-100 TR-Rudolph eşik tablolarını üretir:
  - sonuclar/tr_points_0_100_lcm_rolling3m.json
  - sonuclar/tr_points_0_100_scm_rolling3m.json
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from mobile_api.utils import detect_course, map_result_status, map_stroke

MIN_SAMPLE_N = 30

_STROKE_TO_TR = {
    "free": "FREE",
    "back": "BACK",
    "breast": "BREAST",
    "fly": "FLY",
    "medley": "MEDLEY",
}


def _norm_gender(raw: Any) -> str | None:
    g = str(raw or "").strip().upper()
    if g in ("M", "E", "ERKEK", "ERKEKLER", "MALE"):
        return "M"
    if g in ("F", "K", "KADIN", "KADİN", "KADINLAR", "KIZLAR", "BAYAN", "FEMALE", "W"):
        return "F"
    return None


BASE_EVENTS = ("FREE_50", "FREE_100", "BACK_50", "BREAST_50")


def _compute_selection_floors(df: pd.DataFrame) -> Dict[str, Any]:
    """
    Geniş katılımlı 4 ana branş (50m/100m Serbest, 50m Sırt, 50m Kurbağalama)
    havuzu üzerinden her (havuz, cinsiyet, yaş, branş) için seçicilik tabanı (0..45) hesaplar.
    """
    recent = df[df["year"] >= 2024]
    floors: Dict[str, Any] = {}

    for (course_key, g_key, age), grp in recent.groupby(["course", "gender", "age"]):
        age_s = str(int(age))
        # Her ana branş için sporcu yüzdelikleri
        ath_base_pcts: Dict[int, List[float]] = {}
        for b_ev in BASE_EVENTS:
            b_sub = grp[grp["ev_key"] == b_ev].groupby("sporcu_id")["time_cs"].min()
            n_b = int(b_sub.size)
            if n_b < 25:
                continue
            sorted_times = np.sort(b_sub.to_numpy(dtype=np.float64))
            for aid, t_val in b_sub.items():
                # Daha yavaş veya eşit olanların oranı -> 0..100 yüzdelik
                slower = float(np.sum(sorted_times >= float(t_val)))
                ath_base_pcts.setdefault(int(aid), []).append((slower / n_b) * 100.0)

        if not ath_base_pcts:
            continue
        ath_standing = {aid: float(np.mean(v)) for aid, v in ath_base_pcts.items()}

        ev_floors: Dict[str, int] = {}
        for ev_k, ev_grp in grp.groupby("ev_key"):
            if ev_k in BASE_EVENTS:
                continue
            ev_aids = ev_grp["sporcu_id"].astype(int).unique()
            matched = [ath_standing[aid] for aid in ev_aids if aid in ath_standing]
            if len(matched) < 15:
                continue
            p10 = float(np.percentile(matched, 10))
            excess = p10 - 15.0
            if excess >= 8.0:
                ev_floors[str(ev_k)] = min(45, int(round(excess)))

        if ev_floors:
            (
                floors.setdefault(course_key, {})
                .setdefault(g_key, {})
            )[age_s] = ev_floors

    return floors


def build_rolling3m_tables(db_path: Path, out_dir: Path, min_n: int = MIN_SAMPLE_N) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        df = pd.read_sql_query(
            """
            SELECT y.sporcu_id, s.dogum_yili, COALESCE(y.cinsiyet, s.cinsiyet) AS cinsiyet,
                   y.mesafe, y.stil, y.derece_saniye, y.derece, y.sira, y.zaman_kontrolu,
                   e.yaris_tarihi_baslangic AS ev_date, e.havuz, e.musabaka_adi, e.kaynak_turu
            FROM yaris_sonuclari y
            JOIN events e ON e.id = y.event_id
            JOIN sporcular s ON s.id = y.sporcu_id
            WHERE y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
              AND s.dogum_yili IS NOT NULL AND s.dogum_yili > 1900
              AND e.yaris_tarihi_baslangic IS NOT NULL
            """,
            conn,
        )
    finally:
        conn.close()

    df["status"] = [
        map_result_status(str(d or ""), str(r or ""))
        for d, r in zip(df["derece"], df["sira"])
    ]
    df["stroke"] = [_STROKE_TO_TR.get(map_stroke(st)) for st in df["stil"]]
    df["course"] = [
        "SCM" if detect_course(str(hc or en or st or "")) == "SC" else "LCM"
        for hc, en, st in zip(df["havuz"], df["musabaka_adi"], df["kaynak_turu"])
    ]
    df["ev_dt"] = pd.to_datetime(df["ev_date"], errors="coerce")
    df["gender"] = [_norm_gender(g) for g in df["cinsiyet"]]
    df["time_cs"] = (pd.to_numeric(df["derece_saniye"], errors="coerce") * 100.0).round()

    df = df[
        (df["status"] == "OK")
        & df["stroke"].notna()
        & df["ev_dt"].notna()
        & df["gender"].isin(["M", "F"])
        & df["time_cs"].notna()
        & (df["time_cs"] > 0)
    ].copy()

    df["year"] = df["ev_dt"].dt.year.astype(int)
    df["month"] = df["ev_dt"].dt.month.astype(int)
    df["age"] = df["year"] - df["dogum_yili"].astype(int)
    df["ev_key"] = df["stroke"].astype(str) + "_" + df["mesafe"].astype(int).astype(str)

    df = df[(df["year"] >= 2018) & (df["age"] >= 8) & (df["age"] <= 18)].copy()

    # Yüzdelik noktaları: pkt=1..100 -> q = 100 - pkt + 0.5 (99.5 .. 0.5)
    quantiles = [100.0 - float(pkt) + 0.5 for pkt in range(1, 101)]

    for course_key in ("LCM", "SCM"):
        cdf = df[df["course"] == course_key]
        out: Dict[str, Any] = {}
        cell_count = 0

        for (g_key, yr, age), grp in cdf.groupby(["gender", "year", "age"]):
            yr_s = str(int(yr))
            age_s = str(int(age))
            for mo in range(1, 13):
                win_months = [m for m in (mo - 2, mo - 1, mo) if m >= 1]
                wdf = grp[grp["month"].isin(win_months)]
                if wdf.empty:
                    continue
                # Sporcu bazlı PB (pencere içi her sporcunun en iyi derecesi)
                pb_df = wdf.groupby(["ev_key", "sporcu_id"])["time_cs"].min()
                for ev_k, ev_series in pb_df.groupby(level=0):
                    n = int(ev_series.size)
                    if n < min_n:
                        continue
                    vals = ev_series.to_numpy(dtype=np.float64)
                    # Fiziksel olarak imkânsız aykırı yavaş uçları temizle (8-10 yaş hariç)
                    if int(age) >= 11 and n >= 10:
                        med = float(np.median(vals))
                        vals = vals[vals <= med * 2.0]
                        n = int(vals.size)
                        if n < min_n:
                            continue
                    thrs = [int(round(float(x))) for x in np.percentile(vals, quantiles)]
                    (
                        out.setdefault(g_key, {})
                        .setdefault(yr_s, {})
                        .setdefault(age_s, {})
                        .setdefault(str(mo), {})
                    )[str(ev_k)] = [n, thrs]
                    cell_count += 1

        # Yaş monotonluğu: aynı (cinsiyet, yıl, ay, branş) içinde büyük yaşın eşik süresi
        # asla küçük yaştan daha yavaş olamaz (thr[age+1][p] <= thr[age][p]).
        for g_key, yr_map in out.items():
            for yr_s, age_map in yr_map.items():
                for mo_s in [str(m) for m in range(1, 13)]:
                    ev_running_min: Dict[str, List[int]] = {}
                    for age in range(8, 19):
                        mo_map = age_map.get(str(age), {}).get(mo_s)
                        if not mo_map:
                            continue
                        for ev_k, cell in mo_map.items():
                            n_val, thrs = cell
                            prev_min = ev_running_min.get(ev_k)
                            if prev_min is not None:
                                thrs = [min(int(a), int(b)) for a, b in zip(thrs, prev_min)]
                                mo_map[ev_k] = [n_val, thrs]
                            ev_running_min[ev_k] = list(thrs)

        out_path = out_dir / f"tr_points_0_100_{course_key.lower()}_rolling3m.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        print(f"{course_key}: {cell_count} cells -> {out_path.name} ({out_path.stat().st_size / 1024:.1f} KB)")

    floors = _compute_selection_floors(df)
    floors_path = out_dir / "tr_points_selection_floors.json"
    with open(floors_path, "w", encoding="utf-8") as f:
        json.dump(floors, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Selection floors -> {floors_path.name} ({floors_path.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    db_file = BASE_DIR.parent / "database" / "yuzme_server_copy.db"
    if not db_file.exists():
        db_file = BASE_DIR.parent / "database" / "yuzme_veritabani.db"
    build_rolling3m_tables(db_file, Path(__file__).resolve().parent)
