# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.4.j: Masters Yüzücülerde Yaş -> Doğum Yılı Kayması Birleştirme

Kapsam:
- Aynı (norm_tr(sporcu_adi), cinsiyet) altında birden fazla kayıt varsa:
  - Bir kaydın (dup) ilk/tek yarış yılı `ey` ve `dup.dogum_yili` değeri `1925..1999`
    aralığında olup `yas = dup.dogum_yili - 1900` olarak yorumlandığında
    `est_real_dy = ey - yas` değeri aynı adaşın `real_dy` değeriyle (±1 yıl)
    örtüşüyorsa (ör. Behçet KURTİÇ: 2023'te yaş 81 -> 1981, real_dy = 1942),
    sahte yaş-kayıtları gerçek Masters sporcusuyla birleştirilir.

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

    sp_ey = {}
    for sid, ev in conn.execute(
        "SELECT y.sporcu_id, MIN(e.yaris_tarihi_baslangic) "
        "FROM yaris_sonuclari y LEFT JOIN events e ON e.id = y.event_id GROUP BY y.sporcu_id"
    ):
        if ev and ev[:4].isdigit():
            sp_ey[sid] = int(ev[:4])

    by_nc = defaultdict(list)
    for r in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular ORDER BY id"
    ):
        nm = r["sporcu_adi"] or ""
        if not nm or nm.startswith("Maskeli") or r["cinsiyet"] not in ("ERKEK", "KADIN") or r["dogum_yili"] is None:
            continue
        by_nc[(norm_tr(nm), r["cinsiyet"])].append(dict(r))

    actions = []
    seen_dups = set()
    for (nm, cins), grp in sorted(by_nc.items(), key=lambda kv: kv[1][0]["id"]):
        if len(grp) < 2:
            continue
        # En küçük dogum_yili gerçek Masters doğum yılı adayıdır (< 1995)
        grp_sorted = sorted(grp, key=lambda x: (x["dogum_yili"], x["id"]))
        for dup in grp_sorted:
            sid = dup["id"]
            if sid in seen_dups:
                continue
            ey = sp_ey.get(sid)
            if not ey:
                continue
            fake_age = dup["dogum_yili"] - 1900
            if not (18 <= fake_age <= 99):
                continue
            est_real = ey - fake_age
            # Gerçek doğum yılı adayı (est_real ± 1 ve dup.dogum_yili'ndan belirgin farklı)
            cands = [
                m for m in grp_sorted
                if m["id"] != sid
                and m["id"] not in seen_dups
                and abs(m["dogum_yili"] - est_real) <= 1
                and abs(m["dogum_yili"] - dup["dogum_yili"]) >= 10
            ]
            if len(cands) == 1:
                master = cands[0]
                seen_dups.add(sid)
                actions.append({
                    "silinen_id": sid,
                    "silinen_ad": dup["sporcu_adi"],
                    "silinen_dy": dup["dogum_yili"],
                    "yaris_yili": ey,
                    "hedef_id": master["id"],
                    "hedef_ad": master["sporcu_adi"],
                    "hedef_dy": master["dogum_yili"],
                    "cinsiyet": cins,
                })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_4_j_masters_yas_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "silinen_id", "silinen_ad", "silinen_dy", "yaris_yili",
                "hedef_id", "hedef_ad", "hedef_dy", "cinsiyet",
            ],
        )
        w.writeheader()
        w.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirme: {len(actions)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                merge_athlete(cur, a["silinen_id"], a["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
