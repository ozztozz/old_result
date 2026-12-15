# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.12: Olağandışı Noktalama ve İl/Takım Eklerinin Temizlenmesi

Temizlenen kalıplar:
1. (TAKIM) son eki
2. Çift virgül (,,) ve alt çizgi (_)
3. Sondaki kırık ', FER', ', İz' ve ' .' kalıntıları
4. Kapanmamış '(' parantezleri kapatma
5. Baştaki 'İl, ' veya 'İl/ ' önekleri (yalnızca il veya bilinen il önekleri)
6. Sondaki ', İlçe/İl' ve ' (İl)' parantezleri (isim çakışması farklı ilde ise il parantezi korunur)

Aynı adla çakışma varsa YALNIZCA aynı il (il1 == il2, ikisi de dolu) ve aynı okul_mu ise birleştirilir.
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

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

PROVINCES_81 = {
    "adana", "adıyaman", "afyon", "afyonkarahisar", "ağrı", "aksaray", "amasya", "ankara",
    "antalya", "ardahan", "artvin", "aydın", "balıkesir", "bartın", "batman", "bayburt",
    "bilecik", "bingöl", "bitlis", "bolu", "burdur", "bursa", "çanakkale", "çankırı",
    "çorum", "denizli", "diyarbakır", "düzce", "edirne", "elazığ", "erzincan", "erzurum",
    "eskişehir", "gaziantep", "giresun", "gümüşhane", "hakkari", "hatay", "ığdır", "isparta",
    "istanbul", "izmir", "kahramanmaraş", "karabük", "karaman", "kars", "kastamonu", "kayseri",
    "kırıkkale", "kırklareli", "kırşehir", "kilis", "kocaeli", "konya", "kütahya", "malatya",
    "manisa", "mardin", "mersin", "muğla", "muş", "nevşehir", "niğde", "ordu", "osmaniye",
    "rize", "sakarya", "samsun", "siirt", "sinop", "sivas", "şanlıurfa", "şırnak", "tekirdağ",
    "tokat", "trabzon", "tunceli", "uşak", "van", "yalova", "yozgat", "zonguldak",
    "ist.kadiköy", "ist.kadıköy",
}

TAKIM_RE = re.compile(r"\s*\(TAKIM\)\s*$", re.IGNORECASE)
TRAIL_FRAG_RE = re.compile(r",\s*(?:FER|İz)\s*$")
TRAIL_DOT_RE = re.compile(r"\s+\.$")
LEADING_IL_COMMA_RE = re.compile(r"^([^,/]+?)\s*,\s+(.+)$")
LEADING_IL_SLASH_RE = re.compile(r"^([^/]+?)\s*/\s*(.+)$")
TRAILING_COMMA_PART_RE = re.compile(r"^(.+?)\s*,\s*([^,]+(?:\s*,\s*[^,]+)?)$")
TRAILING_PARENS_IL_RE = re.compile(r"^(.+?)\s*\(([^()]+)\)\s*$")


def tr_lower(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


def clean_special_punct(name: str, club_il: str) -> str:
    s = name.strip()

    # 1. Çift virgül ve alt çizgi
    if ",," in s:
        s = re.sub(r",+", " ", s)
    if "_" in s:
        s = s.replace("_", " ")

    # 2. (TAKIM), sondaki ', FER', ', İz', ' .'
    s = TAKIM_RE.sub("", s)
    s = TRAIL_FRAG_RE.sub("", s)
    s = TRAIL_DOT_RE.sub("", s)

    # 3. Kapanmamış '(' parantez
    if s.count("(") == 1 and s.count(")") == 0:
        s = re.sub(r"\(\s+", "(", s)
        s = s + ")"

    # 4. Baştaki 'İl, ' veya 'İl/'
    m = LEADING_IL_COMMA_RE.match(s)
    if m:
        prefix_l = tr_lower(m.group(1).strip())
        if prefix_l in PROVINCES_81 or prefix_l == tr_lower(club_il):
            s = m.group(2).strip()

    m = LEADING_IL_SLASH_RE.match(s)
    if m:
        prefix_l = tr_lower(m.group(1).strip())
        if prefix_l in PROVINCES_81 or (club_il and prefix_l == tr_lower(club_il)):
            s = m.group(2).strip()

    # 5. Sondaki ', İlçe' / ', İl' (eğer virgülden sonraki parça il/ilçe ise; çoklu kulüp adında değilse)
    if "," in s and not s.lower().startswith("mersin avcilik"):
        parts = [p.strip() for p in s.split(",")]
        if len(parts) >= 2 and all(len(p) <= 25 for p in parts[1:]):
            s = parts[0]

    # 6. Sondaki '(İl)' parantezi
    m = TRAILING_PARENS_IL_RE.match(s)
    if m:
        inner = m.group(2).strip()
        if tr_lower(inner) in PROVINCES_81 or (club_il and tr_lower(inner) == tr_lower(club_il)):
            s = m.group(1).strip()

    s = re.sub(r"\s+", " ", s).strip()
    return s


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, il, okul_mu, toplam_yaris_sayisi FROM kulupler ORDER BY id"
        ).fetchall()
    }

    by_lower = {}
    for cid, c in clubs.items():
        key = tr_lower(c["kulup_adi"])
        by_lower.setdefault(key, []).append(c)

    actions = []
    skipped_collision = []

    for cid, c in clubs.items():
        old_name = c["kulup_adi"]
        new_name = clean_special_punct(old_name, c["il"] or "")
        if new_name == old_name or not new_name:
            continue

        matches = [m for m in by_lower.get(tr_lower(new_name), []) if m["id"] != cid]
        if matches:
            # Yalnızca aynı il ve aynı okul_mu olanla birleştir
            il1 = tr_lower(c["il"] or "")
            same = [
                m for m in matches
                if il1 and tr_lower(m["il"] or "") == il1 and m["okul_mu"] == c["okul_mu"]
            ]
            if same:
                target = max(same, key=lambda x: x["toplam_yaris_sayisi"])
                actions.append({
                    "id": cid,
                    "eski_ad": old_name,
                    "yeni_ad": new_name,
                    "il": c["il"] or "",
                    "islem": "BIRLESTIR_CAKISMA",
                    "hedef_id": target["id"],
                    "hedef_ad": target["kulup_adi"],
                })
            else:
                skipped_collision.append((cid, old_name, new_name, c["il"]))
        else:
            actions.append({
                "id": cid,
                "eski_ad": old_name,
                "yeni_ad": new_name,
                "il": c["il"] or "",
                "islem": "ISIM_TEMIZLE",
                "hedef_id": cid,
                "hedef_ad": new_name,
            })
            by_lower.setdefault(tr_lower(new_name), []).append({**c, "kulup_adi": new_name})

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_12_noktalama_ozel_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "il", "islem", "hedef_id", "hedef_ad"],
        )
        writer.writeheader()
        writer.writerows(actions)

    merges = sum(1 for a in actions if a["islem"] == "BIRLESTIR_CAKISMA")
    renames = len(actions) - merges
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (Isim temizle: {renames}, Cakisan birlestirme: {merges})")
    print(f"Farkli il cakismasi nedeniyle atlanan: {len(skipped_collision)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "BIRLESTIR_CAKISMA":
                    merge_club(cur, a["id"], a["hedef_id"])
            for a in actions:
                if a["islem"] == "ISIM_TEMIZLE":
                    cur.execute(
                        "UPDATE kulupler SET kulup_adi = ? WHERE id = ?",
                        (a["hedef_ad"], a["id"]),
                    )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise
    conn.close()


if __name__ == "__main__":
    main()
