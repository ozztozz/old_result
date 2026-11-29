# -*- coding: utf-8 -*-
"""
tfidf_utils.py
==============
Hafif, scipy/sklearn bağımlılığı olmayan karakter n-gram TF-IDF vektörleştirici.
Hem PyTorch satır sınıflandırıcısı hem de DB kulüp eşleştiricisi tarafından paylaşılır.
"""

import math
from collections import Counter
from typing import Dict, Iterable, List, Sequence, Tuple

import numpy as np


class CharNgramTfidf:
    """Saf Python + NumPy karakter (char_wb) n-gram TF-IDF vektörleştirici."""

    def __init__(self, ngram_range: Tuple[int, int] = (2, 4), max_features: int = 600, min_df: int = 2):
        self.ngram_range = ngram_range
        self.max_features = max_features
        self.min_df = min_df
        self.vocab: Dict[str, int] = {}
        self.idf: np.ndarray = np.array([], dtype=np.float32)

    def _ngrams(self, text: str) -> List[str]:
        lo, hi = self.ngram_range
        out: List[str] = []
        for word in text.lower().split():
            padded = f" {word} "
            L = len(padded)
            for n in range(lo, hi + 1):
                if L >= n:
                    for i in range(L - n + 1):
                        out.append(padded[i : i + n])
        return out

    def fit(self, texts: Sequence[str]) -> "CharNgramTfidf":
        n_docs = len(texts)
        df_counts: Counter = Counter()
        for t in texts:
            df_counts.update(set(self._ngrams(t)))

        filtered = [(ng, df) for ng, df in df_counts.items() if df >= self.min_df]
        filtered.sort(key=lambda x: (-x[1], x[0]))
        if self.max_features:
            filtered = filtered[: self.max_features]

        self.vocab = {ng: idx for idx, (ng, _) in enumerate(filtered)}
        self.idf = np.array(
            [math.log((1.0 + n_docs) / (1.0 + df)) + 1.0 for _, df in filtered],
            dtype=np.float32,
        )
        return self

    def transform(self, texts: Sequence[str]) -> np.ndarray:
        mat = np.zeros((len(texts), len(self.vocab)), dtype=np.float32)
        for row_idx, t in enumerate(texts):
            counts = Counter(self._ngrams(t))
            for ng, cnt in counts.items():
                col = self.vocab.get(ng)
                if col is not None:
                    mat[row_idx, col] = float(cnt) * self.idf[col]
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0.0] = 1.0
        mat /= norms
        return mat

    def state_dict(self) -> Dict:
        return {
            "ngram_range": self.ngram_range,
            "max_features": self.max_features,
            "min_df": self.min_df,
            "vocab": self.vocab,
            "idf": self.idf.tolist(),
        }

    @classmethod
    def from_state_dict(cls, state: Dict) -> "CharNgramTfidf":
        obj = cls(
            ngram_range=tuple(state["ngram_range"]),
            max_features=state["max_features"],
            min_df=state["min_df"],
        )
        obj.vocab = state["vocab"]
        obj.idf = np.array(state["idf"], dtype=np.float32)
        return obj
