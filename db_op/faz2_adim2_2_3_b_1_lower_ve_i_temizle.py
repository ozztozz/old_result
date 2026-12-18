# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.3.b.1: ALL_LOWER + Büyük Harf İçindeki Küçük 'i' Düzeltmesi

Kapsam:
1. ALL_LOWER (~46 kayıt):
   - DSQ/DNF açıklama metni olanlar (ham_satir'da sporcu adı yoksa) -> SIL_DNF_METIN.
   - Gerçek isim olanlar -> Türkçe Title Case + son kelime BÜYÜK (Ad SOYAD).
2. UPPER_WITH_LOWER_i (~550 kayıt):
   - Kelime bazında büyük/küçük harf yapısı KORUNUR (böylece 'TİRYAKi Arda Sabri'
     gibi SOYAD Ad kayıtlarındaki büyük-harf soyad sinyali kaybolmaz).
   - Yalnızca büyük harfli kelimedeki küçük 'i' -> 'İ' yapılır (ör. 'BİLGiN' -> 'BİLGİN',
     'TİRYAKi Arda Sabri' -> 'TİRYAKİ Arda Sabri') ve küçük 'i' ile başlayan
     kelimelerde baş harf 'İ' yapılır (ör. 'ismail' -> 'İsmail').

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

LOWER_DSQ_RE = re.compile(
    r"^(?:yarış(?:\s|$)|metrede\b|metre\s|mt\.?de\b|mtde\b|m'de\b|m\s+de\b|m\s+yarış|nci\s+m\.de\b|"
    r"kollar\s|ayak\s|dönüş|çıkış|duvara|serbest\s+(?:stil|kol|vuruş)|kurbağalama\s|kelebek\s+(?:bitiriş|ayak|kol|stil)|sırtüstü\s|sırt\s+stilinde|"
    r"haricinde\b|hareketi\s+haricinde\b|atmadığından\b|kullanmadığından\b|etmediğinden\b|"
    r"vekol\s*cekisi|vuruşu\s+yaptığında\b)|"
    r"\b(?:atılmadığı|atmadığından|kullanmadığından|etmediğinden|dokunmadığı|olmadığı|yaptığı|"
    r"yaptığında|yaptigindan|bozduğu|yarıştığından|pozisyonunu|terk\s+etti|terk\s+etmediğinden)\b",
    re.IGNORECASE,
)

PREFIX_TERK_MAP = {
    117042: "Fırat Ali BAL",
    161136: "Sadık ALTINTAŞ",
}

# Büyük harf içeren kelimedeki 'i' (ör. BİLGiN, TİRYAKi, iZMİR)
UPPER_TOK_WITH_i_RE = re.compile(r"[A-ZÇĞİÖŞÜ]i|i[A-ZÇĞİÖŞÜ]")


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def tr_title_word(w: str) -> str:
    if not w:
        return w
    first = "İ" if w[0] == "i" else ("I" if w[0] == "ı" else w[0].upper())
    rest = w[1:].replace("İ", "i").replace("I", "ı").lower()
    return first + rest


def format_ad_soyad_from_lower(name: str) -> str:
    toks = name.split()
    if len(toks) == 1:
        return tr_upper(toks[0])
    return " ".join([tr_title_word(t) for t in toks[:-1]] + [tr_upper(toks[-1])])


def fix_upper_lower_i_preserve_case(name: str) -> str:
    toks = name.split(" ")
    out = []
    for t in toks:
        if not t:
            out.append(t)
            continue
        if "." in t:
            # Nokta ile ayrılmış kısaltma+isim (ör. M.Miray) için parça bazlı koru
            out.append(t)
            continue
        if UPPER_TOK_WITH_i_RE.search(t):
            # Kelime büyük harf ağırlıklıysa (en az 2 büyük harf veya i+BÜYÜK) tümünü Türkçe büyük yap
            upper_cnt = sum(1 for ch in t if ch.isupper())
            if upper_cnt >= 2 or re.search(r"i[A-ZÇĞİÖŞÜ]", t):
                out.append(tr_upper(t))
                continue
        if t.startswith("i") and t[1:].islower():
            out.append("İ" + t[1:])
        else:
            out.append(t)
    return " ".join(out)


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

        if sid in PREFIX_TERK_MAP:
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": PREFIX_TERK_MAP[sid],
                "dogum_yili": r["dogum_yili"] or "",
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "PREFIX_TERK_TEMIZLE",
                "detay": "",
            })
            continue

        # 0. Genel DNF/DSQ metni kontrolü (141258 gibi karışık case dahil)
        if LOWER_DSQ_RE.search(name):
            ys_cnt = conn.execute(
                "SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,)
            ).fetchone()[0]
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": "",
                "dogum_yili": r["dogum_yili"] or "",
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "SIL_LOWER_DSQ",
                "detay": f"ys={ys_cnt}",
            })
            continue

        # 1. ALL_LOWER
        if name == name.lower() and any(ch.isalpha() for ch in name):
            new_name = format_ad_soyad_from_lower(name)
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": new_name,
                "dogum_yili": r["dogum_yili"] or "",
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "LOWER_TO_AD_SOYAD",
                "detay": "",
            })
            continue

        # 2. UPPER_WITH_LOWER_i (kelime casing'ini koruyarak)
        if UPPER_TOK_WITH_i_RE.search(name) or re.search(r"\bi[a-zçğıöşü]{2,}", name):
            new_name = fix_upper_lower_i_preserve_case(name)
            if new_name != name:
                actions.append({
                    "id": sid,
                    "eski_ad": name,
                    "yeni_ad": new_name,
                    "dogum_yili": r["dogum_yili"] or "",
                    "cinsiyet": r["cinsiyet"] or "",
                    "islem": "UPPER_I_DUZELT",
                    "detay": "",
                })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_3_b_1_lower_i_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "dogum_yili", "cinsiyet", "islem", "detay"],
        )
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
                sid = a["id"]
                if a["islem"] == "SIL_LOWER_DSQ":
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
