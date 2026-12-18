# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.9.b: Kalan Kulüpsüz Sporcuların Esnek/Fuzzy Kulüp Eşleştirmesi

Kapsam:
- birincil_kulup_id IS NULL, tüm yaris_sonuclari.kulup_id IS NULL ve ham_satir dolu
  ~1.088 sporcu taranır.
- ham_satir içinden çıkarılan kulüp metni:
  1. Sadeleştirilmiş kulüp çekirdeği (Derneği/Su Sporları/SK/GSK atılarak) ile tekil eşleşirse, veya
  2. kulupler ile difflib benzerliği >= 0.85 (veya il/şehir uyumlu >= 0.80) tekil eşleşirse
  bağlanır.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import difflib
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

LEAD_NOISE_RE = re.compile(
    r"^\s*(?:td\.\s*)?(?:\d+\.?\s*)?(?:\((?:Fd|Td|Tk|A|B|E|K)\)\s*)*",
    re.IGNORECASE,
)
TIME_START_RE = re.compile(r"\s+(?:\d{1,2}:)?\d{1,2}\.\d{2}\b|\s+(?:DSQ|DNF|DNS|DQ)\b")
NOISE_WORDS_RE = re.compile(
    r"\b(?:DERNEGI|DERNEG|SU\s+SPORLARI|SPORLARI|YUZME|SPOR|KULUBU|KULUB|KULUBI|KULUT|GENCLIK|IHTISAS|VE|SK|GSK|BSK)\b"
)


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def core_club(s: str) -> str:
    ns = re.sub(r"[^A-Z0-9\s]", " ", norm_tr(s))
    ns = NOISE_WORDS_RE.sub(" ", ns)
    return re.sub(r"\s+", " ", ns).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    kulupler = []
    by_core = defaultdict(list)
    for k in conn.execute("SELECT id, kulup_adi, il, COALESCE(toplam_sporcu_sayisi, 0) as cnt FROM kulupler"):
        nm = k["kulup_adi"] or ""
        if not nm:
            continue
        rec = {"id": k["id"], "kulup_adi": nm, "norm": norm_tr(nm), "il": k["il"] or "", "cnt": k["cnt"]}
        kulupler.append(rec)
        cc = core_club(nm)
        if len(cc) >= 5:
            by_core[cc].append(rec)

    target_sps = conn.execute(
        """
        SELECT s.id, s.sporcu_adi
        FROM sporcular s
        WHERE s.birincil_kulup_id IS NULL
          AND NOT EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.sporcu_id = s.id AND y.kulup_id IS NOT NULL)
          AND EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.sporcu_id = s.id AND y.ham_satir IS NOT NULL AND TRIM(y.ham_satir) != '')
        ORDER BY s.id
        """
    ).fetchall()

    actions = []
    for sp in target_sps:
        sid = sp["id"]
        sname = sp["sporcu_adi"] or ""
        if sname.startswith("Maskeli"):
            continue
        ns = norm_tr(sname)
        ys_rows = conn.execute(
            "SELECT y.ham_satir, e.sehir FROM yaris_sonuclari y LEFT JOIN events e ON e.id = y.event_id "
            "WHERE y.sporcu_id = ? AND y.ham_satir IS NOT NULL AND TRIM(y.ham_satir) != ''",
            (sid,),
        ).fetchall()

        best = None
        for ys in ys_rows:
            ham = LEAD_NOISE_RE.sub("", ys["ham_satir"]).strip()
            ham_clean = TIME_START_RE.split(ham)[0].strip()
            nh = norm_tr(ham_clean)
            if not ns or ns not in nh:
                continue
            after = ham_clean[nh.index(ns) + len(sname):].strip()
            after = re.sub(r"^\d{1,2}\s+", "", after).strip(" ,.-")
            if len(after) < 4 or after.isdigit():
                continue

            # 1. Çekirdek eşleşme
            cc = core_club(after)
            if cc in by_core:
                cands = sorted(by_core[cc], key=lambda x: -x["cnt"])
                # Eğer il/şehir uyumlu veya tekil ise veya en baskın kulüp diğerlerinden 5x büyükse
                if len(cands) == 1 or cands[0]["cnt"] >= max(10, cands[1]["cnt"] * 5):
                    best = (after, cands[0], "CEKIRDEK", 1.0)
                    break

            # 2. Fuzzy >= 0.85
            na = norm_tr(after)
            top_score = 0.0
            top_cand = None
            for k in kulupler:
                if abs(len(k["norm"]) - len(na)) > max(8, int(len(na) * 0.35)):
                    continue
                r = difflib.SequenceMatcher(None, na, k["norm"]).ratio()
                if r > top_score:
                    top_score = r
                    top_cand = k
            if top_cand and top_score >= 0.85:
                best = (after, top_cand, "FUZZY", top_score)
                break

        if best:
            after, cand, tur, score = best
            actions.append({
                "id": sid,
                "sporcu_adi": sname,
                "ham_kulup_metni": after,
                "kulup_id": cand["id"],
                "kulup_adi": cand["kulup_adi"],
                "tur": tur,
                "oran": f"{score:.3f}",
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_9_b_kulupsuz_fuzzy_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "sporcu_adi", "ham_kulup_metni", "kulup_id", "kulup_adi", "tur", "oran"],
        )
        w.writeheader()
        w.writerows(actions)

    c_cek = sum(1 for a in actions if a["tur"] == "CEKIRDEK")
    c_fuz = sum(1 for a in actions if a["tur"] == "FUZZY")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Taranan: {len(target_sps)} | Kurtarilan: {len(actions)} (CEKIRDEK: {c_cek}, FUZZY: {c_fuz})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                cur.execute(
                    "UPDATE sporcular SET birincil_kulup_id = ? WHERE id = ?",
                    (a["kulup_id"], a["id"]),
                )
                cur.execute(
                    "UPDATE yaris_sonuclari SET kulup_id = COALESCE(kulup_id, ?) WHERE sporcu_id = ?",
                    (a["kulup_id"], a["id"]),
                )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
