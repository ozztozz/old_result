# -*- coding: utf-8 -*-
"""
fix_glued_club_in_athletes.py
=============================
`sporcular.sporcu_adi` sonuna yapışmış kulüp/okul adlarını
(ör. 'Mert Enes POLAT V.A.M.O.S', 'Kristina KOCER Vamos Spor Kulubu',
'Demir YILMAZ Kulvar Spor Kulubu') ayırır:
  1. `yaris_sonuclari.kulup_id` boş veya FERDİ ise tespit edilen kulübe günceller.
  2. Temizlenen sporcu adı veritabanında uyumlu cinsiyet + ortak kulüp ile zaten varsa
     mevcut sporcuya birleştirir; yoksa `sporcu_adi` ve `birincil_kulup_id` alanlarını düzeltir.

Kullanım:
    python scripts/fix_glued_club_in_athletes.py --dry-run --db /home/ubuntu/app/database/yuzme_veritabani.db
    python scripts/fix_glued_club_in_athletes.py --apply --db /home/ubuntu/app/database/yuzme_veritabani.db
"""

import argparse
import os
import re
import sqlite3
import unicodedata
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_CLUB_SUFFIX_WORDS = {
    "kulubu", "kulub", "kulubi", "spor", "yuzme", "ilkokulu", "ortaokulu",
    "lisesi", "koleji", "okullari", "belediyespor", "belediye", "akademi",
    "akademisi", "dernegi", "ihtisas", "vamos",
}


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


def find_glued_club_plans(cur: sqlite3.Cursor) -> List[Dict]:
    # Kanonik kulüp sözlüğü (en az 5 karakterli, tekil kelimeli genel isimler hariç)
    clubs = cur.execute(
        "SELECT id, kulup_adi, COALESCE(toplam_yaris_sayisi, 0) FROM kulupler"
    ).fetchall()

    club_by_norm: Dict[str, Tuple[int, str, int]] = {}
    for kid, kname, kcnt in clubs:
        nk = norm_clean(kname)
        if len(nk) < 5 or nk in ("ferdi", "bireysel"):
            continue
        nk_words = set(nk.split())
        if not (nk_words & _CLUB_SUFFIX_WORDS):
            continue
        if nk not in club_by_norm or kcnt > club_by_norm[nk][2]:
            club_by_norm[nk] = (kid, kname, kcnt)

    # Bilinen kısa kulüp etiketleri
    vamos_row = cur.execute(
        "SELECT id, kulup_adi FROM kulupler WHERE kulup_adi = 'Vamos Spor Kulübü' LIMIT 1"
    ).fetchone()
    if vamos_row:
        club_by_norm["v a m o s"] = (vamos_row[0], vamos_row[1], 999)
        club_by_norm["vamos"] = (vamos_row[0], vamos_row[1], 999)

    # Uzunlukça azalan sırada kelime sayısına göre kulüp anahtarları (O(1) sözlük araması için)
    max_club_words = max((len(k.split()) for k in club_by_norm), default=1)

    # Mevcut temiz sporcuları indeksle
    all_sp = cur.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, COALESCE(s.cinsiyet, ''), s.birincil_kulup_id,
               COUNT(ys.id) AS ys_cnt
        FROM sporcular s
        LEFT JOIN yaris_sonuclari ys ON ys.sporcu_id = s.id
        WHERE s.sporcu_adi IS NOT NULL
          AND s.sporcu_adi NOT LIKE 'Maskeli sporcu%'
          AND COALESCE(s.cinsiyet, '') != 'Takım'
        GROUP BY s.id
        """
    ).fetchall()

    sp_by_norm: Dict[str, List[Tuple]] = defaultdict(list)
    for sp in all_sp:
        sp_by_norm[norm_clean(sp[1])].append(sp)

    plans = []
    for sp in all_sp:
        sid, sname, dy, cins, kid, cnt = sp
        ns = norm_clean(sname)
        if not ns or ns in club_by_norm:
            continue

        words = ns.split()
        if len(words) < 3:
            continue

        matched_club = None
        clean_prefix_norm = None
        # En uzun kulüp son-ekinden en kısasına doğru O(1) sözlük kontrolü
        max_k = min(max_club_words, len(words) - 2)
        for k in range(max_k, 0, -1):
            suffix = " ".join(words[-k:])
            if suffix in club_by_norm:
                p_words = words[:-k]
                if (
                    len(p_words) >= 2
                    and p_words[0] not in ("ozel", "ted", "fmv", "itu", "sev")
                    and not any(w in _CLUB_SUFFIX_WORDS for w in p_words)
                ):
                    matched_club = club_by_norm[suffix]
                    clean_prefix_norm = " ".join(p_words)
                    break

        if not matched_club:
            continue

        # Orijinal casing'i koruyarak ön-eki çıkar
        orig_words = sname.strip().split()
        prefix_word_count = len(clean_prefix_norm.split())
        clean_display_name = " ".join(orig_words[:prefix_word_count])

        # Mevcut temiz sporcu var mı?
        target_sp = None
        cands = [
            c for c in sp_by_norm.get(clean_prefix_norm, [])
            if c[0] != sid and (not cins or not c[3] or cins.upper() == c[3].upper())
        ]
        if len(cands) == 1:
            target_sp = cands[0]
        elif len(cands) > 1:
            # Aynı kulüp veya doğum yılı varsa seç
            club_cands = [c for c in cands if c[4] == matched_club[0]]
            if len(club_cands) == 1:
                target_sp = club_cands[0]

        plans.append({
            "src": sp,
            "clean_name": clean_display_name,
            "club_id": matched_club[0],
            "club_name": matched_club[1],
            "target_sp": target_sp,
        })

    return plans


def apply_plans(conn: sqlite3.Connection, plans: List[Dict]) -> Tuple[int, int]:
    cur = conn.cursor()
    ferdi_ids = {r[0] for r in cur.execute("SELECT id FROM kulupler WHERE UPPER(kulup_adi) IN ('FERDİ', 'FERDI')").fetchall()}
    merged_cnt = 0
    renamed_cnt = 0

    cur.execute("BEGIN TRANSACTION;")
    try:
        for p in plans:
            src_id = p["src"][0]
            club_id = p["club_id"]
            target = p["target_sp"]

            # Önce sonuç satırlarındaki boş/Ferdi kulübü düzelt
            if ferdi_ids:
                ph = ",".join("?" for _ in ferdi_ids)
                cur.execute(
                    f"UPDATE yaris_sonuclari SET kulup_id = ? WHERE sporcu_id = ? AND (kulup_id IS NULL OR kulup_id IN ({ph}))",
                    [club_id, src_id, *ferdi_ids],
                )
            else:
                cur.execute(
                    "UPDATE yaris_sonuclari SET kulup_id = ? WHERE sporcu_id = ? AND kulup_id IS NULL",
                    (club_id, src_id),
                )

            if target:
                dst_id = target[0]
                cur.execute("UPDATE yaris_sonuclari SET sporcu_id = ? WHERE sporcu_id = ?", (dst_id, src_id))
                cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (src_id,))
                cur.execute("DELETE FROM sporcular WHERE id = ?", (src_id,))
                new_cnt = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ?", (dst_id,)).fetchone()[0]
                cur.execute("UPDATE sporcular SET toplam_yaris_sayisi = ? WHERE id = ?", (new_cnt, dst_id))
                merged_cnt += 1
            else:
                cur.execute(
                    "UPDATE sporcular SET sporcu_adi = ?, birincil_kulup_id = COALESCE(NULLIF(birincil_kulup_id, ?), ?) WHERE id = ?",
                    (p["clean_name"], next(iter(ferdi_ids), -1), club_id, src_id),
                )
                if ferdi_ids:
                    ph = ",".join("?" for _ in ferdi_ids)
                    cur.execute(f"UPDATE sporcular SET birincil_kulup_id = ? WHERE id = ? AND birincil_kulup_id IN ({ph})", [club_id, src_id, *ferdi_ids])
                renamed_cnt += 1

        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return merged_cnt, renamed_cnt


def main() -> int:
    parser = argparse.ArgumentParser(description="Sporcu adına yapışmış kulüp adlarını ayırır.")
    parser.add_argument("--db", default=resolve_default_db_path(), help="SQLite DB yolu")
    parser.add_argument("--apply", action="store_true", help="Değişiklikleri uygular")
    parser.add_argument("--dry-run", action="store_true", help="Önizleme gösterir (varsayılan)")
    args = parser.parse_args()

    do_apply = bool(args.apply and not args.dry_run)
    conn = sqlite3.connect(args.db)
    cur = conn.cursor()

    plans = find_glued_club_plans(cur)
    for p in plans[:50]:
        s = p["src"]
        act = f"MERGE -> {p['target_sp'][0]} {p['target_sp'][1]!r}" if p["target_sp"] else f"RENAME -> {p['clean_name']!r}"
        print(f"  {s[0]} {s[1]!r} (ys={s[5]})  |  Kulüp: {p['club_name']!r}  |  {act}")
    if len(plans) > 50:
        print(f"  ... ve {len(plans) - 50} kayıt daha")

    if do_apply and plans:
        m_cnt, r_cnt = apply_plans(conn, plans)
    else:
        m_cnt = sum(1 for p in plans if p["target_sp"])
        r_cnt = len(plans) - m_cnt

    conn.close()
    mode = "UYGULANDI" if do_apply else "DRY-RUN"
    print(f"\n[+] İŞLEM {mode} ({args.db}):")
    print(f"    - Mevcut sporcuya birleştirilen : {m_cnt}")
    print(f"    - Adı & kulübü düzeltilen       : {r_cnt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
