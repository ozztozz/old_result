"""Faz 1 - Adım 1.2.6.b.4 (Alt Uygulama 3): Istatistik_Kulup_*.pdf kaynaklı 26229 ('61') ve 26275 ('1.064') silinmesi."""
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
TARGET_CLUB_IDS = [26229, 26275]


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    ph = ",".join("?" for _ in TARGET_CLUB_IDS)
    cur.execute(f"SELECT DISTINCT sporcu_id FROM yaris_sonuclari WHERE kulup_id IN ({ph})", TARGET_CLUB_IDS)
    cand_sp = {r[0] for r in cur.fetchall()}
    cur.execute(f"SELECT id FROM sporcular WHERE birincil_kulup_id IN ({ph})", TARGET_CLUB_IDS)
    cand_sp.update(r[0] for r in cur.fetchall())

    report_rows = []
    for cid in TARGET_CLUB_IDS:
        k = cur.execute("SELECT kulup_adi FROM kulupler WHERE id = ?", (cid,)).fetchone()
        if not k:
            continue
        ys_cnt = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id = ?", (cid,)).fetchone()[0]
        sp_cnt = cur.execute("SELECT COUNT(*) FROM sporcular WHERE birincil_kulup_id = ?", (cid,)).fetchone()[0]
        report_rows.append((cid, k[0], ys_cnt, sp_cnt, "SILINDI"))

    cur.execute(f"DELETE FROM yaris_sonuclari WHERE kulup_id IN ({ph})", TARGET_CLUB_IDS)
    del_ys = cur.rowcount
    cur.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE kulup_id IN ({ph})", TARGET_CLUB_IDS)
    cur.execute(f"UPDATE sporcular SET birincil_kulup_id = NULL WHERE birincil_kulup_id IN ({ph})", TARGET_CLUB_IDS)

    del_sp = 0
    for sp_id in sorted(cand_sp):
        if cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ?", (sp_id,)).fetchone()[0] == 0:
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sp_id,))
            cur.execute("DELETE FROM sporcular WHERE id = ?", (sp_id,))
            del_sp += cur.rowcount

    cur.execute(f"DELETE FROM kulupler WHERE id IN ({ph})", TARGET_CLUB_IDS)
    del_k = cur.rowcount

    conn.commit()
    rem_k = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_6_b_4_istatistik_uygulanan.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "kulup_adi", "silinen_ys", "birincil_sp", "islem"])
        w.writerows(report_rows)

    print(f"[APPLY] Silinen kulüp: {del_k}, Silinen yaris_sonuclari: {del_ys}, Silinen sahte sporcu: {del_sp}")
    print(f"[APPLY] Kalan kulupler sayısı: {rem_k}")
    print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
