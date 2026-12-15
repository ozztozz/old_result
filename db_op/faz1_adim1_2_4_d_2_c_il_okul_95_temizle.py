# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.2.c: Kademeli Fuzzy (Aynı İl + Aynı okul_mu + Ortak Sporcu = 0 + %95+)

Kurallar:
- Aynı okul_mu (1 ile 1, 0 ile 0)
- Aynı dolu il
- Okul kademesi korumalı (İlkokulu != Ortaokulu != Lisesi)
- Aynı sayısal kodlar
- Benzerlik >= 0.95
- Farklı özel adlar ('Açı' vs 'Abc', 'Çağrı' vs 'Arı') hariç tutulur.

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

EXCLUDE_PAIRS = {
    (7011, 7009),   # Özel Ankara Açı Ortaokulu vs Abc Ortaokulu
    (8122, 7102),   # Özel Çağrı Anadolu Lisesi vs Arı Anadolu Lisesi
}

TARGET_CLEAN_NAME_MAP = {
    3032: "Hasan Polatkan Ortaokulu",
    8479: "Isparta Gençlik Ve Spor İl Müdürlüğü Spor Kulübü",
    10347: "Kütahya Ticaret Ve Sanayi Odası Mesleki Ve Teknik Anadolu Lisesi",
    12790: "Mimar Sinan Ortaokulu",
    15918: "Kahramanmaraş 100. Yıl Ortaokulu",
    17490: "Afyonkarahisar Maraşal Gençlik Spor Kulübü",
    21257: "Özel Sarıyer Açı İlkokulu",
    25821: "Kaptan Ahmet Fatoğlu Denizcilik Mesleki Ve Teknik Anadolu Lisesi",
    25971: "Çorum B. Prof. Dr. Hayreddin Karaman Anadolu İmam Hatip Lisesi",
}


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def norm_base(name: str) -> str:
    s = tr_fold(name or "")
    s = re.sub(r"[.\-,/()'\"]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def numbers_in(name: str):
    return tuple(re.findall(r"\d+", name))


def school_level(name: str) -> str:
    nf = tr_fold(name)
    for w in SCHOOL_LEVELS:
        if w in nf:
            return w
    return ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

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
                ratio = difflib.SequenceMatcher(None, n1, n2).ratio()
                if ratio < 0.95:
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
                    "okul_mu": okul_mu,
                    "islem": "BIRLESTIR_FUZZY_95_IL_OKUL",
                    "hedef_id": a["id"],
                    "hedef_ad": a["kulup_adi"],
                    "hedef_il": a["il"] or "",
                    "hedef_yaris_sayisi": a["toplam_yaris_sayisi"],
                })

    candidates.sort(key=lambda x: (-float(x["benzerlik"]), -x["hedef_yaris_sayisi"]))
    by_src = {}
    for c in candidates:
        if c["id"] not in by_src:
            by_src[c["id"]] = c
    selected = sorted(by_src.values(), key=lambda x: (-float(x["benzerlik"]), x["id"]))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_2_c_il_okul_95_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi", "benzerlik",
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
