# -*- coding: utf-8 -*-
"""
fix_small_ocr_athletes.py
=========================
3'ten az yarışı (`0 < yaris < 3`) olan şüpheli/OCR hatalı sporcu kayıtlarını
güvenli kurallarla `>= 3` yarışlı ana sporcu kayıtlarına birleştirir.

Kurallar:
1. `Maskeli sporcu` ve `Takım` kayıtlarına dokunmaz.
2. Eşleştirme katmanları (tümü cinsiyet uyumlu ve aynı doğum yılı / NULL uyumlu):
   - EXACT_NORM_DY: Türkçe/boşluk normalize sonrası birebir ad + aynı doğum yılı.
   - NOSPACE_OR_SWAP_100: Aynı doğum yılı + ortak kulüp + boşluksuz veya kelime sıralı %100 eşleşme
     (ör. 'DERYA BÜYÜ K UNCU' -> 'DERYA BÜYÜKUNCU', 'DENİZ BAKİ ÜNAL' -> 'BAKİ DENİZ ÜNAL').
   - PREFIX_STRIP: 'disk.', '(.', '(-' gibi OCR/diskalifiye ön-ekleri temizlendikten sonra
     birebir ad veya (ortak kulüp + aynı doğum yılı + tekil soyad) eşleşmesi.
   - OCR_TYPO_92: Aynı doğum yılı + ortak kulüp + >= 92.0% boşluksuz/sıralı benzerlik.
3. Birleştirme sırasında `yaris_sonuclari`, `sporcu_kulup_tarihce`, mükerrer yarış temizliği
   ve sporcu sayaçları atomik olarak güncellenir.

Kullanım:
    python scripts/fix_small_ocr_athletes.py --dry-run --db /home/ubuntu/app/database/yuzme_veritabani.db
    python scripts/fix_small_ocr_athletes.py --apply --db /home/ubuntu/app/database/yuzme_veritabani.db
"""

import argparse
import os
import re
import sqlite3
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Set, Tuple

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


def strip_ocr_prefix(s: str) -> str:
    t = (s or "").strip()
    t = re.sub(r"^(?:disk\.?\s*|\(\s*[\.\-,]*\s*|[\.\-\*]+\s*)", "", t, flags=re.IGNORECASE)
    return t.strip()


def gender_compatible(g1: str, g2: str) -> bool:
    a = (g1 or "").strip().upper()
    b = (g2 or "").strip().upper()
    if not a or not b:
        return True
    return a == b


def find_small_athlete_merges(cur: sqlite3.Cursor) -> List[Dict]:
    rows = cur.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, COALESCE(s.cinsiyet, ''), s.birincil_kulup_id,
               COUNT(ys.id) AS ys_cnt
        FROM sporcular s
        LEFT JOIN yaris_sonuclari ys ON ys.sporcu_id = s.id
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

    real_rows = [
        r for r in rows
        if r[1] and not r[1].startswith("Maskeli sporcu") and r[3].lower() not in ("takım", "takim")
    ]
    small = [r for r in real_rows if 0 < r[5] < 3]
    big = [r for r in real_rows if r[5] >= 3]

    big_by_ndy: Dict[Tuple[str, Optional[int]], List[Tuple]] = defaultdict(list)
    big_by_dy_club: Dict[Tuple[int, int], List[Tuple[Tuple, str, str]]] = defaultdict(list)

    for br in big:
        bsid, bname, bdy, bcins, bkid, bcnt = br
        bnc = norm_clean(bname)
        bns = bnc.replace(" ", "")
        big_by_ndy[(bnc, bdy)].append(br)
        if bdy:
            for cl in ath_clubs[bsid]:
                big_by_dy_club[(bdy, cl)].append((br, bnc, bns))

    merges = []
    for r in small:
        sid, name, dy, cins, kid, cnt = r
        nc = norm_clean(name)
        if not nc or len(nc) < 3:
            continue
        ns = nc.replace(" ", "")

        # 1. EXACT_NORM_DY
        if (nc, dy) in big_by_ndy:
            cands = [br for br in big_by_ndy[(nc, dy)] if gender_compatible(cins, br[3])]
            if len(cands) == 1 or (len(cands) > 1 and ath_clubs[sid]):
                # Ortak kulüp varsa onu seç, yoksa tekilse birleştir
                shared_cands = [br for br in cands if (ath_clubs[sid] & ath_clubs[br[0]])]
                target = shared_cands[0] if len(shared_cands) == 1 else (cands[0] if len(cands) == 1 else None)
                if target:
                    merges.append({"src": r, "dst": target, "tier": "EXACT_NORM_DY", "score": 100.0})
                    continue

        # 2. PREFIX_STRIP ('disk.', '(.' vb. ön-ek temizliği)
        stripped = strip_ocr_prefix(name)
        if stripped != name.strip() and len(stripped) >= 4:
            s_nc = norm_clean(stripped)
            if (s_nc, dy) in big_by_ndy:
                cands = [br for br in big_by_ndy[(s_nc, dy)] if gender_compatible(cins, br[3])]
                shared_cands = [br for br in cands if (ath_clubs[sid] & ath_clubs[br[0]])]
                target = shared_cands[0] if len(shared_cands) == 1 else (cands[0] if len(cands) == 1 else None)
                if target:
                    merges.append({"src": r, "dst": target, "tier": "PREFIX_STRIP", "score": 100.0})
                    continue
            # Tekil soyad eşleşmesi (örn. '(.AKTAN' -> tekil '* AKTAN' aynı kulüp + doğum yılı)
            if dy and ath_clubs[sid] and " " not in s_nc and len(s_nc) >= 4:
                surname_cands = []
                seen_b = set()
                for cl in ath_clubs[sid]:
                    for br, bnc, _ in big_by_dy_club.get((dy, cl), []):
                        if br[0] in seen_b or not gender_compatible(cins, br[3]):
                            continue
                        seen_b.add(br[0])
                        b_parts = bnc.split()
                        if len(b_parts) >= 2 and b_parts[-1] == s_nc:
                            surname_cands.append(br)
                if len(surname_cands) == 1:
                    merges.append({"src": r, "dst": surname_cands[0], "tier": "PREFIX_STRIP", "score": 98.0})
                    continue

        # 3 & 4. Aynı doğum yılı + ortak kulüp üzerinde 100% boşluk/sıra veya >= 92% yazım hatası
        if not dy or not ath_clubs[sid]:
            continue

        seen_b = set()
        scored_cands = []
        for cl in ath_clubs[sid]:
            for br, bnc, bns in big_by_dy_club.get((dy, cl), []):
                if br[0] in seen_b or not gender_compatible(cins, br[3]):
                    continue
                seen_b.add(br[0])
                ts = SequenceMatcher(None, " ".join(sorted(nc.split())), " ".join(sorted(bnc.split()))).ratio() * 100.0
                ns_r = SequenceMatcher(None, ns, bns).ratio() * 100.0
                sc = max(ts, ns_r)
                if sc >= 92.0:
                    scored_cands.append((sc, br))

        if len(scored_cands) == 1 or (len(scored_cands) > 1 and scored_cands[0][0] >= 99.9):
            scored_cands.sort(key=lambda x: (-x[0], -x[1][5]))
            best_sc, target = scored_cands[0]
            tier = "NOSPACE_OR_SWAP_100" if best_sc >= 99.9 else "OCR_TYPO_92"
            merges.append({"src": r, "dst": target, "tier": tier, "score": round(best_sc, 1)})

    return merges


def apply_merges(conn: sqlite3.Connection, merges: List[Dict]) -> Tuple[int, int]:
    cur = conn.cursor()
    moved_races = 0
    touched_dsts = set()

    cur.execute("BEGIN TRANSACTION;")
    try:
        for m in merges:
            src_id = m["src"][0]
            dst_id = m["dst"][0]

            # Kulüp tarihçelerini taşı / birleştir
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

        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return len(merges), moved_races


def main() -> int:
    parser = argparse.ArgumentParser(description="3'ten az yarışlı OCR/parsing hatalı sporcuları birleştirir.")
    parser.add_argument("--db", default=resolve_default_db_path(), help="SQLite DB yolu")
    parser.add_argument("--apply", action="store_true", help="Değişiklikleri uygular")
    parser.add_argument("--dry-run", action="store_true", help="Önizleme gösterir (varsayılan)")
    args = parser.parse_args()

    do_apply = bool(args.apply and not args.dry_run)
    conn = sqlite3.connect(args.db)
    cur = conn.cursor()

    merges = find_small_athlete_merges(cur)
    by_tier = defaultdict(int)
    for m in merges:
        by_tier[m["tier"]] += 1
        s, d = m["src"], m["dst"]
        print(
            f"  [{m['tier']} sc={m['score']}] {s[0]} {s[1]!r} ({s[2]}, ys={s[5]}) "
            f"===> {d[0]} {d[1]!r} ({d[2]}, ys={d[5]})"
        )

    if do_apply and merges:
        deleted_sp, moved_ys = apply_merges(conn, merges)
    else:
        deleted_sp, moved_ys = len(merges), sum(m["src"][5] for m in merges)

    conn.close()
    mode = "UYGULANDI" if do_apply else "DRY-RUN"
    print(f"\n[+] İŞLEM {mode} ({args.db}):")
    print(f"    - Birleştirilen sporcu : {deleted_sp} ({dict(by_tier)})")
    print(f"    - Etkilenen yarış      : {moved_ys}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
