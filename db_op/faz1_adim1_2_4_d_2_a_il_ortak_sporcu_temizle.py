# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.2.a: En Sıkı Fuzzy Kademesi
(Aynı İl + Ortak Sporcu >= 1 + Benzerlik >= 0.95)

Kurallar:
- Her iki kayıtta da 'il' dolu ve birebir aynı olmalı.
- yaris_sonuclari üzerinden en az 1 ortak sporcu (ortak_sporcu >= 1) bulunmalı.
- Benzerlik >= 0.95 olmalı (ardından bir sonraki adımda 0.90-0.94 + ortak sporcu incelenir).
- Hedef kayıtta yazım/kesik bozukluğu varsa daha temiz/tam olan ad korunur.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
FUZZY_CSV = REPORT_DIR / "faz1_adim1_2_4_d_2_fuzzy_dry_run.csv"

# Hedef kayıtta yazım/kesik bozukluğu olan ID'ler -> temiz adları
TARGET_CLEAN_NAME_MAP = {
    2743: "Gaziantep Şehitkamil Belediye Spor Kulübü",
    4863: "Nilüfer Belediyesi Bursa Rotary İlkokulu",
    4952: "Okyanus Koleji Sancaktepe Ortaokulu",
    5077: "Ostim İlkokulu",
    7704: "Özel Kurtköy Doğa İlkokulu",
    7757: "Özel Manisa Organize Sanayi Bölgesi Mesleki Ve Teknik Anadolu Lisesi",
    18236: "Özel Lara Açı İlkokulu",
    18616: "Şehit Jandarma Er Halim Çimen İlkokulu",
    18841: "Erzurum Açı Koleji Ortaokulu",
    19069: "İstek Kemal Atatürk Okulları Fen Lisesi",
    21698: "Tepecik 100. Yıl Milli Mücadele Ortaokulu",
    21977: "Şırnak Orgeneral Edip Başer Ortaokulu",
    22341: "Gaziantep Şehitkamil Belediye Spor Kulübü",
    25628: "Erzurum Gençlik Spor Kulübü",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if not FUZZY_CSV.exists():
        raise FileNotFoundError(f"Fuzzy analiz CSV bulunamadi: {FUZZY_CSV}")

    with open(FUZZY_CSV, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    existing = {
        r["id"]: dict(r)
        for r in conn.execute("SELECT id, kulup_adi, il, toplam_yaris_sayisi FROM kulupler").fetchall()
    }

    # Sıkı filtre: aynı dolu il + ortak_sporcu >= 1 + benzerlik >= 0.95 (her kaynak id tekil)
    selected_by_id = {}
    for r in rows:
        if r["bant"] != "BANT_95_PLUS":
            continue
        if int(r["ortak_sporcu"]) < 1:
            continue
        if not r["kaynak_il"] or not r["hedef_il"] or r["kaynak_il"] != r["hedef_il"]:
            continue
        sid = int(r["kaynak_id"])
        hid = int(r["hedef_id"])
        if sid not in existing or hid not in existing or sid == hid:
            continue
        if sid in selected_by_id:
            continue
        selected_by_id[sid] = {
            "id": sid,
            "eski_ad": existing[sid]["kulup_adi"],
            "il": existing[sid]["il"] or "",
            "yaris_sayisi": existing[sid]["toplam_yaris_sayisi"],
            "benzerlik": r["benzerlik"],
            "ortak_sporcu": int(r["ortak_sporcu"]),
            "okul_mu": int(r["okul_mu"]),
            "islem": "BIRLESTIR_FUZZY_95_IL_SPORCU",
            "hedef_id": hid,
            "hedef_ad": TARGET_CLEAN_NAME_MAP.get(hid, existing[hid]["kulup_adi"]),
            "hedef_il": existing[hid]["il"] or "",
            "hedef_yaris_sayisi": existing[hid]["toplam_yaris_sayisi"],
        }

    selected = list(selected_by_id.values())

    # Zincirleme hedef kontrolü (ör. A -> B ve B -> C ise A -> C yap)
    by_src = {item["id"]: item for item in selected}
    for item in selected:
        seen = {item["id"]}
        cur_hid = item["hedef_id"]
        while cur_hid in by_src and cur_hid not in seen:
            seen.add(cur_hid)
            cur_hid = by_src[cur_hid]["hedef_id"]
        if cur_hid != item["hedef_id"] and cur_hid in existing:
            item["hedef_id"] = cur_hid
            item["hedef_ad"] = TARGET_CLEAN_NAME_MAP.get(cur_hid, existing[cur_hid]["kulup_adi"])
            item["hedef_yaris_sayisi"] = existing[cur_hid]["toplam_yaris_sayisi"]

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_2_a_il_ortak_sporcu_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi", "benzerlik", "ortak_sporcu",
                "okul_mu", "islem", "hedef_id", "hedef_ad", "hedef_il", "hedef_yaris_sayisi",
            ],
        )
        writer.writeheader()
        writer.writerows(selected)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirilecek kayit (BANT_95_PLUS + Ayni Il + Ortak Sporcu >= 1): {len(selected)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for item in selected:
                merge_club(cur, item["id"], item["hedef_id"])
            surviving_targets = {item["hedef_id"] for item in selected}
            for hid in sorted(surviving_targets):
                if hid in TARGET_CLEAN_NAME_MAP:
                    clean_name = TARGET_CLEAN_NAME_MAP[hid]
                    dup = cur.execute(
                        "SELECT id FROM kulupler WHERE kulup_adi = ? AND id != ?",
                        (clean_name, hid),
                    ).fetchone()
                    if dup:
                        merge_club(cur, hid, dup[0])
                    else:
                        cur.execute(
                            "UPDATE kulupler SET kulup_adi = ? WHERE id = ?",
                            (clean_name, hid),
                        )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
