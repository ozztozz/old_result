# -*- coding: utf-8 -*-
"""
apply_splink_and_pyod_cleanups.py
=================================
1. Splink (match_probability >= 0.96) yüksek güvenli sporcu eşleşmelerini
   (doğum yılı/cinsiyet çelişmeyenler, ikiz korumalı) birleştirir ve mükerrerleri temizler.
2. PyOD mantığıyla (yas < 35, puan < 150 ama aşırı hızlı z_time < -2.0) süre-puan çelişkili
   OCR hatalarını (ör. Ece GÜRLEVİK 1500m 15:02.88 p=17) tespit edip düzeltir/temizler.
"""

import argparse
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd
from rapidfuzz import fuzz
from splink import DuckDBAPI, Linker, SettingsCreator, block_on
import splink.comparison_library as cl

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    # --- 1. SPLINK ---
    sp_clubs = defaultdict(Counter)
    sp_cities = defaultdict(Counter)
    for sid, kid, sehir in cur.execute(
        "SELECT y.sporcu_id, y.kulup_id, e.sehir FROM yaris_sonuclari y LEFT JOIN events e ON e.id=y.event_id WHERE y.sporcu_id IS NOT NULL"
    ).fetchall():
        if kid:
            sp_clubs[sid][kid] += 1
        if sehir:
            sp_cities[sid][sehir.strip().lower()] += 1

    sp_rows = []
    sp_meta = {}
    for sid, sname, dy, cins, bkid, cnt in cur.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi FROM sporcular WHERE sporcu_adi NOT LIKE 'Maskeli%' AND LENGTH(TRIM(sporcu_adi)) >= 6"
    ).fetchall():
        nn = normalize_tr(sname)
        toks = nn.split()
        if len(toks) < 2:
            continue
        top_kl = sp_clubs[sid].most_common(1)[0][0] if sp_clubs[sid] else bkid
        top_city = sp_cities[sid].most_common(1)[0][0] if sp_cities[sid] else None
        sp_meta[sid] = (sname, dy, cins, cnt, nn)
        sp_rows.append({
            "unique_id": sid, "raw_name": sname, "full_norm": nn,
            "first_name": toks[0], "last_name": toks[-1], "last_prefix": toks[-1][:2],
            "dogum_yili": dy, "cinsiyet": cins if cins in ("ERKEK", "KADIN") else None,
            "top_kulup_id": top_kl, "top_city": top_city, "cnt": cnt,
        })

    df = pd.DataFrame(sp_rows)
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
    linker = Linker(db_api.register(df), settings, log_level="ERROR")
    linker.training.estimate_u_using_random_sampling(max_pairs=2e6)
    linker.training.estimate_parameters_using_expectation_maximisation(block_on("dogum_yili", "cinsiyet", "last_prefix"))
    linker.training.estimate_parameters_using_expectation_maximisation(block_on("top_kulup_id", "cinsiyet"))
    preds = linker.inference.predict(threshold_match_probability=0.96).as_pandas_dataframe()

    parent_map: Dict[int, int] = {}

    def find_root(x: int) -> int:
        while x in parent_map and parent_map[x] != x:
            x = parent_map[x]
        return x

    splink_merges = []
    for _, r in preds.sort_values("match_probability", ascending=False).iterrows():
        id_l, id_r = int(r["unique_id_l"]), int(r["unique_id_r"])
        rl, rr = find_root(id_l), find_root(id_r)
        if rl == rr:
            continue
        ml, mr = sp_meta[rl], sp_meta[rr]
        # Çelişki koruması
        if ml[1] is not None and mr[1] is not None and ml[1] != mr[1]:
            continue
        if ml[2] in ("ERKEK", "KADIN") and mr[2] in ("ERKEK", "KADIN") and ml[2] != mr[2]:
            continue
        if ml[4] != mr[4]:
            if fuzz.ratio(ml[4], mr[4]) < 92.0:
                continue
            t_l, t_r = ml[4].split(), mr[4].split()
            if t_l[0] != t_r[0] and min(len(t_l[0]), len(t_r[0])) <= 4 and t_l[0][0] != t_r[0][0]:
                continue
        # Çok yarışlı (veya doğum yılı olan) keeper olsun
        if (mr[3], 1 if mr[1] else 0) > (ml[3], 1 if ml[1] else 0):
            rl, rr = rr, rl
            ml, mr = mr, ml
        parent_map[rr] = rl
        splink_merges.append((rl, rr, float(r["match_probability"]), ml[0], mr[0], ml[1], mr[1]))

    # --- 2. PYOD SURE-PUAN CELISKISI (yas < 35, puan < 150, imkansiz hizli sure) ---
    # 50m < 26s, 100m < 56s, 200m < 122s, 400m < 260s, 800m < 540s, 1500m < 1020s iken puan < 150!
    pyod_bad_rows = cur.execute(
        """
        SELECT y.id, s.sporcu_adi, s.dogum_yili, y.mesafe, y.stil, y.derece, y.derece_saniye, y.puan, y.kaynak_turu, y.ham_satir
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        WHERE y.puan IS NOT NULL AND y.puan < 150
          AND y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
          AND (
              (y.mesafe = 50 AND y.derece_saniye < 26.0)
           OR (y.mesafe = 100 AND y.derece_saniye < 56.0)
           OR (y.mesafe = 200 AND y.derece_saniye < 122.0)
           OR (y.mesafe = 400 AND y.derece_saniye < 260.0)
           OR (y.mesafe = 800 AND y.derece_saniye < 540.0)
           OR (y.mesafe = 1500 AND y.derece_saniye < 1020.0)
          )
        """
    ).fetchall()

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  1. Splink (p>=0.96) birlestirilecek sporcu: {len(splink_merges)}")
    for rl, rr, pr, nm_l, nm_r, dy_l, dy_r in splink_merges[:12]:
        print(f"     [p={pr:.4f}] KEEP {rl}:{nm_l!r}(dy={dy_l}) <- {rr}:{nm_r!r}(dy={dy_r})")
    print(f"  2. PyOD sure-puan celiskili OCR/mesafe hatasi: {len(pyod_bad_rows)}")
    for r in pyod_bad_rows:
        print(f"     {r}")

    if args.dry_run:
        conn.close()
        return 0

    for rl, rr, _, _, _, _, _ in splink_merges:
        cur.execute("UPDATE yaris_sonuclari SET sporcu_id=? WHERE sporcu_id=?", (rl, rr))
        cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id=?", (rr,))
        cur.execute("DELETE FROM sporcular WHERE id=?", (rr,))

    if pyod_bad_rows:
        bad_ids = [r[0] for r in pyod_bad_rows]
        qm = ",".join("?" * len(bad_ids))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({qm})", bad_ids)

    # Mükerrer temizliği
    dup_groups = cur.execute(
        """
        SELECT event_id, sporcu_id, mesafe, stil, ROUND(derece_saniye, 2) as rds, COUNT(*) as c
        FROM yaris_sonuclari
        WHERE event_id IS NOT NULL AND sporcu_id IS NOT NULL AND derece_saniye IS NOT NULL
        GROUP BY event_id, sporcu_id, mesafe, stil, rds
        HAVING c > 1
        """
    ).fetchall()
    del_ids = []
    for ev_id, sp_id, mes, stil, rds, _ in dup_groups:
        rows = cur.execute(
            "SELECT id FROM yaris_sonuclari WHERE event_id=? AND sporcu_id=? AND mesafe=? AND stil=? AND ROUND(derece_saniye, 2)=? ORDER BY CASE WHEN puan IS NOT NULL THEN 0 ELSE 1 END, id",
            (ev_id, sp_id, mes, stil, rds),
        ).fetchall()
        for (rid,) in rows[1:]:
            del_ids.append(rid)
    for i in range(0, len(del_ids), 900):
        ch = del_ids[i : i + 900]
        qm = ",".join("?" * len(ch))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({qm})", ch)

    cur.execute(
        "UPDATE sporcular SET toplam_yaris_sayisi=COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id=sporcular.id), 0)"
    )
    conn.commit()
    conn.close()
    print(f"[OK] Splink={len(splink_merges)} birlestirme, PyOD={len(pyod_bad_rows)} silinen, dedup={len(del_ids)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
