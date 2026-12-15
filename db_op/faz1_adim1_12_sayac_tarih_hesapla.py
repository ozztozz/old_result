# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.12: kulupler Sayaç ve Tarih Alanlarının Sıfırdan Yeniden Hesaplanması

yaris_sonuclari + events üzerinden tüm 8.050 kulüp için:
- toplam_sporcu_sayisi = COUNT(DISTINCT ys.sporcu_id)
- toplam_yaris_sayisi  = COUNT(ys.id)
- ilk_yaris_tarihi     = MIN(COALESCE(NULLIF(e.yaris_tarihi_baslangic, ''), NULLIF(e.yaris_tarihi_bitis, '')))
- son_yaris_tarihi     = MAX(COALESCE(NULLIF(e.yaris_tarihi_bitis, ''), NULLIF(e.yaris_tarihi_baslangic, '')))

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    computed = {
        r["kulup_id"]: {
            "sp": r["sp"] or 0,
            "ys": r["ys"] or 0,
            "ilk": r["ilk"],
            "son": r["son"],
        }
        for r in conn.execute(
            """
            SELECT ys.kulup_id,
                   COUNT(DISTINCT ys.sporcu_id) AS sp,
                   COUNT(*) AS ys,
                   MIN(COALESCE(NULLIF(e.yaris_tarihi_baslangic, ''), NULLIF(e.yaris_tarihi_bitis, ''))) AS ilk,
                   MAX(COALESCE(NULLIF(e.yaris_tarihi_bitis, ''), NULLIF(e.yaris_tarihi_baslangic, ''))) AS son
            FROM yaris_sonuclari ys
            LEFT JOIN events e ON e.id = ys.event_id
            WHERE ys.kulup_id IS NOT NULL
            GROUP BY ys.kulup_id
            """
        ).fetchall()
    }

    clubs = conn.execute(
        """
        SELECT id, kulup_adi, toplam_sporcu_sayisi, toplam_yaris_sayisi, ilk_yaris_tarihi, son_yaris_tarihi
        FROM kulupler
        ORDER BY id
        """
    ).fetchall()

    diffs = []
    zero_race_clubs = 0
    col_diff_counts = {"sporcu": 0, "yaris": 0, "ilk_tarih": 0, "son_tarih": 0}

    for c in clubs:
        cid = c["id"]
        calc = computed.get(cid, {"sp": 0, "ys": 0, "ilk": None, "son": None})
        if calc["ys"] == 0:
            zero_race_clubs += 1

        changed = False
        if (c["toplam_sporcu_sayisi"] or 0) != calc["sp"]:
            col_diff_counts["sporcu"] += 1
            changed = True
        if (c["toplam_yaris_sayisi"] or 0) != calc["ys"]:
            col_diff_counts["yaris"] += 1
            changed = True
        if (c["ilk_yaris_tarihi"] or None) != calc["ilk"]:
            col_diff_counts["ilk_tarih"] += 1
            changed = True
        if (c["son_yaris_tarihi"] or None) != calc["son"]:
            col_diff_counts["son_tarih"] += 1
            changed = True

        if changed:
            diffs.append({
                "id": cid,
                "kulup_adi": c["kulup_adi"],
                "eski_sporcu": c["toplam_sporcu_sayisi"],
                "yeni_sporcu": calc["sp"],
                "eski_yaris": c["toplam_yaris_sayisi"],
                "yeni_yaris": calc["ys"],
                "eski_ilk": c["ilk_yaris_tarihi"] or "",
                "yeni_ilk": calc["ilk"] or "",
                "eski_son": c["son_yaris_tarihi"] or "",
                "yeni_son": calc["son"] or "",
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_12_sayac_tarih_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "kulup_adi", "eski_sporcu", "yeni_sporcu",
                "eski_yaris", "yeni_yaris", "eski_ilk", "yeni_ilk", "eski_son", "yeni_son",
            ],
        )
        writer.writeheader()
        writer.writerows(diffs)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam kulup: {len(clubs)}, Guncellenecek kulup: {len(diffs)}, Sifir yarisli kulup: {zero_race_clubs}")
    print(f"Sutun bazli farklar: {col_diff_counts}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for d in diffs:
                cur.execute(
                    """
                    UPDATE kulupler
                    SET toplam_sporcu_sayisi = ?,
                        toplam_yaris_sayisi = ?,
                        ilk_yaris_tarihi = ?,
                        son_yaris_tarihi = ?
                    WHERE id = ?
                    """,
                    (
                        d["yeni_sporcu"],
                        d["yeni_yaris"],
                        d["yeni_ilk"] or None,
                        d["yeni_son"] or None,
                        d["id"],
                    ),
                )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise
    conn.close()


if __name__ == "__main__":
    main()
