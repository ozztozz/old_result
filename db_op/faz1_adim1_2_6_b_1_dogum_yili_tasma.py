"""Faz 1 - Adım 1.2.6.b.1: Başında doğum yılı taşması (1995-1997) olan 9 kulüp kaydı.

Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez,
her kaydın bağlı sporcu/ham_satir bilgisini ve eşleştiği hedef kulübü CSV olarak yazar.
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

TARGET_IDS = [14263, 14265, 14267, 14268, 14269, 14270, 14271, 14272, 14633]
FOLD = str.maketrans("İIĞÜŞÖÇığüşöç", "iigusocigusoc")


def norm(s: str) -> str:
    return re.sub(r'[^a-z0-9\s]', ' ', s.translate(FOLD).lower())
    

def norm_compact(s: str) -> str:
    return re.sub(r'\s+', ' ', norm(s)).strip()


def find_target(cur, cleaned_candidates):
    for cand in cleaned_candidates:
        row = cur.execute("SELECT id, kulup_adi, il FROM kulupler WHERE kulup_adi = ?", (cand,)).fetchone()
        if row:
            return row
    # Normalizasyonla ara
    cur.execute("SELECT id, kulup_adi, il FROM kulupler")
    all_c = cur.fetchall()
    for cand in cleaned_candidates:
        nc = norm_compact(cand)
        for cid, cname, cil in all_c:
            if norm_compact(cname) == nc:
                return (cid, cname, cil)
    return None


def analyze(cur):
    # Manuel/doğrulanmış temizleme adayları (ilk kelime 1995/1996/1997 + sondaki il eki kaldırılarak)
    CANDIDATE_MAP = {
        14263: ["Çevre Spor Kulübü", "Özel Çevre Spor Kulübü"],
        14265: ["TED Ankara Kolejliler", "Ted Ankara Kolejliler", "TED Ankara Kolejliler Spor Kulübü"],
        14267: ["Edirne Yüzme İhtisas", "Edirne Yüzme İhtisas Kulübü"],
        14268: ["Kınalıada Su S.", "Kınalıada Su Sporları", "Kınalıada Su Sporları Kulübü"],
        14269: ["FMV Işık", "Fmv Işık", "Fmv Işık Spor Kulübü"],
        14270: ["Yıldızlar Kocaeli", "Kocaeli Yıldızlar"],
        14271: ["Enka", "Enka Spor Kulübü"],
        14272: ["Örnek Koleji"],
        14633: ["Enka", "Enka Spor Kulübü"],
    }

    rows = []
    for cid in TARGET_IDS:
        k = cur.execute("""
            SELECT k.id, k.kulup_adi, k.il,
                   (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id),
                   (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id),
                   (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id)
            FROM kulupler k WHERE k.id = ?
        """, (cid,)).fetchone()
        if not k:
            continue
        sp = cur.execute("""
            SELECT s.id, s.sporcu_adi, s.dogum_yili, y.ham_satir
            FROM yaris_sonuclari y
            JOIN sporcular s ON s.id = y.sporcu_id
            WHERE y.kulup_id = ?
            LIMIT 1
        """, (cid,)).fetchone()

        tgt = find_target(cur, CANDIDATE_MAP.get(cid, []))
        rows.append((
            cid, k[1], k[2] or "", k[3], k[4], k[5],
            sp[1] if sp else "", sp[2] if sp else "", sp[3] if sp else "",
            tgt[0] if tgt else "", tgt[1] if tgt else "", tgt[2] if tgt else "",
        ))
    return rows


def main():
    parser = argparse.ArgumentParser(description="1.2.6.b.1: Doğum yılı taşmalı 9 kulüp.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        rows = analyze(conn.cursor())
        conn.close()
        out_csv = REPORT_DIR / "faz1_adim1_2_6_b_1_dogum_yili_tasma_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow([
                "id", "mevcut_kulup_adi", "il", "ys_cnt", "sp_cnt", "tr_cnt",
                "ornek_sporcu", "sporcu_dogum_yili", "ornek_ham_satir",
                "hedef_id", "hedef_kulup_adi", "hedef_il",
            ])
            w.writerows(rows)
        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı. Toplam: {len(rows)}")
        for r in rows:
            print(f"  id={r[0]} | {r[1]!r} -> hedef={r[9]} ({r[10]!r}, il={r[11]}) | sp={r[6]!r} (dy={r[7]})")
        print(f"[DRY-RUN] Rapor: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        rows = analyze(cur)
        applied = []
        for cid, old_name, il, ys_cnt, sp_cnt, tr_cnt, sp_ad, sp_dy, ham, tgt_id, tgt_ad, tgt_il in rows:
            if tgt_id:
                merge_club(cur, cid, int(tgt_id))
                applied.append((cid, old_name, tgt_ad, "BIRLESTIRILDI", int(tgt_id), ys_cnt, sp_cnt, tr_cnt))
            else:
                new_name = "Çevre Spor Kulübü" if cid == 14263 else old_name
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
                applied.append((cid, old_name, new_name, "GUNCELLENDI", "", ys_cnt, sp_cnt, tr_cnt))
        conn.commit()
        out_csv = REPORT_DIR / "faz1_adim1_2_6_b_1_dogum_yili_tasma_uygulanan.csv"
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
