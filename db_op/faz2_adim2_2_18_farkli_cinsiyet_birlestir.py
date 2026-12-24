# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.18: Ayni (norm_ad, dogum_yili) + Farkli Cinsiyet (ERKEK/KADIN) Mukerrerlerinin Birlestirilmesi

Kapsam:
- Ayni (norm_tr(sporcu_adi), dogum_yili) icinde hem ERKEK hem KADIN kaydi bulunan ~204 grup incelenir.
- Unisex isimlerin (Deniz, Derin, Ada vb.) gercek farkli kisilerle karismamasi icin kati kurallar uygulanir:
  1. AYNI_KULUP_CINSIYET: Ferdi (2486) haric ayni kulup_id altinda olup yaris cakismasi
     (`(event_id, mesafe, stil)`) olmayan ciftler (unisex olsa bile ayni kulup+ad+dy+no-conflict).
  2. BASKIN_ISIM_VE_IL: DB isim korpusunda on adi >= %95 tek cinsiyete ait (`n >= 20`, or. Hasan, Damla,
     Rabia, Basak) VE ortak il (`kulupler.il` veya `events.sehir`) paylasan VE yaris cakismasi olmayan ciftler
     (dogru cinsiyetli kayit `dst`, yanlis cinsiyetli kayit `src` olur).

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from collections import Counter, defaultdict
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

    sp_clubs = defaultdict(set)
    sp_ils = defaultdict(set)
    sp_races = defaultdict(set)
    ys_counts = defaultdict(int)

    for sid, kid, eid, mes, stil in conn.execute(
        "SELECT sporcu_id, kulup_id, event_id, mesafe, stil FROM yaris_sonuclari"
    ):
        ys_counts[sid] += 1
        sp_races[sid].add((eid, mes, stil))
        if kid and kid != FERDI_ID:
            sp_clubs[sid].add(kid)
            if kulup_il.get(kid):
                sp_ils[sid].add(kulup_il[kid])
        if eid and event_il.get(eid) and event_il[eid] not in ("Genel", "Türkiye", "Bölge"):
            sp_ils[sid].add(event_il[eid])

    rows = conn.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id
        FROM sporcular
        WHERE COALESCE(cinsiyet, '') IN ('ERKEK', 'KADIN')
          AND sporcu_adi NOT LIKE 'Maskeli%'
          AND dogum_yili IS NOT NULL
        ORDER BY id
        """
    ).fetchall()

    fn_counts = defaultdict(Counter)
    by_name_dy = defaultdict(list)

    for r in rows:
        d = dict(r)
        if d["birincil_kulup_id"] and d["birincil_kulup_id"] != FERDI_ID:
            sp_clubs[d["id"]].add(d["birincil_kulup_id"])
            if kulup_il.get(d["birincil_kulup_id"]):
                sp_ils[d["id"]].add(kulup_il[d["birincil_kulup_id"]])
        toks = norm_tr(d["sporcu_adi"]).split()
        if len(toks) >= 2:
            fn_counts[toks[0]][d["cinsiyet"]] += 1
        by_name_dy[(norm_tr(d["sporcu_adi"]), d["dogum_yili"])].append(d)

    def dominant_gender(name: str):
        toks = norm_tr(name).split()
        if not toks:
            return None, 0.0
        cnt = fn_counts[toks[0]]
        tot = cnt["ERKEK"] + cnt["KADIN"]
        if tot < 20:
            return None, 0.0
        if cnt["ERKEK"] / tot >= 0.95:
            return "ERKEK", cnt["ERKEK"] / tot
        if cnt["KADIN"] / tot >= 0.95:
            return "KADIN", cnt["KADIN"] / tot
        return None, 0.0

    actions = []
    counts = {"AYNI_KULUP_CINSIYET": 0, "BASKIN_ISIM_VE_IL": 0}
    merged_away = set()

    for (n, dy), grp in sorted(by_name_dy.items()):
        if len({x["cinsiyet"] for x in grp}) < 2:
            continue
        dom_g, dom_ratio = dominant_gender(grp[0]["sporcu_adi"])

        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                a, b = grp[i], grp[j]
                if a["id"] in merged_away or b["id"] in merged_away:
                    continue
                if a["cinsiyet"] == b["cinsiyet"]:
                    continue
                if sp_races[a["id"]] & sp_races[b["id"]]:
                    continue

                same_club = bool(sp_clubs[a["id"]] & sp_clubs[b["id"]])
                same_il = bool(sp_ils[a["id"]] & sp_ils[b["id"]])

                if same_club:
                    sebep = "AYNI_KULUP_CINSIYET"
                elif dom_g and same_il:
                    sebep = "BASKIN_ISIM_VE_IL"
                else:
                    continue

                # Dogru cinsiyetli olani (veya daha cok yarisli olani) dst sec
                if dom_g:
                    if a["cinsiyet"] == dom_g and b["cinsiyet"] != dom_g:
                        dst, src = a, b
                    elif b["cinsiyet"] == dom_g and a["cinsiyet"] != dom_g:
                        dst, src = b, a
                    else:
                        continue
                else:
                    dst, src = (a, b) if (ys_counts[a["id"]], -a["id"]) >= (ys_counts[b["id"]], -b["id"]) else (b, a)

                counts[sebep] += 1
                merged_away.add(src["id"])
                if args.apply:
                    merge_athlete(conn, src["id"], dst["id"])
                actions.append({
                    "src_id": src["id"], "dst_id": dst["id"], "sebep": sebep,
                    "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                    "src_cins": src["cinsiyet"], "dst_cins": dst["cinsiyet"],
                    "dy": dy, "baskin_oran": f"{dom_ratio:.2f}" if dom_g else "",
                })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_18_farkli_cinsiyet_uygulanan.csv" if args.apply else "faz2_adim2_2_18_farkli_cinsiyet_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["src_id", "dst_id", "sebep", "src_ad", "dst_ad", "src_cins", "dst_cins", "dy", "baskin_oran"],
        )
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
