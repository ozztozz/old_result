# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.21: Ayni (kulup_id, dogum_yili, cinsiyet) Icinde Deterministik Isim Benzerligi Birlestirme

Kapsam (Ferdi=2486 haric, Maskeli haric, yaris cakismasiz):
Ikiz/kardes (Mina/Lina, Vedat/Sedat) yanlis eslesmelerini sifirlamak icin kor-fuzzy yerine
4 deterministik kural uygulanir:
1. BOSLUKSUZ_ESLESME: Bosluklar kaldirildiginda birebir ayni olanlar (`Omer ASAFKİRİS` <-> `Omer Asaf Ki Ris`).
2. UE_OE_CEVIRI: `UE->U`, `OE->O` transliterasyonu sonrasi birebir (veya >=0.94) eslesenler
   (`Yiğit KÜPLÜLÜ` <-> `Yigit KUEPLUELUE`, `Ayşegül YÖRÜK` <-> `Ayseguel YOERUEK`).
3. BAS_HARF_ONEKI: `X.Ad SOYAD` / `X. Ad SOYAD` <-> `Ad SOYAD` (or. `T.Melis GEDİK` <-> `Melis GEDİK`,
   `F.Melih ÇEÇEN` <-> `Melih ÇEÇEN`, `A. Harun KARAKİL` <-> `Harun KARAKİL`).
4. KIRIK_HARF_YAZIM: `0.92+` benzerlikte ilk harf ayni + (bosluk kirilmasi veya tek harf yazim hatasi)
   olanlar (`Sedef Sezg NER` <-> `Sedef SEZGİNER`, `Beril cic EK` <-> `Beril CİCEK`,
   `Aleksander YOVCHEV` <-> `Alekssandar YOVCHEV`), ikiz/farkli kokler haric.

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


def norm_ue_oe(s: str) -> str:
    return norm_tr(s).replace("UE", "U").replace("OE", "O")


def split_initial_prefix(s: str):
    # ('M.Sena KURES') -> ('M', 'SENA KURES'); ('Sena KURES') -> (None, 'SENA KURES')
    n = norm_tr(s)
    m = re.match(r"^([A-Z])\.\s*(.+)$", n)
    return (m.group(1), m.group(2).strip()) if m else (None, n)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    sp_races = defaultdict(set)
    ys_counts = defaultdict(int)
    for sid, eid, mes, stil in conn.execute(
        "SELECT sporcu_id, event_id, mesafe, stil FROM yaris_sonuclari"
    ):
        ys_counts[sid] += 1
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
    counts = {"BOSLUKSUZ_ESLESME": 0, "UE_OE_CEVIRI": 0, "BAS_HARF_ONEKI": 0, "KIRIK_HARF_YAZIM": 0}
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

                sebep = None
                if na.replace(" ", "") == nb.replace(" ", ""):
                    sebep = "BOSLUKSUZ_ESLESME"
                elif norm_ue_oe(a["sporcu_adi"]) == norm_ue_oe(b["sporcu_adi"]):
                    sebep = "UE_OE_CEVIRI"
                elif (
                    split_initial_prefix(a["sporcu_adi"])[1] == split_initial_prefix(b["sporcu_adi"])[1]
                    and (
                        split_initial_prefix(a["sporcu_adi"])[0] is None
                        or split_initial_prefix(b["sporcu_adi"])[0] is None
                        or split_initial_prefix(a["sporcu_adi"])[0] == split_initial_prefix(b["sporcu_adi"])[0]
                    )
                ):
                    sebep = "BAS_HARF_ONEKI"
                else:
                    # Kirik bosluk / tek harf yazim hatasi: ilk harf ayni ve (bosluklu parca veya >=0.925 benzerlik)
                    sim = difflib.SequenceMatcher(None, na, nb).ratio()
                    if sim >= 0.925 and na[0] == nb[0]:
                        sebep = "KIRIK_HARF_YAZIM"
                    elif sim >= 0.89 and na[0] == nb[0] and (
                        any(len(w) <= 2 for w in na.split()) or any(len(w) <= 2 for w in nb.split())
                    ):
                        # Orn. 'Sedef Sezg NER' vs 'Sedef SEZGİNER'
                        sebep = "KIRIK_HARF_YAZIM"

                if not sebep:
                    continue

                # Daha cok yarisli (veya daha uzun/temiz isimli) kaydi dst sec
                score_a = (ys_counts[a["id"]], "." not in a["sporcu_adi"], -a["id"])
                score_b = (ys_counts[b["id"]], "." not in b["sporcu_adi"], -b["id"])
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
    rep_name = "faz2_adim2_2_21_kulup_benzerlik_uygulanan.csv" if args.apply else "faz2_adim2_2_21_kulup_benzerlik_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["src_id", "dst_id", "sebep", "src_ad", "dst_ad", "kulup_id", "dy", "cinsiyet"],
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
