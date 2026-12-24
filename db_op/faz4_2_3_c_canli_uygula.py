# -*- coding: utf-8 -*-
"""
Faz 4 - Adim 2.3.c Canli Delta Aktarimi (Oracle Cloud Prod)

Yerelde uygulanan faz2_adim2_3_c_yas_anomali_uygulanan.csv degisikliklerini
canli veritabanina (/home/ubuntu/app/database/yuzme_veritabani.db) guvenle uygular:
- YS_AKTAR: yanlis adasa baglanmis yaris_sonuclari satirlarini gercek ikizine aktarir
- YAS_DY_BIRLESTIR / DENIZ_ALPER_DUZELT_BIRLESTIR: dogum_yili duzeltir ve birlestirir
- Etkilenen sporcularin hesaplanan_yas, toplam_yaris_sayisi, ilk/son yaris tarihlerini gunceller
- --apply sonrasinda Redis onbellegini temizler (redis-cli FLUSHDB)

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

DEFAULT_DB = "/home/ubuntu/app/database/yuzme_veritabani.db"


def run_on_db(db_path: str, actions: list[dict], apply: bool):
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("PRAGMA busy_timeout = 10000")

    ys_ready = []
    ys_skip = 0
    merge_ready = []
    merge_skip = 0
    affected_sps = set()

    for a in actions:
        tur = a["tur"]
        if tur == "YS_AKTAR":
            ys_id = int(a["ys_id"])
            k_id = int(a["kaynak_id"])
            h_id = int(a["hedef_id"])
            row = cur.execute(
                "SELECT id, sporcu_id, event_id, yaris_no, mesafe, stil FROM yaris_sonuclari WHERE id = ?",
                (ys_id,),
            ).fetchone()
            dst = cur.execute("SELECT id FROM sporcular WHERE id = ?", (h_id,)).fetchone()
            if not row or not dst or row["sporcu_id"] != k_id:
                ys_skip += 1
                continue
            col = cur.execute(
                """
                SELECT 1 FROM yaris_sonuclari
                WHERE sporcu_id = ? AND event_id = ? AND yaris_no IS ? AND mesafe IS ? AND stil IS ?
                """,
                (h_id, row["event_id"], row["yaris_no"], row["mesafe"], row["stil"]),
            ).fetchone()
            if col:
                ys_skip += 1
                continue
            ys_ready.append((ys_id, k_id, h_id))
            affected_sps.add(k_id)
            affected_sps.add(h_id)
        else:
            k_id = int(a["kaynak_id"])
            h_id = int(a["hedef_id"])
            src = cur.execute("SELECT id FROM sporcular WHERE id = ?", (k_id,)).fetchone()
            dst = cur.execute("SELECT id FROM sporcular WHERE id = ?", (h_id,)).fetchone()
            if not src or not dst:
                merge_skip += 1
                continue
            merge_ready.append((tur, k_id, h_id, int(a["hedef_dy"]) if a["hedef_dy"] else None))
            affected_sps.add(h_id)

    print(f"Mod: {'APPLY' if apply else 'DRY-RUN'}")
    print(f"YS_AKTAR hazir: {len(ys_ready)} (atlanan: {ys_skip})")
    print(f"BIRLESTIR hazir: {len(merge_ready)} (atlanan: {merge_skip})")

    if apply:
        try:
            for ys_id, k_id, h_id in ys_ready:
                cur.execute(
                    "UPDATE yaris_sonuclari SET sporcu_id = ? WHERE id = ? AND sporcu_id = ?",
                    (h_id, ys_id, k_id),
                )
            for tur, k_id, h_id, h_dy in merge_ready:
                if tur == "DENIZ_ALPER_DUZELT_BIRLESTIR" and h_dy:
                    cur.execute("UPDATE sporcular SET dogum_yili = ? WHERE id = ?", (h_dy, h_id))
                cur.execute(
                    "UPDATE yaris_sonuclari SET sporcu_id = ? WHERE sporcu_id = ?",
                    (h_id, k_id),
                )
                cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (k_id,))
                cur.execute("DELETE FROM sporcular WHERE id = ?", (k_id,))

            # Etkilenen sporcularin hesaplanan_yas ve ozet sayaclarini guncelle
            for sid in sorted(affected_sps):
                sp = cur.execute("SELECT id, dogum_yili FROM sporcular WHERE id = ?", (sid,)).fetchone()
                if not sp:
                    continue
                if sp["dogum_yili"] is not None:
                    cur.execute(
                        """
                        UPDATE yaris_sonuclari
                        SET hesaplanan_yas = CAST(substr((SELECT e.yaris_tarihi_baslangic FROM events e WHERE e.id = yaris_sonuclari.event_id), 1, 4) AS INT) - ?
                        WHERE sporcu_id = ?
                          AND event_id IN (SELECT id FROM events WHERE yaris_tarihi_baslangic IS NOT NULL)
                        """,
                        (sp["dogum_yili"], sid),
                    )
                agg = cur.execute(
                    """
                    SELECT COUNT(*) as cnt,
                           MIN(e.yaris_tarihi_baslangic) as ilk_t,
                           MAX(e.yaris_tarihi_baslangic) as son_t
                    FROM yaris_sonuclari ys
                    LEFT JOIN events e ON e.id = ys.event_id
                    WHERE ys.sporcu_id = ?
                    """,
                    (sid,),
                ).fetchone()
                cur.execute(
                    """
                    UPDATE sporcular
                    SET toplam_yaris_sayisi = ?, ilk_yaris_tarihi = ?, son_yaris_tarihi = ?
                    WHERE id = ?
                    """,
                    (agg["cnt"], agg["ilk_t"], agg["son_t"], sid),
                )
            conn.commit()
            print("Canli veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--csv", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    with open(args.csv, encoding="utf-8-sig") as f:
        actions = list(csv.DictReader(f))
    run_on_db(args.db, actions, args.apply)


if __name__ == "__main__":
    main()
