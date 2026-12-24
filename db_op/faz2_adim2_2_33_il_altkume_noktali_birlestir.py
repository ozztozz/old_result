# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.33: Ayni (il, dogum_yili, cinsiyet) Icinde Tekil Alt-Kume & Noktali Kisaltma Birlestirme

Kapsam (Maskeli haric, yaris cakismasiz, yalnizca TEKIL aday eslesmesi):
1. TOKEN_ALT_KUME: Ayni il + dogum_yili + cinsiyet icinde soyadlari ayni ve birinin >=2 kelimelik
   adi digerinin kelimelerinin alt kumesi olan tekil ciftler.
2. NOKTALI_KISALTMA_GENIS: Ayni il + dogum_yili + cinsiyet icinde tekil bas/orta harf kisaltmasi
   (`M.Gazi FIRAT` <-> `Mahmut Gazi FIRAT`, `Kuzey A. KÖSEOĞLU` <-> `Kuzey Arhan KÖSEOĞLU`).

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


def expand_dotted_tokens(n: str):
    return re.sub(r"\.(?=[A-Z])", ". ", n).split()


def match_dotted_tokens(ta, tb) -> bool:
    if len(ta) != len(tb) or len(ta) < 2:
        return False
    if not (any(t.endswith(".") for t in ta) or any(t.endswith(".") for t in tb)):
        return False
    if ta[-1] != tb[-1] and not (ta[-1].endswith(".") and tb[-1].startswith(ta[-1][:-1])) and not (tb[-1].endswith(".") and ta[-1].startswith(tb[-1][:-1])):
        return False
    for xa, xb in zip(ta, tb):
        if xa == xb:
            continue
        if xa.endswith(".") and len(xa) == 2 and xb.startswith(xa[0]):
            continue
        if xb.endswith(".") and len(xb) == 2 and xa.startswith(xb[0]):
            continue
        return False
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    kulup_il = {r[0]: r[1] for r in conn.execute("SELECT id, il FROM kulupler")}
    sp_races = defaultdict(set)
    ys_cnt = defaultdict(int)
    for sid, eid, mes, stil in conn.execute("SELECT sporcu_id, event_id, mesafe, stil FROM yaris_sonuclari"):
        ys_cnt[sid] += 1
        if eid:
            sp_races[sid].add((eid, mes, stil))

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

    by_il_dc = defaultdict(list)
    for r in rows:
        il = kulup_il.get(r["birincil_kulup_id"])
        if il:
            d = dict(r)
            d["norm"] = norm_tr(d["sporcu_adi"])
            d["toks"] = expand_dotted_tokens(d["norm"])
            if len(d["toks"]) >= 2:
                by_il_dc[(il, d["dogum_yili"], d["cinsiyet"])].append(d)

    actions = []
    counts = {"TOKEN_ALT_KUME": 0, "NOKTALI_KISALTMA_GENIS": 0}
    merged_away = set()

    for (il, dy, cins), grp in sorted(by_il_dc.items()):
        if len(grp) < 2:
            continue
        for a in grp:
            if a["id"] in merged_away:
                continue
            ta = a["toks"]
            sa = set(ta)
            cands = []
            for b in grp:
                if b["id"] == a["id"] or b["id"] in merged_away:
                    continue
                if a["norm"] == b["norm"]:
                    continue
                if sp_races[a["id"]] & sp_races[b["id"]]:
                    continue
                tb = b["toks"]
                sb = set(tb)
                if (sa < sb) and ta[-1] == tb[-1]:
                    cands.append((b, "TOKEN_ALT_KUME"))
                elif match_dotted_tokens(ta, tb) and len(ta) >= 3 and any(t.endswith(".") for t in ta):
                    cands.append((b, "NOKTALI_KISALTMA_GENIS"))

            if len(cands) != 1:
                continue
            dst, sebep = cands[0]
            # dst daha uzun/tam adi icermeli
            if len(dst["norm"]) <= len(a["norm"]):
                continue

            counts[sebep] += 1
            merged_away.add(a["id"])
            if args.apply:
                merge_athlete(conn, a["id"], dst["id"])
            actions.append({
                "src_id": a["id"], "dst_id": dst["id"], "sebep": sebep,
                "src_ad": a["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                "il": il, "dy": dy, "cinsiyet": cins,
            })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_33_il_altkume_uygulanan.csv" if args.apply else "faz2_adim2_2_33_il_altkume_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f, fieldnames=["src_id", "dst_id", "sebep", "src_ad", "dst_ad", "il", "dy", "cinsiyet"]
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
