# -*- coding: utf-8 -*-
"""
ocr_validator.py
================
Temizlenmiş staging_results.db (861.424 kayıt) + sunucu DB (670.222 kayıt)
üzerinden birleşik referans sözlüğü kurar.

Aynı dönem (yıl ±2), aynı il, aynı kulüp, cinsiyet ve doğum yılı kriterleriyle
OCR kaynaklı bozulmaları yakalar; mümkün olduğunca yeni sporcu ve yeni kulüp
açmadan mevcut temiz kayıtlara eşleştirir ve OCR düzeltme senaryolarını raporlar.
"""

import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import torch
from rapidfuzz import fuzz

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import (
    DISTANCE_TIME_BOUNDS,
    STYLE_DISTANCE_MIN_SECONDS,
    normalize_tr,
)
from yuzme_projesi.sonuclar.ml_parser.tfidf_utils import CharNgramTfidf
from yuzme_projesi.sonuclar.sqlite_tr import is_ferdi_club, safe_club_stem

SERVER_DB = BASE_DIR / "database" / "yuzme_veritabani_server.db"
STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"


class OCREnhancedValidator:
    """Birleşik (Sunucu DB + Temiz Staging DB) dönem-duyarlı OCR doğrulayıcı."""

    def __init__(self, server_db: Path = SERVER_DB, staging_db: Path = STAGING_DB):
        # 1. Kulüpler: (canon_name, norm, stem, il, kulup_id)
        self.clubs: List[Tuple[Optional[int], str, str, str, str]] = []
        self.club_exact: Dict[str, Tuple[Optional[int], str]] = {}
        seen_club_norms: Set[str] = set()

        sv_conn = sqlite3.connect(f"file:{server_db}?mode=ro", uri=True)
        sv_cur = sv_conn.cursor()
        for cid, cname, cil in sv_cur.execute("SELECT id, kulup_adi, COALESCE(il,'') FROM kulupler").fetchall():
            norm = normalize_tr(cname)
            if not norm or norm in seen_club_norms:
                continue
            seen_club_norms.add(norm)
            self.clubs.append((cid, cname, norm, safe_club_stem(cname), cil))
            self.club_exact[norm] = (cid, cname)

        # Sporcular: (sporcu_id, sporcu_adi, norm, sorted_norm, dy, cins, set_of_club_norms, min_yr, max_yr)
        ath_records: Dict[Tuple[str, Optional[int]], Dict[str, Any]] = {}
        sv_ath_clubs: Dict[int, Set[str]] = defaultdict(set)
        sv_ath_years: Dict[int, Tuple[int, int]] = {}

        for sid, cid, cname in sv_cur.execute(
            "SELECT h.sporcu_id, h.kulup_id, k.kulup_adi FROM sporcu_kulup_tarihce h JOIN kulupler k ON k.id = h.kulup_id"
        ).fetchall():
            sv_ath_clubs[sid].add(normalize_tr(cname))

        for sid, min_y, max_y in sv_cur.execute(
            """
            SELECT y.sporcu_id, MIN(CAST(substr(e.yaris_tarihi_baslangic,1,4) AS INT)),
                   MAX(CAST(substr(e.yaris_tarihi_baslangic,1,4) AS INT))
            FROM yaris_sonuclari y JOIN events e ON e.id = y.event_id
            WHERE e.yaris_tarihi_baslangic IS NOT NULL AND length(e.yaris_tarihi_baslangic) >= 4
            GROUP BY y.sporcu_id
            """
        ).fetchall():
            if min_y and max_y:
                sv_ath_years[sid] = (int(min_y), int(max_y))

        for sid, sname, dy, cins in sv_cur.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular").fetchall():
            norm = normalize_tr(sname)
            if not norm:
                continue
            c_norm = "Erkek" if (cins or "").strip().upper() in ("ERKEK", "E") else (
                "Kadın" if (cins or "").strip().upper() in ("KADIN", "KADİN", "K", "BAYAN") else None
            )
            yr_span = sv_ath_years.get(sid, (2020, 2026))
            ath_records[(norm, dy)] = {
                "sporcu_id": sid,
                "sporcu_adi": sname,
                "norm": norm,
                "sorted": " ".join(sorted(norm.split())),
                "dy": dy,
                "cinsiyet": c_norm,
                "clubs": set(sv_ath_clubs.get(sid, ())),
                "min_yr": yr_span[0],
                "max_yr": yr_span[1],
            }
        sv_conn.close()

        # 2. Temiz staging DB'den ek kulüp ve 2003-2026 sporcu/kulüp/dönem bilgisini birleştir
        if staging_db.exists():
            st_conn = sqlite3.connect(f"file:{staging_db}?mode=ro", uri=True)
            st_cur = st_conn.cursor()

            for kname, sehir in st_cur.execute(
                """
                SELECT DISTINCT r.kulup_adi, COALESCE(e.sehir,'')
                FROM staging_results r JOIN staging_events e ON e.id = r.staging_event_id
                WHERE r.is_valid = 1 AND r.kulup_id IS NULL
                  AND r.kulup_adi IS NOT NULL AND trim(r.kulup_adi) != ''
                """
            ).fetchall():
                norm = normalize_tr(kname)
                if norm and norm not in seen_club_norms:
                    seen_club_norms.add(norm)
                    self.clubs.append((None, kname, norm, safe_club_stem(kname), sehir))
                    self.club_exact[norm] = (None, kname)

            for sid, sname, dy, cins, kname, ev_yr in st_cur.execute(
                """
                SELECT r.sporcu_id, r.sporcu_adi, r.dogum_yili, r.cinsiyet, r.kulup_adi,
                       CAST(substr(e.yaris_tarihi_baslangic,1,4) AS INT)
                FROM staging_results r JOIN staging_events e ON e.id = r.staging_event_id
                WHERE r.is_valid = 1 AND r.sporcu_adi IS NOT NULL
                """
            ).fetchall():
                norm = normalize_tr(sname)
                if not norm:
                    continue
                key = (norm, dy)
                if key not in ath_records:
                    ath_records[key] = {
                        "sporcu_id": sid,
                        "sporcu_adi": sname,
                        "norm": norm,
                        "sorted": " ".join(sorted(norm.split())),
                        "dy": dy,
                        "cinsiyet": cins if cins in ("Erkek", "Kadın") else None,
                        "clubs": set(),
                        "min_yr": ev_yr or 2003,
                        "max_yr": ev_yr or 2026,
                    }
                rec = ath_records[key]
                if kname:
                    rec["clubs"].add(normalize_tr(kname))
                if ev_yr:
                    rec["min_yr"] = min(rec["min_yr"], ev_yr)
                    rec["max_yr"] = max(rec["max_yr"], ev_yr)
            st_conn.close()

        # İndeksler
        self.club_norms = [c[2] for c in self.clubs]
        self.club_vec = CharNgramTfidf(ngram_range=(2, 4), max_features=1500, min_df=1).fit(self.club_norms)
        self.club_tfidf = torch.from_numpy(self.club_vec.transform(self.club_norms))
        self._club_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}

        self.ath_by_norm: Dict[str, List[Dict]] = defaultdict(list)
        self.ath_by_sorted: Dict[str, List[Dict]] = defaultdict(list)
        self.ath_by_year: Dict[int, List[Dict]] = defaultdict(list)
        for rec in ath_records.values():
            self.ath_by_norm[rec["norm"]].append(rec)
            self.ath_by_sorted[rec["sorted"]].append(rec)
            if rec["dy"] is not None:
                self.ath_by_year[int(rec["dy"])].append(rec)

        self.ocr_club_corrections: Counter = Counter()
        self.ocr_athlete_corrections: Counter = Counter()

    def match_club(self, raw_club: Optional[str], sehir: Optional[str] = None) -> Dict[str, Any]:
        norm = normalize_tr(raw_club)
        if not norm:
            return {"kulup_id": None, "kulup_adi": raw_club, "match_type": "EMPTY", "score": 0.0}
        if is_ferdi_club(raw_club or ""):
            return {"kulup_id": 1, "kulup_adi": "Ferdi", "match_type": "EXACT", "score": 1.0}

        ckey = (norm, sehir or "")
        if ckey in self._club_cache:
            return self._club_cache[ckey]

        if norm in self.club_exact:
            cid, cname = self.club_exact[norm]
            res = {"kulup_id": cid, "kulup_adi": cname, "match_type": "EXACT", "score": 1.0}
            self._club_cache[ckey] = res
            return res

        q_vec = torch.from_numpy(self.club_vec.transform([norm]))
        sims = torch.matmul(self.club_tfidf, q_vec.T).squeeze(1).numpy()
        top_idx = np.argsort(sims)[-15:][::-1]

        raw_stem = safe_club_stem(raw_club or "")
        best_score = 0.0
        best_item = None
        for idx in top_idx:
            cid, cname, cnorm, cstem, cil = self.clubs[int(idx)]
            rf = fuzz.token_sort_ratio(norm, cnorm) / 100.0
            stem_rf = fuzz.token_sort_ratio(raw_stem, cstem) / 100.0 if (raw_stem and cstem) else rf
            same_city_bonus = 0.06 if (sehir and cil and sehir.lower() == cil.lower()) else 0.0
            comb = 0.30 * float(sims[int(idx)]) + 0.45 * rf + 0.25 * stem_rf + same_city_bonus
            if comb > best_score:
                best_score = comb
                best_item = (cid, cname)

        if best_item and best_score >= 0.84:
            res = {
                "kulup_id": best_item[0],
                "kulup_adi": best_item[1],
                "match_type": "OCR_CLUB_MATCH",
                "score": round(min(best_score, 1.0), 3),
            }
            if raw_club and raw_club != best_item[1]:
                self.ocr_club_corrections[(raw_club, best_item[1])] += 1
            self._club_cache[ckey] = res
            return res

        res = {"kulup_id": None, "kulup_adi": raw_club, "match_type": "NEW_CANDIDATE", "score": round(best_score, 3)}
        self._club_cache[ckey] = res
        return res

    def match_athlete(
        self,
        raw_name: Optional[str],
        dogum_yili: Optional[int],
        cinsiyet: Optional[str],
        club_norm: str,
        event_year: Optional[int],
    ) -> Dict[str, Any]:
        norm = normalize_tr(raw_name)
        if not norm:
            return {"sporcu_id": None, "sporcu_adi": None, "match_type": "EMPTY", "score": 0.0}

        def _score_rec(rec: Dict, name_sim: float) -> float:
            if cinsiyet in ("Erkek", "Kadın") and rec["cinsiyet"] and rec["cinsiyet"] != cinsiyet:
                return -1.0
            if dogum_yili and rec["dy"] and abs(int(dogum_yili) - int(rec["dy"])) > 1:
                return -1.0
            sc = 0.58 * name_sim
            if dogum_yili and rec["dy"] == dogum_yili:
                sc += 0.16
            elif dogum_yili and rec["dy"] and abs(int(dogum_yili) - int(rec["dy"])) == 1:
                sc += 0.06
            if club_norm and club_norm in rec["clubs"]:
                sc += 0.16
            if event_year and (rec["min_yr"] - 2) <= event_year <= (rec["max_yr"] + 2):
                sc += 0.10
            return sc

        # 1. Exact veya Token-Sorted (SOYAD, AD <-> AD SOYAD)
        cands = self.ath_by_norm.get(norm) or self.ath_by_sorted.get(" ".join(sorted(norm.split()))) or []
        if cands:
            best = max((( _score_rec(r, 1.0), r ) for r in cands), key=lambda x: x[0])
            if best[0] >= 0.68:
                r = best[1]
                return {"sporcu_id": r["sporcu_id"], "sporcu_adi": r["sporcu_adi"], "match_type": "OCR_EXACT_OR_SORTED", "score": round(min(best[0], 1.0), 3)}

        # 2. Dönem + Doğum Yılı (±1) + Kulüp + Cinsiyet ile bulanık eşleştirme
        if dogum_yili is not None:
            pool = self.ath_by_year.get(int(dogum_yili), []) + self.ath_by_year.get(int(dogum_yili) - 1, []) + self.ath_by_year.get(int(dogum_yili) + 1, [])
            best_sc, best_rec, best_sim = 0.0, None, 0.0
            for r in pool:
                if cinsiyet in ("Erkek", "Kadın") and r["cinsiyet"] and r["cinsiyet"] != cinsiyet:
                    continue
                sim = fuzz.token_sort_ratio(norm, r["norm"]) / 100.0
                if sim < 0.76:
                    continue
                sc = _score_rec(r, sim)
                if sc > best_sc:
                    best_sc, best_rec, best_sim = sc, r, sim

            # Kulüp + dönem + cinsiyet + yıl tutuyorsa 0.76 isim benzerliği yeterli!
            if best_rec is not None and (best_sc >= 0.78 or (best_sim >= 0.85 and best_sc >= 0.70)):
                if raw_name and raw_name != best_rec["sporcu_adi"]:
                    self.ocr_athlete_corrections[(raw_name, best_rec["sporcu_adi"])] += 1
                return {
                    "sporcu_id": best_rec["sporcu_id"],
                    "sporcu_adi": best_rec["sporcu_adi"],
                    "match_type": "OCR_PERIOD_FUZZY",
                    "score": round(min(best_sc, 1.0), 3),
                }

        return {"sporcu_id": None, "sporcu_adi": raw_name, "match_type": "NEW_CANDIDATE", "score": 0.0}
