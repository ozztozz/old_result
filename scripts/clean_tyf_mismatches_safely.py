# -*- coding: utf-8 -*-
"""
clean_tyf_mismatches_safely.py
==============================
1. 'MASTER UZUN K.R' gibi master rekor başlığı artıklarını siler.
2. Yaş sütununun doğum yılı sanılmasıyla bölünmüş sporcuları (ör. Belis ŞAKAR 2007 vs 2015/2017,
   Ömer ŞAYDAK 2008 vs 2016, Alp YALIKLI 2008 vs 2016) tespit edip gerçek sporcu kaydıyla birleştirir.
3. Aynı (event_id, sporcu_id, mesafe, stil) içinde 60s (1 dakika) eksik OCR satırlarını
   (ör. Sarp SÜNBÜL 21.03 vs 1:21.03) puanını aktararak temizler.
4. Kalan kesin imkânsız TYF rekor-üstü kayıtları raporlar / isteğe bağlı temizler.
"""

import argparse
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.audit_against_tyf_records import parse_tyf_records
from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    # 1. MASTER UZUN K.R (ve benzeri MASTER REKORLAR) artıkları
    master_sp_ids = [
        r[0]
        for r in cur.execute(
            "SELECT id FROM sporcular WHERE sporcu_adi LIKE '%MASTER UZUN K.R%' OR sporcu_adi LIKE '%MASTER KISA K.R%'"
        ).fetchall()
    ]
    master_res_cnt = 0
    if master_sp_ids:
        qm = ",".join("?" * len(master_sp_ids))
        master_res_cnt = cur.execute(
            f"SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id IN ({qm})", master_sp_ids
        ).fetchone()[0]

    # 2. Yaş -> Doğum Yılı karışıklığı ile bölünmüş sporcuları bul:
    # Sadece dup_sid'in dup_dy yaşında TYF rekorunu geçtiği, ancak real_dy yaşında normal olduğu
    # (yani imkansız yaş-rekor çelişkisi yarattığı) durumlarda birleştir!
    records = parse_tyf_records()
    fastest_rec = {}
    for r in records:
        k = (r["age"], r["gender"], r["mesafe"], r["stil"])
        if k not in fastest_rec or r["sec"] < fastest_rec[k]["sec"]:
            fastest_rec[k] = r

    sp_groups = defaultdict(list)
    for sid, sname, dy, cins, cnt in cur.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, toplam_yaris_sayisi FROM sporcular WHERE dogum_yili IS NOT NULL AND cinsiyet IN ('ERKEK', 'KADIN') AND sporcu_adi NOT LIKE 'Maskeli%'"
    ).fetchall():
        sp_groups[(normalize_tr(sname), cins)].append((sid, sname, dy, cnt))

    age_dy_merges = []  # (keeper_sid, dup_sid, name, keeper_dy, dup_dy, race_cnt)
    for (nname, cins), items in sp_groups.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda x: (x[2], -x[3], x[0]))
        real_sid, real_name, real_dy, real_cnt = items[0]
        for dup_sid, dup_name, dup_dy, dup_cnt in items[1:]:
            if dup_dy < 2008 or dup_dy <= real_dy + 4:
                continue
            dup_races = cur.execute(
                """
                SELECT y.mesafe, y.stil, y.derece_saniye, e.yaris_tarihi_baslangic
                FROM yaris_sonuclari y
                LEFT JOIN events e ON e.id = y.event_id
                WHERE y.sporcu_id = ? AND y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
                  AND e.yaris_tarihi_baslangic IS NOT NULL
                """,
                (dup_sid,),
            ).fetchall()
            if not dup_races:
                continue
            ev_years = [int(r[3][:4]) for r in dup_races if r[3] and r[3][:4].isdigit()]
            if not ev_years:
                continue
            expected_age = dup_dy - 2000
            matches = sum(1 for y in ev_years if abs((y - real_dy) - expected_age) <= 1)
            if matches / len(ev_years) < 0.80:
                continue
            # TYF rekor çelişkisi kontrolü: dup_dy ile rekoru geçip real_dy ile normal olan var mı?
            fixes_rec_violation = False
            for mes, stil, ds, edate in dup_races:
                if not edate or not edate[:4].isdigit() or not mes or not stil:
                    continue
                ey = int(edate[:4])
                age_dup = ey - dup_dy
                age_real = ey - real_dy
                if not (7 <= age_dup <= 18 and 13 <= age_real <= 30):
                    continue
                ra_dup = 13 if age_dup <= 13 else age_dup
                ra_real = 13 if age_real <= 13 else (99 if age_real >= 19 else age_real)
                rec_dup = fastest_rec.get((ra_dup, cins, mes, stil)) or fastest_rec.get((99, cins, mes, stil))
                rec_real = fastest_rec.get((ra_real, cins, mes, stil)) or fastest_rec.get((99, cins, mes, stil))
                if rec_dup and ds < rec_dup["sec"] - 0.05:
                    if not rec_real or ds >= rec_real["sec"] - 0.05:
                        fixes_rec_violation = True
                        break
            if fixes_rec_violation:
                age_dy_merges.append((real_sid, dup_sid, real_name, real_dy, dup_dy, len(ev_years)))

    # 3. Aynı yarışta 60s (1 dakika) eksik OCR satırları (Sarp SÜNBÜL 21.03 vs 1:21.03 vb.)
    min_cut_pairs = cur.execute(
        """
        SELECT y1.id, y2.id, y1.puan, y2.puan, s.sporcu_adi, y1.derece, y2.derece
        FROM yaris_sonuclari y1
        JOIN yaris_sonuclari y2
          ON y1.event_id = y2.event_id AND y1.sporcu_id = y2.sporcu_id
         AND y1.mesafe = y2.mesafe AND y1.stil = y2.stil AND y1.id != y2.id
        JOIN sporcular s ON s.id = y1.sporcu_id
        WHERE y1.derece_saniye IS NOT NULL AND y2.derece_saniye IS NOT NULL
          AND ABS((y2.derece_saniye - y1.derece_saniye) - 60.0) < 0.05
          AND s.sporcu_adi NOT LIKE '%MASTER%'
        """
    ).fetchall()

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  1. MASTER UZUN/KISA K.R silinecek: {len(master_sp_ids)} sporcu, {master_res_cnt} sonuc")
    print(f"  2. Yas->DogumYili karisikligi birlestirilecek sporcu: {len(age_dy_merges)}")
    for ksid, dsid, nm, kdy, ddy, cnt in age_dy_merges[:10]:
        print(f"     KEEP {ksid}:{nm} (dy={kdy}) <- {dsid} (dy={ddy}, {cnt} yaris)")
    print(f"  3. 60s eksik OCR cifti temizlenecek: {len(min_cut_pairs)}")
    for y1, y2, p1, p2, nm, d1, d2 in min_cut_pairs:
        print(f"     {nm!r}: sil={y1} ({d1}, p={p1}) | koru={y2} ({d2}, p={p2})")

    if args.dry_run:
        conn.close()
        return 0

    # --- UYGULA ---
    if master_sp_ids:
        qm = ",".join("?" * len(master_sp_ids))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE sporcu_id IN ({qm})", master_sp_ids)
        cur.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id IN ({qm})", master_sp_ids)
        cur.execute(f"DELETE FROM sporcular WHERE id IN ({qm})", master_sp_ids)

    for ksid, dsid, _, _, _, _ in age_dy_merges:
        cur.execute("UPDATE yaris_sonuclari SET sporcu_id = ? WHERE sporcu_id = ?", (ksid, dsid))
        cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (dsid,))
        cur.execute("DELETE FROM sporcular WHERE id = ?", (dsid,))

    for y1, y2, p1, p2, _, _, _ in min_cut_pairs:
        if p2 is None and p1 is not None:
            cur.execute("UPDATE yaris_sonuclari SET puan = ? WHERE id = ?", (p1, y2))
        cur.execute("DELETE FROM yaris_sonuclari WHERE id = ?", (y1,))

    cur.execute(
        "UPDATE sporcular SET toplam_yaris_sayisi = COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = sporcular.id), 0)"
    )
    conn.commit()

    # Güncel TYF rekor-üstü taraması
    records = parse_tyf_records()
    fastest_rec = {}
    for r in records:
        k = (r["age"], r["gender"], r["mesafe"], r["stil"])
        if k not in fastest_rec or r["sec"] < fastest_rec[k]["sec"]:
            fastest_rec[k] = r

    rem_hits = 0
    for dy, cins, mes, stil, ds, edate in cur.execute(
        """
        SELECT s.dogum_yili, COALESCE(y.cinsiyet, s.cinsiyet), y.mesafe, y.stil, y.derece_saniye, e.yaris_tarihi_baslangic
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
          AND s.dogum_yili IS NOT NULL AND e.yaris_tarihi_baslangic IS NOT NULL
          AND y.mesafe IS NOT NULL AND y.stil IS NOT NULL
        """
    ).fetchall():
        if not cins or not edate[:4].isdigit():
            continue
        g = "KADIN" if cins.upper().startswith("K") else ("ERKEK" if cins.upper().startswith("E") else "")
        if not g:
            continue
        age = int(edate[:4]) - int(dy)
        if age < 7 or age > 30:
            continue
        rec_age = 13 if age <= 13 else (99 if age >= 19 else age)
        rec = fastest_rec.get((rec_age, g, mes, stil)) or fastest_rec.get((99, g, mes, stil))
        if rec and ds < rec["sec"] - 0.05:
            rem_hits += 1

    ic = cur.execute("PRAGMA integrity_check").fetchall()
    conn.close()
    print(f"[OK] Temizlendi! Kalan TYF rekor-ustu kayit: {rem_hits} | integrity_check={ic}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
