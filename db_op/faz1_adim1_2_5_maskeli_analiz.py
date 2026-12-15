# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.5 (Analiz): Maskeli Kulüp Kayıtlarının Tespiti

Kapsam:
1. kulup_adi içinde '*' karakteri geçen tüm kulüpler
2. 'Maskeli' veya '*' içeren sporculara bağlı kulüp kayıtları
3. Her maskeli kulübün bağlı sporcu sayısı, yarış sayısı, ili, kaynak yarışları ve
   aynı sporcuların maskesiz kulüp kayıtları (varsa).

Salt-okunur analiz betiğidir.
"""
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # 1) Adında '*' geçen kulüpler
    star_clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler WHERE kulup_adi LIKE '%*%'"
        ).fetchall()
    }

    # 2) Maskeli sporculara bağlı kulüpler (sporcu_maskeli = 1 veya isimde Maskeli / *)
    masked_ath_clubs = {
        r["id"]: dict(r)
        for r in conn.execute("""
            SELECT DISTINCT k.id, k.kulup_adi, k.okul_mu, k.il, k.toplam_yaris_sayisi
            FROM kulupler k
            JOIN yaris_sonuclari ys ON ys.kulup_id = k.id
            JOIN sporcular s ON s.id = ys.sporcu_id
            WHERE ys.sporcu_maskeli = 1 OR s.sporcu_adi LIKE '%Maskeli%' OR s.sporcu_adi LIKE '%*%'
        """).fetchall()
    }

    all_ids = sorted(set(star_clubs) | set(masked_ath_clubs))

    rows_out = []
    for cid in all_ids:
        c = star_clubs.get(cid) or masked_ath_clubs[cid]
        sebep = []
        if cid in star_clubs:
            sebep.append("YILDIZLI_AD")
        if cid in masked_ath_clubs:
            sebep.append("MASKELI_SPORCU")

        stats = conn.execute("""
            SELECT COUNT(*) AS sonuc_sayisi,
                   COUNT(DISTINCT sporcu_id) AS sporcu_sayisi
            FROM yaris_sonuclari
            WHERE kulup_id = ?
        """, (cid,)).fetchone()

        sample_meets = conn.execute("""
            SELECT DISTINCT COALESCE(kaynak_turu, '') || ' | ' || COALESCE(dosya_adi, '') AS m
            FROM yaris_sonuclari
            WHERE kulup_id = ?
            LIMIT 3
        """, (cid,)).fetchall()

        sample_aths = conn.execute("""
            SELECT DISTINCT s.id, s.sporcu_adi
            FROM yaris_sonuclari ys
            JOIN sporcular s ON s.id = ys.sporcu_id
            WHERE ys.kulup_id = ?
            LIMIT 5
        """, (cid,)).fetchall()

        # Aynı sporcuların diğer (maskesiz) kulüpleri
        other_clubs = conn.execute("""
            SELECT DISTINCT k2.id, k2.kulup_adi
            FROM yaris_sonuclari ys1
            JOIN yaris_sonuclari ys2 ON ys2.sporcu_id = ys1.sporcu_id AND ys2.kulup_id != ys1.kulup_id
            JOIN kulupler k2 ON k2.id = ys2.kulup_id
            WHERE ys1.kulup_id = ? AND k2.kulup_adi NOT LIKE '%*%'
            LIMIT 5
        """, (cid,)).fetchall()

        rows_out.append({
            "id": cid,
            "kulup_adi": c["kulup_adi"],
            "il": c["il"] or "",
            "okul_mu": c["okul_mu"],
            "sebep": "+".join(sebep),
            "sonuc_sayisi": stats["sonuc_sayisi"],
            "sporcu_sayisi": stats["sporcu_sayisi"],
            "ornek_yarislar": " ;; ".join(r["m"] for r in sample_meets),
            "ornek_sporcular": " | ".join(f"{r['id']}:{r['sporcu_adi']}" for r in sample_aths),
            "diger_kulupler": " | ".join(f"{r['id']}:{r['kulup_adi']}" for r in other_clubs),
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_5_maskeli_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "kulup_adi", "il", "okul_mu", "sebep",
                "sonuc_sayisi", "sporcu_sayisi",
                "ornek_yarislar", "ornek_sporcular", "diger_kulupler",
            ],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Yildizli kulup: {len(star_clubs)}, Maskeli sporcu baglantili kulup: {len(masked_ath_clubs)}, Toplam tekil: {len(rows_out)}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
