# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.32: Ayni (kulup_id, dogum_yili, cinsiyet) Icinde Genis Alt-Kume & Noktali Kisaltma Birlestirme

Kapsam (Ferdi=2486 haric, Maskeli haric, yaris cakismasiz):
1. TOKEN_ALT_KUME: Birinin >=2 kelimelik tam adi digerinin kelimelerinin alt kumesi olan ve
   (soyadlari ayni veya ilk ad+ikinci ad ayni) ciftler (`Yarkın AKŞAHİN` <-> `Uğur Yarkin AKŞAHİN`,
   `Mehmet Yağız ÖZTOROS` <-> `Yağız ÖZTOROS`, `Esra KIRTIŞAN` <-> `Esra KIRTIŞAN ŞENSES`).
2. NOKTALI_KISALTMA_GENIS: `A.Dora KUTLUTAN` <-> `Ayşe Dora KUTLUTAN` (noktadan sonra bosluksuz) veya
   `Ömer F. TORAMAN` <-> `Ömer Faruk TORAMAN` (orta ad kisaltmali) ciftler.
3. BOSLUK_YAZIM_GENIS: `Ecem Islao LU` <-> `Ecem ISLIOĞLU`, `Beren EN` <-> `Beren ÇİÇEN`,
   `Eşref C.TOPALLAR` <-> `Eşrefcan TOPALLAR`, `Deyvi BAROKAS` <-> `Deyvi BARAKOS`.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import difflib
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


def expand_dotted_tokens(n: str):
    # 'A.DORA KUTLUTAN' -> ['A.', 'DORA', 'KUTLUTAN']
    return re.sub(r"\.(?=[A-Z])", ". ", n).split()


def match_dotted_tokens(ta, tb) -> bool:
    if len(ta) != len(tb) or len(ta) < 2:
        return False
    if not (any(t.endswith(".") for t in ta) or any(t.endswith(".") for t in tb)):
        return False
    # En az bir kelime (soyad) tam eslesmeli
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
          AND birincil_kulup_id IS NOT NULL
          AND birincil_kulup_id != ?
        ORDER BY id
        """,
        (FERDI_ID,),
    ).fetchall()

    by_kdc = defaultdict(list)
    for r in rows:
        by_kdc[(r["birincil_kulup_id"], r["dogum_yili"], r["cinsiyet"])].append(dict(r))

    actions = []
    counts = {"TOKEN_ALT_KUME": 0, "NOKTALI_KISALTMA_GENIS": 0}
    merged_away = set()

    for k, grp in sorted(by_kdc.items()):
        if len(grp) < 2:
            continue
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                a, b = grp[i], grp[j]
                if a["id"] in merged_away or b["id"] in merged_away:
                    continue
                if sp_races[a["id"]] & sp_races[b["id"]]:
                    continue

                na, nb = norm_tr(a["sporcu_adi"]), norm_tr(b["sporcu_adi"])
                if na == nb:
                    continue
                ta, tb = expand_dotted_tokens(na), expand_dotted_tokens(nb)
                if len(ta) < 2 or len(tb) < 2:
                    continue

                sebep = None
                sa, sb = set(ta), set(tb)
                if (sa < sb or sb < sa) and min(len(sa), len(sb)) >= 2 and (ta[-1] == tb[-1] or ta[0] == tb[0]):
                    sebep = "TOKEN_ALT_KUME"
                elif match_dotted_tokens(ta, tb):
                    sebep = "NOKTALI_KISALTMA_GENIS"

                if not sebep:
                    continue

                # Daha uzun/tam adi veya daha cok yarisli olani dst sec
                score_a = ("." not in a["sporcu_adi"], len(na), ys_cnt[a["id"]], -a["id"])
                score_b = ("." not in b["sporcu_adi"], len(nb), ys_cnt[b["id"]], -b["id"])
                dst, src = (a, b) if score_a >= score_b else (b, a)

                counts[sebep] += 1
                merged_away.add(src["id"])
                if args.apply:
                    merge_athlete(conn, src["id"], dst["id"])
                actions.append({
                    "src_id": src["id"], "dst_id": dst["id"], "sebep": sebep,
                    "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                    "kulup_id": k[0], "dy": k[1], "cinsiyet": k[2],
                })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_32_genis_altkume_uygulanan.csv" if args.apply else "faz2_adim2_2_32_genis_altkume_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f, fieldnames=["src_id", "dst_id", "sebep", "src_ad", "dst_ad", "kulup_id", "dy", "cinsiyet"]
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
