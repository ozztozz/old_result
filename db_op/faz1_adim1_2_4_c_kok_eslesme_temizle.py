# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.c (Katman C): safe_club_stem() Kök Eşleşmesiyle Mükerrer Birleştirme

Okullar, '*' maskeli kayıtlar, ANALİG il takımları (yalnızca il adı olan kökler),
Ferdi/Bireysel (1.2.8) ve farklı illerdeki kayıtlar hariç tutularak aynı kulüp köküne
sahip mükerrer kulüpleri birleştirir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import safe_club_stem, tr_fold
from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

SCHOOL_WORDS = ("ilkokulu", "ortaokulu", "lisesi", "koleji", "okullari", "okulu", "imam hatip", "anaokulu")

# 1.2.7 ANALİG il takımları ve 1.2.8 Ferdi kökleri hariç tutulur
EXCLUDE_STEMS = {
    "ferdi", "bireysel", "unattached",
    "adana", "adiyaman", "afyonkarahisar", "afyon", "agri", "aksaray", "amasya", "ankara",
    "antalya", "ardahan", "artvin", "aydin", "balikesir", "bartin", "batman", "bayburt",
    "bilecik", "bingol", "bitlis", "bolu", "burdur", "bursa", "canakkale", "cankiri",
    "corum", "denizli", "diyarbakir", "duzce", "edirne", "elazig", "erzincan", "erzurum",
    "eskisehir", "gaziantep", "giresun", "gumushane", "hakkari", "hatay", "igdir",
    "isparta", "istanbul", "izmir", "kahramanmaras", "karabuk", "karaman", "kars",
    "kastamonu", "kayseri", "kirikkale", "kirklareli", "kirsehir", "kilis", "kocaeli",
    "konya", "kutahya", "malatya", "manisa", "mardin", "mersin", "mugla", "mus",
    "nevsehir", "nigde", "ordu", "osmaniye", "rize", "sakarya", "samsun", "siirt",
    "sinop", "sivas", "sanliurfa", "sirnak", "tekirdag", "tokat", "trabzon", "tunceli",
    "usak", "van", "yalova", "yozgat", "zonguldak", "kibris", "kktc",
}


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def is_school(r: dict) -> bool:
    if r["okul_mu"]:
        return True
    nf = tr_fold(r["kulup_adi"])
    return any(w in nf for w in SCHOOL_WORDS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi, toplam_sporcu_sayisi
            FROM kulupler
            ORDER BY id
            """
        ).fetchall()
        if "*" not in r["kulup_adi"]
    ]

    stem_groups = defaultdict(list)
    for r in rows:
        if is_school(r):
            continue
        st = safe_club_stem(r["kulup_adi"])
        if not st or len(st) < 4 or st.isdigit() or st in EXCLUDE_STEMS:
            continue
        # İl karması / TOHM / proje takımlarını atla
        nf = tr_fold(r["kulup_adi"])
        if any(w in nf for w in ("karmasi", "olmp", "tohm", "thom")):
            continue
        stem_groups[st].append(r)

    # Aynı sporcunun (id=1607) satır taşmasıyla Gordion Spor Kulübü'ne karışan kayıtları doğrudan 2842'ye yönlendir
    gordion_override_ids = {11728, 16724, 22410, 22412, 22458}
    # Kobaş (Sakarya merkezli; yarış şehirleri Samsun/Bursa/Trabzon olarak yazılmış) -> 3947
    kobas_override_ids = {3946, 15300, 16257}

    report_rows = []
    for st, grp in stem_groups.items():
        if len(grp) < 2:
            continue
        # En çok yarışa sahip olanı ana hedef seç
        grp.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        master = grp[0]
        for other in grp[1:]:
            if (
                other["id"] in gordion_override_ids
                or master["id"] in gordion_override_ids
                or other["id"] in kobas_override_ids
                or master["id"] in kobas_override_ids
            ):
                continue
            if master["il"] and other["il"] and tr_lower(master["il"]) != tr_lower(other["il"]):
                continue
            report_rows.append({
                "id": other["id"],
                "eski_ad": other["kulup_adi"],
                "il": other["il"] or "",
                "yaris_sayisi": other["toplam_yaris_sayisi"],
                "islem": "BIRLESTIR_KOK_ESLESME",
                "hedef_id": master["id"],
                "hedef_ad": master["kulup_adi"],
                "hedef_il": master["il"] or "",
                "hedef_yaris_sayisi": master["toplam_yaris_sayisi"],
                "stem": st,
            })

    by_id = {r["id"]: r for r in rows}
    if 2842 in by_id:
        g_master = by_id[2842]
        for gid in sorted(gordion_override_ids):
            if gid in by_id:
                gr = by_id[gid]
                report_rows.append({
                    "id": gid,
                    "eski_ad": gr["kulup_adi"],
                    "il": gr["il"] or "",
                    "yaris_sayisi": gr["toplam_yaris_sayisi"],
                    "islem": "BIRLESTIR_KOK_ESLESME",
                    "hedef_id": 2842,
                    "hedef_ad": g_master["kulup_adi"],
                    "hedef_il": g_master["il"] or "",
                    "hedef_yaris_sayisi": g_master["toplam_yaris_sayisi"],
                    "stem": "gordion",
                })

    if 3947 in by_id:
        k_master = by_id[3947]
        for kid in sorted(kobas_override_ids):
            if kid in by_id:
                kr = by_id[kid]
                report_rows.append({
                    "id": kid,
                    "eski_ad": kr["kulup_adi"],
                    "il": kr["il"] or "",
                    "yaris_sayisi": kr["toplam_yaris_sayisi"],
                    "islem": "BIRLESTIR_KOK_ESLESME",
                    "hedef_id": 3947,
                    "hedef_ad": k_master["kulup_adi"],
                    "hedef_il": "Sakarya",
                    "hedef_yaris_sayisi": k_master["toplam_yaris_sayisi"],
                    "stem": "kobas yuzme",
                })

    report_rows.sort(key=lambda x: x["id"])
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_c_kok_eslesme_{suffix}.csv"

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi", "islem",
                "hedef_id", "hedef_ad", "hedef_il", "hedef_yaris_sayisi", "stem",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirilecek kayit: {len(report_rows)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for rr in report_rows:
                merge_club(cur, rr["id"], rr["hedef_id"])
            # Sonu 'Ve' ile kesilmiş hedef adı temizle + Kobaş ilini Sakarya olarak düzelt
            cur.execute(
                "UPDATE kulupler SET kulup_adi = ? WHERE id = 16402",
                ("Kayseri Gençlik Hizmetleri Spor Kulübü",),
            )
            cur.execute(
                "UPDATE kulupler SET il = ? WHERE id = 3947",
                ("Sakarya",),
            )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
