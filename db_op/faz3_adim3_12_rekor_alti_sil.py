# -*- coding: utf-8 -*-
"""
Faz 3 - Adim 3.12: Kalan REKOR_ALTI_LT13 Hatali yaris_sonuclari Satirlarinin Temizlenmesi

Kapsam:
- 2.3.b analizindeki DERECE_MESAFE_HATASI grubundan (DY duzeltilenler haric)
  yas <= 12 iken TYF 13 Yas rekorunun altinda kalan hatali yaris_sonuclari satirlari.
- Yalnizca hatali yaris_sonuclari satirlari silinir; sporcularin diger gecerli yarislari
  korunur (hic yarisi kalmayan bayrak/cop sporcu varsa o da temizlenir).

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import json
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
ANALIZ_CSV = REPORT_DIR / "faz2_adim2_3_b_yas_rekor_anomali_analiz.csv"
REKOR_JSON = REPORT_DIR / "tyf_rekorlar.json"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    raw_rec = json.loads(REKOR_JSON.read_text(encoding="utf-8"))
    records = {tuple(k.split("|")): v for k, v in raw_rec.items()}

    target_sids = set()
    with open(ANALIZ_CSV, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["anomali_grubu"] == "DERECE_MESAFE_HATASI":
                target_sids.add(int(r["sporcu_id"]))

    conn = sqlite3.connect(args.db, timeout=30.0)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("PRAGMA busy_timeout = 10000")

    ph = ",".join("?" * len(target_sids))
    rows = cur.execute(
        f"""
        SELECT ys.id as ys_id, ys.sporcu_id, s.sporcu_adi, s.dogum_yili, s.cinsiyet,
               ys.mesafe, ys.stil, ys.derece, ys.derece_saniye, ys.dosya_adi, ys.ham_satir,
               e.havuz, CAST(substr(e.yaris_tarihi_baslangic, 1, 4) AS INT) as ey
        FROM yaris_sonuclari ys
        JOIN sporcular s ON s.id = ys.sporcu_id
        JOIN events e ON e.id = ys.event_id
        WHERE ys.sporcu_id IN ({ph})
          AND s.dogum_yili IS NOT NULL
          AND ys.derece_saniye IS NOT NULL AND ys.derece_saniye > 19.0
          AND e.yaris_tarihi_baslangic IS NOT NULL
        ORDER BY ys.sporcu_id, ys.id
        """,
        sorted(target_sids),
    ).fetchall()

    to_delete = []
    for r in rows:
        ag = r["ey"] - r["dogum_yili"]
        if ag > 12 or ag < 4:
            continue
        g = (r["cinsiyet"] or "").upper().replace("İ", "I")
        if g not in ("ERKEK", "KADIN"):
            continue
        hv = "25m" if r["havuz"] == "25m" else ("50m" if r["havuz"] == "50m" else None)
        if hv:
            rec_sec = records.get(("13", g, hv, str(r["mesafe"]), r["stil"]))
        else:
            cands = [
                records.get(("13", g, h, str(r["mesafe"]), r["stil"]))
                for h in ("25m", "50m")
                if records.get(("13", g, h, str(r["mesafe"]), r["stil"]))
            ]
            rec_sec = min(cands) if cands else None
        if rec_sec and r["derece_saniye"] < rec_sec:
            to_delete.append({
                "ys_id": r["ys_id"],
                "sporcu_id": r["sporcu_id"],
                "sporcu_adi": r["sporcu_adi"],
                "dogum_yili": r["dogum_yili"],
                "yas": ag,
                "mesafe_stil": f"{r['mesafe']} {r['stil']}",
                "derece": r["derece"],
                "derece_saniye": r["derece_saniye"],
                "tyf_rekor_13": rec_sec,
                "dosya_adi": r["dosya_adi"] or "",
                "ham_satir": (r["ham_satir"] or "")[:90],
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    out_csv = REPORT_DIR / f"faz3_adim3_12_rekor_alti_sil_{suffix}.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "ys_id", "sporcu_id", "sporcu_adi", "dogum_yili", "yas",
                "mesafe_stil", "derece", "derece_saniye", "tyf_rekor_13",
                "dosya_adi", "ham_satir",
            ],
        )
        w.writeheader()
        w.writerows(to_delete)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Silinecek yaris_sonuclari satiri: {len(to_delete)} ({len({x['sporcu_id'] for x in to_delete})} sporcudan)")
    print(f"Rapor: {out_csv}")

    if args.apply and to_delete:
        try:
            ys_ids = [x["ys_id"] for x in to_delete]
            sp_ids = sorted({x["sporcu_id"] for x in to_delete})
            cur.execute(
                f"DELETE FROM yaris_sonuclari WHERE id IN ({','.join('?' * len(ys_ids))})",
                ys_ids,
            )
            deleted_sp = 0
            for sid in sp_ids:
                agg = cur.execute(
                    """
                    SELECT COUNT(*) as cnt,
                           MIN(e.yaris_tarihi_baslangic) as ilk_t,
                           MAX(e.yaris_tarihi_baslangic) as son_t
                    FROM yaris_sonuclari ys
                    LEFT JOIN events e ON e.id = ys.event_id
                    WHERE ys.sporcu_id = ?
                    """,
                    (sid,),
                ).fetchone()
                if agg["cnt"] == 0:
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcular WHERE id = ?", (sid,))
                    deleted_sp += 1
                else:
                    cur.execute(
                        "UPDATE sporcular SET toplam_yaris_sayisi = ?, ilk_yaris_tarihi = ?, son_yaris_tarihi = ? WHERE id = ?",
                        (agg["cnt"], agg["ilk_t"], agg["son_t"], sid),
                    )
            conn.commit()
            print(f"Silindi: {len(ys_ids)} yaris satiri, {deleted_sp} bos kalan sporcu.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
