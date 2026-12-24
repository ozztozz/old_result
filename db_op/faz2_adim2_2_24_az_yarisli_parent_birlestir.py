# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.24: Az Yarisli (1-3 Yaris) Sporcularin Ana Kayit (>=5 Yaris) Eslesmeleri

Kapsam (Maskeli haric, yaris cakismasiz):
1. DY_NULL_TEKIL_PARENT: dogum_yili=NULL (1-3 yaris) -> DB'de tekil (norm_ad, cinsiyet) parent (>=5 yaris)
   (ayni kulup/il/event.sehir uyumu veya >=3 kelimeli nadir ad).
2. IL_IKINCI_AD: Ayni (il, dogum_yili, cinsiyet) altinda ikinci ad farki (`ta[0]==tb[0] and ta[-1]==tb[-1]`).
3. IL_FUZZY_90: Ayni (il, dogum_yili, cinsiyet) altinda >=0.90 OCR/yazim benzerligi (farkli soyad/ad kokleri haric).
4. IL_PM1_YIL: Ayni (norm_ad, cinsiyet, il) altinda +-1 dogum yili farki.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import difflib
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

SKIP_WORD_PAIRS = {
    frozenset({"OZDOGAN", "DOGAN"}),
    frozenset({"GURKAN", "GURGAN"}),
    frozenset({"GUVENIR", "GUVENILIR"}),
    frozenset({"ZEYTUN", "ZEYTIN"}),
    frozenset({"OZBILGILI", "OZBILGIN"}),
    frozenset({"ATABEY", "ATABAY"}),
    frozenset({"DEMIR", "DEMIREL"}),
    frozenset({"UNSAL", "UYSAL"}),
    frozenset({"ENGIN", "ERGIN"}),
    frozenset({"AKGUN", "AKGUL"}),
    frozenset({"TUNCEL", "TUNCER"}),
    frozenset({"OKTEM", "OKTEN"}),
    frozenset({"KARAL", "KORAL"}),
    frozenset({"GUNER", "GUDER"}),
    frozenset({"MINA", "LINA"}),
    frozenset({"VEDAT", "SEDAT"}),
    frozenset({"KAYA", "YAYA"}),
    frozenset({"YATAR", "TATAR"}),
    frozenset({"UNAL", "UNLU"}),
    frozenset({"ARIK", "ARLI"}),
    frozenset({"GONEN", "GOREN"}),
    frozenset({"OZAL", "OZAN"}),
    frozenset({"DUVAN", "DUMAN"}),
}


def norm_tr(s: str) -> str:
    return (
        (s or "")
        .replace("İ", "I").replace("ı", "I")
        .replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G")
        .replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O")
        .replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def has_skip_pair(na: str, nb: str) -> bool:
    ta, tb = na.split(), nb.split()
    if len(ta) == len(tb):
        diffs = [frozenset({x, y}) for x, y in zip(ta, tb) if x != y]
        if len(diffs) == 1 and diffs[0] in SKIP_WORD_PAIRS:
            return True
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    kulup_il = {r[0]: r[1] for r in conn.execute("SELECT id, il FROM kulupler")}
    event_il = {r[0]: r[1] for r in conn.execute("SELECT id, sehir FROM events")}

    sp_races = defaultdict(set)
    sp_ev_ils = defaultdict(set)
    ys_cnt = defaultdict(int)
    for sid, eid, mes, stil in conn.execute("SELECT sporcu_id, event_id, mesafe, stil FROM yaris_sonuclari"):
        ys_cnt[sid] += 1
        if eid:
            sp_races[sid].add((eid, mes, stil))
            eil = event_il.get(eid)
            if eil and eil not in ("Genel", "Türkiye", "Bölge"):
                sp_ev_ils[sid].add(eil)

    rows = conn.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id
        FROM sporcular
        WHERE COALESCE(cinsiyet, '') IN ('ERKEK', 'KADIN')
          AND sporcu_adi NOT LIKE 'Maskeli%'
        ORDER BY id
        """
    ).fetchall()

    parents = [dict(r) for r in rows if ys_cnt[r["id"]] >= 5]
    lows = [dict(r) for r in rows if 1 <= ys_cnt[r["id"]] <= 3]

    p_by_nc = defaultdict(list)
    p_by_ildc = defaultdict(list)
    p_by_nc_il = defaultdict(list)

    for p in parents:
        np = norm_tr(p["sporcu_adi"])
        il = kulup_il.get(p["birincil_kulup_id"])
        if p["dogum_yili"]:
            p_by_nc[(np, p["cinsiyet"])].append(p)
            if il:
                p_by_ildc[(il, p["dogum_yili"], p["cinsiyet"])].append(p)
                p_by_nc_il[(np, p["cinsiyet"], il)].append(p)

    actions = []
    counts = defaultdict(int)
    merged_away = set()

    def do_merge(src, dst, sebep, detay):
        if src["id"] in merged_away:
            return
        counts[sebep] += 1
        merged_away.add(src["id"])
        if args.apply:
            merge_athlete(conn, src["id"], dst["id"])
        actions.append({
            "src_id": src["id"], "dst_id": dst["id"], "sebep": sebep,
            "src_ad": src["sporcu_adi"], "dst_ad": dst["sporcu_adi"],
            "src_dy": src["dogum_yili"] or "", "dst_dy": dst["dogum_yili"] or "",
            "cinsiyet": src["cinsiyet"], "detay": detay,
        })

    for l in lows:
        lid = l["id"]
        if lid in merged_away:
            continue
        nl = norm_tr(l["sporcu_adi"])
        tl = nl.split()
        il = kulup_il.get(l["birincil_kulup_id"])

        # 1. dy=NULL -> DB tekil parent
        if l["dogum_yili"] is None:
            cands = p_by_nc.get((nl, l["cinsiyet"]), [])
            if len(cands) == 1:
                p = cands[0]
                if not (sp_races[lid] & sp_races[p["id"]]):
                    p_il = kulup_il.get(p["birincil_kulup_id"])
                    l_ils = ({il} if il else set()) | sp_ev_ils[lid]
                    p_ils = ({p_il} if p_il else set()) | sp_ev_ils[p["id"]]
                    if (l["birincil_kulup_id"] and l["birincil_kulup_id"] != 2486 and l["birincil_kulup_id"] == p["birincil_kulup_id"]) or (l_ils & p_ils) or len(tl) >= 3:
                        do_merge(l, p, "DY_NULL_TEKIL_PARENT", f"il_ortak={bool(l_ils & p_ils)}")
                        continue

        if not (l["dogum_yili"] and il and len(tl) >= 2):
            continue

        # 2. Ayni (il, dy, cinsiyet) -> ikinci ad veya fuzzy >= 0.90
        matched = False
        for p in p_by_ildc.get((il, l["dogum_yili"], l["cinsiyet"]), []):
            if sp_races[lid] & sp_races[p["id"]]:
                continue
            np = norm_tr(p["sporcu_adi"])
            tp = np.split()
            if len(tp) < 2 or nl == np:
                continue
            if tl[0] == tp[0] and tl[-1] == tp[-1] and len(tl) != len(tp):
                do_merge(l, p, "IL_IKINCI_AD", f"il={il}")
                matched = True
                break
            sim = difflib.SequenceMatcher(None, nl, np).ratio()
            if sim >= 0.90 and not has_skip_pair(nl, np):
                # Farkli ilk harf veya kisa farkli soyadi koruma
                if nl[0] == np[0]:
                    do_merge(l, p, "IL_FUZZY_90", f"il={il}, sim={sim:.3f}")
                    matched = True
                    break
        if matched:
            continue

        # 3. Ayni (norm_ad, cinsiyet, il) +-1 yil
        cands_pm1 = [
            p for p in p_by_nc_il.get((nl, l["cinsiyet"], il), [])
            if abs(l["dogum_yili"] - p["dogum_yili"]) == 1 and not (sp_races[lid] & sp_races[p["id"]])
        ]
        if len(cands_pm1) == 1:
            do_merge(l, cands_pm1[0], "IL_PM1_YIL", f"il={il}")

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_24_az_yarisli_parent_uygulanan.csv" if args.apply else "faz2_adim2_2_24_az_yarisli_parent_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["src_id", "dst_id", "sebep", "src_ad", "dst_ad", "src_dy", "dst_dy", "cinsiyet", "detay"],
        )
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print("Islem dagilimi:", dict(counts))
    print(f"Toplam birlestirme: {len(actions)} | Mevcut sporcular sayisi: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
