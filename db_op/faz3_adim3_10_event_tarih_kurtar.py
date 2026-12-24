# -*- coding: utf-8 -*-
"""
Faz 3 - Adim 3.10: NULL Tarihli events Kayitlarinin Tarih Kurtarmasi

Kapsam:
yaris_tarihi_baslangic alani NULL/bos olan events kayitlari icin sirasiyla:
1. musabaka_adi icindeki gun-ay-yil (ve varsa bitis tarihi)
2. dosya_adi icindeki YYYY-ay
3. dosya_adi icindeki Unix timestamp (1[5-8]xxxxxxxx.pdf)
4. dosya_adi icindeki 4 haneli yil -> YYYY-01-01
5. musabaka_adi icindeki 4 haneli yil -> YYYY-01-01
6. yaris_sonuclari (dogum_yili + sporcu_yas) >= %70 konsensus yili -> YYYY-01-01

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import datetime
import re
import sqlite3
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TR_MAP = str.maketrans("çğıöşüÇĞİÖŞÜıİđĐ", "cgiosucgiosuiiii")

MONTHS = {
    "ocak": 1, "subat": 2, "mart": 3, "nisan": 4, "mayis": 5, "haziran": 6,
    "temmuz": 7, "agustos": 8, "eylul": 9, "ekim": 10, "kasim": 11, "aralik": 12,
}
MONTH_PAT = "|".join(MONTHS.keys())


def norm(s: str) -> str:
    return (s or "").translate(TR_MAP).lower()


def valid_iso(y: int, m: int, d: int):
    try:
        return datetime.date(y, m, d).isoformat()
    except ValueError:
        return None


def parse_event_date(title_raw: str, dosyalar: list, consensus_yr):
    title = norm(title_raw)

    # 1a. Iki farkli ay araligi: "29 subat-3 mart 2024"
    m = re.search(
        rf"\b(\d{{1,2}})\s*({MONTH_PAT})\s*[-/]\s*(\d{{1,2}})\s*({MONTH_PAT})\s+(19\d{{2}}|20\d{{2}})\b",
        title,
    )
    if m:
        d1, mo1, d2, mo2, yr = int(m.group(1)), MONTHS[m.group(2)], int(m.group(3)), MONTHS[m.group(4)], int(m.group(5))
        s = valid_iso(yr, mo1, d1)
        e = valid_iso(yr, mo2, d2)
        if s:
            return s, e, "1_MUSABAKA_TAM_TARIH"

    # 1b. Tek ay araligi: "22-23-24 haziran 2007" veya "10-12 nisan 2023"
    m = re.search(
        rf"\b(\d{{1,2}})(?:\s*[-/]\s*(\d{{1,2}}))*\s+({MONTH_PAT})\s+(19\d{{2}}|20\d{{2}})\b",
        title,
    )
    if m:
        d1 = int(m.group(1))
        d2 = int(m.group(2)) if m.group(2) else d1
        mo = MONTHS[m.group(3)]
        yr = int(m.group(4))
        s = valid_iso(yr, mo, d1)
        e = valid_iso(yr, mo, d2) if d2 >= d1 else None
        if s:
            return s, e, "1_MUSABAKA_TAM_TARIH"

    # 2. dosya_adi YYYY-ay
    for d in dosyalar:
        dn = norm(d)
        m2 = re.search(rf"(19\d{{2}}|20\d{{2}})[-_]({MONTH_PAT})", dn)
        if m2:
            yr, mo = int(m2.group(1)), MONTHS[m2.group(2)]
            s = valid_iso(yr, mo, 1)
            if s:
                return s, None, "2_DOSYA_YIL_AY"

    # 3. dosya_adi Unix timestamp
    for d in dosyalar:
        dn = norm(d)
        m3 = re.match(r"^(1[5-8]\d{8})\.pdf$", dn)
        if m3:
            ts = int(m3.group(1))
            dt = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).date()
            if 2018 <= dt.year <= 2026:
                return dt.isoformat(), None, "3_DOSYA_UNIX_TS"

    # 4. dosya_adi 4 haneli yil
    for d in dosyalar:
        dn = norm(d)
        m4 = re.search(r"\b(19\d{2}|20\d{2})\b", dn)
        if m4:
            yr = int(m4.group(1))
            if 1995 <= yr <= 2026:
                return f"{yr}-01-01", None, "4_DOSYA_YIL"

    # 5. musabaka_adi 4 haneli yil
    m5 = re.search(r"\b(19\d{2}|20\d{2})\b", title)
    if m5:
        yr = int(m5.group(1))
        if 1995 <= yr <= 2026:
            return f"{yr}-01-01", None, "5_MUSABAKA_YIL"

    # 6. yas konsensusu
    if consensus_yr and 1995 <= consensus_yr <= 2026:
        return f"{consensus_yr}-01-01", None, "6_YAS_KONSENSUS"

    return None, None, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    null_events = conn.execute(
        """
        SELECT id, musabaka_adi, toplam_yaris_sayisi
        FROM events
        WHERE yaris_tarihi_baslangic IS NULL OR TRIM(yaris_tarihi_baslangic) = ''
        ORDER BY toplam_yaris_sayisi DESC
        """
    ).fetchall()

    updates = []
    stats = Counter()
    yaris_covered = 0

    for ev in null_events:
        eid = ev["id"]
        dosyalar = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT dosya_adi FROM yaris_sonuclari WHERE event_id = ? AND dosya_adi IS NOT NULL",
                (eid,),
            )
        ]
        yrs = [
            r[0]
            for r in conn.execute(
                """
                SELECT s.dogum_yili + CAST(y.sporcu_yas AS INTEGER)
                FROM yaris_sonuclari y
                JOIN sporcular s ON s.id = y.sporcu_id
                WHERE y.event_id = ?
                  AND s.dogum_yili IS NOT NULL
                  AND y.sporcu_yas GLOB '[0-9]*'
                  AND CAST(y.sporcu_yas AS INTEGER) BETWEEN 5 AND 60
                """,
                (eid,),
            )
        ]
        cons_yr = None
        if len(yrs) >= 5:
            top_yr, top_cnt = Counter(yrs).most_common(1)[0]
            if top_cnt / len(yrs) >= 0.70:
                cons_yr = top_yr

        s_date, e_date, src = parse_event_date(ev["musabaka_adi"], dosyalar, cons_yr)
        if s_date:
            updates.append((eid, ev["musabaka_adi"], s_date, e_date, src, ev["toplam_yaris_sayisi"] or 0, dosyalar[:2]))
            stats[src] += 1
            yaris_covered += ev["toplam_yaris_sayisi"] or 0

    with open(REPORT_DIR / "faz3_10_event_tarih_kurtarma.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "musabaka_adi", "yaris_tarihi_baslangic", "yaris_tarihi_bitis", "kaynak", "toplam_yaris", "ornek_dosyalar"])
        for u in updates:
            w.writerow([u[0], u[1], u[2], u[3] or "", u[4], u[5], "; ".join(u[6])])

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Kurtarilan event: {len(updates)} / {len(null_events)} (etkilenen yaris: {yaris_covered})")
    for k, v in sorted(stats.items()):
        print(f"  {k}: {v}")

    if args.apply:
        cur = conn.cursor()
        try:
            cur.execute("BEGIN")
            cur.executemany(
                """
                UPDATE events
                SET yaris_tarihi_baslangic = ?,
                    yaris_tarihi_bitis = COALESCE(yaris_tarihi_bitis, ?)
                WHERE id = ?
                """,
                [(u[2], u[3], u[0]) for u in updates],
            )
            conn.commit()
            print("events tarih guncellemeleri uygulandi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
