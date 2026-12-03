# -*- coding: utf-8 -*-
"""
merge_similar_athletes.py
=========================
Aynı doğum yılı + aynı cinsiyet + ortak kulüp (veya tam token-sort eşleşmesi)
kriterleriyle OCR/yazım hatası nedeniyle bölünmüş benzer sporcu isimlerini bulur
ve güvenli şekilde birleştirir.

Kardeş/ikiz isimlerini (örn. Efe KAYA vs Ege KAYA) yanlışlıkla birleştirmemek için:
- İsim uzunluğu >= 8
- Tam ad rapidfuzz.ratio >= 89 (veya ortak kulüpte >= 86 + ilk/son kelime benzerliği >= 75)
- Tek kelimelik veya 'Maskeli sporcu' kayıtları hariç tutulur.
"""

import argparse
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Set, Tuple

from rapidfuzz import fuzz

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    sp_clubs: Dict[int, Set[int]] = defaultdict(set)
    for sid, kid in cur.execute("SELECT sporcu_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL").fetchall():
        sp_clubs[sid].add(kid)

    # (dogum_yili, cinsiyet) blokları
    blocks: Dict[Tuple[int, str], List[Tuple[int, str, str, int]]] = defaultdict(list)
    for sid, sname, dy, cins, bkid, cnt in cur.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi
        FROM sporcular
        WHERE dogum_yili IS NOT NULL
          AND cinsiyet IN ('ERKEK', 'KADIN')
          AND sporcu_adi NOT LIKE 'Maskeli%'
        """
    ).fetchall():
        if bkid:
            sp_clubs[sid].add(bkid)
        nn = normalize_tr(sname)
        if len(nn) < 8 or len(nn.split()) < 2:
            continue
        blocks[(dy, cins)].append((sid, sname, nn, cnt))

    merge_pairs: List[Tuple[Tuple[int, str, int], Tuple[int, str, int], float, str]] = []
    used_dups: Set[int] = set()

    for (dy, cins), items in blocks.items():
        if len(items) < 2:
            continue
        # Çok yarışlıdan az yarışlıya sırala
        items.sort(key=lambda x: (-x[3], x[0]))
        # Hızlı eşleştirme için ilk 2 harf veya son 3 harf ya da ortak kulüp üzerinden karşılaştır
        n = len(items)
        for i in range(n):
            sid_a, raw_a, nn_a, cnt_a = items[i]
            if sid_a in used_dups or cnt_a < 2:
                continue
            toks_a = nn_a.split()
            clubs_a = sp_clubs[sid_a]
            for j in range(i + 1, n):
                sid_b, raw_b, nn_b, cnt_b = items[j]
                if sid_b in used_dups or nn_a == nn_b:
                    continue
                if abs(len(nn_a) - len(nn_b)) > 5:
                    continue
                toks_b = nn_b.split()
                shared_club = bool(clubs_a & sp_clubs[sid_b])

                # 1. Tam ters sıra (Ad Soyad vs Soyad Ad) veya boşluksuz birebir eşleşme (Ada Su vs AdaSu / Ada Si MSEK)
                no_sp_a = nn_a.replace(" ", "")
                no_sp_b = nn_b.replace(" ", "")
                if no_sp_a == no_sp_b:
                    merge_pairs.append(((sid_a, raw_a, cnt_a), (sid_b, raw_b, cnt_b), 100.0, f"nospace dy={dy}"))
                    used_dups.add(sid_b)
                    continue
                if sorted(toks_a) == sorted(toks_b):
                    merge_pairs.append(((sid_a, raw_a, cnt_a), (sid_b, raw_b, cnt_b), 100.0, f"token_sort dy={dy}"))
                    used_dups.add(sid_b)
                    continue

                # 2. Gerçek OCR yazım hatası: az yarışlı (<=5 ve ana kaydın <=1/3'ü) + yüksek benzerlik
                if cnt_b > 5 or cnt_a < cnt_b * 3:
                    continue
                if not shared_club and (nn_a[:2] != nn_b[:2] or nn_a[-3:] != nn_b[-3:]):
                    continue
                score = fuzz.ratio(no_sp_a, no_sp_b)
                thresh = 90.0 if shared_club else 94.0
                if score < thresh:
                    continue

                # İkiz/kardeş koruması: ilk kelime farklıysa en az 4 harf ve ilk harfi aynı olmalı (lpek vs İpek hariç)
                w1_a, w1_b = toks_a[0], toks_b[0]
                if w1_a != w1_b:
                    if min(len(w1_a), len(w1_b)) <= 4 and not (w1_a[0] == "l" and w1_b[0] == "i" or w1_b[0] == "l" and w1_a[0] == "i"):
                        continue
                    if fuzz.ratio(w1_a, w1_b) < 75:
                        continue
                if fuzz.ratio(toks_a[-1], toks_b[-1]) < 80:
                    continue

                reason = f"{'shared_club' if shared_club else 'strict'} dy={dy}"
                merge_pairs.append(((sid_a, raw_a, cnt_a), (sid_b, raw_b, cnt_b), score, reason))
                used_dups.add(sid_b)

    print(f"[DRY-RUN={args.dry_run}] Bulunan benzer sporcu cifti: {len(merge_pairs)}")
    for k, d, sc, rsn in merge_pairs[:25]:
        print(f"  [{sc:.1f}% {rsn}] KEEP {k[0]}:{k[1]!r}({k[2]}) <- {d[0]}:{d[1]!r}({d[2]})")

    if args.dry_run or not merge_pairs:
        conn.close()
        return 0

    for k, d, _, _ in merge_pairs:
        kid, did = k[0], d[0]
        cur.execute("UPDATE yaris_sonuclari SET sporcu_id=? WHERE sporcu_id=?", (kid, did))
        cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id=?", (did,))
        cur.execute("DELETE FROM sporcular WHERE id=?", (did,))

    # Mükerrer yarış satırlarını temizle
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
            SELECT id, puan FROM yaris_sonuclari
            WHERE event_id=? AND sporcu_id=? AND mesafe=? AND stil=? AND ROUND(derece_saniye, 2)=?
            ORDER BY CASE WHEN puan IS NOT NULL THEN 0 ELSE 1 END, id
            """,
            (ev_id, sp_id, mes, stil, rds),
        ).fetchall()
        for rid, _ in rows[1:]:
            del_ids.append(rid)

    for i in range(0, len(del_ids), 900):
        chunk = del_ids[i : i + 900]
        qm = ",".join("?" * len(chunk))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({qm})", chunk)

    cur.execute(
        "UPDATE sporcular SET toplam_yaris_sayisi=COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id=sporcular.id), 0)"
    )
    conn.commit()
    conn.close()
    print(f"[OK] {len(merge_pairs)} benzer sporcu birlestirildi, {len(del_ids)} mukerrer satir temizlendi.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
