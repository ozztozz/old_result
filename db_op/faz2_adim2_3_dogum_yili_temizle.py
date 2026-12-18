# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.3: Doğum Yılı (dogum_yili) & yas_dogum_yili Temizliği

Kapsam:
1. YAS_KAYMASI_BIRLESTIR: dogum_yili < 1960 olup, yarış yılı - (dogum_yili - 1900) (±1 yıl)
   ile aynı (norm_ad, cinsiyet) altında tekil bir >= 1960 gerçek sporcusuyla eşleşenler
   doğru sporcuyla birleştirilir.
2. DY_DOLDUR: dogum_yili IS NULL (Takım hariç) olup yaris_sonuclari üzerinden tekil
   doğum yılı bulunan 23 kayıt doldurulur.
3. YAS_DY_BOS_TEMIZLE: yas_dogum_yili = '' olan 58 kayıt NULL yapılır.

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

    by_name = defaultdict(list)
    for r in conn.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"):
        if r["sporcu_adi"] and not r["sporcu_adi"].startswith("Maskeli") and r["dogum_yili"] is not None:
            by_name[(norm_tr(r["sporcu_adi"]), (r["cinsiyet"] or "").upper())].append(dict(r))

    actions = []

    # 1. Yaş -> Doğum yılı kayması (dogum_yili < 1960)
    for r in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular WHERE dogum_yili < 1960 ORDER BY id"
    ):
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        if not nm or nm.startswith("Maskeli") or r["cinsiyet"] == "Takım":
            continue
        ev = conn.execute(
            "SELECT MIN(e.yaris_tarihi_baslangic) FROM yaris_sonuclari y "
            "LEFT JOIN events e ON e.id = y.event_id WHERE y.sporcu_id = ?",
            (sid,),
        ).fetchone()[0]
        if not ev or not ev[:4].isdigit():
            continue
        ey = int(ev[:4])
        est_by = ey - (r["dogum_yili"] - 1900)
        cands = [
            x for x in by_name.get((norm_tr(nm), (r["cinsiyet"] or "").upper()), [])
            if x["id"] != sid and x["dogum_yili"] >= 1960 and abs(x["dogum_yili"] - est_by) <= 1
        ]
        if len(cands) == 1:
            t = cands[0]
            actions.append({
                "id": sid,
                "sporcu_adi": nm,
                "eski_dy": r["dogum_yili"],
                "yeni_dy": t["dogum_yili"],
                "hedef_id": t["id"],
                "hedef_ad": t["sporcu_adi"],
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "YAS_KAYMASI_BIRLESTIR",
            })

    # 2. dogum_yili IS NULL kurtarılabilirlik
    for r in conn.execute(
        "SELECT id, sporcu_adi, cinsiyet FROM sporcular "
        "WHERE dogum_yili IS NULL AND COALESCE(cinsiyet, '') != 'Takım' ORDER BY id"
    ):
        sid = r["id"]
        ys = conn.execute(
            "SELECT y.hesaplanan_yas, y.sporcu_yas, e.yaris_tarihi_baslangic "
            "FROM yaris_sonuclari y LEFT JOIN events e ON e.id = y.event_id WHERE y.sporcu_id = ?",
            (sid,),
        ).fetchall()
        cand_years = set()
        for row in ys:
            ey = int(row["yaris_tarihi_baslangic"][:4]) if row["yaris_tarihi_baslangic"] and row["yaris_tarihi_baslangic"][:4].isdigit() else None
            for col in (row["hesaplanan_yas"], row["sporcu_yas"]):
                if col is None:
                    continue
                s = str(col).strip()
                m4 = re.fullmatch(r"(19\d{2}|20[0-2]\d)", s)
                if m4:
                    cand_years.add(int(m4.group(1)))
                    continue
                if ey and s.isdigit():
                    v = int(s)
                    if 5 <= v <= 85:
                        by = ey - v
                        if 1940 <= by <= 2021:
                            cand_years.add(by)
        if len(cand_years) == 1:
            actions.append({
                "id": sid,
                "sporcu_adi": r["sporcu_adi"],
                "eski_dy": "",
                "yeni_dy": list(cand_years)[0],
                "hedef_id": sid,
                "hedef_ad": r["sporcu_adi"],
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "DY_DOLDUR",
            })

    # 3. yas_dogum_yili boş string temizliği
    for r in conn.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular WHERE yas_dogum_yili = '' ORDER BY id"):
        actions.append({
            "id": r["id"],
            "sporcu_adi": r["sporcu_adi"],
            "eski_dy": r["dogum_yili"] or "",
            "yeni_dy": "",
            "hedef_id": r["id"],
            "hedef_ad": r["sporcu_adi"],
            "cinsiyet": r["cinsiyet"] or "",
            "islem": "YAS_DY_BOS_TEMIZLE",
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_3_dogum_yili_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "sporcu_adi", "eski_dy", "yeni_dy", "hedef_id", "hedef_ad", "cinsiyet", "islem"],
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
                if a["islem"] == "YAS_KAYMASI_BIRLESTIR":
                    merge_athlete(cur, a["id"], a["hedef_id"])
                elif a["islem"] == "DY_DOLDUR":
                    cur.execute("UPDATE sporcular SET dogum_yili = ? WHERE id = ?", (a["yeni_dy"], a["id"]))
                elif a["islem"] == "YAS_DY_BOS_TEMIZLE":
                    cur.execute("UPDATE sporcular SET yas_dogum_yili = NULL WHERE id = ?", (a["id"],))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
