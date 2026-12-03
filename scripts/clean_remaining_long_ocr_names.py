# -*- coding: utf-8 -*-
"""
clean_remaining_long_ocr_names.py
=================================
Kalan 35+ karakterli uzun sporcu kayıtlarını temizler:
1. Saf DQ kural cümlelerini siler.
2. OCR'da küçük 'i'/'s' karışmış soyadlı 'Ad SOYADi Kulüp...' yapışmalarını ayırır.
3. Boşluksuz çift yazılmış kulüp/bayrak adlarını ('...KulübüEskişehir...') tekilleştirir.
"""

import argparse
import re
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

RE_PURE_DQ_REM = re.compile(
    r"(?:yapılmadığından|olmadigindan|dokunarak\s+dönüş|yüzme\s+esansında|duvardan\s+ayrılırken)",
    re.I,
)

# En az 3 harfli büyük-harf baskın soyadı (küçük i, s olabilir) + Kulüp/Okul/İl başlangıcı
RE_OCR_ATH_CLUB = re.compile(
    r"^([A-ZÇĞIİÖŞÜa-zçğıöşü\.\'\-]{2,}(?:\s+[A-ZÇĞIİÖŞÜa-zçğıöşü\.\'\-]{2,}){0,2}\s+"
    r"[A-ZÇĞIİÖŞÜ][A-ZÇĞIİÖŞÜis]{2,}(?:\s+[A-ZÇĞIİÖŞÜ][A-ZÇĞIİÖŞÜis]{2,})?)\s+"
    r"((?:Istanbul|İstanbul|Ozel|Özel|Ankara|Izmir|İzmir|Bursa|Antalya|Konya|Adana|Mersin|"
    r"Gaziantep|Kayseri|Trabzon|Samsun|Edirne|Eskisehir|Eskişehir|Kocaeli|Sakarya|Denizli|"
    r"Mugla|Muğla|Kartal|Atletik|Bogazici|Boğaziçi|Enka|Fenerbahce|Fenerbahçe|Galatasaray|"
    r"Besiktas|Beşiktaş|Ted|Bahcesehir|Bahçeşehir|Fatih|Muratpasa|Manavgat|Yuzme|Yüzme|"
    r"Genclik|Gençlik|Spor|Belediye|Yazir|Acibadem|Afyonkarahisar|Anabilim|Modafen|"
    r"Beylikduzu|Kadikoy|Uskudar|Besiktas|Bakirkoy|Sariyer|Maltepe|Pendik|Tuzla)\b.*)$"
)

RE_CLUB_START = re.compile(
    r"\b(?:kulübü|kulubu|kulub|kulubi|kulut|belediyesi|üniversitesi|universitesi|okulları|ortaokulu|lisesi|koleji)\b",
    re.I,
)


def dedup_no_space_repeat(s: str) -> str:
    words = s.split()
    if len(words) < 4:
        return s
    anchor = (words[0] + " " + words[1])[:12]
    if len(anchor) >= 10:
        idx = s.find(anchor, len(anchor) + 6)
        if idx > 0:
            first = s[:idx].strip()
            second = s[idx:].strip()
            if len(first) >= 15 and len(second) >= 15:
                return first if len(first) >= len(second) else second
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    kl_by_norm = {
        normalize_tr(kname): kid
        for kid, kname in cur.execute("SELECT id, kulup_adi FROM kulupler").fetchall()
        if kname
    }

    rows = cur.execute(
        "SELECT id, sporcu_adi FROM sporcular WHERE LENGTH(sporcu_adi) > 35 AND sporcu_adi NOT LIKE 'Maskeli%'"
    ).fetchall()

    dq_del_ids = []
    club_splits = []
    repeat_fixes = []

    for sid, sname in rows:
        s = sname.strip()
        if RE_PURE_DQ_REM.search(s):
            dq_del_ids.append((sid, s))
            continue

        if not RE_CLUB_START.search(s.split()[0]):
            m = RE_OCR_ATH_CLUB.match(s)
            if m:
                ath = m.group(1).strip()
                clb = m.group(2).strip()
                if not RE_CLUB_START.search(ath) and 2 <= len(ath.split()) <= 4:
                    club_splits.append((sid, s, ath, clb))
                    continue

        deduped = dedup_no_space_repeat(s)
        if deduped != s:
            repeat_fixes.append((sid, s, deduped))

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  1. Saf DQ cumlesi silinecek: {len(dq_del_ids)}")
    for sid, s in dq_del_ids[:5]:
        print(f"     [{sid}] {s!r}")
    print(f"  2. OCR Sporcu+Kulup ayrilacak: {len(club_splits)}")
    for sid, os_, ath, clb in club_splits[:8]:
        print(f"     [{sid}] {os_!r} -> {ath!r} | {clb!r}")
    print(f"  3. Bosluksuz tekrar tekillestirilecek: {len(repeat_fixes)}")
    for sid, os_, ns in repeat_fixes[:8]:
        print(f"     [{sid}] {os_!r} -> {ns!r}")

    if args.dry_run:
        conn.close()
        return 0

    if dq_del_ids:
        ids = [sid for sid, _ in dq_del_ids]
        qm = ",".join("?" * len(ids))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE sporcu_id IN ({qm})", ids)
        cur.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id IN ({qm})", ids)
        cur.execute(f"DELETE FROM sporcular WHERE id IN ({qm})", ids)

    for sid, _, ath, clb in club_splits:
        kid = kl_by_norm.get(normalize_tr(clb))
        if kid is not None:
            cur.execute("UPDATE yaris_sonuclari SET kulup_id=COALESCE(kulup_id, ?) WHERE sporcu_id=?", (kid, sid))
        cur.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (ath, sid))

    for sid, _, ns in repeat_fixes:
        cur.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (ns, sid))

    conn.commit()
    conn.close()
    print("[OK] Tamamlandi.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
