# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.5.b: birincil_kulup_id Okul -> Gercek Kulup Terfisi

birincil_kulup_id alani okul (okul_mu=1) olan ancak yaris_sonuclari icinde
gercek kulup (okul_mu=0; Ferdi / Il Karmasi / GSIM haric) bulunan sporcularin
birincil_kulup_id degerini en guncel gercek kulube terfi ettirir.
"""
import argparse
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"


def is_excluded_club(name: str) -> bool:
    u = (name or "").upper()
    return "FERD" in u or "KARMAS" in u or "GSİM" in u or "GSIM" in u or "GSGM" in u


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db, timeout=30.0)
    cur = conn.cursor()
    cur.execute("PRAGMA busy_timeout = 10000")

    rows = cur.execute(
        """
        SELECT s.id, k2.id, k2.kulup_adi, e.yaris_tarihi_baslangic, ys.id
        FROM sporcular s
        JOIN kulupler k1 ON k1.id = s.birincil_kulup_id
        JOIN yaris_sonuclari ys ON ys.sporcu_id = s.id
        JOIN kulupler k2 ON k2.id = ys.kulup_id
        LEFT JOIN events e ON e.id = ys.event_id
        WHERE k1.okul_mu = 1 AND k2.okul_mu = 0
        ORDER BY s.id, COALESCE(e.yaris_tarihi_baslangic, '') DESC, ys.id DESC
        """
    ).fetchall()

    best_by_sp = {}
    for sid, kid, kadi, _, _ in rows:
        if sid not in best_by_sp and not is_excluded_club(kadi):
            best_by_sp[sid] = (kid, kadi)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'} | Terfi adayi: {len(best_by_sp)}")
    if args.apply and best_by_sp:
        try:
            for sid, (kid, _) in best_by_sp.items():
                cur.execute("UPDATE sporcular SET birincil_kulup_id = ? WHERE id = ?", (kid, sid))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
