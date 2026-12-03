# -*- coding: utf-8 -*-
"""
pytorch_club_resolution.py
==========================
RTX 5070 GPU üzerinde PyTorch ile tüm kulüpler (kulupler) için
karakter n-gram TF-IDF kosinüs benzerliği + kök (stem) + il/sporcu doğrulamalı
kulüp tekilleştirme taraması yapar.
"""

import argparse
import json
import re
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Set, Tuple

import torch
from rapidfuzz import fuzz

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr
from yuzme_projesi.sonuclar.ml_parser.tfidf_utils import CharNgramTfidf

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"
REPORT_PATH = BASE_DIR / "downloads" / "pytorch_club_resolution.json"

RE_SCHOOL_LEVEL = re.compile(r"\b(ilkokul|ortaokul|lise|fen lisesi|anadolu lisesi|kolej)\w*\b", re.I)
RE_SUBTEAM = re.compile(r"\(([A-Z0-9]{1,2})\)\s*$")


def expand_club(s: str) -> str:
    n = normalize_tr(s)
    n = re.sub(r"\bs\.?\s*k\.?\b", "spor kulubu", n)
    n = re.sub(r"\bg\.?\s*s\.?\s*k\.?\b", "genclik ve spor kulubu", n)
    n = re.sub(r"\by\.?\s*s\.?\s*k\.?\b", "yuzme spor kulubu", n)
    n = re.sub(r"\bbld\.?\b", "belediyesi", n)
    n = re.sub(r"\buni\.?\b", "universitesi", n)
    n = re.sub(r"\bo\.?\s*o\.?\b", "ortaokulu", n)
    n = re.sub(r"\bi\.?\s*o\.?\b", "ilkokulu", n)
    n = re.sub(r"\b(kulubi|kulub|kuli|kulu|kulut)\b", "kulubu", n)
    n = re.sub(r"\b(derneg|dern|der|de)\b", "dernegi", n)
    n = re.sub(r"\s+", " ", n).strip()
    return n


def club_stem(exp: str) -> str:
    st = re.sub(
        r"\b(genclik ve spor kulubu|genclik spor kulubu|yuzme spor kulubu|spor kulubu|kulubu|dernegi|belediyespor|belediye spor)\b",
        " ",
        exp,
    )
    return re.sub(r"\s+", " ", st).strip()


def school_type(exp: str) -> str:
    if "ilkokul" in exp:
        return "ILK"
    if "ortaokul" in exp:
        return "ORTA"
    if "lise" in exp:
        return "LISE"
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"PyTorch Device: {device}")

    conn = sqlite3.connect(args.db, timeout=120)
    cur = conn.cursor()

    kl_athletes: Dict[int, Set[int]] = defaultdict(set)
    for kid, sid in cur.execute(
        "SELECT kulup_id, sporcu_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND sporcu_id IS NOT NULL"
    ).fetchall():
        kl_athletes[kid].add(sid)

    rows = cur.execute(
        """
        SELECT id, kulup_adi, il, toplam_yaris_sayisi, toplam_sporcu_sayisi
        FROM kulupler
        WHERE kulup_adi IS NOT NULL AND LENGTH(TRIM(kulup_adi)) >= 4
        """
    ).fetchall()

    meta = []
    exps = []
    stems = []
    for kid, kname, il, yrc, spc in rows:
        exp = expand_club(kname)
        st = club_stem(exp)
        if len(st) < 4:
            st = exp
        m_sub = RE_SUBTEAM.search(kname.strip())
        sub = m_sub.group(1) if m_sub else ""
        meta.append((kid, kname, il, yrc, spc, exp, st, school_type(exp), sub))
        exps.append(exp)
        stems.append(st)

    vec_exp = CharNgramTfidf(ngram_range=(2, 4), max_features=1024, min_df=2).fit(exps)
    vec_st = CharNgramTfidf(ngram_range=(2, 4), max_features=1024, min_df=2).fit(stems)

    X_exp = torch.from_numpy(vec_exp.transform(exps)).to(device=device, dtype=torch.float16)
    X_st = torch.from_numpy(vec_st.transform(stems)).to(device=device, dtype=torch.float16)

    # 12.785 x 12.785 matris çarpımı RTX 5070'de ~0.2s sürer!
    sim_exp = torch.matmul(X_exp, X_exp.T).float()
    sim_st = torch.matmul(X_st, X_st.T).float()
    sim_exp.fill_diagonal_(0.0)
    sim_st.fill_diagonal_(0.0)

    cand_mask = torch.triu((sim_exp >= 0.86) | (sim_st >= 0.92), diagonal=1)
    pairs_ij = torch.nonzero(cand_mask, as_tuple=False).cpu().numpy()

    high_conf = []
    used_dups: Set[int] = set()

    # Skorla ve sırala
    raw_cands = []
    for ii, jj in pairs_ij:
        a = meta[ii]
        b = meta[jj]
        # Daha çok yarışı olanı keeper yap
        if (a[3], a[4]) < (b[3], b[4]):
            a, b = b, a
        kid_a, raw_a, il_a, yrc_a, spc_a, exp_a, st_a, sch_a, sub_a = a
        kid_b, raw_b, il_b, yrc_b, spc_b, exp_b, st_b, sch_b, sub_b = b

        if sch_a != sch_b and (sch_a or sch_b):
            continue
        if sub_a != sub_b:
            continue
        if il_a and il_b and il_a != il_b:
            continue
        if (sch_a or sch_b) and (il_a != il_b) and len(kl_athletes[kid_a] & kl_athletes[kid_b]) == 0:
            continue
        if "ferdi" in exp_a or "ferdi" in exp_b:
            continue

        ce = float(sim_exp[ii, jj].item())
        cs = float(sim_st[ii, jj].item())
        fz = fuzz.ratio(exp_a, exp_b) / 100.0
        fz_st = fuzz.ratio(st_a, st_b) / 100.0
        shared_sp = len(kl_athletes[kid_a] & kl_athletes[kid_b])

        # Yüksek güven kriteri:
        # 1) Genişletilmiş/kök tam eşleşme (ör. 'Kulubi' vs 'Kulübü', 'Der' vs 'Derneği')
        # 2) Ya da ortak sporcu + yüksek kök/tam benzerlik
        is_high = False
        if exp_a == exp_b or (st_a == st_b and ce >= 0.88):
            is_high = True
        elif shared_sp >= 1 and fz_st >= 0.90 and fz >= 0.86:
            is_high = True
        elif fz >= 0.93 and ce >= 0.92 and (il_a == il_b or il_b is None):
            is_high = True

        if is_high:
            comp = 0.45 * ce + 0.35 * fz + 0.20 * fz_st + (0.05 if shared_sp > 0 else 0.0)
            raw_cands.append((comp, (kid_a, raw_a, il_a, yrc_a, spc_a), (kid_b, raw_b, il_b, yrc_b, spc_b), ce, cs, fz, shared_sp))

    raw_cands.sort(key=lambda x: -x[0])
    for comp, ka, kb, ce, cs, fz, ssp in raw_cands:
        if kb[0] in used_dups or ka[0] in used_dups:
            continue
        used_dups.add(kb[0])
        high_conf.append({
            "keeper": list(ka), "dup": list(kb),
            "cos_exp": round(ce, 4), "cos_stem": round(cs, 4),
            "fuzz": round(fz, 4), "shared_athletes": ssp, "score": round(comp, 4),
        })

    REPORT_PATH.write_text(json.dumps({"elapsed_sec": round(time.time() - t0, 2), "count": len(high_conf), "sample": high_conf[:50]}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[APPLY={args.apply}] Sure={time.time()-t0:.2f}s | Yuksek guvenli kulup birlestirme adayi: {len(high_conf)}")
    for r in high_conf[:25]:
        print(f"  [{r['score']:.3f} ce={r['cos_exp']:.3f} sp={r['shared_athletes']}] KEEP {r['keeper']} <- {r['dup']}")

    if not args.apply or not high_conf:
        conn.close()
        return 0

    for r in high_conf:
        kid, did = r["keeper"][0], r["dup"][0]
        k_raw, k_il = r["keeper"][1], r["keeper"][2]
        d_raw, d_il = r["dup"][1], r["dup"][2]
        cur.execute("UPDATE yaris_sonuclari SET kulup_id=? WHERE kulup_id=?", (kid, did))
        cur.execute("UPDATE sporcular SET birincil_kulup_id=? WHERE birincil_kulup_id=?", (kid, did))
        cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id=?", (did,))
        cur.execute("DELETE FROM kulupler WHERE id=?", (did,))
        # Eğer dup adı daha tam (kesilmemiş) ise adını ve eksik ilini keeper'a aktar
        if expand_club(k_raw) == expand_club(d_raw) and len(d_raw) > len(k_raw) and not re.search(r"\b(?:S\.?K\.?|O\.?O\.?|İ\.?O\.?)$", d_raw, re.I):
            try:
                cur.execute("UPDATE kulupler SET kulup_adi=? WHERE id=?", (d_raw, kid))
            except sqlite3.IntegrityError:
                pass
        if not k_il and d_il:
            cur.execute("UPDATE kulupler SET il=? WHERE id=?", (d_il, kid))

    cur.execute(
        "UPDATE kulupler SET toplam_yaris_sayisi=COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id=kulupler.id), 0), "
        "toplam_sporcu_sayisi=COALESCE((SELECT COUNT(DISTINCT y.sporcu_id) FROM yaris_sonuclari y WHERE y.kulup_id=kulupler.id), 0)"
    )
    conn.commit()
    ic = cur.execute("PRAGMA integrity_check").fetchall()
    conn.close()
    print(f"[OK] {len(high_conf)} kulup birlestirildi | integrity_check={ic}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
