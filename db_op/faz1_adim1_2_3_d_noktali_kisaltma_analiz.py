# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.3.d: Noktalı ve Noktasız Kısaltma Kullanan Kulüplerin Tespiti ve
Birleştirilmesi

Kapsam:
- Önceki okul/kulüp kısaltma artıkları: G.S. -> Gençlik Spor, A.I.H.Lisesi -> Anadolu İmam Hatip Lisesi,
  I.H.O. -> İmam Hatip Ortaokulu, İ.O. -> İlkokulu, I.ö. -> İlköğretim, O.O.(FERD -> Ortaokulu
- Çok harfli noktalı kısaltmalar: U.A.E -> UAE, K.K.T.C. -> KKTC, V.A.M.O.S. -> Vamos,
  İ.Y.İ.K. -> İYİK, A.Y.S.İ -> AYSİ, T.E.D.A.Ş. -> TEDAŞ, T.S.Y.D. -> TSYD, T.D.İ. -> TDİ,
  İ.T.Ü. -> İTÜ, G.S.İ.M. -> GSİM, V.K.V. -> VKV, S.E.V. -> SEV, E.C.A. -> ECA, T.O.B.B. -> TOBB vb.
- Hariç tutulanlar (1.2.4 benzerlik adımına bırakılanlar):
  15561 (Ted Ankara Koleji V.Ö.O.O), 16409 (Ted Ankara Koleji V. Ö. L.),
  14419 (Gaziantep Kolej Vakfı Ö.O.), 14278 (O.S.K.), 16588 (Emine Örnek E.K. TD)

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import format_club_display_name, tr_fold
from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

EXCLUDE_IDS = {
    14278,  # İstanbul İTÜ Geliştirme Vakfı O.S.K. (1.2.4'te incelenecek)
    14419,  # Gaziantep Kolej Vakfı Ö.O. (1.2.4'te incelenecek)
    15561,  # Ted Ankara Koleji V.Ö.O.O (1.2.4'te incelenecek)
    16409,  # Ted Ankara Koleji V. Ö. L. (1.2.4'te incelenecek)
    16588,  # Emine Örnek E.K. TD (1.2.4'te incelenecek)
}

DOTTED_ACRONYM_RE = re.compile(
    r"(?<![A-Za-zÇĞİÖŞÜçğıöşü])(?:[A-Za-zÇĞİÖŞÜçğıöşü]\.\s*){2,}[A-Za-zÇĞİÖŞÜçğıöşü]?\.?(?![A-Za-zÇĞİÖŞÜçğıöşü])"
)

CANONICAL_ACRONYM_MAP = {
    "vamos": "Vamos",
    "uae": "UAE",
    "kktc": "KKTC",
    "iyik": "İYİK",
    "aysi": "AYSİ",
    "tedas": "TEDAŞ",
    "tsyd": "TSYD",
    "tdi": "TDİ",
    "itu": "İTÜ",
    "imkb": "İMKB",
    "ito": "İTO",
    "omu": "OMÜ",
    "gsim": "GSİM",
    "vkv": "VKV",
    "sev": "SEV",
    "eca": "ECA",
    "tobb": "TOBB",
    "ted": "TED",
    "issk": "İSSK",
    "meb": "MEB",
    "odtu": "ODTÜ",
    "dsi": "DSİ",
    "ibb": "İBB",
    "osb": "OSB",
    "btso": "BTSO",
}


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def clean_and_strip_dotted(name: str) -> str:
    s = name
    # Önce özel okul/kulüp kalıpları
    s = re.sub(r"O\.O\.\(FERD\b\.?", "Ortaokulu", s)
    s = re.sub(r"A\.I\.H\.Lisesi\b", "Anadolu İmam Hatip Lisesi", s)
    s = re.sub(r"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])I\.H\.O\.?(?=\s|$)", "İmam Hatip Ortaokulu", s)
    s = re.sub(r"(?<![A-Za-zÇĞİÖŞÜçğıöşü])İ\.O\.?(?=\s|$)", "İlkokulu", s)
    s = re.sub(r"Ö\.şişli Terakki I\.ö\.", "Özel Şişli Terakki İlköğretim", s)
    s = re.sub(r"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])G\.S\.(?=\s|$)", "Gençlik Spor", s)

    # Kalan çok harfli noktalı kısaltmaları noktasız kanonik biçime çevir
    def _repl(m):
        raw = m.group(0)
        letters = re.sub(r"[.\s]+", "", raw)
        if len(letters) < 2:
            return raw
        key = tr_fold(letters)
        if key in CANONICAL_ACRONYM_MAP:
            rep = CANONICAL_ACRONYM_MAP[key]
        elif letters.isupper():
            rep = letters
        else:
            rep = format_club_display_name(letters)
        # Eğer kısaltma sonrası boşluksuz harf geliyorsa (T.D.İ.Yüzme) boşluk bırak
        return rep + (" " if raw.endswith(".") else "")

    # Yalnızca noktalı kısaltma varsa uygula
    if DOTTED_ACRONYM_RE.search(s):
        s = DOTTED_ACRONYM_RE.sub(_repl, s)

    if s != name:
        s = re.sub(r"([A-ZÇĞİÖŞÜ]{2,})\.([A-Za-zÇĞİÖŞÜçğıöşü])", r"\1 \2", s)
        s = re.sub(r"\s+([-,/)])", r"\1", s)
        s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def fold_no_dots(name: str) -> str:
    s = DOTTED_ACRONYM_RE.sub(lambda m: re.sub(r"[.\s]+", "", m.group(0)) + " ", name)
    s = re.sub(r"[.\s]+", " ", tr_fold(s)).strip()
    return s


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi, toplam_sporcu_sayisi FROM kulupler ORDER BY id"
    ).fetchall()

    folded_map = {}
    for r in rows:
        if "*" in r["kulup_adi"]:
            continue
        fk = fold_no_dots(r["kulup_adi"])
        folded_map.setdefault(fk, []).append(dict(r))

    report_rows = []
    for r in rows:
        cid = r["id"]
        name = r["kulup_adi"]
        if "*" in name or cid in EXCLUDE_IDS:
            continue
        new_name = clean_and_strip_dotted(name)
        if new_name == name:
            continue

        matches = DOTTED_ACRONYM_RE.findall(name)
        fk = fold_no_dots(new_name)
        group = [g for g in folded_map.get(fk, []) if g["id"] != cid and g["id"] not in EXCLUDE_IDS]

        if group:
            dotless_existing = [g for g in group if not DOTTED_ACRONYM_RE.search(g["kulup_adi"])]
            if dotless_existing:
                dotless_existing.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
                master = dotless_existing[0]
                islem = "BIRLESTIR_MEVCUT_NOKTASIZ"
                hedef_id = master["id"]
                hedef_ad = master["kulup_adi"]
                hedef_il = master["il"] or ""
                hedef_ys = master["toplam_yaris_sayisi"]
            else:
                all_in_group = [dict(r)] + group
                all_in_group.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
                master = all_in_group[0]
                if master["id"] == cid:
                    islem = "ISIM_GUNCELLE_ANA"
                    hedef_id = cid
                    hedef_ad = new_name
                    hedef_il = r["il"] or ""
                    hedef_ys = r["toplam_yaris_sayisi"]
                else:
                    islem = "BIRLESTIR_GRUP_ICI"
                    hedef_id = master["id"]
                    hedef_ad = clean_and_strip_dotted(master["kulup_adi"])
                    hedef_il = master["il"] or ""
                    hedef_ys = master["toplam_yaris_sayisi"]
        else:
            islem = "ISIM_GUNCELLE"
            hedef_id = cid
            hedef_ad = new_name
            hedef_il = r["il"] or ""
            hedef_ys = r["toplam_yaris_sayisi"]

        report_rows.append({
            "id": cid,
            "eski_ad": name,
            "bulunan_kisaltmalar": " | ".join(m.strip() for m in matches),
            "yeni_ad": new_name,
            "islem": islem,
            "hedef_id": hedef_id,
            "hedef_ad": hedef_ad,
            "il": r["il"] or "",
            "hedef_il": hedef_il,
            "okul_mu": r["okul_mu"],
            "yaris_sayisi": r["toplam_yaris_sayisi"],
            "hedef_yaris_sayisi": hedef_ys,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_3_d_noktali_kisaltma_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "bulunan_kisaltmalar", "yeni_ad",
                "islem", "hedef_id", "hedef_ad", "il", "hedef_il",
                "okul_mu", "yaris_sayisi", "hedef_yaris_sayisi",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    counts = {}
    for rr in report_rows:
        counts[rr["islem"]] = counts.get(rr["islem"], 0) + 1

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam etkilenen kayıt: {len(report_rows)}")
    print("İşlem dağılımı:", counts)
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for rr in report_rows:
                if rr["islem"] in ("ISIM_GUNCELLE", "ISIM_GUNCELLE_ANA"):
                    cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (rr["yeni_ad"], rr["id"]))
            for rr in report_rows:
                if rr["islem"] in ("BIRLESTIR_MEVCUT_NOKTASIZ", "BIRLESTIR_GRUP_ICI"):
                    merge_club(cur, rr["id"], rr["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
