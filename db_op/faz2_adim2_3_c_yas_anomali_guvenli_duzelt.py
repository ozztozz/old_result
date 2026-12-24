# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.3.c: Yuksek Guvenli Yas Anomalisi Duzeltmeleri (Dry-Run / Apply)

1. KARISMIS_ADAS (YS_AKTAR):
   Cocuk yarisinda (n>=6, digerleri ort<=12.5, std<=1.5, yas-ort>=4) yanlis adasa
   baglanmis yaris_sonuclari satirlarini, ayni isim + uyumlu cinsiyet + hedef yasina
   (+-1 yil) uyan VE kulup/sehir dogrulamali tekil ikiz sporcuya aktarir.
2. YAS_DY_KAYMASI (YAS_DY_BIRLESTIR / DY_DUZELT):
   ham_satir'daki yas degeri (dogum_yili - 2000) ile dogrulanan ve ayni isim +
   kulup/sehirde tahmini dogum yilina (+-1) uyan tekil ikizi olan kayitlari birlestirir
   (Deniz ALPER 146069 + 147069 -> 2006 dahil).

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import statistics
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
ANALIZ_CSV = REPORT_DIR / "faz2_adim2_3_b_yas_rekor_anomali_analiz.csv"


def norm_tr(s: str) -> str:
    return (
        (s or "")
        .replace("İ", "I")
        .replace("ı", "I")
        .replace("Ş", "S")
        .replace("ş", "S")
        .replace("Ğ", "G")
        .replace("ğ", "G")
        .replace("Ü", "U")
        .replace("ü", "U")
        .replace("Ö", "O")
        .replace("ö", "O")
        .replace("Ç", "C")
        .replace("ç", "C")
        .upper()
        .strip()
    )


def cins_compat(c1: str | None, c2: str | None) -> bool:
    if not c1 or not c2:
        return True
    return norm_tr(c1) == norm_tr(c2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Tum sporcular ve sehir/kulup/yaris indeksleri
    sp_by_name = defaultdict(list)
    sp_info = {}
    for r in conn.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular"):
        d = dict(r)
        sp_info[r["id"]] = d
        sp_by_name[norm_tr(r["sporcu_adi"])].append(d)

    sp_clubs = defaultdict(set)
    sp_sehir = defaultdict(set)
    sp_races = defaultdict(set)
    for sid, bkid in ((k, v["birincil_kulup_id"]) for k, v in sp_info.items()):
        if bkid:
            sp_clubs[sid].add(bkid)

    for ys_id, sid, kid, eid, yno, mes, stil, sehir in conn.execute(
        """
        SELECT ys.id, ys.sporcu_id, ys.kulup_id, ys.event_id, ys.yaris_no, ys.mesafe, ys.stil, e.sehir
        FROM yaris_sonuclari ys
        LEFT JOIN events e ON e.id = ys.event_id
        """
    ):
        if kid:
            sp_clubs[sid].add(kid)
        if sehir:
            sp_sehir[sid].add(norm_tr(sehir))
        sp_races[sid].add((eid, yno, mes, stil))

    # Yarislari yukle (ortalama & std hesabi icin)
    rows = conn.execute(
        """
        SELECT ys.id as ys_id, ys.sporcu_id, ys.kulup_id, ys.event_id, ys.yaris_no,
               ys.mesafe, ys.stil, COALESCE(ys.yas_grubu, '') as yas_grubu, ys.cinsiyet,
               ys.dosya_adi, ys.ham_satir, e.sehir,
               CAST(substr(e.yaris_tarihi_baslangic, 1, 4) AS INT) as ey,
               s.dogum_yili
        FROM yaris_sonuclari ys
        JOIN sporcular s ON s.id = ys.sporcu_id
        JOIN events e ON e.id = ys.event_id
        WHERE s.dogum_yili IS NOT NULL
          AND s.cinsiyet IN ('Erkek', 'Kadın', 'ERKEK', 'KADIN')
          AND e.yaris_tarihi_baslangic IS NOT NULL
        """
    ).fetchall()

    races = defaultdict(list)
    for r in rows:
        ag = r["ey"] - r["dogum_yili"]
        if 4 <= ag <= 95:
            races[(r["event_id"], r["yaris_no"], r["mesafe"], r["stil"], r["yas_grubu"], r["cinsiyet"])].append(
                (dict(r), ag)
            )

    # Analiz CSV'den bayrakli id'ler
    karis_ids = set()
    yas_dy_rows = {}
    with open(ANALIZ_CSV, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            sid = int(r["sporcu_id"])
            if r["anomali_grubu"] == "KARISMIS_ADAS":
                karis_ids.add(sid)
            elif r["anomali_grubu"] == "YAS_DY_KAYMASI":
                yas_dy_rows[sid] = r

    karis_actions = []
    yas_actions = []

    # 1. KARISMIS_ADAS: yanlis yaris_sonuclari satirlarini tespit edip ikizine aktar
    for rkey, items in races.items():
        if len(items) < 6:
            continue
        ages = [ag for _, ag in items]
        for idx, (r, ag) in enumerate(items):
            sid = r["sporcu_id"]
            if sid not in karis_ids:
                continue
            others = ages[:idx] + ages[idx + 1 :]
            m = statistics.mean(others)
            sd = statistics.stdev(others)
            if not (sd <= 1.5 and m <= 12.5 and ag - m >= 4.0):
                continue

            src = sp_info[sid]
            est_dy = r["ey"] - round(m)
            cands = [
                t for t in sp_by_name.get(norm_tr(src["sporcu_adi"]), [])
                if t["id"] != sid
                and t["dogum_yili"] is not None
                and abs(t["dogum_yili"] - est_dy) <= 1
                and cins_compat(src["cinsiyet"], t["cinsiyet"])
            ]
            if not cands:
                continue

            # Kulup veya sehir dogrulamasi
            row_sehir = norm_tr(r["sehir"] or "")
            row_kid = r["kulup_id"]
            verified = []
            for t in cands:
                tid = t["id"]
                if (r["event_id"], r["yaris_no"], r["mesafe"], r["stil"]) in sp_races.get(tid, set()):
                    continue
                club_ok = bool(row_kid and row_kid in sp_clubs.get(tid, set()))
                sehir_ok = bool(row_sehir and row_sehir in sp_sehir.get(tid, set()))
                if club_ok or sehir_ok:
                    verified.append((t, "KULUP" if club_ok else "SEHIR"))

            if len(verified) == 1:
                dst, dogrulama = verified[0]
                karis_actions.append({
                    "tur": "YS_AKTAR",
                    "ys_id": r["ys_id"],
                    "kaynak_id": sid,
                    "kaynak_ad": src["sporcu_adi"],
                    "kaynak_dy": src["dogum_yili"],
                    "hedef_id": dst["id"],
                    "hedef_dy": dst["dogum_yili"],
                    "yaris_yili": r["ey"],
                    "yaris_ort": f"{m:.1f}",
                    "dogrulama": dogrulama,
                    "dosya_adi": r["dosya_adi"] or "",
                })

    # 2. YAS_DY_KAYMASI: ham_satir yas kaniti + tekil ikiz birlestirme
    for sid, r in yas_dy_rows.items():
        if sid in (146069, 147069):
            continue
        ham = (r["ornek_ham_satir"] or "").strip()
        dy = int(r["dogum_yili"])
        ey = int(r["ornek_yaris_yili"])
        if not ham or dy < 2010:
            continue
        aa = dy - 2000
        # ham_satir'da isimden sonra bosluklu 2 haneli aa var mi?
        if not re.search(rf"\s+{aa:02d}(?:\s+|$)", ham):
            continue
        est_dy = ey - aa
        src = sp_info[sid]
        cands = [
            t for t in sp_by_name.get(norm_tr(src["sporcu_adi"]), [])
            if t["id"] != sid
            and t["dogum_yili"] is not None
            and abs(t["dogum_yili"] - est_dy) <= 1
            and cins_compat(src["cinsiyet"], t["cinsiyet"])
            and not (sp_races.get(sid, set()) & sp_races.get(t["id"], set()))
        ]
        # Kulup veya sehir ortakligi
        verified = [
            t for t in cands
            if (sp_clubs.get(sid, set()) & sp_clubs.get(t["id"], set()))
            or (sp_sehir.get(sid, set()) & sp_sehir.get(t["id"], set()))
        ]
        if len(verified) == 1:
            dst = verified[0]
            yas_actions.append({
                "tur": "YAS_DY_BIRLESTIR",
                "ys_id": "",
                "kaynak_id": sid,
                "kaynak_ad": src["sporcu_adi"],
                "kaynak_dy": dy,
                "hedef_id": dst["id"],
                "hedef_dy": dst["dogum_yili"],
                "yaris_yili": ey,
                "yaris_ort": r["ornek_yaris_ort"],
                "dogrulama": f"HAM_YAS={aa}+IKIZ",
                "dosya_adi": r["ornek_dosya"],
            })

    # 3. Deniz ALPER (146069 + 147069 -> 2006) dogrulanmis ozel vaka
    if 146069 in sp_info and 147069 in sp_info:
        yas_actions.append({
            "tur": "DENIZ_ALPER_DUZELT_BIRLESTIR",
            "ys_id": "",
            "kaynak_id": 146069,
            "kaynak_ad": "Deniz ALPER",
            "kaynak_dy": sp_info[146069]["dogum_yili"],
            "hedef_id": 147069,
            "hedef_dy": 2006,
            "yaris_yili": 2024,
            "yaris_ort": "18.0",
            "dogrulama": "HAM_YAS=16/17/18->2006",
            "dosya_adi": "MANISA.pdf / tr-sampiyon.pdf",
        })

    all_actions = karis_actions + yas_actions
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_3_c_yas_anomali_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "tur", "ys_id", "kaynak_id", "kaynak_ad", "kaynak_dy",
                "hedef_id", "hedef_dy", "yaris_yili", "yaris_ort", "dogrulama", "dosya_adi",
            ],
        )
        w.writeheader()
        w.writerows(all_actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"KARISMIS_ADAS YS_AKTAR: {len(karis_actions)} satir ({len({a['kaynak_id'] for a in karis_actions})} kaynak sporcu)")
    print(f"YAS_DY_KAYMASI duzelt/birlestir: {len(yas_actions)} sporcu")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in karis_actions:
                cur.execute(
                    "UPDATE yaris_sonuclari SET sporcu_id = ? WHERE id = ?",
                    (a["hedef_id"], a["ys_id"]),
                )
            for a in yas_actions:
                if a["tur"] == "YAS_DY_BIRLESTIR":
                    merge_athlete(cur, a["kaynak_id"], a["hedef_id"])
                elif a["tur"] == "DENIZ_ALPER_DUZELT_BIRLESTIR":
                    cur.execute("UPDATE sporcular SET dogum_yili = 2006 WHERE id = ?", (a["hedef_id"],))
                    merge_athlete(cur, a["kaynak_id"], a["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
