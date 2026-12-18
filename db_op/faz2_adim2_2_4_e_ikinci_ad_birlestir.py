# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.4.e: Aynı Kulüp + Aynı Doğum Yılı + İkinci Ad Farkı Birleştirme

Kapsam:
- Aynı (kulup_id, dogum_yili, cinsiyet) altında:
  - İki sporcu da en az 2 kelimeli,
  - İlk kelimeleri (ad) ve son kelimeleri (soyad) birebir aynı (normalize),
  - Yalnızca birinde ek ikinci ad (ör. 'Deniz ALKAN' <-> 'Deniz Bora ALKAN') var,
  - Aynı yarışta (event_id) çakışma (ikisinin birden aynı müsabakada farklı dereceyle
    yüzmesi gibi) YOKSA -> kısa/eski kayıt uzun (tam 2. adlı) ve güncel kayda birleştirilir.

Varsayılan mod --dry-run (salt-okunur).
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
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    sp_clubs = defaultdict(set)
    sp_races = defaultdict(set)
    ys_stats = {}
    for sid, kid, eid, yno, mes, stil in conn.execute(
        "SELECT sporcu_id, kulup_id, event_id, yaris_no, mesafe, stil FROM yaris_sonuclari"
    ):
        if kid is not None:
            sp_clubs[sid].add(kid)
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

    by_cdc = defaultdict(list)
    for r in rows:
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        if not nm or nm.startswith("Maskeli") or r["cinsiyet"] not in ("ERKEK", "KADIN") or r["dogum_yili"] is None:
            continue
        if r["birincil_kulup_id"] is not None:
            sp_clubs[sid].add(r["birincil_kulup_id"])
        for kid in sp_clubs[sid]:
            by_cdc[(kid, r["dogum_yili"], r["cinsiyet"])].append(dict(r))

    # (first_tok, last_tok, dy, cins) -> eşleşen çiftler (birleştirme grafiği için union-find)
    cand_pairs = set()
    for (kid, dy, cins), grp in by_cdc.items():
        if len(grp) < 2 or len(grp) > 80:
            continue
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                a, b = grp[i], grp[j]
                if a["id"] == b["id"]:
                    continue
                ta = norm_tr(a["sporcu_adi"]).split()
                tb = norm_tr(b["sporcu_adi"]).split()
                if len(ta) >= 2 and len(tb) >= 2 and ta[0] == tb[0] and ta[-1] == tb[-1] and len(ta) != len(tb):
                    # Tekil harf/kısaltma olanları hariç tut (ör. A. YILMAZ)
                    if len(ta[0]) < 2 or len(tb[0]) < 2 or "." in ta[0]:
                        continue
                    # Aynı yarış serisinde (event_id, yaris_no, mesafe, stil) ikisi birden yüzmüşse farklı kişilerdir
                    if sp_races[a["id"]] & sp_races[b["id"]]:
                        continue
                    pair = (min(a["id"], b["id"]), max(a["id"], b["id"]))
                    cand_pairs.add(pair)

    sp_map = {r["id"]: dict(r) for r in rows}
    parent = {}

    def find(x):
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    all_nodes = set()
    for a, b in cand_pairs:
        all_nodes.add(a)
        all_nodes.add(b)
        union(a, b)

    comps = defaultdict(list)
    for x in all_nodes:
        comps[find(x)].append(sp_map[x])

    actions = []
    for root, grp in sorted(comps.items(), key=lambda kv: kv[0]):
        if len(grp) < 2:
            continue
        # Duplike soyadlı (ör. 'Yıkık YIKIK') kayıtlar yerine temiz olanı, sonra uzun > Türkçe > güncel tarih
        grp_sorted = sorted(
            grp,
            key=lambda x: (
                0 if (len(x["sporcu_adi"].split()) >= 3 and norm_tr(x["sporcu_adi"].split()[-1]) == norm_tr(x["sporcu_adi"].split()[-2])) else 1,
                len(x["sporcu_adi"].split()),
                tr_score(x["sporcu_adi"]),
                ys_stats.get(x["id"], (0, ""))[1],
                ys_stats.get(x["id"], (0, ""))[0],
                -x["id"],
            ),
            reverse=True,
        )
        master = grp_sorted[0]
        for dup in grp_sorted[1:]:
            actions.append({
                "silinen_id": dup["id"],
                "silinen_ad": dup["sporcu_adi"],
                "silinen_ys": ys_stats.get(dup["id"], (0, ""))[0],
                "hedef_id": master["id"],
                "hedef_ad": master["sporcu_adi"],
                "hedef_ys": ys_stats.get(master["id"], (0, ""))[0],
                "dogum_yili": master["dogum_yili"],
                "cinsiyet": master["cinsiyet"],
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_4_e_ikinci_ad_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "silinen_id", "silinen_ad", "silinen_ys",
                "hedef_id", "hedef_ad", "hedef_ys",
                "dogum_yili", "cinsiyet",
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
