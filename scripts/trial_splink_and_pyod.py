# -*- coding: utf-8 -*-
"""
trial_splink_and_pyod.py
========================
1. Splink (DuckDBAPI) ile Fellegi-Sunter olasılıksal sporcu eşleştirme denemesi.
2. PyOD (ECOD + IForest) ile branş içi normalize edilmiş [z_log_time, z_puan, yas]
   üzerinden çok boyutlu sonuç anomali taraması.
"""

import json
import math
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from pyod.models.ecod import ECOD
from pyod.models.iforest import IForest
from splink import DuckDBAPI, Linker, SettingsCreator, block_on
import splink.comparison_library as cl

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"
REPORT_PATH = BASE_DIR / "downloads" / "splink_pyod_trial.json"


def run_splink_trial(conn: sqlite3.Connection) -> dict:
    t0 = time.time()
    cur = conn.cursor()

    sp_clubs = defaultdict(Counter)
    sp_cities = defaultdict(Counter)
    for sid, kid, sehir in cur.execute(
        """
        SELECT y.sporcu_id, y.kulup_id, e.sehir
        FROM yaris_sonuclari y
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.sporcu_id IS NOT NULL
        """
    ).fetchall():
        if kid:
            sp_clubs[sid][kid] += 1
        if sehir:
            sp_cities[sid][sehir.strip().lower()] += 1

    rows = []
    for sid, sname, dy, cins, bkid, cnt in cur.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi
        FROM sporcular
        WHERE sporcu_adi NOT LIKE 'Maskeli%' AND LENGTH(TRIM(sporcu_adi)) >= 6
        """
    ).fetchall():
        nn = normalize_tr(sname)
        toks = nn.split()
        if len(toks) < 2:
            continue
        top_kl = sp_clubs[sid].most_common(1)[0][0] if sp_clubs[sid] else bkid
        top_city = sp_cities[sid].most_common(1)[0][0] if sp_cities[sid] else None
        rows.append({
            "unique_id": sid,
            "raw_name": sname,
            "full_norm": nn,
            "first_name": toks[0],
            "last_name": toks[-1],
            "last_prefix": toks[-1][:2],
            "dogum_yili": dy,
            "cinsiyet": cins if cins in ("ERKEK", "KADIN") else None,
            "top_kulup_id": top_kl,
            "top_city": top_city,
            "cnt": cnt,
        })

    df = pd.DataFrame(rows)
    settings = SettingsCreator(
        link_type="dedupe_only",
        comparisons=[
            cl.JaroWinklerAtThresholds("first_name", [0.92, 0.80]),
            cl.JaroWinklerAtThresholds("last_name", [0.92, 0.82]),
            cl.JaroWinklerAtThresholds("full_norm", [0.94, 0.86]),
            cl.ExactMatch("dogum_yili"),
            cl.ExactMatch("cinsiyet"),
            cl.ExactMatch("top_kulup_id"),
            cl.ExactMatch("top_city"),
        ],
        blocking_rules_to_generate_predictions=[
            block_on("dogum_yili", "cinsiyet", "last_prefix"),
            block_on("top_kulup_id", "cinsiyet", "last_prefix"),
        ],
        additional_columns_to_retain=["raw_name", "cnt"],
    )

    db_api = DuckDBAPI()
    sdf = db_api.register(df)
    linker = Linker(sdf, settings)
    linker.training.estimate_u_using_random_sampling(max_pairs=2e6)
    linker.training.estimate_parameters_using_expectation_maximisation(
        block_on("dogum_yili", "cinsiyet", "last_prefix")
    )
    linker.training.estimate_parameters_using_expectation_maximisation(
        block_on("top_kulup_id", "cinsiyet")
    )

    preds = linker.inference.predict(threshold_match_probability=0.92).as_pandas_dataframe()
    # Farklı sporcu (unique_id_l != unique_id_r) ve en yüksek skorlular
    preds = preds.sort_values("match_probability", ascending=False)

    sample = []
    for _, r in preds.head(25).iterrows():
        sample.append({
            "prob": round(float(r["match_probability"]), 4),
            "l": [int(r["unique_id_l"]), r["raw_name_l"], r["dogum_yili_l"], r["cinsiyet_l"]],
            "r": [int(r["unique_id_r"]), r["raw_name_r"], r["dogum_yili_r"], r["cinsiyet_r"]],
        })

    return {
        "elapsed_sec": round(time.time() - t0, 2),
        "athletes_input": len(df),
        "predicted_pairs_ge_92": len(preds),
        "top_25_sample": sample,
    }


def run_pyod_trial(conn: sqlite3.Connection) -> dict:
    t0 = time.time()
    cur = conn.cursor()

    rows = cur.execute(
        """
        SELECT y.id, s.sporcu_adi, s.dogum_yili, COALESCE(y.cinsiyet, s.cinsiyet) as cins,
               y.mesafe, y.stil, y.derece, y.derece_saniye, y.puan,
               e.yaris_tarihi_baslangic, y.kaynak_turu
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
          AND y.mesafe IN (50, 100, 200, 400, 800, 1500)
          AND y.stil IS NOT NULL
        """
    ).fetchall()

    df = pd.DataFrame(rows, columns=[
        "id", "sporcu", "dy", "cins", "mesafe", "stil", "derece", "ds", "puan", "edate", "src"
    ])
    df["g"] = df["cins"].fillna("").str.upper().str[:1]
    df["ey"] = pd.to_numeric(df["edate"].fillna("").str[:4], errors="coerce")
    df["yas"] = (df["ey"] - df["dy"]).where(df["dy"].notna() & df["ey"].notna(), 14.0)
    df["yas"] = df["yas"].clip(5.0, 80.0)
    df["log_ds"] = np.log(df["ds"].astype(float))

    # Branş + cinsiyet bazında Z-skoru hesapla (böylece 1500m masterlar elma ile armut karışmaz!)
    grp = df.groupby(["mesafe", "stil", "g"])["log_ds"]
    df["z_time"] = ((df["log_ds"] - grp.transform("mean")) / grp.transform("std").replace(0, 1.0)).fillna(0.0)
    df["puan_filled"] = df["puan"].fillna(df.groupby(["mesafe", "stil"])["puan"].transform("median")).fillna(300.0)
    df["z_puan"] = (
        (df["puan_filled"] - df.groupby(["mesafe", "stil"])["puan_filled"].transform("mean"))
        / df.groupby(["mesafe", "stil"])["puan_filled"].transform("std").replace(0, 1.0)
    ).fillna(0.0)
    # Süre ile puan arasındaki tutarsızlık (hızlı süre ama düşük puan veya tersi)
    df["time_puan_mismatch"] = (df["z_time"] + df["z_puan"]).fillna(0.0)

    X = np.nan_to_num(df[["z_time", "z_puan", "time_puan_mismatch", "yas"]].to_numpy(dtype=np.float32), 0.0)

    ecod = ECOD(contamination=0.001)
    ecod.fit(X)
    ecod_scores = ecod.decision_scores_

    iforest = IForest(contamination=0.001, n_estimators=100, random_state=42, n_jobs=-1)
    iforest.fit(X)
    if_scores = iforest.decision_scores_

    # Normalize & birleştir
    s_ecod = (ecod_scores - ecod_scores.mean()) / (ecod_scores.std() or 1.0)
    s_if = (if_scores - if_scores.mean()) / (if_scores.std() or 1.0)
    df["pyod_score"] = 0.5 * s_ecod + 0.5 * s_if

    top = df.sort_values("pyod_score", ascending=False).head(25)
    top_list = []
    for _, r in top.iterrows():
        top_list.append({
            "id": int(r["id"]), "sporcu": r["sporcu"], "yas": int(r["yas"]),
            "cins": r["g"], "mesafe": int(r["mesafe"]), "stil": r["stil"],
            "derece": r["derece"], "puan": None if pd.isna(r["puan"]) else int(r["puan"]),
            "src": r["src"], "pyod_score": round(float(r["pyod_score"]), 3),
        })

    return {
        "elapsed_sec": round(time.time() - t0, 2),
        "rows_scored": len(df),
        "ecod_outliers_01pct": int((ecod.labels_ == 1).sum()),
        "iforest_outliers_01pct": int((iforest.labels_ == 1).sum()),
        "top_25_anomalies": top_list,
    }


def main() -> int:
    conn = sqlite3.connect(f"file:{MERGED_DB}?mode=ro", uri=True)
    sp_res = run_splink_trial(conn)
    pyod_res = run_pyod_trial(conn)
    conn.close()

    REPORT_PATH.write_text(
        json.dumps({"splink": sp_res, "pyod": pyod_res}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"=== 1. SPLINK ({sp_res['elapsed_sec']}s, {sp_res['athletes_input']} sporcu) ===")
    print(f"  match_probability >= 0.92 aday cift: {sp_res['predicted_pairs_ge_92']}")
    for r in sp_res["top_25_sample"][:15]:
        print(f"    [p={r['prob']:.4f}] {r['l']} <-> {r['r']}")

    print(f"\n=== 2. PYOD ECOD+IFOREST ({pyod_res['elapsed_sec']}s, {pyod_res['rows_scored']} sonuc) ===")
    print(f"  ECOD=%0.1 anomali: {pyod_res['ecod_outliers_01pct']} | IForest=%0.1 anomali: {pyod_res['iforest_outliers_01pct']}")
    for a in pyod_res["top_25_anomalies"][:15]:
        print(f"    [score={a['pyod_score']:.2f}] id={a['id']} {a['sporcu']!r} ({a['yas']}y {a['cins']}) {a['mesafe']}m {a['stil']} DB={a['derece']} (p={a['puan']}) src={a['src']}")

    print(f"\nRapor: {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
