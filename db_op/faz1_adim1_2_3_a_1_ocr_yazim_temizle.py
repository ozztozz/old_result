"""Faz 1 - Adım 1.2.3.a.1: OCR harf bozuklukları ve yanlış noktasız 'ı'->'i' hatalarının temizlenmesi.

Kapsam:
- 'Kulübü' bozuklukları: Kulubi, Klubu, Kulub, Kulubui, Kulibu (yabancı Klub/klubi hariç)
- Okul/kurum/genel OCR hataları: lkokulu, llokulu, Lkokulu, İkokulu, Işkokulu, Iltokulu, ilkokulu, Ilkokulu,
  Ortaokuluı, Ortaokult, Ortakulu, Ortokulu, Ortakokulu, Ortaoklu, Ortaokuku, Ortraokulu, Ortaolkulu,
  Okullları, Okuları, Okuılları, Kolaeji, Kıleji, Anadulu, Anadoşu, Anadoli, Anadoulu, Anadolt,
  Ünversitesi, Bellediye, Meseki, Tekniki, Teknink, Teknloji, Cumhurriyet, Hatipm, Hatir, lmam,
  Genglik, Geçlik, Yizme, Kampisi, Ayıptap, Nilüfet, Ertugul, Ilkoğretm, İlkoğretm, Huzurm,
  YUeZME/DUeNYASI/UeNI.
- Yanlış noktasız 'ı' (\u0131) ile yazılmış 'i' hataları (Lısesı->Lisesi, Kolejı->Koleji, Akademı->Akademi,
  Hatıp->Hatip, Cumhurıyet->Cumhuriyet, Dernegı->Derneği, Bılge->Bilge, Bılgı->Bilgi, Bılgılı->Bilgili,
  Bılfen->Bilfen, Bılımlerı->Bilimleri, Merzıfon->Merzifon, Gazı->Gazi, Danısment->Danişment,
  Vezırkopru->Vezirköprü, İzmır->İzmir, İhtısas->İhtisas, Beledıyespor->Belediyespor, İlkokulı/u->İlkokulu,
  İlkogretım->İlköğretim, Nısan->Nisan, Emın->Emin, Kamıl->Kamil, Demırel->Demirel, Nazmıye->Nazmiye,
  Zarıfoglu->Zarifoğlu, Zıyapasa->Ziyapaşa, Cahıt->Cahit, Sehıt->Şehit, Halıl->Halil, Pılot->Pilot,
  Barıs->Barış, Saır->Şair, Nedım->Nedim, Selahhattın->Selahattin, Eyyubı->Eyyubi, Nılufer->Nilüfer,
  İngılız->İngiliz, Kolejlerı->Kolejleri, Fınal->Final, İk->İlk, İsíkkent->Işıkkent, Teknolojı->Teknoloji,
  Swımmıng->Swimming, Academıc->Academic, Atletıcs->Athletics, Athletıcs->Athletics, Tıme->Time,
  İnternatıonal->International, Prımary->Primary, Vıp->Vip vb.).
- Hariç tutulanlar: '*' maskeli kayıtlar, yabancı kulüpler (1.2.9) ve 1.2.6.b sahte/DSQ kayıtları.

Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez, CSV raporu üretir.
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

# Yabancı kulüpler (1.2.9) ve 1.2.6.b sahte kayıtlar hariç tutulur
EXCLUDE_IDS = {
    1203, 3079, 4759, 4899, 8840, 15102, 15105, 16156,
    23406, 23596, 23608, 23638, 23648, 23886, 23896, 23949, 24149, 24216,
    26264, 26267,
}

# Tam eşleşmeli kelime düzeltme sözlüğü (token içi noktalama hariç)
TOKEN_FIX_MAP = {
    # Kulübü varyasyonları (ASCII 'Kulubu' 1.2.3.a.2'de ele alınır; burada OCR hataları)
    "Kulubi": "Kulübü",
    "Klubu": "Kulübü",
    "Kulub": "Kulübü",
    "Kulubui": "Kulübü",
    "Kulibu": "Kulübü",
    "Spork": "Spor Kulübü",

    # İlkokulu / Ortaokulu / Okulları / Lisesi / Koleji OCR hataları
    "lkokulu": "İlkokulu",
    "llokulu": "İlkokulu",
    "Lkokulu": "İlkokulu",
    "İkokulu": "İlkokulu",
    "Işkokulu": "İlkokulu",
    "Iltokulu": "İlkokulu",
    "ilkokulu": "İlkokulu",
    "Ilkokulu": "İlkokulu",
    "İlkokulı": "İlkokulu",
    "İlkokulıu": "İlkokulu",
    "İlkokt": "İlkokulu",
    "İlkogretım": "İlköğretim",
    "Ilkoğretm": "İlköğretim",
    "İlkoğretm": "İlköğretim",
    "Ortaokuluı": "Ortaokulu",
    "Ortaokult": "Ortaokulu",
    "Ortakulu": "Ortaokulu",
    "Ortokulu": "Ortaokulu",
    "Ortakokulu": "Ortaokulu",
    "Ortaoklu": "Ortaokulu",
    "Ortaokuku": "Ortaokulu",
    "Ortraokulu": "Ortaokulu",
    "Ortaolkulu": "Ortaokulu",
    "Okullları": "Okulları",
    "Okuları": "Okulları",
    "Okuılları": "Okulları",
    "Kolejı": "Koleji",
    "Kolejlerı": "Kolejleri",
    "Kolaeji": "Koleji",
    "Kıleji": "Koleji",
    "Lısesı": "Lisesi",
    "Lıselerı": "Liseleri",

    # Anadolu / Akademi / Üniversite / Belediye / Mesleki / Teknik / Cumhuriyet / Hatip / İmam / Gençlik / Yüzme / Kampüs
    "Anadulu": "Anadolu",
    "Anadoşu": "Anadolu",
    "Anadoli": "Anadolu",
    "Anadoulu": "Anadolu",
    "Anadolt": "Anadolu",
    "Akademı": "Akademi",
    "Akader": "Akademisi",
    "Ünversitesi": "Üniversitesi",
    "UeNI": "Üni",
    "Bellediye": "Belediye",
    "Beledıyespor": "Belediyespor",
    "Meseki": "Mesleki",
    "Tekniki": "Teknik",
    "Teknink": "Teknik",
    "Teknloji": "Teknoloji",
    "Teknolojı": "Teknoloji",
    "Cumhurriyet": "Cumhuriyet",
    "Cumhurıyet": "Cumhuriyet",
    "Hatıp": "Hatip",
    "Hatir": "Hatip",
    "Hatipm": "Hatip",
    "lmam": "İmam",
    "Genglik": "Gençlik",
    "Geçlik": "Gençlik",
    "Yizme": "Yüzme",
    "Yuezme": "Yüzme",
    "YUeZME": "Yüzme",
    "DUeNYASI": "Dünyası",
    "EYLUeL": "Eylül",
    "UeNI": "Üni",
    "Ueni": "Üni",
    "Uen": "Ün",
    "Goelcuek": "Gölcük",
    "Kuluebue": "Kulübü",
    "Kulue": "Kulübü",
    "Oezel": "Özel",
    "Koeyue": "Köyü",
    "Yueregirspor": "Yüreğirspor",
    "Boelge": "Bölge",
    "Konuent": "Konutkent",
    "Ihitsas": "İhtisas",
    "Ihami": "İlhami",
    "Kampisi": "Kampüsü",
    "Dernegı": "Derneği",
    "Huzurm": "Huzurum",
    "Ayıptap": "Ayıntap",
    "Nilüfet": "Nilüfer",
    "Ertugul": "Ertuğrul",
    "İhtısas": "İhtisas",
    "İzmır": "İzmir",

    # Yanlış noktasız 'ı' -> 'i' özel/okul isimleri ve İngilizce kelimeler
    "Bılge": "Bilge",
    "Bılgı": "Bilgi",
    "Bılgılı": "Bilgili",
    "Bılfen": "Bilfen",
    "Bılımlerı": "Bilimleri",
    "Merzıfon": "Merzifon",
    "Gazı": "Gazi",
    "Danısment": "Danişment",
    "Vezırkopru": "Vezirköprü",
    "Macıt": "Macit",
    "Valı": "Vali",
    "Huseyın": "Hüseyin",
    "Kocaelı": "Kocaeli",
    "Canık": "Canik",
    "Nısan": "Nisan",
    "Emın": "Emin",
    "Kamıl": "Kamil",
    "Demırel": "Demirel",
    "Nazmı": "Nazmi",
    "Nazmıye": "Nazmiye",
    "Zarıfoglu": "Zarifoğlu",
    "Zıyapasa": "Ziyapaşa",
    "Cahıt": "Cahit",
    "Sehıt": "Şehit",
    "Halıl": "Halil",
    "Pılot": "Pilot",
    "Barıs": "Barış",
    "Saır": "Şair",
    "Nedım": "Nedim",
    "Selahhattın": "Selahattin",
    "Eyyubı": "Eyyubi",
    "Nılufer": "Nilüfer",
    "İngılız": "İngiliz",
    "Fınal": "Final",
    "İsıkkent": "Işıkkent",
    "Inkılap": "İnkılap",
    "Metın": "Metin",
    "Genclerın": "Gençlerin",
    "Bahcesehır": "Bahçeşehir",
    "Suphı": "Suphi",
    "İyık": "İYİK",
    "Swımmıng": "Swimming",
    "Academıc": "Academic",
    "Atletıcs": "Athletics",
    "Athletıcs": "Athletics",
    "Tıme": "Time",
    "İnternatıonal": "International",
    "Prımary": "Primary",
    "Vıp": "Vip",
}


# Farklı illerdeki aynı adlı genel okulları il etiketiyle ayıran istisnalar (id -> hedef ad)
ID_OVERRIDES = {
    217: "23 Nisan Ortaokulu - Samsun",
    1053: "Atatürk Anadolu Lisesi - Çorum",
    14702: "Bursa Yüzme Dünyası",
    14703: "İzmir 9 Eylül Üni.",
    14720: "İst. Denizkızı Yüzme",
    21959: "29 Ekim İlkokulu - Samsun",
}


def fix_ocr_typos(name: str, cid: int | None = None) -> str:
    if cid in ID_OVERRIDES:
        return ID_OVERRIDES[cid]
    parts = re.split(r"(\s+|[-/(),.])", name)
    out = []
    for p in parts:
        if not p or re.fullmatch(r"\s+|[-/(),.]", p):
            out.append(p)
        else:
            out.append(TOKEN_FIX_MAP.get(p, p))
    res = "".join(out)
    return re.sub(r"\s+", " ", res).strip()


def analyze(cur):
    rows = cur.execute("""
        SELECT k.id, k.kulup_adi, k.il,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        ORDER BY k.id
    """).fetchall()

    name_to_id = {r[1]: r[0] for r in rows}
    planned = []
    new_name_first_id = {}

    for cid, old_name, il, ys_cnt, sp_cnt, tr_cnt in rows:
        if "*" in old_name or cid in EXCLUDE_IDS:
            continue
        new_name = fix_ocr_typos(old_name, cid)
        if new_name == old_name:
            continue

        existing_id = name_to_id.get(new_name)
        if existing_id and existing_id != cid:
            action = "BIRLESTIR_MEVCUT_ILE"
            target_id = existing_id
        elif new_name in new_name_first_id:
            action = "BIRLESTIR_GRUP_ICI"
            target_id = new_name_first_id[new_name]
        else:
            action = "ISIM_GUNCELLE"
            target_id = None
            new_name_first_id[new_name] = cid

        planned.append((cid, old_name, new_name, il or "", action, target_id, ys_cnt, sp_cnt, tr_cnt))

    return planned


def main():
    parser = argparse.ArgumentParser(description="Adım 1.2.3.a.1: OCR yazım hataları temizliği.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        planned = analyze(cur)
        conn.close()

        out_csv = REPORT_DIR / "faz1_adim1_2_3_a_1_ocr_yazim_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "mevcut_kulup_adi", "yeni_kulup_adi", "il", "islem", "hedef_id", "ys_cnt", "sp_cnt", "tr_cnt"])
            writer.writerows(planned)

        counts = {}
        for p in planned:
            counts[p[4]] = counts.get(p[4], 0) + 1

        print("[DRY-RUN] Veritabanında değişiklik yapılmadı.")
        print(f"[DRY-RUN] İşlenecek OCR yazım hatalı kulüp: {len(planned)}")
        for k, v in counts.items():
            print(f"  - {k}: {v}")

        merges = [x for x in planned if x[4] != "ISIM_GUNCELLE"]
        if merges:
            print(f"\nBirleşecek kayıtlar ({len(merges)}):")
            for p in merges:
                print(f"  id={p[0]:6d} ({p[3]}) -> hedef={p[5]:6d} | {p[1]!r} -> {p[2]!r} (ys={p[6]})")

        print("\nÖrnek güncellemeler (ilk 30):")
        for p in [x for x in planned if x[4] == "ISIM_GUNCELLE"][:30]:
            print(f"  id={p[0]:6d} ({p[3]}) | {p[1]!r} -> {p[2]!r} (ys={p[6]})")

        print(f"\n[DRY-RUN] Rapor dosyası: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        planned = analyze(cur)
        applied_rows = []
        for cid, old_name, new_name, il, action, target_id, ys_cnt, sp_cnt, tr_cnt in planned:
            if action == "ISIM_GUNCELLE":
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
                applied_rows.append((cid, old_name, new_name, il, "GUNCELLENDI", None, ys_cnt, sp_cnt, tr_cnt))
            else:
                merge_club(cur, cid, target_id)
                applied_rows.append((cid, old_name, new_name, il, "BIRLESTIRILDI", target_id, ys_cnt, sp_cnt, tr_cnt))
        conn.commit()

        out_csv = REPORT_DIR / "faz1_adim1_2_3_a_1_ocr_yazim_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "il", "islem", "hedef_id", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
            writer.writerows(applied_rows)

        remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()
        print(f"[APPLY] İşlenen toplam kayıt: {len(applied_rows)}")
        print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
        print(f"[APPLY] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
