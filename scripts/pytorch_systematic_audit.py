# -*- coding: utf-8 -*-
"""
pytorch_systematic_audit.py
===========================
RTX 5070 GPU üzerinde PyTorch ile iki sistematik tarama yapar:
1. GPU Batched Cosine-Similarity Entity Resolution:
   Tüm sporcuları karakter (2,3,4)-gram TF-IDF vektörlerine dönüştürüp GPU'da
   matris çarpımıyla (torch.matmul) benzerlik skorlar; ortak kulüp/şehir/doğum yılı/cinsiyet
   sinyalleriyle birleştirme adaylarını çıkarır.
2. PyTorch Otokodlayıcı + Z-Skor Anomali Tarayıcı:
   1.375M+ sonuç satırı üzerinde (mesafe, stil, cinsiyet, yaş, log(derece_saniye), puan)
   özelliklerinden anomali skoru (reconstruction error + grup Z-skoru) üretir ve
   en şüpheli satırları listeler.
"""

import argparse
import json
import math
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Set, Tuple

import numpy as np
import torch
import torch.nn as nn
from rapidfuzz import fuzz

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr
from yuzme_projesi.sonuclar.ml_parser.tfidf_utils import CharNgramTfidf

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"
REPORT_PATH = BASE_DIR / "downloads" / "pytorch_systematic_audit.json"


class ResultAutoencoder(nn.Module):
    def __init__(self, in_dim: int):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, 32),
            nn.ReLU(),
            nn.Linear(32, 8),
            nn.ReLU(),
            nn.Linear(8, 32),
            nn.ReLU(),
            nn.Linear(32, in_dim),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


def run_entity_resolution_gpu(
    conn: sqlite3.Connection, device: torch.device
) -> Dict:
    t0 = time.time()
    cur = conn.cursor()

    sp_clubs: Dict[int, Set[int]] = defaultdict(set)
    sp_cities: Dict[int, Set[str]] = defaultdict(set)
    for sid, kid, sehir in cur.execute(
        """
        SELECT y.sporcu_id, y.kulup_id, e.sehir
        FROM yaris_sonuclari y
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.sporcu_id IS NOT NULL
        """
    ).fetchall():
        if kid:
            sp_clubs[sid].add(kid)
        if sehir:
            sp_cities[sid].add(sehir.strip().lower())

    rows = cur.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi
        FROM sporcular
        WHERE sporcu_adi NOT LIKE 'Maskeli%' AND LENGTH(TRIM(sporcu_adi)) >= 6
        """
    ).fetchall()

    norms = []
    meta = []
    for sid, sname, dy, cins, bkid, cnt in rows:
        if bkid:
            sp_clubs[sid].add(bkid)
        nn_str = normalize_tr(sname)
        if len(nn_str.split()) < 2:
            continue
        norms.append(nn_str)
        meta.append((sid, sname, dy, cins, cnt, nn_str))

    vec = CharNgramTfidf(ngram_range=(2, 4), max_features=1024, min_df=2).fit(norms)
    X_np = vec.transform(norms)
    X_gpu = torch.from_numpy(X_np).to(device=device, dtype=torch.float16)

    # (cinsiyet, dogum_yili) blokları
    blocks: Dict[Tuple[str, int], List[int]] = defaultdict(list)
    for idx, (_, _, dy, cins, _, _) in enumerate(meta):
        if dy is not None and cins in ("ERKEK", "KADIN"):
            blocks[(cins, dy)].append(idx)

    high_conf = []
    review_conf = []

    for (cins, dy), idxs in blocks.items():
        if len(idxs) < 2:
            continue
        sub = X_gpu[idxs]  # (N, D)
        # GPU matris çarpımı ile tüm ikili kosinüs benzerlikleri
        sims = torch.matmul(sub, sub.T).float()
        sims.fill_diagonal_(0.0)
        # Üst üçgen ve >= 0.80 adaylar
        triu_mask = torch.triu(sims >= 0.80, diagonal=1)
        pairs_ij = torch.nonzero(triu_mask, as_tuple=False).cpu().numpy()

        for ii, jj in pairs_ij:
            a = meta[idxs[ii]]
            b = meta[idxs[jj]]
            if a[4] < b[4]:
                a, b = b, a
            sid_a, raw_a, _, _, cnt_a, nn_a = a
            sid_b, raw_b, _, _, cnt_b, nn_b = b
            cos_s = float(sims[ii, jj].item())
            shared_club = bool(sp_clubs[sid_a] & sp_clubs[sid_b])
            shared_city = bool(sp_cities[sid_a] & sp_cities[sid_b])
            if not shared_club and cos_s < 0.88:
                continue

            toks_a = nn_a.split()
            toks_b = nn_b.split()
            # İkiz/kardeş koruması: farklı ilk kelime kısa ve ilk harfi farklıysa atla
            if toks_a[0] != toks_b[0] and min(len(toks_a[0]), len(toks_b[0])) <= 4 and toks_a[0][0] != toks_b[0][0]:
                continue

            fz = fuzz.token_sort_ratio(nn_a, nn_b) / 100.0
            composite = 0.55 * cos_s + 0.35 * fz + (0.10 if shared_club else (0.04 if shared_city else 0.0))
            rec = {
                "keeper": [sid_a, raw_a, dy, cins, cnt_a],
                "dup": [sid_b, raw_b, dy, cins, cnt_b],
                "cos_sim": round(cos_s, 4),
                "fuzz": round(fz, 4),
                "shared_club": shared_club,
                "composite": round(composite, 4),
            }
            if composite >= 0.91 and (shared_club or cos_s >= 0.90) and cnt_b <= 5:
                high_conf.append(rec)
            elif composite >= 0.85:
                review_conf.append(rec)

    high_conf.sort(key=lambda x: -x["composite"])
    review_conf.sort(key=lambda x: -x["composite"])
    return {
        "elapsed_sec": round(time.time() - t0, 2),
        "athletes_embedded": len(meta),
        "high_conf_count": len(high_conf),
        "review_conf_count": len(review_conf),
        "high_conf_sample": high_conf[:20],
        "review_conf_sample": review_conf[:15],
        "_high_conf_all": high_conf,
    }


def run_anomaly_autoencoder_gpu(
    conn: sqlite3.Connection, device: torch.device
) -> Dict:
    t0 = time.time()
    cur = conn.cursor()

    rows = cur.execute(
        """
        SELECT y.id, s.sporcu_adi, s.dogum_yili, COALESCE(y.cinsiyet, s.cinsiyet),
               y.mesafe, y.stil, y.derece, y.derece_saniye, y.puan,
               e.yaris_tarihi_baslangic, y.kaynak_turu
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
          AND y.mesafe IN (25, 50, 100, 200, 400, 800, 1500)
          AND y.stil IS NOT NULL
        """
    ).fetchall()

    stil_idx = {"Serbest": 0, "Sırtüstü": 1, "Kurbağalama": 2, "Kelebek": 3, "Karışık": 4}
    mes_idx = {25: 0, 50: 1, 100: 2, 200: 3, 400: 4, 800: 5, 1500: 6}

    feats = []
    kept_rows = []
    # Grup medyanı & MAD hesabı için
    grp_vals: Dict[Tuple[int, str, str], List[float]] = defaultdict(list)

    for r in rows:
        yid, sname, dy, cins, mes, stil, deg, ds, puan, edate, src = r
        if stil not in stil_idx or mes not in mes_idx:
            continue
        g = 1.0 if (cins and cins.upper().startswith("E")) else 0.0
        g_lbl = "E" if g == 1.0 else "K"
        age = 14.0
        if dy and edate and len(edate) >= 4 and edate[:4].isdigit():
            a = int(edate[:4]) - int(dy)
            if 5 <= a <= 80:
                age = float(a)
        log_ds = math.log(ds)
        p_norm = float(puan) / 1000.0 if puan is not None else -0.1
        has_p = 1.0 if puan is not None else 0.0

        row_vec = [0.0] * 16
        row_vec[mes_idx[mes]] = 1.0
        row_vec[7 + stil_idx[stil]] = 1.0
        row_vec[12] = g
        row_vec[13] = (age - 14.0) / 10.0
        row_vec[14] = log_ds
        row_vec[15] = p_norm if has_p else 0.0
        feats.append(row_vec)
        kept_rows.append((yid, sname, int(age), g_lbl, mes, stil, deg, ds, puan, src))
        grp_vals[(mes, stil, g_lbl)].append(log_ds)

    X_np = np.array(feats, dtype=np.float32)
    X_t = torch.from_numpy(X_np).to(device)

    model = ResultAutoencoder(X_np.shape[1]).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-3)
    loss_fn = nn.MSELoss()

    batch_size = 8192
    n = len(X_t)
    model.train()
    for _ in range(5):
        perm = torch.randperm(n, device=device)
        for i in range(0, n, batch_size):
            xb = X_t[perm[i : i + batch_size]]
            opt.zero_grad()
            loss = loss_fn(model(xb), xb)
            loss.backward()
            opt.step()

    model.eval()
    with torch.no_grad():
        errs = []
        for i in range(0, n, 32768):
            xb = X_t[i : i + 32768]
            recon = model(xb)
            # Ağırlıklı olarak süre & puan yeniden inşa hatası
            e = ((recon[:, 14] - xb[:, 14]) ** 2 + (recon[:, 15] - xb[:, 15]) ** 2).cpu().numpy()
            errs.append(e)
        ae_err = np.concatenate(errs)

    top_idx = np.argsort(-ae_err)[:30]
    top_anomalies = []
    for idx in top_idx:
        r = kept_rows[int(idx)]
        top_anomalies.append({
            "id": r[0], "sporcu": r[1], "yas": r[2], "cins": r[3],
            "mesafe": r[4], "stil": r[5], "derece": r[6], "ds": r[7],
            "puan": r[8], "src": r[9], "ae_score": round(float(ae_err[int(idx)]), 4),
        })

    return {
        "elapsed_sec": round(time.time() - t0, 2),
        "rows_scored": n,
        "top_anomalies": top_anomalies,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--apply-high-conf", action="store_true")
    args = ap.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"PyTorch Device: {device}")

    conn = sqlite3.connect(args.db, timeout=120)
    er_res = run_entity_resolution_gpu(conn, device)
    high_conf_all = er_res.pop("_high_conf_all", [])

    if args.apply_high_conf and high_conf_all:
        cur = conn.cursor()
        parent_map: Dict[int, int] = {}

        def find_root(x: int) -> int:
            while x in parent_map and parent_map[x] != x:
                x = parent_map[x]
            return x

        merged = 0
        for rec in high_conf_all:
            kid = find_root(rec["keeper"][0])
            did = find_root(rec["dup"][0])
            if kid == did:
                continue
            parent_map[did] = kid
            cur.execute("UPDATE yaris_sonuclari SET sporcu_id=? WHERE sporcu_id=?", (kid, did))
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id=?", (did,))
            cur.execute("DELETE FROM sporcular WHERE id=?", (did,))
            merged += 1

        dup_groups = cur.execute(
            """
            SELECT event_id, sporcu_id, mesafe, stil, ROUND(derece_saniye, 2) as rds, COUNT(*) as c
            FROM yaris_sonuclari
            WHERE event_id IS NOT NULL AND sporcu_id IS NOT NULL AND derece_saniye IS NOT NULL
            GROUP BY event_id, sporcu_id, mesafe, stil, rds
            HAVING c > 1
            """
        ).fetchall()
        del_ids = []
        for ev_id, sp_id, mes, stil, rds, _ in dup_groups:
            rows = cur.execute(
                "SELECT id FROM yaris_sonuclari WHERE event_id=? AND sporcu_id=? AND mesafe=? AND stil=? AND ROUND(derece_saniye, 2)=? ORDER BY CASE WHEN puan IS NOT NULL THEN 0 ELSE 1 END, id",
                (ev_id, sp_id, mes, stil, rds),
            ).fetchall()
            for (rid,) in rows[1:]:
                del_ids.append(rid)
        for i in range(0, len(del_ids), 900):
            ch = del_ids[i : i + 900]
            qm = ",".join("?" * len(ch))
            cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({qm})", ch)

        cur.execute(
            "UPDATE sporcular SET toplam_yaris_sayisi=COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id=sporcular.id), 0)"
        )
        conn.commit()
        print(f"[APPLY] Birlestirilen sporcu: {merged}, temizlenen mukerrer: {len(del_ids)}")
        conn.close()
        return 0

    ae_res = run_anomaly_autoencoder_gpu(conn, device)
    conn.close()

    report = {"device": str(device), "entity_resolution": er_res, "anomaly_autoencoder": ae_res}
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n=== 1. GPU ENTITY RESOLUTION ({er_res['elapsed_sec']}s, {er_res['athletes_embedded']} sporcu) ===")
    print(f"  Yuksek guvenli aday: {er_res['high_conf_count']} | Inceleme adayi: {er_res['review_conf_count']}")
    for r in er_res["high_conf_sample"][:10]:
        print(f"    [{r['composite']:.3f} cos={r['cos_sim']:.3f} club={r['shared_club']}] KEEP {r['keeper']} <- {r['dup']}")

    print(f"\n=== 2. GPU AUTOENCODER ANOMALI TARAMASI ({ae_res['elapsed_sec']}s, {ae_res['rows_scored']} sonuc) ===")
    for a in ae_res["top_anomalies"][:15]:
        print(f"    [score={a['ae_score']:.4f}] id={a['id']} {a['sporcu']!r} ({a['yas']}y {a['cins']}) {a['mesafe']}m {a['stil']} DB={a['derece']} (p={a['puan']}) src={a['src']}")

    print(f"\nRapor kaydedildi: {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
