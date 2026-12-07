# -*- coding: utf-8 -*-
"""
clean_age_birthyear_conflicts.py
================================
Aynı isimli sporcuların PDF/OCR kaynaklı yaş-doğum yılı karışıklığı nedeniyle
farklı doğum yıllarıyla bölünmüş çift `Sporcu` kayıtlarını güvenli kurallarla
birleştirir ve `yaris_sonuclari.sporcu_yas` / `hesaplanan_yas` çelişkilerini düzeltir.

Güvenlik kuralları (yanlış birleştirmeyi önlemek için):
1. Maskeli sporcular ('Maskeli sporcu ...') ve 'Takım' kayıtları hariç tutulur.
2. Cinsiyeti çelişenler (ERKEK vs KADIN) birleştirilmez.
3. Aynı kulüp geçmişini (birincil_kulup_id veya yaris_sonuclari.kulup_id) paylaşmayanlar birleştirilmez.
4. Aday kaydın (dup) kendi `yas_grubu` verisi kendi `dogum_yili` ile uyumlu ama ana kaydınkiyle
   çelişiyorsa (gerçekten farklı iki sporcuysa) birleştirilmez.
5. Aynı `(event_id, mesafe, stil)` yarışında hem ana kayıt hem aday kayıt ayrı ayrı yer alıyorsa birleştirilmez.
6. Birleştirme için en az bir güçlü kanıt gerekir:
   - RULE_AGE_AS_BY: Aday kaydın 2 haneli doğum yılı, o yarış tarihindeki ana sporcu yaşına eşittir (±1).
   - RULE_YAS_GRUBU: Aday kaydın `yas_grubu` bilgisi kendi doğum yılıyla çelişip ana kaydınkiyle uyuşur.
   - RULE_OCR_TYPO: Aday kayıt <=3 yarışlı, ana kayıt >=10 yarışlı ve doğum yılı tek hane OCR hatasıdır.

Varsayılan olarak dry-run çalışır; veritabanına yazmak için `--apply` verin.
"""

import argparse
import os
import re
import sqlite3
import sys
import unicodedata
from collections import defaultdict
from typing import Dict, List, Optional, Set, Tuple


def normalize_tr_name(s: Optional[str]) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFC", s).replace("\u0307", "")
    tr_map = str.maketrans({
        "İ": "i", "I": "i", "ı": "i",
        "Ş": "s", "ş": "s",
        "Ğ": "g", "ğ": "g",
        "Ü": "u", "ü": "u",
        "Ö": "o", "ö": "o",
        "Ç": "c", "ç": "c",
    })
    return " ".join(s.translate(tr_map).lower().split())


def norm_gender(g: Optional[str]) -> str:
    if not g:
        return ""
    u = g.strip().upper()
    if u in ("ERKEK", "E", "MEN", "BOY"):
        return "ERKEK"
    if u in ("KADIN", "KADİN", "K", "BAYAN", "WOMEN", "GIRL"):
        return "KADIN"
    return u


def parse_yas_grubu_bounds(yg: Optional[str]) -> Optional[Tuple[int, int]]:
    if not yg:
        return None
    yg_l = yg.lower().strip()
    if any(w in yg_l for w in ("açık", "acik", "genel", "büyükler", "master")):
        return None
    m = re.match(r"^(\d{1,2})\s*[-–]\s*(\d{1,2})\s*yaş", yg_l)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    m = re.match(r"^(\d{1,2})\s*yaş\s*ve\s*büyük", yg_l)
    if m:
        return (int(m.group(1)), 99)
    m = re.match(r"^(\d{1,2})\s*yaş", yg_l)
    if m:
        v = int(m.group(1))
        return (v, v)
    return None


def is_single_digit_diff(y1: int, y2: int) -> bool:
    if abs(y1 - y2) > 5:
        return False
    s1, s2 = str(y1), str(y2)
    if len(s1) != len(s2):
        return False
    return sum(1 for a, b in zip(s1, s2) if a != b) == 1


def run_cleanup(db_path: str, apply: bool = False, fix_sporcu_yas: bool = True) -> None:
    if not os.path.exists(db_path):
        print(f"[HATA] DB bulunamadı: {db_path}")
        sys.exit(1)

    conn = sqlite3.connect(db_path, timeout=60)
    conn.execute("PRAGMA busy_timeout=60000;")
    cur = conn.cursor()

    # Müsabaka yılları
    event_years: Dict[int, int] = {}
    for eid, dt in cur.execute("SELECT id, yaris_tarihi_baslangic FROM events").fetchall():
        if dt and len(dt) >= 4 and dt[:4].isdigit():
            event_years[eid] = int(dt[:4])

    # Tüm sporcular
    athletes = cur.execute("""
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet, s.birincil_kulup_id,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = s.id) as real_cnt
        FROM sporcular s
        WHERE s.sporcu_adi IS NOT NULL
          AND s.sporcu_adi NOT LIKE 'Maskeli sporcu%'
          AND COALESCE(s.cinsiyet, '') != 'Takım'
          AND s.dogum_yili IS NOT NULL
    """).fetchall()

    by_name: Dict[str, List[Tuple]] = defaultdict(list)
    for row in athletes:
        key = normalize_tr_name(row[1])
        if key:
            by_name[key].append(row)

    # Kulüp ve yarış önbelleği (sadece >1 adayı olan gruplar için)
    candidate_ids: Set[int] = set()
    for grp in by_name.values():
        if len({r[2] for r in grp}) > 1:
            for r in grp:
                candidate_ids.add(r[0])

    ath_clubs: Dict[int, Set[int]] = defaultdict(set)
    ath_race_times: Dict[int, Dict[Tuple, Set[str]]] = defaultdict(lambda: defaultdict(set))
    ath_results: Dict[int, List[Tuple]] = defaultdict(list)

    if candidate_ids:
        for r in athletes:
            if r[0] in candidate_ids and r[4]:
                ath_clubs[r[0]].add(r[4])
        # Toplu çek
        for sid, eid, cid, yg, syas, mes, stil, der in cur.execute("""
            SELECT sporcu_id, event_id, kulup_id, yas_grubu, sporcu_yas, mesafe, stil, derece
            FROM yaris_sonuclari
        """).fetchall():
            if sid in candidate_ids:
                if cid:
                    ath_clubs[sid].add(cid)
                if eid and mes and stil:
                    ath_race_times[sid][(eid, mes, stil)].add((der or "").strip())
                ath_results[sid].append((eid, cid, yg, syas))

    merge_plans: List[Tuple[Tuple, Tuple, str]] = []
    already_merged: Set[int] = set()

    for key, grp in by_name.items():
        if len({r[2] for r in grp}) <= 1:
            continue
        grp_sorted = sorted(grp, key=lambda x: (-x[5], 0 if x[4] else 1, x[0]))

        for i, keeper in enumerate(grp_sorted):
            k_id, k_name, k_dy, k_cin, k_club, k_cnt = keeper
            if k_id in already_merged or k_cnt == 0:
                continue
            k_g = norm_gender(k_cin)

            for dup in grp_sorted[i + 1:]:
                d_id, d_name, d_dy, d_cin, d_club, d_cnt = dup
                if d_id in already_merged or d_dy == k_dy:
                    continue
                d_g = norm_gender(d_cin)
                if k_g and d_g and k_g != d_g:
                    continue
                if not (ath_clubs[k_id] & ath_clubs[d_id]):
                    continue
                # Aynı müsabaka + mesafe + stilde yarışmışlarsa ve hiç ortak dereceleri yoksa farklı iki sporcudur
                common_races = set(ath_race_times[k_id].keys()) & set(ath_race_times[d_id].keys())
                if common_races:
                    has_exact_time_match = any(
                        ath_race_times[k_id][rk] & ath_race_times[d_id][rk]
                        for rk in common_races
                    )
                    if not has_exact_time_match:
                        continue

                d_res = ath_results[d_id]
                # Aday kaydın kendi yas_grubu kendi doğum yılını doğruluyorsa (ve keeper'ı reddediyorsa) ATLA
                confirmed_different = False
                rule_age_as_by = False
                rule_age_as_by_exact = False
                rule_yas_grubu = False

                for eid, cid, yg, syas in d_res:
                    ey = event_years.get(eid)
                    if not ey:
                        continue
                    k_age = ey - k_dy
                    d_age = ey - d_dy
                    bounds = parse_yas_grubu_bounds(yg)
                    if bounds:
                        lo, hi = bounds
                        d_fits = (lo - 1 <= d_age <= hi + 1)
                        k_fits = (lo - 1 <= k_age <= hi + 1)
                        if d_fits and not k_fits:
                            confirmed_different = True
                            break
                        if not d_fits and k_fits:
                            rule_yas_grubu = True
                    if 2000 <= d_dy <= 2030 and abs((d_dy - 2000) - k_age) <= 1:
                        rule_age_as_by = True
                        if (d_dy - 2000) == k_age and (str(syas or "").strip() == str(d_dy - 2000) or d_dy <= 2018):
                            rule_age_as_by_exact = True

                if confirmed_different:
                    continue

                reason = None
                if (rule_age_as_by and k_cnt >= max(d_cnt * 2, d_cnt + 2)) or (rule_age_as_by_exact and k_cnt >= d_cnt):
                    reason = "RULE_AGE_AS_BY"
                elif rule_yas_grubu and k_cnt >= d_cnt:
                    reason = "RULE_YAS_GRUBU"
                elif d_cnt <= 3 and k_cnt >= 10 and is_single_digit_diff(k_dy, d_dy):
                    reason = "RULE_OCR_TYPO"

                if reason:
                    merge_plans.append((keeper, dup, reason))
                    already_merged.add(d_id)
                    # Birleşen kulüp ve yarışları ana sporcuya ekle
                    ath_clubs[k_id] |= ath_clubs[d_id]
                    for rk, ts in ath_race_times[d_id].items():
                        ath_race_times[k_id][rk] |= ts

    print(f"[*] DB: {db_path} | Mod: {'APPLY' if apply else 'DRY-RUN'}")
    print(f"[*] Birleştirilecek çift sporcu sayısı: {len(merge_plans)}")
    by_reason = defaultdict(int)
    for _, _, rsn in merge_plans:
        by_reason[rsn] += 1
    for rsn, cnt in sorted(by_reason.items()):
        print(f"    - {rsn}: {cnt}")

    for keeper, dup, rsn in merge_plans[:20]:
        print(
            f"    [{rsn}] KEEP {keeper[0]}:{keeper[1]} ({keeper[2]}, {keeper[5]} yarış)"
            f" <- MERGE {dup[0]}:{dup[1]} ({dup[2]}, {dup[5]} yarış)"
        )

    # Adım 2: yaris_sonuclari.sporcu_yas düzeltmesi (ör. yaş '13' yazılmış -> '11' yapılmalı)
    yas_fixes: List[Tuple[str, int, int]] = []
    if fix_sporcu_yas:
        # Birleştirme sonrası güncel dogum_yili haritası
        effective_dy: Dict[int, int] = {r[0]: r[2] for r in athletes}
        for keeper, dup, _ in merge_plans:
            effective_dy[dup[0]] = keeper[2]

        for yid, sid, eid, syas, hyas in cur.execute("""
            SELECT id, sporcu_id, event_id, sporcu_yas, hesaplanan_yas
            FROM yaris_sonuclari
            WHERE sporcu_yas IS NOT NULL AND sporcu_yas != ''
        """).fetchall():
            dy = effective_dy.get(sid)
            ey = event_years.get(eid)
            if not dy or not ey or not syas.strip().isdigit():
                continue
            sy_int = int(syas.strip())
            expected_2d = dy % 100
            actual_age = ey - dy
            # Eğer sporcu_yas doğum yılı yerine o günkü yaşı (13 veya 2013 gibi) içeriyorsa düzelt
            is_age_2d = (sy_int != expected_2d and sy_int != dy and abs(sy_int - actual_age) <= 1)
            is_age_4d = (sy_int != dy and abs(sy_int - (2000 + actual_age)) <= 1 and sy_int >= 2005)
            if (is_age_2d or is_age_4d) and 5 <= actual_age <= 40:
                yas_fixes.append((f"{expected_2d:02d}", actual_age, yid))

        print(f"[*] yaris_sonuclari.sporcu_yas yaş->doğum_yılı düzeltmesi: {len(yas_fixes)} satır")

    if not apply:
        conn.close()
        return

    moved_results = 0
    deleted_athletes = 0
    touched_keepers: Set[int] = set()

    try:
        for keeper, dup, _ in merge_plans:
            kid, did = keeper[0], dup[0]
            touched_keepers.add(kid)

            # sporcu_kulup_tarihce eşlemesi
            dup_hist = cur.execute(
                "SELECT id, kulup_id, ilk_yaris_tarihi, son_yaris_tarihi, toplam_yaris_sayisi FROM sporcu_kulup_tarihce WHERE sporcu_id = ?",
                (did,),
            ).fetchall()
            for hid, cid, ilk_t, son_t, t_cnt in dup_hist:
                k_hist = cur.execute(
                    "SELECT id, ilk_yaris_tarihi, son_yaris_tarihi, toplam_yaris_sayisi FROM sporcu_kulup_tarihce WHERE sporcu_id = ? AND kulup_id = ?",
                    (kid, cid),
                ).fetchone()
                if k_hist:
                    cur.execute(
                        "UPDATE yaris_sonuclari SET sporcu_kulup_tarihce_id = ? WHERE sporcu_kulup_tarihce_id = ?",
                        (k_hist[0], hid),
                    )
                    new_ilk = min([x for x in (k_hist[1], ilk_t) if x], default=None)
                    new_son = max([x for x in (k_hist[2], son_t) if x], default=None)
                    cur.execute(
                        "UPDATE sporcu_kulup_tarihce SET ilk_yaris_tarihi = ?, son_yaris_tarihi = ?, toplam_yaris_sayisi = ? WHERE id = ?",
                        (new_ilk, new_son, (k_hist[3] or 0) + (t_cnt or 0), k_hist[0]),
                    )
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE id = ?", (hid,))
                else:
                    cur.execute(
                        "UPDATE sporcu_kulup_tarihce SET sporcu_id = ? WHERE id = ?",
                        (kid, hid),
                    )

            cur.execute("UPDATE yaris_sonuclari SET sporcu_id = ? WHERE sporcu_id = ?", (kid, did))
            moved_results += cur.rowcount

            if not keeper[4] and dup[4]:
                cur.execute("UPDATE sporcular SET birincil_kulup_id = ? WHERE id = ?", (dup[4], kid))

            cur.execute("DELETE FROM sporcular WHERE id = ?", (did,))
            deleted_athletes += 1

        # Ana sporcuların mükerrer sonuçlarını temizle ve istatistiklerini güncelle
        for kid in touched_keepers:
            cur.execute("""
                DELETE FROM yaris_sonuclari
                WHERE sporcu_id = ?
                  AND event_id IS NOT NULL
                  AND mesafe IS NOT NULL
                  AND stil IS NOT NULL
                  AND derece IS NOT NULL
                  AND derece != ''
                  AND id NOT IN (
                      SELECT MIN(id)
                      FROM yaris_sonuclari
                      WHERE sporcu_id = ?
                        AND event_id IS NOT NULL
                        AND mesafe IS NOT NULL
                        AND stil IS NOT NULL
                        AND derece IS NOT NULL
                        AND derece != ''
                      GROUP BY event_id, mesafe, stil, derece
                  )
            """, (kid, kid))
            stats = cur.execute("""
                SELECT COUNT(*), MIN(e.yaris_tarihi_baslangic), MAX(e.yaris_tarihi_baslangic)
                FROM yaris_sonuclari ys
                LEFT JOIN events e ON ys.event_id = e.id
                WHERE ys.sporcu_id = ?
            """, (kid,)).fetchone()
            cur.execute(
                "UPDATE sporcular SET toplam_yaris_sayisi = ?, ilk_yaris_tarihi = COALESCE(?, ilk_yaris_tarihi), son_yaris_tarihi = COALESCE(?, son_yaris_tarihi) WHERE id = ?",
                (stats[0], stats[1], stats[2], kid),
            )

        if yas_fixes:
            cur.executemany(
                "UPDATE yaris_sonuclari SET sporcu_yas = ?, hesaplanan_yas = ? WHERE id = ?",
                yas_fixes,
            )

        conn.commit()
        print(
            f"[OK] {deleted_athletes} çift sporcu birleştirildi/silindi, "
            f"{moved_results} yarış sonucu taşındı, {len(yas_fixes)} sporcu_yas satırı düzeltildi."
        )
    except Exception as exc:
        conn.rollback()
        print(f"[HATA] Geri alındı: {exc}")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Yaş/doğum yılı çelişkili çift sporcuları birleştirir.")
    parser.add_argument("--db", default="database/yuzme_prod_copy.db", help="Hedef SQLite veritabanı yolu")
    parser.add_argument("--apply", action="store_true", help="Değişiklikleri veritabanına uygular")
    parser.add_argument("--no-fix-yas", action="store_true", help="yaris_sonuclari.sporcu_yas düzeltmesini atla")
    args = parser.parse_args()
    run_cleanup(args.db, apply=args.apply, fix_sporcu_yas=not args.no_fix_yas)
