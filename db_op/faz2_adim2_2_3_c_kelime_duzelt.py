# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.3.c: Bitişik ADSOYAD Ayrıştırma & Bozuk Soyad Boşluklarını Birleştirme

Kapsam:
1. ADSOYAD_AYIR: Tamamı bitişik yazılmış gerçek Ad+Soyad kayıtları
   (ör. KAANGUNDUZTEPE -> Kaan GÜNDÜZTEPE, CAGANGİRAYGUNDUZ -> Cagan Giray GUNDUZ,
   KADİRPOYRAZOKCESİZ -> Kadir Poyraz ÖKÇESİZ, IŞILÖZTÜRK -> Işıl ÖZTÜRK,
   DenizTerzioğlu -> Deniz TERZİOĞLU). Yiğitcan/Mehmetcan gibi tek ön-adlar hariçtir.
2. SOYAD_BOSLUK_BIRLESTIR:
   - Boşluksuz hali aynı (dogum_yili, cinsiyet) uyumlu gerçek çok-kelimeli sporcuyla
     örtüşen bozuk soyad boşlukları (ör. 'Zeynep GİRİ FTİNOGLU' -> 'Zeynep GİRİFTİNOĞLU',
     'Sercan PEHLİV AN' -> 'Sercan PEHLİVAN', 'Bengüsu Z E Kİ' -> 'Bengüsu ZEKİ').
   - Son parçası GLU/OGLU/OĞLU/NOGLU/NOĞLU olan kırık soyadlar
     (ör. 'Ayse ODEMİSLİO GLU' -> 'Ayse ÖDEMİŞLİOĞLU', 'Omer Faruk DERVİS OGLU' -> 'Omer Faruk DERVİŞOĞLU').
   - 'Ä ' mojibake -> 'Ğ' ('Beray ERDOÄ AN' -> 'Beray ERDOĞAN').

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

CLUB_SCHOOL_RE = re.compile(
    r"(?:OKUL|ORTAOKUL|İLKOKUL|ILKOKUL|LLKOKUL|LİSE|LISE|KULÜB|KULUB|"
    r"\bSPOR\b|\bSPORLARI\b|KOLEJ|ÜNİVERSİTE|UNIVERSITE|BELEDİYE|BELEDIYE|GENÇLİK|GENCLIK)",
    re.IGNORECASE,
)

# Tek başına ön-ad olabilen bitişik bileşikler (bölünmez)
SINGLE_FIRSTNAME_SKIP = {"Yiğitcan", "Refikcan", "Mehmetcan"}

EXPLICIT_ADSOYAD_SPLIT = {
    125804: "Işıl ÖZTÜRK",
    126695: "Deniz TERZİOĞLU",
    133382: "Berkem ÖZYALÇIN",
    153001: "Nil KARAKOÇOĞLU",
    154945: "Yigit Alptekin İLGÜN",
}

BROKEN_SUFFIXES = {"GLU", "OGLU", "OĞLU", "NOGLU", "NOĞLU"}


def norm(s: str) -> str:
    return (
        s.replace("İ", "I")
        .replace("ı", "I")
        .replace("Ş", "S")
        .replace("Ğ", "G")
        .replace("Ü", "U")
        .replace("Ö", "O")
        .replace("Ç", "C")
        .upper()
    )


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def fix_broken_suffix(toks: list[str]) -> str | None:
    if len(toks) >= 3 and toks[-1] in BROKEN_SUFFIXES and toks[-2] == toks[-2].upper():
        merged = toks[-2] + toks[-1]
        # ODEMİSLİO + GLU -> ODEMİSLİOĞLU / DERVİS + OGLU -> DERVİŞOĞLU
        merged = re.sub(r"OGLU$", "OĞLU", merged)
        return " ".join(toks[:-2] + [merged])
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"
    ).fetchall()

    # Çok-kelimeli gerçek sporcuların boşluksuz indeksi
    multi_concat = {}
    for r in rows:
        name = r["sporcu_adi"] or ""
        if not name or name.startswith("Maskeli") or r["cinsiyet"] == "Takım" or " " not in name:
            continue
        if CLUB_SCHOOL_RE.search(name):
            continue
        k = norm(name.replace(" ", ""))
        multi_concat.setdefault(k, []).append(dict(r))

    actions = []
    for r in rows:
        sid = r["id"]
        name = r["sporcu_adi"] or ""
        dy = r["dogum_yili"]
        cins = r["cinsiyet"]
        if not name or name.startswith("Maskeli") or cins == "Takım":
            continue
        if CLUB_SCHOOL_RE.search(name):
            continue

        # 0. 'Ä ' mojibake -> 'Ğ'
        if "Ä " in name or "Ä" in name:
            new_name = name.replace("Ä ", "Ğ").replace("Ä", "Ğ")
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": new_name,
                "dogum_yili": dy or "",
                "cinsiyet": cins or "",
                "islem": "MOJIBAKE_DUZELT",
            })
            continue

        # 1. Açık tanımlı bitişik ADSOYAD istisnaları
        if sid in EXPLICIT_ADSOYAD_SPLIT:
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": EXPLICIT_ADSOYAD_SPLIT[sid],
                "dogum_yili": dy or "",
                "cinsiyet": cins or "",
                "islem": "ADSOYAD_AYIR",
            })
            continue

        # 2. Tek kelime bitişik ADSOYAD (büyük harfli ve en az 8 karakter)
        if " " not in name and "-" not in name and "." not in name and len(name) >= 8:
            if name in SINGLE_FIRSTNAME_SKIP:
                continue
            k = norm(name)
            cands = [
                c for c in multi_concat.get(k, [])
                if c["id"] != sid
                and (dy is None or c["dogum_yili"] is None or dy == c["dogum_yili"])
                and (not cins or not c["cinsiyet"] or cins.upper() == c["cinsiyet"].upper())
            ]
            if cands:
                # Tam eşleşen gerçek sporcunun boşluklu adını hedef al
                target_name = cands[0]["sporcu_adi"]
                actions.append({
                    "id": sid,
                    "eski_ad": name,
                    "yeni_ad": target_name,
                    "dogum_yili": dy or "",
                    "cinsiyet": cins or "",
                    "islem": "ADSOYAD_AYIR",
                })
                continue

        # 3. Bozuk soyad boşluğu birleştirme
        toks = name.split()
        if len(toks) >= 3:
            # 3a. Çapraz eşleşme ile (hedef ad daha az kelimeli gerçek sporcu)
            k = norm(name.replace(" ", ""))
            cands = [
                c for c in multi_concat.get(k, [])
                if c["id"] != sid
                and len(c["sporcu_adi"].split()) < len(toks)
                and (dy is None or c["dogum_yili"] is None or dy == c["dogum_yili"])
                and (not cins or not c["cinsiyet"] or cins.upper() == c["cinsiyet"].upper())
            ]
            # Sadece gerçek harf/hece kırılması varsa:
            # 1) Ortada/sonda tek harfli parça (ör. 'P O LAT', 'San D AL', 'Z E Kİ')
            # 2) Son iki kelime de BÜYÜK harf ve son parça <= 8 harf (ör. 'GİRİ FTİNOGLU', 'PEHLİV AN', 'BİLİ KSER')
            has_single_char = any(len(t) == 1 and t.isalpha() for t in toks[1:])
            has_broken_upper_pair = (
                toks[-1] == toks[-1].upper()
                and toks[-2] == toks[-2].upper()
                and any(ch.isalpha() for ch in toks[-1])
                and len(toks[-1]) <= 8
            )
            if cands and (has_single_char or has_broken_upper_pair):
                # Temiz hedef seç: son kelimesi tek parça ve BÜYÜK veya Title Case (bozuk değil)
                clean_cands = [
                    c for c in cands
                    if all(len(t) >= 2 for t in c["sporcu_adi"].split())
                    and (c["sporcu_adi"].split()[-1] == c["sporcu_adi"].split()[-1].upper()
                         or c["sporcu_adi"].split()[-1][1:].islower())
                ]
                if clean_cands:
                    ttoks = clean_cands[0]["sporcu_adi"].split()
                    fixed = " ".join(ttoks[:-1] + [tr_upper(ttoks[-1])])
                    actions.append({
                        "id": sid,
                        "eski_ad": name,
                        "yeni_ad": fixed,
                        "dogum_yili": dy or "",
                        "cinsiyet": cins or "",
                        "islem": "SOYAD_BOSLUK_BIRLESTIR",
                    })
                    continue

            # 3b. Bilinen kırık soyad son eki (GLU, OGLU vb.)
            fixed_sfx = fix_broken_suffix(toks)
            if fixed_sfx and fixed_sfx != name:
                actions.append({
                    "id": sid,
                    "eski_ad": name,
                    "yeni_ad": fixed_sfx,
                    "dogum_yili": dy or "",
                    "cinsiyet": cins or "",
                    "islem": "SOYAD_BOSLUK_BIRLESTIR",
                })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_3_c_kelime_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "dogum_yili", "cinsiyet", "islem"],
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
                cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["yeni_ad"], a["id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
