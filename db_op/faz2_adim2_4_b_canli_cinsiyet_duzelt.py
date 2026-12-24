"""
Adım 2.4.b: sporcular.cinsiyet ile bireysel yaris_sonuclari çoğunluğu çelişen
kayıtları (oybirliği veya >=2x çoğunluk + veritabanı ilk-ad cinsiyet doğrulaması)
düzeltir; ardından #171918 -> #154887 (Zeynep ULUTAS), #171919 -> #154890
(Nehir ANSIN) ve aynı kulüp+dy+cinsiyet+maske ile açığa çıkan diğer maskeli
ikizleri birleştirir.
"""

import argparse
import os
import re
import sqlite3
from collections import Counter, defaultdict


def norm_tr(s: str) -> str:
    s = (s or "").strip().upper()
    for a, b in [("İ", "I"), ("I", "I"), ("Ş", "S"), ("Ğ", "G"), ("Ü", "U"), ("Ö", "O"), ("Ç", "C")]:
        s = s.replace(a, b)
    return " ".join(s.split())


def build_firstname_gender_map(conn: sqlite3.Connection) -> dict[str, str]:
    counts: dict[str, Counter] = defaultdict(Counter)
    for ad, cins in conn.execute(
        "SELECT sporcu_adi, cinsiyet FROM sporcular WHERE sporcu_adi NOT LIKE 'Maskeli sporcu%' AND cinsiyet IN ('Kadın', 'Erkek')"
    ).fetchall():
        toks = norm_tr(ad).split()
        if not toks:
            continue
        fn = toks[0]
        if len(fn) >= 2 and "*" not in fn:
            counts[fn][cins] += 1
    out: dict[str, str] = {}
    for fn, cnt in counts.items():
        tot = cnt["Kadın"] + cnt["Erkek"]
        if tot >= 5:
            if cnt["Kadın"] / tot >= 0.95:
                out[fn] = "Kadın"
            elif cnt["Erkek"] / tot >= 0.95:
                out[fn] = "Erkek"
    return out


def merge_athlete(conn: sqlite3.Connection, src_id: int, dst_id: int) -> int:
    mv = conn.execute(
        "UPDATE yaris_sonuclari SET sporcu_id=?, sporcu_kulup_tarihce_id=NULL WHERE sporcu_id=?",
        (dst_id, src_id),
    ).rowcount
    conn.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id=?", (src_id,))
    conn.execute("DELETE FROM sporcular WHERE id=?", (src_id,))
    cnt = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id=?", (dst_id,)).fetchone()[0]
    mx = conn.execute(
        "SELECT MAX(e.yaris_tarihi_baslangic) FROM yaris_sonuclari ys JOIN events e ON e.id=ys.event_id WHERE ys.sporcu_id=?",
        (dst_id,),
    ).fetchone()[0]
    conn.execute("UPDATE sporcular SET toplam_yaris_sayisi=?, son_yaris_tarihi=? WHERE id=?", (cnt, mx, dst_id))
    return mv


def run(db_path: str, apply: bool) -> None:
    conn = sqlite3.connect(db_path, timeout=60.0)
    conn.row_factory = sqlite3.Row
    try:
        fn_map = build_firstname_gender_map(conn)
        rows = conn.execute(
            """
            SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet, s.birincil_kulup_id,
                   SUM(CASE WHEN ys.cinsiyet='Kadın' THEN 1 ELSE 0 END) as k_cnt,
                   SUM(CASE WHEN ys.cinsiyet='Erkek' THEN 1 ELSE 0 END) as e_cnt
            FROM sporcular s
            JOIN yaris_sonuclari ys ON ys.sporcu_id = s.id
            WHERE s.cinsiyet IN ('Kadın', 'Erkek')
              AND ys.cinsiyet IN ('Kadın', 'Erkek')
              AND ys.stil NOT LIKE '%Bayrak%'
            GROUP BY s.id
            HAVING (s.cinsiyet='Erkek' AND k_cnt > e_cnt)
                OR (s.cinsiyet='Kadın' AND e_cnt > k_cnt)
            """
        ).fetchall()

        to_fix = []
        for r in rows:
            target_g = "Kadın" if r["k_cnt"] > r["e_cnt"] else "Erkek"
            maj = max(r["k_cnt"], r["e_cnt"])
            min_c = min(r["k_cnt"], r["e_cnt"])
            toks = norm_tr(r["sporcu_adi"]).split()
            fn = toks[0] if toks else ""
            fn_g = fn_map.get(fn)
            if fn_g is not None and fn_g != target_g:
                continue
            if min_c == 0 or (maj >= 2 * min_c and fn_g == target_g):
                to_fix.append((r, target_g, fn_g))

        print(f"DB: {db_path} | Mode: {'APPLY' if apply else 'DRY-RUN'}")
        print(f"Toplam celiskili: {len(rows)} | Guvenli duzeltilecek: {len(to_fix)}")
        for r, tg, fn_g in to_fix[:25]:
            print(f"  FIX #{r['id']} {r['sporcu_adi']} ({r['cinsiyet']} -> {tg}) k={r['k_cnt']} e={r['e_cnt']} fn_g={fn_g}")

        if apply:
            for r, tg, _ in to_fix:
                conn.execute("UPDATE sporcular SET cinsiyet=? WHERE id=?", (tg, r["id"]))

        # Düzeltilen cinsiyetler (veya mevcutlar) üzerinden aynı kulüp+dy+cinsiyet maskeli ikizleri tara
        fixed_gender_map = {r["id"]: tg for r, tg, _ in to_fix}
        fixed_ids = set(fixed_gender_map.keys()) | {154887, 154890}
        masked_rows = conn.execute(
            """
            SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id
            FROM sporcular
            WHERE sporcu_adi LIKE 'Maskeli sporcu (%'
              AND dogum_yili IS NOT NULL
              AND birincil_kulup_id IS NOT NULL
              AND cinsiyet IN ('Kadın', 'Erkek')
            """
        ).fetchall()
        unmasked_by_key = defaultdict(list)
        for u in conn.execute(
            """
            SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id
            FROM sporcular
            WHERE sporcu_adi NOT LIKE 'Maskeli sporcu%'
              AND dogum_yili IS NOT NULL
              AND birincil_kulup_id IS NOT NULL
              AND cinsiyet IN ('Kadın', 'Erkek')
            """
        ).fetchall():
            eff_cins = fixed_gender_map.get(u["id"], u["cinsiyet"])
            unmasked_by_key[(u["birincil_kulup_id"], u["dogum_yili"], eff_cins)].append(u)

        merges = []
        for m in masked_rows:
            inner = m["sporcu_adi"][len("Maskeli sporcu ("):-1]
            mtoks = norm_tr(inner).split()
            if not mtoks:
                continue
            pats = [re.compile("^" + re.escape(t).replace(r"\*", ".{1,2}") + "$") for t in mtoks]
            cands = unmasked_by_key.get((m["birincil_kulup_id"], m["dogum_yili"], m["cinsiyet"]), [])
            hits = []
            for u in cands:
                utoks = norm_tr(u["sporcu_adi"]).split()
                if len(utoks) == len(pats) and all(p.match(ut) for p, ut in zip(pats, utoks)):
                    hits.append(u)
            if len(hits) == 1 and hits[0]["id"] in fixed_ids:
                merges.append((m["id"], m["sporcu_adi"], hits[0]["id"], hits[0]["sporcu_adi"]))

        print(f"Cinsiyet duzeltmesiyle aciga cikan maskeli birlestirme: {len(merges)}")
        for src, sname, dst, dname in merges:
            print(f"  MERGE #{src} ({sname}) -> #{dst} ({dname})")
            if apply:
                merge_athlete(conn, src, dst)

        if apply:
            conn.commit()
            print("[OK] Tamamlandi.")
        else:
            print("[DRY-RUN] Degisiklik yazilmadi.")
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=os.path.join(os.path.dirname(__file__), "yuzme_work.db"))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    run(args.db, apply=args.apply)
