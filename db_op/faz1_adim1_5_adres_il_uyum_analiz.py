# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.5 (Analiz): Serper API Adres Bilgisi ile Güncel İl Alanı Uyum Kontrolü (Salt-Okunur)

Dolu adres alanı olan kulüplerde:
- Adresteki 5 haneli posta kodu (01xxx-81xxx) ve adres sonuna yakın geçen il adından `adres_ili` tespit edilir.
- Güncel `kulupler.il` ile karşılaştırılır:
  * CELISKI: Güncel il ile adresteki il farklı (yanlış Serper/Google Places eşleşmesi adayı)
  * IL_BOS_ADRES_DOLU: `il` boş ama adresten il tespit edildi
  * ADRES_IL_BELIRSIZ: Adres dolu ama il/posta kodu tespit edilemedi
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_PATH = BASE_DIR / "raporlar" / "faz1_adim1_5_adres_il_uyum_analiz.csv"

PLATES = {
    "01": "Adana", "02": "Adıyaman", "03": "Afyonkarahisar", "04": "Ağrı", "05": "Amasya",
    "06": "Ankara", "07": "Antalya", "08": "Artvin", "09": "Aydın", "10": "Balıkesir",
    "11": "Bilecik", "12": "Bingöl", "13": "Bitlis", "14": "Bolu", "15": "Burdur",
    "16": "Bursa", "17": "Çanakkale", "18": "Çankırı", "19": "Çorum", "20": "Denizli",
    "21": "Diyarbakır", "22": "Edirne", "23": "Elazığ", "24": "Erzincan", "25": "Erzurum",
    "26": "Eskişehir", "27": "Gaziantep", "28": "Giresun", "29": "Gümüşhane", "30": "Hakkari",
    "31": "Hatay", "32": "Isparta", "33": "Mersin", "34": "İstanbul", "35": "İzmir",
    "36": "Kars", "37": "Kastamonu", "38": "Kayseri", "39": "Kırklareli", "40": "Kırşehir",
    "41": "Kocaeli", "42": "Konya", "43": "Kütahya", "44": "Malatya", "45": "Manisa",
    "46": "Kahramanmaraş", "47": "Mardin", "48": "Muğla", "49": "Muş", "50": "Nevşehir",
    "51": "Niğde", "52": "Ordu", "53": "Rize", "54": "Sakarya", "55": "Samsun",
    "56": "Siirt", "57": "Sinop", "58": "Sivas", "59": "Tekirdağ", "60": "Tokat",
    "61": "Trabzon", "62": "Tunceli", "63": "Şanlıurfa", "64": "Uşak", "65": "Van",
    "66": "Yozgat", "67": "Zonguldak", "68": "Aksaray", "69": "Bayburt", "70": "Karaman",
    "71": "Kırıkkale", "72": "Batman", "73": "Şırnak", "74": "Bartın", "75": "Ardahan",
    "76": "Iğdır", "77": "Yalova", "78": "Karabük", "79": "Kilis", "80": "Osmaniye",
    "81": "Düzce",
}

ALIASES = {
    "afyon": "Afyonkarahisar",
    "içel": "Mersin",
    "icel": "Mersin",
    "izmit": "Kocaeli",
    "adapazarı": "Sakarya",
    "adapazari": "Sakarya",
    "antakya": "Hatay",
    "iskenderun": "Hatay",
    "k.maraş": "Kahramanmaraş",
    "k.maras": "Kahramanmaraş",
    "ş.urfa": "Şanlıurfa",
}


def tr_lower(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


PROVINCE_LOOKUP = {tr_lower(v): v for v in PLATES.values()}
PROVINCE_LOOKUP.update({tr_lower(k): v for k, v in ALIASES.items()})
# ASCII fallback (Istanbul, Izmir, Mugla, Eskisehir, vb.)
ASCII_MAP = str.maketrans("çğıöşü", "cgiosu")
for k, v in list(PROVINCE_LOOKUP.items()):
    PROVINCE_LOOKUP.setdefault(k.translate(ASCII_MAP), v)

POSTA_RE = re.compile(r"\b(0[1-9]|[1-7][0-9]|8[01])\d{3}\b")
PROV_PAT = re.compile(
    r"(?:^|[\s,/\-])(" + "|".join(re.escape(k) for k in sorted(PROVINCE_LOOKUP, key=len, reverse=True)) + r")(?=$|[\s,./\-])"
)


def detect_province_from_address(addr: str) -> tuple[str, str]:
    """(il_adi, yontem) döner."""
    if not addr or not addr.strip():
        return "", ""
    # 1. Son posta kodu
    posta_matches = POSTA_RE.findall(addr)
    if posta_matches:
        code = posta_matches[-1]
        if code in PLATES:
            return PLATES[code], f"POSTA_{code}"

    # 2. Adresteki son il adı
    low = tr_lower(addr)
    matches = list(PROV_PAT.finditer(low))
    if matches:
        token = matches[-1].group(1)
        return PROVINCE_LOOKUP[token], "IL_ADI"

    return "", ""


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        """
        SELECT id, kulup_adi, il, okul_mu, adres, telefon, web_sitesi, google_maps_url
        FROM kulupler
        WHERE adres IS NOT NULL AND TRIM(adres) != ''
        ORDER BY id
        """
    ).fetchall()

    empty_str = conn.execute("SELECT COUNT(*) FROM kulupler WHERE adres = ''").fetchone()[0]

    issues = []
    stats = {"UYUMLU": 0, "CELISKI": 0, "IL_BOS_ADRES_DOLU": 0, "ADRES_IL_BELIRSIZ": 0}

    for r in rows:
        addr_il, method = detect_province_from_address(r["adres"])
        db_il = (r["il"] or "").strip()

        if not addr_il:
            status = "ADRES_IL_BELIRSIZ"
        elif not db_il:
            status = "IL_BOS_ADRES_DOLU"
        elif tr_lower(addr_il) == tr_lower(db_il):
            status = "UYUMLU"
        else:
            status = "CELISKI"

        stats[status] += 1
        if status != "UYUMLU":
            issues.append({
                "id": r["id"],
                "durum": status,
                "kulup_adi": r["kulup_adi"],
                "okul_mu": r["okul_mu"],
                "db_il": db_il,
                "adres_il": addr_il,
                "tespit_yontemi": method,
                "adres": r["adres"],
                "telefon": r["telefon"] or "",
                "web_sitesi": r["web_sitesi"] or "",
                "google_maps_url": r["google_maps_url"] or "",
            })

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT_PATH, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "durum", "kulup_adi", "okul_mu", "db_il", "adres_il",
                "tespit_yontemi", "adres", "telefon", "web_sitesi", "google_maps_url",
            ],
        )
        writer.writeheader()
        writer.writerows(issues)

    print(f"Dolu adresli kulup sayisi: {len(rows)} (bos string '': {empty_str})")
    for k, v in stats.items():
        print(f"  - {k}: {v}")
    print(f"Rapor: {REPORT_PATH}")


if __name__ == "__main__":
    main()
