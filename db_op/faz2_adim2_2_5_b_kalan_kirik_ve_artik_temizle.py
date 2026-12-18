# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.5.b: Kalan Kırık Boşluklar, 14 Artık Kayıt ve Tekrarlanan Soyad Temizliği

Kapsam:
1. +/-2 yıl toleranslı ünsüz iskeleti eşleşmeleri (ör. 'Eda Beng Su U URLU' -> 'Eda Bengisu UĞURLU')
   ve kendi aralarında eşleşen kırık çiftler ('Reyhan Meli S BAŞER' <-> 'Reyhan Melis B A ŞER').
2. Kalan kırık tek-harf boşluklarını birleştirme ('Çeb İ' -> 'ÇEBİ', 'Durmu Ş' -> 'Durmuş',
   'Albayr A K' -> 'ALBAYRAK', 'B A ŞER' -> 'BAŞER').
3. 14 kesin artık ('AGABABAOGL/13', 'BUYUKSOFUOGL/15', ',mert', ', Zehra', 'KIRANL!', 9 Takım).
4. 3+ kelimeli kayıtlarda tekrarlanan son soyad ('Arda Çalışkan ÇALIŞKAN' -> 'Arda ÇALIŞKAN').

Varsayılan mod --dry-run (salt-okunur).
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

TEAM_IDS = {145579, 169976, 170010, 170036, 171340, 171342, 171343, 171344, 171345}

EXPLICIT_FIX = {
    128510: ("Mert SOYALP", None),
    151618: ("Zehra SAN", None),
    169889: ("Maya KIRANLI", None),
    169922: ("Selen Naz AĞABABAOĞLU", 2013),
    170710: ("Kumsal BÜYÜKSOFUOĞLU", 2015),
    129174: ("Ahmet Batuhan ÇEBİ", None),
    129236: ("Atacan Durmuş BALIKÇI", None),
    130652: ("Tolga ALBAYRAK", None),
    130669: ("Reyhan Melis BAŞER", None),
    130721: ("Begül ÖZALTUN", None),
    130821: ("Reyhan Melis BAŞER", None),
}


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def skel(s: str) -> str:
    return "".join(ch for ch in norm_tr(s) if ch.isalpha() and ch not in ("A", "E", "I", "O", "U", "G"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    rows = [
        dict(r) for r in conn.execute(
            "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"
        )
    ]

    clean_by_skel = defaultdict(list)
    by_norm = defaultdict(list)
    broken = []
    for r in rows:
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        dy = r["dogum_yili"]
        cins = r["cinsiyet"]
        if not nm or nm.startswith("Maskeli") or cins == "Takım":
            continue
        by_norm[norm_tr(nm)].append(r)
        if dy is None or cins not in ("ERKEK", "KADIN"):
            continue
        if (56780 <= sid <= 56810) or (60980 <= sid <= 61250):
            continue
        toks = nm.split()
        if any(len(t) == 1 and t.isalpha() for t in toks) or sum(1 for t in toks if len(t) <= 2 and t.isalpha()) >= 2:
            if len(skel(nm)) >= 6:
                broken.append(r)
        else:
            clean_by_skel[(skel(nm), cins)].append(r)

    actions = []
    handled = set()

    # 1. Takım işaretlemeler
    for sid in sorted(TEAM_IDS):
        r = next((x for x in rows if x["id"] == sid), None)
        if r and r["cinsiyet"] != "Takım":
            handled.add(sid)
            actions.append({
                "id": sid, "eski_ad": r["sporcu_adi"], "yeni_ad": r["sporcu_adi"],
                "yeni_dy": r["dogum_yili"] or "", "islem": "TAKIM_ISARETLE", "hedef_id": sid,
            })

    # 2. Açık düzeltmeler (varsa tekil adaşına birleştir, yoksa temizle)
    for sid, (new_nm, ext_dy) in sorted(EXPLICIT_FIX.items()):
        r = next((x for x in rows if x["id"] == sid), None)
        if not r:
            continue
        handled.add(sid)
        eff_dy = r["dogum_yili"] if r["dogum_yili"] is not None else ext_dy
        cands = [
            c for c in by_norm.get(norm_tr(new_nm), [])
            if c["id"] != sid and c["id"] not in handled
            and (eff_dy is None or c["dogum_yili"] is None or eff_dy == c["dogum_yili"])
            and (not r["cinsiyet"] or not c["cinsiyet"] or r["cinsiyet"] == c["cinsiyet"])
        ]
        if len(cands) == 1:
            actions.append({
                "id": sid, "eski_ad": r["sporcu_adi"], "yeni_ad": cands[0]["sporcu_adi"],
                "yeni_dy": eff_dy or "", "islem": "BIRLESTIR", "hedef_id": cands[0]["id"],
            })
        else:
            actions.append({
                "id": sid, "eski_ad": r["sporcu_adi"], "yeni_ad": new_nm,
                "yeni_dy": eff_dy or "", "islem": "TEMIZLE", "hedef_id": sid,
            })

    # 3. +/-2 yıl toleranslı ünsüz iskeleti eşleşmeleri
    for sp in broken:
        sid = sp["id"]
        if sid in handled:
            continue
        cands = [
            c for c in clean_by_skel.get((skel(sp["sporcu_adi"]), sp["cinsiyet"]), [])
            if c["id"] != sid and abs(c["dogum_yili"] - sp["dogum_yili"]) <= 2
        ]
        if len(cands) == 1:
            handled.add(sid)
            actions.append({
                "id": sid, "eski_ad": sp["sporcu_adi"], "yeni_ad": cands[0]["sporcu_adi"],
                "yeni_dy": cands[0]["dogum_yili"], "islem": "KIRIK_PM2_BIRLESTIR", "hedef_id": cands[0]["id"],
            })

    # 4. 3+ kelimeli kayıtlarda tekrarlanan soyad ('Arda Çalışkan ÇALIŞKAN' -> 'Arda ÇALIŞKAN')
    for r in rows:
        sid = r["id"]
        if sid in handled:
            continue
        nm = r["sporcu_adi"] or ""
        if not nm or nm.startswith("Maskeli") or r["cinsiyet"] == "Takım":
            continue
        toks = nm.split()
        if len(toks) >= 3 and norm_tr(toks[-1]) == norm_tr(toks[-2]):
            new_nm = " ".join(toks[:-2] + [tr_upper(toks[-1])])
            actions.append({
                "id": sid, "eski_ad": nm, "yeni_ad": new_nm,
                "yeni_dy": r["dogum_yili"] or "", "islem": "TEKRAR_SOYAD_TEMIZLE", "hedef_id": sid,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_5_b_kalan_artik_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["id", "eski_ad", "yeni_ad", "yeni_dy", "islem", "hedef_id"])
        w.writeheader()
        w.writerows(actions)

    by_type = {}
    for a in actions:
        by_type[a["islem"]] = by_type.get(a["islem"], 0) + 1
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} {by_type}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "TAKIM_ISARETLE":
                    cur.execute("UPDATE sporcular SET cinsiyet = 'Takım' WHERE id = ?", (a["id"],))
                elif a["islem"] in ("TEMIZLE", "TEKRAR_SOYAD_TEMIZLE"):
                    if a["yeni_dy"]:
                        cur.execute(
                            "UPDATE sporcular SET sporcu_adi = ?, dogum_yili = COALESCE(dogum_yili, ?) WHERE id = ?",
                            (a["yeni_ad"], int(a["yeni_dy"]), a["id"]),
                        )
                    else:
                        cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["yeni_ad"], a["id"]))
                elif a["islem"] in ("BIRLESTIR", "KIRIK_PM2_BIRLESTIR"):
                    merge_athlete(cur, a["id"], int(a["hedef_id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
