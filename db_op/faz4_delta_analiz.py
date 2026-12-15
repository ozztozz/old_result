# -*- coding: utf-8 -*-
"""
Faz 4 - Adım 4.3 (Analiz): Canlı Veritabanı (yuzme_live_latest.db) vs Temiz DB (yuzme_work.db) Delta Analizi (Salt-Okunur)
"""
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
LIVE_DB = BASE_DIR / "yuzme_live_latest.db"
WORK_DB = BASE_DIR / "yuzme_work.db"
ID_MAP_CSV = BASE_DIR / "raporlar" / "faz4_kulup_id_map.csv"
OUT_CSV = BASE_DIR / "raporlar" / "faz4_delta_analiz.csv"


def main():
    live = sqlite3.connect(f"file:{LIVE_DB}?mode=ro", uri=True)
    work = sqlite3.connect(f"file:{WORK_DB}?mode=ro", uri=True)
    live.row_factory = sqlite3.Row
    work.row_factory = sqlite3.Row

    id_map = {
        int(r["eski_kulup_id"]): int(r["nihai_kulup_id"])
        for r in csv.DictReader(open(ID_MAP_CSV, encoding="utf-8-sig"))
    }

    print("=== 1. TABLO SATIR SAYILARI ===")
    tables = [r[0] for r in live.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
    for t in tables:
        lc = live.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        try:
            wc = work.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        except Exception:
            wc = -1
        print(f"  {t:30s} | live={lc:10d} | work={wc:10d} | diff={lc-wc:+d}")

    print("\n=== 2. CANLI DELTA ANALİZİ (live'da olup work'te olmayan ID'ler) ===")
    work_club_ids = {r[0] for r in work.execute("SELECT id FROM kulupler").fetchall()}
    live_club_rows = live.execute("SELECT id, kulup_adi, il, okul_mu, toplam_yaris_sayisi FROM kulupler").fetchall()
    new_live_clubs = [r for r in live_club_rows if r["id"] not in work_club_ids and r["id"] not in id_map]

    work_sp_ids = {r[0] for r in work.execute("SELECT id FROM sporcular").fetchall()}
    live_sp_ids = {r[0] for r in live.execute("SELECT id FROM sporcular").fetchall()}
    new_live_sp = live_sp_ids - work_sp_ids

    work_ev_ids = {r[0] for r in work.execute("SELECT id FROM events").fetchall()}
    live_ev_ids = {r[0] for r in live.execute("SELECT id FROM events").fetchall()}
    new_live_ev = live_ev_ids - work_ev_ids

    work_ys_ids = {r[0] for r in work.execute("SELECT id FROM yaris_sonuclari").fetchall()}
    live_ys_rows = live.execute("SELECT id, sporcu_id, kulup_id, event_id FROM yaris_sonuclari").fetchall()
    new_live_ys = [r for r in live_ys_rows if r["id"] not in work_ys_ids]

    print(f"  Yeni canli kulupler (id_map ve work disi): {len(new_live_clubs)}")
    for r in new_live_clubs[:20]:
        print(f"    + kulup {r['id']}: {r['kulup_adi']} (il={r['il']}, yaris={r['toplam_yaris_sayisi']})")
    print(f"  Yeni canli sporcular: {len(new_live_sp)}")
    print(f"  Yeni canli events: {len(new_live_ev)}")
    print(f"  Yeni canli yaris_sonuclari: {len(new_live_ys)}")

    # Yeni sonuçlardaki kulup_id dağılımı
    mapped_in_new_ys = sum(1 for r in new_live_ys if r["kulup_id"] in id_map)
    print(f"    -> Yeni yaris_sonuclari icinde id_map ile eslenecek kulup_id: {mapped_in_new_ys}")

    # Canlıda iletişim alanı sonradan dolmuş kulüpler (Serper cron!)
    work_contacts = {
        r["id"]: r
        for r in work.execute("SELECT id, adres, telefon, web_sitesi, instagram, facebook FROM kulupler").fetchall()
    }
    serper_new = 0
    for r in live.execute("SELECT id, adres, telefon, web_sitesi, instagram, facebook FROM kulupler").fetchall():
        cid = id_map.get(r["id"], r["id"])
        wc = work_contacts.get(cid)
        if not wc:
            continue
        for col in ("adres", "telefon", "web_sitesi", "instagram", "facebook"):
            if r[col] and str(r[col]).strip() and not (wc[col] and str(wc[col]).strip()):
                serper_new += 1
                break
    print(f"  Canlida Serper ile yeni iletisim bilgisi eklenmis kulup: {serper_new}")

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["tur", "id", "ad", "detay"])
        w.writeheader()
        for r in new_live_clubs:
            w.writerow({"tur": "YENI_KULUP", "id": r["id"], "ad": r["kulup_adi"], "detay": f"il={r['il']}"})
        for eid in sorted(new_live_ev):
            ev = live.execute("SELECT musabaka_adi, sehir, yaris_tarihi_baslangic FROM events WHERE id=?", (eid,)).fetchone()
            w.writerow({"tur": "YENI_EVENT", "id": eid, "ad": ev["musabaka_adi"], "detay": f"{ev['sehir']} {ev['yaris_tarihi_baslangic']}"})


if __name__ == "__main__":
    main()
