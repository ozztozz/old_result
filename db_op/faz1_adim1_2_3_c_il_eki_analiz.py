# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.3.c: Kulüp Başındaki/Sonundaki İl Adı ve İl Kısaltmalarının
Kaldırılarak Ana Kulüple Eşleştirilmesi (Salt-Okunur Dry-Run Analizi)

Kapsam:
- Başında veya sonunda il adı / il kısaltması bulunan kayıtları tespit eder:
  Örn. 'İst. Enka', 'İst. FMV Isık', 'Enka Spor - İstanbul', 'İst. TSYD',
       'S.K.İst.', 'Arkas Spor Kulübü İzmir', '-İst.', '/Gaziantep' vb.
- İl eki kaldırıldığında veritabanındaki mevcut aday ana kulüple eşleştirir.
- Çok şubeli zincir okullar ve farklı ildeki okulları 'KORUNAN_OKUL_SUBE' olarak ayırır.
- ANALİG/İl Karması/Ferdi/TOHM ve 1.2.6.b sütun kayması kayıtlarını hariç tutar.
"""
import csv
import re
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import normalize_il_adi, safe_club_stem, tr_fold

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

# 81 il + yaygın kısaltmalar
CITIES = [
    "Adana", "Adıyaman", "Afyonkarahisar", "Afyon", "Ağrı", "Aksaray", "Amasya", "Ankara",
    "Antalya", "Ardahan", "Artvin", "Aydın", "Balıkesir", "Bartın", "Batman", "Bayburt",
    "Bilecik", "Bingöl", "Bitlis", "Bolu", "Burdur", "Bursa", "Çanakkale", "Çankırı",
    "Çorum", "Denizli", "Diyarbakır", "Düzce", "Edirne", "Elazığ", "Erzincan", "Erzurum",
    "Eskişehir", "Gaziantep", "Giresun", "Gümüşhane", "Hakkari", "Hatay", "Iğdır",
    "Isparta", "İstanbul", "İzmir", "Kahramanmaraş", "Karabük", "Karaman", "Kars",
    "Kastamonu", "Kayseri", "Kırıkkale", "Kırklareli", "Kırşehir", "Kilis", "Kocaeli",
    "Konya", "Kütahya", "Malatya", "Manisa", "Mardin", "Mersin", "Muğla", "Muş",
    "Nevşehir", "Niğde", "Ordu", "Osmaniye", "Rize", "Sakarya", "Samsun", "Siirt",
    "Sinop", "Sivas", "Şanlıurfa", "Şırnak", "Tekirdağ", "Tokat", "Trabzon", "Tunceli",
    "Uşak", "Van", "Yalova", "Yozgat", "Zonguldak", "İzmit", "Kıbrıs", "KKTC",
]

CITY_ABBR_MAP = {
    "ist": "İstanbul", "ist.": "İstanbul",
    "ank": "Ankara", "ank.": "Ankara",
    "izm": "İzmir", "izm.": "İzmir",
    "ant": "Antalya", "ant.": "Antalya",
    "bur": "Bursa", "bur.": "Bursa",
    "ada": "Adana", "ada.": "Adana",
    "esk": "Eskişehir", "esk.": "Eskişehir",
    "koc": "Kocaeli", "koc.": "Kocaeli",
    "sam": "Samsun", "sam.": "Samsun",
    "mer": "Mersin", "mer.": "Mersin",
    "kon": "Konya", "kon.": "Konya",
    "kay": "Kayseri", "kay.": "Kayseri",
    "gaz": "Gaziantep", "gaz.": "Gaziantep",
    "den": "Denizli", "den.": "Denizli",
    "edi": "Edirne", "edi.": "Edirne",
    "tra": "Trabzon", "tra.": "Trabzon",
    "muğ": "Muğla", "mug": "Muğla",
}

CITY_FOLD_MAP = {tr_fold(c): c for c in CITIES}
for k, v in CITY_ABBR_MAP.items():
    CITY_FOLD_MAP[tr_fold(k.rstrip("."))] = v

MULTI_BRANCH_BRANDS = (
    "ted", "doga", "bahcesehir", "bilfen", "sinav", "ugur", "final",
    "okyanus", "mektebim", "istek", "beykent", "sevinc", "kultur",
    "cozum", "era", "birey", "aci", "kavram", "fen bilimleri",
    "tekden", "nesibe aydin", "yonder", "takev", "odtü", "odtu", "itu", "itü",
)

SCHOOL_WORDS = (
    "ilkokulu", "ortaokulu", "lisesi", "koleji", "okullari", "okulu",
    "kampusu", "egitim kurumlari", "imam hatip",
)

SKIP_WORDS = ("ferdi", "karmasi", "olmp", "tohm", "thom")

# Farklı illerde bağımsız şubeleri/kulüpleri olan jenerik kulüp kökleri
GENERIC_CLUB_STEMS = {
    "yuzme", "yuzme ihtisas", "genclik", "genclik merkezi", "buyuksehir belediye",
    "buyuksehir belediyespor", "belediye", "belediyespor", "yurdum", "dsi",
    "yildizlar", "olimpik", "olimpik yuzme", "olimpik kulaclar", "elit",
    "akademi", "rota", "atlantis", "aslan", "kumsal", "mavi kulvar",
    "su sporlari", "maraton", "performans", "spor", "universitesi",
}


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def is_school(name: str, okul_mu: int) -> bool:
    if okul_mu:
        return True
    nf = tr_fold(name)
    return any(w in nf for w in SCHOOL_WORDS)


def is_multi_branch(name: str) -> bool:
    nf = tr_fold(name)
    return any(re.search(rf"\b{re.escape(b)}\b", nf) for b in MULTI_BRANCH_BRANDS)


def extract_city_prefix_suffix(name: str):
    """(tur, il_eki, kalan_ad) döner veya None."""
    s = name.strip()

    # 1. Başta kısaltma veya il + ayraç: "İst. Enka", "IST. FMV Isık", "İstanbul - Enka", "İstanbul, Ted..."
    m = re.match(
        r"^([A-Za-zÇĞİÖŞÜçğıöşü]{2,15}\.?)\s*(?:[-/,]|\s)\s*(.+)$",
        s,
    )
    if m:
        first_raw, rest = m.group(1), m.group(2).strip()
        first_clean = tr_fold(first_raw.rstrip("."))
        is_abbr = first_raw.endswith(".") and first_clean in CITY_FOLD_MAP
        is_sep = bool(re.match(r"^[A-Za-zÇĞİÖŞÜçğıöşü]{2,15}\.?\s*[-/,]", s))
        is_full_city = first_clean in CITY_FOLD_MAP and len(first_clean) >= 4
        if (is_abbr or is_sep or is_full_city) and first_clean in CITY_FOLD_MAP:
            return ("ON_EK", CITY_FOLD_MAP[first_clean], rest)

    # 2. Sonda ayraç + il/kısaltma: "Enka Spor - İstanbul", "Kınalıada Su S.-İst.", "Kale Spor Kulübü /Gaziantep"
    m = re.match(
        r"^(.+?)\s*[-/,]\s*([A-Za-zÇĞİÖŞÜçğıöşü]{2,15}\.?)$",
        s,
    )
    if m:
        rest, last_raw = m.group(1).strip(), m.group(2)
        last_clean = tr_fold(last_raw.rstrip("."))
        if last_clean in CITY_FOLD_MAP:
            return ("SON_EK_AYRAC", CITY_FOLD_MAP[last_clean], rest)

    # 3. Sonda boşlukla ayrılmış il/kısaltma: "Başkent Üniversitesi Adana", "Arkas Spor Kulübü İzmir", "Sümersa ... S.K.İstanbul"
    m = re.match(
        r"^(.+?)(?:\s+|(?<=\.))([A-Za-zÇĞİÖŞÜçğıöşü]{3,15}\.?)$",
        s,
    )
    if m:
        rest, last_raw = m.group(1).strip(), m.group(2)
        last_clean = tr_fold(last_raw.rstrip("."))
        if last_clean in CITY_FOLD_MAP:
            return ("SON_EK_BOSLUK", CITY_FOLD_MAP[last_clean], rest)

    return None


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi, toplam_sporcu_sayisi FROM kulupler ORDER BY id"
    ).fetchall()

    exact_map = {}
    stem_map = {}
    for r in rows:
        k = tr_lower(r["kulup_adi"].strip())
        exact_map.setdefault(k, []).append(dict(r))
        st = safe_club_stem(r["kulup_adi"])
        if st and len(st) >= 3:
            stem_map.setdefault(st, []).append(dict(r))

    report_rows = []
    for r in rows:
        cid = r["id"]
        name = r["kulup_adi"]
        if "*" in name:
            continue
        nf = tr_fold(name)
        if any(w in nf for w in SKIP_WORDS):
            continue

        ext = extract_city_prefix_suffix(name)
        if not ext:
            continue
        ek_turu, il_adi, stripped = ext
        if len(stripped) < 3:
            continue

        # Aday eşleşme ara: önce tam ad, sonra stem
        stripped_key = tr_lower(stripped)
        candidates = [c for c in exact_map.get(stripped_key, []) if c["id"] != cid]
        match_type = "TAM_AD"

        if not candidates:
            st = safe_club_stem(stripped)
            if st and len(st) >= 3:
                candidates = [c for c in stem_map.get(st, []) if c["id"] != cid]
                match_type = "KOK_ESLESME"

        # Tam eşleşme yoksa bile açık il kısaltması (İst., Ank., -İst., /Gaziantep) ise raporla
        has_explicit_tag = (
            ek_turu == "SON_EK_AYRAC"
            or (ek_turu == "ON_EK" and bool(re.match(r"^(?:[İI]st\.|IST\.|Ank\.|[İI]zm\.|Ant\.|[A-Za-zÇĞİÖŞÜçğıöşü]+\s*[-/,])", name)))
        )

        if not candidates and not has_explicit_tag:
            continue

        if candidates:
            candidates.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
            master = candidates[0]
            hedef_id = master["id"]
            hedef_ad = master["kulup_adi"]
            hedef_il = master["il"] or ""
            hedef_ys = master["toplam_yaris_sayisi"]
        else:
            hedef_id = ""
            hedef_ad = ""
            hedef_il = ""
            hedef_ys = 0
            match_type = "ADAY_YOK"

        # Koruma sınıflandırması
        stripped_stem = safe_club_stem(stripped)
        is_explicit_abbr_or_sep = (
            ek_turu == "SON_EK_AYRAC"
            or bool(re.match(r"^(?:[İI]st\.|IST\.|Ank\.|[İI]zm\.|Ant\.|[A-Za-zÇĞİÖŞÜçğıöşü]+\s*[-/,])", name))
            or bool(re.search(r"(?<=\.)[A-Za-zÇĞİÖŞÜçğıöşü]{3,15}\.?$", name))
        )
        if is_school(name, r["okul_mu"]) or is_multi_branch(name):
            durum = "KORUNAN_OKUL_VE_ZINCIR"
        elif not is_explicit_abbr_or_sep and (
            stripped_stem in GENERIC_CLUB_STEMS
            or (r["il"] and hedef_il and tr_lower(r["il"]) != tr_lower(hedef_il))
        ):
            durum = "KORUNAN_RESMI_IL_UNVANLI"
        elif candidates:
            durum = "BIRLESTIR_ADAYI"
        else:
            durum = "IL_EKLI_ADAY_YOK"

        report_rows.append({
            "id": cid,
            "eski_ad": name,
            "ek_turu": ek_turu,
            "tespit_edilen_il": il_adi,
            "il_eksiz_ad": stripped,
            "durum": durum,
            "eslesme_turu": match_type,
            "hedef_id": hedef_id,
            "hedef_ad": hedef_ad,
            "db_il": r["il"] or "",
            "hedef_db_il": hedef_il,
            "yaris_sayisi": r["toplam_yaris_sayisi"],
            "hedef_yaris_sayisi": hedef_ys,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_3_c_il_eki_dry_run.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "ek_turu", "tespit_edilen_il", "il_eksiz_ad",
                "durum", "eslesme_turu", "hedef_id", "hedef_ad",
                "db_il", "hedef_db_il", "yaris_sayisi", "hedef_yaris_sayisi",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    counts = {}
    for rr in report_rows:
        counts[rr["durum"]] = counts.get(rr["durum"], 0) + 1

    print(f"Toplam tespit edilen kayit: {len(report_rows)}")
    print("Durum dagilimi:", counts)
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
