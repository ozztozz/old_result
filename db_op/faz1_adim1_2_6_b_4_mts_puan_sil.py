"""Faz 1 - Adım 1.2.6.b.4 (Alt Uygulama 1): MTS_BARAJ (3) ve 1.00-8.00 (8) sahte kayıtların silinmesi.

Güvenlik: Önce bağlı yaris_sonuclari ve sporcu_kulup_tarihce silinir;
sporcular.birincil_kulup_id temizlenir ve yalnızca başka hiçbir yarışı kalmayan
sahte sporcular ('MTS', '1.00'..'8.00') silinir.
"""
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TARGET_CLUB_IDS = [11781, 11787, 11788, 26109, 26110, 26111, 26112, 26113, 26114, 26115, 26176]


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    ph = ",".join("?" for _ in TARGET_CLUB_IDS)
    cur.execute(f"SELECT id, kulup_adi FROM kulupler WHERE id IN ({ph}) ORDER BY id", TARGET_CLUB_IDS)
    clubs = cur.fetchall()

    # Etkilenecek sporcu adayları
    cur.execute(f"SELECT DISTINCT sporcu_id FROM yaris_sonuclari WHERE kulup_id IN ({ph})", TARGET_CLUB_IDS)
    cand_sp_ids = {r[0] for r in cur.fetchall()}
    cur.execute(f"SELECT id FROM sporcular WHERE birincil_kulup_id IN ({ph})", TARGET_CLUB_IDS)
    cand_sp_ids.update(r[0] for r in cur.fetchall())

    report_rows = []
    for cid, cname in clubs:
        ys_cnt = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id = ?", (cid,)).fetchone()[0]
        tr_cnt = cur.execute("SELECT COUNT(*) FROM sporcu_kulup_tarihce WHERE kulup_id = ?", (cid,)).fetchone()[0]
        sp_cnt = cur.execute("SELECT COUNT(*) FROM sporcular WHERE birincil_kulup_id = ?", (cid,)).fetchone()[0]
        report_rows.append((cid, cname, ys_cnt, sp_cnt, tr_cnt, "SILINDI"))

    # 1. Bağlı yaris_sonuclari sil
    cur.execute(f"DELETE FROM yaris_sonuclari WHERE kulup_id IN ({ph})", TARGET_CLUB_IDS)
    del_ys = cur.rowcount

    # 2. Bağlı sporcu_kulup_tarihce sil
    cur.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE kulup_id IN ({ph})", TARGET_CLUB_IDS)
    del_tr = cur.rowcount

    # 3. birincil_kulup_id temizle
    cur.execute(f"UPDATE sporcular SET birincil_kulup_id = NULL WHERE birincil_kulup_id IN ({ph})", TARGET_CLUB_IDS)

    # 4. Hiç yarışı kalmayan sahte sporcuları sil
    del_sp = 0
    for sp_id in sorted(cand_sp_ids):
        rem_ys = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ?", (sp_id,)).fetchone()[0]
        if rem_ys == 0:
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sp_id,))
            cur.execute("DELETE FROM sporcular WHERE id = ?", (sp_id,))
            del_sp += cur.rowcount

    # 5. Sahte kulüpleri sil
    cur.execute(f"DELETE FROM kulupler WHERE id IN ({ph})", TARGET_CLUB_IDS)
    del_k = cur.rowcount

    conn.commit()
    rem_k = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_6_b_4_mts_puan_uygulanan.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "kulup_adi", "silinen_ys", "birincil_sp", "silinen_tr", "islem"])
        w.writerows(report_rows)

    print(f"[APPLY] Silinen kulüp: {del_k}, Silinen yaris_sonuclari: {del_ys}, Silinen tarihçe: {del_tr}, Silinen sahte sporcu: {del_sp}")
    print(f"[APPLY] Kalan kulupler sayısı: {rem_k}")
    print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
