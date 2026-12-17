# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.1: Boş/Sayısal Çöp Kayıtlar ve td./disk./D. Ön Eklerinin Temizlenmesi

Kapsam:
1. Boş sporcu_adi ('') (5 kayıt) ve sayısal çöp Takım kayıtları ('1.00'..'8.00', '3', '5') (10 kayıt):
   bağlı sahte yaris_sonuclari ve tarihçe satırlarıyla birlikte silinir.
2. td. (4), disk. (46) ve D./D.07 (22) ön ekli sporcular:
   - D.07 gibi doğum yılı ön eki varsa dogum_yili boşsa doldurulur.
   - Ön ek temizlenir; mevcut sporcular içinde (norm_ad, dogum_yili, cinsiyet) uyumlu tekil eşleşme varsa
     birleştirilir, yoksa sporcu_adi güncellenir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TR_UPPER = str.maketrans("çğıöşüi", "ÇĞİÖŞÜİ")
ASCII_MAP = str.maketrans("ÇĞİÖŞÜ", "CGIOSU")
PREFIX_RE = re.compile(r"^(?:disk\.|td\.|D\.(\d{2})\s+|D\.\s*)[\[\(\s]*", re.IGNORECASE)


def norm_key(name: str) -> str:
    s = re.sub(r"\s+", " ", (name or "").strip()).translate(TR_UPPER).upper().translate(ASCII_MAP)
    return re.sub(r"[^A-Z0-9]", "", s)


def merge_athlete(cur: sqlite3.Cursor, src_id: int, dst_id: int):
    # 1. yaris_sonuclari aktar
    cur.execute("UPDATE yaris_sonuclari SET sporcu_id = ? WHERE sporcu_id = ?", (dst_id, src_id))
    # 2. sporcu_kulup_tarihce: çakışmayanları aktar, çakışanları sil
    existing_clubs = {
        r[0] for r in cur.execute("SELECT kulup_id FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (dst_id,)).fetchall()
    }
    for tr_id, kid in cur.execute("SELECT id, kulup_id FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (src_id,)).fetchall():
        if kid in existing_clubs:
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE id = ?", (tr_id,))
        else:
            cur.execute("UPDATE sporcu_kulup_tarihce SET sporcu_id = ? WHERE id = ?", (dst_id, tr_id))
            existing_clubs.add(kid)
    # 3. Eksik meta alanları aktar
    src = cur.execute("SELECT dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular WHERE id = ?", (src_id,)).fetchone()
    dst = cur.execute("SELECT dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular WHERE id = ?", (dst_id,)).fetchone()
    if src and dst:
        new_dy = dst[0] if dst[0] is not None else src[0]
        new_c = dst[1] if dst[1] else src[1]
        new_bk = dst[2] if dst[2] is not None else src[2]
        cur.execute(
            "UPDATE sporcular SET dogum_yili = ?, cinsiyet = ?, birincil_kulup_id = ? WHERE id = ?",
            (new_dy, new_c, new_bk, dst_id),
        )
    # 4. Kaynak sporcuyu sil
    cur.execute("DELETE FROM sporcular WHERE id = ?", (src_id,))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    all_sp = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, toplam_yaris_sayisi FROM sporcular ORDER BY id"
    ).fetchall()

    by_norm = defaultdict(list)
    for r in all_sp:
        k = norm_key(r["sporcu_adi"])
        if k:
            by_norm[k].append(dict(r))

    actions = []

    for r in all_sp:
        sid = r["id"]
        name = r["sporcu_adi"] or ""
        stripped = name.strip()

        # 1. Boş veya yalnızca sayı/ondalık çöp
        if stripped == "" or re.fullmatch(r"\d+(?:\.\d+)?", stripped):
            ys_cnt = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,)).fetchone()[0]
            actions.append({
                "id": sid,
                "eski_ad": repr(name) if stripped == "" else name,
                "yeni_ad": "",
                "eski_dy": r["dogum_yili"] or "",
                "yeni_dy": "",
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "SIL_COP",
                "hedef_id": "",
                "hedef_ad": f"ys={ys_cnt}",
            })
            continue

        # 2. disk. / td. / D. ön ekleri
        m = PREFIX_RE.match(name)
        if not m:
            continue

        new_dy = r["dogum_yili"]
        if m.group(1) and new_dy is None:
            yy = int(m.group(1))
            new_dy = 2000 + yy if yy <= 35 else 1900 + yy

        clean_name = PREFIX_RE.sub("", name, count=1).strip()
        clean_name = re.sub(r"\s+", " ", clean_name)

        # Mevcut sporcularda uyumlu hedef ara
        nk = norm_key(clean_name)
        cands = [
            c for c in by_norm.get(nk, [])
            if c["id"] != sid
            and (new_dy is None or c["dogum_yili"] is None or c["dogum_yili"] == new_dy)
            and (
                not r["cinsiyet"]
                or not c["cinsiyet"]
                or r["cinsiyet"].upper() == c["cinsiyet"].upper()
            )
        ]

        if len(cands) == 1:
            target = cands[0]
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": clean_name,
                "eski_dy": r["dogum_yili"] or "",
                "yeni_dy": new_dy or "",
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "BIRLESTIR",
                "hedef_id": target["id"],
                "hedef_ad": target["sporcu_adi"],
            })
        else:
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": clean_name,
                "eski_dy": r["dogum_yili"] or "",
                "yeni_dy": new_dy or "",
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "AD_TEMIZLE",
                "hedef_id": sid,
                "hedef_ad": clean_name,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_1_cop_ve_onek_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "eski_dy", "yeni_dy", "cinsiyet", "islem", "hedef_id", "hedef_ad"],
        )
        w.writeheader()
        w.writerows(actions)

    sil_cnt = sum(1 for a in actions if a["islem"] == "SIL_COP")
    mrg_cnt = sum(1 for a in actions if a["islem"] == "BIRLESTIR")
    ren_cnt = sum(1 for a in actions if a["islem"] == "AD_TEMIZLE")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (SIL_COP: {sil_cnt}, BIRLESTIR: {mrg_cnt}, AD_TEMIZLE: {ren_cnt})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                sid = a["id"]
                if a["islem"] == "SIL_COP":
                    cur.execute("DELETE FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcular WHERE id = ?", (sid,))
                elif a["islem"] == "AD_TEMIZLE":
                    cur.execute(
                        "UPDATE sporcular SET sporcu_adi = ?, dogum_yili = ? WHERE id = ?",
                        (a["yeni_ad"], a["yeni_dy"] or None, sid),
                    )
                elif a["islem"] == "BIRLESTIR":
                    if a["yeni_dy"]:
                        cur.execute("UPDATE sporcular SET dogum_yili = COALESCE(dogum_yili, ?) WHERE id = ?", (a["yeni_dy"], sid))
                    merge_athlete(cur, sid, int(a["hedef_id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise
    conn.close()


if __name__ == "__main__":
    main()
