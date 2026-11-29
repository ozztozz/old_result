# -*- coding: utf-8 -*-
"""
db_validator.py
===============
Katman 4: Sunucu veritabanı (yuzme_veritabani_server.db) destekli doğrulama,
kulüp/sporcu tekilleştirme (scikit-learn TF-IDF + rapidfuzz) ve veri temizliği
/ tutarlılık (Quality Gates) motoru.
"""

import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
from rapidfuzz import fuzz

from .tfidf_utils import CharNgramTfidf

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
DEFAULT_DB_PATH = BASE_DIR / "database" / "yuzme_veritabani_server.db"

# Mesafe bazlı fiziksel alt/üst süre sınırları (saniye)
DISTANCE_TIME_BOUNDS: Dict[int, Tuple[float, float]] = {
    25: (9.0, 120.0),
    50: (18.5, 240.0),
    100: (42.0, 480.0),
    200: (95.0, 900.0),
    400: (205.0, 1500.0),
    800: (430.0, 2400.0),
    1500: (840.0, 4200.0),
}

# (mesafe, stil) bazlı Dünya Rekoru (25m kısa kulvar * ~0.96) fiziksel alt sınırları (saniye)
STYLE_DISTANCE_MIN_SECONDS: Dict[Tuple[int, str], float] = {
    (25, "Serbest"): 9.0, (25, "Kelebek"): 9.5, (25, "Sırtüstü"): 10.0, (25, "Kurbağalama"): 11.0, (25, "Karışık"): 10.5,
    (50, "Serbest"): 19.5, (50, "Kelebek"): 21.0, (50, "Sırtüstü"): 21.8, (50, "Kurbağalama"): 24.5, (50, "Karışık"): 23.0,
    (100, "Serbest"): 44.0, (100, "Kelebek"): 47.0, (100, "Sırtüstü"): 47.5, (100, "Kurbağalama"): 54.0, (100, "Karışık"): 48.5,
    (200, "Serbest"): 98.0, (200, "Kelebek"): 105.0, (200, "Sırtüstü"): 104.0, (200, "Kurbağalama"): 118.0, (200, "Karışık"): 107.0,
    (400, "Serbest"): 210.0, (400, "Karışık"): 232.0,
    (800, "Serbest"): 438.0,
    (1500, "Serbest"): 845.0,
}


def normalize_tr(text: Optional[str]) -> str:
    if not text:
        return ""
    s = text.strip().replace("\u0307", "")
    tr_map = str.maketrans("ÇĞİIÖŞÜçğıiöşü", "cgiiosucgiiosu")
    s = s.translate(tr_map).lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _masked_to_regex(masked_norm: str) -> Optional[re.Pattern]:
    """'*o**k **e' gibi maskeli adı DB'deki normalize adlarla eşleştirmek için regex üretir."""
    if "*" not in masked_norm:
        return None
    parts = masked_norm.split()
    regex_parts = []
    for p in parts:
        esc = re.escape(p).replace(r"\*", "[a-z0-9]")
        regex_parts.append(esc)
    try:
        return re.compile(r"^" + r"\s+".join(regex_parts) + r"$")
    except re.error:
        return None


def _parse_split_sec(val: str) -> Optional[float]:
    s = val.strip().replace(",", ".")
    m = re.match(r"^(?:(\d{1,2}):)?(\d{2})\.(\d{2})$", s)
    if not m:
        return None
    mins = int(m.group(1)) if m.group(1) else 0
    return round(mins * 60.0 + int(m.group(2)) + int(m.group(3)) / 100.0, 2)


class DBValidator:
    """Sunucu veritabanındaki kulüp ve sporcu kayıtlarıyla doğrulama & kalite kontrolü yapar."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        if not self.db_path.exists():
            raise FileNotFoundError(f"Referans veritabanı bulunamadı: {self.db_path}")

        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        cur = conn.cursor()

        # 1. Kulüpleri yükle + TF-IDF indeksi kur
        self.clubs: List[Tuple[int, str, str, int]] = []
        self.club_exact: Dict[str, Tuple[int, str, int]] = {}
        for cid, cname, okul_mu in cur.execute("SELECT id, kulup_adi, COALESCE(okul_mu, 0) FROM kulupler").fetchall():
            norm = normalize_tr(cname)
            self.clubs.append((cid, cname, norm, int(okul_mu)))
            if norm and norm not in self.club_exact:
                self.club_exact[norm] = (cid, cname, int(okul_mu))

        self.club_norms = [c[2] for c in self.clubs]
        self.club_vec = CharNgramTfidf(ngram_range=(2, 4), max_features=1200, min_df=1)
        if self.club_norms:
            self.club_vec.fit(self.club_norms)
            self.club_tfidf = torch.from_numpy(self.club_vec.transform(self.club_norms))
        else:
            self.club_tfidf = None
        self._club_cache: Dict[str, Dict[str, Any]] = {}

        # 2. Sporcuları yükle:
        # - exact(norm_name) ve token_sorted(norm_name) -> 'SOYAD, AD' ile 'AD SOYAD' O(1) eşleşir
        # - sporcu_kulup_tarihce üzerinden sporcunun geçmiş kulüplerini de yükle
        self.athlete_clubs: Dict[int, set] = {}
        for sid, kid in cur.execute("SELECT sporcu_id, kulup_id FROM sporcu_kulup_tarihce").fetchall():
            self.athlete_clubs.setdefault(sid, set()).add(kid)

        self.athletes_by_norm: Dict[str, List[Tuple[int, str, Optional[int], Optional[str], Optional[int]]]] = {}
        self.athletes_by_sorted: Dict[str, List[Tuple[int, str, Optional[int], Optional[str], Optional[int]]]] = {}
        self.athletes_by_year: Dict[int, List[Tuple[int, str, str, Optional[str], Optional[int]]]] = {}
        for sid, sname, dy, cins, bkid in cur.execute(
            "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular"
        ).fetchall():
            norm = normalize_tr(sname)
            if not norm:
                continue
            item = (sid, sname, dy, cins, bkid)
            self.athletes_by_norm.setdefault(norm, []).append(item)
            sorted_key = " ".join(sorted(norm.split()))
            self.athletes_by_sorted.setdefault(sorted_key, []).append(item)
            if dy is not None:
                self.athletes_by_year.setdefault(int(dy), []).append((sid, sname, norm, cins, bkid))

        conn.close()

    def match_club(self, raw_club: Optional[str]) -> Dict[str, Any]:
        norm = normalize_tr(raw_club)
        if not norm:
            return {"kulup_id": None, "kulup_adi": raw_club, "match_type": "EMPTY", "score": 0.0}

        if norm in self._club_cache:
            return self._club_cache[norm]

        if norm in self.club_exact:
            cid, cname, okul_mu = self.club_exact[norm]
            res = {"kulup_id": cid, "kulup_adi": cname, "okul_mu": okul_mu, "match_type": "EXACT", "score": 1.0}
            self._club_cache[norm] = res
            return res

        if self.club_tfidf is None or not self.clubs:
            return {"kulup_id": None, "kulup_adi": raw_club, "match_type": "NEW_CANDIDATE", "score": 0.0}

        # PyTorch kosinüs benzerliği ile en yakın 10 adayı bul, rapidfuzz ile doğrula
        q_vec = torch.from_numpy(self.club_vec.transform([norm]))
        sims = torch.matmul(self.club_tfidf, q_vec.T).squeeze(1).numpy()
        top_idx = np.argsort(sims)[-10:][::-1]

        best_score = 0.0
        best_item = None
        for idx in top_idx:
            cid, cname, cnorm, okul_mu = self.clubs[int(idx)]
            rf_score = fuzz.token_sort_ratio(norm, cnorm) / 100.0
            combined = 0.4 * float(sims[int(idx)]) + 0.6 * rf_score
            if combined > best_score:
                best_score = combined
                best_item = (cid, cname, okul_mu)

        if best_item and best_score >= 0.86:
            res = {
                "kulup_id": best_item[0],
                "kulup_adi": best_item[1],
                "okul_mu": best_item[2],
                "match_type": "FUZZY_ML",
                "score": round(best_score, 3),
            }
            self._club_cache[norm] = res
            return res

        res = {"kulup_id": None, "kulup_adi": raw_club, "match_type": "NEW_CANDIDATE", "score": round(best_score, 3)}
        self._club_cache[norm] = res
        return res

    def match_athlete(
        self,
        raw_name: Optional[str],
        dogum_yili: Optional[int],
        cinsiyet: Optional[str],
        kulup_id: Optional[int],
        is_masked: bool = False,
    ) -> Dict[str, Any]:
        if not raw_name:
            return {"sporcu_id": None, "sporcu_adi": None, "match_type": "EMPTY", "score": 0.0}

        norm = normalize_tr(raw_name.replace("*", " ")) if not is_masked else raw_name.strip().lower()

        if is_masked:
            # Maskeli isim çözme (aynı doğum yılındaki sporcular içinde regex)
            m_norm = re.sub(r"\s+", " ", raw_name.strip().replace("\u0307", "").translate(str.maketrans("ÇĞİIÖŞÜçğıiöşü", "cgiiosucgiiosu")).lower())
            rx = _masked_to_regex(m_norm)
            if rx and dogum_yili and dogum_yili in self.athletes_by_year:
                cands = [a for a in self.athletes_by_year[dogum_yili] if rx.match(a[2])]
                if kulup_id:
                    club_cands = [a for a in cands if a[4] == kulup_id]
                    if len(club_cands) == 1:
                        a = club_cands[0]
                        return {"sporcu_id": a[0], "sporcu_adi": a[1], "match_type": "UNMASKED_EXACT", "score": 0.98}
                if len(cands) == 1:
                    a = cands[0]
                    return {"sporcu_id": a[0], "sporcu_adi": a[1], "match_type": "UNMASKED_YEAR", "score": 0.92}
            return {"sporcu_id": None, "sporcu_adi": None, "match_type": "MASKED_UNRESOLVED", "score": 0.0}

        # Açık isim eşleştirme (önce exact, sonra token-sorted 'SOYAD, AD' -> 'AD SOYAD')
        cands = self.athletes_by_norm.get(norm, [])
        match_label = "EXACT_DB"
        if not cands:
            sorted_key = " ".join(sorted(norm.split()))
            cands = self.athletes_by_sorted.get(sorted_key, [])
            if cands:
                match_label = "TOKEN_SORTED_DB"

        def _score_cand(sid: int, dy: Optional[int], cins: Optional[str], bkid: Optional[int], name_sim: float) -> float:
            # Cinsiyet kesin çelişkisi varsa ele
            if cinsiyet in ("Erkek", "Kadın") and cins:
                db_g = "Erkek" if cins.strip().upper() in ("ERKEK", "E") else ("Kadın" if cins.strip().upper() in ("KADIN", "KADİN", "K", "BAYAN") else None)
                if db_g and db_g != cinsiyet:
                    return -1.0
            sc = 0.65 * name_sim
            if dogum_yili and dy == dogum_yili:
                sc += 0.22
            elif dogum_yili and dy and abs(dy - dogum_yili) == 1:
                sc += 0.08
            elif dogum_yili and dy and abs(dy - dogum_yili) > 1:
                return -1.0
            if kulup_id and (bkid == kulup_id or kulup_id in self.athlete_clubs.get(sid, ())):
                sc += 0.13
            return sc

        if cands:
            scored = []
            for sid, sname, dy, cins, bkid in cands:
                sc = _score_cand(sid, dy, cins, bkid, 1.0)
                if sc >= 0:
                    scored.append((sc, sid, sname))
            scored.sort(reverse=True)
            if scored and scored[0][0] >= 0.72:
                return {"sporcu_id": scored[0][1], "sporcu_adi": scored[0][2], "match_type": match_label, "score": round(min(scored[0][0], 1.0), 3)}

        # Doğum yılı içinde benzerlik + kulüp + cinsiyet + yaş ile bulanık eşleştirme
        if dogum_yili is not None:
            pool = self.athletes_by_year.get(dogum_yili, [])
            best_sc, best_sid, best_sname = 0.0, None, None
            for sid, sname, cnorm, cins, bkid in pool:
                sim = fuzz.token_sort_ratio(norm, cnorm) / 100.0
                if sim < 0.85:
                    continue
                sc = _score_cand(sid, dogum_yili, cins, bkid, sim)
                if sc > best_sc:
                    best_sc, best_sid, best_sname = sc, sid, sname
            if best_sid is not None and best_sc >= 0.82:
                return {"sporcu_id": best_sid, "sporcu_adi": best_sname, "match_type": "FUZZY_DB", "score": round(min(best_sc, 1.0), 3)}

        return {"sporcu_id": None, "sporcu_adi": raw_name, "match_type": "NEW_CANDIDATE", "score": 0.0}

    def validate_and_enrich(self, row: Dict[str, Any], race_meta: Dict[str, Any], event_meta: Dict[str, Any]) -> Dict[str, Any]:
        """Tek bir yarış sonucu satırını DB ve tutarlılık kurallarıyla doğrular."""
        flags: List[str] = []
        conf = float(row.get("ml_confidence", 0.85))

        club_res = self.match_club(row.get("kulup_adi"))
        if club_res["match_type"] == "EXACT":
            conf += 0.05
        elif club_res["match_type"] == "FUZZY_ML":
            flags.append(f"CLUB_FUZZY({club_res['score']})")
        elif club_res["match_type"] == "NEW_CANDIDATE":
            flags.append("CLUB_NEW")
            conf -= 0.05

        is_masked = bool(row.get("sporcu_maskeli"))
        ath_res = self.match_athlete(
            raw_name=row.get("sporcu_ham"),
            dogum_yili=row.get("dogum_yili"),
            cinsiyet=race_meta.get("cinsiyet"),
            kulup_id=club_res.get("kulup_id"),
            is_masked=is_masked,
        )
        if ath_res["match_type"] in ("EXACT_DB", "UNMASKED_EXACT"):
            conf += 0.05
        elif ath_res["match_type"] == "MASKED_UNRESOLVED":
            flags.append("MASKED_UNRESOLVED")
            conf -= 0.10

        # Sert Kalite Kapıları (Strict Quality Gates)
        is_valid = True
        reject_reasons: List[str] = []

        if not race_meta.get("mesafe") or not race_meta.get("stil"):
            is_valid = False
            reject_reasons.append("MISSING_RACE_META")
            conf -= 0.35

        raw_name = row.get("sporcu_ham") or ""
        if any(ch.isdigit() for ch in raw_name) or re.search(r"^\d{1,2}[./-]\d{1,2}", raw_name):
            is_valid = False
            reject_reasons.append("INVALID_ATHLETE_NAME")
            conf -= 0.40

        # Fiziksel süre kontrolü
        mesafe = race_meta.get("mesafe")
        sec = row.get("derece_saniye")
        if row.get("zaman_kontrolu") == "GEÇERLİ":
            if sec is None or sec <= 0:
                flags.append("MISSING_TIME")
                is_valid = False
                reject_reasons.append("MISSING_TIME")
                conf -= 0.35
            elif mesafe in DISTANCE_TIME_BOUNDS:
                lo, hi = DISTANCE_TIME_BOUNDS[mesafe]
                stil = race_meta.get("stil")
                if stil and (mesafe, stil) in STYLE_DISTANCE_MIN_SECONDS:
                    lo = max(lo, STYLE_DISTANCE_MIN_SECONDS[(mesafe, stil)])
                if not (lo <= sec <= hi):
                    flags.append(f"TIME_OUT_OF_BOUNDS({sec}s/{mesafe}m)")
                    is_valid = False
                    reject_reasons.append("TIME_OUT_OF_BOUNDS")
                    conf -= 0.35

        # Ara derece tutarlılığı
        splits = row.get("ara_dereceler") or {}
        if splits and sec:
            parsed_splits = [(int(k.rstrip("m")), _parse_split_sec(v)) for k, v in splits.items()]
            parsed_splits = [(d, s) for d, s in parsed_splits if s is not None]
            parsed_splits.sort()
            if parsed_splits:
                for i in range(len(parsed_splits) - 1):
                    if parsed_splits[i][1] >= parsed_splits[i + 1][1]:
                        flags.append("SPLIT_NON_MONOTONIC")
                        conf -= 0.15
                        break
                last_d, last_s = parsed_splits[-1]
                if mesafe and last_d == mesafe and abs(last_s - sec) > 0.05:
                    flags.append(f"SPLIT_FINISH_MISMATCH({last_s}!={sec})")
                    conf -= 0.20

        # Yaş tutarlılığı
        dy = row.get("dogum_yili")
        ev_start = event_meta.get("yaris_tarihi_baslangic")
        if dy and ev_start:
            ev_yr = int(ev_start[:4])
            age = ev_yr - dy
            if not (6 <= age <= 85):
                flags.append(f"AGE_OUT_OF_BOUNDS({age})")
                is_valid = False
                reject_reasons.append("AGE_OUT_OF_BOUNDS")
                conf -= 0.30

        enriched = dict(row)
        enriched["kulup_id"] = club_res.get("kulup_id")
        enriched["kulup_adi_dogrulanmis"] = club_res.get("kulup_adi")
        enriched["kulup_eslesme"] = club_res.get("match_type")
        enriched["sporcu_id"] = ath_res.get("sporcu_id")
        enriched["sporcu_adi_dogrulanmis"] = ath_res.get("sporcu_adi")
        enriched["sporcu_eslesme"] = ath_res.get("match_type")
        enriched["confidence"] = round(max(0.0, min(1.0, conf)), 3)
        enriched["audit_flags"] = flags
        enriched["is_valid"] = is_valid
        enriched["reject_reasons"] = reject_reasons
        return enriched
