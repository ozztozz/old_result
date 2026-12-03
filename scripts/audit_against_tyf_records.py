# -*- coding: utf-8 -*-
"""
audit_against_tyf_records.py
============================
https://www.tyf.gov.tr/spor/yuzme/rekorlar.html sayfasındaki SCM ve LCM
yaş grubu rekorlarını çeker ve database/yuzme_veritabani_merged.db ile karşılaştırır:
1. Yaş + cinsiyet + branş bazında TYF rekorundan daha hızlı (şüpheli/hatalı) sonuçları listeler.
2. Rekor sahiplerinin aynı derecesinin veritabanımızda doğru sporcu/mesafe/stil ile
   kayıtlı olup olmadığını kontrol eder.
"""

import re
import sqlite3
import sys
import urllib.request
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"
URL = "https://www.tyf.gov.tr/spor/yuzme/rekorlar.html"

STIL_MAP = {
    "SERBEST": "Serbest",
    "SIRTÜSTÜ": "Sırtüstü",
    "SIRTUSTU": "Sırtüstü",
    "KURBAĞALAMA": "Kurbağalama",
    "KURBAGALAMA": "Kurbağalama",
    "KELEBEK": "Kelebek",
    "KARIŞIK": "Karışık",
    "KARISIK": "Karışık",
}


class TblParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_td = False
        self.in_tr = False
        self.in_table = False
        self.tables: List[List[List[str]]] = []
        self.cur_tbl: List[List[str]] = []
        self.cur_row: List[str] = []
        self.cur_cell: List[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.in_table = True
            self.cur_tbl = []
        elif tag == "tr" and self.in_table:
            self.in_tr = True
            self.cur_row = []
        elif tag in ("td", "th") and self.in_tr:
            self.in_td = True
            self.cur_cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.in_td:
            self.in_td = False
            self.cur_row.append(re.sub(r"\s+", " ", "".join(self.cur_cell)).strip())
        elif tag == "tr" and self.in_tr:
            self.in_tr = False
            if self.cur_row:
                self.cur_tbl.append(self.cur_row)
        elif tag == "table" and self.in_table:
            self.in_table = False
            self.tables.append(self.cur_tbl)

    def handle_data(self, data):
        if self.in_td:
            self.cur_cell.append(data)


def time_to_sec(t: str) -> Optional[float]:
    m = re.match(r"^(?:(\d{1,2}):)?(\d{1,2})\.(\d{2})$", t.strip())
    if not m:
        return None
    return int(m.group(1) or 0) * 60.0 + int(m.group(2)) + int(m.group(3)) / 100.0


def parse_tyf_records() -> List[Dict]:
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", errors="ignore")
    p = TblParser()
    p.feed(html)

    records = []
    for tbl in p.tables:
        cur_age = None
        cur_gender = None
        cur_pool = None
        for row in tbl:
            if len(row) == 1:
                hdr = row[0]
                m_h = re.search(
                    r"(1[0-9]|[7-9]|Açık)\+?\s*Yaş\s+(Kadın|Erkek|Karma)\s+(Kısa|Uzun)\s+Kulvar",
                    hdr,
                    re.I,
                )
                if m_h:
                    age_raw = m_h.group(1)
                    cur_age = 99 if age_raw.lower().startswith("aç") else int(age_raw)
                    g_raw = m_h.group(2).upper()
                    cur_gender = "KADIN" if "KAD" in g_raw else ("ERKEK" if "ERK" in g_raw else "KARMA")
                    cur_pool = "SCM" if "kısa" in m_h.group(3).lower() else "LCM"
                continue

            if len(row) >= 3 and row[0] != "Mesafe / Stil" and cur_age is not None:
                ev_str, athlete, deg = row[0], row[1], row[2]
                if "bayrak" in ev_str.lower() or "4x" in ev_str.lower() or cur_gender == "KARMA":
                    continue
                m_ev = re.match(r"^(\d+)m\s+(.+)$", ev_str.strip(), re.I)
                if not m_ev:
                    continue
                mesafe = int(m_ev.group(1))
                stil = STIL_MAP.get(m_ev.group(2).strip().upper())
                sec = time_to_sec(deg)
                if not stil or not sec:
                    continue
                date_str = row[4] if len(row) > 4 else ""
                records.append({
                    "age": cur_age,
                    "gender": cur_gender,
                    "pool": cur_pool,
                    "mesafe": mesafe,
                    "stil": stil,
                    "athlete": athlete.strip(),
                    "derece": deg.strip(),
                    "sec": sec,
                    "date": date_str,
                })
    return records


def main() -> int:
    records = parse_tyf_records()
    ages = sorted({r["age"] for r in records})
    print(f"Cekilen bireysel TYF rekoru: {len(records)} | Yas gruplari: {ages}")

    # Her (age, gender, mesafe, stil) icin en hizli rekor (SCM/LCM arasindan en dusuk sure)
    fastest_rec: Dict[Tuple[int, str, int, str], Dict] = {}
    for r in records:
        k = (r["age"], r["gender"], r["mesafe"], r["stil"])
        if k not in fastest_rec or r["sec"] < fastest_rec[k]["sec"]:
            fastest_rec[k] = r

    conn = sqlite3.connect(f"file:{MERGED_DB}?mode=ro", uri=True)
    cur = conn.cursor()

    # 1. Rekoru gecen sonuclari kontrol et
    # Yasi bilinen sonuclar: hesaplanan_yas veya (event_yili - dogum_yili)
    rows = cur.execute(
        """
        SELECT y.id, y.sporcu_id, s.sporcu_adi, s.dogum_yili, COALESCE(y.cinsiyet, s.cinsiyet),
               y.mesafe, y.stil, y.derece, y.derece_saniye, y.hesaplanan_yas,
               e.yaris_tarihi_baslangic, e.musabaka_adi, y.kaynak_turu, y.ham_satir
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
          AND y.mesafe IS NOT NULL AND y.stil IS NOT NULL
        """
    ).fetchall()

    faster_than_rec = []
    by_age_bucket = defaultdict(int)
    by_src = defaultdict(int)

    # Ayrica sporcu+derece eslesmesi icin indeks
    by_time_event: Dict[Tuple[int, str, int], List[Tuple]] = defaultdict(list)

    for r in rows:
        yid, sid, sname, dy, cins, mes, stil, deg, ds, hyas, edate, ename, src, ham = r
        g = "KADIN" if cins and cins.upper().startswith("K") else ("ERKEK" if cins and cins.upper().startswith("E") else "")
        by_time_event[(mes, stil, round(ds * 100))].append(r)
        if not g:
            continue

        age = None
        if hyas and 6 <= hyas <= 35:
            age = int(hyas)
        elif dy and edate and len(edate) >= 4 and edate[:4].isdigit():
            age = int(edate[:4]) - int(dy)

        if age is None or age < 7 or age > 30:
            continue

        # Yas grubuna uygun rekoru bul: yas <= 13 ise 13 yas rekoru, 14..18 ise kendi yasi, >=19 ise 99 (Acik)
        rec_age = 13 if age <= 13 else (99 if age >= 19 else age)
        rec = fastest_rec.get((rec_age, g, mes, stil))
        if not rec:
            # 13 yas yoksa Acik yas rekoruna bak
            rec = fastest_rec.get((99, g, mes, stil))
        if not rec:
            continue

        # 0.05s tolerans (yuvarlama/kronometre)
        if ds < rec["sec"] - 0.05:
            faster_than_rec.append((rec, age, r))
            by_age_bucket[rec_age] += 1
            by_src[src or "NULL"] += 1

    print(f"\n=== 1. TYF REKORUNDAN DAHA HIZLI KAYITLAR: {len(faster_than_rec)} ===")
    print("  Yas grubuna gore:", dict(sorted(by_age_bucket.items())))
    print("  Kaynaga gore:", dict(sorted(by_src.items(), key=lambda x: -x[1])))
    for rec, age, r in sorted(faster_than_rec, key=lambda x: x[0]["sec"] - x[2][8], reverse=True)[:25]:
        print(
            f"  [yas={age} vs rec_age={rec['age']} {rec['gender']} {rec['mesafe']}m {rec['stil']}] "
            f"DB={r[7]} ({r[8]}s) < REC={rec[0]['derece'] if False else rec['derece']} ({rec['sec']}s) | "
            f"id={r[0]} {r[2]!r} dy={r[3]} src={r[12]} | ham={r[13]!r}"
        )

    # 2. TYF rekor derecelerinin DB'de sporcu eslesmesi
    matched_exact = 0
    matched_diff_athlete = []
    not_found = 0
    for rec in records:
        key = (rec["mesafe"], rec["stil"], round(rec["sec"] * 100))
        cands = by_time_event.get(key, [])
        if not cands:
            not_found += 1
            continue
        rec_norm = normalize_tr(rec["athlete"])
        found_same = any(
            normalize_tr(c[2]) == rec_norm or rec_norm in normalize_tr(c[2]) or normalize_tr(c[2]) in rec_norm
            for c in cands
        )
        if found_same:
            matched_exact += 1
        else:
            # Sadece DB'de baska sporcu var mi (belki baska bir kisi ayni dereceyi yuzmustur, veya sporcu adi hatali!)
            matched_diff_athlete.append((rec, [(c[2], c[3], c[10], c[12]) for c in cands[:3]]))

    print(f"\n=== 2. TYF REKOR SAHIPLERININ DB KONTROLU ({len(records)} rekor) ===")
    print(f"  Dogrudan eslesen (ayni sporcu + derece + brans): {matched_exact}")
    print(f"  Ayni derece+brans var ama farkli sporcu adi: {len(matched_diff_athlete)}")
    print(f"  DB'de bu derece+brans hic yok (eski yil/yurtdisi vb.): {not_found}")
    for rec, cands in matched_diff_athlete[:15]:
        print(f"  [TYF: {rec['age']}y {rec['gender']} {rec['mesafe']}m {rec['stil']} {rec['derece']} - {rec['athlete']!r} ({rec['date']})] -> DB: {cands}")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
