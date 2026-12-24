# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.6 & Bolum B: sporcular Sayac/Tarih Guncelleme ve sporcu_kulup_tarihce Yeniden Insasi

Kapsam:
1. Adim 2.6 (sporcular):
   yaris_sonuclari + events uzerinden her sporcu icin `toplam_yaris_sayisi`, `ilk_yaris_tarihi`
   ve `son_yaris_tarihi` sifirdan hesaplanir.
2. Bolum B (sporcu_kulup_tarihce + yaris_sonuclari.sporcu_kulup_tarihce_id):
   Her sporcunun `kulup_id IS NOT NULL` olan yarislari kronolojik siraya konur; ardisik kulup
   degisimleri donemlere (`donem_sirasi=1,2,...`, son donem `aktif_kulup_mu=1`) ayrilir ve
   `yaris_sonuclari.sporcu_kulup_tarihce_id` iliskileri yeniden baglanir.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    # 1. Adim 2.6: sporcular sayac & tarih
    sp_stats = {}
    for sid, cnt, mn, mx in conn.execute(
        """
        SELECT y.sporcu_id,
               COUNT(*) AS cnt,
               MIN(NULLIF(TRIM(e.yaris_tarihi_baslangic), '')) AS ilk_t,
               MAX(NULLIF(TRIM(e.yaris_tarihi_baslangic), '')) AS son_t
        FROM yaris_sonuclari y
        LEFT JOIN events e ON e.id = y.event_id
        GROUP BY y.sporcu_id
        """
    ):
        sp_stats[sid] = (cnt, mn, mx)

    sp_updates = []
    for r in conn.execute(
        "SELECT id, toplam_yaris_sayisi, ilk_yaris_tarihi, son_yaris_tarihi FROM sporcular ORDER BY id"
    ):
        sid = r["id"]
        new_cnt, new_ilk, new_son = sp_stats.get(sid, (0, None, None))
        if (
            r["toplam_yaris_sayisi"] != new_cnt
            or (r["ilk_yaris_tarihi"] or None) != new_ilk
            or (r["son_yaris_tarihi"] or None) != new_son
        ):
            sp_updates.append((new_cnt, new_ilk, new_son, sid))

    # 2. Bolum B: sporcu_kulup_tarihce (UNIQUE(sporcu_id, kulup_id) kisiti geregi sporcu+kulup bazli tekil donem)
    birincil_map = {r[0]: r[1] for r in conn.execute("SELECT id, birincil_kulup_id FROM sporcular")}
    ys_by_sp_club = defaultdict(lambda: defaultdict(lambda: {"dates": [], "yids": []}))
    for yid, sid, kid, dt in conn.execute(
        """
        SELECT y.id, y.sporcu_id, y.kulup_id, NULLIF(TRIM(e.yaris_tarihi_baslangic), '') AS dt
        FROM yaris_sonuclari y
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.kulup_id IS NOT NULL
        """
    ):
        d = ys_by_sp_club[sid][kid]
        d["yids"].append(yid)
        if dt:
            d["dates"].append(dt)

    periods = []  # (sporcu_id, kulup_id, ilk_t, son_t, cnt, donem_sirasi, aktif_mu, yid_list)
    for sid, club_map in ys_by_sp_club.items():
        items = []
        for kid, info in club_map.items():
            ilk_t = min(info["dates"]) if info["dates"] else None
            son_t = max(info["dates"]) if info["dates"] else None
            items.append({
                "kulup_id": kid,
                "ilk_t": ilk_t,
                "son_t": son_t,
                "min_yid": min(info["yids"]),
                "max_yid": max(info["yids"]),
                "yids": info["yids"],
            })
        items.sort(key=lambda x: (x["ilk_t"] or "9999-99-99", x["min_yid"]))
        aktif_kid = birincil_map.get(sid)
        if aktif_kid not in club_map:
            latest = max(items, key=lambda x: (x["son_t"] or "", x["max_yid"]))
            aktif_kid = latest["kulup_id"]

        for idx, p in enumerate(items, start=1):
            aktif = 1 if p["kulup_id"] == aktif_kid else 0
            periods.append((
                sid,
                p["kulup_id"],
                p["ilk_t"],
                p["son_t"],
                len(p["yids"]),
                idx,
                aktif,
                p["yids"],
            ))

    old_tarihce_cnt = conn.execute("SELECT COUNT(*) FROM sporcu_kulup_tarihce").fetchone()[0]
    old_null_fk = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_kulup_tarihce_id IS NULL").fetchone()[0]
    linked_ys = sum(len(p[7]) for p in periods)

    if args.apply:
        cur = conn.cursor()
        try:
            cur.executemany(
                "UPDATE sporcular SET toplam_yaris_sayisi=?, ilk_yaris_tarihi=?, son_yaris_tarihi=? WHERE id=?",
                sp_updates,
            )
            cur.execute("DELETE FROM sporcu_kulup_tarihce")
            cur.execute("UPDATE yaris_sonuclari SET sporcu_kulup_tarihce_id = NULL")

            ys_fk_updates = []
            for sid, kid, ilk_t, son_t, cnt, d_sira, aktif, yids in periods:
                cur.execute(
                    """
                    INSERT INTO sporcu_kulup_tarihce
                    (sporcu_id, kulup_id, ilk_yaris_tarihi, son_yaris_tarihi, toplam_yaris_sayisi, donem_sirasi, aktif_kulup_mu)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (sid, kid, ilk_t, son_t, cnt, d_sira, aktif),
                )
                tid = cur.lastrowid
                for yid in yids:
                    ys_fk_updates.append((tid, yid))

            cur.executemany("UPDATE yaris_sonuclari SET sporcu_kulup_tarihce_id = ? WHERE id = ?", ys_fk_updates)
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_6_sayac_tarihce_uygulanan.csv" if args.apply else "faz2_adim2_6_sayac_tarihce_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["metrik", "deger"])
        w.writerow(["sporcular_guncellenecek", len(sp_updates)])
        w.writerow(["eski_tarihce_sayisi", old_tarihce_cnt])
        w.writerow(["yeni_tarihce_sayisi", len(periods)])
        w.writerow(["tekil_sporcu_tarihceli", len(ys_by_sp_club)])
        w.writerow(["eski_null_tarihce_fk", old_null_fk])
        w.writerow(["baglanacak_yaris_satiri", linked_ys])

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"2.6 sporcular guncellenecek: {len(sp_updates)}")
    print(f"B sporcu_kulup_tarihce: {old_tarihce_cnt} -> {len(periods)} (tekil sporcu: {len(ys_by_sp_club)})")
    print(f"yaris_sonuclari.sporcu_kulup_tarihce_id baglanacak: {linked_ys} (eski NULL: {old_null_fk})")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
