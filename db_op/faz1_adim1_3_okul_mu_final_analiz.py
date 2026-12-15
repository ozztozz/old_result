# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.3 (Final Denetim Analizi): Güncel `okul_mu` Alanı Doğrulaması

Mevcut 8.123 kulüp üzerinde:
1. okul_mu = 0 olup adında okul/kolej/lise/ortaokul/ilkokul geçen (ve spor kulübü/üniversite olmayan) adaylar
2. okul_mu = 1 olup adında spor kulübü/derneği/il karması/belediye/üniversite geçen veya okul yarışı oranı %0 olan adaylar
3. Genel dağılım raporu.

Salt-okunur analiz betiğidir.
"""
import csv
import re
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

SCHOOL_KW = re.compile(
    r"\b(ilkokul\w*|ortaokul\w*|lise\w*|kolej\w*|okullar\w*|okulu|anaokul\w*|ilkogretim|"
    r"egitim kurum\w*|imam hatip|fen bilimleri|kampus\w*)\b",
    re.IGNORECASE,
)

CLUB_KW = re.compile(
    r"\b(kulub\w*|kulup|klubu|derneg\w*|belediyespor|gsim|ihtisas|il karmasi|olmp|tohm|"
    r"ferdi|masters|swimming|federation|aquatic\w*)\b",
    re.IGNORECASE,
)


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    dist = conn.execute(
        "SELECT okul_mu, COUNT(*) AS cnt FROM kulupler GROUP BY okul_mu ORDER BY okul_mu"
    ).fetchall()
    print("Guncel okul_mu dagilimi:")
    for d in dist:
        print(f"  okul_mu={d['okul_mu']}: {d['cnt']}")

    # Yarış bazlı okul yarışı oranı (events.okul_yarisi_mi veya musabaka_adi içinde okul/meb/liseler/yildizlar)
    club_meet_stats = {}
    for r in conn.execute("""
        SELECT ys.kulup_id,
               COUNT(*) AS ys_cnt,
               SUM(CASE WHEN LOWER(e.musabaka_adi) LIKE '%okul%' OR LOWER(e.musabaka_adi) LIKE '%meb%' THEN 1 ELSE 0 END) AS okul_ys
        FROM yaris_sonuclari ys
        JOIN events e ON e.id = ys.event_id
        WHERE ys.kulup_id IS NOT NULL
        GROUP BY ys.kulup_id
    """).fetchall():
        club_meet_stats[r["kulup_id"]] = (r["ys_cnt"], r["okul_ys"])

    clubs = conn.execute(
        "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler ORDER BY id"
    ).fetchall()

    candidates = []
    for c in clubs:
        cid = c["id"]
        name = c["kulup_adi"]
        nf = tr_fold(name)
        okul_mu = c["okul_mu"]
        ys_cnt, okul_ys = club_meet_stats.get(cid, (0, 0))
        okul_oran = (okul_ys / ys_cnt) if ys_cnt else 0.0

        has_school = bool(SCHOOL_KW.search(nf))
        has_club = bool(CLUB_KW.search(nf))
        is_univ_only = ("universite" in nf) and not has_school

        if okul_mu == 0:
            if has_school and not has_club:
                candidates.append({
                    "id": cid,
                    "kulup_adi": name,
                    "il": c["il"] or "",
                    "mevcut_okul_mu": 0,
                    "onerilen_okul_mu": 1,
                    "sebep": "ISIM_OKUL_ICERIYOR",
                    "yaris_sayisi": ys_cnt,
                    "okul_yarisi_orani": f"{okul_oran:.2f}",
                })
        elif okul_mu == 1:
            if has_club or is_univ_only:
                candidates.append({
                    "id": cid,
                    "kulup_adi": name,
                    "il": c["il"] or "",
                    "mevcut_okul_mu": 1,
                    "onerilen_okul_mu": 0,
                    "sebep": "ISIM_KULUP_VEYA_UNIV" if not is_univ_only else "YALNIZCA_UNIVERSITE",
                    "yaris_sayisi": ys_cnt,
                    "okul_yarisi_orani": f"{okul_oran:.2f}",
                })
            elif not has_school and ys_cnt >= 5 and okul_oran == 0.0:
                candidates.append({
                    "id": cid,
                    "kulup_adi": name,
                    "il": c["il"] or "",
                    "mevcut_okul_mu": 1,
                    "onerilen_okul_mu": 0,
                    "sebep": "OKUL_KELIMESI_YOK_VE_OKUL_YARISI_0",
                    "yaris_sayisi": ys_cnt,
                    "okul_yarisi_orani": f"{okul_oran:.2f}",
                })

    candidates.sort(key=lambda x: (x["mevcut_okul_mu"], x["sebep"], -x["yaris_sayisi"]))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_3_okul_mu_final_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "kulup_adi", "il", "mevcut_okul_mu", "onerilen_okul_mu",
                "sebep", "yaris_sayisi", "okul_yarisi_orani",
            ],
        )
        writer.writeheader()
        writer.writerows(candidates)

    from collections import Counter
    cnts = Counter((r["mevcut_okul_mu"], r["onerilen_okul_mu"], r["sebep"]) for r in candidates)
    print(f"Toplam aday degisiklik: {len(candidates)}")
    for k, v in sorted(cnts.items()):
        print(f"  {k[0]}->{k[1]} ({k[2]}): {v}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
