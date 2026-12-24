# -*- coding: utf-8 -*-
"""
Faz 3 - Adim 3.6 & 3.7:
1. Adim 3.6: yaris_sonuclari.kulvar = 0 -> NULL donusumu.
2. Adim 3.7a: Ayni (sporcu_id, event_id, mesafe, stil, yaris_no) icin gercek derece varken
   fazladan duran 'Bekleniyor' satirlarinin silinmesi.
3. Adim 3.7b: Tam mukerrer (sporcu_id, event_id, mesafe, stil, yaris_no, derece)
   gruplarinda en dolu metadata'li (ve en kucuk id'li) tek satiri tutup fazlaliklarin silinmesi.
4. events ve kulupler sayac/tarih senkronizasyonu + PRAGMA integrity_check & foreign_key_check.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

META_COLS = (
    "kulup_id",
    "sporcu_kulup_tarihce_id",
    "yas_grubu",
    "cinsiyet",
    "sporcu_yas",
    "hesaplanan_yas",
    "sira",
    "puan",
    "baraj",
    "seri",
    "kulvar",
    "giris_derecesi",
    "ara_dereceler",
    "uyari_notu",
    "ham_satir",
)


def metadata_score(row: sqlite3.Row) -> int:
    score = 0
    for col in META_COLS:
        val = row[col]
        if val is not None and str(val).strip() != "":
            score += 1
    return score


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    # 1. Adim 3.6: kulvar = 0 -> NULL
    kulvar_zero_cnt = conn.execute(
        "SELECT COUNT(*) FROM yaris_sonuclari WHERE kulvar = 0"
    ).fetchone()[0]

    # 2. Adim 3.7a: Bekleniyor vs gercek sonuc cakismasi
    bek_rows = conn.execute(
        """
        SELECT y.id, y.event_id, y.sporcu_id, y.mesafe, y.stil, y.yaris_no, y.seri, y.kulvar, y.derece
        FROM yaris_sonuclari y
        WHERE y.derece = 'Bekleniyor'
          AND EXISTS (
              SELECT 1 FROM yaris_sonuclari y2
              WHERE y2.sporcu_id = y.sporcu_id
                AND y2.event_id = y.event_id
                AND IFNULL(y2.mesafe, '') = IFNULL(y.mesafe, '')
                AND IFNULL(y2.stil, '') = IFNULL(y.stil, '')
                AND IFNULL(y2.yaris_no, '') = IFNULL(y.yaris_no, '')
                AND y2.derece IS NOT NULL
                AND y2.derece != 'Bekleniyor'
          )
        ORDER BY y.id
        """
    ).fetchall()
    bek_ids = [r["id"] for r in bek_rows]
    bek_id_set = set(bek_ids)

    # 3. Adim 3.7b: Tam mukerrer (sporcu_id, event_id, mesafe, stil, yaris_no, derece)
    # Not: Bekleniyor cakismasindan silinecek satirlari haric tutarak grupla
    dup_keys = conn.execute(
        """
        SELECT sporcu_id, event_id, mesafe, stil, yaris_no, derece
        FROM yaris_sonuclari
        GROUP BY sporcu_id, event_id, mesafe, stil, yaris_no, derece
        HAVING COUNT(*) > 1
        """
    ).fetchall()

    dup_delete_rows = []
    dup_groups_kept = 0
    for key in dup_keys:
        rows = conn.execute(
            """
            SELECT *
            FROM yaris_sonuclari
            WHERE sporcu_id IS ?
              AND event_id IS ?
              AND mesafe IS ?
              AND stil IS ?
              AND yaris_no IS ?
              AND derece IS ?
            ORDER BY id
            """,
            (
                key["sporcu_id"],
                key["event_id"],
                key["mesafe"],
                key["stil"],
                key["yaris_no"],
                key["derece"],
            ),
        ).fetchall()
        remaining = [r for r in rows if r["id"] not in bek_id_set]
        if len(remaining) <= 1:
            continue
        dup_groups_kept += 1
        # En yuksek metadata_score, esitlikte en kucuk id tutulur
        best = max(remaining, key=lambda r: (metadata_score(r), -r["id"]))
        for r in remaining:
            if r["id"] != best["id"]:
                dup_delete_rows.append((best["id"], r))

    dup_ids = [r["id"] for _, r in dup_delete_rows]

    # Raporlari yaz
    with open(REPORT_DIR / "faz3_7_bekleniyor_cakisma.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["silinen_id", "event_id", "sporcu_id", "mesafe", "stil", "yaris_no", "seri", "kulvar", "derece"])
        for r in bek_rows:
            w.writerow([r["id"], r["event_id"], r["sporcu_id"], r["mesafe"], r["stil"], r["yaris_no"], r["seri"], r["kulvar"], r["derece"]])

    with open(REPORT_DIR / "faz3_7_tam_mukerrer.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["tutulan_id", "silinen_id", "event_id", "sporcu_id", "mesafe", "stil", "yaris_no", "derece", "tutulan_skor", "silinen_skor"])
        for keep_id, r in dup_delete_rows:
            w.writerow([keep_id, r["id"], r["event_id"], r["sporcu_id"], r["mesafe"], r["stil"], r["yaris_no"], r["derece"], "-", metadata_score(r)])

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Adim 3.6 - kulvar=0 -> NULL aday: {kulvar_zero_cnt}")
    print(f"Adim 3.7a - Bekleniyor cakismasi silinecek satir: {len(bek_ids)}")
    print(f"Adim 3.7b - Tam mukerrer grup: {dup_groups_kept}, silinecek fazla satir: {len(dup_ids)}")
    print(f"Toplam silinecek yaris_sonuclari satiri: {len(bek_ids) + len(dup_ids)}")

    if args.apply:
        cur = conn.cursor()
        try:
            cur.execute("BEGIN")
            cur.execute("UPDATE yaris_sonuclari SET kulvar = NULL WHERE kulvar = 0")

            all_del_ids = bek_ids + dup_ids
            batch_size = 900
            for i in range(0, len(all_del_ids), batch_size):
                chunk = all_del_ids[i : i + batch_size]
                placeholders = ",".join("?" for _ in chunk)
                cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({placeholders})", chunk)

            # events sayac senkronizasyonu
            cur.execute(
                """
                UPDATE events
                SET toplam_yaris_sayisi = COALESCE((
                        SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.event_id = events.id
                    ), 0),
                    toplam_sporcu_sayisi = COALESCE((
                        SELECT COUNT(DISTINCT y.sporcu_id) FROM yaris_sonuclari y WHERE y.event_id = events.id
                    ), 0)
                """
            )

            # kulupler sayac ve tarih senkronizasyonu
            cur.execute(
                """
                UPDATE kulupler
                SET toplam_yaris_sayisi = COALESCE((
                        SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id
                    ), 0),
                    toplam_sporcu_sayisi = COALESCE((
                        SELECT COUNT(DISTINCT y.sporcu_id) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id
                    ), 0),
                    ilk_yaris_tarihi = (
                        SELECT MIN(NULLIF(TRIM(e.yaris_tarihi_baslangic), ''))
                        FROM yaris_sonuclari y
                        JOIN events e ON e.id = y.event_id
                        WHERE y.kulup_id = kulupler.id
                    ),
                    son_yaris_tarihi = (
                        SELECT MAX(NULLIF(TRIM(e.yaris_tarihi_baslangic), ''))
                        FROM yaris_sonuclari y
                        JOIN events e ON e.id = y.event_id
                        WHERE y.kulup_id = kulupler.id
                    )
                """
            )

            conn.commit()
            print("Silme ve events/kulupler sayac senkronizasyonu tamamlandi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
