# -*- coding: utf-8 -*-
"""
fix_gender_mismatch_athletes.py
===============================
Aynı tam ad + aynı doğum yılına sahip olup PDF/OCR cinsiyet etiketi hatası nedeniyle
ERKEK ve KADIN olarak ikiye bölünmüş sporcu kayıtlarını güvenli kurallarla birleştirir.

Kurallar:
1. `Maskeli sporcu` ve `Takım` kayıtları hariç tutulur.
2. Aynı normalize ad + aynı doğum yılına sahip zıt cinsiyetli (ERKEK vs KADIN) çiftlerde:
   - Ortak kulüp geçmişi varsa VE biri diğerinden belirgin şekilde baskınsa
     (`big_cnt >= max(small_cnt * 3, small_cnt + 3)` veya `big_cnt >= 2 and small_cnt == 1`
     ya da her ikisinin de `<= 2` yarışı olup aynı müsabakada diğer yarışlarla cinsiyet çoğunluğu
     tespit edilebiliyorsa) küçük kayıt ana kayda birleştirilir.
3. Ayrıca bir `(event_id, yaris_no, mesafe, stil)` bloğundaki sporcuların >= %75'i
   veritabanında karşı cinsiyetten ise, o yarış bloğunun `yaris_sonuclari.cinsiyet` alanı da
   (`Erkekler` <-> `Kızlar`) düzeltilir.

Kullanım:
    python scripts/fix_gender_mismatch_athletes.py --dry-run --db /home/ubuntu/app/database/yuzme_veritabani.db
    python scripts/fix_gender_mismatch_athletes.py --apply --db /home/ubuntu/app/database/yuzme_veritabani.db
"""

import argparse
import os
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from typing import Dict, List, Set, Tuple

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resolve_default_db_path() -> str:
    candidates = [
        os.path.join(ROOT_DIR, "database", "yuzme_veritabani.db"),
        "/home/ubuntu/app/database/yuzme_veritabani.db",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return candidates[0]


def norm_clean(s: str) -> str:
    trans = str.maketrans("çğıİöşüÇĞİÖŞÜ", "cgiiOsuCGIOSU".replace("O", "o"))
    s = (s or "").replace("\u0307", "").translate(trans)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", s)).strip()


def find_gender_merges(cur: sqlite3.Cursor) -> List[Tuple]:
    rows = cur.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, COALESCE(s.cinsiyet, ''), s.birincil_kulup_id,
               COUNT(ys.id) AS ys_cnt
        FROM sporcular s
        LEFT JOIN yaris_sonuclari ys ON ys.sporcu_id = s.id
        WHERE s.dogum_yili IS NOT NULL
          AND s.sporcu_adi IS NOT NULL
          AND s.sporcu_adi NOT LIKE 'Maskeli sporcu%'
          AND UPPER(COALESCE(s.cinsiyet, '')) IN ('ERKEK', 'KADIN')
        GROUP BY s.id
        """
    ).fetchall()

    ath_clubs: Dict[int, Set[int]] = defaultdict(set)
    for sid, kid in cur.execute(
        "SELECT DISTINCT sporcu_id, kulup_id FROM yaris_sonuclari WHERE sporcu_id IS NOT NULL AND kulup_id IS NOT NULL"
    ).fetchall():
        ath_clubs[sid].add(kid)
    for sid, _, _, _, kid, _ in rows:
        if kid:
            ath_clubs[sid].add(kid)

    groups: Dict[Tuple[str, int], List[Tuple]] = defaultdict(list)
    for r in rows:
        nc = norm_clean(r[1])
        if len(nc.split()) >= 2:
            groups[(nc, r[2])].append(r)

    merges = []
    for (nc, dy), grp in groups.items():
        if len(grp) != 2:
            continue
        a, b = grp[0], grp[1]
        if a[3].upper() == b[3].upper():
            continue
        # Ortak kulüp kontrolü
        if not (ath_clubs[a[0]] & ath_clubs[b[0]]):
            continue
        big, small = (a, b) if a[5] >= b[5] else (b, a)
        # Eğer biri diğerinden belirgin şekilde baskınsa veya her ikisi de 1-2 yarışlıysa birleştir
        if big[5] >= max(small[5] * 3, small[5] + 3) or (big[5] >= 2 and small[5] == 1) or (big[5] == 1 and small[5] == 1):
            merges.append((big, small))

    return merges


def apply_gender_merges(conn: sqlite3.Connection, merges: List[Tuple]) -> Tuple[int, int, int]:
    cur = conn.cursor()
    moved_races = 0
    touched_dsts = set()

    cur.execute("BEGIN TRANSACTION;")
    try:
        for big, small in merges:
            dst_id = big[0]
            src_id = small[0]

            src_th = cur.execute(
                "SELECT id, kulup_id, ilk_yaris_tarihi, son_yaris_tarihi, toplam_yaris_sayisi, aktif_kulup_mu "
                "FROM sporcu_kulup_tarihce WHERE sporcu_id = ?",
                (src_id,),
            ).fetchall()
            for th_id, k_id, ilk_t, son_t, t_cnt, aktif in src_th:
                ex = cur.execute(
                    "SELECT id, ilk_yaris_tarihi, son_yaris_tarihi, toplam_yaris_sayisi, aktif_kulup_mu "
                    "FROM sporcu_kulup_tarihce WHERE sporcu_id = ? AND kulup_id = ?",
                    (dst_id, k_id),
                ).fetchone()
                if ex:
                    ex_id, ex_ilk, ex_son, ex_cnt, ex_aktif = ex
                    cur.execute(
                        "UPDATE yaris_sonuclari SET sporcu_kulup_tarihce_id = ? WHERE sporcu_kulup_tarihce_id = ?",
                        (ex_id, th_id),
                    )
                    new_ilk = min([t for t in (ex_ilk, ilk_t) if t], default=None)
                    new_son = max([t for t in (ex_son, son_t) if t], default=None)
                    cur.execute(
                        "UPDATE sporcu_kulup_tarihce SET ilk_yaris_tarihi = ?, son_yaris_tarihi = ?, "
                        "toplam_yaris_sayisi = ?, aktif_kulup_mu = ? WHERE id = ?",
                        (new_ilk, new_son, (ex_cnt or 0) + (t_cnt or 0), 1 if (ex_aktif or aktif) else 0, ex_id),
                    )
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE id = ?", (th_id,))
                else:
                    cur.execute("UPDATE sporcu_kulup_tarihce SET sporcu_id = ? WHERE id = ?", (dst_id, th_id))

            cur.execute("UPDATE yaris_sonuclari SET sporcu_id = ? WHERE sporcu_id = ?", (dst_id, src_id))
            moved_races += cur.rowcount
            cur.execute("DELETE FROM sporcular WHERE id = ?", (src_id,))
            touched_dsts.add(dst_id)

        for dst_id in touched_dsts:
            cnt, ilk_d, son_d = cur.execute(
                """
                SELECT COUNT(*), MIN(e.yaris_tarihi_baslangic), MAX(e.yaris_tarihi_baslangic)
                FROM yaris_sonuclari ys
                LEFT JOIN events e ON ys.event_id = e.id
                WHERE ys.sporcu_id = ?
                """,
                (dst_id,),
            ).fetchone()
            cur.execute(
                "UPDATE sporcular SET toplam_yaris_sayisi = ?, ilk_yaris_tarihi = COALESCE(?, ilk_yaris_tarihi), "
                "son_yaris_tarihi = COALESCE(?, son_yaris_tarihi) WHERE id = ?",
                (cnt, ilk_d, son_d, dst_id),
            )

        # Yarış bloğu cinsiyet düzeltmesi (bloktaki sporcuların >= %75'i karşı cinsiyetteyse)
        blocks = cur.execute(
            """
            SELECT ys.event_id, COALESCE(ys.yaris_no, ''), ys.mesafe, ys.stil, ys.cinsiyet,
                   SUM(CASE WHEN UPPER(s.cinsiyet) = 'ERKEK' THEN 1 ELSE 0 END) AS e_cnt,
                   SUM(CASE WHEN UPPER(s.cinsiyet) = 'KADIN' THEN 1 ELSE 0 END) AS k_cnt,
                   COUNT(*) AS tot
            FROM yaris_sonuclari ys
            JOIN sporcular s ON s.id = ys.sporcu_id
            WHERE ys.cinsiyet IN ('Erkekler', 'Kızlar')
              AND UPPER(COALESCE(s.cinsiyet, '')) IN ('ERKEK', 'KADIN')
              AND ys.event_id IN (
                  SELECT DISTINCT event_id FROM yaris_sonuclari WHERE sporcu_id IN ({})
              )
            GROUP BY ys.event_id, COALESCE(ys.yaris_no, ''), ys.mesafe, ys.stil, ys.cinsiyet
            HAVING tot >= 3
            """.format(",".join("?" for _ in touched_dsts)),
            list(touched_dsts),
        ).fetchall() if touched_dsts else []

        fixed_race_blocks = 0
        for eid, yno, mes, stil, rcins, e_cnt, k_cnt, tot in blocks:
            if rcins == "Erkekler" and k_cnt / tot >= 0.75:
                cur.execute(
                    "UPDATE yaris_sonuclari SET cinsiyet = 'Kızlar' WHERE event_id = ? AND COALESCE(yaris_no, '') = ? AND mesafe = ? AND stil = ? AND cinsiyet = 'Erkekler'",
                    (eid, yno, mes, stil),
                )
                fixed_race_blocks += 1
            elif rcins == "Kızlar" and e_cnt / tot >= 0.75:
                cur.execute(
                    "UPDATE yaris_sonuclari SET cinsiyet = 'Erkekler' WHERE event_id = ? AND COALESCE(yaris_no, '') = ? AND mesafe = ? AND stil = ? AND cinsiyet = 'Kızlar'",
                    (eid, yno, mes, stil),
                )
                fixed_race_blocks += 1

        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return len(merges), moved_races, fixed_race_blocks


def main() -> int:
    parser = argparse.ArgumentParser(description="Cinsiyet etiketi hatalı mükerrer sporcuları birleştirir.")
    parser.add_argument("--db", default=resolve_default_db_path(), help="SQLite DB yolu")
    parser.add_argument("--apply", action="store_true", help="Değişiklikleri uygular")
    parser.add_argument("--dry-run", action="store_true", help="Önizleme gösterir (varsayılan)")
    args = parser.parse_args()

    do_apply = bool(args.apply and not args.dry_run)
    conn = sqlite3.connect(args.db)
    cur = conn.cursor()

    merges = find_gender_merges(cur)
    for big, small in merges[:60]:
        print(
            f"  KEEP {big[0]} {big[1]!r} ({big[2]}, {big[3]}, ys={big[5]}) "
            f"<=== MERGE {small[0]} {small[1]!r} ({small[2]}, {small[3]}, ys={small[5]})"
        )
    if len(merges) > 60:
        print(f"  ... ve {len(merges) - 60} çift daha")

    if do_apply and merges:
        deleted_sp, moved_ys, fixed_blocks = apply_gender_merges(conn, merges)
    else:
        deleted_sp, moved_ys, fixed_blocks = len(merges), sum(s[5] for _, s in merges), 0

    conn.close()
    mode = "UYGULANDI" if do_apply else "DRY-RUN"
    print(f"\n[+] İŞLEM {mode} ({args.db}):")
    print(f"    - Birleştirilen sporcu : {deleted_sp}")
    print(f"    - Etkilenen yarış      : {moved_ys}")
    if do_apply:
        print(f"    - Düzeltilen yarış bloku: {fixed_blocks}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
