# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.4.d: Kalan Tek-Kelimeli & Özel Kayıtların Temizlenmesi

Kapsam:
1. SIL_DNF_METIN: 117802 ("Mt'de"), 118574 ("METRDEN") DNF metin artıkları.
2. KULUP_KAYMASI_AKTAR: 115886 ("V.A.M.O.S"), 115901 ("V.A.M.O.S"), 120412 ("Modafen")
   kayıtlarının ham_satir'larından gerçek sporcular ayrıştırılıp aktarılır, sahte kulüp-sporcu silinir.
3. TAKIM_ISARETLE: 39 tireli bayrak takımı (EGE-CEM-SAMİ-EFE-ALP-EGE vb.) +
   117050 (Antalyaspor) + 117051 (Nilspor) -> cinsiyet='Takım'.
4. NOKTALI_DUZELT:
   - 151113 ('MustafaY.ILFİDAN' -> 'Mustafa YILFİDAN')
   - 152172 ('KESPER.Aksel' -> 'Aksel KESPER')
   - 'X.SOYAD' -> 'X. SOYAD' (150673, 151572, 155101, 157796, 157813, 162661)

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_3_d_kulup_kaymasi_temizle import (
    extract_athlete_before_club,
    format_ad_soyad,
    norm_tr,
)

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

DNF_IDS = {117802, 118574}
CLUB_LEAK_MAP = {
    115886: 6371,   # Vamos Spor Kulübü
    115901: 6371,   # Vamos Spor Kulübü
    120412: 4656,   # Modafen Spor Kulübü Derneği
}
CLUB_TEAM_IDS = {117050, 117051}
EXPLICIT_DOT_FIX = {
    151113: "Mustafa YILFİDAN",
    152172: "Aksel KESPER",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clean_sp = {}
    for r in conn.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular"):
        nm = r["sporcu_adi"] or ""
        if nm and not nm.startswith("Maskeli") and r["cinsiyet"] != "Takım" and " " in nm:
            clean_sp.setdefault(norm_tr(nm), []).append(dict(r))

    rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular ORDER BY id"
    ).fetchall()

    actions = []
    for r in rows:
        sid = r["id"]
        name = r["sporcu_adi"] or ""
        dy = r["dogum_yili"]
        cins = r["cinsiyet"]
        if not name or name.startswith("Maskeli") or cins == "Takım" or " " in name:
            continue

        if sid in DNF_IDS:
            actions.append({"id": sid, "eski_ad": name, "yeni_ad": "", "islem": "SIL_DNF_METIN", "detay": ""})
        elif sid in CLUB_LEAK_MAP:
            kid = CLUB_LEAK_MAP[sid]
            ys_rows = conn.execute(
                "SELECT id, cinsiyet, ham_satir FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,)
            ).fetchall()
            for ys in ys_rows:
                ex, dy_ham = extract_athlete_before_club(ys["ham_satir"] or "", name)
                cname = format_ad_soyad(ex) if ex else ""
                actions.append({
                    "id": sid,
                    "eski_ad": name,
                    "yeni_ad": cname,
                    "islem": "KULUP_KAYMASI_AKTAR",
                    "detay": f"ys={ys['id']}, dy={dy_ham or ''}, kulup={kid}",
                })
        elif "-" in name or sid in CLUB_TEAM_IDS:
            actions.append({"id": sid, "eski_ad": name, "yeni_ad": name, "islem": "TAKIM_ISARETLE", "detay": "cinsiyet=Takım"})
        elif sid in EXPLICIT_DOT_FIX:
            actions.append({"id": sid, "eski_ad": name, "yeni_ad": EXPLICIT_DOT_FIX[sid], "islem": "NOKTALI_DUZELT", "detay": ""})
        elif re.fullmatch(r"[A-ZÇĞİÖŞÜ]\.[A-ZÇĞİÖŞÜ]{3,}", name):
            new_name = name[0] + ". " + name[2:]
            actions.append({"id": sid, "eski_ad": name, "yeni_ad": new_name, "islem": "NOKTALI_DUZELT", "detay": ""})

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_4_d_kalan_tek_kelime_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["id", "eski_ad", "yeni_ad", "islem", "detay"])
        w.writeheader()
        w.writerows(actions)

    by_type = {}
    for a in actions:
        by_type[a["islem"]] = by_type.get(a["islem"], 0) + 1
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} {by_type}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        created_map = {}
        try:
            for sid in DNF_IDS:
                cur.execute("DELETE FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,))
                cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sid,))
                cur.execute("DELETE FROM sporcular WHERE id = ?", (sid,))

            for sid, kid in CLUB_LEAK_MAP.items():
                sp = cur.execute("SELECT sporcu_adi, cinsiyet FROM sporcular WHERE id = ?", (sid,)).fetchone()
                if not sp:
                    continue
                ys_rows = cur.execute(
                    "SELECT id, cinsiyet, ham_satir FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,)
                ).fetchall()
                for ys in ys_rows:
                    ex, dy_ham = extract_athlete_before_club(ys["ham_satir"] or "", sp["sporcu_adi"])
                    if not ex:
                        continue
                    cname = format_ad_soyad(ex)
                    eff_cins = sp["cinsiyet"] or ys["cinsiyet"]
                    cands = [
                        c for c in clean_sp.get(norm_tr(cname), [])
                        if (dy_ham is None or c["dogum_yili"] is None or dy_ham == c["dogum_yili"])
                        and (not eff_cins or not c["cinsiyet"] or eff_cins.upper() == c["cinsiyet"].upper())
                    ]
                    if len(cands) == 1:
                        target_sid = cands[0]["id"]
                    else:
                        nkey = (norm_tr(cname), dy_ham, eff_cins or "")
                        if nkey not in created_map:
                            cur.execute(
                                "INSERT INTO sporcular (sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id) VALUES (?, ?, ?, ?)",
                                (cname, dy_ham, eff_cins, kid),
                            )
                            new_sid = cur.lastrowid
                            created_map[nkey] = new_sid
                            clean_sp.setdefault(norm_tr(cname), []).append({
                                "id": new_sid, "sporcu_adi": cname, "dogum_yili": dy_ham, "cinsiyet": eff_cins
                            })
                        target_sid = created_map[nkey]
                    cur.execute(
                        "UPDATE yaris_sonuclari SET sporcu_id = ?, kulup_id = COALESCE(kulup_id, ?) WHERE id = ?",
                        (target_sid, kid, ys["id"]),
                    )
                cur.execute("DELETE FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,))
                cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sid,))
                cur.execute("DELETE FROM sporcular WHERE id = ?", (sid,))

            for a in actions:
                if a["islem"] == "TAKIM_ISARETLE":
                    cur.execute("UPDATE sporcular SET cinsiyet = 'Takım' WHERE id = ?", (a["id"],))
                elif a["islem"] == "NOKTALI_DUZELT":
                    cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["yeni_ad"], a["id"]))

            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
