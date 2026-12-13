"""Faz 1 - Adım 1.2.1 (Kapsamlı Takım/Ferdi Ön & Son Ek Dry-Run):

Baştaki (TK MA), (TK K), Tk., Tk , Fr , Fd  ön ekleri ile
sondaki (Tk), (Tk, (T), (T, (Ferdi), (Ferdi, (Fer), (Fer, (Fd), (Fd, (E), (K), (A), (B)
(kapanan parantezi eksik olanlar dahil) eklerini tespit eder.
Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez, CSV yazar.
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

PREFIX_RE = re.compile(
    r'^(?:\(\s*(?:TK\s*MA|TK\s*K|TK|FD|FR|MA)\s*\)?|(?:Tk|Fr|Fd)(?:\.|\s+))[\s\.\-:,;]*',
    re.IGNORECASE,
)

# Sonda (Tk), (Tk, (T), (T, (Ferdi), (Ferdi, (Fer), (Fer, (Fd), (Fd, (E), (K), (A), (B)
SUFFIX_TK_FER_RE = re.compile(
    r'\s*\(\s*(?:TK\s*MA|TK\s*K|TK|T|FERDİ|FERDI|FER|FD|FR)\s*\)?\s*$',
    re.IGNORECASE,
)
SUFFIX_EKAB_RE = re.compile(
    r'\s*\(\s*[EKABekab]\s*\)?\s*$',
)


def strip_markers(name: str):
    s = name
    cats = []
    if PREFIX_RE.match(s):
        s = PREFIX_RE.sub("", s).strip()
        cats.append("ONEK")
    if SUFFIX_TK_FER_RE.search(s):
        s = SUFFIX_TK_FER_RE.sub("", s).strip()
        cats.append("SONEK_TK_FER")
    elif SUFFIX_EKAB_RE.search(s):
        s = SUFFIX_EKAB_RE.sub("", s).strip()
        cats.append("SONEK_EKAB")
    s = re.sub(r'\s+', ' ', s).strip()
    return s, "+".join(cats)


def analyze(cur):
    cur.execute("""
        SELECT k.id, k.kulup_adi,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        ORDER BY k.id
    """)
    rows = cur.fetchall()
    name_to_id = {r[1]: r[0] for r in rows}

    planned = []
    new_name_first_id = {}

    for cid, old_name, ys_cnt, sp_cnt, tr_cnt in rows:
        if "*" in old_name:
            continue
        if cid == 12770:
            new_name, cat = "Trabzon 15 Temmuz Şehitleri Anadolu Lisesi", "ONEK"
        else:
            new_name, cat = strip_markers(old_name)
        if not cat or not new_name or new_name == old_name:
            continue

        existing_id = name_to_id.get(new_name)
        if existing_id and existing_id != cid:
            action = "BIRLESTIR_MEVCUT_ILE"
            target_id = existing_id
        elif new_name in new_name_first_id:
            action = "BIRLESTIR_GRUP_ICI"
            target_id = new_name_first_id[new_name]
        else:
            action = "ISIM_GUNCELLE"
            target_id = None
            new_name_first_id[new_name] = cid

        planned.append((cid, cat, old_name, new_name, action, target_id, ys_cnt, sp_cnt, tr_cnt))

    return planned


def main():
    parser = argparse.ArgumentParser(description="Takım/Ferdi ön & son ek temizliği (kapalı/açık parantezler).")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        planned = analyze(cur)
        out_csv = REPORT_DIR / "faz1_adim1_2_1_takim_ferdi_ek_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "kategori", "mevcut_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "ys_cnt", "sp_cnt", "tr_cnt"])
            writer.writerows(planned)
        conn.close()

        cat_counts = {}
        act_counts = {}
        for p in planned:
            cat_counts[p[1]] = cat_counts.get(p[1], 0) + 1
            act_counts[p[4]] = act_counts.get(p[4], 0) + 1

        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı.")
        print(f"[DRY-RUN] Toplam etkilenen kayıt: {len(planned)}")
        print("Kategoriler:", cat_counts)
        print("İşlemler:", act_counts)
        print("\nSonda eksik/kapalı parantez örnekleri (SONEK_TK_FER):")
        for p in [x for x in planned if "SONEK_TK_FER" in x[1]][:20]:
            print(f"  id={p[0]:6d} | {p[4]} (hedef={p[5]}) | {p[2]!r} -> {p[3]!r}")
        print(f"\n[DRY-RUN] Rapor dosyası: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        planned = analyze(cur)
        applied_rows = []
        for cid, cat, old_name, new_name, action, target_id, ys_cnt, sp_cnt, tr_cnt in planned:
            if action == "ISIM_GUNCELLE":
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
                applied_rows.append((cid, cat, old_name, new_name, "GUNCELLENDI", None, ys_cnt, sp_cnt, tr_cnt))
            else:
                merge_club(cur, cid, target_id)
                applied_rows.append((cid, cat, old_name, new_name, "BIRLESTIRILDI", target_id, ys_cnt, sp_cnt, tr_cnt))
        conn.commit()

        out_csv = REPORT_DIR / "faz1_adim1_2_1_takim_ferdi_ek_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "kategori", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
            writer.writerows(applied_rows)

        remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()
        print(f"[APPLY] İşlenen toplam kayıt: {len(applied_rows)}")
        print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
        print(f"[APPLY] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
