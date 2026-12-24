# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.15: Kalan (norm_ad, cinsiyet) + dogum_yili=NULL Adaslarin & 1 Kesin Ciftin Birlestirilmesi

Kapsam:
1. KESIN_CIFT: 155495 <-> 155568 ('Meryem Inci YILMAZ', 2010, KADIN).
2. EKSIK_DY_BIRLESTIR: 2.2.10-2.2.14 sonrasi kalan ve biri dogum_yili=NULL, digeri DOLU olan
   (norm_tr(sporcu_adi), cinsiyet) gruplarinda:
   - AYNI_KULUP: Ferdi (2486) haric ortak kulup_id altinda tekil dogum_yili adayi varsa,
   - AYNI_IL: Ortak kulupler.il veya events.il altinda tekil dogum_yili adayi varsa
     ve (event_id, mesafe, stil) yaris cakismasi yoksa birlestirilir.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
FERDI_ID = 2486


def norm_tr(s: str) -> str:
    return (
        (s or "")
        .replace("İ", "I")
        .replace("ı", "I")
        .replace("Ş", "S")
        .replace("ş", "S")
        .replace("Ğ", "G")
        .replace("ğ", "G")
        .replace("Ü", "U")
        .replace("ü", "U")
        .replace("Ö", "O")
        .replace("ö", "O")
        .replace("Ç", "C")
        .replace("ç", "C")
        .upper()
        .strip()
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    kulup_il = {r[0]: r[1] for r in conn.execute("SELECT id, il FROM kulupler")}
    event_il = {r[0]: r[1] for r in conn.execute("SELECT id, sehir FROM events")}

    sp_clubs = defaultdict(set)
    sp_ils = defaultdict(set)
    sp_ev_ils = defaultdict(set)
    sp_races = defaultdict(set)
    ys_counts = defaultdict(int)

    for sid, kid, eid, mes, stil in conn.execute(
        "SELECT sporcu_id, kulup_id, event_id, mesafe, stil FROM yaris_sonuclari"
    ):
        ys_counts[sid] += 1
        sp_races[sid].add((eid, mes, stil))
        if kid is not None and kid != FERDI_ID:
            sp_clubs[sid].add(kid)
            il = kulup_il.get(kid)
            if il:
                sp_ils[sid].add(il)
        if eid is not None:
            eil = event_il.get(eid)
            if eil and eil not in ("Genel", "Türkiye", "Bölge"):
                sp_ev_ils[sid].add(eil)

    rows = conn.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id
        FROM sporcular
        WHERE COALESCE(cinsiyet, '') NOT IN ('Takım', 'Karma', '')
          AND sporcu_adi NOT LIKE 'Maskeli%'
        ORDER BY id
        """
    ).fetchall()

    by_exact = defaultdict(list)
    by_name_cins = defaultdict(list)
    for r in rows:
        d = dict(r)
        if d["birincil_kulup_id"] and d["birincil_kulup_id"] != FERDI_ID:
            sp_clubs[d["id"]].add(d["birincil_kulup_id"])
            il = kulup_il.get(d["birincil_kulup_id"])
            if il:
                sp_ils[d["id"]].add(il)
        n = norm_tr(d["sporcu_adi"])
        if d["dogum_yili"] is not None:
            by_exact[(n, d["dogum_yili"], d["cinsiyet"])].append(d)
        by_name_cins[(n, d["cinsiyet"])].append(d)

    actions = []
    counts = {"KESIN_CIFT": 0, "AYNI_KULUP": 0, "AYNI_IL": 0, "AYNI_EVENT_IL": 0}
    merged_away = set()

    # 1. Kesin (norm_ad, dy, cinsiyet) ciftleri
    for key, grp in by_exact.items():
        if len(grp) < 2:
            continue
        grp.sort(key=lambda x: (-ys_counts[x["id"]], x["id"]))
        dst = grp[0]
        for src in grp[1:]:
            if src["id"] in merged_away:
                continue
            counts["KESIN_CIFT"] += 1
            merged_away.add(src["id"])
            if args.apply:
                merge_athlete(conn, src["id"], dst["id"])
            actions.append({
                "src_id": src["id"], "dst_id": dst["id"], "sebep": "KESIN_CIFT",
                "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                "dy": dst["dogum_yili"], "cinsiyet": dst["cinsiyet"],
            })

    # 2. dogum_yili=NULL vs DOLU
    for (n, cins), grp in sorted(by_name_cins.items()):
        null_list = [x for x in grp if x["dogum_yili"] is None and x["id"] not in merged_away]
        full_list = [x for x in grp if x["dogum_yili"] is not None and x["id"] not in merged_away]
        if not null_list or not full_list:
            continue

        for src in null_list:
            sid = src["id"]
            # Ayni kulup kontrolu
            club_cands = [d for d in full_list if sp_clubs[sid] & sp_clubs[d["id"]]]
            distinct_dy_club = {d["dogum_yili"] for d in club_cands}
            if len(distinct_dy_club) == 1:
                dst = max(club_cands, key=lambda x: (ys_counts[x["id"]], -x["id"]))
                if not (sp_races[sid] & sp_races[dst["id"]]):
                    counts["AYNI_KULUP"] += 1
                    merged_away.add(sid)
                    if args.apply:
                        merge_athlete(conn, sid, dst["id"])
                    actions.append({
                        "src_id": sid, "dst_id": dst["id"], "sebep": "AYNI_KULUP",
                        "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                        "dy": dst["dogum_yili"], "cinsiyet": cins,
                    })
                    continue

            # Ayni kulup.il kontrolu
            il_cands = [d for d in full_list if sp_ils[sid] & sp_ils[d["id"]]]
            distinct_dy_il = {d["dogum_yili"] for d in il_cands}
            if len(distinct_dy_il) == 1:
                dst = max(il_cands, key=lambda x: (ys_counts[x["id"]], -x["id"]))
                if not (sp_races[sid] & sp_races[dst["id"]]):
                    counts["AYNI_IL"] += 1
                    merged_away.add(sid)
                    if args.apply:
                        merge_athlete(conn, sid, dst["id"])
                    actions.append({
                        "src_id": sid, "dst_id": dst["id"], "sebep": "AYNI_IL",
                        "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                        "dy": dst["dogum_yili"], "cinsiyet": cins,
                    })
                    continue

            # Ayni event.il (veya kulup.il <-> event.il) kontrolu
            src_all_ils = sp_ils[sid] | sp_ev_ils[sid]
            ev_cands = [d for d in full_list if src_all_ils & (sp_ils[d["id"]] | sp_ev_ils[d["id"]])]
            distinct_dy_ev = {d["dogum_yili"] for d in ev_cands}
            if len(distinct_dy_ev) == 1 and len({d["id"] for d in ev_cands}) == 1:
                dst = ev_cands[0]
                if not (sp_races[sid] & sp_races[dst["id"]]):
                    counts["AYNI_EVENT_IL"] += 1
                    merged_away.add(sid)
                    if args.apply:
                        merge_athlete(conn, sid, dst["id"])
                    actions.append({
                        "src_id": sid, "dst_id": dst["id"], "sebep": "AYNI_EVENT_IL",
                        "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                        "dy": dst["dogum_yili"], "cinsiyet": cins,
                    })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_15_kalan_eksik_dy_uygulanan.csv" if args.apply else "faz2_adim2_2_15_kalan_eksik_dy_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["src_id", "dst_id", "sebep", "src_ad", "dst_ad", "dy", "cinsiyet"])
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print("Islem dagilimi:", counts)
    print(f"Toplam birlestirme: {len(actions)} | Mevcut sporcular sayisi: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
