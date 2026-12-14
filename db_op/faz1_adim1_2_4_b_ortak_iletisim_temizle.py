# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.b (Katman B): Ortak İletişim Bilgisiyle Doğrulanmış Mükerrer Birleştirme

Ortak telefon, instagram veya web_sitesi paylaşan kulüpler arasından ortak antrenör/il
temsilcisi telefonu ve okul-kulüp ayrımı elenerek yalnızca kesin aynı kulüp olduğu
doğrulanan çiftleri birleştirir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

# Doğrulanmış aynı-kulüp çiftleri: (kaynak_id, hedef_id, neden)
VERIFIED_PAIRS = [
    # AYNI_KOK + Ortak İletişim
    (9800, 1095, "AYNI_KOK+telefon (Atletik Sporcu Eğitim Merkezi)"),
    (18474, 1699, "AYNI_KOK+telefon (Bursa Büyükşehir Belediyespor)"),
    (16718, 3589, "AYNI_KOK+instagram (İzmir Yüzme Triatlon)"),
    (18923, 4599, "AYNI_KOK+instagram (Mika Su Sporları)"),
    (5004, 5003, "AYNI_KOK+instagram (Ordu Kuzey Spor)"),
    (8847, 5389, "AYNI_KOK+instagram (Sakarya Yıldızlar Su Sporları)"),
    (22157, 5631, "AYNI_KOK+instagram (Sivas Yüzme Akademi)"),
    (3977, 3983, "AYNI_KOK+telefon (Kocaeli Yüzme)"),
    (18947, 3678, "AYNI_KOK+telefon (Kadıköy Su Sporları)"),
    (4148, 4149, "AYNI_KOK+telefon (Kütahya Ülkü Spor)"),
    (16559, 4398, "AYNI_KOK+telefon (Marmaris Yıldızları)"),
    (4862, 4865, "AYNI_KOK+telefon (Nilüfer Belediyespor)"),
    (12046, 6451, "AYNI_KOK+telefon (Yalova Derinn77)"),
    (766, 765, "AYNI_KOK+instagram (Anatolya Su Sporları)"),
    (19340, 1434, "AYNI_KOK+instagram (Bayrampaşa Demir)"),
    (2829, 2830, "AYNI_KOK+instagram (Giresun Şahin Spor)"),

    # Kesik / Varyasyon + Ortak İletişim
    (18410, 4317, "kesik+instagram (Manavgat Belediye Spor Kulübü)"),
    (20792, 1097, "kesik+instagram (Atletik Yüzme Ve Sualtı)"),
    (16296, 5416, "yazım+telefon (Samsun DSİ)"),
    (20862, 6252, "kesik+web_sitesi (Terakki Tepeören Ortaokulu)"),
    (21325, 6252, "kesik+web_sitesi (Terakki Tepeören Ortaokulu)"),
    (22296, 1990, "kesik+web_sitesi (Denizli GSİM)"),
    (18865, 2380, "kesik+instagram (Erzurum GSİM)"),
    (4284, 4288, "kesik+telefon (Malatya GSİM)"),
    (17473, 4356, "kesik+telefon (Afyonkarahisar Maraşal)"),
    (12864, 6451, "kısaltma+telefon (Yalova Derinn77)"),
    (848, 849, "unvan+telefon (Ankara Yüzme Akademisi)"),
    (9711, 1044, "sıra+telefon (Atakent Yalova)"),
    (16251, 1088, "unvan+telefon (Ankara Atlas)"),
    (1178, 1179, "unvan+telefon (Aykon)"),
    (1964, 1966, "unvan+telefon (Denizkızı)"),
    (2083, 8808, "unvan+telefon (Dinamik Nesiller)"),
    (12133, 2140, "unvan+telefon (Dönence Eğitim)"),
    (3565, 2661, "unvan+telefon (Fırtına Swimming)"),
    (2763, 2764, "unvan+telefon (Gebze Su Sporları)"),
    (3985, 6625, "sıra+telefon (Kocaeli Yıldızlar)"),
    (5035, 5036, "unvan+telefon (Orka)"),
    (5248, 5247, "unvan+telefon (Reka)"),
    (5366, 5369, "unvan+telefon (Sakarya Atlantis)"),
    (5466, 5465, "unvan+telefon (Sarar)"),
    (5534, 5535, "unvan+telefon (Seviye Okulları)"),
    (6136, 6135, "unvan+telefon (Trabzon Arena)"),
    (12448, 19362, "şube eki+telefon (Simurg)"),
    (755, 3821, "il ön eki+instagram (Kayseri Anadolu Yıldızları)"),
    (870, 869, "unvan+instagram (Ankara Üniversitesi)"),
    (4944, 4538, "il ön eki+instagram (Mersin Okyanus)"),
    (5388, 5389, "unvan+instagram (Sakarya Yıldızlar)"),
    (6009, 9774, "unvan+instagram (Tekirdağ Ata Yüzme)"),
    (6781, 6780, "bitişik+instagram (Çaycuma)"),
    (12236, 3391, "marka+instagram (PYA / İstanbul Performans)"),
    (3392, 3391, "marka+instagram (PYA / İstanbul Performans)"),
    (8416, 3391, "marka+instagram (PYA / İstanbul Performans)"),
    (8323, 3391, "marka+web_sitesi (PYA / İstanbul Performans)"),
    (3342, 3182, "unvan+instagram (İBB Spor Kulübü)"),
    (3334, 3182, "kısaltma+telefon+instagram (İBB Spor Kulübü)"),
    (5038, 4937, "açılım+telefon (ODTÜ Spor Kulübü)"),
]

TARGET_RENAME_MAP = {}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    existing = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, il, toplam_yaris_sayisi FROM kulupler"
        ).fetchall()
    }

    report_rows = []
    for src_id, tgt_id, reason in VERIFIED_PAIRS:
        if src_id not in existing or tgt_id not in existing or src_id == tgt_id:
            continue
        s = existing[src_id]
        t = existing[tgt_id]
        report_rows.append({
            "id": src_id,
            "eski_ad": s["kulup_adi"],
            "il": s["il"] or "",
            "yaris_sayisi": s["toplam_yaris_sayisi"],
            "islem": "BIRLESTIR_ORTAK_ILETISIM",
            "hedef_id": tgt_id,
            "hedef_ad": TARGET_RENAME_MAP.get(tgt_id, t["kulup_adi"]),
            "hedef_il": t["il"] or "",
            "hedef_yaris_sayisi": t["toplam_yaris_sayisi"],
            "neden": reason,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_b_ortak_iletisim_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi", "islem",
                "hedef_id", "hedef_ad", "hedef_il", "hedef_yaris_sayisi", "neden",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirilecek kayit: {len(report_rows)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for rr in report_rows:
                merge_club(cur, rr["id"], rr["hedef_id"])
            for hid, clean_ad in TARGET_RENAME_MAP.items():
                if hid in existing:
                    cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (clean_ad, hid))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
