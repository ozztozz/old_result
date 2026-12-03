# -*- coding: utf-8 -*-
"""
rescue_glued_times_and_tyf_anomalies.py
=======================================
1. ham_satir içinde kulüp adına yapışmış gerçek dereceyi (örn. 'Derneği3:17.60 347 1:35.94 1:41.66'
   veya 'Kurumu1:08.35 322 33.15 35.20') tespit edip gerçek derece/derece_saniye/puan/mesafe
   bilgilerini kurtarır.
2. TYF yaş grubu rekorlarını strictly (yarış_yılı - doğum_yılı) ile yeniden denetler;
   SW/DSQ kodlu satırlarda yanlışlıkla alınmış ara/ihlal sürelerini 'DSQ' yapar.
"""

import argparse
import re
import sqlite3
import sys
from pathlib import Path
from typing import List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.audit_against_tyf_records import parse_tyf_records

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

RE_GLUED_TIME = re.compile(
    r"[A-Za-zçğıİöşüÇĞİÖŞÜ\.\)](\d{1,2}:\d{2}\.\d{2}|\d{2}\.\d{2})(?:[A-Za-zçğıİöşüÇĞİÖŞÜ]|\s|$)"
)
RE_TIME_TOK = re.compile(r"\b(?:(\d{1,2}):)?(\d{1,2})\.(\d{2})\b")
RE_SW_CODE = re.compile(r"\bSW\s*\d+\.\d+|\b(?:DSQ|DQ|DNF|DNS)\b", re.I)


def to_sec(t: str) -> Optional[float]:
    m = re.match(r"^(?:(\d{1,2}):)?(\d{1,2})\.(\d{2})$", t.strip())
    if not m:
        return None
    return int(m.group(1) or 0) * 60.0 + int(m.group(2)) + int(m.group(3)) / 100.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    # 1. DB genelinde ham_satir'da harfe yapışmış gerçek derece kurtarma
    candidates = cur.execute(
        """
        SELECT id, mesafe, derece, derece_saniye, puan, ham_satir
        FROM yaris_sonuclari
        WHERE ham_satir IS NOT NULL
          AND derece_saniye IS NOT NULL AND derece_saniye > 0
        """
    ).fetchall()

    glued_fixes: List[Tuple[str, float, Optional[int], int, int, str, str]] = []
    for yid, mes, deg, ds, puan, ham in candidates:
        m = RE_GLUED_TIME.search(ham)
        if not m:
            continue
        glued_str = m.group(1)
        glued_sec = to_sec(glued_str)
        if not glued_sec or glued_sec <= ds + 5.0:
            continue
        tail = ham[m.end(1) :]
        # Kalan kısımda split'ler ve opsiyonel puan
        splits = [to_sec(tm.group(0)) for tm in RE_TIME_TOK.finditer(tail)]
        splits = [s for s in splits if s is not None]
        if not splits:
            continue
        # Eğer splitlerin toplamı (veya ilk 2 / ilk 4 split'in toplamı) glued_sec'e eşitse VE mevcut ds bunlardan biriyse
        matched_splits = None
        if len(splits) >= 2 and abs((splits[0] + splits[1]) - glued_sec) <= 0.20 and any(abs(s - ds) <= 0.05 for s in splits[:2]):
            matched_splits = 2
        elif len(splits) >= 4 and abs(sum(splits[:4]) - glued_sec) <= 0.30 and any(abs(s - ds) <= 0.05 for s in splits[:4]):
            matched_splits = 4
        if matched_splits is None:
            continue

        # Puan varsa (glued_str'dan hemen sonra 1..4 haneli sayı, split'lerden önce)
        new_puan = puan
        first_split_pos = RE_TIME_TOK.search(tail)
        pre_split = tail[: first_split_pos.start()] if first_split_pos else ""
        m_p = re.search(r"\b(\d{1,4})\b", pre_split)
        if m_p:
            pv = int(m_p.group(1))
            if 1 <= pv <= 1100:
                new_puan = pv

        new_mes = mes
        if matched_splits == 2 and mes == 50:
            new_mes = 100
        elif matched_splits == 4 and mes in (50, 100):
            new_mes = 200

        glued_fixes.append((glued_str, round(glued_sec, 2), new_puan, new_mes, yid, deg, ham))

    # 2. TYF rekorları (strictly event_yili - dogum_yili) ile DSQ/SW kontrolü
    records = parse_tyf_records()
    fastest_rec = {}
    for r in records:
        k = (r["age"], r["gender"], r["mesafe"], r["stil"])
        if k not in fastest_rec or r["sec"] < fastest_rec[k]["sec"]:
            fastest_rec[k] = r

    glued_map = {x[4]: (x[1], x[3]) for x in glued_fixes}
    sw_dsq_fixes: List[Tuple[int, str, str]] = []
    remaining_faster = 0

    for yid, dy, cins, mes, stil, deg, ds, edate, ham in cur.execute(
        """
        SELECT y.id, s.dogum_yili, COALESCE(y.cinsiyet, s.cinsiyet),
               y.mesafe, y.stil, y.derece, y.derece_saniye,
               e.yaris_tarihi_baslangic, y.ham_satir
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
          AND s.dogum_yili IS NOT NULL AND e.yaris_tarihi_baslangic IS NOT NULL
          AND y.mesafe IS NOT NULL AND y.stil IS NOT NULL
        """
    ).fetchall():
        if not cins or not edate[:4].isdigit():
            continue
        g = "KADIN" if cins.upper().startswith("K") else ("ERKEK" if cins.upper().startswith("E") else "")
        if not g:
            continue
        age = int(edate[:4]) - int(dy)
        if age < 7 or age > 30:
            continue
        eff_ds, eff_mes = glued_map.get(yid, (ds, mes))
        rec_age = 13 if age <= 13 else (99 if age >= 19 else age)
        rec = fastest_rec.get((rec_age, g, eff_mes, stil)) or fastest_rec.get((99, g, eff_mes, stil))
        if not rec:
            continue
        if eff_ds < rec["sec"] - 0.05:
            if ham and RE_SW_CODE.search(ham):
                sw_dsq_fixes.append((yid, deg, ham))
            else:
                remaining_faster += 1

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  1. Yapisik gercek derece kurtarilacak (DB geneli): {len(glued_fixes)}")
    for gs, gsec, npuan, nmes, yid, old_d, ham in glued_fixes[:8]:
        print(f"     [{yid}] {old_d!r} -> {gs!r} (mesafe->{nmes}, puan->{npuan}) | {ham!r}")
    print(f"  2. TYF rekoru alti SW/DSQ kodlu -> 'DSQ' yapilacak: {len(sw_dsq_fixes)}")
    for yid, old_d, ham in sw_dsq_fixes[:5]:
        print(f"     [{yid}] {old_d!r} -> 'DSQ' | {ham!r}")
    print(f"  3. Kalan rekor-ustu kayit (strictly yaris_yili - dogum_yili): {remaining_faster}")

    if args.dry_run:
        conn.close()
        return 0

    cur.executemany(
        "UPDATE yaris_sonuclari SET derece=?, derece_saniye=?, puan=?, mesafe=? WHERE id=?",
        [(gs, gsec, npuan, nmes, yid) for gs, gsec, npuan, nmes, yid, _, _ in glued_fixes],
    )
    cur.executemany(
        "UPDATE yaris_sonuclari SET derece='DSQ', derece_saniye=NULL, puan=NULL WHERE id=?",
        [(yid,) for yid, _, _ in sw_dsq_fixes],
    )
    conn.commit()
    ic = cur.execute("PRAGMA integrity_check").fetchall()
    conn.close()
    print(f"[OK] Uygulandi! integrity_check={ic}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
