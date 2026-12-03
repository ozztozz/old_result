# -*- coding: utf-8 -*-
"""
fix_distance_misclassifications.py
==================================
yuzme_veritabani_merged.db içindeki mesafe kaymalarını güvenli kanıtlarla düzeltir:
1. ham_satir içinde derece sonrası toplamı derece_saniye'ye eşit 2 split varsa -> 100m,
   4 split varsa -> 200m yapar.
2. Aynı (event_id, yaris_no, stil) grubunda güvenilir kaynak/çoğunluk mutabakatı varsa
   (ve satırın derece_saniye değeri hedef mesafe aralığına uyuyorsa) mesafe'yi eşitler.
3. Kalan imkansız `mesafe=50 AND stil='Karışık'` satırlarını süre/grup bilgisine göre
   100m / 200m / 400m olarak düzeltir.
4. Mesafe düzeltmesi sonrası aynı (event_id, sporcu_id, mesafe, stil, derece_saniye)
   üzerinde oluşan mükerrer satırları temizler.
"""

import argparse
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

RE_TIME_TOK = re.compile(r"\b(?:(\d{1,2}):)?(\d{1,2})\.(\d{2})\b")

TRUSTED_SOURCES = {"METIN_PDF", "CANLI_SONUC", "TARANMIS_OCR"}

DIST_BOUNDS = {
    25: (10.0, 90.0),
    50: (19.5, 110.0),
    100: (43.0, 220.0),
    200: (95.0, 420.0),
    400: (200.0, 750.0),
    800: (440.0, 1400.0),
    1500: (840.0, 2600.0),
}


def parse_sec(tok_m: re.Match) -> float:
    mins = int(tok_m.group(1) or 0)
    secs = int(tok_m.group(2))
    cs = int(tok_m.group(3))
    return mins * 60.0 + secs + cs / 100.0


def infer_dist_from_ham_splits(ham: str, derece: str, ds: float) -> Optional[int]:
    if not ham or not derece or not ds or ds <= 0:
        return None
    idx = ham.find(derece)
    if idx < 0:
        return None
    tail = ham[idx + len(derece) :]
    times = [parse_sec(m) for m in RE_TIME_TOK.finditer(tail)]
    # 2 adet 50m split toplamı == derece_saniye -> 100m
    if len(times) >= 2 and abs((times[0] + times[1]) - ds) <= 0.15:
        return 100
    # 4 adet 50m split toplamı == derece_saniye -> 200m
    if len(times) >= 4 and abs(sum(times[:4]) - ds) <= 0.25:
        return 200
    return None


def fits_bounds(dist: int, ds: Optional[float]) -> bool:
    if ds is None or ds <= 0:
        return True
    lo, hi = DIST_BOUNDS.get(dist, (0.0, 99999.0))
    return lo <= ds <= hi


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    # 1. Split toplamı kanıtı (ham_satir)
    split_rows = cur.execute(
        """
        SELECT id, mesafe, stil, derece, derece_saniye, ham_satir
        FROM yaris_sonuclari
        WHERE ham_satir IS NOT NULL
          AND derece_saniye IS NOT NULL AND derece_saniye > 0
          AND mesafe IN (50, 100)
        """
    ).fetchall()

    rule1_updates: List[Tuple[int, int]] = []  # (new_mesafe, row_id)
    rule1_ids = set()
    for yid, mes, stil, der, ds, ham in split_rows:
        inferred = infer_dist_from_ham_splits(ham, der, ds)
        if inferred and inferred != mes and fits_bounds(inferred, ds):
            # 100m'den 200m'ye veya 50m'den 100m/200m'ye
            if inferred > mes:
                rule1_updates.append((inferred, yid))
                rule1_ids.add(yid)

    # 2. (event_id, yaris_no, stil) mutabakatı
    race_groups: Dict[Tuple[int, str, str], List[Tuple[int, int, Optional[float], str]]] = defaultdict(list)
    for yid, ev_id, yno, mes, stil, ds, src in cur.execute(
        """
        SELECT id, event_id, yaris_no, mesafe, stil, derece_saniye, COALESCE(kaynak_turu, '')
        FROM yaris_sonuclari
        WHERE event_id IS NOT NULL AND yaris_no IS NOT NULL AND yaris_no != '' AND stil IS NOT NULL AND mesafe IS NOT NULL
        """
    ).fetchall():
        eff_mes = mes
        race_groups[(ev_id, yno, stil)].append((yid, eff_mes, ds, src))

    rule1_map = {yid: nm for nm, yid in rule1_updates}
    rule2_updates: List[Tuple[int, int]] = []
    rule2_ids = set()

    for key, items in race_groups.items():
        if len(items) < 2:
            continue
        dists = {rule1_map.get(yid, mes) for yid, mes, _, _ in items}
        if len(dists) <= 1:
            continue
        # Güvenilir kaynaklardan oy topla
        trusted_votes = Counter(
            rule1_map.get(yid, mes)
            for yid, mes, _, src in items
            if src in TRUSTED_SOURCES and not (key[2] == "Karışık" and rule1_map.get(yid, mes) == 50)
        )
        all_votes = Counter(
            rule1_map.get(yid, mes)
            for yid, mes, _, _ in items
            if not (key[2] == "Karışık" and rule1_map.get(yid, mes) == 50)
        )
        target_dist = None
        if trusted_votes:
            top_d, top_c = trusted_votes.most_common(1)[0]
            if top_c / sum(trusted_votes.values()) >= 0.70:
                target_dist = top_d
        elif all_votes:
            top_d, top_c = all_votes.most_common(1)[0]
            if top_c / sum(all_votes.values()) >= 0.75:
                target_dist = top_d

        if target_dist is None:
            continue

        for yid, mes, ds, _ in items:
            cur_mes = rule1_map.get(yid, mes)
            if cur_mes != target_dist and fits_bounds(target_dist, ds):
                if yid not in rule1_ids:
                    rule2_updates.append((target_dist, yid))
                    rule2_ids.add(yid)

    # 3. Kalan imkansız mesafe=50 AND stil='Karışık'
    rule2_map = {yid: nm for nm, yid in rule2_updates}
    rule3_updates: List[Tuple[int, int]] = []
    for yid, ds in cur.execute(
        "SELECT id, derece_saniye FROM yaris_sonuclari WHERE mesafe = 50 AND stil = 'Karışık'"
    ).fetchall():
        if yid in rule1_ids or yid in rule2_ids:
            continue
        if ds is None or ds <= 0:
            nm = 200
        elif ds < 115.0:
            nm = 100
        elif ds < 245.0:
            nm = 200
        else:
            nm = 400
        rule3_updates.append((nm, yid))

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  Kural 1 (ham_satir split toplami): {len(rule1_updates)}")
    print(f"  Kural 2 (yaris grubu mutabakati): {len(rule2_updates)}")
    print(f"  Kural 3 (kalan 50m Karisik): {len(rule3_updates)}")

    if args.dry_run:
        conn.close()
        return 0

    all_updates = rule1_updates + rule2_updates + rule3_updates
    cur.executemany("UPDATE yaris_sonuclari SET mesafe = ? WHERE id = ?", all_updates)

    # 4. Mesafe düzeltmesi sonrası oluşan (event_id, sporcu_id, mesafe, stil, ROUND(derece_saniye, 2)) mükerrerlerini temizle
    dup_groups = cur.execute(
        """
        SELECT event_id, sporcu_id, mesafe, stil, ROUND(derece_saniye, 2) as rds, COUNT(*) as c
        FROM yaris_sonuclari
        WHERE event_id IS NOT NULL AND sporcu_id IS NOT NULL AND derece_saniye IS NOT NULL
        GROUP BY event_id, sporcu_id, mesafe, stil, rds
        HAVING c > 1
        """
    ).fetchall()

    del_ids = []
    for ev_id, sp_id, mes, stil, rds, _ in dup_groups:
        rows = cur.execute(
            """
            SELECT id, puan, kaynak_turu
            FROM yaris_sonuclari
            WHERE event_id = ? AND sporcu_id = ? AND mesafe = ? AND stil = ? AND ROUND(derece_saniye, 2) = ?
            """,
            (ev_id, sp_id, mes, stil, rds),
        ).fetchall()
        rows.sort(
            key=lambda x: (
                0 if x[1] is not None else 1,
                0 if (x[2] or "") in TRUSTED_SOURCES else 1,
                x[0],
            )
        )
        for rid, _, _ in rows[1:]:
            del_ids.append(rid)

    for i in range(0, len(del_ids), 900):
        chunk = del_ids[i : i + 900]
        qm = ",".join("?" * len(chunk))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({qm})", chunk)

    cur.execute(
        "UPDATE sporcular SET toplam_yaris_sayisi = COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = sporcular.id), 0)"
    )

    conn.commit()
    ic = cur.execute("PRAGMA integrity_check").fetchall()
    rem_k50 = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE mesafe=50 AND stil='Karışık'").fetchone()[0]
    conn.close()
    print(f"  Temizlenen mukerrer satir: {len(del_ids)}")
    print(f"  Kalan 50m Karisik: {rem_k50} | integrity_check={ic}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
