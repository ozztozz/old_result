# -*- coding: utf-8 -*-
"""
fix_athlete_based_anomalies.py
==============================
Sporcu bazlı anomali tespiti sonuçlarını veri kaybetmeden düzeltir:
1. ham_satir içinde derece+puan bitişik (ör. '2:56.20366 40.44 47.49 49.90 38.37')
   olduğu için ilk split'in alındığı satırları gerçek derece/puan/mesafe ile kurtarır.
2. Her sporcunun kendi (mesafe, stil) medyanlarına ve yarış grubu (event_id, yaris_no, stil)
   oylamasına dayanarak bariz mesafe kaymalarını (ör. 50m medyanı 30s iken 3:36.91
   kaydedilmiş 200m yarışı) doğru mesafeye (100m/200m/400m veya 50m) taşır.
3. Mesafe düzeltmesi sonrası oluşan birebir mükerrer satırları temizler.
"""

import argparse
import re
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

RE_GLUED_PTS = re.compile(r"(\d{1,2}:\d{2}\.\d{2}|\d{2}\.\d{2})(\d{2,4})\b")
RE_TIME_TOK = re.compile(r"\b(?:(\d{1,2}):)?(\d{1,2})\.(\d{2})\b")

STD_DISTS = [50, 100, 200, 400, 800, 1500]
DIST_BOUNDS = {
    50: (19.5, 110.0),
    100: (43.0, 220.0),
    200: (95.0, 420.0),
    400: (200.0, 750.0),
    800: (440.0, 1400.0),
    1500: (840.0, 2600.0),
}
# 50m'ye göre tipik çarpanlar (aynı stilde)
MULT_FROM_50 = {50: 1.0, 100: 2.18, 200: 4.75, 400: 10.0, 800: 20.8, 1500: 40.0}


def to_sec(t: str) -> Optional[float]:
    m = re.match(r"^(?:(\d{1,2}):)?(\d{1,2})\.(\d{2})$", t.strip())
    if not m:
        return None
    return int(m.group(1) or 0) * 60.0 + int(m.group(2)) + int(m.group(3)) / 100.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    # 1. Derece + Puan bitişik kurtarma (ör. 2:56.20366 40.44 47.49 49.90 38.37)
    glued_fixes = []
    for yid, mes, ds, puan, ham in cur.execute(
        """
        SELECT id, mesafe, derece_saniye, puan, ham_satir
        FROM yaris_sonuclari
        WHERE ham_satir IS NOT NULL AND derece_saniye IS NOT NULL AND derece_saniye > 0
        """
    ).fetchall():
        for m in RE_GLUED_PTS.finditer(ham):
            g_str, p_str = m.group(1), m.group(2)
            g_sec = to_sec(g_str)
            p_val = int(p_str)
            if not g_sec or not (10 <= p_val <= 1100) or g_sec <= ds + 5.0:
                continue
            tail = ham[m.end() :]
            splits = [to_sec(tm.group(0)) for tm in RE_TIME_TOK.finditer(tail)]
            splits = [s for s in splits if s is not None]
            n_sp = None
            if len(splits) >= 2 and abs((splits[0] + splits[1]) - g_sec) <= 0.20 and any(abs(s - ds) <= 0.05 for s in splits[:2]):
                n_sp = 2
            elif len(splits) >= 4 and abs(sum(splits[:4]) - g_sec) <= 0.30 and any(abs(s - ds) <= 0.05 for s in splits[:4]):
                n_sp = 4
            if n_sp is not None:
                n_mes = 100 if (n_sp == 2 and mes == 50) else (200 if (n_sp == 4 and mes in (50, 100)) else mes)
                glued_fixes.append((g_str, round(g_sec, 2), p_val, n_mes, yid, ham))
                break

    glued_ids = {x[4] for x in glued_fixes}

    # 2. Sporcu (sporcu_id, mesafe, stil) medyanları (en az 3 sonuç olanlar)
    sp_branch_times: Dict[Tuple[int, int, str], List[float]] = defaultdict(list)
    all_rows = cur.execute(
        """
        SELECT y.id, y.sporcu_id, y.event_id, y.yaris_no, y.mesafe, y.stil, y.derece_saniye, y.derece
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        WHERE y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
          AND y.mesafe IN (50, 100, 200, 400, 800, 1500)
          AND y.stil IS NOT NULL
          AND s.sporcu_adi NOT LIKE 'Maskeli sporcu%'
        """
    ).fetchall()

    for yid, sid, ev_id, yno, mes, stil, ds, _ in all_rows:
        if yid not in glued_ids:
            sp_branch_times[(sid, mes, stil)].append(ds)

    sp_medians: Dict[Tuple[int, int, str], float] = {}
    for k, vals in sp_branch_times.items():
        if len(vals) >= 3:
            sp_medians[k] = statistics.median(vals)

    # Her sporcunun (sid, stil) -> {mesafe: median} sözlüğü
    sp_style_meds: Dict[Tuple[int, str], Dict[int, float]] = defaultdict(dict)
    for (sid, mes, stil), med in sp_medians.items():
        sp_style_meds[(sid, stil)][mes] = med

    # Aykırı satırları tespit et ve en iyi hedef mesafeyi öner
    row_votes: Dict[int, int] = {}
    race_votes: Dict[Tuple[int, str, str], Counter] = defaultdict(Counter)

    for yid, sid, ev_id, yno, mes, stil, ds, deg in all_rows:
        if yid in glued_ids:
            continue
        cur_med = sp_medians.get((sid, mes, stil))
        if not cur_med or cur_med <= 0:
            continue
        ratio = ds / cur_med
        # Sadece bariz aykırılar (kendi medyanının <0.58x veya >1.90x katı)
        if 0.58 <= ratio <= 1.90:
            continue

        meds_for_style = sp_style_meds.get((sid, stil), {})
        best_dist = None
        best_err = 999.0

        # Önce sporcunun aynı stildeki diğer gerçek mesafe medyanlarına bak
        for cand_d, cand_med in meds_for_style.items():
            if cand_d == mes:
                continue
            lo, hi = DIST_BOUNDS[cand_d]
            if not (lo <= ds <= hi):
                continue
            err = abs(ds / cand_med - 1.0)
            if err < 0.30 and err < best_err:
                best_err = err
                best_dist = cand_d

        # Yoksa 50m medyanından standart çarpanla tahmin et
        if best_dist is None and 50 in meds_for_style and mes == 50 and ratio > 1.90:
            m50 = meds_for_style[50]
            for cand_d in (100, 200, 400):
                lo, hi = DIST_BOUNDS[cand_d]
                if not (lo <= ds <= hi):
                    continue
                pred = m50 * MULT_FROM_50[cand_d]
                err = abs(ds / pred - 1.0)
                if err < 0.25 and err < best_err:
                    best_err = err
                    best_dist = cand_d

        if best_dist is not None and best_dist != mes:
            # Karışık'ta 50m olamaz
            if stil == "Karışık" and best_dist == 50:
                continue
            row_votes[yid] = best_dist
            if ev_id and yno:
                race_votes[(ev_id, yno, stil)][best_dist] += 1

    # Yarış grubu (event_id, yaris_no, stil) bazlı genişletme:
    # Eğer bir yarış grubunda en az 2 sporcu aynı yeni mesafeye oy verdiyse ve gruptaki diğer
    # satırların da süresi o mesafe aralığına uyuyorsa, tüm grubu taşı!
    dist_updates: List[Tuple[int, int]] = []
    updated_ids = set(glued_ids)

    race_rows_map: Dict[Tuple[int, str, str], List[Tuple[int, int, float]]] = defaultdict(list)
    for yid, sid, ev_id, yno, mes, stil, ds, _ in all_rows:
        if ev_id and yno:
            race_rows_map[(ev_id, yno, stil)].append((yid, mes, ds))

    group_moved_races = 0
    for rkey, cntr in race_votes.items():
        top_d, top_c = cntr.most_common(1)[0]
        if top_c >= 2:
            items = race_rows_map[rkey]
            lo, hi = DIST_BOUNDS[top_d]
            if sum(1 for _, _, ds in items if lo <= ds <= hi) / len(items) >= 0.85:
                group_moved_races += 1
                for yid, mes, ds in items:
                    if yid not in updated_ids and mes != top_d and lo <= ds <= hi:
                        dist_updates.append((top_d, yid))
                        updated_ids.add(yid)

    # Kalan tekil kesin aykırılar (yarış grubu olmayan veya 1 oy alanlar)
    for yid, best_d in row_votes.items():
        if yid not in updated_ids:
            dist_updates.append((best_d, yid))
            updated_ids.add(yid)

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  1. Yapisik derece+puan kurtarilacak: {len(glued_fixes)}")
    for gs, gsec, pv, nmes, yid, ham in glued_fixes[:5]:
        print(f"     [{yid}] -> {gs!r} (puan={pv}, mes={nmes}) | {ham!r}")
    print(f"  2. Sporcu medyanina gore mesafe duzeltilecek satir: {len(dist_updates)} ({group_moved_races} yarista toplu tasima)")

    if args.dry_run:
        conn.close()
        return 0

    cur.executemany(
        "UPDATE yaris_sonuclari SET derece=?, derece_saniye=?, puan=?, mesafe=? WHERE id=?",
        [(gs, gsec, pv, nmes, yid) for gs, gsec, pv, nmes, yid, _ in glued_fixes],
    )
    cur.executemany("UPDATE yaris_sonuclari SET mesafe=? WHERE id=?", dist_updates)

    # Mesafe düzeltmesi sonrası oluşan (event_id, sporcu_id, mesafe, stil, ROUND(derece_saniye, 2)) mükerrerlerini temizle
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
            """
            SELECT id, puan FROM yaris_sonuclari
            WHERE event_id=? AND sporcu_id=? AND mesafe=? AND stil=? AND ROUND(derece_saniye, 2)=?
            ORDER BY CASE WHEN puan IS NOT NULL THEN 0 ELSE 1 END, id
            """,
            (ev_id, sp_id, mes, stil, rds),
        ).fetchall()
        for rid, _ in rows[1:]:
            del_ids.append(rid)

    for i in range(0, len(del_ids), 900):
        chunk = del_ids[i : i + 900]
        qm = ",".join("?" * len(chunk))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({qm})", chunk)

    cur.execute(
        "UPDATE sporcular SET toplam_yaris_sayisi = COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = sporcular.id), 0)"
    )

    conn.commit()
    ic = cur.execute("PRAGMA integrity_check").fetchall()
    conn.close()
    print(f"  Temizlenen mukerrer satir: {len(del_ids)} | integrity_check={ic}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
