# -*- coding: utf-8 -*-
"""
clean_non_person_athletes.py
============================
Sporcu olamayacak sahte/çöp kayıtları (baraj satırları, rekor başlıkları,
şampiyona/müsabaka başlıkları, 'erkek/bayan :', 1-2 karakterlik OCR artıkları vb.)
ve bunlara bağlı sahte `yaris_sonuclari` / `sporcu_kulup_tarihce` satırlarını temizler.

Not: Gerçek yarış sonucu içeren kulüp adlı kayıtlar (ör. 'Enka Spor KULÜBÜ')
veri kaybını önlemek için bu scriptte silinmez (ayrıca raporlanır).

Varsayılan olarak dry-run çalışır; uygulamak için `--apply` verin.
"""

import argparse
import os
import re
import sqlite3
import sys
from typing import List, Tuple

# Kesinlikle sporcu adı olamayacak başlık/baraj/rekor/OCR kalıpları
NON_PERSON_RE = re.compile(
    r"(\brekor\w*|\bbaraj\w*|\bkulvar\w*|\bmaster\w*|\b[şs]ampiyona\w*|\bm[üu]sabaka\w*|"
    r"\bfederasyon\w*|\bturkcell\b|\bm[İi]ll[İi]\s*tak[ıi]m|\ba[çc][ıi]k\s*y[aı]?[şs]\b|"
    r"\by[ıi]ld[ıi]z\s*-\s*gen[çc]|\bgen[çc]\s*-\s*a[çc][ıi]k|\bbayan\s*[-/]\s*erkek|\berkek\s*[-/]\s*bayan|"
    r"\bprince\s+islands\b|"
    r"\bk[ıi]sa\s+kulvar|\buzun\s+kulvar|\bkat[ıi]l[ıi]m\b|\bs[ıi]ralama\b|\bsonuc\w*|\bsonu[çc]\w*|"
    r"\bs[çc]\b|\btyf\b|\bmeb\b|\bgsb\b|\by[üu]zme\s+il\b|\b[İi]l\s+temsilci|"
    r"[:/+*@#=<>])",
    re.I,
)

CLUB_NAME_RE = re.compile(
    r"\b(kul[üu]b[üu]|kulubu|belediye\w*|kolej\w*|[üu]niversite\w*|akademi\w*|ortaokul\w*|[İi]lkokul\w*)\b",
    re.I,
)


def run_cleanup(db_path: str, apply: bool = False) -> None:
    if not os.path.exists(db_path):
        print(f"[HATA] DB bulunamadı: {db_path}")
        sys.exit(1)

    conn = sqlite3.connect(db_path, timeout=60)
    conn.execute("PRAGMA busy_timeout=60000;")
    cur = conn.cursor()

    rows = cur.execute("""
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi
        FROM sporcular
        WHERE sporcu_adi NOT LIKE 'Maskeli sporcu%'
          AND COALESCE(cinsiyet, '') != 'Takım'
    """).fetchall()

    to_delete: List[Tuple[str, Tuple]] = []
    club_named: List[Tuple] = []

    for r in rows:
        sid, name, dy, cin, cid, cnt = r
        n = (name or "").strip()
        if not n or len(n) <= 2:
            to_delete.append(("TOO_SHORT", r))
        elif CLUB_NAME_RE.search(n):
            club_named.append(r)
        elif NON_PERSON_RE.search(n):
            to_delete.append(("NON_PERSON", r))

    print(f"[*] DB: {db_path} | Mod: {'APPLY' if apply else 'DRY-RUN'}")
    print(f"[*] Silinecek çöp sporcu sayısı: {len(to_delete)}")
    print(f"[*] Bilgi — Kulüp adlı (silinmeyen, ayrı incelenmeli) kayıt: {len(club_named)}")

    for tag, r in to_delete[:40]:
        print(f"    [{tag}] {r}")
    if len(to_delete) > 40:
        print(f"    ... ve {len(to_delete) - 40} kayıt daha")

    if not apply or not to_delete:
        conn.close()
        return

    del_ids = [r[0] for _, r in to_delete]
    deleted_results = 0
    deleted_hist = 0
    deleted_athletes = 0

    try:
        for i in range(0, len(del_ids), 500):
            chunk = del_ids[i : i + 500]
            ph = ",".join("?" for _ in chunk)
            cur.execute(f"DELETE FROM yaris_sonuclari WHERE sporcu_id IN ({ph})", chunk)
            deleted_results += cur.rowcount
            cur.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id IN ({ph})", chunk)
            deleted_hist += cur.rowcount
            cur.execute(f"DELETE FROM sporcular WHERE id IN ({ph})", chunk)
            deleted_athletes += cur.rowcount

        conn.commit()
        print(
            f"[OK] {deleted_athletes} çöp sporcu, {deleted_results} sahte yarış sonucu, "
            f"{deleted_hist} kulüp tarihçe kaydı silindi."
        )
    except Exception as exc:
        conn.rollback()
        print(f"[HATA] Geri alındı: {exc}")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Sporcu olamayacak çöp/başlık/baraj/rekor kayıtlarını temizler.")
    p.add_argument("--db", default="database/yuzme_veritabani.db")
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    run_cleanup(args.db, apply=args.apply)
