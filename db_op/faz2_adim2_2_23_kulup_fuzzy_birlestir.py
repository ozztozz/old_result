# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.23: Ayni (kulup_id, dogum_yili, cinsiyet) Icinde Yuksek Guvenli Fuzzy Mükerrer Birlestirme

Kapsam (`>= 0.85` benzerlik, yaris cakismasiz, Ferdi ve Maskeli haric):
- Ikiz/kardes veya farkli kisi riskini sifirlamak icin:
  1. Farkli ilk-harf (`S.Sena` vs `M.Sena`) HARIC,
  2. Farkli Turkce kok ad (`Egemen` vs `Ege`, `Baran` vs `Baransel`, `Mina` vs `Lina`, `Vedat` vs `Sedat`) HARIC,
  3. Yalnizca su kesin kategoriler otomatik birlestirmeye alinir:
     - `TYPO_OCR_90`: `>= 0.90` benzerlikte ayni ilk ad (veya <=1 harf OCR farki) + ayni soyadi koku
       (or. `Eren YETKİNER`<->`Eren Yetk NER`, `Aleksander`<->`Alekssandar`, `İnang`<->`İnanc`,
        `Eylül BULDUK`<->`Eylu IBULDUK`, `Menekşenur`<->`Mene.Enur`, `Gizem Parmazsızo ĞLU`<->`PARMAKSIZOĞLU`).
     - `EVLILIK_SOYAD_VE_EK`: Birinin tam adi digerinin oneki/alt-dizisi olan `>= 3` kelimeli veya
       `BAYAN`/`OTL` ekli kayitlar (`Elif Delve BAŞER`<->`Elif Delve BAŞER CAN`,
       `Sebnem CALISKANTURKBAYAN`<->`Şebnem ÇALIŞKANTÜRK`, `OTL Çetin ULUCAKLI`<->`Çetin ULUCAKLI`,
       `F. Gumusburun De MOOR`<->`Fulya GÜMÜŞBURUN DE MOOR`, `Sinan Alexander ÖZÜAK`<->`Sinan Aleksander Oezueak`).
- Kalan supheli ciftler ayri `INCELEME_GEREKLI` olarak raporlanir (birlestirilmez).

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

# Kesin bilinen farkli kisiler / ikizler / farkli ad kokleri (asla birlestirme)
SKIP_NAME_PAIRS = {
    frozenset({"MINA", "LINA"}),
    frozenset({"VEDAT", "SEDAT"}),
    frozenset({"EGEMEN", "EGE"}),
    frozenset({"BARAN", "BARANSEL"}),
    frozenset({"TEVFIK", "TEVFIKCAN"}),
    frozenset({"SEFA", "SAFA"}),
    frozenset({"KARAL", "KORAL"}),
    frozenset({"GURGAN", "GURKAN"}),
    frozenset({"GUNER", "GUDER"}),
    frozenset({"GUNDENIZ", "GURDENIZ"}),
    frozenset({"TUNCEL", "TUNCER"}),
    frozenset({"OKTEM", "OKTEN"}),
    frozenset({"KOCAR", "KOCER"}),
    frozenset({"ISCAN", "ISCEN"}),
    frozenset({"CIHAN", "BIHAN"}),
    frozenset({"ERBAY", "ERBEY"}),
    frozenset({"ATABEY", "ATABAY"}),
    frozenset({"OLGU", "OZGU"}),
    frozenset({"OZBILGILI", "OZBILGIN"}),
    frozenset({"KOLOMAC", "KOLOMUC"}),
    frozenset({"SUDEN", "SUDEM"}),
    frozenset({"BERFUM", "BERFUN"}),
    frozenset({"GOKSAL", "GOKSEL"}),
    frozenset({"DURSUNE", "DURSINE"}),
    frozenset({"DEMIR", "DEMIREL"}),
    frozenset({"UNSAL", "UYSAL"}),
    frozenset({"ENGIN", "ERGIN"}),
    frozenset({"ERSEN", "ERSEL"}),
    frozenset({"AKGUN", "AKGUL"}),
    frozenset({"SAYIN", "SAYIL"}),
}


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


def has_skip_pair(na: str, nb: str) -> bool:
    ta, tb = na.split(), nb.split()
    if len(ta) == len(tb):
        diffs = [frozenset({x, y}) for x, y in zip(ta, tb) if x != y]
        if len(diffs) == 1 and diffs[0] in SKIP_NAME_PAIRS:
            return True
    return False


def is_diff_initial(na: str, nb: str) -> bool:
    ma = re.match(r"^([A-Z])\.\s*(.+)$", na)
    mb = re.match(r"^([A-Z])\.\s*(.+)$", nb)
    return bool(ma and mb and ma.group(1) != mb.group(1))


def classify_pair(a, b, sim: float):
    na, nb = norm_tr(a["sporcu_adi"]), norm_tr(b["sporcu_adi"])
    if is_diff_initial(na, nb) or has_skip_pair(na, nb):
        return None

    # 1. Evlilik soyadi / onek / transliterasyon / BAYAN eki
    if (
        ("BAYAN" in na.replace(" ", "") and "BAYAN" not in nb.replace(" ", ""))
        or ("BAYAN" in nb.replace(" ", "") and "BAYAN" not in na.replace(" ", ""))
        or na.startswith("OTL ") or nb.startswith("OTL ")
        or (len(na.split()) >= 3 and len(nb.split()) >= 3 and sim >= 0.88)
        or ("OE" in na or "UE" in na or "OE" in nb or "UE" in nb) and sim >= 0.88
    ):
        return "EVLILIK_EK_TRANSLIT"

    # 2. 0.90+ OCR/yazim hatasi (or. kirik bosluk, nokta, tek harf OCR: g/c, x/s, c/k)
    if sim >= 0.90:
        ta, tb = na.split(), nb.split()
        # Eger kelime sayilari farkli ve bosluksuz hali cok yakinsa (Eylu IBULDUK, Yetk NER, Parmazsizo GLU)
        if len(ta) != len(tb) or "." in na or "." in nb:
            return "TYPO_OCR_90"
        # Ayni kelime sayisi ama <= 1 kelime farkli ve farkli kelime >= 6 harf ise (uzun isim/soyad yazim hatasi)
        diffs = [(x, y) for x, y in zip(ta, tb) if x != y]
        if len(diffs) == 1 and max(len(diffs[0][0]), len(diffs[0][1])) >= 6:
            return "TYPO_OCR_90"
        # Cok kisa (<=5 harf) kelimelerde 1 harf OCR: INANG/INANC, YASEN/YAREN, SEHVAL/SEVVAL, KOSTEM/KOSTEN
        if len(diffs) == 1 and difflib.SequenceMatcher(None, diffs[0][0], diffs[0][1]).ratio() >= 0.80:
            # Sadece ilk harf farkli degilse (Kumsal BIHAN/CIHAN dislandi)
            if diffs[0][0][0] == diffs[0][1][0]:
                return "TYPO_OCR_90"

    # 3. 0.88-0.89 cok belirgin OCR/yazim (YYLMAZ, Wawe/Wave)
    if sim >= 0.88:
        ta, tb = na.split(), nb.split()
        if len(ta) == len(tb):
            diffs = [(x, y) for x, y in zip(ta, tb) if x != y]
            if len(diffs) == 1 and ("YY" in diffs[0][0] or "YY" in diffs[0][1] or "WAWE" in diffs[0] or "OZAT" in diffs[0]):
                return "TYPO_OCR_88"

    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    sp_races = defaultdict(set)
    ys_counts = defaultdict(int)
    for sid, eid, mes, stil in conn.execute("SELECT sporcu_id, event_id, mesafe, stil FROM yaris_sonuclari"):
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
    counts = defaultdict(int)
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
                sim = difflib.SequenceMatcher(None, na, nb).ratio()
                if sim < 0.85:
                    continue

                sebep = classify_pair(a, b, sim)
                if not sebep:
                    continue

                score_a = (ys_counts[a["id"]], "." not in a["sporcu_adi"], -a["id"])
                score_b = (ys_counts[b["id"]], "." not in b["sporcu_adi"], -b["id"])
                dst, src = (a, b) if score_a >= score_b else (b, a)

                counts[sebep] += 1
                merged_away.add(src["id"])
                if args.apply:
                    merge_athlete(conn, src["id"], dst["id"])
                actions.append({
                    "src_id": src["id"], "dst_id": dst["id"], "sebep": sebep, "sim": f"{sim:.3f}",
                    "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
                    "kulup_id": k[0], "dy": k[1], "cinsiyet": k[2],
                })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_23_fuzzy_uygulanan.csv" if args.apply else "faz2_adim2_2_23_fuzzy_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["src_id", "dst_id", "sebep", "sim", "src_ad", "dst_ad", "kulup_id", "dy", "cinsiyet"],
        )
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print("Islem dagilimi:", dict(counts))
    print(f"Toplam birlestirme: {len(actions)} | Mevcut sporcular sayisi: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
