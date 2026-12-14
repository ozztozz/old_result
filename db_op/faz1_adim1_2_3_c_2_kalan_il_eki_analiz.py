"""Faz 1 - Adım 1.2.3.c.2 (Dry-Run Analiz): Sonda kalan il adı / il kısaltması ekleri.

Veritabanını değiştirmez; tüm adayları kategorize edip
db_op/raporlar/faz1_adim1_2_3_c_2_kalan_il_eki_dry_run.csv dosyasına yazar.
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

ILLER = [
    "Adana", "Adıyaman", "Afyonkarahisar", "Afyon", "Ağrı", "Aksaray", "Amasya", "Ankara",
    "Antalya", "Ardahan", "Artvin", "Aydın", "Balıkesir", "Bartın", "Batman", "Bayburt",
    "Bilecik", "Bingöl", "Bitlis", "Bolu", "Burdur", "Bursa", "Çanakkale", "Çankırı",
    "Çorum", "Denizli", "Diyarbakır", "Düzce", "Edirne", "Elazığ", "Erzincan", "Erzurum",
    "Eskişehir", "Gaziantep", "Giresun", "Gümüşhane", "Hakkari", "Hatay", "Iğdır",
    "Isparta", "İstanbul", "İzmir", "Kahramanmaraş", "Karabük", "Karaman", "Kars",
    "Kastamonu", "Kayseri", "Kırıkkale", "Kırklareli", "Kırşehir", "Kilis", "Kocaeli",
    "Konya", "Kütahya", "Malatya", "Manisa", "Mardin", "Mersin", "Muğla", "Muş",
    "Nevşehir", "Niğde", "Ordu", "Osmaniye", "Rize", "Sakarya", "Samsun", "Siirt",
    "Sinop", "Sivas", "Şanlıurfa", "Şırnak", "Tekirdağ", "Tokat", "Trabzon", "Tunceli",
    "Uşak", "Van", "Yalova", "Yozgat", "Zonguldak",
]
IL_KISALTMA = ["İst", "Ank", "İzm", "Esk", "G.Antep", "K.Maraş", "D.Bakır", "T.Dağ", "Ş.Urfa", "Ç.Kale", "B.Şehir"]

ALL_IL = ILLER + IL_KISALTMA
PAT = re.compile(r'([\s\-/,]+|\b)(' + '|'.join(re.escape(x) for x in ALL_IL) + r')\.?$', re.IGNORECASE)
FOLD = str.maketrans("İIĞÜŞÖÇığüşöç", "iigusocigusoc")


def norm(s: str) -> str:
    return re.sub(r'\s+', ' ', s.translate(FOLD).lower()).strip()


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    cur = conn.cursor()

    cur.execute("""
        SELECT k.id, k.kulup_adi, k.il, k.okul_mu,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        ORDER BY k.id
    """)
    rows = cur.fetchall()
    conn.close()

    norm_to_id = {}
    for cid, name, *_ in rows:
        norm_to_id.setdefault(norm(name), (cid, name))

    kisaltma_set = {norm(x) for x in IL_KISALTMA}
    out_rows = []
    cat_counts = {}

    for cid, name, il, okul_mu, ys_cnt, sp_cnt, tr_cnt in rows:
        if "*" in name:
            continue
        m = PAT.search(name)
        if not m or len(name) <= len(m.group(0)) + 3:
            continue

        sep = m.group(1)
        il_tok = m.group(2)
        il_norm = norm(il_tok)
        stripped = name[:m.start()].rstrip(" -/,.").strip()
        if not stripped:
            continue

        # Kategori belirle
        if il_norm in kisaltma_set:
            kat = "2_SONDA_IL_KISALTMA"
        elif norm(stripped).startswith(il_norm + " ") or (" " + il_norm + " ") in (" " + norm(stripped) + " "):
            kat = "1_TEKRAR_IL"
        elif "-" in sep or "/" in sep or "," in sep:
            kat = "3_TIRE_SLASH_IL"
        else:
            kat = "4_SONDA_TAM_IL"

        cat_counts[kat] = cat_counts.get(kat, 0) + 1
        match = norm_to_id.get(norm(stripped))
        hedef_id = match[0] if (match and match[0] != cid) else None
        hedef_ad = match[1] if (match and match[0] != cid) else ""

        out_rows.append((cid, kat, name, il_tok, stripped, hedef_id or "", hedef_ad, il or "", okul_mu, ys_cnt, sp_cnt, tr_cnt))

    out_csv = REPORT_DIR / "faz1_adim1_2_3_c_2_kalan_il_eki_dry_run.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "kategori", "mevcut_kulup_adi", "sondaki_il", "il_ekisiz_aday", "mevcut_hedef_id", "mevcut_hedef_ad", "il", "okul_mu", "ys_cnt", "sp_cnt", "tr_cnt"])
        writer.writerows(out_rows)

    print(f"[DRY-RUN] Sonda il adı/kısaltması bulunan toplam kulüp: {len(out_rows)}")
    print("Kategoriler:", cat_counts)
    for k in sorted(cat_counts):
        print(f"\n--- {k} (ilk 10) ---")
        for r in [x for x in out_rows if x[1] == k][:10]:
            print(f"  id={r[0]:6d} | {r[2]!r} -> {r[4]!r} | hedef={r[5]} ({r[6]!r})")
    print(f"\n[DRY-RUN] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
