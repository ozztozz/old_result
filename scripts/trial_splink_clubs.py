# -*- coding: utf-8 -*-
"""
trial_splink_clubs.py
=====================
1. Splink (DuckDBAPI) ile kulupler tablosunda Fellegi-Sunter olasılıksal
   kulüp tekilleştirme taraması.
2. PyTorch Autoencoder ile kulupler tablosunda isim anomalisi taraması.
"""

import argparse
import re
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, Set

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from rapidfuzz import fuzz
from splink import DuckDBAPI, Linker, SettingsCreator, block_on
import splink.comparison_library as cl

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.pytorch_club_resolution import club_stem, expand_club, school_type, RE_SUBTEAM
from yuzme_projesi.sonuclar.ml_parser.tfidf_utils import CharNgramTfidf

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"


class ClubAutoencoder(nn.Module):
    def __init__(self, in_dim: int):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, 64), nn.ReLU(),
            nn.Linear(64, 16), nn.ReLU(),
            nn.Linear(16, 64), nn.ReLU(),
            nn.Linear(64, in_dim),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


BOILERPLATE_TOKENS = {
    "ozel", "anadolu", "fen", "lise", "lisesi", "lises", "ortaokul", "ortaokulu",
    "ilkokul", "ilkokulu", "kolej", "koleji", "okullari", "okulu", "okul", "oki",
    "egitim", "kurumlari", "kurumu", "genclik", "ve", "spor", "kulubu", "kulub",
    "yuzme", "dernegi", "belediyesi", "belediyespor", "belediye", "il", "ilce",
    "mudurlugu", "mudurlug", "k", "yk", "sk", "gsk", "ysk", "kt",
}


def strict_school_type(exp: str) -> str:
    if "ilkokul" in exp:
        return "ILK"
    if "ortaokul" in exp:
        return "ORTA"
    if "fen lise" in exp:
        return "FEN_LISE"
    if "anadolu lise" in exp:
        return "ANADOLU_LISE"
    if "imam hatip" in exp:
        return "IMAM_HATIP"
    if "spor lise" in exp:
        return "SPOR_LISE"
    if "mesleki" in exp:
        return "MTAL"
    if "lise" in exp:
        return "LISE"
    return ""


def core_tokens(exp: str) -> list:
    toks = [t for t in re.findall(r"[a-z0-9]+", exp) if t not in BOILERPLATE_TOKENS]
    return toks


def tokens_compatible(exp_l: str, exp_r: str) -> bool:
    cl_toks = core_tokens(exp_l)
    cr_toks = core_tokens(exp_r)
    if not cl_toks or not cr_toks:
        return False
    cl_str = " ".join(cl_toks)
    cr_str = " ".join(cr_toks)
    if fuzz.ratio(cl_str, cr_str) < 85.0 and not (cl_str.startswith(cr_str) or cr_str.startswith(cl_str)):
        return False
    if len(cl_toks) == len(cr_toks):
        for tl, tr in zip(cl_toks, cr_toks):
            if tl == tr:
                continue
            if tl.startswith(tr) or tr.startswith(tl):
                continue
            if fuzz.ratio(tl, tr) < 82.0:
                return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    conn = sqlite3.connect(args.db, timeout=120)
    cur = conn.cursor()

    kl_athletes: Dict[int, Set[int]] = defaultdict(set)
    for kid, sid in cur.execute(
        "SELECT kulup_id, sporcu_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND sporcu_id IS NOT NULL"
    ).fetchall():
        kl_athletes[kid].add(sid)

    rows = cur.execute(
        "SELECT id, kulup_adi, il, toplam_yaris_sayisi, toplam_sporcu_sayisi FROM kulupler WHERE kulup_adi IS NOT NULL"
    ).fetchall()

    kl_meta = {}
    sp_rows = []
    for kid, kname, il, yrc, spc in rows:
        exp = expand_club(kname)
        st = club_stem(exp) or exp
        m_sub = RE_SUBTEAM.search(kname.strip())
        sub = m_sub.group(1) if m_sub else ""
        sch = strict_school_type(exp)
        kl_meta[kid] = (kname, il, yrc, spc, exp, st, sch, sub)
        if len(exp) >= 4 and "ferdi" not in exp:
            sp_rows.append({
                "unique_id": kid, "raw_name": kname, "exp": exp, "stem": st,
                "stem_prefix": st[:4], "il": il, "sch": sch, "sub": sub, "yrc": yrc,
            })

    df = pd.DataFrame(sp_rows)
    settings = SettingsCreator(
        link_type="dedupe_only",
        comparisons=[
            cl.JaroWinklerAtThresholds("exp", [0.94, 0.87]),
            cl.JaroWinklerAtThresholds("stem", [0.94, 0.87]),
            cl.ExactMatch("il"),
            cl.ExactMatch("sch"),
            cl.ExactMatch("sub"),
        ],
        blocking_rules_to_generate_predictions=[
            block_on("stem_prefix", "sch", "sub"),
        ],
        additional_columns_to_retain=["raw_name", "yrc"],
    )
    db_api = DuckDBAPI()
    linker = Linker(db_api.register(df), settings, log_level="ERROR")
    linker.training.estimate_u_using_random_sampling(max_pairs=1e6)
    linker.training.estimate_parameters_using_expectation_maximisation(block_on("stem_prefix", "sch", "sub"))
    preds = linker.inference.predict(threshold_match_probability=0.95).as_pandas_dataframe()

    parent_map: Dict[int, int] = {}

    def find_root(x: int) -> int:
        while x in parent_map and parent_map[x] != x:
            x = parent_map[x]
        return x

    merges = []
    for _, r in preds.sort_values("match_probability", ascending=False).iterrows():
        id_l, id_r = int(r["unique_id_l"]), int(r["unique_id_r"])
        rl, rr = find_root(id_l), find_root(id_r)
        if rl == rr:
            continue
        ml, mr = kl_meta[rl], kl_meta[rr]
        if ml[6] != mr[6] or ml[7] != mr[7]:
            continue
        if ml[1] and mr[1] and ml[1] != mr[1]:
            continue
        shared = len(kl_athletes[rl] & kl_athletes[rr])
        if (ml[6] or mr[6]) and ml[1] != mr[1] and shared == 0:
            continue
        if fuzz.ratio(ml[5], mr[5]) < 90.0:
            continue
        if not tokens_compatible(ml[4], mr[4]):
            continue
        if (mr[2], mr[3]) > (ml[2], ml[3]):
            rl, rr = rr, rl
            ml, mr = mr, ml
        parent_map[rr] = rl
        merges.append((rl, rr, float(r["match_probability"]), ml[0], mr[0], ml[1], mr[1], shared))

    print(f"=== 1. SPLINK KULUPLER ({time.time()-t0:.2f}s) | Aday (p>=0.95): {len(merges)} ===")
    for rl, rr, pr, nml, nmr, ill, ilr, sh in merges[:20]:
        print(f"  [p={pr:.4f} sp={sh}] KEEP {rl}:{nml!r}({ill}) <- {rr}:{nmr!r}({ilr})")

    # --- 2. PYTORCH KULUP ANOMALI TARAMASI ---
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    exps_all = [kl_meta[r[0]][4] for r in rows]
    vec = CharNgramTfidf(ngram_range=(2, 4), max_features=384, min_df=3).fit(exps_all)
    X_txt = vec.transform(exps_all)
    X_st = np.array([
        [len(r[1]) / 50.0, len(r[1].split()) / 6.0,
         sum(c.isdigit() for c in r[1]) / max(len(r[1]), 1),
         sum(not c.isalnum() and not c.isspace() for c in r[1]) / max(len(r[1]), 1)]
        for r in rows
    ], dtype=np.float32)
    X_all = np.hstack([X_txt, X_st]).astype(np.float32)
    tr_mask = np.array([r[4] >= 5 and r[3] >= 15 for r in rows])

    X_tr = torch.from_numpy(X_all[tr_mask]).to(device)
    X_ev = torch.from_numpy(X_all).to(device)
    model = ClubAutoencoder(X_all.shape[1]).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=2e-3)
    loss_fn = nn.MSELoss()
    model.train()
    for _ in range(15):
        perm = torch.randperm(len(X_tr), device=device)
        for i in range(0, len(X_tr), 512):
            xb = X_tr[perm[i : i + 512]]
            opt.zero_grad()
            loss = loss_fn(model(xb), xb)
            loss.backward()
            opt.step()
    model.eval()
    with torch.no_grad():
        errs = (model(X_ev) - X_ev).pow(2).mean(dim=1).cpu().numpy()

    print("\n=== 2. PYTORCH KULUP ANOMALILERI (Top 50) ===")
    for idx in np.argsort(-errs)[:50]:
        r = rows[int(idx)]
        print(f"  [score={errs[int(idx)]:.4f}] id={r[0]} {r[1]!r} (il={r[2]}, sp={r[4]}, yaris={r[3]})")

    junk_ids = []
    for kid, kname, il, yrc, spc in rows:
        s = (kname or "").strip()
        if (
            re.match(r"^0\.00\b", s)
            or re.search(r"\b0\.00$", s)
            or re.match(r"^S\d{1,2}$", s, re.I)
            or re.search(r"(?:dönüşüne|pozisyonuna|geçtiğinden|dokunmadığından|hatalı çıkış|erken çıkış|50m:|100m:|200m:|^metre$)", s, re.I)
            or s == "y"
        ):
            junk_ids.append((kid, s))

    print(f"\n=== 3. TEMIZLENECEK COP KULUP KAYITLARI: {len(junk_ids)} ===")
    for kid, s in junk_ids[:15]:
        print(f"  JUNK id={kid} {s!r}")

    if args.apply:
        if merges:
            for rl, rr, _, _, _, _, _, _ in merges:
                cur.execute("UPDATE yaris_sonuclari SET kulup_id=? WHERE kulup_id=?", (rl, rr))
                cur.execute("UPDATE sporcular SET birincil_kulup_id=? WHERE birincil_kulup_id=?", (rl, rr))
                cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id=?", (rr,))
                cur.execute("DELETE FROM kulupler WHERE id=?", (rr,))
        # Merge age-glued '16V.A.M.O.S' -> 'V.A.M.O.S' if both still exist
        v_keep = cur.execute("SELECT id FROM kulupler WHERE kulup_adi='V.A.M.O.S'").fetchone()
        v_drop = cur.execute("SELECT id FROM kulupler WHERE kulup_adi='16V.A.M.O.S'").fetchone()
        extra_merged = 0
        if v_keep and v_drop:
            cur.execute("UPDATE yaris_sonuclari SET kulup_id=? WHERE kulup_id=?", (v_keep[0], v_drop[0]))
            cur.execute("UPDATE sporcular SET birincil_kulup_id=? WHERE birincil_kulup_id=?", (v_keep[0], v_drop[0]))
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id=?", (v_drop[0],))
            cur.execute("DELETE FROM kulupler WHERE id=?", (v_drop[0],))
            extra_merged = 1
        # Null out junk club references while preserving yaris_sonuclari
        for kid, _ in junk_ids:
            cur.execute("UPDATE yaris_sonuclari SET kulup_id=NULL WHERE kulup_id=?", (kid,))
            cur.execute("UPDATE sporcular SET birincil_kulup_id=NULL WHERE birincil_kulup_id=?", (kid,))
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id=?", (kid,))
            cur.execute("DELETE FROM kulupler WHERE id=?", (kid,))
        cur.execute(
            "UPDATE kulupler SET toplam_yaris_sayisi=COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id=kulupler.id), 0), "
            "toplam_sporcu_sayisi=COALESCE((SELECT COUNT(DISTINCT y.sporcu_id) FROM yaris_sonuclari y WHERE y.kulup_id=kulupler.id), 0)"
        )
        conn.commit()
        ic = cur.execute("PRAGMA integrity_check").fetchall()
        tot_kl = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        tot_yr = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari").fetchone()[0]
        print(f"\n[OK] {len(merges) + extra_merged} kulup birlestirildi, {len(junk_ids)} cop kulup temizlendi.")
        print(f"[DB] integrity_check={ic}, kulupler={tot_kl}, yaris_sonuclari={tot_yr}")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
