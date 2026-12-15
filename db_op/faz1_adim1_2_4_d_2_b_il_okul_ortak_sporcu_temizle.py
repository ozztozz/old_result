# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.2.b: Kademeli Fuzzy (Aynı İl + Aynı okul_mu + Ortak Sporcu >= 1 + %90-%94)

Kurallar:
- Aynı okul_mu (1 ile 1, 0 ile 0)
- Aynı dolu il
- Ortak sporcu >= 1 (yaris_sonuclari üzerinden)
- Aynı sayısal kodlar
- Benzerlik >= 0.90 (varsayılan olarak önceki adımdan kalanlar dahil)

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import difflib
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold
from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

SKIP_WORDS = ("ferdi", "karmasi", "olmp", "tohm", "thom", "unattached")
SCHOOL_LEVELS = ("ilkokulu", "ortaokulu", "lisesi", "anaokulu", "ilkogretim")

# Farklı okul/kulüp olduğu bilinen istisnalar
EXCLUDE_PAIRS = {
    (2485, 2546),    # Fenerbahçe Spor Okulu vs Spor Kulübü
    (9774, 6028),    # Tekirdağ Ata Yüzme vs Tekirdağ Yüzme
    (796, 869),      # Ankara Gazi Üniversitesi vs Ankara Üniversitesi
    (3834, 3864),    # Kayseri Erça vs Kayseri Rota
    (3852, 3870),    # Kayseri Kale Yüzme vs Kayseri Yüzme
    (7087, 7025),    # Özel Antalya Maya vs Akant
    (16892, 7554),   # Etlik Sınav vs Güneşli Sınav
    (26027, 1324),   # Bahçeşehir Atakum vs Tema
    (26069, 635),    # Alanya Feyzi Alaettinoğlu vs Nimet Alaettinoğlu
    (26151, 22373),  # İTÜ Geliştirme Vakfı Okulları Spor Kulübü vs okul
}

TARGET_CLEAN_NAME_MAP = {
    7475: "Özel Eskişehir Organize Sanayi Bölgesi Mesleki Ve Teknik Anadolu Lisesi",
    7500: "Özel Eğitim Ve Yaşam Merkezi Avcılar Okyanus Koleji Ortaokulu",
    7620: "Özel İzmir Dokuz Eylül Koleji Fen Lisesi",
    6350: "Veysel Karani Anadolu İmam Hatip Lisesi",
    12685: "Samsun Yeşilkent Anadolu Lisesi",
    12813: "Karşıyaka İmam Hatip Ortaokulu",
    13254: "Mersin Büyükşehir Belediyesi",
    15548: "Çorum Hitit Gençlik Ve Spor Kulübü",
    15890: "İstanbul İstek Barış Ortaokulu",
    15892: "Trabzon Özel Candan Ortaokulu",
    16106: "Sakarya Özel Şahin Ortaokulu",
    20890: "Şehit Koray Karaca Anadolu İmam Hatip",
    21689: "Özel Samsun Doğa Fen Ve Teknoloji Lisesi",
    23306: "Eskişehir MAT-FKB Özel Gelişim Fen Lisesi",
    23998: "İzzet Baysal Mesleki Ve Teknik Anadolu Lisesi",
}


def school_level(name: str) -> str:
    nf = tr_fold(name)
    for w in SCHOOL_LEVELS:
        if w in nf:
            return w
    return ""


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def norm_base(name: str) -> str:
    s = tr_fold(name or "")
    s = re.sub(r"[.\-,/()'\"]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def numbers_in(name: str):
    return tuple(re.findall(r"\d+", name))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    club_athletes = defaultdict(set)
    for r in conn.execute(
        "SELECT DISTINCT kulup_id, sporcu_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND sporcu_id IS NOT NULL"
    ).fetchall():
        club_athletes[r["kulup_id"]].add(r["sporcu_id"])

    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler ORDER BY id"
        ).fetchall()
        if "*" not in r["kulup_adi"]
        and r["il"]
        and not any(w in tr_fold(r["kulup_adi"]) for w in SKIP_WORDS)
    ]

    buckets = defaultdict(list)
    for r in rows:
        nb = norm_base(r["kulup_adi"])
        if len(nb) < 5:
            continue
        buckets[(r["okul_mu"], tr_lower(r["il"]), nb[:4])].append((r, nb))

    candidates = []
    seen = set()
    for (okul_mu, il_k, prefix), items in buckets.items():
        m = len(items)
        if m < 2:
            continue
        for i in range(m):
            r1, n1 = items[i]
            for j in range(i + 1, m):
                r2, n2 = items[j]
                if n1 == n2 or numbers_in(n1) != numbers_in(n2):
                    continue
                lv1, lv2 = school_level(r1["kulup_adi"]), school_level(r2["kulup_adi"])
                if lv1 and lv2 and lv1 != lv2:
                    continue
                shared = len(club_athletes[r1["id"]] & club_athletes[r2["id"]])
                if shared < 1:
                    continue
                ratio = difflib.SequenceMatcher(None, n1, n2).ratio()
                if ratio < 0.90:
                    continue
                a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
                if (b["id"], a["id"]) in seen or (b["id"], a["id"]) in EXCLUDE_PAIRS:
                    continue
                seen.add((b["id"], a["id"]))
                candidates.append({
                    "id": b["id"],
                    "eski_ad": b["kulup_adi"],
                    "il": b["il"] or "",
                    "yaris_sayisi": b["toplam_yaris_sayisi"],
                    "benzerlik": f"{ratio:.3f}",
                    "ortak_sporcu": shared,
                    "okul_mu": okul_mu,
                    "islem": "BIRLESTIR_FUZZY_90_IL_OKUL_SPORCU",
                    "hedef_id": a["id"],
                    "hedef_ad": TARGET_CLEAN_NAME_MAP.get(a["id"], a["kulup_adi"]),
                    "hedef_il": a["il"] or "",
                    "hedef_yaris_sayisi": a["toplam_yaris_sayisi"],
                })

    # Her kaynak id tekil olsun (en yüksek benzerlik & yarış sayısına sahip hedef)
    candidates.sort(key=lambda x: (-float(x["benzerlik"]), -x["ortak_sporcu"], -x["hedef_yaris_sayisi"]))
    by_src = {}
    for c in candidates:
        if c["id"] not in by_src:
            by_src[c["id"]] = c
    selected = sorted(by_src.values(), key=lambda x: (-float(x["benzerlik"]), x["id"]))

    # Zincirleme hedef kontrolü
    by_id = {r["id"]: r for r in rows}
    for item in selected:
        seen_c = {item["id"]}
        cur_hid = item["hedef_id"]
        while cur_hid in by_src and cur_hid not in seen_c:
            seen_c.add(cur_hid)
            cur_hid = by_src[cur_hid]["hedef_id"]
        if cur_hid != item["hedef_id"] and cur_hid in by_id:
            item["hedef_id"] = cur_hid
            item["hedef_ad"] = by_id[cur_hid]["kulup_adi"]
            item["hedef_yaris_sayisi"] = by_id[cur_hid]["toplam_yaris_sayisi"]

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_2_b_il_okul_ortak_sporcu_{suffix}.csv"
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
    print(f"Toplam birlestirilecek kayit: {len(selected)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for item in selected:
                merge_club(cur, item["id"], item["hedef_id"])
            for hid in {item["hedef_id"] for item in selected}:
                if hid in TARGET_CLEAN_NAME_MAP:
                    cn = TARGET_CLEAN_NAME_MAP[hid]
                    dup = cur.execute("SELECT id FROM kulupler WHERE kulup_adi = ? AND id != ?", (cn, hid)).fetchone()
                    if dup:
                        merge_club(cur, hid, dup[0])
                    else:
                        cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (cn, hid))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
