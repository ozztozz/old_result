"""Faz 1 - Adım 1.2.2.f: Bitişik kelimeler ve eksik boşlukların ayrılması.

Kapsam:
- Küçük harften hemen sonra büyük harf gelen ([a-zçğıöşü][A-ZÇĞİÖŞÜ]) bitişik kelime sınırları
  (ör. 'Ozel EtlikSinav AnadoluLisesi' -> 'Ozel Etlik Sinav Anadolu Lisesi',
   'Vali Metin İlyasaksoyO.O' -> 'Vali Metin İlyasaksoy O.O', 'GiresunSK.' -> 'Giresun SK.')
- Bitişik yazım sırasında 'l'/'İ' karışıklığı oluşmuş kalıplar
  (ör. 'Borsalstanbul' -> 'Borsa İstanbul', 'Anadolulmam' -> 'Anadolu İmam',
   'Yuzmelhtisas' -> 'Yüzme İhtisas', 'İstanbulltu' -> 'İstanbul İTÜ',
   'Ozelllkadim' -> 'Özel İlkadım', 'Bekirllhami' -> 'Bekir İlhami')
- Bitişik yazılmış bilinen tümü büyük/küçük/karma okul-kulüp kayıtları
  (ör. 'YENIBOSNADOGUSANAYIILKOKULU', 'EMLAKKONUTFUATSEZGINILKOKULU',
   'HAYDARALi YEVORTAOKULU', 'MILLIEgemenlikilkokulu', 'Ahmet Yeseviortaokulu',
   'Özel Atayurtilkokulu', 'Cumhuriyet Uni.Vakfı Özelmahir', 'İmamhatip' vb.)
- Hariç tutulanlar: '*' maskeli kayıtlar, 'NoStars' (yabancı kulüp),
  'Tokat GNÇ Ve SpR KLB' (kısaltma), 'YUeZME'/'DUeNYASI'/'UeNI.' ('Ue'->'Ü' 1.2.3.a).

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

# CamelCase split'e girmemesi gereken özel ID'ler
EXCLUDE_IDS = {
    6085,   # 'Tokat GNÇ Ve SpR KLB' (SpR kısaltma, iki kelime değil)
    14702,  # 'BURSA YUeZME DUeNYASI' ('Ue' = Ü, 1.2.3.a)
    14703,  # 'IZMIR 9 EYLUeL UeNI.' ('Ue' = Ü, 1.2.3.a)
    14720,  # 'IST. DENIZKIZI YUeZME' ('Ue' = Ü, 1.2.3.a)
    23433,  # 'NoStars' (yabancı master kulübü)
}

# Tam eşleşmeli özel bitişik düzeltmeler (tümü büyük/küçük/karma özel vakalar)
EXACT_OVERRIDES = {
    "YENIBOSNADOGUSANAYIILKOKULU": "Yenibosna Doğu Sanayi İlkokulu",
    "EMLAKKONUTFUATSEZGINILKOKULU": "Emlak Konut Fuat Sezgin İlkokulu",
    "MILLIEgemenlikilkokulu": "Milli Egemenlik İlkokulu",
    "MILLIEgitim Vakfi İlkokulu": "Milli Eğitim Vakfı İlkokulu",
    "HAYDARALi YEVORTAOKULU": "Haydar Aliyev Ortaokulu",
    "İELEV 125.YIL iLKOKULU": "İELEV 125. Yıl İlkokulu",
    "Kocaeli 50.Yılİ.Ö.O S.": "Kocaeli 50. Yıl İ.Ö.O S.",
    "LIVKoleji VadiKampusi": "LIV Koleji Vadi Kampusi",
    "LlV Koleji Vadi Kampusu": "LIV Koleji Vadi Kampusu",
    "Cumhuriyet Uni.Vakfı Özelmahir": "Cumhuriyet Uni.Vakfı Özel Mahir",
    "Ege Ihracatçıbirlikleri Ortaokulu": "Ege İhracatçı Birlikleri Ortaokulu",
    "Ahmet Yeseviortaokulu": "Ahmet Yesevi Ortaokulu - Diyarbakır",
    "Alemdağ İlkortaokulu": "Alemdağ İlk Ortaokulu",
    "Özel Atayurtilkokulu": "Özel Atayurt İlkokulu",
    "Yalova Halkeğitim Merkezi Açık Lise": "Yalova Halk Eğitim Merkezi Açık Lise",
    "Yönderkoleji": "Yönder Koleji - İstanbul",
    "Final AkademiOrtaokulu": "Final Akademi Ortaokulu - Antalya",
    "Gaziortaokulu K.Maraş 12 Şubat": "Gazi Ortaokulu K.Maraş 12 Şubat",
    "Ozelllkadim ZorluOrtaokulu": "Özel İlkadım Zorlu Ortaokulu",
    "Bekirllhami FatmaNedime CalpOrtaokulu": "Bekir İlhami Fatma Nedime Calp Ortaokulu",
    "Belediyeevleri l İmamHatip Ortaokulu": "Belediyeevleri İmam Hatip Ortaokulu",
    "Necla OrhanllkVeorta Okulu": "Necla Orhan İlk Ve Orta Okulu",
    "Canakkalelsik SporKulubui": "Çanakkale Işık Spor Kulubui",
    "Yildizkent BorsaIstanbul Ortaokul2500": "Yıldızkent Borsa İstanbul Ortaokul2500",
    "Yesilbayir Borsa lstanbul Mesleki VeTe": "Yesilbayir Borsa İstanbul Mesleki Ve Te",
    "Tavsanli BorsalstanbulAnadolu Lisesi": "Tavsanli Borsa İstanbul Anadolu Lisesi",
    "Tavsanli15 Temmuz SehitlerFen Lisesi": "Tavsanli 15 Temmuz Sehitler Fen Lisesi",
    "lstek KemalAtaturk Oki": "İstek Kemal Ataturk Oki",
    "Özel YirmiDokuz Mayıs Ferda Anadolu Lisesi": "Özel Yirmi Dokuz Mayıs Ferda Anadolu Lisesi",
}

# Bitişik yazılmış token içi kalıp düzeltmeleri (camelCase ayrımı öncesi)
PRE_REPLACEMENTS = [
    ("Borsalstanbul", "Borsa İstanbul"),
    ("BorsaIstanbul", "Borsa İstanbul"),
    ("Anadolulmam", "Anadolu İmam"),
    ("Yuzmelhtisas", "Yüzme İhtisas"),
    ("YizmeIhtisas", "Yizme İhtisas"),
    ("İstanbulltu", "İstanbul İTÜ"),
    ("Sehit llhan", "Sehit İlhan"),
    ("llkadim", "İlkadım"),
    ("llkok", "İlkok"),
    ("llkogretim", "İlköğretim"),
    ("Veorta", "Ve Orta"),
    ("İmamhatip", "İmam Hatip"),
    ("Kemalilkokulu", "Kemal İlkokulu"),
    ("Tanerilkokulu", "Taner İlkokulu"),
    ("Akademisillkc", "Akademisi İlk"),
    ("Ayanoglu llkok", "Ayanoglu İlkok"),
    ("HakanTan llkokt", "Hakan Tan İlkokt"),
    ("Kulubui", "Kulübü"),
    ("Kulubiu", "Kulübü"),
    ("Lisesİ", "Lisesi"),
    ("Kastamonuilgaz", "Kastamonu Ilgaz"),
]


def split_concatenated(name: str) -> str:
    if name in EXACT_OVERRIDES:
        return EXACT_OVERRIDES[name]

    s = name
    for old_p, new_p in PRE_REPLACEMENTS:
        if old_p in s:
            s = s.replace(old_p, new_p)

    # Küçük harf ardından büyük harf sınırına boşluk ekle (örn. EtlikSinav -> Etlik Sinav, İlyasaksoyO.O -> İlyasaksoy O.O)
    s = re.sub(r"([a-zçğıöşü])([A-ZÇĞİÖŞÜ])", r"\1 \2", s)

    # Çoklu boşlukları teke indir
    s = re.sub(r"\s+", " ", s).strip()
    return s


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
        new_name = split_concatenated(old_name)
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
    parser = argparse.ArgumentParser(description="Adım 1.2.2.f: Bitişik kelimeler / eksik boşluklar.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        planned = analyze(cur)
        conn.close()

        out_csv = REPORT_DIR / "faz1_adim1_2_2_f_bitisik_kelime_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "mevcut_kulup_adi", "yeni_kulup_adi", "il", "islem", "hedef_id", "ys_cnt", "sp_cnt", "tr_cnt"])
            writer.writerows(planned)

        counts = {}
        for p in planned:
            counts[p[4]] = counts.get(p[4], 0) + 1

        print("[DRY-RUN] Veritabanında değişiklik yapılmadı.")
        print(f"[DRY-RUN] İşlenecek bitişik kulüp kaydı: {len(planned)}")
        for k, v in counts.items():
            print(f"  - {k}: {v}")

        merges = [x for x in planned if x[4] != "ISIM_GUNCELLE"]
        if merges:
            print("\nBirleşecek kayıtlar:")
            for p in merges:
                print(f"  id={p[0]:6d} ({p[3]}) -> hedef={p[5]:6d} | {p[1]!r} -> {p[2]!r} (ys={p[6]})")

        print("\nÖrnek güncellemeler (ilk 25):")
        for p in [x for x in planned if x[4] == "ISIM_GUNCELLE"][:25]:
            print(f"  id={p[0]:6d} | {p[1]!r} -> {p[2]!r} (ys={p[6]})")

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

        out_csv = REPORT_DIR / "faz1_adim1_2_2_f_bitisik_kelime_uygulanan.csv"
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
