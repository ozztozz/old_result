# -*- coding: utf-8 -*-
"""
merge_null_dy_and_wrong_gender_athletes.py
==========================================
1. Durum A: dogum_yili IS NULL olup aynı normalize ad + cinsiyette tekil bir
   dogum_yili'li ana kaydı bulunan sporcuları (ve aynı kulübü paylaşanları / <=3 yarışlıları)
   ana sporcuyla birleştirir.
2. Durum B: Aynı (normalize ad, dogum_yili) + ortak kulüp paylaşan ama <=5 yarışlık
   kaydında cinsiyeti ters parse edilmiş sporcuları (ör. Asya YOLERİ 2012 ERKEK 1 yarış)
   ana sporcuyla birleştirir.
3. Birleştirme sonrası oluşan mükerrer yarış satırlarını temizler.
"""

import argparse
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    sp_clubs = defaultdict(set)
    for sid, kid in cur.execute("SELECT sporcu_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL").fetchall():
        sp_clubs[sid].add(kid)

    by_name_gender = defaultdict(list)
    by_name_dy = defaultdict(list)
    for sid, sname, dy, cins, bkid, cnt in cur.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi FROM sporcular WHERE sporcu_adi NOT LIKE 'Maskeli%'"
    ).fetchall():
        if bkid:
            sp_clubs[sid].add(bkid)
        nn = normalize_tr(sname)
        if not nn or len(nn.split()) < 2:
            continue
        if cins in ("ERKEK", "KADIN"):
            by_name_gender[(nn, cins)].append((sid, sname, dy, cnt))
        if dy is not None:
            by_name_dy[(nn, dy)].append((sid, sname, cins, cnt))

    merge_pairs = {}  # dup_id -> keeper_id

    # Durum A
    for (nn, cins), items in by_name_gender.items():
        with_dy = [x for x in items if x[2] is not None]
        null_dy = [x for x in items if x[2] is None]
        if len(with_dy) == 1 and null_dy:
            keeper = with_dy[0]
            for d in null_dy:
                if (sp_clubs[keeper[0]] & sp_clubs[d[0]]) or d[3] <= 3:
                    merge_pairs[d[0]] = keeper[0]

    # Durum B
    for (nn, dy), items in by_name_dy.items():
        if len(items) < 2:
            continue
        genders = {x[2] for x in items if x[2] in ("ERKEK", "KADIN")}
        if len(genders) > 1:
            items.sort(key=lambda x: (-x[3], x[0]))
            keeper = items[0]
            for d in items[1:]:
                if d[0] not in merge_pairs and d[2] != keeper[2] and (sp_clubs[keeper[0]] & sp_clubs[d[0]]) and d[3] <= 5 and keeper[3] >= 5:
                    merge_pairs[d[0]] = keeper[0]

    for did, kid in merge_pairs.items():
        cur.execute("UPDATE yaris_sonuclari SET sporcu_id=? WHERE sporcu_id=?", (kid, did))
        cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id=?", (did,))
        cur.execute("DELETE FROM sporcular WHERE id=?", (did,))

    # Mükerrer yarış satırlarını temizle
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
        "UPDATE sporcular SET toplam_yaris_sayisi=COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id=sporcular.id), 0)"
    )
    conn.commit()
    conn.close()
    print(f"Merged athletes={len(merge_pairs)}, deduped_results={len(del_ids)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
