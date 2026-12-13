"""Faz 1 - Adım 1.2.2.d: Başında 'I' olup 'İ' olması gereken kelimelerin düzeltilmesi.

Örn: Istanbul -> İstanbul, Izmir -> İzmir, Ilkokulu -> İlkokulu, Itü -> İTÜ, Idv -> İDV.
Isparta, Işık, Ilgaz, Iğdır, International vb. gerçekten 'I' ile başlayan kelimeler korunur.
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

# Gerçekten 'I' ile başlayan kelimeler (korunur)
KEEP_I_PREFIXES = (
    "ısparta", "isparta", "ışık", "isik", "ışıl", "isil", "ılgaz", "ilgaz",
    "ığdır", "igdir", "ılıca", "ilica", "ırmak", "irmak", "ıtır", "itir",
    "ıslahiye", "islahiye", "international", "iran", "iraq", "india", "italy",
    "israel", "iceland", "ireland", "ıstıranca", "ıhlamur", "ihlamur",
)

# Kesin büyük kısaltma dönüşümleri
EXACT_ACRONYM_MAP = {
    "Itü": "İTÜ",
    "Itu": "İTÜ",
    "Idv": "İDV",
    "Imkb": "İMKB",
    "Ito": "İTO",
    "Ibb": "İBB",
    "Iyik": "İYİK",
    "Ielev": "İELEV",
    "Il": "İl",
}

# 'İ' ile başlaması gereken Türkçe kelime kökleri (küçük ASCII/TR)
DOT_I_PREFIXES = (
    "istanbul", "izmir", "izmit", "ilkokul", "ilkogret", "ilköğret", "ilçe", "ilce",
    "ilkadım", "ilkadim", "ilk", "ilokul", "inönü", "inonu", "ismet", "ibrahim",
    "ismail", "ilhan", "ilker", "irem", "ihsan", "ileri", "inegöl", "inegol",
    "iskenderun", "iznik", "istek", "istiklal", "imam", "islam", "izzet", "idil",
    "ipek", "irfan", "ilyas", "ihlas", "ihlara", "ilgi", "ilke", "ilkim", "ikiz",
    "iklim", "inci", "ince", "isa", "ishak", "isak", "iskilip", "ilim", "imrahor",
    "işitme", "isitme", "işletme", "isletme", "iktisat", "ilahiyat", "iletişim",
    "iletisim", "ibn", "idman", "iht", "i̇", "ilham", "ilkay", "ilknur",
    "iltekin", "ilyada", "imge", "inanç", "inanc", "inan", "ingiliz", "insan",
    "istasyon", "istinye", "itibar", "iyilik", "izci", "izzettin",
    "idare", "ikbal", "iz", "ide", "iki", "irade", "inal", "integral", "ida", "imer", "itu",
)


def tr_lower(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


def fix_upper_i(text: str):
    tokens = re.split(r'(\s+)', text)
    out = []
    unmatched = []
    for tok in tokens:
        if not tok or tok.isspace():
            out.append(tok)
            continue
        if tok.startswith("I") and len(tok) > 1 and tok[1].islower():
            if tok in EXACT_ACRONYM_MAP:
                out.append(EXACT_ACRONYM_MAP[tok])
                continue
            low = tr_lower(tok)
            low_ascii = tok.lower()
            if any(low.startswith(p) or low_ascii.startswith(p) for p in KEEP_I_PREFIXES):
                out.append(tok)
            elif any(low.startswith(p) or low_ascii.startswith(p) for p in DOT_I_PREFIXES):
                out.append("İ" + tok[1:])
            else:
                out.append(tok)
                unmatched.append(tok)
        else:
            out.append(tok)
    return "".join(out), unmatched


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
    unmatched_words = {}

    for cid, old_name, ys_cnt, sp_cnt, tr_cnt in rows:
        if "*" in old_name:
            continue
        new_name, unm = fix_upper_i(old_name)
        for u in unm:
            unmatched_words[u] = unmatched_words.get(u, 0) + 1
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

    return planned, unmatched_words


def main():
    parser = argparse.ArgumentParser(description="Adım 1.2.2.d: Başında 'I' olup 'İ' olması gerekenler.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        planned, unmatched_words = analyze(cur)
        out_csv = REPORT_DIR / "faz1_adim1_2_2_d_buyuk_i_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "mevcut_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "ys_cnt", "sp_cnt", "tr_cnt"])
            writer.writerows(planned)
        conn.close()

        counts = {}
        for p in planned:
            counts[p[3]] = counts.get(p[3], 0) + 1

        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı.")
        print(f"[DRY-RUN] Etkilenecek kayıt sayısı: {len(planned)}")
        for k, v in counts.items():
            print(f"  - {k}: {v}")
        print("\nÖrnek birleşmeler (ilk 10):")
        for p in [x for x in planned if x[3] != "ISIM_GUNCELLE"][:10]:
            print(f"  id={p[0]:6d} -> hedef={p[4]:6d} | {p[1]!r} -> {p[2]!r}")
        if unmatched_words:
            print(f"\nListede olmayan 'I...' kelimeleri (ilk 20): {sorted(unmatched_words.items(), key=lambda x: -x[1])[:20]}")
        print(f"\n[DRY-RUN] Rapor dosyası: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        planned, _ = analyze(cur)
        applied_rows = []
        for cid, old_name, new_name, action, target_id, ys_cnt, sp_cnt, tr_cnt in planned:
            if action == "ISIM_GUNCELLE":
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
                applied_rows.append((cid, old_name, new_name, "GUNCELLENDI", None, ys_cnt, sp_cnt, tr_cnt))
            else:
                merge_club(cur, cid, target_id)
                applied_rows.append((cid, old_name, new_name, "BIRLESTIRILDI", target_id, ys_cnt, sp_cnt, tr_cnt))
        conn.commit()

        out_csv = REPORT_DIR / "faz1_adim1_2_2_d_buyuk_i_uygulanan.csv"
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
