# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.11: Kulup / Okul Adi Tasiyan sporcular Kayitlarinin Temizlenmesi

Kapsam (`cinsiyet != 'Takim'` ve `Maskeli sporcu` haric, kulup/okul anahtar kelimeli 73 kayit):
1. TAKIM_ISARETLE: Bayrak / takim yarisi oldugu ham_satir ile dogrulanan kulup/okul kayitlarinin
   `cinsiyet = 'Takım'` olarak isaretlenmesi (57 kayit).
   (123533 'Bodrum Yüzme Ihtisas' kaydinin 2 bireysel yarisi 24922'ye aktarilip kalan 1 bayrak yarisi Takim yapilir.)
2. HAM_SATIR_AYRISTIR_VE_BIRLESTIR: Kulup/okul adi altinda kalmis bireysel sporcu yarislarinin
   gercek sporcularina aktarilmasi veya yeniden adlandirilmasi:
   - 143395 'Sakarya Ferdi' (3 yaris) -> 141042 'Cansu Selestina BEYHAN'
   - 152807 'Metehan KacmazYuzme Ihtisas' (5 yaris) -> 47360 'Rüzgar Berk ANAKIZ'
   - 123533 'Bodrum Yüzme Ihtisas' (2 bireysel yaris) -> 24922 'Eymen Poyraz AKANDERE'
   - 149087 'Ataturk Ortaokulu' (1 yaris) -> 137 'Elif KÜÇÜKBAĞRIAÇIK'
   - 153688 'Ayka YetenekSpor Kulubu' (1 yaris) -> 154760 'Ates AKIN'
   - 155697 'Toptepe Ilkokulu' (1 yaris) -> 171016 'Sila KARATAS'
   - 155746 'MILLI Egitim Vakfi Illkokulu': 1769609 -> 171167 'Zeynep ANIL', 1769778 -> 169927 'Elif Ada SARI'
   - 155777 'Atakent Ilkokulu' (2 yaris) -> 171085 'Ilteris Goktug YILDIZ'
   - 155838 'Malazgirt Ilkokulu': 1769720 -> 169928 'Hazel BAYRAK', 1769976 -> 171287 'Eylul Miray BAYRAM', 1769977 -> 171274 'Sevim Duru KESGİN'
   - 155323 'Anadolu GelisimOkullari' -> ad duzeltme: 'Elif Mira AFŞARLI'
   - 157780 'Anabilim Spor Kulubi' -> ad duzeltme: 'M. KARAASLAN'
3. FERDI_EKI_TEMIZLE:
   - 130826 'Burçak Tümay Pekel FERDİ-İZMİR' -> 130729 'Burçak Tümay PEKEL'
   - 151576 'Ipek Belinay Ferdi NAZLI' -> 24822 'İpek Belinay NAZLI'
   - 151667 'Busra Ferdi SELAM' -> 28286 'Büşra SELAM'
   - 151595 'Omer Ferdi KILIC' -> ad duzeltme: 'Ömer KILIÇ'

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

KW_KULUP = re.compile(
    r"\b(kulübü|kulubu|kulup|spor|yüzme|yuzme|koleji|kolejliler|lisesi|ortaokulu|ilkokulu|"
    r"üniversitesi|universitesi|belediyesi|belediye|ihtisas|akademi|gençlik|genclik|ferdi|"
    r"takım|takim|karma|okulları|okullari|anadolu|fen lisesi|vakfı|vakfi)\b",
    re.IGNORECASE,
)

# Dogrudan mevcut ana sporcusuna birlestirilecek tekil kayitlar (src_id -> dst_id)
DIRECT_MERGES = {
    143395: (141042, "Sakarya Ferdi -> Cansu Selestina BEYHAN (2006)"),
    152807: (47360, "Metehan KacmazYuzme Ihtisas -> Rüzgar Berk ANAKIZ (2016)"),
    149087: (137, "Ataturk Ortaokulu -> Elif KÜÇÜKBAĞRIAÇIK (2015)"),
    153688: (154760, "Ayka YetenekSpor Kulubu -> Ates AKIN (2017)"),
    155697: (171016, "Toptepe Ilkokulu -> Sila KARATAS"),
    155777: (171085, "Atakent Ilkokulu -> Ilteris Goktug YILDIZ"),
    130826: (130729, "Burçak Tümay Pekel FERDİ-İZMİR -> Burçak Tümay PEKEL"),
    151576: (24822, "Ipek Belinay Ferdi NAZLI -> İpek Belinay NAZLI (2014)"),
    151667: (28286, "Busra Ferdi SELAM -> Büşra SELAM (2015)"),
}

# Icinde birden fazla sporcu (veya sporcu + takim) barindiran satir bazli aktarimlar
# src_id -> list of (yaris_id, dst_sporcu_id, aciklama)
ROW_SPLITS = {
    123533: [
        (1342483, 24922, "Bodrum Yüzme Ihtisas (bireysel) -> Eymen Poyraz AKANDERE"),
        (1342541, 24922, "Bodrum Yüzme Ihtisas (bireysel) -> Eymen Poyraz AKANDERE"),
    ],
    155746: [
        (1769609, 171167, "MILLI Egitim Vakfi Illkokulu -> Zeynep ANIL"),
        (1769778, 169927, "MILLI Egitim Vakfi Illkokulu -> Elif Ada SARI"),
    ],
    155838: [
        (1769720, 169928, "Malazgirt Ilkokulu -> Hazel BAYRAK"),
        (1769976, 171287, "Malazgirt Ilkokulu -> Eylul Miray BAYRAM"),
        (1769977, 171274, "Malazgirt Ilkokulu -> Sevim Duru KESGİN"),
    ],
}

# Sadece ad duzeltmesi yapilacak kayitlar
RENAMES = {
    155323: ("Elif Mira AFŞARLI", "Anadolu GelisimOkullari -> ham_satir'dan ad kurtarma"),
    157780: ("M. KARAASLAN", "Anabilim Spor Kulubi -> ham_satir'dan ad kurtarma"),
    151595: ("Ömer KILIÇ", "Omer Ferdi KILIC -> Ferdi kulup sizintisi temizligi"),
}

# Dokunulmayacak gercek adlar
SKIP_IDS = {159524}  # Ferdi KURTOĞLU


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id
        FROM sporcular
        WHERE COALESCE(cinsiyet, '') != 'Takım'
          AND sporcu_adi NOT LIKE 'Maskeli%'
        ORDER BY id
        """
    ).fetchall()

    actions = []
    counts = {
        "TAKIM_ISARETLE": 0,
        "BIRLESTIR": 0,
        "SATIR_AKTAR_VE_SIL": 0,
        "SATIR_AKTAR_VE_TAKIM": 0,
        "AD_DUZELT": 0,
        "ATLA": 0,
    }

    for r in rows:
        sid = r["id"]
        ad = r["sporcu_adi"] or ""
        if not KW_KULUP.search(ad):
            continue

        if sid in SKIP_IDS:
            counts["ATLA"] += 1
            actions.append({
                "sporcu_id": sid,
                "islem": "ATLA",
                "eski_ad": ad,
                "yeni_ad": ad,
                "eski_cinsiyet": r["cinsiyet"] or "",
                "yeni_cinsiyet": r["cinsiyet"] or "",
                "hedef_id": "",
                "detay": "Gercek sporcu adi (Ferdi KURTOĞLU)",
            })
            continue

        if sid in DIRECT_MERGES:
            dst_id, desc = DIRECT_MERGES[sid]
            dst = conn.execute("SELECT sporcu_adi, cinsiyet FROM sporcular WHERE id=?", (dst_id,)).fetchone()
            if not dst:
                raise RuntimeError(f"Hedef sporcu bulunamadi: {dst_id}")
            counts["BIRLESTIR"] += 1
            actions.append({
                "sporcu_id": sid,
                "islem": "BIRLESTIR",
                "eski_ad": ad,
                "yeni_ad": dst["sporcu_adi"],
                "eski_cinsiyet": r["cinsiyet"] or "",
                "yeni_cinsiyet": dst["cinsiyet"] or "",
                "hedef_id": dst_id,
                "detay": desc,
            })
            if args.apply:
                merge_athlete(conn, sid, dst_id)
            continue

        if sid in ROW_SPLITS:
            splits = ROW_SPLITS[sid]
            total_ys = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id=?", (sid,)).fetchone()[0]
            if args.apply:
                for yid, dst_id, _ in splits:
                    conn.execute("UPDATE yaris_sonuclari SET sporcu_id=? WHERE id=? AND sporcu_id=?", (dst_id, yid, sid))
            if len(splits) == total_ys:
                counts["SATIR_AKTAR_VE_SIL"] += 1
                if args.apply:
                    conn.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id=?", (sid,))
                    conn.execute("DELETE FROM sporcular WHERE id=?", (sid,))
                islem = "SATIR_AKTAR_VE_SIL"
                yeni_cins = ""
            else:
                # Kalan yarisi Takim yap (123533 Bodrum Yuzme Ihtisas)
                counts["SATIR_AKTAR_VE_TAKIM"] += 1
                if args.apply:
                    conn.execute("UPDATE sporcular SET cinsiyet='Takım' WHERE id=?", (sid,))
                islem = "SATIR_AKTAR_VE_TAKIM"
                yeni_cins = "Takım"

            actions.append({
                "sporcu_id": sid,
                "islem": islem,
                "eski_ad": ad,
                "yeni_ad": ad if yeni_cins else "(silindi)",
                "eski_cinsiyet": r["cinsiyet"] or "",
                "yeni_cinsiyet": yeni_cins,
                "hedef_id": ",".join(str(x[1]) for x in splits),
                "detay": "; ".join(x[2] for x in splits),
            })
            continue

        if sid in RENAMES:
            yeni_ad, desc = RENAMES[sid]
            counts["AD_DUZELT"] += 1
            actions.append({
                "sporcu_id": sid,
                "islem": "AD_DUZELT",
                "eski_ad": ad,
                "yeni_ad": yeni_ad,
                "eski_cinsiyet": r["cinsiyet"] or "",
                "yeni_cinsiyet": r["cinsiyet"] or "",
                "hedef_id": sid,
                "detay": desc,
            })
            if args.apply:
                conn.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (yeni_ad, sid))
            continue

        # Kalan tum kulup/okul adlari -> Takım
        counts["TAKIM_ISARETLE"] += 1
        actions.append({
            "sporcu_id": sid,
            "islem": "TAKIM_ISARETLE",
            "eski_ad": ad,
            "yeni_ad": ad,
            "eski_cinsiyet": r["cinsiyet"] or "",
            "yeni_cinsiyet": "Takım",
            "hedef_id": sid,
            "detay": "Kulup/okul bayrak takimi cinsiyet='Takım'",
        })
        if args.apply:
            conn.execute("UPDATE sporcular SET cinsiyet='Takım' WHERE id=?", (sid,))

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_11_kulup_adli_uygulanan.csv" if args.apply else "faz2_adim2_2_11_kulup_adli_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["sporcu_id", "islem", "eski_ad", "yeni_ad", "eski_cinsiyet", "yeni_cinsiyet", "hedef_id", "detay"],
        )
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print("Islem dagilimi:", counts)
    print(f"Toplam taranan: {len(actions)} | Mevcut sporcular sayisi: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
