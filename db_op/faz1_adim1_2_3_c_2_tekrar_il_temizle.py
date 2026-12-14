"""Faz 1 - Adım 1.2.3.c.2 (Alt Grup 1: 1_TEKRAR_IL): Hem başta hem sonda il adı olan 7 kayıt.

Onaylı 7 kayıt: 14146, 15621, 15622, 15630, 15631, 15642, 15645.
818, 14413, 16017 kayıtlarına dokunulmaz.
"""
import argparse
import csv
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

APPROVED_UPDATES = {
    14146: "Hatay Gençlik Spor Kulübü",
    15621: "Ted Ankara Koleji Vakfı Özel Ortaokulu",
    15622: "Ted Trabzon Özel Ortaokulu",
    15630: "Odtü Geliştirme Vakfı Özel Niğde Ortaokulu",
    15631: "TED Adana Özel Ortaokulu",
    15642: "Özel İzmir Bilfen Ortaokulu",
    15645: "Kırıkkale Final Ortaokulu",
}


def plan(cur):
    actions = []
    for cid, new_name in APPROVED_UPDATES.items():
        row = cur.execute("""
            SELECT k.kulup_adi,
                   (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id),
                   (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id),
                   (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id)
            FROM kulupler k WHERE k.id = ?
        """, (cid,)).fetchone()
        if not row:
            continue
        old_name, ys_cnt, sp_cnt, tr_cnt = row
        existing = cur.execute("SELECT id FROM kulupler WHERE kulup_adi = ? AND id != ?", (new_name, cid)).fetchone()
        if existing:
            actions.append((cid, old_name, new_name, "BIRLESTIRILDI", existing[0], ys_cnt, sp_cnt, tr_cnt))
        else:
            actions.append((cid, old_name, new_name, "GUNCELLENDI", None, ys_cnt, sp_cnt, tr_cnt))
    return actions


def main():
    parser = argparse.ArgumentParser(description="1.2.3.c.2 Alt Grup 1 (1_TEKRAR_IL) temizliği.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        actions = plan(conn.cursor())
        conn.close()
        for a in actions:
            print(f"[DRY-RUN] id={a[0]} | {a[3]} (hedef={a[4]}) | {a[1]!r} -> {a[2]!r}")
        return

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    actions = plan(cur)
    for cid, old_name, new_name, op, target_id, ys_cnt, sp_cnt, tr_cnt in actions:
        if op == "BIRLESTIRILDI" and target_id is not None:
            merge_club(cur, cid, target_id)
        else:
            cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
    conn.commit()

    out_csv = REPORT_DIR / "faz1_adim1_2_3_c_2_tekrar_il_uygulanan.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
        w.writerows(actions)

    remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
    conn.close()
    print(f"[APPLY] İşlenen kayıt sayısı: {len(actions)}")
    print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
    print(f"[APPLY] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
