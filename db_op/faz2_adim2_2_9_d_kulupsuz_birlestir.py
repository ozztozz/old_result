# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.9.d: Kulupsuz (birincil_kulup_id IS NULL, dogum_yili IS NULL) Sporculari
Tam Ad + Cinsiyet + Sehir Dogrulamasiyla Kuluplu Ana Kayitlarina Birlestirme.

Kapsam:
- birincil_kulup_id IS NULL, dogum_yili IS NULL, cinsiyet != 'Takım' olan cok-kelimeli sporcular.
- Hedef: birincil_kulup_id IS NOT NULL, cinsiyet != 'Takım', uyumlu cinsiyet ve ayni normalize ad.
- Ayni (event_id, yaris_no, mesafe, stil) cakismasi olan ciftler birlestirilmez.
- Eslesme turleri:
  1. TEKIL_AYNI_SEHIR: Tekil aday + ortak events.sehir
  2. COKLU_AYNI_SEHIR: Coklu aday icinden ortak events.sehir ile teke dusen
  3. TEKIL_SEHIR_YOK: Tekil aday (kaynak veya hedefte sehir bilgisi bos)

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def norm_name(s: str) -> str:
    if not s:
        return ""
    s = s.replace("İ", "i").replace("I", "i").replace("ı", "i").lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def cins_compatible(c1: str | None, c2: str | None) -> bool:
    if not c1 or not c2:
        return True
    u1, u2 = c1.strip().upper(), c2.strip().upper()
    if u1 == "KARMA" or u2 == "KARMA":
        return True
    return u1 == u2


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    sp_sehir = defaultdict(set)
    for sid, sehir in conn.execute(
        """
        SELECT DISTINCT ys.sporcu_id, e.sehir
        FROM yaris_sonuclari ys
        JOIN events e ON e.id = ys.event_id
        WHERE e.sehir IS NOT NULL AND e.sehir != ''
        """
    ):
        sp_sehir[sid].add(sehir.strip().lower())

    sp_races = defaultdict(set)
    for sid, eid, yno, mes, stil in conn.execute(
        "SELECT sporcu_id, event_id, yaris_no, mesafe, stil FROM yaris_sonuclari"
    ):
        sp_races[sid].add((eid, yno, mes, stil))

    targets_by_name = defaultdict(list)
    for r in conn.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet, s.birincil_kulup_id,
               k.kulup_adi, k.okul_mu
        FROM sporcular s
        JOIN kulupler k ON k.id = s.birincil_kulup_id
        WHERE s.birincil_kulup_id IS NOT NULL
          AND (s.cinsiyet IS NULL OR s.cinsiyet != 'Takım')
        """
    ):
        nm = norm_name(r["sporcu_adi"])
        if len(nm.split()) >= 2:
            targets_by_name[nm].append(dict(r))

    null_rows = conn.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet
        FROM sporcular
        WHERE birincil_kulup_id IS NULL
          AND dogum_yili IS NULL
          AND (cinsiyet IS NULL OR cinsiyet != 'Takım')
        ORDER BY id
        """
    ).fetchall()

    actions = []
    skipped_collision = 0
    for src in null_rows:
        sid = src["id"]
        nm = norm_name(src["sporcu_adi"])
        if len(nm.split()) < 2:
            continue
        cands = [
            t for t in targets_by_name.get(nm, [])
            if cins_compatible(src["cinsiyet"], t["cinsiyet"])
        ]
        if not cands:
            continue

        s_sehir = sp_sehir.get(sid, set())
        target = None
        tur = ""

        if len(cands) == 1:
            t = cands[0]
            t_sehir = sp_sehir.get(t["id"], set())
            if s_sehir and t_sehir:
                if s_sehir & t_sehir:
                    target = t
                    tur = "TEKIL_AYNI_SEHIR"
            else:
                target = t
                tur = "TEKIL_SEHIR_YOK"
        else:
            if s_sehir:
                il_cands = [t for t in cands if s_sehir & sp_sehir.get(t["id"], set())]
                if len(il_cands) == 1:
                    target = il_cands[0]
                    tur = "COKLU_AYNI_SEHIR"

        if not target:
            continue

        if sp_races.get(sid, set()) & sp_races.get(target["id"], set()):
            skipped_collision += 1
            continue

        actions.append({
            "silinen_id": sid,
            "silinen_ad": src["sporcu_adi"],
            "silinen_cinsiyet": src["cinsiyet"] or "",
            "silinen_sehir": ",".join(sorted(s_sehir)),
            "hedef_id": target["id"],
            "hedef_ad": target["sporcu_adi"],
            "hedef_dy": target["dogum_yili"] or "",
            "hedef_kulup_id": target["birincil_kulup_id"],
            "hedef_kulup": target["kulup_adi"],
            "okul_mu": target["okul_mu"],
            "tur": tur,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_9_d_kulupsuz_birlestir_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "silinen_id", "silinen_ad", "silinen_cinsiyet", "silinen_sehir",
                "hedef_id", "hedef_ad", "hedef_dy",
                "hedef_kulup_id", "hedef_kulup", "okul_mu", "tur",
            ],
        )
        w.writeheader()
        w.writerows(actions)

    by_tur = defaultdict(int)
    by_okul = defaultdict(int)
    for a in actions:
        by_tur[a["tur"]] += 1
        by_okul[a["okul_mu"]] += 1

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirme: {len(actions)} (Cakisma atlanan: {skipped_collision})")
    print(f"Turler: {dict(by_tur)}")
    print(f"Hedef okul_mu dagilimi: {dict(by_okul)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                merge_athlete(cur, a["silinen_id"], a["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
