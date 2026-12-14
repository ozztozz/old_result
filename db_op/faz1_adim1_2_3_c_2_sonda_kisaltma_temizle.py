"""Faz 1 - Adım 1.2.3.c.2 (Alt Grup 2: 2_SONDA_IL_KISALTMA): Sonda il kısaltması olan 12 temiz kayıt.

14194, 14208, 14215, 14217, 14229, 14263, 14268 (1.2.6.b kapsamında) hariç tutulur.
Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez, CSV üretir.
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TARGET_IDS = [13721, 13771, 13865, 14212, 14251, 14259, 14262, 14273, 14372, 14377, 14627, 14630]
FOLD = str.maketrans("İIĞÜŞÖÇığüşöç", "iigusocigusoc")


def norm(s: str) -> str:
    return re.sub(r'\s+', ' ', s.translate(FOLD).lower()).strip()


def strip_ist_suffix(name: str) -> str:
    s = re.sub(r'[\s\-\.]+İst\.?\s*$', '', name, flags=re.IGNORECASE)
    # Eğer 'S.' kısaltmasının noktası düştüyse geri koy (Kınalıada Su S -> Kınalıada Su S.)
    if name.endswith("S.-İst.") or name.endswith("S.İst"):
        if s.endswith(" S"):
            s = s + "."
    return s.strip()


def plan(cur):
    cur.execute("SELECT id, kulup_adi FROM kulupler ORDER BY id")
    all_rows = cur.fetchall()
    norm_map = {}
    for cid, cname in all_rows:
        norm_map.setdefault(norm(cname), (cid, cname))

    actions = []
    for cid in TARGET_IDS:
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
        new_name = strip_ist_suffix(old_name)
        match = norm_map.get(norm(new_name))
        if match and match[0] != cid:
            actions.append((cid, old_name, match[1], "BIRLESTIRILDI", match[0], ys_cnt, sp_cnt, tr_cnt))
        else:
            actions.append((cid, old_name, new_name, "GUNCELLENDI", None, ys_cnt, sp_cnt, tr_cnt))
    return actions


def main():
    parser = argparse.ArgumentParser(description="1.2.3.c.2 Alt Grup 2 (2_SONDA_IL_KISALTMA) temizliği.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        actions = plan(conn.cursor())
        conn.close()
        out_csv = REPORT_DIR / "faz1_adim1_2_3_c_2_sonda_kisaltma_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "mevcut_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "ys_cnt", "sp_cnt", "tr_cnt"])
            for a in actions:
                op = "BIRLESTIR_MEVCUT_ILE" if a[3] == "BIRLESTIRILDI" else "ISIM_GUNCELLE"
                w.writerow([a[0], a[1], a[2], op, a[4] or "", a[5], a[6], a[7]])
        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı. Toplam: {len(actions)}")
        for a in actions:
            print(f"  id={a[0]:6d} | {a[3]:13s} (hedef={a[4]}) | {a[1]!r} -> {a[2]!r} (ys={a[5]})")
        print(f"[DRY-RUN] Rapor: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        actions = plan(cur)
        for cid, old_name, new_name, op, target_id, ys_cnt, sp_cnt, tr_cnt in actions:
            if op == "BIRLESTIRILDI" and target_id is not None:
                merge_club(cur, cid, target_id)
            else:
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
        conn.commit()
        out_csv = REPORT_DIR / "faz1_adim1_2_3_c_2_sonda_kisaltma_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
            w.writerows(actions)
        remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()
        print(f"[APPLY] İşlenen kayıt sayısı: {len(actions)}")
        print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
        print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
