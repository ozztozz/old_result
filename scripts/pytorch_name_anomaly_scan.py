# -*- coding: utf-8 -*-
"""
pytorch_name_anomaly_scan.py
============================
RTX 5070 GPU üzerinde PyTorch Otokodlayıcı (Character N-gram TF-IDF + yapısal özellikler)
eğiterek 83.226 sporcu adı içindeki isim dışı / bozuk / OCR hatalı kayıtları tespit eder.
"""

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr
from yuzme_projesi.sonuclar.ml_parser.tfidf_utils import CharNgramTfidf

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"
REPORT_PATH = BASE_DIR / "downloads" / "pytorch_name_anomalies.json"

VOWELS = set("aeıioöuüAEIİOÖUÜ")


class NameAutoencoder(nn.Module):
    def __init__(self, in_dim: int):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, 128),
            nn.ReLU(),
            nn.Linear(128, 24),
            nn.ReLU(),
            nn.Linear(24, 128),
            nn.ReLU(),
            nn.Linear(128, in_dim),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


def struct_features(name: str) -> list:
    s = name.strip()
    n = max(len(s), 1)
    words = s.split()
    nw = len(words)
    upper = sum(1 for c in s if c.isupper()) / n
    lower = sum(1 for c in s if c.islower()) / n
    digit = sum(1 for c in s if c.isdigit()) / n
    punct = sum(1 for c in s if not c.isalnum() and not c.isspace()) / n
    vowel = sum(1 for c in s if c in VOWELS) / n
    min_wl = min((len(w) for w in words), default=0) / 10.0
    max_wl = max((len(w) for w in words), default=0) / 15.0
    has_club = 1.0 if re.search(r"\b(kulübü|kulubu|kulub|okul|lise|kolej|belediye|üniversite|vakfı|takım|s\.k)\b", s, re.I) else 0.0
    return [n / 30.0, nw / 4.0, upper, lower, digit, punct, vowel, min_wl, max_wl, has_club]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    args = ap.parse_args()

    t0 = time.time()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"PyTorch Device: {device}")

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    rows = conn.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, toplam_yaris_sayisi
        FROM sporcular
        WHERE sporcu_adi NOT LIKE 'Maskeli%'
        """
    ).fetchall()
    conn.close()

    norms = [normalize_tr(r[1] or "") for r in rows]
    vec = CharNgramTfidf(ngram_range=(2, 4), max_features=512, min_df=5).fit(norms)
    X_txt = vec.transform(norms)
    X_st = np.array([struct_features(r[1] or "") for r in rows], dtype=np.float32)
    X_all = np.hstack([X_txt, X_st]).astype(np.float32)

    # Temiz eğitim alt kümesi: >=5 yarış, 2-4 kelime, rakam/noktalama yok, 7..32 karakter
    train_mask = np.array([
        (r[4] >= 5 and r[2] is not None and r[3] in ("ERKEK", "KADIN")
         and 2 <= len((r[1] or "").split()) <= 4 and 7 <= len((r[1] or "").strip()) <= 32
         and not re.search(r"[\d/:()\"]", r[1] or ""))
        for r in rows
    ])

    X_train = torch.from_numpy(X_all[train_mask]).to(device)
    X_eval = torch.from_numpy(X_all).to(device)

    model = NameAutoencoder(X_all.shape[1]).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=1e-4)
    loss_fn = nn.MSELoss()

    n_tr = len(X_train)
    model.train()
    for _ in range(15):
        perm = torch.randperm(n_tr, device=device)
        for i in range(0, n_tr, 2048):
            xb = X_train[perm[i : i + 2048]]
            opt.zero_grad()
            loss = loss_fn(model(xb), xb)
            loss.backward()
            opt.step()

    model.eval()
    with torch.no_grad():
        errs = []
        for i in range(0, len(X_eval), 8192):
            xb = X_eval[i : i + 8192]
            recon = model(xb)
            # Yapısal özelliklere ekstra ağırlık
            diff = recon - xb
            e = (diff[:, :512].pow(2).mean(dim=1) * 10.0 + diff[:, 512:].pow(2).mean(dim=1)).cpu().numpy()
            errs.append(e)
        scores = np.concatenate(errs)

    top_idx = np.argsort(-scores)
    top_anomalies = []
    for idx in top_idx[:100]:
        sid, sname, dy, cins, cnt = rows[int(idx)]
        top_anomalies.append({
            "id": sid, "sporcu_adi": sname, "dogum_yili": dy,
            "cinsiyet": cins, "yaris_sayisi": cnt,
            "score": round(float(scores[int(idx)]), 4),
        })

    # Skor dağılımı özeti
    p99 = float(np.percentile(scores, 99))
    p999 = float(np.percentile(scores, 99.9))
    REPORT_PATH.write_text(
        json.dumps({"elapsed_sec": round(time.time() - t0, 2), "total": len(rows), "train_clean": int(n_tr), "p99": round(p99, 4), "p999": round(p999, 4), "top_100": top_anomalies}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"Sure: {time.time()-t0:.2f}s | Toplam: {len(rows)} | Temiz egitim seti: {n_tr} | p99={p99:.4f}, p99.9={p999:.4f}")
    print("\n=== En Anomalik 30 Sporcu Adi ===")
    for a in top_anomalies[:30]:
        print(f"  [score={a['score']:.4f}] id={a['id']} {a['sporcu_adi']!r} (dy={a['dogum_yili']}, cins={a['cinsiyet']}, yaris={a['yaris_sayisi']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
