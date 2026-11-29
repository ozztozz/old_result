# -*- coding: utf-8 -*-
"""
match_staging_athletes.py
=========================
downloads/staging_results.db içindeki is_valid=1 ve sporcu_id IS NULL olan kayıtları
(isim benzerliği + kulüp + cinsiyet + doğum yılı) çoklu doğrulamasıyla sunucu DB'deki
sporcularla eşleştirir ve sonuçları günceller.
"""

import json
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import DBValidator

STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"


def main() -> int:
    t0 = time.time()
    print("Sunucu DB sporcu/kulup indeksleri yukleniyor...", flush=True)
    val = DBValidator()

    conn = sqlite3.connect(str(STAGING_DB))
    cur = conn.cursor()

    rows = cur.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, kulup_id
        FROM staging_results
        WHERE is_valid = 1 AND sporcu_id IS NULL AND sporcu_adi IS NOT NULL
        """
    ).fetchall()
    combos = list({(r[1], r[2], r[3], r[4]) for r in rows})
    print(f"Eslesmemis satir: {len(rows)} | Benzersiz kombinasyon: {len(combos)}", flush=True)

    match_counts: Counter = Counter()
    combo_map = {}
    for idx, (sname, dy, cins, kid) in enumerate(combos, 1):
        is_masked = "*" in sname
        res = val.match_athlete(
            raw_name=sname,
            dogum_yili=dy,
            cinsiyet=cins,
            kulup_id=kid,
            is_masked=is_masked,
        )
        match_counts[res["match_type"]] += 1
        if res.get("sporcu_id") is not None:
            combo_map[(sname, dy, cins, kid)] = (res["sporcu_id"], res["sporcu_adi"], res["match_type"])

        if idx % 20000 == 0:
            print(f"Ilerleme: {idx}/{len(combos)} ({time.time()-t0:.1f}s)", flush=True)

    print(f"Eslesen benzersiz kombinasyon: {len(combo_map)} / {len(combos)} | Dagilim: {dict(match_counts)}", flush=True)

    id_updates = []
    for rid, sname, dy, cins, kid in rows:
        hit = combo_map.get((sname, dy, cins, kid))
        if hit is not None:
            id_updates.append((hit[0], hit[1], hit[2], rid))

    cur.executemany(
        "UPDATE staging_results SET sporcu_id = ?, sporcu_adi = ?, sporcu_eslesme = ? WHERE id = ?",
        id_updates,
    )
    conn.commit()

    total_valid = cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1").fetchone()[0]
    matched_valid = cur.execute("SELECT COUNT(*) FROM staging_results WHERE is_valid = 1 AND sporcu_id IS NOT NULL").fetchone()[0]
    by_type = cur.execute("SELECT sporcu_eslesme, COUNT(*) FROM staging_results WHERE is_valid = 1 GROUP BY sporcu_eslesme").fetchall()
    conn.close()

    print(
        json.dumps(
            {
                "elapsed_seconds": round(time.time() - t0, 1),
                "total_valid": total_valid,
                "matched_valid": matched_valid,
                "matched_pct": round(100.0 * matched_valid / max(total_valid, 1), 2),
                "by_match_type": dict(by_type),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
