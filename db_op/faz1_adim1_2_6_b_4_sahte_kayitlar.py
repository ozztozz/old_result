"""Faz 1 - Adım 1.2.6.b.4 (Dry-Run Analiz): Kulüp adı olmayan sahte / sütun kaymalı kayıtlar.

Kategoriler:
  - MTS_BARAJ: '13 Bayanlar: ...' vb. baraj metinleri
  - DSQ_KURAL: 'm dönüşünde', 'sw4.4...', 'SW6.2...' vb.
  - PUAN_SAYI_SURE: '1.00'..'8.00', '1:45.20', '2026', '61', '1.064' vb.
  - EMAIL_URL: '@', 'http', 'www.'
  - PROTOKOL_UNVAN: 'TYF MHK BAŞKANI' vb.

Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez, CSV üretir.
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def classify(name: str):
    if "*" in name:
        return None
    if re.search(r'(?i)(Bayanlar\s*:|Erkekler\s*:|\bMTS\b)', name):
        return "MTS_BARAJ"
    if re.search(r'(?i)(\bS\.?W\.?\s*\d|dönüşünde|dokunmadığından|diskalifiye|sinyalden)', name):
        return "DSQ_KURAL"
    if re.search(r'(@|https?://|www\.)', name, re.IGNORECASE):
        return "EMAIL_URL"
    if re.match(r'^[\d\s\.,:/\-]+$', name):
        return "PUAN_SAYI_SURE"
    if re.search(r'(?i)(MHK BAŞKANI|BAŞKANI$|HAKEM|GÖZLEMCİ)', name):
        return "PROTOKOL_UNVAN"
    return None


def main():
    parser = argparse.ArgumentParser(description="1.2.6.b.4: Sahte/sütun kaymalı kulüp analizi.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        cur.execute("""
            SELECT k.id, k.kulup_adi, k.il,
                   (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
                   (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
                   (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
            FROM kulupler k
            ORDER BY k.id
        """)
        rows = []
        for cid, name, il, ys_cnt, sp_cnt, tr_cnt in cur.fetchall():
            kat = classify(name)
            if not kat:
                continue
            sp = cur.execute("""
                SELECT s.id, s.sporcu_adi, s.cinsiyet, y.dosya_adi, y.ham_satir
                FROM yaris_sonuclari y
                JOIN sporcular s ON s.id = y.sporcu_id
                WHERE y.kulup_id = ?
                LIMIT 1
            """, (cid,)).fetchone()
            if not sp:
                sp = cur.execute("SELECT id, sporcu_adi, cinsiyet, '', '' FROM sporcular WHERE birincil_kulup_id = ? LIMIT 1", (cid,)).fetchone()
            rows.append((
                cid, kat, name, il or "", ys_cnt, sp_cnt, tr_cnt,
                sp[0] if sp else "", sp[1] if sp else "", sp[2] if sp else "",
                sp[3] if sp else "", sp[4] if sp else "",
            ))
        conn.close()

        out_csv = REPORT_DIR / "faz1_adim1_2_6_b_4_sahte_kayitlar_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow([
                "id", "kategori", "kulup_adi", "il", "ys_cnt", "sp_cnt", "tr_cnt",
                "ornek_sporcu_id", "ornek_sporcu_adi", "ornek_cinsiyet", "dosya_adi", "ornek_ham_satir",
            ])
            w.writerows(rows)

        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı. Toplam: {len(rows)}")
        for r in rows:
            print(f"  id={r[0]:5d} | {r[1]:14s} | ys={r[4]:2d} sp={r[5]:2d} | {r[2]!r} | sp={r[8]!r}")
        print(f"[DRY-RUN] Rapor: {out_csv}")
    else:
        print("[ERROR] Önce dry-run incelemesi bekleniyor.")


if __name__ == "__main__":
    main()
