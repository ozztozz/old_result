"""Faz 1 - Adım 1.2.9 (Dry-Run Analiz): Yabancı kulüpler ve uluslararası takımlar.

Veritabanını değiştirmez; yabancı kulüp, federasyon ve ülke takımlarını tespit edip
db_op/raporlar/faz1_adim1_2_9_yabanci_kulupler_dry_run.csv dosyasına yazar.
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

FOREIGN_PAT = re.compile(
    r'(?i)(?:'
    r'\b(?:italy|germany|france|spain|greece|bulgaria|romania|serbia|croatia|slovenia|'
    r'hungary|poland|czech\s+republic|slovakia|estonia|latvia|lithuania|ireland|norway|'
    r'sweden|belgium|netherlands|russia|ukraine|georgia|azerbaijan|azərbaycan|'
    r'kazakhstan|kyrgyzstan|uzbekistan|moldova|belarus|macedonia|montenegro|bosnia|'
    r'albania|kosovo|iran|iraq|syria|jordan|lebanon|israel|egypt|morocco|tunisia|'
    r'algeria|mozambique|u\.?a\.?e\.?|qatar|kuwait|bahrain|great\s+britain|england|'
    r'faroe\s+islands|austria|switzerland|portugal|denmark|finland|turkmenistan|tajikistan)\b'
    r'|\b(?:swimming\s+club|swimming\s+federation|national\s+swimming|waterpolo|water\s+polo|'
    r'hellenic|bulgarian|serbian|georgian|kazakh|macedonian|romanian|hungarian|russian|'
    r'skopje|bucharest|burgas|xanthi|rustavi|falirou|levski|neptun|105-th|pk\s+barakuda)\b'
    r'|[əƏ]'
    r')'
)

# Türkçe/yerli kulüp olduğu halde İngilizce kelime (Swim, Academy vb.) içerenleri hariç tutmak için
TURKISH_MARKERS = re.compile(r'(?i)(?:spor\s+kul|yüzme|ihtisas|gençlik|belediye|kolej|lise|ortaokul|ilkokul|üniversite|türkiye|istanbul|ankara|izmir|bursa|antalya|adana|mersin|edirne|samsun|trabzon|afyon|tokat|kırklareli|sivas|muğla)')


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
        ORDER BY k.kulup_adi, k.id
    """)
    rows = []
    for cid, name, il, okul_mu, ys_cnt, sp_cnt, tr_cnt in cur.fetchall():
        if "*" in name:
            continue
        is_foreign = bool(FOREIGN_PAT.search(name))
        # Q/W/X içeren ve Türkçe belirteci olmayan yabancı isimler (ör. JUG, LFG hariç, Aqvatik vb.)
        if not is_foreign and re.search(r'[qwxQWX]', name) and not TURKISH_MARKERS.search(name):
            is_foreign = True
        if not is_foreign and (il or "").lower() in ("skopje", "sofia", "baku", "tbilisi"):
            is_foreign = True
        if not is_foreign:
            continue
        # Eğer Türkçe okul/kulüp belirteci varsa (ör. 'American' değilse) kontrol et
        if TURKISH_MARKERS.search(name) and not re.search(r'(?i)(macedonia|bulgaria|georgia|russia|iran|ukraine|azerbaijan|greece)', name):
            continue

        cur.execute("""
            SELECT DISTINCT e.musabaka_adi
            FROM yaris_sonuclari y
            JOIN events e ON e.id = y.event_id
            WHERE y.kulup_id = ?
            LIMIT 2
        """, (cid,))
        evs = " | ".join(r[0] for r in cur.fetchall() if r[0])
        rows.append((cid, name, il or "", ys_cnt, sp_cnt, tr_cnt, evs))

    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_9_yabanci_kulupler_dry_run.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "kulup_adi", "mevcut_il", "ys_cnt", "sp_cnt", "tr_cnt", "ornek_musabaka"])
        w.writerows(rows)

    print(f"[DRY-RUN] Tespit edilen yabancı kulüp / ülke takımı sayısı: {len(rows)}")
    for r in rows[:40]:
        print(f"  id={r[0]:6d} | il={r[2]!r:12s} | ys={r[3]:3d} | {r[1]!r}")
    if len(rows) > 40:
        print(f"  ... ve {len(rows) - 40} kayıt daha (tamamı CSV'de).")
    print(f"[DRY-RUN] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
