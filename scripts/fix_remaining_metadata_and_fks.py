# -*- coding: utf-8 -*-
"""
fix_remaining_metadata_and_fks.py
=================================
1. Kırık yaris_sonuclari.sporcu_id referanslarını (2 kayıt) düzeltir.
2. Hiç yarışı kalmamış boş kulüpleri (kulupler_zero_yaris) temizler.
3. sporcular.cinsiyet IS NULL kayıtlarını yaris_sonuclari.cinsiyet üzerinden
   tekil/tutarlı olanlar için doldurur.
4. kulupler.il IS NULL kayıtlarını kulüp adı ve tekil events.sehir üzerinden doldurur.
"""

import argparse
import re
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

TR_PROVINCES = [
    "Adana", "Adıyaman", "Afyonkarahisar", "Ağrı", "Aksaray", "Amasya", "Ankara",
    "Antalya", "Ardahan", "Artvin", "Aydın", "Balıkesir", "Bartın", "Batman",
    "Bayburt", "Bilecik", "Bingöl", "Bitlis", "Bolu", "Burdur", "Bursa",
    "Çanakkale", "Çankırı", "Çorum", "Denizli", "Diyarbakır", "Düzce", "Edirne",
    "Elazığ", "Erzincan", "Erzurum", "Eskişehir", "Gaziantep", "Giresun",
    "Gümüşhane", "Hakkari", "Hatay", "Iğdır", "Isparta", "İstanbul", "İzmir",
    "Kahramanmaraş", "Karabük", "Karaman", "Kars", "Kastamonu", "Kayseri",
    "Kırıkkale", "Kırklareli", "Kırşehir", "Kilis", "Kocaeli", "Konya", "Kütahya",
    "Malatya", "Manisa", "Mardin", "Mersin", "Muğla", "Muş", "Nevşehir", "Niğde",
    "Ordu", "Osmaniye", "Rize", "Sakarya", "Samsun", "Siirt", "Sinop", "Sivas",
    "Şanlıurfa", "Şırnak", "Tekirdağ", "Tokat", "Trabzon", "Tunceli", "Uşak",
    "Van", "Yalova", "Yozgat", "Zonguldak",
]
PROV_NORM = {normalize_tr(p): p for p in TR_PROVINCES}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    cur = conn.cursor()

    # 1. Broken yaris_sonuclari.sporcu_id
    broken = cur.execute(
        """
        SELECT y.id, y.sporcu_id, y.kulup_id, y.event_id, y.ham_satir
        FROM yaris_sonuclari y LEFT JOIN sporcular s ON y.sporcu_id = s.id
        WHERE y.sporcu_id IS NOT NULL AND s.id IS NULL
        """
    ).fetchall()
    ayris_candidates = cur.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular WHERE sporcu_adi LIKE '%Ayris%KÜRKCÜ%' AND birincil_kulup_id=4821"
    ).fetchall()
    print(f"=== 1. KIRIK sporcu_id: {len(broken)} | Ayris adaylari: {ayris_candidates} ===")
    for r in broken:
        print(" ", r)

    # 2. Zero-race clubs
    zero_kl = cur.execute(
        """
        SELECT k.id, k.kulup_adi
        FROM kulupler k
        WHERE NOT EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.kulup_id = k.id)
          AND NOT EXISTS (SELECT 1 FROM sporcular s WHERE s.birincil_kulup_id = k.id)
        """
    ).fetchall()
    print(f"\n=== 2. BOS KULUPLER (0 yaris, 0 birincil ref): {len(zero_kl)} ===")

    # 3. sporcular.cinsiyet backfill
    c_dist = cur.execute(
        "SELECT cinsiyet, COUNT(*) FROM sporcular GROUP BY cinsiyet"
    ).fetchall()
    print(f"\n=== 3. sporcular.cinsiyet dagilimi: {c_dist} ===")
    # Detect canonical ERKEK/KADIN
    c_vals = {r[0] for r in c_dist if r[0]}
    male_val = "ERKEK" if "ERKEK" in c_vals else ("E" if "E" in c_vals else "Erkek")
    female_val = "KADIN" if "KADIN" in c_vals else ("K" if "K" in c_vals else "Kadın")

    null_sp_ids = {
        r[0] for r in cur.execute("SELECT id FROM sporcular WHERE cinsiyet IS NULL").fetchall()
    }
    sp_genders = {}
    for sid, yc in cur.execute(
        """
        SELECT y.sporcu_id, y.cinsiyet
        FROM yaris_sonuclari y
        JOIN sporcular s ON y.sporcu_id = s.id
        WHERE s.cinsiyet IS NULL AND y.cinsiyet IN ('Erkek', 'Erkekler', 'Kadın', 'Kızlar')
        """
    ).fetchall():
        g = male_val if yc in ("Erkek", "Erkekler") else female_val
        sp_genders.setdefault(sid, set()).add(g)

    gender_updates = [(next(iter(gs)), sid) for sid, gs in sp_genders.items() if len(gs) == 1]
    print(f"  Toplam cinsiyet IS NULL: {len(null_sp_ids)} | Tekil doldurulabilir: {len(gender_updates)}")

    # 4. kulupler.il backfill
    null_kl = cur.execute(
        "SELECT id, kulup_adi FROM kulupler WHERE il IS NULL"
    ).fetchall()
    ev_cities = {}
    for kid, sehir in cur.execute(
        """
        SELECT y.kulup_id, e.sehir
        FROM yaris_sonuclari y
        JOIN events e ON y.event_id = e.id
        JOIN kulupler k ON y.kulup_id = k.id
        WHERE k.il IS NULL AND e.sehir IS NOT NULL AND TRIM(e.sehir) != ''
        """
    ).fetchall():
        ev_cities.setdefault(kid, set()).add(sehir.strip())

    il_updates = []
    for kid, kname in null_kl:
        norm = normalize_tr(kname or "")
        toks = norm.split()
        matched_il = None
        if toks and toks[0] in PROV_NORM:
            matched_il = PROV_NORM[toks[0]]
        elif kid in ev_cities and len(ev_cities[kid]) == 1:
            cand = next(iter(ev_cities[kid]))
            if normalize_tr(cand) in PROV_NORM:
                matched_il = PROV_NORM[normalize_tr(cand)]
        if matched_il:
            il_updates.append((matched_il, kid, kname))

    print(f"\n=== 4. kulupler.il IS NULL: {len(null_kl)} | Doldurulabilir: {len(il_updates)} ===")
    for il_val, kid, kname in il_updates[:15]:
        print(f"  {kid}: {kname!r} -> {il_val}")

    if args.apply:
        fixed_fk = 0
        if broken and len(ayris_candidates) == 1:
            target_sid = ayris_candidates[0][0]
            for yid, _, _, _, _ in broken:
                cur.execute("UPDATE yaris_sonuclari SET sporcu_id=? WHERE id=?", (target_sid, yid))
                fixed_fk += 1
            cur.execute(
                "UPDATE sporcular SET toplam_yaris_sayisi=(SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id=sporcular.id) WHERE id=?",
                (target_sid,),
            )

        for kid, _ in zero_kl:
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id=?", (kid,))
            cur.execute("DELETE FROM kulupler WHERE id=?", (kid,))

        cur.executemany("UPDATE sporcular SET cinsiyet=? WHERE id=?", gender_updates)
        cur.executemany(
            "UPDATE kulupler SET il=? WHERE id=?",
            [(il_val, kid) for il_val, kid, _ in il_updates],
        )
        conn.commit()
        ic = cur.execute("PRAGMA integrity_check").fetchall()
        print(
            f"\n[OK] broken_fk={fixed_fk}, zero_kl_deleted={len(zero_kl)}, "
            f"gender_filled={len(gender_updates)}, il_filled={len(il_updates)}, integrity_check={ic}"
        )

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
