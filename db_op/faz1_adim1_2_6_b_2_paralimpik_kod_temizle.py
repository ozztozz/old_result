"""Faz 1 - Adım 1.2.6.b.2: Paralimpik sınıf kodu (S2-S15, SB, SM) taşmalarının temizlenmesi.

Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez,
etkilenecek kayıtları ve birleşme hedeflerini db_op/raporlar/ altına CSV yazar.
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

PARA_RE = re.compile(r'^(?:S|SB|SM)\d{1,2}\s+', re.IGNORECASE)
FOLD = str.maketrans("İIĞÜŞÖÇığüşöç", "iigusocigusoc")


def norm(s: str) -> str:
    return re.sub(r'\s+', ' ', s.translate(FOLD).lower()).strip()


def analyze(cur):
    cur.execute("""
        SELECT k.id, k.kulup_adi, k.il,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        ORDER BY k.id
    """)
    rows = cur.fetchall()
    norm_map = {}
    for r in rows:
        norm_map.setdefault(norm(r[1]), (r[0], r[1]))

    planned = []
    new_name_first_id = {}

    for cid, old_name, il, ys_cnt, sp_cnt, tr_cnt in rows:
        if "*" in old_name or not PARA_RE.match(old_name):
            continue
        new_name = PARA_RE.sub("", old_name).strip()
        if new_name == "Ağrı İbrahim Çeçen Üniversites":
            new_name = "Ağrı İbrahim Çeçen Üniversitesi"
        if not new_name or new_name == old_name:
            continue

        n_new = norm(new_name)
        match = norm_map.get(n_new)
        if match and match[0] != cid:
            action = "BIRLESTIR_MEVCUT_ILE"
            target_id = match[0]
            target_name = match[1]
        elif n_new in new_name_first_id:
            action = "BIRLESTIR_GRUP_ICI"
            target_id, target_name = new_name_first_id[n_new]
        else:
            action = "ISIM_GUNCELLE"
            target_id = None
            target_name = new_name
            new_name_first_id[n_new] = (cid, new_name)

        planned.append((cid, old_name, target_name, action, target_id or "", il or "", ys_cnt, sp_cnt, tr_cnt))

    return planned


def main():
    parser = argparse.ArgumentParser(description="1.2.6.b.2: Paralimpik sınıf kodu temizliği.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        planned = analyze(conn.cursor())
        conn.close()
        out_csv = REPORT_DIR / "faz1_adim1_2_6_b_2_paralimpik_kod_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "mevcut_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "il", "ys_cnt", "sp_cnt", "tr_cnt"])
            w.writerows(planned)

        counts = {}
        for p in planned:
            counts[p[3]] = counts.get(p[3], 0) + 1
        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı. Toplam: {len(planned)}")
        for k, v in counts.items():
            print(f"  - {k}: {v}")
        for p in planned[:20]:
            print(f"  id={p[0]:6d} | {p[3]:20s} (hedef={p[4]}) | {p[1]!r} -> {p[2]!r}")
        print(f"[DRY-RUN] Rapor: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        planned = analyze(cur)
        applied = []
        for cid, old_name, new_name, action, target_id, il, ys_cnt, sp_cnt, tr_cnt in planned:
            if action == "ISIM_GUNCELLE":
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
                applied.append((cid, old_name, new_name, "GUNCELLENDI", "", ys_cnt, sp_cnt, tr_cnt))
            else:
                merge_club(cur, cid, int(target_id))
                applied.append((cid, old_name, new_name, "BIRLESTIRILDI", int(target_id), ys_cnt, sp_cnt, tr_cnt))
        conn.commit()
        out_csv = REPORT_DIR / "faz1_adim1_2_6_b_2_paralimpik_kod_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
            w.writerows(applied)
        remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()
        print(f"[APPLY] İşlenen kayıt sayısı: {len(applied)}")
        print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
        print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
