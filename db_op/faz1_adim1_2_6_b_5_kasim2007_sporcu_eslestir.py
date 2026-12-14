"""Faz 1 - Adım 1.2.6.b.5 (Dry-Run Eşleştirme): event=1120 sporcu ve kulüp kurtarma testi.

event=1120 (2007-10-KASIMYARISLARI.pdf) satırlarındaki (sporcu_adi + soyad) bilgisini
veritabanındaki diğer sporcularla eşleştirerek gerçek sporcu ve kulüp bulunabilirliğini ölçer.
Veritabanını değiştirmez.
"""
import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

FOLD = str.maketrans("İIĞÜŞÖÇığüşöç", "iigusocigusoc")


def norm(s: str) -> str:
    return re.sub(r'[^a-z0-9\s]', ' ', s.translate(FOLD).lower())


def norm_compact(s: str) -> str:
    return re.sub(r'\s+', ' ', norm(s)).strip()


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    cur = conn.cursor()

    # Diğer tüm sporcuları (event=1120 dışı yarışı olanlar) indeksle
    cur.execute("""
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet, s.birincil_kulup_id, k.kulup_adi,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = s.id AND y.event_id != 1120) AS other_ys
        FROM sporcular s
        LEFT JOIN kulupler k ON k.id = s.birincil_kulup_id
        WHERE COALESCE(s.cinsiyet, '') != 'Takım'
    """)
    by_name = defaultdict(list)
    for sp_id, sp_ad, dy, cins, kid, kad, other_ys in cur.fetchall():
        if other_ys > 0:
            by_name[norm_compact(sp_ad)].append((sp_id, sp_ad, dy, cins, kid, kad or "", other_ys))

    # event=1120 satırlarını çek
    cur.execute("""
        SELECT y.id, y.sporcu_id, s.sporcu_adi, y.kulup_id, k.kulup_adi, y.cinsiyet, y.derece, y.ham_satir
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN kulupler k ON k.id = y.kulup_id
        WHERE y.event_id = 1120
        ORDER BY y.id
    """)
    e_rows = cur.fetchall()
    conn.close()

    out_rows = []
    matched_single = 0
    matched_multi = 0
    unmatched = 0
    has_club = 0

    for ys_id, sp_id, sp_ad, kid, kad, ycins, derece, ham in e_rows:
        full_cand = f"{sp_ad} {kad}".strip() if kad else sp_ad
        cands = by_name.get(norm_compact(full_cand), [])
        # 2007 yarışında yüzebilecek yaş aralığı: doğum yılı <= 2002 (veya None)
        cands_2007 = [c for c in cands if c[2] is None or (1980 <= c[2] <= 2002)]
        if not cands_2007:
            cands_2007 = cands

        if len(cands_2007) == 1:
            matched_single += 1
            m = cands_2007[0]
            if m[4]:
                has_club += 1
            durum = "TEK_ESLESME"
            out_rows.append((ys_id, sp_id, sp_ad, kid, kad or "", full_cand, durum, m[0], m[1], m[2] or "", m[4] or "", m[5], derece or "", ham or ""))
        elif len(cands_2007) > 1:
            matched_multi += 1
            durum = f"COKLU_ESLESME({len(cands_2007)})"
            m = cands_2007[0]
            out_rows.append((ys_id, sp_id, sp_ad, kid, kad or "", full_cand, durum, m[0], m[1], m[2] or "", m[4] or "", m[5], derece or "", ham or ""))
        else:
            unmatched += 1
            out_rows.append((ys_id, sp_id, sp_ad, kid, kad or "", full_cand, "ESLESMEDI", "", "", "", "", "", derece or "", ham or ""))

    out_csv = REPORT_DIR / "faz1_adim1_2_6_b_5_kasim2007_sporcu_eslestir_dry_run.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([
            "ys_id", "mevcut_sp_id", "mevcut_sp_ad", "mevcut_kulup_id", "mevcut_kulup_ad",
            "tam_ad_adayi", "durum", "eslesen_sp_id", "eslesen_sp_ad", "eslesen_dy",
            "eslesen_kulup_id", "eslesen_kulup_ad", "derece", "ham_satir",
        ])
        w.writerows(out_rows)

    print(f"[DRY-RUN] event=1120 toplam satır: {len(e_rows)}")
    print(f"  - TEK_ESLESME: {matched_single} (kulübü bilinen: {has_club})")
    print(f"  - COKLU_ESLESME: {matched_multi}")
    print(f"  - ESLESMEDI: {unmatched}")
    print("\nTek eşleşme örnekleri (ilk 20):")
    for r in [x for x in out_rows if x[6] == "TEK_ESLESME"][:20]:
        print(f"  {r[5]!r} -> sp={r[7]} ({r[8]!r}, dy={r[9]}) | kulup={r[10]} ({r[11]!r})")
    print(f"\n[DRY-RUN] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
