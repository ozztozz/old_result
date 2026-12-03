# -*- coding: utf-8 -*-
"""
fix_fina_distance_mismatches.py
===============================
Derece süresi ile FINA puanı veya branş alt sınırı fiziksel olarak çelişen
(ör. 100m Serbest 43.24s ama 113 FINA puanı -> aslında 50m Serbest!
 veya 200m Kurbağalama/Karışık < 112s -> aslında 100m!) yarış gruplarını
doğru mesafeye taşır ve oluşan mükerrerleri temizler.
"""

import argparse
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

RULES = [
    # (from_mesafe, target_mesafe, max_ds, max_puan_or_None, exclude_styles)
    (100, 50, 56.0, 350, {"Kurbağalama", "Karışık"}),
    (100, 50, 68.0, 350, {"Serbest", "Sırtüstü", "Kelebek", "Karışık"}),
    (200, 100, 120.0, 350, set()),
    (200, 100, 112.0, None, {"Serbest", "Sırtüstü", "Kelebek"}),  # 200m Kurbağalama/Karışık < 1:52 imkansız -> 100m
    (400, 200, 260.0, 350, set()),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    race_groups: Dict[Tuple[int, str, str, int], List[Tuple[int, float, int]]] = defaultdict(list)
    solo_updates: List[Tuple[int, int]] = []

    for yid, ev_id, yno, mes, stil, ds, puan in cur.execute(
        """
        SELECT id, event_id, COALESCE(yaris_no, ''), mesafe, stil, derece_saniye, puan
        FROM yaris_sonuclari
        WHERE mesafe IN (100, 200, 400)
          AND stil IS NOT NULL
          AND derece_saniye IS NOT NULL AND derece_saniye > 0
        """
    ).fetchall():
        if ev_id and yno:
            race_groups[(ev_id, yno, stil, mes)].append((yid, ds, puan))
        else:
            for fm, tm, max_ds, max_p, excl in RULES:
                if mes == fm and stil not in excl and ds < max_ds:
                    if max_p is None or (puan is not None and puan < max_p):
                        solo_updates.append((tm, yid))
                        break

    group_updates: List[Tuple[int, int]] = []
    moved_groups = 0

    for (ev_id, yno, stil, mes), items in race_groups.items():
        for fm, tm, max_ds, max_p, excl in RULES:
            if mes != fm or stil in excl:
                continue
            bad_hits = [
                1
                for _, ds, p in items
                if ds < max_ds and (max_p is None or (p is not None and p < max_p))
            ]
            if bad_hits:
                max_target_ds = {50: 115.0, 100: 220.0, 200: 420.0}[tm]
                if sum(1 for _, ds, _ in items if ds <= max_target_ds) / len(items) >= 0.85:
                    moved_groups += 1
                    for yid, ds, _ in items:
                        if ds <= max_target_ds:
                            group_updates.append((tm, yid))
                else:
                    for yid, ds, p in items:
                        if ds < max_ds and (max_p is None or (p is not None and p < max_p)):
                            group_updates.append((tm, yid))
                break

    all_updates = group_updates + solo_updates
    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  Tasinacak yaris grubu: {moved_groups} | Toplam satir: {len(all_updates)}")

    if args.dry_run:
        conn.close()
        return 0

    cur.executemany("UPDATE yaris_sonuclari SET mesafe = ? WHERE id = ?", all_updates)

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
