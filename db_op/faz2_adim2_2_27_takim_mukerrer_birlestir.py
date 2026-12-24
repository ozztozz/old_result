# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.27: Takim (cinsiyet='Takım') Mukerrer Kayitlarinin Tekillestirilmesi

Kapsam:
- `cinsiyet='Takım'` ve `birincil_kulup_id NOT IN (NULL, 2486)` olan kayitlar kulup bazinda gruplanir.
- `UMUT-EMİRHAN-ENGİN-ÖMER` gibi tireli sporcu-listesi bayrak takimlari haric tutulur.
- Ayni kulube ait birden fazla kulup-adli takim kaydi (`Aykon Spor KULÜBÜ` / `Aykon Spor Kulübü`,
  `Enka Spor KULÜBÜ` / `Enka Spor Kulübü` / `Enka Spor Kulubi` vb.) en cok yarisli ana takim kaydina
  (`kulupler.kulup_adi` ile standardize edilerek) birlestirilir.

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
RE_NAMED_SQUAD = re.compile(r"^[A-ZÇĞİÖŞÜ\.\s]+(?:-[A-ZÇĞİÖŞÜ\.\s]+){2,}$")
EXCLUDE_IDS = {153867, 162683, 110790, 56820}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    kulup_names = {r[0]: r[1] for r in conn.execute("SELECT id, kulup_adi FROM kulupler")}
    ys_cnt = defaultdict(int)
    for sid, in conn.execute("SELECT sporcu_id FROM yaris_sonuclari"):
        ys_cnt[sid] += 1

    rows = conn.execute(
        """
        SELECT id, sporcu_adi, birincil_kulup_id
        FROM sporcular
        WHERE cinsiyet = 'Takım'
          AND birincil_kulup_id IS NOT NULL
          AND birincil_kulup_id != 2486
        ORDER BY id
        """
    ).fetchall()

    by_kid = defaultdict(list)
    for r in rows:
        ad = (r["sporcu_adi"] or "").strip()
        if r["id"] in EXCLUDE_IDS or RE_NAMED_SQUAD.match(ad):
            continue
        by_kid[r["birincil_kulup_id"]].append(dict(r))

    actions = []
    for kid, grp in sorted(by_kid.items()):
        if len(grp) < 2:
            continue
        k_ad = kulup_names.get(kid, "")
        grp.sort(key=lambda x: (x["sporcu_adi"] == k_ad, ys_cnt[x["id"]], -x["id"]), reverse=True)
        dst = grp[0]
        for src in grp[1:]:
            if args.apply:
                merge_athlete(conn, src["id"], dst["id"])
            actions.append({
                "src_id": src["id"], "dst_id": dst["id"],
                "kulup_id": kid, "kulup_adi": k_ad,
                "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                "src_ys": ys_cnt[src["id"]], "dst_ys": ys_cnt[dst["id"]],
            })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_27_takim_mukerrer_uygulanan.csv" if args.apply else "faz2_adim2_2_27_takim_mukerrer_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f, fieldnames=["src_id", "dst_id", "kulup_id", "kulup_adi", "src_ad", "dst_ad", "src_ys", "dst_ys"]
        )
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Birlestirme: {len(actions)} | Mevcut sporcular: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
