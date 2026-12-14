"""Faz 1 - Adım 1.2.6.b.5 (Uygulama): event=1120 (2007-10-KASIMYARISLARI.pdf) kurtarma ve temizlik.

- 97 eşleşen satır: gerçek sporcu ID'sine ve sporcunun en eski tarihli kulübüne bağlanır.
- 161 eşleşmeyen satır: yarış sonucu korunur, kulup_id = NULL yapılır, sporcu_adi 'Ad Soyad' olarak tamamlanır.
- Yalnızca event=1120'de geçen 145 sahte soyadı-kulüp ve yarışsız kalan eski yarım sporcular silinir.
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


def extract_full_name(sp_ad: str, kad: str, ham: str) -> str:
    # 'Denizaslanı Spor Kulübü', 'Aydın', 'Altay' gibi ham_satir'dan gerçek soyadı al
    if ham:
        m = re.match(r'^\d+\s+(.+?)\s+(?:\d{2}:\d{2}|diskalifiye|DSQ|DNS|DNF)', ham, re.IGNORECASE)
        if m:
            return re.sub(r'\s+', ' ', m.group(1)).strip()
    return f"{sp_ad} {kad}".strip() if kad else sp_ad


def get_earliest_club(cur, sp_id: int):
    row = cur.execute("""
        SELECT y.kulup_id, k.kulup_adi
        FROM yaris_sonuclari y
        JOIN events e ON e.id = y.event_id
        JOIN kulupler k ON k.id = y.kulup_id
        WHERE y.sporcu_id = ? AND y.event_id != 1120 AND y.kulup_id IS NOT NULL
        ORDER BY COALESCE(e.yaris_tarihi_baslangic, '9999-99-99') ASC, y.id ASC
        LIMIT 1
    """, (sp_id,)).fetchone()
    if row:
        return row
    row = cur.execute("""
        SELECT s.birincil_kulup_id, k.kulup_adi
        FROM sporcular s
        JOIN kulupler k ON k.id = s.birincil_kulup_id
        WHERE s.id = ? AND s.birincil_kulup_id IS NOT NULL
    """, (sp_id,)).fetchone()
    return row if row else (None, "")


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # 1. Yalnızca event=1120'de geçen 145 sahte soyadı-kulüp ID'lerini belirle
    cur.execute("""
        SELECT k.id, k.kulup_adi
        FROM kulupler k
        WHERE k.id IN (SELECT DISTINCT kulup_id FROM yaris_sonuclari WHERE event_id = 1120 AND kulup_id IS NOT NULL)
          AND NOT EXISTS (SELECT 1 FROM yaris_sonuclari y2 WHERE y2.kulup_id = k.id AND y2.event_id != 1120)
    """)
    fake_club_ids = {r[0]: r[1] for r in cur.fetchall()}

    # 2. Diğer tüm sporcuları indeksle
    cur.execute("""
        SELECT s.id, s.sporcu_adi, s.dogum_yili,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = s.id AND y.event_id != 1120) AS other_ys
        FROM sporcular s
        WHERE COALESCE(s.cinsiyet, '') != 'Takım'
    """)
    by_name = defaultdict(list)
    for sp_id, sp_ad, dy, other_ys in cur.fetchall():
        if other_ys > 0:
            by_name[norm_compact(sp_ad)].append((sp_id, sp_ad, dy))

    # 3. event=1120 satırlarını işle
    cur.execute("""
        SELECT y.id, y.sporcu_id, s.sporcu_adi, y.kulup_id, k.kulup_adi, y.ham_satir
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN kulupler k ON k.id = y.kulup_id
        WHERE y.event_id = 1120
        ORDER BY y.id
    """)
    e_rows = cur.fetchall()

    old_sp_ids_replaced = set()
    report_rows = []
    matched_cnt = 0
    matched_club_cnt = 0
    unmatched_cnt = 0

    for ys_id, sp_id, sp_ad, kid, kad, ham in e_rows:
        full_name = extract_full_name(sp_ad, kad or "", ham or "")
        nc = norm_compact(full_name)

        # Özel doğrulanmış 3 kelimeli eşleşmeler (Ceyda İktu, Ege Kağan Şenbakar)
        if nc == "ceyda iktu":
            target_sp = (132842, "CEYDA MERAL İKTU", 1999)
        elif nc == "ege kagan senbakar":
            target_sp = (132963, "EGE KAAN ŞENBAKAR", 1999)
        else:
            cands = by_name.get(nc, [])
            cands_2007 = [c for c in cands if c[2] is None or (1980 <= c[2] <= 2002)]
            if not cands_2007:
                cands_2007 = cands
            target_sp = cands_2007[0] if len(cands_2007) == 1 else None

        if target_sp:
            matched_cnt += 1
            t_sp_id, t_sp_ad, t_dy = target_sp
            t_kid, t_kad = get_earliest_club(cur, t_sp_id)
            if t_kid:
                matched_club_cnt += 1
            cur.execute(
                "UPDATE yaris_sonuclari SET sporcu_id = ?, kulup_id = ?, sporcu_kulup_tarihce_id = NULL WHERE id = ?",
                (t_sp_id, t_kid, ys_id),
            )
            if t_sp_id != sp_id:
                old_sp_ids_replaced.add(sp_id)
            report_rows.append((ys_id, sp_id, sp_ad, kid or "", kad or "", "ESLESEN_KURTARILDI", t_sp_id, t_sp_ad, t_kid or "", t_kad))
        else:
            unmatched_cnt += 1
            cur.execute(
                "UPDATE yaris_sonuclari SET kulup_id = NULL, sporcu_kulup_tarihce_id = NULL WHERE id = ?",
                (ys_id,),
            )
            # Eski yarım sporcu adını tam Ad Soyad yap (başka yarışı yoksa)
            other_cnt = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ? AND event_id != 1120", (sp_id,)).fetchone()[0]
            if other_cnt == 0 and full_name and full_name != sp_ad:
                cur.execute("UPDATE sporcular SET sporcu_adi = ?, birincil_kulup_id = NULL WHERE id = ?", (full_name, sp_id))
            report_rows.append((ys_id, sp_id, sp_ad, kid or "", kad or "", "ESLESMEDI_KULUP_NULL", sp_id, full_name, "", ""))

    # 4. 145 sahte soyadı-kulüp temizliği
    ph = ",".join("?" for _ in fake_club_ids)
    fc_list = sorted(fake_club_ids.keys())
    cur.execute(f"UPDATE sporcular SET birincil_kulup_id = NULL WHERE birincil_kulup_id IN ({ph})", fc_list)
    cur.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE kulup_id IN ({ph})", fc_list)
    cur.execute(f"DELETE FROM kulupler WHERE id IN ({ph})", fc_list)
    del_k = cur.rowcount

    # 5. Yarışsız kalan eski yarım sporcuları sil
    del_sp = 0
    for osp_id in sorted(old_sp_ids_replaced):
        if cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ?", (osp_id,)).fetchone()[0] == 0:
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (osp_id,))
            cur.execute("DELETE FROM sporcular WHERE id = ?", (osp_id,))
            del_sp += cur.rowcount

    conn.commit()
    rem_k = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_6_b_5_kasim2007_uygulanan.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([
            "ys_id", "onceki_sp_id", "onceki_sp_ad", "onceki_kulup_id", "onceki_kulup_ad",
            "islem", "yeni_sp_id", "yeni_sp_ad", "yeni_kulup_id", "yeni_kulup_ad",
        ])
        w.writerows(report_rows)

    print(f"[APPLY] İşlenen toplam satır: {len(e_rows)}")
    print(f"[APPLY] Eşleşen kurtarılan: {matched_cnt} (kulübü doldurulan: {matched_club_cnt})")
    print(f"[APPLY] Eşleşmeyen (kulup_id=NULL, Ad Soyad tamamlandı): {unmatched_cnt}")
    print(f"[APPLY] Silinen sahte soyadı-kulüp: {del_k}, Silinen eski yarım sporcu: {del_sp}")
    print(f"[APPLY] Kalan kulupler sayısı: {rem_k}")
    print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
