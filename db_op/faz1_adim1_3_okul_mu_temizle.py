# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.3: okul_mu (Okul / Kulüp Ayrımı) Güncellemesi

Kurallar:
- okul_mu = 0 -> 1:
  1) A_ISIM_OKUL: Adında açık okul kelimesi geçip kulüp/spor okulu/ferdi kelimesi geçmeyenler.
  2) C_YARIS_ORANI_80: Adında kulüp/üniversite/ferdi/karma kelimesi geçmeyip yarışlarının
     en az %80'ini okul yarışlarında yapmış olanlar.
- okul_mu = 1 -> 0:
  3) D_ISIM_KULUP: Adında açıkça 'Spor Kulübü' / 'Derneği' vb. geçip okul kademesi olmayanlar.
  4) SPOR_OKULU: 'Fenerbahçe Spor Okulu', 'Gsb Spor Okulu' gibi 'Spor Okulu' (okul yarışı 0).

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

from sonuclar.sqlite_tr import tr_fold

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

SCHOOL_KW = (
    "ilkokulu", "ortaokulu", "lisesi", "koleji", "okullari", "anaokulu",
    "ilkogretim", "imam hatip", "fen lisesi", "anadolu lisesi", "kampusu",
    "egitim kurumlari", "egitim kur", "temel lisesi", "ortaokul", "ilkokul",
)
CLUB_KW = (
    "spor kulubu", "yuzme kulubu", "su sporlari", "ihtisas", "belediyespor",
    "genclik spor", "genclik ve spor", "dernegi", "gsim", "gsgm", "dsi",
    "yuzme akademi", "performans", "yuzme egitim", "spor okulu",
)
NON_SCHOOL_KW = ("ferdi", "karmasi", "olmp", "tohm", "thom", "universitesi", "unattached")


def is_school_meet_name(name: str) -> bool:
    nf = tr_fold(name or "")
    return any(t in nf for t in ("okul", "okullar", "meb", "ilkokul", "ortaokul", "liseler"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    events = conn.execute("SELECT id, musabaka_adi FROM events").fetchall()
    school_event_ids = {ev["id"] for ev in events if is_school_meet_name(ev["musabaka_adi"])}

    club_stats = defaultdict(lambda: {"total_ys": 0, "school_ys": 0})
    for r in conn.execute("SELECT kulup_id, event_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL").fetchall():
        st = club_stats[r["kulup_id"]]
        st["total_ys"] += 1
        if r["event_id"] in school_event_ids:
            st["school_ys"] += 1

    clubs = conn.execute("SELECT id, kulup_adi, okul_mu, il FROM kulupler ORDER BY id").fetchall()
    report_rows = []

    for c in clubs:
        cid = c["id"]
        name = c["kulup_adi"]
        okul = c["okul_mu"]
        if "*" in name:
            continue
        nf = tr_fold(name)
        has_school = any(w in nf for w in SCHOOL_KW)
        has_club = any(w in nf for w in CLUB_KW)
        has_non_school = any(w in nf for w in NON_SCHOOL_KW)
        st = club_stats[cid]
        tot = st["total_ys"]
        sch = st["school_ys"]
        ratio = (sch / tot) if tot > 0 else 0.0

        yeni_okul = None
        kural = None

        if okul == 0:
            if has_school and not has_club and not has_non_school:
                yeni_okul = 1
                kural = "A_ISIM_OKUL"
            elif not has_club and not has_non_school and tot > 0 and ratio >= 0.80:
                yeni_okul = 1
                kural = "C_YARIS_ORANI_80"
        elif okul == 1:
            if has_club and not has_school:
                yeni_okul = 0
                kural = "D_ISIM_KULUP"
            elif "spor okulu" in nf and sch == 0:
                yeni_okul = 0
                kural = "E_SPOR_OKULU"

        if yeni_okul is not None:
            report_rows.append({
                "id": cid,
                "kulup_adi": name,
                "il": c["il"] or "",
                "eski_okul_mu": okul,
                "yeni_okul_mu": yeni_okul,
                "kural": kural,
                "toplam_yaris": tot,
                "okul_yarisi_sonuc": sch,
                "okul_yarisi_orani": f"{ratio:.2f}",
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_3_okul_mu_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "kulup_adi", "il", "eski_okul_mu", "yeni_okul_mu",
                "kural", "toplam_yaris", "okul_yarisi_sonuc", "okul_yarisi_orani",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    counts = defaultdict(int)
    for rr in report_rows:
        counts[rr["kural"]] += 1

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam guncellenecek kayit: {len(report_rows)}")
    print("Kural dagilimi:", dict(counts))
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for rr in report_rows:
                cur.execute(
                    "UPDATE kulupler SET okul_mu = ? WHERE id = ?",
                    (rr["yeni_okul_mu"], rr["id"]),
                )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
