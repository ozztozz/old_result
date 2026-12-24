# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.34: Genis Fuzzy & Unsuz-Iskelet Taramasinda Dogrulanmis 25 Ciftin Birlestirilmesi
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

# Elle dogrulanmis, yaris cakismasiz, ayni (kulup, dy, cinsiyet) ciftleri (id_a, id_b, aciklama)
VERIFIED_PAIRS = [
    (130626, 133948, "Dursune/Dursine AGCA (5416, 1991)"),
    (128055, 128633, "Esra KOLOMAC/KOLOMUC (25728, 1993)"),
    (131214, 133961, "Goksal/Goksel ONAL (5441, 1997)"),
    (131035, 132350, "Nc/Inci GUNTUT (6625, 1996)"),
    (130654, 134470, "Umat/Umit COSAR (12943, 1992)"),
    (135555, 138696, "Bengisu BOZDAG/BOZDOGA (1125, 2001)"),
    (151485, 151540, "Oyki KUCUKAL / Oyku KUc UKAL (6742, 2018)"),
    (15601, 139756, "Alp TOKE / Alp Toku (2682, 2004)"),
    (132937, 133906, "Atakan KARAATLI/AKRATALI (5134, 1999)"),
    (125480, 126395, "Efecan RUBENDUZ/RIBENDIZ (13061, 1990)"),
    (127822, 131011, "Erdi SEVINC / Erd Sev NC (2546, 1993)"),
    (129435, 130319, "Deyvi BARAKOS/BAROKAS (2177, 1996)"),
    (127722, 129166, "Temur DJEBIYEV / Timur DJABIEV (6535, 1994)"),
    (126791, 128296, "Esref C.TOPALLAR / Esrefcan TOPALLAR (2200, 1995)"),
    (127746, 128409, "Furkan KARABUL / M.Furkan KARABAL (4166, 1994)"),
    (17566, 23228, "Aleksiia YYLMAZ/YILMAZ (2200, 2006)"),
    (47983, 153882, "Eylul BULDUK / Eylu IBULDUK (4296, 2013)"),
    (131750, 133297, "Tugmac KAYAS / Tugma KOYAS (13395, 1998)"),
    (129385, 130937, "Basak CELIMLI / Ba Ak Cel ML (2682, 1996)"),
    (127894, 128590, "Seteney Ece KAYA / Setenay KAYA (2177, 1993)"),
    (59510, 59777, "Mahmut Tugrul ARSLAN / M ht t Tugrul ARSLAN (2274, 2016)"),
    (148616, 150917, "Eylu IOZGUR / Eyl GI OZGUR (2682, 1960)"),
    (128547, 131094, "Ecem ISLIOGLU / Ecem Islao LU (2177, 1995)"),
    (132510, 133734, "Siyar SEYHANOGULLARI/SEYHANOGLU (2177, 1996)"),
    (126645, 127342, "Birgul Salakoslu/SOLAKOGLU (13092, 1994)"),
    (134600, 138800, "Elif Yaren OZUACIKSOZ / Yaren Oezueaciksoez (2546, 1997)"),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    ys_cnt = defaultdict(int)
    for sid, in conn.execute("SELECT sporcu_id FROM yaris_sonuclari"):
        ys_cnt[sid] += 1

    actions = []
    for id_a, id_b, desc in VERIFIED_PAIRS:
        ra = conn.execute("SELECT id, sporcu_adi FROM sporcular WHERE id=?", (id_a,)).fetchone()
        rb = conn.execute("SELECT id, sporcu_adi FROM sporcular WHERE id=?", (id_b,)).fetchone()
        if not ra or not rb:
            continue
        # En cok yarisli (veya daha kucuk ID'li / temiz adli) olani dst sec
        score_a = (ys_cnt[id_a], -id_a)
        score_b = (ys_cnt[id_b], -id_b)
        dst, src = (ra, rb) if score_a >= score_b else (rb, ra)
        if args.apply:
            merge_athlete(conn, src["id"], dst["id"])
        actions.append({
            "src_id": src["id"], "dst_id": dst["id"],
            "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
            "aciklama": desc,
        })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_34_unsuz_iskelet_uygulanan.csv" if args.apply else "faz2_adim2_2_34_unsuz_iskelet_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["src_id", "dst_id", "src_ad", "dst_ad", "aciklama"])
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Birlestirme: {len(actions)} | Mevcut sporcular: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
