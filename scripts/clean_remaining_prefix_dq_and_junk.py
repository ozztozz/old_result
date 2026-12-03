# -*- coding: utf-8 -*-
"""
clean_remaining_prefix_dq_and_junk.py
=====================================
1. Başına DQ kural metni yapışmış gerçek sporcuları ('Eller Ayrılmış Şekilde ... Ayşe Yağmur YILDIZ',
   'Kendi Kuralına Uygun ... Deniz Çınar ALTIPARMAK' vb.) ayırıp gerçek sporcu adına döndürür,
   DQ açıklamasını yaris_sonuclari.uyari_notu alanına taşır.
2. Tamamen DQ cümlesi olan veya '(Zaman: ),', 'GENÇLER KATAGORİSİ Açık:', '8', '9' gibi
   sahte sporcu kayıtlarını temizler.
3. Ġ -> İ, ġ -> ş encoding düzeltmesi (sporcular & kulupler) ve sonda kalan virgül/tırnak temizliği yapar.
"""

import argparse
import re
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

RE_DQ_PREFIX_START = re.compile(
    r"^(?:eller\s+ayr[ıi]lm[ıi][şs]|kendi\s+kural[ıi]na|ayak\s+vuru[şs]u|duvara\s+[ıi]ki|"
    r"d[öo]n[üu][şs]te|bitiri[şs]te|[çc][ıi]k[ıi][şs]ta|sinyalden|tek\s+el|"
    r"y[üu]z[üu]c[üu]|sporcu|15\s*m\b|bir\s+[öo]nceki|vuru[şs]undan|hareketsizli[ğg]ini|"
    r"platformundan|takım\s+arkada[şs][ıi]|var[ıi][şs]\s+duvar[ıi]na)\b",
    re.I,
)

RE_END_ATHLETE = re.compile(
    r"^(.+?)\s+([A-ZÇĞIİÖŞÜ][a-zçğıöşü]{1,20}(?:\s+[A-ZÇĞIİÖŞÜ][a-zçğıöşü]{1,20}){0,2}\s+[A-ZÇĞIİÖŞÜ]{2,25})$"
)

RE_EXACT_JUNK = re.compile(
    r"^(?:\d{1,3}|\(Zaman:\s*\),?|GENÇLER KATAGORİSİ Açık:)$",
    re.I,
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    prefix_dq_splits = []
    pure_junk_ids = []
    encoding_or_punct_fixes = []

    for sid, sname in cur.execute("SELECT id, sporcu_adi FROM sporcular").fetchall():
        if not sname:
            pure_junk_ids.append((sid, sname))
            continue
        s = sname.strip()
        if RE_EXACT_JUNK.match(s):
            pure_junk_ids.append((sid, s))
            continue

        if len(s) > 35 and not s.startswith("Maskeli") and RE_DQ_PREFIX_START.match(s):
            m = RE_END_ATHLETE.match(s)
            if m:
                dq_part = m.group(1).strip()
                ath_part = m.group(2).strip()
                ath_part = re.sub(
                    r"^(?:(?:Eş|Zamanl[ıi]?|Zama|Za|Do|D|Yap[ıi]lm[a-zçğıöşü]*|Uygun|Kural[ıi]na|Dokun[a-zçğıöşü]*|Ayr[ıi]l[a-zçğıöşü]*|Şekilde)\s+)+",
                    "",
                    ath_part,
                ).strip()
                prefix_dq_splits.append((sid, s, ath_part, dq_part))
            else:
                pure_junk_ids.append((sid, s))
            continue

        ns = s.replace("Ġ", "İ").replace("ġ", "ş")
        ns = ns.replace('"', "").rstrip(",").strip()
        ns = re.sub(r"\s+", " ", ns).strip()
        if ns != sname:
            encoding_or_punct_fixes.append((ns, sid, sname))

    club_enc_fixes = []
    for kid, kname in cur.execute("SELECT id, kulup_adi FROM kulupler WHERE kulup_adi LIKE '%Ġ%' OR kulup_adi LIKE '%ġ%'").fetchall():
        nn = kname.replace("Ġ", "İ").replace("ġ", "ş")
        if nn != kname:
            club_enc_fixes.append((nn, kid, kname))

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  1. Prefix-DQ -> gercek sporcu kurtarilacak: {len(prefix_dq_splits)}")
    for sid, os_, ath, dq in prefix_dq_splits[:8]:
        print(f"     [{sid}] {os_!r} -> {ath!r} (not: {dq[:30]}...)")
    print(f"  2. Tamamen DQ/cop silinecek sporcu: {len(pure_junk_ids)}")
    for sid, os_ in pure_junk_ids[:8]:
        print(f"     [{sid}] {os_!r}")
    print(f"  3. Sporcu encoding/tirnak/virgul duzeltilecek: {len(encoding_or_punct_fixes)}")
    for nn, sid, on in encoding_or_punct_fixes[:8]:
        print(f"     [{sid}] {on!r} -> {nn!r}")
    print(f"  4. Kulup encoding (Ġ/ġ) duzeltilecek: {len(club_enc_fixes)}")

    if args.dry_run:
        conn.close()
        return 0

    for sid, _, ath, dq in prefix_dq_splits:
        cur.execute(
            "UPDATE yaris_sonuclari SET uyari_notu=COALESCE(NULLIF(uyari_notu, ''), ?) WHERE sporcu_id=?",
            (dq, sid),
        )
        cur.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (ath, sid))

    if pure_junk_ids:
        ids = [sid for sid, _ in pure_junk_ids]
        for i in range(0, len(ids), 900):
            ch = ids[i : i + 900]
            qm = ",".join("?" * len(ch))
            cur.execute(f"DELETE FROM yaris_sonuclari WHERE sporcu_id IN ({qm})", ch)
            cur.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id IN ({qm})", ch)
            cur.execute(f"DELETE FROM sporcular WHERE id IN ({qm})", ch)

    cur.executemany("UPDATE sporcular SET sporcu_adi=? WHERE id=?", [(nn, sid) for nn, sid, _ in encoding_or_punct_fixes])
    for nn, kid, _ in club_enc_fixes:
        ex = cur.execute("SELECT id FROM kulupler WHERE kulup_adi=? AND id!=?", (nn, kid)).fetchone()
        if ex:
            cur.execute("UPDATE yaris_sonuclari SET kulup_id=? WHERE kulup_id=?", (ex[0], kid))
            cur.execute("UPDATE sporcular SET birincil_kulup_id=? WHERE birincil_kulup_id=?", (ex[0], kid))
            cur.execute("DELETE FROM kulupler WHERE id=?", (kid,))
        else:
            cur.execute("UPDATE kulupler SET kulup_adi=? WHERE id=?", (nn, kid))

    conn.commit()
    conn.close()
    print("[OK] Temizlik tamamlandi.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
