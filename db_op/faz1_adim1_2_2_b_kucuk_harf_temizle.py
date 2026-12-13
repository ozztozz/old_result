"""Faz 1 - Adım 1.2.2.b: Tamamı küçük harfli kulüplerin Türkçe Title Case'e çevrilmesi.

Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez,
etkilenecek kayıtları ve çakışma/birleştirme durumlarını db_op/raporlar/ altına CSV yazar.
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

ACRONYMS = {"sk", "gsk", "bbsk", "bsk", "gsim", "itü", "idv", "ted", "odtu", "odtü", "meb", "tyf", "dsı", "dsi", "ibb", "fb", "gs", "bjk", "fmv"}


def tr_upper_char(c: str) -> str:
    if c == "i":
        return "İ"
    if c == "ı":
        return "I"
    return c.upper()


def tr_lower(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


def tr_title_case(text: str) -> str:
    tokens = re.split(r'(\s+)', text.strip())
    out = []
    for tok in tokens:
        if not tok or tok.isspace():
            out.append(tok)
            continue
        low = tr_lower(tok)
        if low in ACRONYMS:
            out.append("".join(tr_upper_char(ch) for ch in low))
        else:
            # İlk harfi Türkçe büyük yap
            chars = list(low)
            for idx, ch in enumerate(chars):
                if ch.isalpha():
                    chars[idx] = tr_upper_char(ch)
                    break
            out.append("".join(chars))
    return re.sub(r'\s+', ' ', "".join(out)).strip()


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
        if "*" in old_name or cid in {10195, 16697, 24215, 25762}:
            continue
        letters = [c for c in old_name if c.isalpha()]
        if not letters or not all(c.islower() for c in letters):
            continue

        new_name = tr_title_case(old_name)
        if new_name == old_name:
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

        planned.append((cid, old_name, new_name, action, target_id, ys_cnt, sp_cnt, tr_cnt))

    return planned


def main():
    parser = argparse.ArgumentParser(description="Adım 1.2.2.b: Tamamı küçük harfli kulüpler.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        planned = analyze(cur)
        out_csv = REPORT_DIR / "faz1_adim1_2_2_b_kucuk_harf_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "mevcut_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "ys_cnt", "sp_cnt", "tr_cnt"])
            writer.writerows(planned)
        conn.close()

        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı.")
        print(f"[DRY-RUN] Etkilenecek kayıt sayısı: {len(planned)}")
        for p in planned:
            print(f"  id={p[0]:6d} | {p[3]} (hedef={p[4]}) | {p[1]!r} -> {p[2]!r}")
        print(f"[DRY-RUN] Rapor dosyası: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        planned = analyze(cur)
        applied_rows = []
        for cid, old_name, new_name, action, target_id, ys_cnt, sp_cnt, tr_cnt in planned:
            if action == "ISIM_GUNCELLE":
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
                applied_rows.append((cid, old_name, new_name, "GUNCELLENDI", None, ys_cnt, sp_cnt, tr_cnt))
            else:
                merge_club(cur, cid, target_id)
                applied_rows.append((cid, old_name, new_name, "BIRLESTIRILDI", target_id, ys_cnt, sp_cnt, tr_cnt))
        conn.commit()

        out_csv = REPORT_DIR / "faz1_adim1_2_2_b_kucuk_harf_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
            writer.writerows(applied_rows)

        remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()
        print(f"[APPLY] İşlenen toplam kayıt: {len(applied_rows)}")
        print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
        print(f"[APPLY] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
