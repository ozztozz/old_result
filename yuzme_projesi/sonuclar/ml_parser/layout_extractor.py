# -*- coding: utf-8 -*-
"""
layout_extractor.py
===================
Katman 1: PyMuPDF (pymupdf) kullanarak PDF sayfalarından kelime (x, y) koordinatlarını
çıkarır, görsel satırları oluşturur ve ML satır sınıflandırıcısı için geometrik +
sözlüksel özellik vektörleri üretir.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import pymupdf

RE_TIME = re.compile(r"\b(?:\d{1,2}:)?\d{2}[.,:]\d{2}\b")
RE_YEAR = re.compile(r"\b(?:19\d\d|20[0-2]\d)\b")
RE_AGE = re.compile(r"\b(?:[6-9]|1\d|2\d)\b")
RE_RANK_START = re.compile(r"^\s*(?:\d{1,3}\.?|td\.?|ykle\.?|ykm\.?)\s+", re.I)
RE_SPLIT_START = re.compile(r"^\s*\d{2,4}m\s*:", re.I)
RE_STATUS_KW = re.compile(r"\b(?:dsq|dns|dnf|exh|disk\.?|diskalifiye|yar[ıi][şs]\s+terk|terk|tasnif\s+d[ıi][şs][ıi]|dq)\b", re.I)
RE_RACE_KW = re.compile(
    r"\b(?:yar[ıi][şs]|event|serbest|s[ıi]rt[uü]st[uü]|kurba[gğ]alama|kelebek|kar[ıi][şs][ıi]k|free|back|breast|fly|medley|"
    r"erkekler|kad[ıi]nlar|bayanlar|k[ıi]zlar|kar[ıi][şs][ıi]k|karma|mixed|men|women|boys|girls)\b",
    re.I,
)
RE_DIST = re.compile(r"\b(?:\d+\s*x\s*)?(?:25|50|100|200|400|800|1500)\s*m?\b", re.I)
RE_TABLE_HDR_KW = re.compile(r"\b(?:s[ıi]ra|kulvar|k/s|sporcu|ad[ıi]\s*soyad[ıi]|d\.?\s*y[ıi]l[ıi]|kul[uü]p|kul[uü]b[uü]|derece|puan|fina|yb|rank|lane|time|pts)\b", re.I)
RE_FOOTER_KW = re.compile(r"(?:splash\s+meet\s+manager|registered\s+to|sayfa\s+\d+|t[uü]rkiye\s+y[uü]zme\s+federasyonu|bu\s+dosya.*olu[şs]turuldu|ya[şs]\s+barajlar[ıi])", re.I)
RE_TEAM_KW = re.compile(r"(?:\(tk\)|tak[ıi]m\s+puanlamas[ıi]|genel\s+puan\s+durumu)", re.I)
RE_RELAY_KW = re.compile(r"\b(?:\d+\s*x\s*\d+m?|bayrak|relay)\b", re.I)


@dataclass
class WordToken:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass
class VisualLine:
    page_no: int
    line_no: int
    y0: float
    y1: float
    page_width: float
    page_height: float
    tokens: List[WordToken] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Büyük yatay boşlukları çift boşlukla koruyarak satır metni döner."""
        if not self.tokens:
            return ""
        parts = [self.tokens[0].text]
        for prev, curr in zip(self.tokens, self.tokens[1:]):
            gap = curr.x0 - prev.x1
            parts.append(("  " if gap > 10.0 else " ") + curr.text)
        return "".join(parts).strip()

    @property
    def compact_text(self) -> str:
        return " ".join(t.text for t in self.tokens).strip()

    @property
    def x_min(self) -> float:
        return min((t.x0 for t in self.tokens), default=0.0)

    @property
    def x_max(self) -> float:
        return max((t.x1 for t in self.tokens), default=0.0)


def extract_visual_lines(page: pymupdf.Page, page_no: int, y_tol: float = 2.8) -> List[VisualLine]:
    """PyMuPDF sayfasından kelime koordinatlarını okuyup görsel satırlara gruplar."""
    rect = page.rect
    pw = float(rect.width) or 595.0
    ph = float(rect.height) or 842.0

    raw_words = page.get_text("words")  # (x0, y0, x1, y1, word, block_no, line_no, word_no)
    if not raw_words:
        return []

    tokens = [
        WordToken(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]))
        for w in raw_words
        if str(w[4]).strip()
    ]
    # Önce y0'a, sonra x0'a göre sırala
    tokens.sort(key=lambda t: (round(t.y0 / y_tol), t.x0))

    lines: List[VisualLine] = []
    curr_tokens: List[WordToken] = []
    curr_y: Optional[float] = None

    for tok in tokens:
        if curr_y is None or abs(tok.y0 - curr_y) <= y_tol:
            curr_tokens.append(tok)
            if curr_y is None:
                curr_y = tok.y0
            else:
                curr_y = (curr_y * (len(curr_tokens) - 1) + tok.y0) / len(curr_tokens)
        else:
            curr_tokens.sort(key=lambda t: t.x0)
            lines.append(
                VisualLine(
                    page_no=page_no,
                    line_no=len(lines) + 1,
                    y0=min(t.y0 for t in curr_tokens),
                    y1=max(t.y1 for t in curr_tokens),
                    page_width=pw,
                    page_height=ph,
                    tokens=curr_tokens,
                )
            )
            curr_tokens = [tok]
            curr_y = tok.y0

    if curr_tokens:
        curr_tokens.sort(key=lambda t: t.x0)
        lines.append(
            VisualLine(
                page_no=page_no,
                line_no=len(lines) + 1,
                y0=min(t.y0 for t in curr_tokens),
                y1=max(t.y1 for t in curr_tokens),
                page_width=pw,
                page_height=ph,
                tokens=curr_tokens,
            )
        )

    # Sayfa içi y sırasına göre tekrar sırala
    lines.sort(key=lambda l: (l.y0, l.x_min))
    for i, ln in enumerate(lines, 1):
        ln.line_no = i
    return lines


def line_features_from_text_and_geom(
    text: str,
    x_min_norm: float = 0.05,
    x_max_norm: float = 0.90,
    y_norm: float = 0.5,
    height_pt: float = 9.0,
    col_gaps: int = 2,
) -> Dict[str, float]:
    """
    Hem PDF görsel satırlarından hem de ham metin satırlarından (DB ham_satir)
    ortak ML özellik vektörü üretir.
    """
    t = (text or "").strip()
    length = max(len(t), 1)
    tokens = t.split()
    n_tok = len(tokens)

    alpha_cnt = sum(1 for c in t if c.isalpha())
    upper_cnt = sum(1 for c in t if c.isupper())
    digit_cnt = sum(1 for c in t if c.isdigit())

    time_matches = RE_TIME.findall(t)
    year_matches = RE_YEAR.findall(t)
    race_matches = RE_RACE_KW.findall(t)
    hdr_matches = RE_TABLE_HDR_KW.findall(t)

    return {
        "x_min_norm": float(x_min_norm),
        "x_max_norm": float(x_max_norm),
        "width_norm": float(max(0.0, x_max_norm - x_min_norm)),
        "y_norm": float(y_norm),
        "height_pt": float(height_pt),
        "col_gaps": float(col_gaps),
        "length": float(len(t)),
        "n_tokens": float(n_tok),
        "alpha_ratio": alpha_cnt / length,
        "upper_ratio": upper_cnt / max(alpha_cnt, 1),
        "digit_ratio": digit_cnt / length,
        "time_count": float(len(time_matches)),
        "has_year": 1.0 if year_matches else 0.0,
        "has_age_tok": 1.0 if any(RE_AGE.fullmatch(tok) for tok in tokens) else 0.0,
        "starts_rank": 1.0 if RE_RANK_START.match(t) else 0.0,
        "starts_split": 1.0 if RE_SPLIT_START.match(t) else 0.0,
        "has_status_kw": 1.0 if RE_STATUS_KW.search(t) else 0.0,
        "race_kw_count": float(len(race_matches)),
        "has_dist_kw": 1.0 if RE_DIST.search(t) else 0.0,
        "table_hdr_kw_count": float(len(hdr_matches)),
        "has_footer_kw": 1.0 if RE_FOOTER_KW.search(t) else 0.0,
        "has_team_kw": 1.0 if RE_TEAM_KW.search(t) else 0.0,
        "has_relay_kw": 1.0 if RE_RELAY_KW.search(t) else 0.0,
        "ends_with_int": 1.0 if (tokens and tokens[-1].isdigit()) else 0.0,
        "ends_with_time": 1.0 if (tokens and RE_TIME.fullmatch(tokens[-1])) else 0.0,
    }


def features_from_visual_line(vl: VisualLine) -> Dict[str, float]:
    col_gaps = sum(1 for prev, curr in zip(vl.tokens, vl.tokens[1:]) if (curr.x0 - prev.x1) > 10.0)
    h_avg = sum(t.y1 - t.y0 for t in vl.tokens) / max(len(vl.tokens), 1)
    return line_features_from_text_and_geom(
        text=vl.compact_text,
        x_min_norm=vl.x_min / vl.page_width,
        x_max_norm=vl.x_max / vl.page_width,
        y_norm=vl.y0 / vl.page_height,
        height_pt=h_avg,
        col_gaps=col_gaps,
    )
