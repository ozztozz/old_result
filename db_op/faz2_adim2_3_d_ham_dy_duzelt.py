# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.3.d: ham_satir Ad+Soyad+Yas Kanitli dogum_yili Duzeltmesi

Kapsam:
- faz2_adim2_3_b_yas_rekor_anomali_analiz.csv icindeki YAS_DY_KAYMASI kayitlarindan
  yas <= 11, est_dy != dy, ham_satir icinde hem (dy - 2000) yas degeri hem de
  sporcunun ad+soyad tokenlari bulunan kayitlarin dogum_yili degerini est_dy yapar
  ve yaris_sonuclari.hesaplanan_yas alanini senkronize eder.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
ANALIZ_CSV = REPORT_DIR / "faz2_adim2_3_b_yas_rekor_anomali_analiz.csv"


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--csv", default=str(ANALIZ_CSV))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db, timeout=30.0)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("PRAGMA busy_timeout = 10000")

    actions = []
    with open(args.csv, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["anomali_grubu"] != "YAS_DY_KAYMASI":
                continue
            if not r["tahmini_gercek_dy"] or not r["ornek_ham_satir"]:
                continue
            sid = int(r["sporcu_id"])
            dy = int(r["dogum_yili"])
            est = int(r["tahmini_gercek_dy"])
            yas = int(r["ornek_yas"])
            if est == dy or yas > 11:
                continue
            aa = dy - 2000
            ham = r["ornek_ham_satir"]
            if not re.search(rf"\s+{aa:02d}(?:\s+|$)", ham):
                continue

            sp_toks = [t for t in norm_tr(r["sporcu_adi"]).split() if len(t) >= 2 and t != "OTL"]
            ham_u = norm_tr(ham)
            if not sp_toks or not all(t in ham_u for t in (sp_toks[0], sp_toks[-1])):
                continue

            row_db = cur.execute("SELECT id, dogum_yili FROM sporcular WHERE id = ?", (sid,)).fetchone()
            if not row_db or row_db["dogum_yili"] != dy:
                continue

            actions.append({
                "sporcu_id": sid,
                "sporcu_adi": r["sporcu_adi"],
                "eski_dy": dy,
                "yeni_dy": est,
                "ornek_yas": yas,
                "ornek_yaris_ort": r["ornek_yaris_ort"],
                "ornek_dosya": r["ornek_dosya"],
                "ornek_ham_satir": ham[:90],
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    out_csv = REPORT_DIR / f"faz2_adim2_3_d_ham_dy_{suffix}.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "sporcu_id", "sporcu_adi", "eski_dy", "yeni_dy",
                "ornek_yas", "ornek_yaris_ort", "ornek_dosya", "ornek_ham_satir",
            ],
        )
        w.writeheader()
        w.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam duzeltme: {len(actions)}")
    print(f"Rapor: {out_csv}")

    if args.apply:
        try:
            for a in actions:
                cur.execute(
                    "UPDATE sporcular SET dogum_yili = ? WHERE id = ? AND dogum_yili = ?",
                    (a["yeni_dy"], a["sporcu_id"], a["eski_dy"]),
                )
                cur.execute(
                    """
                    UPDATE yaris_sonuclari
                    SET hesaplanan_yas = CAST(substr((SELECT e.yaris_tarihi_baslangic FROM events e WHERE e.id = yaris_sonuclari.event_id), 1, 4) AS INT) - ?
                    WHERE sporcu_id = ?
                      AND event_id IN (SELECT id FROM events WHERE yaris_tarihi_baslangic IS NOT NULL)
                    """,
                    (a["yeni_dy"], a["sporcu_id"]),
                )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
