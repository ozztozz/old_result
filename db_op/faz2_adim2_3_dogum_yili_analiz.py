# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.3 (Analiz): dogum_yili & yas_dogum_yili Taraması (Salt-Okunur)
"""
import csv
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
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
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    # 1. dogum_yili < 1970 kontrolü + aynı ada sahip başka kayıtlar
    by_name = defaultdict(list)
    for r in conn.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular"):
        if r["sporcu_adi"] and not r["sporcu_adi"].startswith("Maskeli"):
            by_name[norm_tr(r["sporcu_adi"])].append(dict(r))

    early_rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular "
        "WHERE dogum_yili IS NOT NULL AND (dogum_yili < 1960 OR dogum_yili > 2021) ORDER BY dogum_yili, id"
    ).fetchall()
    print(f"dogum_yili < 1960 veya > 2021: {len(early_rows)}")
    for r in early_rows[:25]:
        others = [x for x in by_name.get(norm_tr(r["sporcu_adi"]), []) if x["id"] != r["id"]]
        ev = conn.execute(
            "SELECT MIN(e.yaris_tarihi_baslangic), MAX(y.sporcu_yas), MAX(y.hesaplanan_yas) "
            "FROM yaris_sonuclari y LEFT JOIN events e ON e.id = y.event_id WHERE y.sporcu_id = ?",
            (r["id"],),
        ).fetchone()
        print(f"  {r['id']} {r['sporcu_adi']} dy={r['dogum_yili']} | ev={tuple(ev)} | adas={[ (o['id'], o['dogum_yili']) for o in others ]}")

    # 2. dogum_yili IS NULL (Takım hariç) kurtarılabilirlik
    null_dy = conn.execute(
        "SELECT id, sporcu_adi, cinsiyet FROM sporcular "
        "WHERE dogum_yili IS NULL AND COALESCE(cinsiyet, '') != 'Takım'"
    ).fetchall()

    stats = Counter()
    recoverable = []
    for r in null_dy:
        sid = r["id"]
        ys = conn.execute(
            "SELECT y.hesaplanan_yas, y.sporcu_yas, e.yaris_tarihi_baslangic "
            "FROM yaris_sonuclari y LEFT JOIN events e ON e.id = y.event_id WHERE y.sporcu_id = ?",
            (sid,),
        ).fetchall()
        cand_years = set()
        for row in ys:
            ey = int(row["yaris_tarihi_baslangic"][:4]) if row["yaris_tarihi_baslangic"] and row["yaris_tarihi_baslangic"][:4].isdigit() else None
            # hesaplanan_yas bazen doğrudan doğum yılı (2012) veya yaş (12) olabiliyor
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
            stats["TEKIL_KURTARILABILIR"] += 1
            recoverable.append({"id": sid, "sporcu_adi": r["sporcu_adi"], "cinsiyet": r["cinsiyet"] or "", "tahmini_dy": list(cand_years)[0]})
        elif len(cand_years) > 1:
            stats["COKLU_YIL_CELISKILI"] += 1
        else:
            stats["YAS_BILGISI_YOK"] += 1

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz2_adim2_3_dogum_yili_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["id", "sporcu_adi", "cinsiyet", "tahmini_dy"])
        w.writeheader()
        w.writerows(recoverable)

    print(f"\ndogum_yili IS NULL (Takim haric): {len(null_dy)}")
    print("Dagilim:", dict(stats))
    print(f"Kurtarilabilir liste: {csv_path}")
    conn.close()


if __name__ == "__main__":
    main()
