"""Faz 1 - Adım 1.2.7 (Dry-Run Analiz): ANALİG / İl Karması Takım Kayıtları.

Yalnızca Türkiye il adı (veya ön ekli il adı / İl Karması) şeklinde geçen
kulupler kayıtlarını ve bağlı müsabakalarını tespit eder. Veritabanını değiştirmez.
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

ILLER_TR = [
    "Adana", "Adıyaman", "Afyonkarahisar", "Afyon", "Ağrı", "Aksaray", "Amasya", "Ankara",
    "Antalya", "Ardahan", "Artvin", "Aydın", "Balıkesir", "Bartın", "Batman", "Bayburt",
    "Bilecik", "Bingöl", "Bitlis", "Bolu", "Burdur", "Bursa", "Çanakkale", "Çankırı",
    "Çorum", "Denizli", "Diyarbakır", "Düzce", "Edirne", "Elazığ", "Erzincan", "Erzurum",
    "Eskişehir", "Gaziantep", "Giresun", "Gümüşhane", "Hakkari", "Hatay", "Iğdır",
    "Isparta", "İstanbul", "İzmir", "Kahramanmaraş", "Karabük", "Karaman", "Kars",
    "Kastamonu", "Kayseri", "Kırıkkale", "Kırklareli", "Kırşehir", "Kilis", "Kocaeli",
    "Konya", "Kütahya", "Malatya", "Manisa", "Mardin", "Mersin", "İçel", "Muğla", "Muş",
    "Nevşehir", "Niğde", "Ordu", "Osmaniye", "Rize", "Sakarya", "Samsun", "Siirt",
    "Sinop", "Sivas", "Şanlıurfa", "Şırnak", "Tekirdağ", "Tokat", "Trabzon", "Tunceli",
    "Uşak", "Van", "Yalova", "Yozgat", "Zonguldak",
]

FOLD = str.maketrans("İIĞÜŞÖÇığüşöç", "iigusocigusoc")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.translate(FOLD).lower()).strip()


IL_SET = {norm(x) for x in ILLER_TR}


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

    findings = []
    for cid, name, il, okul_mu, ys_cnt, sp_cnt, tr_cnt in rows:
        stripped = re.sub(r'^\(\s*[A-Za-z0-9]{1,2}\s*\)\s*', '', name).strip()
        n = norm(stripped)
        is_exact_il = n in IL_SET
        has_karma_kw = bool(re.search(r'(?i)(il\s+karmas|karmas[ıi]|analig)', name))
        has_olmp_proje = bool(re.search(r'(?i)(olmp\.?\s*des|olimpik\s+destek)', name))
        has_tohm = bool(re.search(r'(?i)\b(tohm|thom)\b', name))
        if not (is_exact_il or has_karma_kw or has_olmp_proje or has_tohm):
            continue

        cur.execute("""
            SELECT DISTINCT e.musabaka_adi
            FROM yaris_sonuclari y
            JOIN events e ON e.id = y.event_id
            WHERE y.kulup_id = ?
            LIMIT 5
        """, (cid,))
        events = " | ".join(r[0] for r in cur.fetchall() if r[0])
        if has_olmp_proje:
            cat = "OLMP_DESTEK_PROJESI"
        elif has_tohm:
            cat = "TOHM_MERKEZI"
        elif has_karma_kw:
            cat = "IL_KARMASI_KW"
        elif stripped != name:
            cat = "ONEKLI_IL_ADI"
        else:
            cat = "SADECE_IL_ADI"
        findings.append((cid, name, cat, il, okul_mu, ys_cnt, sp_cnt, tr_cnt, events))

    out_csv = REPORT_DIR / "faz1_adim1_2_7_analig_il_karmasi_dry_run.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "kulup_adi", "kategori", "il", "okul_mu", "ys_cnt", "sp_cnt", "tr_cnt", "ornek_musabakalar"])
        writer.writerows(findings)

    conn.close()
    print(f"[DRY-RUN] Tespit edilen il adı / il karması kulüp sayısı: {len(findings)}")
    for r in findings[:25]:
        print(f"  id={r[0]:6d} | {r[2]:14s} | ys={r[5]:4d} sp={r[6]:3d} | {r[1]!r} | {r[8][:60]}")
    if len(findings) > 25:
        print(f"  ... ve {len(findings) - 25} kayıt daha (tamamı CSV'de).")
    print(f"[DRY-RUN] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
