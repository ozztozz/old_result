# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.9 (Analiz): Yabancı Kulüpler ve Uluslararası Masterlar Takımları

Kapsam:
- Yabancı dil/karakter ('q', 'w', 'x', 'ə', 'swimming', 'aquatic', 'federation', 'club', 'masters', vb.),
  ülke/federasyon adları ve ülke kodları (UAE, JUG, LFG, UKR, BUL, ROU, GEO, KAZ, AZE vb.).
- Mükerrer olabilecek ülke/yabancı kulüp gruplarının tespiti.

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

FOREIGN_KEYWORDS = re.compile(
    r"\b(swimming|aquatic|aquatics|federation|national|club|waterpolo|water|element|"
    r"azerbaijan|georgia|georgian|bulgaria|bulgarian|romania|romanian|greece|greek|"
    r"russia|russian|ukraine|ukrainian|kazakhstan|macedonia|serbia|moldova|iran|iraq|"
    r"syria|egypt|lebanon|jordan|germany|france|italy|spain|spain|poland|hungary|"
    r"croatia|slovenia|slovakia|belarus|uzbekistan|turkmenistan|kyrgyzstan|"
    r"uae|jug|lfg|skopje|ruse|sofia|varna|burgas|tbilisi|baku|athens|thessaloniki|"
    r"paliro|falirou|step|neptun|dolphin|spartak|dinamo|cska)\b",
    re.IGNORECASE,
)

COUNTRY_PREFIX = re.compile(
    r"^(sc|vk|pk|bk|pc|ao|ac|fc)\s+",
    re.IGNORECASE,
)

NON_TR_CHARS = re.compile(r"[qwxQWXəƏäÄß]")


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = conn.execute(
        "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler ORDER BY toplam_yaris_sayisi DESC, id"
    ).fetchall()

    rows_out = []
    for c in clubs:
        name = c["kulup_adi"]
        nf = tr_fold(name)
        reasons = []
        if FOREIGN_KEYWORDS.search(nf):
            reasons.append("YABANCI_KW")
        if COUNTRY_PREFIX.match(name):
            reasons.append("ONEK_SC_VK_PK")
        if NON_TR_CHARS.search(name):
            reasons.append("YABANCI_HARF")
        if c["il"] and c["il"] in ("Skopje",):
            reasons.append("YABANCI_IL")
        if not reasons:
            continue
        ys_cnt = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id = ?", (c["id"],)).fetchone()[0]
        rows_out.append({
            "id": c["id"],
            "kulup_adi": name,
            "il": c["il"] or "",
            "okul_mu": c["okul_mu"],
            "yaris_sayisi": ys_cnt,
            "sebep": "+".join(reasons),
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_9_yabanci_kulupler_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "kulup_adi", "il", "okul_mu", "yaris_sayisi", "sebep"],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Toplam tespit edilen yabanci/uluslararasi aday: {len(rows_out)}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
