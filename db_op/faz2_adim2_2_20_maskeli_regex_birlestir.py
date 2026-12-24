# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.20: Kalan Maskeli Sporcu Kayitlarinin Gelismis Regex (+ 2.2.9 Sonrasi Yeni Kulupler) ile Eslestirilmesi

Kapsam:
- `2.2.6.a/d` sonrasinda kulubu yeni baglanan (`2.2.9`) veya `*` maskesi 1-N harfi temsil eden
  `Maskeli sporcu (...)` kayitlari taranir.
- Parantez icinde en az 5 harf (yildizsiz) ve en az 2 kelime bulunmalidir.
- `*+` -> `.*` regex'i ile:
  1. AYNI_KULUP: Aynı (kulup_id != 2486, dogum_yili, cinsiyet) icinde TEKIL eslesme + yaris cakismasiz,
  2. AYNI_IL: En az 7 harf (yildizsiz) ve soyadinda en az 2 acik harf varsa ayni (il, dogum_yili, cinsiyet)
     icinde TEKIL eslesme + yaris cakismasiz.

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
        .replace("İ", "I").replace("ı", "I")
        .replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G")
        .replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O")
        .replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def build_regex(pat: str) -> re.Pattern:
    # Ardışık yıldızları tek .* yap, tek yıldızı da .* (en az 1 karakter) yap
    collapsed = re.sub(r"\*+", "*", pat)
    parts = ["\\S*" if ch == "*" else re.escape(ch) for ch in collapsed]
    return re.compile("^" + "".join(parts) + "$")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    kulup_il = {r[0]: r[1] for r in conn.execute("SELECT id, il FROM kulupler")}
    sp_clubs = defaultdict(set)
    sp_ils = defaultdict(set)
    sp_races = defaultdict(set)

    for sid, kid, eid, mes, stil in conn.execute(
        "SELECT sporcu_id, kulup_id, event_id, mesafe, stil FROM yaris_sonuclari"
    ):
        if kid and kid != FERDI_ID:
            sp_clubs[sid].add(kid)
            if kulup_il.get(kid):
                sp_ils[sid].add(kulup_il[kid])
        if eid:
            sp_races[sid].add((eid, mes, stil))

    by_cdc = defaultdict(list)
    by_il_dc = defaultdict(list)
    masked = []

    for r in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular ORDER BY id"
    ):
        d = dict(r)
        sid = d["id"]
        nm = d["sporcu_adi"] or ""
        dy = d["dogum_yili"]
        cins = d["cinsiyet"]
        if d["birincil_kulup_id"] and d["birincil_kulup_id"] != FERDI_ID:
            sp_clubs[sid].add(d["birincil_kulup_id"])
            if kulup_il.get(d["birincil_kulup_id"]):
                sp_ils[sid].add(kulup_il[d["birincil_kulup_id"]])
        if not nm or dy is None or cins not in ("ERKEK", "KADIN"):
            continue
        if nm.startswith("Maskeli sporcu ("):
            masked.append(d)
        elif " " in nm:
            d["norm"] = norm_tr(nm)
            for k in sp_clubs[sid]:
                by_cdc[(k, dy, cins)].append(d)
            for il in sp_ils[sid]:
                by_il_dc[(il, dy, cins)].append(d)

    actions = []
    counts = {"AYNI_KULUP": 0, "AYNI_IL": 0}

    for sp in masked:
        sid = sp["id"]
        m = re.search(r"Maskeli sporcu \(([^)]+)\)", sp["sporcu_adi"])
        if not m:
            continue
        pat = norm_tr(m.group(1)).strip()
        if "*" not in pat or " " not in pat:
            continue
        alpha_cnt = sum(1 for ch in pat if ch.isalpha())
        if alpha_cnt < 5:
            continue
        rx = build_regex(pat)

        # 1. Ayni kulup
        cands = {}
        for k in sp_clubs[sid]:
            for c in by_cdc.get((k, sp["dogum_yili"], sp["cinsiyet"]), []):
                if rx.match(c["norm"]):
                    cands[c["id"]] = c
        if len(cands) == 1:
            dst = next(iter(cands.values()))
            if not (sp_races[sid] & sp_races[dst["id"]]):
                counts["AYNI_KULUP"] += 1
                if args.apply:
                    merge_athlete(conn, sid, dst["id"])
                actions.append({
                    "src_id": sid, "dst_id": dst["id"], "sebep": "AYNI_KULUP",
                    "src_ad": sp["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                    "dy": sp["dogum_yili"], "cinsiyet": sp["cinsiyet"],
                })
                continue

        # 2. Ayni il (daha siki kural: >=7 harf ve son kelimede >=2 harf)
        last_tok = pat.split()[-1]
        if alpha_cnt >= 7 and sum(1 for ch in last_tok if ch.isalpha()) >= 2:
            il_cands = {}
            for il in sp_ils[sid]:
                for c in by_il_dc.get((il, sp["dogum_yili"], sp["cinsiyet"]), []):
                    if rx.match(c["norm"]):
                        il_cands[c["id"]] = c
            if len(il_cands) == 1:
                dst = next(iter(il_cands.values()))
                if not (sp_races[sid] & sp_races[dst["id"]]):
                    counts["AYNI_IL"] += 1
                    if args.apply:
                        merge_athlete(conn, sid, dst["id"])
                    actions.append({
                        "src_id": sid, "dst_id": dst["id"], "sebep": "AYNI_IL",
                        "src_ad": sp["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                        "dy": sp["dogum_yili"], "cinsiyet": sp["cinsiyet"],
                    })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_20_maskeli_regex_uygulanan.csv" if args.apply else "faz2_adim2_2_20_maskeli_regex_dry_run.csv"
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
