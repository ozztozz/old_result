# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.4.b: Doğrulanmış `il` Doldurma ve Hatalı `il` Düzeltme İşlemi

Kapsam:
- A_BOS_IL_ISIMDEN içinden kişi soyadı ('Yıldırım', 'Bitlis') hariç 40 boş `il` doldurma
- A_ISIM_IL_CELISKISI içinden kişi soyadı ('Aydın', 'Yıldırım', 'Bingöl', 'Adıyaman', 'Gölbaşı')
  ve çok-illi semt/kurum adları ('Bahçelievler', 'Borsa İstanbul', 'Osmangazi', 'Maltepe',
  'Karşıyaka' vb.) elenerek doğrulanan hatalı `il` düzeltmeleri.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

# (id, yeni_il, sebep)
VERIFIED_IL_UPDATES = [
    # --- Boş il -> İsimden doldurma (40 kayıt) ---
    (5566, "Nevşehir", "BOS_IL_ISIMDEN"),
    (13398, "İstanbul", "BOS_IL_ISIMDEN"),
    (13785, "İstanbul", "BOS_IL_ISIMDEN"),
    (13828, "Hatay", "BOS_IL_ISIMDEN"),
    (14151, "İstanbul", "BOS_IL_ISIMDEN"),
    (14673, "İstanbul", "BOS_IL_ISIMDEN"),
    (13149, "Denizli", "BOS_IL_ISIMDEN"),
    (13810, "İzmir", "BOS_IL_ISIMDEN"),
    (13822, "İstanbul", "BOS_IL_ISIMDEN"),
    (2230, "Balıkesir", "BOS_IL_ISIMDEN"),
    (15663, "İstanbul", "BOS_IL_ISIMDEN"),
    (126, "Muğla", "BOS_IL_ISIMDEN"),
    (6521, "Ankara", "BOS_IL_ISIMDEN"),
    (14251, "İstanbul", "BOS_IL_ISIMDEN"),
    (14695, "Tekirdağ", "BOS_IL_ISIMDEN"),
    (23416, "Muğla", "BOS_IL_ISIMDEN"),
    (3186, "Ankara", "BOS_IL_ISIMDEN"),
    (7460, "Ankara", "BOS_IL_ISIMDEN"),
    (13151, "İstanbul", "BOS_IL_ISIMDEN"),
    (2351, "Ankara", "BOS_IL_ISIMDEN"),
    (7451, "İstanbul", "BOS_IL_ISIMDEN"),
    (881, "Hatay", "BOS_IL_ISIMDEN"),
    (7295, "Muğla", "BOS_IL_ISIMDEN"),
    (13860, "Bursa", "BOS_IL_ISIMDEN"),
    (7302, "İzmir", "BOS_IL_ISIMDEN"),
    (8062, "Ankara", "BOS_IL_ISIMDEN"),
    (8110, "Ankara", "BOS_IL_ISIMDEN"),
    (13261, "İstanbul", "BOS_IL_ISIMDEN"),
    (24027, "Şanlıurfa", "BOS_IL_ISIMDEN"),
    (13152, "İstanbul", "BOS_IL_ISIMDEN"),
    (14208, "İstanbul", "BOS_IL_ISIMDEN"),
    (14565, "İstanbul", "BOS_IL_ISIMDEN"),
    (24650, "Şanlıurfa", "BOS_IL_ISIMDEN"),
    (7482, "Ankara", "BOS_IL_ISIMDEN"),
    (8368, "Hatay", "BOS_IL_ISIMDEN"),
    (13148, "İstanbul", "BOS_IL_ISIMDEN"),
    (13759, "İstanbul", "BOS_IL_ISIMDEN"),
    (16117, "Yalova", "BOS_IL_ISIMDEN"),
    (16132, "Yalova", "BOS_IL_ISIMDEN"),
    (26278, "İzmir", "BOS_IL_ISIMDEN"),

    # --- Hatalı il -> Çok-illi yarış şehir kirliliği düzeltmeleri ---
    (6848, "Tekirdağ", "HATALI_IL_DUZELT"),   # Edirne -> Tekirdağ (Çorlu Belediyesi)
    (6792, "Kocaeli", "HATALI_IL_DUZELT"),    # Yalova -> Kocaeli (Çayırova Eğitim SK)
    (5986, "Tekirdağ", "HATALI_IL_DUZELT"),   # İstanbul -> Tekirdağ (Ted Çorlu Koleji SK)
    (5939, "Muğla", "HATALI_IL_DUZELT"),      # Antalya -> Muğla (Ted Bodrum Koleji SK)
    (13092, "Muğla", "HATALI_IL_DUZELT"),     # İzmir -> Muğla (Marmaris Belediyesi)
    (1269, "Samsun", "HATALI_IL_DUZELT"),     # Amasya -> Samsun (Bafra GH)
    (1390, "Balıkesir", "HATALI_IL_DUZELT"),  # Samsun -> Balıkesir (Bandırma Yıldızlar)
    (13096, "Bursa", "HATALI_IL_DUZELT"),     # İstanbul -> Bursa (DSİ Nilüfer)
    (4484, "İzmir", "HATALI_IL_DUZELT"),      # Bursa -> İzmir (Menemen Kubilay)
    (1617, "İzmir", "HATALI_IL_DUZELT"),      # Mersin -> İzmir (Bornova Belediyespor)
    (23776, "Muğla", "HATALI_IL_DUZELT"),     # Antalya -> Muğla (Bodrum Belediyesi Bodrumspor)
    (6570, "Manisa", "HATALI_IL_DUZELT"),     # Antalya -> Manisa (Yunusemre Belediye SK)
    (15613, "Sakarya", "HATALI_IL_DUZELT"),   # Bursa -> Sakarya (Adapazarı Özel Enka)
    (15346, "Giresun", "HATALI_IL_DUZELT"),   # Sinop -> Giresun (Bulancak Belediyesi)
    (15847, "İstanbul", "HATALI_IL_DUZELT"),  # Kocaeli -> İstanbul (Ataşehir Anabilim)
    (17474, "Antalya", "HATALI_IL_DUZELT"),   # Trabzon -> Antalya (Manavgat1967 Trabzon SK)
    (2755, "Kocaeli", "HATALI_IL_DUZELT"),    # Samsun -> Kocaeli (Gebze Belediyesi SK)
    (25585, "Samsun", "HATALI_IL_DUZELT"),    # Amasya -> Samsun (Bafra Su Sporları)
    (3265, "Hatay", "HATALI_IL_DUZELT"),      # Antalya -> Hatay (İskenderun Yüzme İhtisas)
    (3081, "Sakarya", "HATALI_IL_DUZELT"),    # Eskişehir -> Sakarya (Hendek Olimpik)
    (5995, "Zonguldak", "HATALI_IL_DUZELT"),  # Kırıkkale -> Zonguldak (Ted Özel Zonguldak)
    (12011, "İzmir", "HATALI_IL_DUZELT"),     # Bursa -> İzmir (İTÜ GV Okulları İzmir)
    (3781, "İstanbul", "HATALI_IL_DUZELT"),   # Giresun -> İstanbul (Kartal Su Sporları)
    (6849, "Tekirdağ", "HATALI_IL_DUZELT"),   # Samsun -> Tekirdağ (Çorlu Gücü SK)
    (5694, "Aydın", "HATALI_IL_DUZELT"),      # Trabzon -> Aydın (Söke Yüzme)
    (494, "Sakarya", "HATALI_IL_DUZELT"),     # Kırıkkale -> Sakarya (Adapazarı Özel Şahin)
    (15737, "Denizli", "HATALI_IL_DUZELT"),   # Adana -> Denizli (Pamukkale Üniversitesi)
    (7296, "Muğla", "HATALI_IL_DUZELT"),      # Antalya -> Muğla (Özel Bodrum Marmara)
    (5691, "Aydın", "HATALI_IL_DUZELT"),      # Denizli -> Aydın (Söke Doğan SK)
    (13678, "Ankara", "HATALI_IL_DUZELT"),    # İstanbul -> Ankara (Ank.Başkent Çankaya)
    (6340, "Uşak", "HATALI_IL_DUZELT"),       # Bursa -> Uşak (Uşak64 Belediye)
    (15753, "Kocaeli", "HATALI_IL_DUZELT"),   # Adana -> Kocaeli (Gebze Teknik Üniversitesi)
    (3261, "Hatay", "HATALI_IL_DUZELT"),      # Samsun -> Hatay (İskenderun Belediyesi SK)
    (15888, "Diyarbakır", "HATALI_IL_DUZELT"),# Şanlıurfa -> Diyarbakır (Sevinç Ortaokulu Diyarbakır)
    (16266, "Muğla", "HATALI_IL_DUZELT"),     # İstanbul -> Muğla (Marmaris Akademi)
    (4935, "Niğde", "HATALI_IL_DUZELT"),      # Adana -> Niğde (Odtü GV Niğde)
    (7967, "Aydın", "HATALI_IL_DUZELT"),      # İstanbul -> Aydın (Özel Söke Kültür)
    (14781, "Muğla", "HATALI_IL_DUZELT"),     # İzmir -> Muğla (Bodrum Yüzme İ.)
    (883, "Hatay", "HATALI_IL_DUZELT"),       # Çanakkale -> Hatay (Antakya Yüzme)
    (5404, "Manisa", "HATALI_IL_DUZELT"),     # Trabzon -> Manisa (Salihli Belediye)
    (7343, "Ankara", "HATALI_IL_DUZELT"),     # İzmir -> Ankara (Özel Büyük Ankara)
    (16100, "İzmir", "HATALI_IL_DUZELT"),     # Sakarya -> İzmir (İzmirözel İzmir Yönder)
    (16140, "Mersin", "HATALI_IL_DUZELT"),    # Kocaeli -> Mersin (ODTÜ GV Mersin)
    (24037, "İstanbul", "HATALI_IL_DUZELT"),  # Edirne -> İstanbul (Başakşehir Yüzme)
    (15745, "İstanbul", "HATALI_IL_DUZELT"),  # Adana -> İstanbul (Maltepe Üniversitesi)
    (5040, "Muğla", "HATALI_IL_DUZELT"),      # Sivas -> Muğla (Ortaca Gençlik SK)
    (15743, "Ankara", "HATALI_IL_DUZELT"),    # Adana -> Ankara (Çankaya Üniversitesi)
    (13091, "Denizli", "HATALI_IL_DUZELT"),   # İzmir -> Denizli (Pamukkale)
    (12017, "Antalya", "HATALI_IL_DUZELT"),   # Bursa -> Antalya (Bilfen Antalya Koleji)
    (15357, "Kocaeli", "HATALI_IL_DUZELT"),   # Trabzon -> Kocaeli (Gebze Yıldız Kulaçlar)
    (16194, "Balıkesir", "HATALI_IL_DUZELT"), # Denizli -> Balıkesir (Karesi Spor)
    (10525, "Hatay", "HATALI_IL_DUZELT"),     # Adana -> Hatay (İskenderun Yüzme İhtisas)
    (16195, "Balıkesir", "HATALI_IL_DUZELT"), # Denizli -> Balıkesir (Karesi gençlik SK)
    (1564, "İzmir", "HATALI_IL_DUZELT"),      # Bursa -> İzmir (Bilnet Okulları Bornova)
    (4936, "Niğde", "HATALI_IL_DUZELT"),      # Antalya -> Niğde (Odtü Gvo Niğde)
    (25793, "Aydın", "HATALI_IL_DUZELT"),     # Bursa -> Aydın (Özel Söke Amerikan Kültür)
    (3080, "Sakarya", "HATALI_IL_DUZELT"),    # İstanbul -> Sakarya (Hendek Gençlik Merkezi)
    (23465, "Eskişehir", "HATALI_IL_DUZELT"), # Ankara -> Eskişehir (Eskşiehir Tepebaşı)
    (5917, "Antalya", "HATALI_IL_DUZELT"),    # Konya -> Antalya (Ted Alanya Koleji)
    (7966, "Aydın", "HATALI_IL_DUZELT"),      # Antalya -> Aydın (Özel Söke Doğa Koleji)
    (10478, "Tekirdağ", "HATALI_IL_DUZELT"),  # Düzce -> Tekirdağ (Çerkezköy Tepe İlkokulu)
    (18142, "İzmir", "HATALI_IL_DUZELT"),     # Antalya -> İzmir (Mev Koleji İzmir Bornova)
    (4393, "Muğla", "HATALI_IL_DUZELT"),      # Antalya -> Muğla (Marmaris Uğur Okulları)
    (20882, "İstanbul", "HATALI_IL_DUZELT"),  # Aydın -> İstanbul (Kartal Özel Nesibe Aydın — adres Kartal/İstanbul)
    (5041, "Muğla", "HATALI_IL_DUZELT"),      # Çorum -> Muğla (Ortaca Öz Gelişim SK)
    (6032, "Samsun", "HATALI_IL_DUZELT"),     # Denizli -> Samsun (Tekkeköy Ortaokulu)
    (8308, "Muğla", "HATALI_IL_DUZELT"),      # Antalya -> Muğla (Özel Türk Koleji Marmaris)
    (14196, "Kocaeli", "HATALI_IL_DUZELT"),   # Aydın -> Kocaeli (AYDIN GÖLCÜK AKADEMİ-KOCAELİ)
    (15637, "Ankara", "HATALI_IL_DUZELT"),    # Aksaray -> Ankara (Prof. Dr. Mehmet Sağlam OO, Yenimahalle)
    (15878, "Sakarya", "HATALI_IL_DUZELT"),   # Samsun -> Sakarya (Adapazarı Özel Şahin)
    (15933, "Kahramanmaraş", "HATALI_IL_DUZELT"), # Şanlıurfa -> Kahramanmaraş
    (24238, "Rize", "HATALI_IL_DUZELT"),      # Mersin -> Rize (Ardeşen Necip Fazıl)
    (12549, "İstanbul", "HATALI_IL_DUZELT"),  # Bursa -> İstanbul (Özel Kartal Bahçeşehir)
    (23658, "İzmir", "HATALI_IL_DUZELT"),     # Muğla -> İzmir (Bornova Belediye SK)
    (24195, "Sakarya", "HATALI_IL_DUZELT"),   # Balıkesir -> Sakarya (Adapazarı Ozanlar)
    (8312, "İzmir", "HATALI_IL_DUZELT"),      # Antalya -> İzmir (Özel İzmir Dokuz Eylül)
    (15934, "Diyarbakır", "HATALI_IL_DUZELT"),# Şanlıurfa -> Diyarbakır (İngiliz Kültür Diyarbakır)
    (16157, "Niğde", "HATALI_IL_DUZELT"),     # Kocaeli -> Niğde (İmam Hatip OO Niğde)
    (16165, "İzmir", "HATALI_IL_DUZELT"),     # Kocaeli -> İzmir (Özel Gaziemir Kocatürk)
    (16560, "Manisa", "HATALI_IL_DUZELT"),    # İzmir -> Manisa (Salihli Belediye)
    (16584, "İzmir", "HATALI_IL_DUZELT"),     # Edirne -> İzmir (Büyük Çiğli Özel Türk Koleji)
    (23966, "Giresun", "HATALI_IL_DUZELT"),   # Samsun -> Giresun (Bulancak Kaptan Ahmet)
    (5692, "Aydın", "HATALI_IL_DUZELT"),      # Antalya -> Aydın (Söke Yavuz Selim)
    (15343, "Tekirdağ", "HATALI_IL_DUZELT"),  # İstanbul -> Tekirdağ (Süleymanpaşa Belediyesi)
    (15869, "Giresun", "HATALI_IL_DUZELT"),   # Ordu -> Giresun (Bulancak Züfer Mustafa)
    (15891, "Çorum", "HATALI_IL_DUZELT"),     # Samsun -> Çorum (Özel Pınar OO Çorum)
    (15930, "Diyarbakır", "HATALI_IL_DUZELT"),# Şanlıurfa -> Diyarbakır (Cemil Özgür OO Diyarbakır)
    (18161, "Manisa", "HATALI_IL_DUZELT"),    # Antalya -> Manisa (Salihli Merkez AL)
    (23989, "İstanbul", "HATALI_IL_DUZELT"),  # Sakarya -> İstanbul (Özel Çekmeköy Sınav)
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute("SELECT id, kulup_adi, il FROM kulupler").fetchall()
    }

    actions = []
    for cid, yeni_il, sebep in VERIFIED_IL_UPDATES:
        if cid not in clubs:
            continue
        eski_il = clubs[cid]["il"] or ""
        if eski_il == yeni_il:
            continue
        actions.append({
            "id": cid,
            "kulup_adi": clubs[cid]["kulup_adi"],
            "eski_il": eski_il,
            "yeni_il": yeni_il,
            "sebep": sebep,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_4_b_il_final_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "kulup_adi", "eski_il", "yeni_il", "sebep"],
        )
        writer.writeheader()
        writer.writerows(actions)

    bos = sum(1 for a in actions if a["sebep"] == "BOS_IL_ISIMDEN")
    hatali = sum(1 for a in actions if a["sebep"] == "HATALI_IL_DUZELT")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam il guncellemesi: {len(actions)} (Bos il doldurma: {bos}, Hatali il duzeltme: {hatali})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                cur.execute("UPDATE kulupler SET il = ? WHERE id = ?", (a["yeni_il"], a["id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
