# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.4: sporcular.cinsiyet Standardizasyonu ve Eksik Değerlerin Doldurulması

Kapsam:
1. CINSIYET_STANDART:
   - 'Erkek', 'Erkekler' -> 'ERKEK'
   - 'Kadın', 'Kızlar' -> 'KADIN'
   - 'Karışık' -> 'Karma'
2. CINSIYET_DOLDUR:
   - cinsiyet IS NULL olan ~1.584 sporcu için yaris_sonuclari.cinsiyet değerleri taranır;
     tüm yarışlarında tekil ve tutarlı bir standart cinsiyet (ERKEK/KADIN/Takım/Karma)
     varsa doldurulur.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import math
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
TURKISHNAMES_DIR = BASE_DIR.parent / "turkishnames"

STD_MAP = {
    "Erkek": "ERKEK",
    "Erkekler": "ERKEK",
    "Kadın": "KADIN",
    "Kızlar": "KADIN",
    "Karışık": "Karma",
}


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )

YS_STD_MAP = {
    "ERKEK": "ERKEK",
    "Erkek": "ERKEK",
    "Erkekler": "ERKEK",
    "KADIN": "KADIN",
    "Kadın": "KADIN",
    "Kızlar": "KADIN",
    "Takım": "Takım",
    "Karma": "Karma",
    "Karışık": "Karma",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Yarış arkadaşlarından cinsiyet çıkarımı için indeks (event_id, yaris_no, mesafe, stil)
    sp_cins_norm = {
        r[0]: YS_STD_MAP[r[1]]
        for r in conn.execute("SELECT id, cinsiyet FROM sporcular WHERE cinsiyet IS NOT NULL")
        if r[1] in YS_STD_MAP and YS_STD_MAP[r[1]] in ("ERKEK", "KADIN")
    }
    race_cins = defaultdict(Counter)
    for sid, eid, yno, mes, stil in conn.execute(
        "SELECT sporcu_id, event_id, yaris_no, mesafe, stil FROM yaris_sonuclari"
    ):
        sc = sp_cins_norm.get(sid)
        if sc and eid is not None:
            race_cins[(eid, yno, mes, stil)][sc] += 1

    # İsim korpusu indeksi: ön ad -> {'ERKEK': n1, 'KADIN': n2} (DB + turkishnames)
    fn_counts = defaultdict(Counter)
    for nm, cins in conn.execute("SELECT sporcu_adi, cinsiyet FROM sporcular"):
        if not nm or nm.startswith("Maskeli") or cins not in YS_STD_MAP:
            continue
        g = YS_STD_MAP[cins]
        if g not in ("ERKEK", "KADIN"):
            continue
        toks = norm_tr(nm).split()
        if len(toks) >= 2:
            for t in toks[:-1]:
                if "." not in t and len(t) >= 2:
                    fn_counts[t][g] += 1

    tn_counts = defaultdict(Counter)
    for fname, gkey in (("female_name_tally", "KADIN"), ("male_name_tally", "ERKEK")):
        fpath = TURKISHNAMES_DIR / fname
        if fpath.exists():
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    parts = line.strip().split()
                    if len(parts) >= 2 and parts[-1].isdigit():
                        tn_counts[norm_tr(" ".join(parts[:-1]))][gkey] += int(parts[-1])

    def infer_from_name(name: str) -> str | None:
        if not name:
            return None
        if name.startswith("Maskeli"):
            m = re.search(r"Maskeli sporcu \(([^)]+)", name)
            if not m:
                return None
            raw_toks = norm_tr(m.group(1)).split()
            base_toks = raw_toks[:-1] if len(raw_toks) >= 2 else raw_toks
            cand_toks = [p for t in base_toks if "*" not in t for p in t.split(".") if "*" not in p and len(p) >= 2]
        else:
            toks = norm_tr(name).split()
            if len(toks) < 2:
                return None
            cand_toks = [p for t in toks[:-1] for p in t.split(".") if len(p) >= 2]

        total_log_odds = 0.0
        used = 0
        for t in cand_toks:
            cnt = fn_counts.get(t)
            tot = (cnt["ERKEK"] + cnt["KADIN"]) if cnt else 0
            if tot >= 5:
                e_cnt, k_cnt = cnt["ERKEK"], cnt["KADIN"]
            else:
                tcnt = tn_counts.get(t)
                ttot = (tcnt["ERKEK"] + tcnt["KADIN"]) if tcnt else 0
                if ttot < 5:
                    continue
                e_cnt, k_cnt = tcnt["ERKEK"], tcnt["KADIN"]
            # Laplace smoothing ile log(P_erkek / P_kadin)
            total_log_odds += math.log((e_cnt + 1.0) / (k_cnt + 1.0))
            used += 1

        if used == 0:
            # Son çare: Türkçe bileşik ad son ekleri (NAZ/SU -> KADIN, CAN -> ERKEK)
            for t in cand_toks:
                if len(t) >= 4 and t.endswith(("NAZ", "SU")):
                    return "KADIN"
                if len(t) >= 5 and t.endswith("CAN"):
                    return "ERKEK"
            return None
        # |log_odds| >= log(0.70 / 0.30) ≈ 0.847
        if total_log_odds >= 0.847:
            return "ERKEK"
        if total_log_odds <= -0.847:
            return "KADIN"
        return None

    def infer_from_peers(sid: int) -> str | None:
        inferred = set()
        for eid, yno, mes, stil in conn.execute(
            "SELECT event_id, yaris_no, mesafe, stil FROM yaris_sonuclari WHERE sporcu_id = ?",
            (sid,),
        ):
            cnt = race_cins.get((eid, yno, mes, stil))
            if cnt and len(cnt) == 1:
                g, n = next(iter(cnt.items()))
                if n >= 3:
                    inferred.add(g)
        return list(inferred)[0] if len(inferred) == 1 else None

    actions = []
    null_unfilled = 0
    null_conflict = 0

    for r in conn.execute("SELECT id, sporcu_adi, cinsiyet FROM sporcular ORDER BY id"):
        sid = r["id"]
        nm = r["sporcu_adi"]
        cins = r["cinsiyet"]
        if cins in ("Karma", "Karışık"):
            inf = infer_from_peers(sid) or infer_from_name(nm)
            if inf:
                actions.append({
                    "id": sid,
                    "sporcu_adi": nm,
                    "eski_cinsiyet": cins,
                    "yeni_cinsiyet": inf,
                    "islem": "ISIM_CINSIYET",
                })
            elif cins == "Karışık":
                actions.append({
                    "id": sid,
                    "sporcu_adi": nm,
                    "eski_cinsiyet": cins,
                    "yeni_cinsiyet": "Karma",
                    "islem": "CINSIYET_STANDART",
                })
        elif cins in STD_MAP:
            actions.append({
                "id": sid,
                "sporcu_adi": nm,
                "eski_cinsiyet": cins,
                "yeni_cinsiyet": STD_MAP[cins],
                "islem": "CINSIYET_STANDART",
            })
        elif cins is None or cins == "":
            ys_vals = {
                YS_STD_MAP[x[0]]
                for x in conn.execute(
                    "SELECT DISTINCT cinsiyet FROM yaris_sonuclari WHERE sporcu_id = ? AND cinsiyet IS NOT NULL",
                    (sid,),
                ).fetchall()
                if x[0] in YS_STD_MAP
            }
            indiv = ys_vals & {"ERKEK", "KADIN"}
            if len(indiv) == 1 and ys_vals <= {"ERKEK", "KADIN", "Karma"}:
                actions.append({
                    "id": sid,
                    "sporcu_adi": nm,
                    "eski_cinsiyet": "",
                    "yeni_cinsiyet": list(indiv)[0],
                    "islem": "CINSIYET_DOLDUR",
                })
            elif ys_vals == {"Takım"}:
                actions.append({
                    "id": sid,
                    "sporcu_adi": nm,
                    "eski_cinsiyet": "",
                    "yeni_cinsiyet": "Takım",
                    "islem": "CINSIYET_DOLDUR",
                })
            else:
                # Karma veya NULL veya çelişkili -> yarış arkadaşları veya isimden çıkar
                inf_p = infer_from_peers(sid)
                if inf_p:
                    actions.append({
                        "id": sid,
                        "sporcu_adi": nm,
                        "eski_cinsiyet": "",
                        "yeni_cinsiyet": inf_p,
                        "islem": "YARIS_ARKADASI_CINSIYET",
                    })
                else:
                    inf_n = infer_from_name(nm)
                    if inf_n:
                        actions.append({
                            "id": sid,
                            "sporcu_adi": nm,
                            "eski_cinsiyet": "",
                            "yeni_cinsiyet": inf_n,
                            "islem": "ISIM_CINSIYET",
                        })
                    elif ys_vals == {"Karma"}:
                        actions.append({
                            "id": sid,
                            "sporcu_adi": nm,
                            "eski_cinsiyet": "",
                            "yeni_cinsiyet": "Karma",
                            "islem": "CINSIYET_DOLDUR",
                        })
                    elif len(ys_vals) > 1:
                        null_conflict += 1
                    else:
                        null_unfilled += 1

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_4_cinsiyet_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "sporcu_adi", "eski_cinsiyet", "yeni_cinsiyet", "islem"],
        )
        w.writeheader()
        w.writerows(actions)

    by_type = Counter(a["islem"] for a in actions)
    karma_left = sum(1 for a in actions if a["yeni_cinsiyet"] == "Karma")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} {dict(by_type)} | Kalan Karma atamasi: {karma_left}")
    print(f"Doldurulamayan NULL: {null_unfilled}, Celiskili NULL: {null_conflict}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                cur.execute("UPDATE sporcular SET cinsiyet = ? WHERE id = ?", (a["yeni_cinsiyet"], a["id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
