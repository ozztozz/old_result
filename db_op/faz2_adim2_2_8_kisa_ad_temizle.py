# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.8: Çok Kısa Sporcu Adları (<= 6 Karakter) Taraması ve Kurtarılması

Kapsam:
1. SIL_COP: 'MTS' baraj/müessese zamanı çöp kayıtları (116750, 116862, 116863; 19 sonuç satırı).
2. TAKIM_ISARETLE: 'Kulaç' bayrak takımı kayıtları (117638, 117640).
3. KVKK_TAM_AD_KURTAR: ham_satir'ından tam adı kurtarılan 5 kayıt
   (61003 Can KANER, 61069 Elif ALTINIŞIK, 61086 Ata DENİZASLANI, 61134 Almira KAPTAN,
   61135 Ecem DEBİRÖZÜ) -> mevcut tekil adaşı varsa birleştirilir, yoksa adı güncellenir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

COP_IDS = {116750, 116862, 116863}
TEAM_IDS = {117638, 117640}
KVKK_RECOVER = {
    61003: "Can KANER",
    61069: "Elif ALTINIŞIK",
    61086: "Ata DENİZASLANI",
    61134: "Almira KAPTAN",
    61135: "Ecem DEBİRÖZÜ",
}


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    by_norm = defaultdict(list)
    all_rows = [
        dict(r) for r in conn.execute(
            "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"
        )
    ]
    for r in all_rows:
        nm = r["sporcu_adi"] or ""
        if nm and not nm.startswith("Maskeli") and r["cinsiyet"] != "Takım":
            by_norm[norm_tr(nm)].append(r)

    actions = []
    for r in all_rows:
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        if sid in COP_IDS:
            actions.append({"id": sid, "eski_ad": nm, "yeni_ad": "", "islem": "SIL_COP", "hedef_id": ""})
        elif sid in TEAM_IDS:
            actions.append({"id": sid, "eski_ad": nm, "yeni_ad": nm, "islem": "TAKIM_ISARETLE", "hedef_id": sid})
        elif sid in KVKK_RECOVER:
            new_nm = KVKK_RECOVER[sid]
            cands = [
                c for c in by_norm.get(norm_tr(new_nm), [])
                if c["id"] != sid
                and (r["dogum_yili"] is None or c["dogum_yili"] is None or r["dogum_yili"] == c["dogum_yili"])
                and (not r["cinsiyet"] or not c["cinsiyet"] or r["cinsiyet"] == c["cinsiyet"])
            ]
            if len(cands) == 1:
                actions.append({
                    "id": sid, "eski_ad": nm, "yeni_ad": cands[0]["sporcu_adi"],
                    "islem": "BIRLESTIR", "hedef_id": cands[0]["id"],
                })
            else:
                actions.append({
                    "id": sid, "eski_ad": nm, "yeni_ad": new_nm,
                    "islem": "TEMIZLE", "hedef_id": sid,
                })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_8_kisa_ad_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["id", "eski_ad", "yeni_ad", "islem", "hedef_id"])
        w.writeheader()
        w.writerows(actions)

    by_type = {}
    for a in actions:
        by_type[a["islem"]] = by_type.get(a["islem"], 0) + 1
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} {by_type}")
    for a in actions:
        print(" ", a)
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "SIL_COP":
                    cur.execute("DELETE FROM yaris_sonuclari WHERE sporcu_id = ?", (a["id"],))
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (a["id"],))
                    cur.execute("DELETE FROM sporcular WHERE id = ?", (a["id"],))
                elif a["islem"] == "TAKIM_ISARETLE":
                    cur.execute("UPDATE sporcular SET cinsiyet = 'Takım' WHERE id = ?", (a["id"],))
                elif a["islem"] == "TEMIZLE":
                    cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["yeni_ad"], a["id"]))
                elif a["islem"] == "BIRLESTIR":
                    merge_athlete(cur, a["id"], int(a["hedef_id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
