# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.7 (Analiz): Ortak Sporcu Anahtarlı Token-Set / Token-Sort & Kurum Alias Analizi

Kurallar:
- Ortak sporcu >= 1 (ters indeks üzerinden anahtar sinyal)
- Aynı okul_mu, aynı sayısal kodlar, okul kademesi korumalı
- Kurum Alias Sözlüğü (FMV, TED, ODTÜ, İTÜ, İBB, GSİM, BBSK, TSYD, VKV, TVO, TDİ, PEV, OMÜ vb.)
- token_sort_ratio / token_set_ratio / partial_ratio ile skorlama
- ortak_sporcu < 3 ise aynı il şartı; ortak_sporcu >= 3 ise farklı/boş il de taranır.

Salt-okunur analiz betiğidir.
"""
import csv
import difflib
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold
from faz1_adim1_2_4_d_3_ortak_sporcu_temizle import (
    PROVINCES,
    SKIP_WORDS,
    norm_base,
    numbers_in,
    school_level,
    tr_lower,
)

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

ALIAS_PHRASES = [
    (r"\bfevziye mektepleri vakfi\b", "fmv"),
    (r"\bturk egitim dernegi\b", "ted"),
    (r"\borta dogu teknik universitesi\b", "odtu"),
    (r"\bistanbul teknik universitesi\b", "itu"),
    (r"\bistanbul buyuksehir belediye(?:si)?\b", "ibb"),
    (r"\bgenclik hizmetleri ve spor il mudurlugu\b", "gsim"),
    (r"\bgenclik ve spor il mudurlugu\b", "gsim"),
    (r"\bgenclik spor il mudurlugu\b", "gsim"),
    (r"\bgenclik hizmetleri\b", "gsim"),
    (r"\bbuyuksehir belediye(?:si)? spor(?: kulubu)?\b", "bbsk"),
    (r"\bbuyuksehir belediyespor\b", "bbsk"),
    (r"\bturkiye spor yazarlari dernegi\b", "tsyd"),
    (r"\bvehbi koc vakfi\b", "vkv"),
    (r"\bterakki vakfi okullari\b", "tvo"),
    (r"\bturkiye denizcilik isletmeleri\b", "tdi"),
    (r"\bpamukkale egitim vakfi\b", "pev"),
    (r"\bondokuz mayis universitesi\b", "omu"),
    (r"\bdokuz eylul universitesi\b", "deu"),
    (r"\bpamukkale universitesi\b", "pau"),
    (r"\bsakarya universitesi\b", "sau"),
    (r"\bmersin egitim vakfi\b", "mev"),
    (r"\byuzme ihtisas\b", "yi"),
    (r"\bgenclik ve spor kulubu\b", "gsk"),
    (r"\bgenclik spor kulubu\b", "gsk"),
    (r"\bspor kulubu\b", "sk"),
    (r"\byuzme kulubu\b", "yk"),
]


def apply_aliases(s: str) -> tuple[str, bool]:
    orig = s
    for pat, repl in ALIAS_PHRASES:
        s = re.sub(pat, repl, s)
    s = re.sub(r"\s+", " ", s).strip()
    return s, (s != orig)


def token_sort_ratio(a: str, b: str) -> float:
    sa = " ".join(sorted(a.split()))
    sb = " ".join(sorted(b.split()))
    return difflib.SequenceMatcher(None, sa, sb).ratio()


def token_set_ratio(a: str, b: str) -> float:
    ta = set(a.split())
    tb = set(b.split())
    inter = sorted(ta & tb)
    if not inter:
        return token_sort_ratio(a, b)
    diff_a = sorted(ta - tb)
    diff_b = sorted(tb - ta)
    s_inter = " ".join(inter)
    s_a = " ".join(inter + diff_a)
    s_b = " ".join(inter + diff_b)
    return max(
        difflib.SequenceMatcher(None, s_inter, s_a).ratio(),
        difflib.SequenceMatcher(None, s_inter, s_b).ratio(),
        difflib.SequenceMatcher(None, s_a, s_b).ratio(),
    )


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler"
        ).fetchall()
        if "*" not in r["kulup_adi"]
        and not any(w in tr_fold(r["kulup_adi"]) for w in SKIP_WORDS)
        and tr_fold(r["kulup_adi"]).strip() not in PROVINCES
    }

    ath_clubs = defaultdict(set)
    for r in conn.execute(
        "SELECT DISTINCT sporcu_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND sporcu_id IS NOT NULL"
    ).fetchall():
        cid = r["kulup_id"]
        if cid in clubs:
            ath_clubs[r["sporcu_id"]].add(cid)

    pair_shared = Counter()
    for sid, cids in ath_clubs.items():
        if len(cids) < 2 or len(cids) > 15:
            continue
        clist = sorted(cids)
        for i in range(len(clist)):
            c1 = clubs[clist[i]]
            for j in range(i + 1, len(clist)):
                c2 = clubs[clist[j]]
                if c1["okul_mu"] != c2["okul_mu"]:
                    continue
                pair_shared[(clist[i], clist[j])] += 1

    rows_out = []
    for (id1, id2), shared in pair_shared.items():
        r1, r2 = clubs[id1], clubs[id2]
        same_il = bool(r1["il"] and r2["il"] and tr_lower(r1["il"]) == tr_lower(r2["il"]))
        if shared < 3 and not same_il:
            continue

        n1, n2 = norm_base(r1["kulup_adi"]), norm_base(r2["kulup_adi"])
        if numbers_in(n1) != numbers_in(n2):
            continue
        lv1, lv2 = school_level(r1["kulup_adi"]), school_level(r2["kulup_adi"])
        if lv1 and lv2 and lv1 != lv2:
            continue

        a1, ch1 = apply_aliases(n1)
        a2, ch2 = apply_aliases(n2)
        t_sort = token_sort_ratio(a1, a2)
        t_set = token_set_ratio(a1, a2)

        if not (
            t_sort >= 0.82
            or (t_set >= 0.90 and shared >= 2)
            or ((ch1 or ch2) and t_set >= 0.80 and shared >= 1)
        ):
            continue

        a, b = sorted([r1, r2], key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        rows_out.append({
            "id": b["id"],
            "eski_ad": b["kulup_adi"],
            "eski_il": b["il"] or "",
            "yaris_sayisi": b["toplam_yaris_sayisi"],
            "ortak_sporcu": shared,
            "okul_mu": a["okul_mu"],
            "token_sort": f"{t_sort:.3f}",
            "token_set": f"{t_set:.3f}",
            "alias_kullanildi": "EVET" if (ch1 or ch2) else "HAYIR",
            "hedef_id": a["id"],
            "hedef_ad": a["kulup_adi"],
            "hedef_il": a["il"] or "",
            "hedef_yaris_sayisi": a["toplam_yaris_sayisi"],
        })

    rows_out.sort(key=lambda x: (-x["ortak_sporcu"], -float(x["token_sort"]), -float(x["token_set"])))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_2_4_d_7_rapidfuzz_alias_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "eski_il", "yaris_sayisi", "ortak_sporcu", "okul_mu",
                "token_sort", "token_set", "alias_kullanildi",
                "hedef_id", "hedef_ad", "hedef_il", "hedef_yaris_sayisi",
            ],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"Toplam aday cift: {len(rows_out)}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
