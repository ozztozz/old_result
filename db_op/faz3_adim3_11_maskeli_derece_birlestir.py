# -*- coding: utf-8 -*-
"""
Faz 3 - Adim 3.11: Kalan Maskeli Sporcularin Derece-Bazli Tekil Birlestirilmesi

Kapsam:
- sporcular.sporcu_adi icinde '*' bulunan (maskeli) sporcularin yaris_sonuclari
  kayitlarini (event_id, mesafe, stil, ROUND(derece_saniye, 2), cinsiyet) anahtari
  uzerinden ayni yaristaki maskesiz (gercek) sporcularla karsilastirir.
- Dogum yili uyumu (esit veya biri NULL) + maskeli ad regex eslesmesi
  (her kelime bas harfi/gorunur harfleri uyumlu) ile 1-e-1 tekil eslesenleri
  merge_athlete ile gercek sporcusuna birlestirir.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TR_MAP = str.maketrans("çğıöşüÇĞİÖŞÜıİ", "cgiosucgiosuii")


def norm_words_keep_star(name: str):
    s = (name or "").strip()
    m = re.match(r"^Maskeli\s+sporcu\s*\((.+)\)$", s, re.IGNORECASE)
    if m:
        s = m.group(1)
    t = s.translate(TR_MAP).lower()
    t = re.sub(r"[^a-z0-9*\s]", " ", t)
    return [w for w in t.split() if w]


def masked_matches_real(masked_name: str, real_name: str) -> bool:
    mw = norm_words_keep_star(masked_name)
    rw = norm_words_keep_star(real_name)
    if not mw or len(mw) != len(rw):
        return False
    for m_tok, r_tok in zip(mw, rw):
        if "*" in m_tok:
            pat = "^" + re.escape(m_tok).replace(r"\*", ".*") + "$"
            if not re.match(pat, r_tok):
                return False
        else:
            if m_tok != r_tok:
                return False
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    masked_sps = {
        r["id"]: r
        for r in conn.execute(
            "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular WHERE sporcu_adi LIKE '%*%'"
        ).fetchall()
    }
    print(f"Kalan maskeli sporcu sayisi: {len(masked_sps)}")

    # Maskeli sporcularin gecerli dereceli yarislari
    masked_races = conn.execute(
        """
        SELECT y.sporcu_id, y.event_id, y.mesafe, y.stil, ROUND(y.derece_saniye, 2) AS ds, y.cinsiyet
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        WHERE s.sporcu_adi LIKE '%*%'
          AND y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
          AND y.event_id IS NOT NULL AND y.mesafe IS NOT NULL AND y.stil IS NOT NULL
        """
    ).fetchall()

    # Sadece maskeli yarislarin gectigi (event_id, mesafe, stil) ciftlerini topla ki sorgu cok hizli olsun
    event_keys = {(r["event_id"], r["mesafe"], r["stil"]) for r in masked_races}
    real_index = defaultdict(list)  # (event_id, mesafe, stil, ds, cinsiyet) -> [(sporcu_id, sporcu_adi, dogum_yili)]

    for eid, mes, stil in event_keys:
        for r in conn.execute(
            """
            SELECT DISTINCT y.sporcu_id, s.sporcu_adi, s.dogum_yili, ROUND(y.derece_saniye, 2) AS ds, y.cinsiyet
            FROM yaris_sonuclari y
            JOIN sporcular s ON s.id = y.sporcu_id
            WHERE y.event_id = ? AND y.mesafe = ? AND y.stil = ?
              AND s.sporcu_adi NOT LIKE '%*%'
              AND y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
            """,
            (eid, mes, stil),
        ):
            real_index[(eid, mes, stil, r["ds"], r["cinsiyet"])].append(
                (r["sporcu_id"], r["sporcu_adi"], r["dogum_yili"])
            )

    # Her maskeli sporcu icin aday gercek sporculari topla
    cand_map = defaultdict(set)  # masked_id -> set of (real_id, real_name)
    for mr in masked_races:
        mid = mr["sporcu_id"]
        msp = masked_sps[mid]
        m_dy = msp["dogum_yili"]
        key = (mr["event_id"], mr["mesafe"], mr["stil"], mr["ds"], mr["cinsiyet"])
        for rid, rname, r_dy in real_index.get(key, []):
            if m_dy is not None and r_dy is not None and m_dy != r_dy:
                continue
            if masked_matches_real(msp["sporcu_adi"], rname):
                cand_map[mid].add((rid, rname))

    merges = []
    skipped_multi = 0
    for mid, cands in sorted(cand_map.items()):
        if len(cands) == 1:
            rid, rname = next(iter(cands))
            msp = masked_sps[mid]
            merges.append((mid, msp["sporcu_adi"], msp["dogum_yili"], msp["cinsiyet"], rid, rname))
        elif len(cands) > 1:
            skipped_multi += 1

    with open(REPORT_DIR / "faz3_11_maskeli_derece_birlestir.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["maskeli_id", "maskeli_ad", "dogum_yili", "cinsiyet", "gercek_id", "gercek_ad"])
        for row in merges:
            w.writerow(row)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"1-e-1 tekil eslesen maskeli sporcu: {len(merges)}")
    print(f"Coklu aday nedeniyle atlanan: {skipped_multi}")

    if args.apply:
        cur = conn.cursor()
        try:
            cur.execute("BEGIN")
            for mid, _, _, _, rid, _ in merges:
                merge_athlete(cur, mid, rid)
            conn.commit()
            print("Maskeli birlestirmeler uygulandi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
