# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.3.a: Kalan DNF/DSQ Metinleri + Ue/Oe ve Boşluklu 'i ' OCR Düzeltmeleri

Kapsam:
1. SIL_DNF_METIN: 'metrede', 'mt yarışı', 'yarışı' vb. ham_satir'ında sporcu adı olmayan
   kalan 24 sahte DNF/DSQ kaydını (123 yaris_sonuclari satırıyla birlikte) siler.
2. OCR_UE_OE: Büyük harf bağlamında 'Ue' -> 'Ü', 'Oe' -> 'Ö' dönüşümü (~140 kayıt).
3. OCR_I_BOSLUK: Ünsüzle biten büyük harf bloğu + 'i ' + büyük harf devamını birleştirip
   'i' -> 'İ' yapar (ör. 'Bi LGiN' -> 'BİLGİN', 'DEMi RTAS' -> 'DEMİRTAŞ').

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

DNF_METIN_RE = re.compile(
    r"\bmetrede\b|\bmetreden\b|\byasrışı\b|\byarışı\b|\bmt\b.*\byarış|\bm'de\s+yarışı\b",
    re.IGNORECASE,
)

# Büyük harf bağlamında Ue -> Ü, Oe -> Ö (ör. DENIZ TUeRKES, OeYKUe CEBELI)
UE_RE = re.compile(r"(?<=[A-ZÇĞİÖŞÜ])Ue|Ue(?=[A-ZÇĞİÖŞÜ])")
OE_RE = re.compile(r"(?<=[A-ZÇĞİÖŞÜ])Oe|Oe(?=[A-ZÇĞİÖŞÜ])")

# Ünsüz + 'i ' + en az 2 büyük harf (Ai/Ei gibi baş harf kısaltmalarını hariç tutar)
I_SPACE_RE = re.compile(
    r"\b([A-ZÇĞİÖŞÜ]{0,5}[BCDFGHJKLMNPRSŞTVYZÇĞŞ])i ([A-ZÇĞİÖŞÜ]{2,})"
)


def fix_ocr_name(name: str) -> str:
    s = UE_RE.sub("Ü", name)
    s = OE_RE.sub("Ö", s)
    # Zincirleme 'i ' kırılmaları için döngüyle uygula (ör. 'Ci FTCi' -> 'ÇİFTCİ')
    prev = None
    while prev != s:
        prev = s
        s = I_SPACE_RE.sub(r"\1İ\2", s)
    return s


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"
    ).fetchall()

    actions = []
    for r in rows:
        sid = r["id"]
        name = r["sporcu_adi"] or ""
        if not name or name.startswith("Maskeli sporcu"):
            continue

        if DNF_METIN_RE.search(name):
            ys_cnt = conn.execute(
                "SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,)
            ).fetchone()[0]
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": "",
                "dogum_yili": r["dogum_yili"] or "",
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "SIL_DNF_METIN",
                "detay": f"ys={ys_cnt}",
            })
            continue

        new_name = fix_ocr_name(name)
        if new_name != name:
            tags = []
            if UE_RE.search(name) or OE_RE.search(name):
                tags.append("OCR_UE_OE")
            if I_SPACE_RE.search(name):
                tags.append("OCR_I_BOSLUK")
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": new_name,
                "dogum_yili": r["dogum_yili"] or "",
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "+".join(tags) if tags else "OCR_DUZELT",
                "detay": "",
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_3_a_ocr_dsq_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "dogum_yili", "cinsiyet", "islem", "detay"],
        )
        w.writeheader()
        w.writerows(actions)

    sil_cnt = sum(1 for a in actions if a["islem"] == "SIL_DNF_METIN")
    ocr_cnt = len(actions) - sil_cnt
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (SIL_DNF_METIN: {sil_cnt}, OCR_DUZELT: {ocr_cnt})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                sid = a["id"]
                if a["islem"] == "SIL_DNF_METIN":
                    cur.execute("DELETE FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcular WHERE id = ?", (sid,))
                else:
                    cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["yeni_ad"], sid))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
