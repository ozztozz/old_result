"""Faz 1 - Adım 1.2.6 (Dry-Run Analiz): Kulüp adı olmayan sahte / parsing hatası kayıtlar.

Süre ifadeleri, Bayanlar:/Erkekler:, e-posta (@), kural/DSQ metinleri,
sayısal/derece artıkları veya cümle yapısındaki sahte kulüpleri tespit eder.
Veritabanını değiştirmez; db_op/raporlar/ altına CSV yazar.
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

PATTERNS = [
    ("SURE_VEYA_BARAJ", re.compile(r'(\d{1,2}:\d{2}|\bBayanlar\s*:|\bErkekler\s*:|\bMTS\b)', re.IGNORECASE)),
    ("EMAIL_VEYA_URL", re.compile(r'(@|https?://|www\.)', re.IGNORECASE)),
    ("KURAL_DSQ_METNI", re.compile(r'(\bS\.?W\.?\s*\d|\bdiskalifiye\b|\bdönüşte\b|\bsinyalden\b|\bçıkıştan\b)', re.IGNORECASE)),
    ("SADECE_RAKAM_NOKTALAMA", re.compile(r'^[\d\s\.,:/\-]+$')),
    ("KISA_BELIRSIZ_2_KARAKTER", re.compile(r'^[A-Za-zÇĞİÖŞÜçğıöşü\s]{1,2}$')),
    ("UZUN_CUMLE_65_PLUS", re.compile(r'^.{65,}$')),
]


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    cur = conn.cursor()

    cur.execute("""
        SELECT k.id, k.kulup_adi, k.il,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        ORDER BY k.id
    """)
    rows = cur.fetchall()

    findings = []
    for cid, name, il, ys_cnt, sp_cnt, tr_cnt in rows:
        if "*" in name:
            continue  # Adım 1.2.5 maskeli kayıtlar hariç
        matched_cats = []
        for cat, pat in PATTERNS:
            if pat.search(name):
                matched_cats.append(cat)
        if not matched_cats:
            continue

        # Gerçek okul/kulüp olup sadece adı 65+ karakter olanları ayıklamak için
        # 'UZUN_CUMLE_65_PLUS' tek başına eşleşmişse ve içinde Okul/Lise/Kulübü/Derneği geçiyorsa hariç tut
        if matched_cats == ["UZUN_CUMLE_65_PLUS"] and re.search(r'(?i)(kulüb|kulub|klüb|lise|ortaokul|ilkokul|kolej|belediye|derneğ|üniversite|spor)', name):
            continue

        cur.execute("""
            SELECT dosya_adi, ham_satir
            FROM yaris_sonuclari
            WHERE kulup_id = ?
            LIMIT 1
        """, (cid,))
        sample = cur.fetchone()
        dosya = sample[0] if sample else ""
        ham = sample[1] if sample else ""
        findings.append((cid, name, ",".join(matched_cats), il, ys_cnt, sp_cnt, tr_cnt, dosya, ham))

    out_csv = REPORT_DIR / "faz1_adim1_2_6_sahte_kulupler_dry_run.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "kulup_adi", "tespit_kategorisi", "il", "ys_cnt", "sp_cnt", "tr_cnt", "ornek_dosya", "ornek_ham_satir"])
        writer.writerows(findings)

    conn.close()
    print(f"[DRY-RUN] Tespit edilen potansiyel sahte/parsing hatası kulüp sayısı: {len(findings)}")
    for r in findings:
        print(f"  id={r[0]:6d} | {r[2]:24s} | ys={r[4]:3d} sp={r[5]:2d} | {r[1]!r}")
    print(f"[DRY-RUN] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
