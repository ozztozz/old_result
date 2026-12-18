# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.7: Kalan Boşluk Kırılmaları (Av CI, Oz EN, 130xxx/133xxx) ve Son 2 DNF Artığı

Kapsam:
1. SIL_DNF_METIN: 118875 ('M DÖNÜŞÜ'), 124567 ('M YARISI').
2. TAKIM_ISARETLE: 160959 ('Üsküdar Su Sporları S .K').
3. KIRIK_SOYAD_BIRLESTIR:
   - Son kelimede 2-harf + boşluk + 2-harf kırılması ('Av CI'->'AVCI', 'Oz EN'->'ÖZEN',
     'Oz EL'->'ÖZEL', 'Oz ER'->'ÖZER', 'Uz ER'->'ÜZER', 'Di NC'->'DİNÇ', 'Uc ER'->'ÜÇER',
     'İ NCE'->'İNCE', 'i NCİ'->'İNCİ', 'i NAL'->'İNAL').
   - 130xxx/133xxx aralığındaki kesin tek-harf/hece kırılmaları ('Çimş İ R'->'ÇİMŞİR',
     'Demirt A Ş'->'DEMİRTAŞ', 'Al U Ur Erdo AN'->'Ali Uğur ERDOĞAN', vb.).
   - Temizlenen ad mevcut sporcusuyla (norm_ad, uyumlu dy, cinsiyet) tekil eşleşirse
     -> BIRLESTIR, eşleşmezse -> TEMIZLE.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

DNF_IDS = {118875, 124567}
TEAM_IDS = {160959}

TWO_CHAR_SURNAME_MAP = {
    ("AV", "CI"): "AVCI",
    ("OZ", "EN"): "ÖZEN",
    ("OZ", "EL"): "ÖZEL",
    ("OZ", "ER"): "ÖZER",
    ("UZ", "ER"): "ÜZER",
    ("DI", "NC"): "DİNÇ",
    ("UC", "ER"): "ÜÇER",
    ("I", "NCE"): "İNCE",
    ("I", "NCI"): "İNCİ",
    ("I", "NAL"): "İNAL",
}

EXPLICIT_BROKEN_MAP = {
    130729: "Burçak Tümay PEKEL",
    130887: "Ege GÜRDENİZ",
    130925: "Nur Melis DEDE",
    130929: "Aral AHİN",
    130932: "H.Ender SUBAŞI",
    130941: "Büşra BALABAN",
    130943: "Dil KONCA",
    130947: "Hakan AŞIK",
    130948: "Ata ATEŞ",
    130954: "Kaan BİBİK",
    130955: "Ali Uğur ERDOĞAN",
    130958: "Elif TEKGÜR",
    130961: "Gizem KASAPOĞLU",
    130962: "Sena BİLE",
    130964: "Elif Beyza ÖZKAYA",
    130966: "Evin ZORBA",
    130975: "S.Yiğit ÖZEL",
    130976: "Doğaç ZENGİN",
    130982: "Anıl YİĞİT",
    130985: "Nilda ÜNAL",
    130987: "Sevgi Deniz ERASLAN",
    130988: "M.Dilara KARADEMİR",
    130992: "Işıl ENSES",
    130995: "M.Deniz OKUROĞULLARI",
    130998: "İlayda BAŞAR",
    131005: "M.Hatcan ÖMÜR",
    131009: "Buğra BEŞER",
    131015: "Ece KIZ",
    131021: "Çağla POZAN",
    131027: "Dilem ÇEBİ",
    131033: "Yiğit ATAKAN",
    131037: "Cemile Elif ÇULLU",
    131042: "R.Melis BAŞER",
    131046: "Gizem ADALI",
    131047: "Cemile Aslı BEKİROĞLU",
    131055: "Çağın El EREN",
    131061: "Elif ERGÜL",
    131065: "Engin SARP",
    131072: "Dila YURT",
    131073: "B.Mina MERİÇ",
    131076: "Elif ASIL",
    131077: "Ekin ÖZCAN",
    131079: "H.Kaan EK",
    131081: "Ali KEÇECİOĞLU",
    131087: "Ömer Buğra BAŞAR",
    131089: "Uğurcan GEGİN",
    132804: "Umut Utku ŞENOL",
    132909: "Çağlar GÜROĞLU",
    133143: "Gence NEVRUZ",
    133201: "Hazal ÇİMŞİR",
    133215: "Güneş Gülfem ÇALIK",
    133234: "Deniz Noyan YALÇINKAYA",
    133247: "Asya Aleyna AYVERDİ",
    133273: "Zeynep B. ÖNAL",
    133298: "Atalay ALTINKAYNAK",
    133309: "Yaren FADILOĞULLARI",
    133372: "Güneş Gülfem ÇALIK",
    133393: "Özge DEMİRTAŞ",
    133403: "Bora Cem GÜLER",
    133420: "Arda Tunca DİKGÖZ",
    133425: "Alara YÜCEL",
    133428: "Asya Destina AĞIR",
    133436: "İlayda DAYIOĞLUGİL",
    133452: "Mehtap AKNARCI",
    133456: "Yağmur SİLAHLIYÜREKLİ",
    133467: "Gözde ÇALLICA",
    133471: "Mehveş ALTAY",
    133486: "Bengisu ÇEVİKER",
    133490: "Buse EMİRZEOĞLU",
    133498: "Cemre Nur DİNÇKURT",
    133504: "Zeynep B. ÖNAL",
    133629: "Atacan KARPAT",
    133631: "Berkay Ömer ÖĞRETİR",
    133635: "Ataberk NALAYAN",
    133637: "Furkan KONAKAY",
    133646: "Ali Caner AYGÜN",
    133659: "Sercan KARAKUYU",
    133661: "Gence NEVRUZ",
    133665: "Umut Erol KAPANCI",
    133679: "Barış Ulaş ÖNEN",
    133695: "Ahmet Can MERT",
    133699: "Hasan Ediz ÖZBEK",
    151455: "İlke DİKME",
    169952: "İlke KESKİNSOY",
    170089: "İnci Mira YILDIZ",
}


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    all_rows = [
        dict(r) for r in conn.execute(
            "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"
        )
    ]
    by_norm = defaultdict(list)
    for r in all_rows:
        nm = r["sporcu_adi"] or ""
        if nm and not nm.startswith("Maskeli") and r["cinsiyet"] != "Takım":
            by_norm[norm_tr(nm)].append(r)

    actions = []
    for r in all_rows:
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        dy = r["dogum_yili"]
        cins = r["cinsiyet"]

        if sid in DNF_IDS:
            actions.append({"id": sid, "eski_ad": nm, "yeni_ad": "", "islem": "SIL_DNF_METIN", "hedef_id": ""})
            continue
        if sid in TEAM_IDS:
            actions.append({"id": sid, "eski_ad": nm, "yeni_ad": nm, "islem": "TAKIM_ISARETLE", "hedef_id": sid})
            continue

        new_nm = None
        if sid in EXPLICIT_BROKEN_MAP:
            new_nm = EXPLICIT_BROKEN_MAP[sid]
        else:
            toks = nm.split()
            if len(toks) >= 3:
                pair = (norm_tr(toks[-2]), norm_tr(toks[-1]))
                if pair in TWO_CHAR_SURNAME_MAP:
                    new_nm = " ".join(toks[:-2] + [TWO_CHAR_SURNAME_MAP[pair]])

        if not new_nm or new_nm == nm:
            continue

        cands = [
            c for c in by_norm.get(norm_tr(new_nm), [])
            if c["id"] != sid
            and (dy is None or c["dogum_yili"] is None or dy == c["dogum_yili"])
            and (not cins or not c["cinsiyet"] or cins == c["cinsiyet"])
        ]
        if len(cands) == 1:
            actions.append({
                "id": sid, "eski_ad": nm, "yeni_ad": cands[0]["sporcu_adi"],
                "islem": "BIRLESTIR", "hedef_id": cands[0]["id"],
            })
        else:
            actions.append({
                "id": sid, "eski_ad": nm, "yeni_ad": new_nm,
                "islem": "TEMIZLE", "hedef_id": sid,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_7_kalan_bosluk_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["id", "eski_ad", "yeni_ad", "islem", "hedef_id"])
        w.writeheader()
        w.writerows(actions)

    by_type = {}
    for a in actions:
        by_type[a["islem"]] = by_type.get(a["islem"], 0) + 1
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} {by_type}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "SIL_DNF_METIN":
                    cur.execute("DELETE FROM yaris_sonuclari WHERE sporcu_id = ?", (a["id"],))
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (a["id"],))
                    cur.execute("DELETE FROM sporcular WHERE id = ?", (a["id"],))
                elif a["islem"] == "TAKIM_ISARETLE":
                    cur.execute("UPDATE sporcular SET cinsiyet = 'Takım' WHERE id = ?", (a["id"],))
                elif a["islem"] == "TEMIZLE":
                    cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["yeni_ad"], a["id"]))
                elif a["islem"] == "BIRLESTIR":
                    merge_athlete(cur, a["id"], int(a["hedef_id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
