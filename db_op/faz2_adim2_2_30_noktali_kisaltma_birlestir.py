# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.30: Noktali Bas/Son Harf Kisaltmalari, Parantez ve Tireli Kulup Kaymasi Temizligi

Kapsam:
1. NOKTALI_KISALTMA_BIRLESTIR: `A. Efe ALAGÖZ` <-> `Abdurrahman Efe ALAGÖZ`,
   `Hüseyin Kemal K.` <-> `Hüseyin Kemal KARAGÜL`, `C. Jean-baptiste MARİE` <-> `Christophe JEAN-BAPTİSTE MARİE`
   gibi ayni (kulup_id, dogum_yili, cinsiyet) icinde tekil tam-ad eslesmesi olan 34 cift (yaris cakismasiz).
2. OZEL_TEMIZLIK:
   - 132447 'Ege ÜNİ.-İZMİR' -> 130903 'Göksun Nimet DEMİRDAĞ'
   - 130406 'Hilal (ozan) ÖZDEMİR' -> 'Hilal Ozan ÖZDEMİR' (parantez temizligi).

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

RE_INIT_END = re.compile(r"^(.+?)\s+([A-Z])\.$")
RE_INIT_START = re.compile(r"^([A-Z])\.\s+(.+)$")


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

    sp_races = defaultdict(set)
    for sid, eid, mes, stil in conn.execute("SELECT sporcu_id, event_id, mesafe, stil FROM yaris_sonuclari"):
        if eid:
            sp_races[sid].add((eid, mes, stil))

    rows = conn.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id
        FROM sporcular
        WHERE COALESCE(cinsiyet, '') IN ('ERKEK', 'KADIN')
          AND sporcu_adi NOT LIKE 'Maskeli%'
        ORDER BY id
        """
    ).fetchall()

    by_kdc = defaultdict(list)
    for r in rows:
        if r["dogum_yili"] and r["birincil_kulup_id"] and r["birincil_kulup_id"] != 2486 and "." not in r["sporcu_adi"]:
            by_kdc[(r["birincil_kulup_id"], r["dogum_yili"], r["cinsiyet"])].append(dict(r))

    actions = []
    counts = {"NOKTALI_BIRLESTIR": 0, "KULUP_KAYMA_BIRLESTIR": 0, "PARANTEZ_DUZELT": 0}

    for r in rows:
        sid = r["id"]
        ad = r["sporcu_adi"]
        dy = r["dogum_yili"]
        cins = r["cinsiyet"]
        kid = r["birincil_kulup_id"]
        if "." not in ad or not (dy and kid and kid != 2486):
            continue

        n = norm_tr(ad)
        m_end = RE_INIT_END.match(n)
        m_st = RE_INIT_START.match(n)
        if not (m_end or m_st):
            continue

        cands = []
        for c in by_kdc.get((kid, dy, cins), []):
            if sp_races[sid] & sp_races[c["id"]]:
                continue
            cn = norm_tr(c["sporcu_adi"])
            ct = cn.split()
            if len(ct) < 2:
                continue
            if m_end and cn.startswith(m_end.group(1) + " ") and ct[-1].startswith(m_end.group(2)):
                cands.append(c)
            elif m_st and cn.endswith(" " + m_st.group(2)) and ct[0].startswith(m_st.group(1)):
                cands.append(c)

        if len(cands) == 1:
            dst = cands[0]
            counts["NOKTALI_BIRLESTIR"] += 1
            if args.apply:
                merge_athlete(conn, sid, dst["id"])
            actions.append({
                "src_id": sid, "dst_id": dst["id"], "islem": "NOKTALI_BIRLESTIR",
                "src_ad": ad, "dst_ad": dst["sporcu_adi"], "dy": dy,
            })

    # 132447 -> 130903
    r_ege = conn.execute("SELECT sporcu_adi FROM sporcular WHERE id=132447").fetchone()
    r_gok = conn.execute("SELECT sporcu_adi, dogum_yili FROM sporcular WHERE id=130903").fetchone()
    if r_ege and r_gok:
        counts["KULUP_KAYMA_BIRLESTIR"] += 1
        if args.apply:
            merge_athlete(conn, 132447, 130903)
        actions.append({
            "src_id": 132447, "dst_id": 130903, "islem": "KULUP_KAYMA_BIRLESTIR",
            "src_ad": r_ege["sporcu_adi"], "dst_ad": r_gok["sporcu_adi"], "dy": r_gok["dogum_yili"],
        })

    # 130406 Hilal (ozan) OZDEMIR -> Hilal Ozan OZDEMIR
    r_hil = conn.execute("SELECT sporcu_adi, dogum_yili FROM sporcular WHERE id=130406").fetchone()
    if r_hil and "(" in r_hil["sporcu_adi"]:
        counts["PARANTEZ_DUZELT"] += 1
        if args.apply:
            conn.execute("UPDATE sporcular SET sporcu_adi='Hilal Ozan ÖZDEMİR' WHERE id=130406")
        actions.append({
            "src_id": 130406, "dst_id": 130406, "islem": "PARANTEZ_DUZELT",
            "src_ad": r_hil["sporcu_adi"], "dst_ad": "Hilal Ozan ÖZDEMİR", "dy": r_hil["dogum_yili"],
        })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_30_noktali_uygulanan.csv" if args.apply else "faz2_adim2_2_30_noktali_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["src_id", "dst_id", "islem", "src_ad", "dst_ad", "dy"])
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Dagilim: {counts} | Mevcut sporcular: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
