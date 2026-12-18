# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.6.c: Aynı İl + Aynı Doğum Yılı + Yüksek İsim Benzerliği (>= 0.92)

Kapsam:
- Aynı (kulupler.il, dogum_yili, cinsiyet) altında:
  - Maskeli ve Takım kayıtları hariç,
  - Aynı yarış serisinde (sp_races) çakışmayan,
  - Soyad alt-dizi korumalı (DOĞAN vs AYDOĞAN vb. hariç),
  - Normalize tam ad benzerliği >= 0.92 olan çiftler birleştirilir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import difflib
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TR_CHARS = set("çğıöşüÇĞİÖŞÜ")


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def tr_score(name: str) -> int:
    return sum(1 for ch in name if ch in TR_CHARS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--min-ratio", type=float, default=0.92)
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    kulup_il = {r[0]: r[1] for r in conn.execute("SELECT id, il FROM kulupler")}
    sp_ils = defaultdict(set)
    sp_races = defaultdict(set)
    ys_stats = {}
    for sid, kid, eid, yno, mes, stil in conn.execute(
        "SELECT sporcu_id, kulup_id, event_id, yaris_no, mesafe, stil FROM yaris_sonuclari"
    ):
        if kid is not None and kulup_il.get(kid):
            sp_ils[sid].add(kulup_il[kid])
        if eid is not None:
            sp_races[sid].add((eid, yno, mes, stil))
    for sid, cnt, mx in conn.execute(
        "SELECT y.sporcu_id, COUNT(*), MAX(e.yaris_tarihi_baslangic) "
        "FROM yaris_sonuclari y LEFT JOIN events e ON e.id = y.event_id GROUP BY y.sporcu_id"
    ):
        ys_stats[sid] = (cnt, mx or "")

    rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular ORDER BY id"
    ).fetchall()

    by_il_dc = defaultdict(list)
    for r in rows:
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        if not nm or nm.startswith("Maskeli") or r["cinsiyet"] not in ("ERKEK", "KADIN") or r["dogum_yili"] is None:
            continue
        if " " not in nm:
            continue
        if r["birincil_kulup_id"] is not None and kulup_il.get(r["birincil_kulup_id"]):
            sp_ils[sid].add(kulup_il[r["birincil_kulup_id"]])
        for il in sp_ils[sid]:
            by_il_dc[(il, r["dogum_yili"], r["cinsiyet"])].append(dict(r))

    pair_scores = {}
    for (il, dy, cins), grp in by_il_dc.items():
        if len(grp) < 2 or len(grp) > 250:
            continue
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                a, b = grp[i], grp[j]
                if a["id"] == b["id"] or (sp_races[a["id"]] & sp_races[b["id"]]):
                    continue
                na, nb = norm_tr(a["sporcu_adi"]), norm_tr(b["sporcu_adi"])
                if na == nb:
                    continue
                ta, tb = na.split(), nb.split()
                if ta[-1] != tb[-1] and (ta[-1] in tb[-1] or tb[-1] in ta[-1]) and abs(len(ta[-1]) - len(tb[-1])) >= 2:
                    continue
                ratio = difflib.SequenceMatcher(None, na, nb).ratio()
                if ratio >= args.min_ratio:
                    pair = (min(a["id"], b["id"]), max(a["id"], b["id"]))
                    if pair not in pair_scores or ratio > pair_scores[pair]:
                        pair_scores[pair] = ratio

    parent = {}
    all_nodes = set()

    def find(x):
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for a, b in pair_scores:
        all_nodes.add(a)
        all_nodes.add(b)
        union(a, b)

    sp_map = {r["id"]: dict(r) for r in rows}
    comps = defaultdict(list)
    for x in all_nodes:
        comps[find(x)].append(sp_map[x])

    actions = []
    for root, grp in sorted(comps.items(), key=lambda kv: kv[0]):
        if len(grp) < 2:
            continue
        grp_sorted = sorted(
            grp,
            key=lambda x: (
                ys_stats.get(x["id"], (0, ""))[1],
                tr_score(x["sporcu_adi"]),
                ys_stats.get(x["id"], (0, ""))[0],
                -x["id"],
            ),
            reverse=True,
        )
        master = grp_sorted[0]
        for dup in grp_sorted[1:]:
            pair = (min(dup["id"], master["id"]), max(dup["id"], master["id"]))
            ratio = pair_scores.get(pair, difflib.SequenceMatcher(None, norm_tr(dup["sporcu_adi"]), norm_tr(master["sporcu_adi"])).ratio())
            actions.append({
                "silinen_id": dup["id"],
                "silinen_ad": dup["sporcu_adi"],
                "silinen_ys": ys_stats.get(dup["id"], (0, ""))[0],
                "hedef_id": master["id"],
                "hedef_ad": master["sporcu_adi"],
                "hedef_ys": ys_stats.get(master["id"], (0, ""))[0],
                "dogum_yili": master["dogum_yili"],
                "cinsiyet": master["cinsiyet"],
                "benzerlik": f"{ratio:.3f}",
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_6_c_il_fuzzy_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "silinen_id", "silinen_ad", "silinen_ys",
                "hedef_id", "hedef_ad", "hedef_ys",
                "dogum_yili", "cinsiyet", "benzerlik",
            ],
        )
        w.writeheader()
        w.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirme: {len(actions)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                merge_athlete(cur, a["silinen_id"], a["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
