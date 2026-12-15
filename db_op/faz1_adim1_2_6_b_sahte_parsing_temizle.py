# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.6.b: Sahte / Parsing Hatası / PDF Sütun Kayması Kulüp Kayıtlarının Temizlenmesi

Kapsam (31 kulüp):
1. E-posta & MHK (3 kulüp -> 2486 Ferdi): 22641, 25937, 23497
2. Soyad kayması (3 kulüp -> 2486 Ferdi + sporcu adına soyad ekleme): 13559 (Tok), 13607 (Alp), 13647 (Efe)
3. Puan kayması (1 kulüp -> 1465 Başkent Yüzme Spor Kulübü): 26275 ('1.064')
4. Doğum yılı kayması + 1954 Hendek (9 kulüp -> ilgili ana kulüplere birleştirme)
5. Sahte/parsing artığı (15 kulüp -> sahte yaris_sonuclari + yetim sahte sporcular + sahte kulüplerin silinmesi):
   - 26264, 26267 (sw4.4, SW6.2)
   - 11781, 11787, 11788 (MTS baraj satırları)
   - 25834 (2026), 26109..26115, 26176 (1.00..8.00), 26229 (61)

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

FERDI_ID = 2486

MERGE_MAP = [
    # E-posta & MHK -> Ferdi
    (22641, FERDI_ID, "BIRLESTIR_FERDI_EMAIL"),
    (25937, FERDI_ID, "BIRLESTIR_FERDI_EMAIL"),
    (23497, FERDI_ID, "BIRLESTIR_FERDI_MHK"),
    # Soyad kayması -> Ferdi (+ sporcu adı güncellemesi)
    (13559, FERDI_ID, "BIRLESTIR_FERDI_SOYAD"),
    (13607, FERDI_ID, "BIRLESTIR_FERDI_SOYAD"),
    (13647, FERDI_ID, "BIRLESTIR_FERDI_SOYAD"),
    # İstatistik puan kayması -> Başkent Yüzme SK
    (26275, 1465, "BIRLESTIR_KURTARMA"),
    # Doğum yılı kaymalı 2009/2010 PDF kulüpleri + 1954 Hendek
    (14263, 13395, "BIRLESTIR_YIL_KAYMASI"),  # 1995 ÇEVRE Spor Kulübü-İST. -> Çevre Spor
    (14265, 5930, "BIRLESTIR_YIL_KAYMASI"),   # 1995 TED ANKARA KOLEJLİLER -> Ted Ankara Kolejliler SK
    (14267, 13172, "BIRLESTIR_YIL_KAYMASI"),  # 1996 EDİRNE YÜZME İHT. -> Edirne Yüzme Kulübü
    (14268, 4166, "BIRLESTIR_YIL_KAYMASI"),   # 1995 KINALIADA SU S.-İST. -> Kınalıada Su SK
    (14269, 2616, "BIRLESTIR_YIL_KAYMASI"),   # 1995 FMV IŞIK-İSTANBUL -> Fmv Işık SK
    (14271, 2177, "BIRLESTIR_YIL_KAYMASI"),   # 1995 ENKA-İSTANBUL -> ENKA Spor Kulübü
    (14633, 2177, "BIRLESTIR_YIL_KAYMASI"),   # 1997 ENKA İSTANBUL -> ENKA Spor Kulübü
    (14272, 13487, "BIRLESTIR_YIL_KAYMASI"),  # 1996 ÖRNEK KOLEJİ-BURSA -> Örnek Koleji - Bursa
    (26052, 208, "BIRLESTIR_HENDEK"),         # 1954 Hendek Spor Kulübü -> 1954 Hendekspor
]

DELETE_FAKE_IDS = [
    26264, 26267,
    11781, 11787, 11788,
    25834,
    26109, 26110, 26111, 26112, 26113, 26114, 26115, 26176,
    26229,
]

SURNAME_FIXES = [
    (130485, "Serra Tok"),
    (130563, "Sera Tok"),
    (130534, "Hasan Alp"),
    (130561, "Uyga Efe"),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, il, toplam_yaris_sayisi FROM kulupler"
        ).fetchall()
    }

    rows_out = []
    for src_id, dst_id, islem in MERGE_MAP:
        if src_id not in clubs or dst_id not in clubs:
            continue
        s, d = clubs[src_id], clubs[dst_id]
        rows_out.append({
            "id": src_id,
            "kulup_adi": s["kulup_adi"],
            "il": s["il"] or "",
            "islem": islem,
            "hedef_id": dst_id,
            "hedef_ad": d["kulup_adi"],
        })

    for cid in DELETE_FAKE_IDS:
        if cid not in clubs:
            continue
        c = clubs[cid]
        rows_out.append({
            "id": cid,
            "kulup_adi": c["kulup_adi"],
            "il": c["il"] or "",
            "islem": "SIL_SAHTE_KAYIT",
            "hedef_id": "",
            "hedef_ad": "",
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_6_b_sahte_parsing_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "kulup_adi", "il", "islem", "hedef_id", "hedef_ad"],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islenecek kulup: {len(rows_out)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            # 1) Soyad düzeltmeleri
            for sid, new_name in SURNAME_FIXES:
                cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (new_name, sid))

            # 2) Birleştirmeler
            for src_id, dst_id, _ in MERGE_MAP:
                if src_id in clubs and dst_id in clubs:
                    merge_club(cur, src_id, dst_id)

            # 3) Sahte kayıtların silinmesi (önce yaris_sonuclari + tarihçe, sonra yetim sporcular + kulüp)
            touched_athletes = set()
            for cid in DELETE_FAKE_IDS:
                if cid not in clubs:
                    continue
                for r in cur.execute("SELECT DISTINCT sporcu_id FROM yaris_sonuclari WHERE kulup_id = ?", (cid,)).fetchall():
                    if r[0]:
                        touched_athletes.add(r[0])
                for r in cur.execute("SELECT id FROM sporcular WHERE birincil_kulup_id = ?", (cid,)).fetchall():
                    touched_athletes.add(r[0])
                cur.execute("DELETE FROM yaris_sonuclari WHERE kulup_id = ?", (cid,))
                cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id = ?", (cid,))
                cur.execute("UPDATE sporcular SET birincil_kulup_id = NULL WHERE birincil_kulup_id = ?", (cid,))
                cur.execute("DELETE FROM kulupler WHERE id = ?", (cid,))

            for sid in touched_athletes:
                rem = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,)).fetchone()[0]
                if rem == 0:
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcular WHERE id = ?", (sid,))

            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
