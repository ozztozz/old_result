# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.26: Yeni Kurtarilan (2.2.25) & Kulupsuz/Ferdi (1-3 Yaris) Kayitlarin Tekil Adas Birlestirmesi

Kapsam:
- `2.2.25` ile `Takim` etiketinden kurtarilan 48 sporcu ve `birincil_kulup_id IN (NULL, 2486)` olan
  1-3 yarisli sporcular icin (norm_ad, cinsiyet) uzerinden DB'de tekil adas aranir.
- 2 kelimeli adlarda il uyumu (`kulupler.il` / `events.sehir`) zorunludur; >=3 kelimeli nadir adlarda
  il uyumu veya DB tekilligi yeterlidir. Yaris cakismasi (`(event_id, mesafe, stil)`) olmamalidir.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
RESCUED_CSV = REPORT_DIR / "faz2_adim2_2_25_takim_karma_uygulanan.csv"


def norm_tr(s: str) -> str:
    return (
        (s or "")
        .replace("İ", "I").replace("ı", "I")
        .replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G")
        .replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O")
        .replace("Ç", "C").replace("ç", "C")
        .upper().strip()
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

    sp_races = defaultdict(set)
    sp_ev_ils = defaultdict(set)
    ys_cnt = defaultdict(int)
    for sid, eid, mes, stil in conn.execute("SELECT sporcu_id, event_id, mesafe, stil FROM yaris_sonuclari"):
        ys_cnt[sid] += 1
        if eid:
            sp_races[sid].add((eid, mes, stil))
            eil = event_il.get(eid)
            if eil and eil not in ("Genel", "Türkiye", "Bölge"):
                sp_ev_ils[sid].add(eil)

    rescued_ids = set()
    if RESCUED_CSV.exists():
        with open(RESCUED_CSV, encoding="utf-8-sig") as f:
            rescued_ids = {int(r["sporcu_id"]) for r in csv.DictReader(f) if r["islem"] == "TAKIM_KURTAR"}

    rows = conn.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id
        FROM sporcular
        WHERE COALESCE(cinsiyet, '') IN ('ERKEK', 'KADIN')
          AND sporcu_adi NOT LIKE 'Maskeli%'
        ORDER BY id
        """
    ).fetchall()

    by_nc = defaultdict(list)
    for r in rows:
        by_nc[(norm_tr(r["sporcu_adi"]), r["cinsiyet"])].append(dict(r))

    actions = []
    merged_away = set()

    for r in rows:
        sid = r["id"]
        if sid in merged_away:
            continue
        kid = r["birincil_kulup_id"]
        is_rescued = sid in rescued_ids
        is_ferdi_low = (kid is None or kid == 2486) and (1 <= ys_cnt[sid] <= 3)
        if not (is_rescued or is_ferdi_low):
            continue

        n = norm_tr(r["sporcu_adi"])
        toks = n.split()
        if len(toks) < 2:
            continue

        cands = [
            x for x in by_nc.get((n, r["cinsiyet"]), [])
            if x["id"] != sid and x["id"] not in merged_away and not (sp_races[sid] & sp_races[x["id"]])
        ]
        if r["dogum_yili"]:
            cands = [x for x in cands if x["dogum_yili"] is None or x["dogum_yili"] == r["dogum_yili"]]
        elif is_ferdi_low:
            cands = [x for x in cands if x["dogum_yili"] is not None and x["birincil_kulup_id"] and x["birincil_kulup_id"] != 2486]

        if len(cands) != 1:
            continue
        dst = cands[0]

        src_ils = ({kulup_il[kid]} if kid and kulup_il.get(kid) else set()) | sp_ev_ils[sid]
        dst_kid = dst["birincil_kulup_id"]
        dst_ils = ({kulup_il[dst_kid]} if dst_kid and kulup_il.get(dst_kid) else set()) | sp_ev_ils[dst["id"]]
        same_il = bool(src_ils & dst_ils)

        if len(toks) == 2 and not same_il:
            continue

        merged_away.add(sid)
        if args.apply:
            merge_athlete(conn, sid, dst["id"])
        actions.append({
            "src_id": sid, "dst_id": dst["id"],
            "kaynak": "KURTARILAN_48" if is_rescued else "FERDI_AZ_YARIS",
            "src_ad": r["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
            "dy": dst["dogum_yili"] or "", "cinsiyet": r["cinsiyet"],
            "il_ortak": same_il,
        })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_26_kulupsuz_ferdi_uygulanan.csv" if args.apply else "faz2_adim2_2_26_kulupsuz_ferdi_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f, fieldnames=["src_id", "dst_id", "kaynak", "src_ad", "dst_ad", "dy", "cinsiyet", "il_ortak"]
        )
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Birlestirme: {len(actions)} | Mevcut sporcular: {total_sp}")
    for a in actions:
        print(f"  {a['kaynak']:14s} | {a['src_id']} {a['src_ad']!r} -> {a['dst_id']} {a['dst_ad']!r} (dy={a['dy']}, il={a['il_ortak']})")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
