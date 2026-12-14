"""Faz 1 - Adım 1.2.6.b.4 (Alt Uygulama 2): DSQ_KURAL (16697, 26264, 26267) temizliği.

- 16697 ('m dönüşünde'): 1 sahte sonuç + sahte sporcu ('anda dokunmadığından DQ') + kulüp silinir.
- 26264, 26267: Bağlı gerçek sporcuların birincil_kulup_id alanı NULL yapılır, kulüpler silinir.
"""
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TARGET_CLUB_IDS = [16697, 26264, 26267]


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    report_rows = []
    for cid in TARGET_CLUB_IDS:
        k = cur.execute("SELECT kulup_adi FROM kulupler WHERE id = ?", (cid,)).fetchone()
        if not k:
            continue
        ys_cnt = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id = ?", (cid,)).fetchone()[0]
        sp_cnt = cur.execute("SELECT COUNT(*) FROM sporcular WHERE birincil_kulup_id = ?", (cid,)).fetchone()[0]
        tr_cnt = cur.execute("SELECT COUNT(*) FROM sporcu_kulup_tarihce WHERE kulup_id = ?", (cid,)).fetchone()[0]
        report_rows.append((cid, k[0], ys_cnt, sp_cnt, tr_cnt, "SILINDI"))

    # 16697: sahte sonuç ve sahte sporcu (146172) temizliği
    cur.execute("DELETE FROM yaris_sonuclari WHERE kulup_id = 16697")
    del_ys = cur.rowcount
    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id IN (16697, 26264, 26267)")
    del_tr = cur.rowcount

    # 146172 ('anda dokunmadığından DQ') başka yarışı yoksa sil
    del_sp = 0
    rem_146172 = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = 146172").fetchone()[0]
    if rem_146172 == 0:
        cur.execute("DELETE FROM sporcular WHERE id = 146172")
        del_sp = cur.rowcount

    # 26264, 26267: gerçek sporcuları koru, birincil_kulup_id NULL yap
    cur.execute("UPDATE sporcular SET birincil_kulup_id = NULL WHERE birincil_kulup_id IN (16697, 26264, 26267)")
    upd_sp = cur.rowcount

    # Kulüpleri sil
    cur.execute("DELETE FROM kulupler WHERE id IN (16697, 26264, 26267)")
    del_k = cur.rowcount

    conn.commit()
    rem_k = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_6_b_4_dsq_kural_uygulanan.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "kulup_adi", "silinen_ys", "etkilenen_birincil_sp", "silinen_tr", "islem"])
        w.writerows(report_rows)

    print(f"[APPLY] Silinen kulüp: {del_k}, Silinen yaris_sonuclari: {del_ys}, Silinen sahte sporcu: {del_sp}, NULL yapılan birincil_kulup_id: {upd_sp}, Silinen tarihçe: {del_tr}")
    print(f"[APPLY] Kalan kulupler sayısı: {rem_k}")
    print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
