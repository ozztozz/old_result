# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.5: PDF Fontu Yüzünden Türkçe Harfi Düşüp Boşluklanmış İsimlerin Eşleştirilmesi

Kapsam:
- Eski PDF'lerde İ/ı/i/Ğ/ğ harflerinin düşüp boşluğa dönüşmesiyle oluşan kayıtlar
  (ör. 'Büşra Laç İn Gö ÇMEN', 'Al U Ur Erdo AN', 'Eda Beng Su U URLU',
  'N Da El Z ÜSTÜNDA', 'Lk N Sev L TELL', 'B Rce Özden Kadıo LU').
- Ünsüz iskeleti (A/E/I/O/U/G/Ğ hariç harfler, uzunluk >= 6) + (dogum_yili, cinsiyet)
  üzerinden mevcut temiz tekil sporcusuyla eşleştirilir.
- 56780..56810 ve 60980..61250 aralığındaki KVKK kesik adlar hariç tutulur.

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


def skel(s: str) -> str:
    return "".join(ch for ch in norm_tr(s) if ch.isalpha() and ch not in ("A", "E", "I", "O", "U", "G"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    sp_clubs = defaultdict(set)
    for sid, kid in conn.execute("SELECT sporcu_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL"):
        sp_clubs[sid].add(kid)

    rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular ORDER BY id"
    ).fetchall()

    clean_idx = defaultdict(list)
    broken = []
    for r in rows:
        sid = r["id"]
        nm = r["sporcu_adi"] or ""
        dy = r["dogum_yili"]
        cins = r["cinsiyet"]
        if not nm or nm.startswith("Maskeli") or cins not in ("ERKEK", "KADIN") or dy is None:
            continue
        if r["birincil_kulup_id"] is not None:
            sp_clubs[sid].add(r["birincil_kulup_id"])
        if (56780 <= sid <= 56810) or (60980 <= sid <= 61250):
            continue

        toks = nm.split()
        one_char = [t for t in toks if len(t) == 1 and t.isalpha()]
        two_char = [t for t in toks if len(t) <= 2 and t.isalpha()]
        if len(one_char) >= 1 or len(two_char) >= 2 or len(toks) >= 5:
            if len(skel(nm)) >= 6:
                broken.append(dict(r))
        else:
            clean_idx[(skel(nm), dy, cins)].append(dict(r))

    actions = []
    for sp in broken:
        sid = sp["id"]
        sk = skel(sp["sporcu_adi"])
        cands = clean_idx.get((sk, sp["dogum_yili"], sp["cinsiyet"]), [])
        if not cands:
            continue
        cc = [c for c in cands if c["id"] != sid and (sp_clubs[sid] & sp_clubs[c["id"]])]
        target = None
        neden = ""
        if len(cc) == 1:
            target = cc[0]
            neden = "AYNI_KULUP"
        elif len(cc) == 0 and len(cands) == 1 and cands[0]["id"] != sid:
            target = cands[0]
            neden = "TEKIL_DB"
        if target:
            actions.append({
                "silinen_id": sid,
                "silinen_ad": sp["sporcu_adi"],
                "hedef_id": target["id"],
                "hedef_ad": target["sporcu_adi"],
                "dogum_yili": sp["dogum_yili"],
                "cinsiyet": sp["cinsiyet"],
                "neden": neden,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_5_kirik_bosluk_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["silinen_id", "silinen_ad", "hedef_id", "hedef_ad", "dogum_yili", "cinsiyet", "neden"],
        )
        w.writeheader()
        w.writerows(actions)

    c_club = sum(1 for a in actions if a["neden"] == "AYNI_KULUP")
    c_db = sum(1 for a in actions if a["neden"] == "TEKIL_DB")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Kirik aday: {len(broken)} | Eslestirilen: {len(actions)} (AYNI_KULUP: {c_club}, TEKIL_DB: {c_db})")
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
