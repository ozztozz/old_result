# -*- coding: utf-8 -*-
"""
line_classifier.py
==================
Katman 2: PyTorch tabanlı hibrit (TF-IDF karakter n-gram + geometrik/sözlüksel özellikler)
PDF satır sınıflandırıcısı.

Sınıflar:
- RESULT_ROW     : Bireysel yarış sonucu satırı (dereceli veya DSQ/DNS/DNF/EXH)
- SPLIT_ROW      : Ara derece satırı (50m: 32.10  100m: 1:08.45 ...)
- RACE_HEADER    : Yarış başlığı (Yarış 1, Kızlar, 100m Serbest, 11-12 yaş ...)
- TABLE_HEADER   : Tablo sütun başlığı (Sıra | YB | Sporcu | Kulüp | Derece | Puan)
- TEAM_RANK_ROW  : Takım puanlaması satırı (1. (Tk) Enka Spor Kulübü 1250)
- EVENT_META     : Müsabaka üst bilgisi (müsabaka adı, şehir, tarih, seans)
- NOISE          : Sayfa alt/üst bilgisi, dipnot, boş/önemsiz satır
"""

import json
import random
import re
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import pymupdf
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset

from .layout_extractor import (
    RE_DIST,
    RE_FOOTER_KW,
    RE_RACE_KW,
    RE_RANK_START,
    RE_SPLIT_START,
    RE_STATUS_KW,
    RE_TABLE_HDR_KW,
    RE_TEAM_KW,
    RE_TIME,
    RE_YEAR,
    VisualLine,
    extract_visual_lines,
    features_from_visual_line,
    line_features_from_text_and_geom,
)
from .tfidf_utils import CharNgramTfidf

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
MODEL_PATH = Path(__file__).resolve().parent / "models" / "line_classifier.pt"

NUMERIC_COLS = [
    "x_min_norm",
    "x_max_norm",
    "width_norm",
    "y_norm",
    "height_pt",
    "col_gaps",
    "length",
    "n_tokens",
    "alpha_ratio",
    "upper_ratio",
    "digit_ratio",
    "time_count",
    "has_year",
    "has_age_tok",
    "starts_rank",
    "starts_split",
    "has_status_kw",
    "race_kw_count",
    "has_dist_kw",
    "table_hdr_kw_count",
    "has_footer_kw",
    "has_team_kw",
    "has_relay_kw",
    "ends_with_int",
    "ends_with_time",
]

RE_DATE_LINE = re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-](?:19|20)\d{2}\b")
RE_TEAM_ROW = re.compile(r"^\s*\d{1,3}\.?\s*\(Tk\)|^\s*\d{1,3}\.?\s+TK\.", re.I)


class LineClassifierNet(nn.Module):
    def __init__(self, in_dim: int, num_classes: int):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, 128),
            nn.ReLU(),
            nn.Dropout(0.15),
            nn.Linear(128, 64),
            nn.ReLU(),
            nn.Linear(64, num_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


def _silver_label_visual_line(vl: VisualLine) -> Optional[str]:
    """Eğitim seti oluşturmak için yüksek kesinlikli zayıf denetim (weak supervision) etiketleyicisi."""
    t = vl.compact_text
    if not t or len(t) < 2:
        return "NOISE"

    if RE_FOOTER_KW.search(t) or re.match(r"^(?:Sonuçlar|Puanlar:|FINA\s+\d{4}|Toplam|Resmi\s+Olmayan)", t, re.I):
        return "NOISE"

    if RE_SPLIT_START.match(t):
        return "SPLIT_ROW"

    if RE_TEAM_ROW.match(t) or (RE_TEAM_KW.search(t) and not RE_TIME.search(t)):
        return "TEAM_RANK_ROW"

    hdr_hits = len(RE_TABLE_HDR_KW.findall(t))
    if hdr_hits >= 3 and not RE_TIME.search(t) and not RE_RANK_START.match(t):
        return "TABLE_HEADER"

    if not RE_TIME.search(t) and not RE_STATUS_KW.search(t):
        has_race = len(RE_RACE_KW.findall(t)) >= 1
        has_dist = bool(RE_DIST.search(t))
        if (re.match(r"^\s*Yar[ıi][şs]\s+\d+", t, re.I) or (has_race and has_dist)) and len(t) < 140:
            return "RACE_HEADER"

    has_time = bool(RE_TIME.search(t))
    has_status = bool(RE_STATUS_KW.search(t))
    if (has_time or has_status) and not RE_FOOTER_KW.search(t):
        if RE_RANK_START.match(t) or RE_YEAR.search(t) or (len(t.split()) >= 3 and not RE_DATE_LINE.match(t)):
            return "RESULT_ROW"

    if (vl.y0 / vl.page_height) < 0.22 and len(t) >= 5 and not RE_RANK_START.match(t):
        if RE_DATE_LINE.search(t) or t.isupper() or any(
            k in t.lower() for k in ("şampiyona", "müsabaka", "yarış", "seçme", "kupa", "okul spor", "seans", "gün")
        ):
            return "EVENT_META"

    return None


def _build_training_dataframe(
    db_path: Path,
    inventory_path: Path,
    max_db_rows: int = 5000,
    max_pdfs_per_family: int = 10,
    seed: int = 42,
) -> pd.DataFrame:
    rng = random.Random(seed)
    rows: List[Dict] = []

    if db_path.exists():
        conn = sqlite3.connect(str(db_path))
        cur = conn.cursor()
        db_samples = cur.execute(
            """
            SELECT ham_satir FROM yaris_sonuclari
            WHERE ham_satir IS NOT NULL AND length(trim(ham_satir)) > 10
            ORDER BY RANDOM() LIMIT ?
            """,
            (max_db_rows,),
        ).fetchall()
        conn.close()
        for (raw_line,) in db_samples:
            feat = line_features_from_text_and_geom(
                raw_line,
                x_min_norm=0.05,
                x_max_norm=0.92,
                y_norm=rng.uniform(0.25, 0.90),
                height_pt=8.5,
                col_gaps=max(2, raw_line.count("  ")),
            )
            feat["text"] = " ".join(raw_line.split())
            feat["label"] = "RESULT_ROW"
            rows.append(feat)

    if inventory_path.exists():
        inv = json.loads(inventory_path.read_text(encoding="utf-8"))
        selected_pdfs: List[Dict] = []
        for fam in ("splash_meet_manager", "word_export", "okul_sporlari", "excel_export", "other_text"):
            cand = [r for r in inv if r.get("format_family") == fam and r.get("doc_type") == "result_list"]
            rng.shuffle(cand)
            selected_pdfs.extend(cand[:max_pdfs_per_family])

        for item in selected_pdfs:
            pdf_path = BASE_DIR / item["path"]
            if not pdf_path.exists():
                continue
            try:
                doc = pymupdf.open(str(pdf_path))
            except Exception:
                continue
            try:
                page_indices = list(range(len(doc)))
                if len(page_indices) > 6:
                    page_indices = [0, 1, len(doc) // 2, len(doc) - 1]
                for p_idx in page_indices:
                    vls = extract_visual_lines(doc[p_idx], p_idx + 1)
                    for vl in vls:
                        lbl = _silver_label_visual_line(vl)
                        if lbl is None:
                            continue
                        feat = features_from_visual_line(vl)
                        feat["text"] = vl.compact_text
                        feat["label"] = lbl
                        rows.append(feat)
            finally:
                doc.close()

    return pd.DataFrame(rows)


def _train_fold(
    X_tr: np.ndarray,
    y_tr: np.ndarray,
    num_classes: int,
    epochs: int = 18,
    batch_size: int = 256,
    lr: float = 2e-3,
) -> LineClassifierNet:
    torch.manual_seed(42)
    counts = np.bincount(y_tr, minlength=num_classes).astype(np.float32)
    counts[counts == 0] = 1.0
    weights = counts.sum() / (num_classes * counts)
    weight_t = torch.tensor(weights, dtype=torch.float32)

    model = LineClassifierNet(X_tr.shape[1], num_classes)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    loss_fn = nn.CrossEntropyLoss(weight=weight_t)

    ds = TensorDataset(torch.from_numpy(X_tr), torch.from_numpy(y_tr).long())
    dl = DataLoader(ds, batch_size=batch_size, shuffle=True)

    model.train()
    for _ in range(epochs):
        for xb, yb in dl:
            opt.zero_grad()
            loss = loss_fn(model(xb), yb)
            loss.backward()
            opt.step()
    model.eval()
    return model


def _classification_metrics(y_true: np.ndarray, y_pred: np.ndarray, classes: List[str]) -> str:
    lines = ["Class             Precision    Recall        F1   Support"]
    lines.append("-" * 58)
    for idx, cls_name in enumerate(classes):
        tp = int(np.sum((y_true == idx) & (y_pred == idx)))
        fp = int(np.sum((y_true != idx) & (y_pred == idx)))
        fn = int(np.sum((y_true == idx) & (y_pred != idx)))
        sup = int(np.sum(y_true == idx))
        prec = tp / max(tp + fp, 1)
        rec = tp / max(tp + fn, 1)
        f1 = (2 * prec * rec) / max(prec + rec, 1e-9)
        lines.append(f"{cls_name:16s}  {prec:9.4f}  {rec:8.4f}  {f1:8.4f}  {sup:8d}")
    acc = float(np.mean(y_true == y_pred))
    lines.append("-" * 58)
    lines.append(f"Overall Accuracy: {acc:.4f} (N={len(y_true)})")
    return "\n".join(lines)


def train_and_save(
    db_path: Path = BASE_DIR / "database" / "yuzme_veritabani_server.db",
    inventory_path: Path = BASE_DIR / "downloads" / "pdf_inventory.json",
    model_path: Path = MODEL_PATH,
) -> Dict:
    df = _build_training_dataframe(db_path=db_path, inventory_path=inventory_path)
    print("Egitim veri seti boyutu:", len(df))
    print("Sinif dagilimi:\n", df["label"].value_counts())

    classes = sorted(df["label"].unique().tolist())
    cls_to_idx = {c: i for i, c in enumerate(classes)}
    y_all = np.array([cls_to_idx[c] for c in df["label"]], dtype=np.int64)
    texts = df["text"].tolist()
    X_num_raw = df[NUMERIC_COLS].to_numpy(dtype=np.float32)

    # 5-Katlı Çapraz Doğrulama (Stratified)
    rng = np.random.default_rng(42)
    fold_ids = np.zeros(len(df), dtype=np.int64)
    for c_idx in range(len(classes)):
        idxs = np.where(y_all == c_idx)[0]
        rng.shuffle(idxs)
        for k, i in enumerate(idxs):
            fold_ids[i] = k % 5

    oof_preds = np.zeros(len(df), dtype=np.int64)
    for f in range(5):
        tr_mask = fold_ids != f
        va_mask = fold_ids == f
        vec = CharNgramTfidf(ngram_range=(2, 4), max_features=600, min_df=2).fit([texts[i] for i in np.where(tr_mask)[0]])
        X_tr_txt = vec.transform([texts[i] for i in np.where(tr_mask)[0]])
        X_va_txt = vec.transform([texts[i] for i in np.where(va_mask)[0]])

        mean = X_num_raw[tr_mask].mean(axis=0)
        std = X_num_raw[tr_mask].std(axis=0)
        std[std == 0.0] = 1.0
        X_tr = np.hstack([X_tr_txt, (X_num_raw[tr_mask] - mean) / std]).astype(np.float32)
        X_va = np.hstack([X_va_txt, (X_num_raw[va_mask] - mean) / std]).astype(np.float32)

        fold_model = _train_fold(X_tr, y_all[tr_mask], len(classes))
        with torch.no_grad():
            logits = fold_model(torch.from_numpy(X_va))
            oof_preds[va_mask] = logits.argmax(dim=1).numpy()

    report = _classification_metrics(y_all, oof_preds, classes)
    print("\n=== PyTorch 5-Fold Cross-Validation Raporu ===\n" + report)

    # Tüm veriyle final model eğitimi
    vec_full = CharNgramTfidf(ngram_range=(2, 4), max_features=600, min_df=2).fit(texts)
    X_txt_full = vec_full.transform(texts)
    mean_full = X_num_raw.mean(axis=0)
    std_full = X_num_raw.std(axis=0)
    std_full[std_full == 0.0] = 1.0
    X_full = np.hstack([X_txt_full, (X_num_raw - mean_full) / std_full]).astype(np.float32)

    final_model = _train_fold(X_full, y_all, len(classes), epochs=22)

    model_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "classes": classes,
            "in_dim": X_full.shape[1],
            "model_state": final_model.state_dict(),
            "tfidf": vec_full.state_dict(),
            "num_mean": mean_full.tolist(),
            "num_std": std_full.tolist(),
        },
        model_path,
    )
    print(f"\nPyTorch modeli kaydedildi: {model_path}")
    return {"total_samples": len(df), "report": report, "model_path": str(model_path)}


class LineClassifier:
    """Eğitilmiş PyTorch satır sınıflandırıcısı sarmalayıcısı."""

    def __init__(self, model_path: Path = MODEL_PATH):
        if not model_path.exists():
            raise FileNotFoundError(f"PyTorch modeli bulunamadı: {model_path}")
        ckpt = torch.load(model_path, map_location="cpu", weights_only=False)
        self.classes: List[str] = ckpt["classes"]
        self.vec = CharNgramTfidf.from_state_dict(ckpt["tfidf"])
        self.num_mean = np.array(ckpt["num_mean"], dtype=np.float32)
        self.num_std = np.array(ckpt["num_std"], dtype=np.float32)
        self.model = LineClassifierNet(ckpt["in_dim"], len(self.classes))
        self.model.load_state_dict(ckpt["model_state"])
        self.model.eval()

    def predict_visual_lines(self, vlines: Sequence[VisualLine]) -> List[Tuple[str, float]]:
        if not vlines:
            return []
        texts = [vl.compact_text for vl in vlines]
        num_rows = []
        for vl in vlines:
            f = features_from_visual_line(vl)
            num_rows.append([f[c] for c in NUMERIC_COLS])
        X_num = (np.array(num_rows, dtype=np.float32) - self.num_mean) / self.num_std
        X_txt = self.vec.transform(texts)
        X = np.hstack([X_txt, X_num]).astype(np.float32)

        with torch.no_grad():
            probs = torch.softmax(self.model(torch.from_numpy(X)), dim=1).numpy()

        out: List[Tuple[str, float]] = []
        for row_p in probs:
            best_idx = int(np.argmax(row_p))
            out.append((self.classes[best_idx], float(row_p[best_idx])))
        return out


if __name__ == "__main__":
    train_and_save()
