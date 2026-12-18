# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.4.g: Kalan (fd)/(td)/(tk)/(ferdi) Ön/Son Ekleri ve Yapışık Yıl Temizliği

Kapsam (~464 kayıt):
1. Baştaki/sondaki (fd), (td), (tk), (ferdi), (f), (t), (e), (k), (b), (a), (ma), fd., td. temizlenir.
2. Soyada yapışık 2 haneli doğum yılı (ör. 'Sağlam11 (TK)' -> 'Muhammed İkbal SAĞLAM', dy=2011)
   veya 1 haneli yaş eki ('Marıe8 (TK)' -> 'B. Baraa Mohamad Hussen MARİE') ayrıştırılır.
3. Temizlenen ad mevcut sporcularda (norm_ad, uyumlu dy, cinsiyet) altında tekil eşleşirse
   -> BIRLESTIR; eşleşmezse -> TEMIZLE.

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

TAG_RE = re.compile(
    r"^(?:\(\s*(?:fd|td|tk|ferdi|f|t|e|k|b|a|ma)\s*\)|(?:fd|tk|td)\.)\s*|"
    r"\s*\(\s*(?:fd|td|tk|ferdi|f|t|e|k|b|a|ma)\s*\)$",
    re.IGNORECASE,
)

TEAM_IDS = {118230, 155886, 155993, 158293}

EXPLICIT_PAREN_FIX = {
    155980: ("Poyraz Eymen ÖZEN", None),
    170373: ("Alara DİNÇ", None),
    170415: ("Teoman ER", None),
    170683: ("KARAASLAN", None),
    171290: ("Esila KİREMİT", None),
    171305: ("Ada TİRYAKİ", None),
    171317: ("Sinan Sert DERVİŞOĞLU", 2012),
    171318: ("Ebrar Zenan BAL", None),
}


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def tr_title_part(w: str) -> str:
    if not w:
        return w
    first = "İ" if w[0] in ("i", "İ") else ("I" if w[0] in ("ı", "I") else w[0].upper())
    rest = w[1:].replace("İ", "i").replace("I", "ı").lower()
    return first + rest


def format_ad_soyad(raw: str) -> str:
    toks = [t for t in raw.split() if t]
    if len(toks) < 2:
        return tr_upper(raw.strip())
    return " ".join([tr_title_part(t) for t in toks[:-1]] + [tr_upper(toks[-1])])


def two_digit_to_year(d2: str) -> int | None:
    if not d2.isdigit() or len(d2) != 2:
        return None
    v = int(d2)
    return 2000 + v if v <= 26 else 1900 + v


def clean_tag_and_year(name: str) -> tuple[str, int | None]:
    s = name.strip()
    prev = None
    while prev != s:
        prev = s
        s = TAG_RE.sub("", s).strip()
    dy = None
    m2 = re.search(r"^(.*?)(?<=[A-Za-zÇĞİÖŞÜçğıöşü])(\d{2})$", s)
    if m2:
        s = m2.group(1).strip()
        dy = two_digit_to_year(m2.group(2))
    else:
        m1 = re.search(r"^(.*?)(?<=[A-Za-zÇĞİÖŞÜçğıöşü])(\d)$", s)
        if m1:
            s = m1.group(1).strip()
    return format_ad_soyad(s), dy


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    by_norm = defaultdict(list)
    all_rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"
    ).fetchall()
    for r in all_rows:
        nm = r["sporcu_adi"] or ""
        if nm and not nm.startswith("Maskeli") and r["cinsiyet"] != "Takım":
            by_norm[norm_tr(nm)].append(dict(r))

    actions = []
    for r in all_rows:
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        if not nm or nm.startswith("Maskeli") or r["cinsiyet"] == "Takım":
            continue
        if sid in TEAM_IDS:
            actions.append({
                "id": sid,
                "eski_ad": nm,
                "yeni_ad": nm,
                "eski_dy": r["dogum_yili"] or "",
                "yeni_dy": r["dogum_yili"] or "",
                "cinsiyet": "Takım",
                "islem": "TAKIM_ISARETLE",
                "hedef_id": sid,
            })
            continue
        if sid in EXPLICIT_PAREN_FIX:
            new_name, ext_dy = EXPLICIT_PAREN_FIX[sid]
        elif TAG_RE.search(nm):
            new_name, ext_dy = clean_tag_and_year(nm)
        else:
            continue
        if not new_name:
            continue
        eff_dy = r["dogum_yili"] if r["dogum_yili"] is not None else ext_dy
        cins = r["cinsiyet"]

        cands = [
            c for c in by_norm.get(norm_tr(new_name), [])
            if c["id"] != sid
            and (eff_dy is None or c["dogum_yili"] is None or eff_dy == c["dogum_yili"])
            and (not cins or not c["cinsiyet"] or cins.upper() == c["cinsiyet"].upper())
        ]
        if len(cands) == 1:
            t = cands[0]
            actions.append({
                "id": sid,
                "eski_ad": nm,
                "yeni_ad": t["sporcu_adi"],
                "eski_dy": r["dogum_yili"] or "",
                "yeni_dy": eff_dy or "",
                "cinsiyet": cins or "",
                "islem": "BIRLESTIR",
                "hedef_id": t["id"],
            })
        else:
            actions.append({
                "id": sid,
                "eski_ad": nm,
                "yeni_ad": new_name,
                "eski_dy": r["dogum_yili"] or "",
                "yeni_dy": eff_dy or "",
                "cinsiyet": cins or "",
                "islem": "TEMIZLE",
                "hedef_id": sid,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_4_g_fd_tk_ferdi_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "eski_dy", "yeni_dy", "cinsiyet", "islem", "hedef_id"],
        )
        w.writeheader()
        w.writerows(actions)

    b_cnt = sum(1 for a in actions if a["islem"] == "BIRLESTIR")
    t_cnt = sum(1 for a in actions if a["islem"] == "TEMIZLE")
    tk_cnt = sum(1 for a in actions if a["islem"] == "TAKIM_ISARETLE")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (BIRLESTIR: {b_cnt}, TEMIZLE: {t_cnt}, TAKIM_ISARETLE: {tk_cnt})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "TAKIM_ISARETLE":
                    cur.execute("UPDATE sporcular SET cinsiyet = 'Takım' WHERE id = ?", (a["id"],))
                elif a["islem"] == "TEMIZLE":
                    if a["yeni_dy"] and not a["eski_dy"]:
                        cur.execute(
                            "UPDATE sporcular SET sporcu_adi = ?, dogum_yili = ? WHERE id = ?",
                            (a["yeni_ad"], int(a["yeni_dy"]), a["id"]),
                        )
                    else:
                        cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["yeni_ad"], a["id"]))
                else:
                    if a["yeni_dy"]:
                        cur.execute(
                            "UPDATE sporcular SET dogum_yili = COALESCE(dogum_yili, ?) WHERE id = ?",
                            (int(a["yeni_dy"]), a["hedef_id"]),
                        )
                    merge_athlete(cur, a["id"], int(a["hedef_id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
