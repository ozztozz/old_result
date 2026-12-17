# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.1 & 2.2.1 (Analiz): sporcular Tablosu Genel Durum ve Referanssız/Çöp Kayıt Taraması (Salt-Okunur)
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_PATH = BASE_DIR / "raporlar" / "faz2_adim2_1_sifir_yaris_cop_analiz.csv"


def main():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    dangling_ys = conn.execute(
        "SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id IS NOT NULL AND sporcu_id NOT IN (SELECT id FROM sporcular)"
    ).fetchone()[0]
    dangling_tr = conn.execute(
        "SELECT COUNT(*) FROM sporcu_kulup_tarihce WHERE sporcu_id IS NOT NULL AND sporcu_id NOT IN (SELECT id FROM sporcular)"
    ).fetchone()[0]

    # 0 yarışlı sporcular
    zero_race = conn.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet, s.birincil_kulup_id,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.sporcu_id = s.id) AS tr_cnt
        FROM sporcular s
        WHERE NOT EXISTS (SELECT 1 FROM yaris_sonuclari ys WHERE ys.sporcu_id = s.id)
        ORDER BY s.id
        """
    ).fetchall()

    # Boş veya sayısal/çöp sporcu_adi
    garbage_names = conn.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet, s.birincil_kulup_id,
               (SELECT COUNT(*) FROM yaris_sonuclari ys WHERE ys.sporcu_id = s.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.sporcu_id = s.id) AS tr_cnt
        FROM sporcular s
        WHERE TRIM(COALESCE(s.sporcu_adi, '')) = ''
           OR s.sporcu_adi GLOB '[0-9]*'
           OR s.sporcu_adi LIKE 'disk.%'
           OR s.sporcu_adi LIKE 'td.%'
           OR s.sporcu_adi LIKE 'D.%'
        ORDER BY s.id
        """
    ).fetchall()

    # Cinsiyet ve dogum_yili özeti
    null_dy = conn.execute("SELECT COUNT(*) FROM sporcular WHERE dogum_yili IS NULL").fetchone()[0]
    empty_ydy = conn.execute("SELECT COUNT(*) FROM sporcular WHERE yas_dogum_yili = ''").fetchone()[0]
    cinsiyet_dist = conn.execute("SELECT COALESCE(cinsiyet, 'NULL') AS c, COUNT(*) AS cnt FROM sporcular GROUP BY c ORDER BY cnt DESC").fetchall()
    null_bk = conn.execute("SELECT COUNT(*) FROM sporcular WHERE birincil_kulup_id IS NULL").fetchone()[0]

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    rows_out = []
    for r in zero_race:
        rows_out.append({
            "kategori": "SIFIR_YARIS",
            "id": r["id"],
            "sporcu_adi": r["sporcu_adi"],
            "dogum_yili": r["dogum_yili"] or "",
            "cinsiyet": r["cinsiyet"] or "",
            "ys_cnt": 0,
            "tr_cnt": r["tr_cnt"],
        })
    for r in garbage_names:
        rows_out.append({
            "kategori": "SUPHELI_AD",
            "id": r["id"],
            "sporcu_adi": r["sporcu_adi"],
            "dogum_yili": r["dogum_yili"] or "",
            "cinsiyet": r["cinsiyet"] or "",
            "ys_cnt": r["ys_cnt"],
            "tr_cnt": r["tr_cnt"],
        })

    with open(REPORT_PATH, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["kategori", "id", "sporcu_adi", "dogum_yili", "cinsiyet", "ys_cnt", "tr_cnt"])
        w.writeheader()
        w.writerows(rows_out)

    print(f"Toplam sporcular: {total_sp}")
    print(f"Dangling yaris_sonuclari.sporcu_id: {dangling_ys}")
    print(f"Dangling sporcu_kulup_tarihce.sporcu_id: {dangling_tr}")
    print(f"0 yarisli sporcu: {len(zero_race)} (tarihcesi olan: {sum(1 for r in zero_race if r['tr_cnt'] > 0)})")
    print(f"Supheli ad (bos/rakam/disk./td./D.): {len(garbage_names)}")
    for r in garbage_names[:25]:
        print(f"  {r['id']} | ys={r['ys_cnt']} | tr={r['tr_cnt']} | dy={r['dogum_yili']} | c={r['cinsiyet']} | {repr(r['sporcu_adi'])}")
    print(f"dogum_yili NULL: {null_dy}, yas_dogum_yili '': {empty_ydy}, birincil_kulup_id NULL: {null_bk}")
    print("Cinsiyet dagilimi:", [(r['c'], r['cnt']) for r in cinsiyet_dist])
    print(f"Rapor: {REPORT_PATH}")
    conn.close()


if __name__ == "__main__":
    main()
