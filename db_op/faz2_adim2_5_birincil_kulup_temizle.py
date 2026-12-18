# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.5: sporcular.birincil_kulup_id Doldurma ve En Güncel Kulüple Senkronizasyon

Kapsam:
- Her sporcu için yaris_sonuclari + events üzerinden en güncel geçerli kulup_id belirlenir
  (ORDER BY COALESCE(e.yaris_tarihi_baslangic, '') DESC, y.id DESC).
- BIRINCIL_DOLDUR: birincil_kulup_id IS NULL olup yarışlarından kulup_id bulunanlar (~258).
- BIRINCIL_GUNCELLE: mevcut birincil_kulup_id ile en güncel yarıştaki kulup_id farklı olanlar.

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

    kulup_names = {}
    non_club_ids = set()
    for kid, kname, okul_mu in conn.execute("SELECT id, kulup_adi, okul_mu FROM kulupler"):
        kulup_names[kid] = kname
        if (
            okul_mu == 1
            or kname == "Ferdi"
            or "İl Karması" in (kname or "")
            or "GSİM" in (kname or "")
        ):
            non_club_ids.add(kid)

    # Her sporcu için:
    # 1) Varsa en güncel GERÇEK kulüp (okul_mu=0, İl Karması/GSİM/Ferdi hariç)
    # 2) Yoksa en güncel okul / İl Karması / Ferdi
    latest_real_club = {}
    latest_any_club = {}
    for sid, kid in conn.execute(
        """
        SELECT y.sporcu_id, y.kulup_id
        FROM yaris_sonuclari y
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.kulup_id IS NOT NULL
        ORDER BY y.sporcu_id, COALESCE(e.yaris_tarihi_baslangic, '') DESC, y.id DESC
        """
    ):
        if sid not in latest_any_club:
            latest_any_club[sid] = kid
        if kid not in non_club_ids and sid not in latest_real_club:
            latest_real_club[sid] = kid

    actions = []
    for r in conn.execute("SELECT id, sporcu_adi, birincil_kulup_id FROM sporcular ORDER BY id"):
        sid = r["id"]
        old_kid = r["birincil_kulup_id"]
        new_kid = latest_real_club.get(sid) or latest_any_club.get(sid)
        if new_kid is None or new_kid == old_kid:
            continue
        islem = "BIRINCIL_DOLDUR" if old_kid is None else "BIRINCIL_GUNCELLE"
        actions.append({
            "id": sid,
            "sporcu_adi": r["sporcu_adi"],
            "eski_kulup_id": old_kid or "",
            "eski_kulup_adi": kulup_names.get(old_kid, "") if old_kid else "",
            "yeni_kulup_id": new_kid,
            "yeni_kulup_adi": kulup_names.get(new_kid, ""),
            "islem": islem,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_5_birincil_kulup_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "id", "sporcu_adi", "eski_kulup_id", "eski_kulup_adi",
                "yeni_kulup_id", "yeni_kulup_adi", "islem",
            ],
        )
        w.writeheader()
        w.writerows(actions)

    doldur = sum(1 for a in actions if a["islem"] == "BIRINCIL_DOLDUR")
    guncelle = sum(1 for a in actions if a["islem"] == "BIRINCIL_GUNCELLE")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (BIRINCIL_DOLDUR: {doldur}, BIRINCIL_GUNCELLE: {guncelle})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                cur.execute(
                    "UPDATE sporcular SET birincil_kulup_id = ? WHERE id = ?",
                    (a["yeni_kulup_id"], a["id"]),
                )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
