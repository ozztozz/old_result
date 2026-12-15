# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.3: okul_mu (Okul / Kulüp Ayrımı) İsim + Yarış Bazlı Analiz (Salt-Okunur)

1. İsim bazlı çelişkiler:
   - okul_mu=0 ama adında okul kelimesi geçenler (Spor Kulübü hariç)
   - okul_mu=1 ama adında kulüp/dernek/ihtisas geçenler (okul kelimesi hariç)
2. Yarış bazlı kontrol (events + yaris_sonuclari):
   - Okul yarışlarını (Okul Sporları / Okullar Arası / MEB / Okul İl Birinciliği vb.) tespit eder.
   - Okul yarışına katılan okul_mu=0 kayıtları ve aksi durumları (ör. okul yarışında
     'Spor Kulübü' / 'Ferdi' görünenler veya okul_mu=1 olup hiç okul yarışına katılmayanlar) raporlar.
"""
import csv
import re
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
    "yuzme akademi", "performans", "yuzme egitim",
)


def is_school_meet_name(name: str) -> bool:
    nf = tr_fold(name or "")
    if any(t in nf for t in ("okul", "okullar", "meb", "ilkokul", "ortaokul", "liseler")):
        return True
    return False


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # 1. Okul yarışlarını tespit et
    events = conn.execute("SELECT id, musabaka_adi, yaris_tarihi_baslangic FROM events").fetchall()
    school_event_ids = set()
    for ev in events:
        if is_school_meet_name(ev["musabaka_adi"]):
            school_event_ids.add(ev["id"])

    print(f"Toplam event: {len(events)}, Okul yarisi tespit edilen: {len(school_event_ids)}")

    # 2. Her kulüp için okul yarışı vs normal yarış sayıları
    club_stats = defaultdict(lambda: {"total_ys": 0, "school_ys": 0, "other_ys": 0, "school_ev_sample": ""})
    for r in conn.execute("SELECT kulup_id, event_id FROM yaris_sonuclari").fetchall():
        cid = r["kulup_id"]
        eid = r["event_id"]
        if cid is None:
            continue
        st = club_stats[cid]
        st["total_ys"] += 1
        if eid in school_event_ids:
            st["school_ys"] += 1
        else:
            st["other_ys"] += 1

    ev_names = {ev["id"]: ev["musabaka_adi"] for ev in events}
    for r in conn.execute(
        "SELECT DISTINCT kulup_id, event_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL"
    ).fetchall():
        cid, eid = r["kulup_id"], r["event_id"]
        if eid in school_event_ids and not club_stats[cid]["school_ev_sample"]:
            club_stats[cid]["school_ev_sample"] = ev_names.get(eid, "")

    clubs = conn.execute(
        "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler ORDER BY id"
    ).fetchall()

    counts_okul = defaultdict(int)
    cats = defaultdict(list)

    for c in clubs:
        cid = c["id"]
        name = c["kulup_adi"]
        okul = c["okul_mu"]
        counts_okul[okul] += 1
        if "*" in name:
            continue

        nf = tr_fold(name)
        has_school_kw = any(w in nf for w in SCHOOL_KW)
        has_club_kw = any(w in nf for w in CLUB_KW)
        st = club_stats[cid]

        if okul == 0 and has_school_kw and not has_club_kw:
            cats["A_OKUL0_ISIM_OKUL"].append((c, st))
        elif okul == 0 and st["school_ys"] > 0:
            if has_club_kw or "ferdi" in nf or "karmasi" in nf:
                cats["B_AKSI_OKUL_YARISINDA_KULUP_FERDI"].append((c, st))
            else:
                cats["C_OKUL0_OKUL_YARISINDA"].append((c, st))
        elif okul == 1 and has_club_kw and not has_school_kw:
            cats["D_OKUL1_ISIM_KULUP"].append((c, st))
        elif okul == 1 and st["school_ys"] == 0 and st["total_ys"] > 0 and not has_school_kw:
            cats["E_OKUL1_OKUL_YARISI_YOK"].append((c, st))

    print(f"Mevcut okul_mu dagilimi: {dict(counts_okul)}")
    for k in sorted(cats):
        print(f"  {k}: {len(cats[k])}")

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_3_okul_mu_analiz_dry_run.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "kategori", "id", "kulup_adi", "mevcut_okul_mu", "il",
                "toplam_yaris", "okul_yarisi_sonuc", "diger_yaris_sonuc", "ornek_okul_yarisi",
            ],
        )
        writer.writeheader()
        for k in sorted(cats):
            for c, st in cats[k]:
                writer.writerow({
                    "kategori": k,
                    "id": c["id"],
                    "kulup_adi": c["kulup_adi"],
                    "mevcut_okul_mu": c["okul_mu"],
                    "il": c["il"] or "",
                    "toplam_yaris": st["total_ys"],
                    "okul_yarisi_sonuc": st["school_ys"],
                    "diger_yaris_sonuc": st["other_ys"],
                    "ornek_okul_yarisi": st["school_ev_sample"],
                })
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
