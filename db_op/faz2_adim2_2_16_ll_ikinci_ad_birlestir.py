# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.16: ll/II/l->I OCR Kirilmasi & Ayni Kulup/DY Ikinci Ad Farki Birlestirme

Kapsam:
1. LL_II_OCR_BIRLESTIR / DUZELT: Kelime basinda `ll`/`II` veya `l+<unsuz>` seklinde
   bozulmus `I/İ` harfleri (`llhami ERGİNCAN`, `IIhami ERGİNCAN`, `llayda KUVAN`,
   `lbrahim`, `lrem`, `lpek` vb.) duzeltilir; ayni (dogum_yili, cinsiyet) + (kulup_id veya il)
   icinde temiz adasi varsa (yaris cakismasi olmadan) birlestirilir.
2. IKINCI_AD_BIRLESTIR: Ayni (kulup_id, dogum_yili, cinsiyet) altinda ilk ve son kelimesi ayni,
   biri 2 kelimeli digeri 3 kelimeli olan ciftler yaris cakismasi yoksa birlestirilir.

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

RE_LL_START = re.compile(r"^(?:ll|II)(?=[A-Za-zÇĞİÖŞÜçğıöşü])")
RE_L_CONS = re.compile(r"^l(?=[bcçdfgğhjklmnprsştvyzBCDFGHJKLMNPQRSTVYZ])")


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


def fix_ll_word(w: str) -> str:
    if w == "IILIUBUSHKIN":
        return w
    if RE_LL_START.match(w):
        # ll/II -> I/İ + l... (ikinci harf l olarak korunur: llhami -> İlhami, llayda -> İlayda)
        rest = "l" + w[2:]
        if norm_tr(rest).startswith(("LGAZ", "LGIN")):
            return "I" + rest
        return "İ" + rest
    if RE_L_CONS.match(w):
        return "İ" + w[1:]
    return w


def fix_ll_name(ad: str) -> str:
    return " ".join(fix_ll_word(w) for w in ad.split())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    kulup_il = {r[0]: r[1] for r in conn.execute("SELECT id, il FROM kulupler")}
    sp_races = defaultdict(set)
    ys_counts = defaultdict(int)
    for sid, eid, mes, stil in conn.execute("SELECT sporcu_id, event_id, mesafe, stil FROM yaris_sonuclari"):
        ys_counts[sid] += 1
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

    by_fixed_kdc = defaultdict(list)
    by_fixed_il = defaultdict(list)
    by_kdc = defaultdict(list)
    all_by_id = {}

    for r in rows:
        d = dict(r)
        all_by_id[d["id"]] = d
        fixed = fix_ll_name(d["sporcu_adi"])
        d["fixed"] = fixed
        d["changed"] = (fixed != d["sporcu_adi"])
        n_fixed = norm_tr(fixed)
        dy, cins, kid = d["dogum_yili"], d["cinsiyet"], d["birincil_kulup_id"]
        if dy and kid and kid != FERDI_ID:
            by_kdc[(kid, dy, cins)].append(d)
            by_fixed_kdc[(n_fixed, kid, dy, cins)].append(d)
        if dy and kid and kulup_il.get(kid):
            by_fixed_il[(n_fixed, kulup_il[kid], dy, cins)].append(d)

    actions = []
    counts = {"LL_BIRLESTIR": 0, "LL_AD_DUZELT": 0, "IKINCI_AD_BIRLESTIR": 0}
    merged_away = set()

    # 1. ll/II/l -> İ ayni kulup veya ayni il birlestirme
    for key, grp in list(by_fixed_kdc.items()) + list(by_fixed_il.items()):
        live = [x for x in grp if x["id"] not in merged_away]
        if len(live) < 2:
            continue
        # En temiz (changed=False) ve en cok yarisli olani dst sec
        live.sort(key=lambda x: (x["changed"], -ys_counts[x["id"]], x["id"]))
        dst = live[0]
        for src in live[1:]:
            if src["id"] in merged_away or not (src["changed"] or dst["changed"]):
                continue
            if sp_races[src["id"]] & sp_races[dst["id"]]:
                continue
            counts["LL_BIRLESTIR"] += 1
            merged_away.add(src["id"])
            if args.apply:
                merge_athlete(conn, src["id"], dst["id"])
            actions.append({
                "src_id": src["id"], "dst_id": dst["id"], "islem": "LL_BIRLESTIR",
                "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                "detay": f"dy={dst['dogum_yili']}, cins={dst['cinsiyet']}",
            })

    # Kalan ll/II/l kirik adlari duzelt
    for sid, d in all_by_id.items():
        if sid in merged_away or not d["changed"]:
            continue
        counts["LL_AD_DUZELT"] += 1
        if args.apply:
            conn.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (d["fixed"], sid))
        actions.append({
            "src_id": sid, "dst_id": sid, "islem": "LL_AD_DUZELT",
            "src_ad": d["sporcu_adi"], "dst_ad": d["fixed"],
            "detay": "Bas harf ll/II/l -> İ duzeltmesi",
        })

    # 2. Ayni (kulup, dy, cinsiyet) ikinci ad farki
    for k, grp in by_kdc.items():
        live = [x for x in grp if x["id"] not in merged_away]
        if len(live) < 2:
            continue
        for i in range(len(live)):
            for j in range(i + 1, len(live)):
                a, b = live[i], live[j]
                if a["id"] in merged_away or b["id"] in merged_away:
                    continue
                ta = norm_tr(a["fixed"]).split()
                tb = norm_tr(b["fixed"]).split()
                if len(ta) >= 2 and len(tb) >= 2 and ta[0] == tb[0] and ta[-1] == tb[-1] and len(ta) != len(tb):
                    if sp_races[a["id"]] & sp_races[b["id"]]:
                        continue
                    # Daha cok yarisli olani dst sec, ama 3 kelimeli adi tercih et
                    src, dst = (b, a) if (ys_counts[a["id"]], a["id"] < b["id"]) >= (ys_counts[b["id"]], True) else (a, b)
                    best_name = a["fixed"] if len(ta) > len(tb) else b["fixed"]
                    counts["IKINCI_AD_BIRLESTIR"] += 1
                    merged_away.add(src["id"])
                    if args.apply:
                        merge_athlete(conn, src["id"], dst["id"])
                        if dst["sporcu_adi"] != best_name:
                            conn.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (best_name, dst["id"]))
                    actions.append({
                        "src_id": src["id"], "dst_id": dst["id"], "islem": "IKINCI_AD_BIRLESTIR",
                        "src_ad": src["sporcu_adi"], "dst_ad": best_name,
                        "detay": f"kulup={k[0]}, dy={k[1]}, cins={k[2]}",
                    })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_16_ll_ikinci_ad_uygulanan.csv" if args.apply else "faz2_adim2_2_16_ll_ikinci_ad_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["src_id", "dst_id", "islem", "src_ad", "dst_ad", "detay"])
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print("Islem dagilimi:", counts)
    print(f"Toplam islem: {len(actions)} | Mevcut sporcular sayisi: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
