# -*- coding: utf-8 -*-
"""
vector_resultlist_parser.py
===========================
Vektör Hücre (`page.get_drawings()`) + Font Stili (`page.get_text("dict")`) tabanlı
ikincil/doğrulama Sonuç Listesi PDF ayrıştırıcısı.

Kullanım amacı:
- Canlı 5 sn akışındaki ultra-hızlı satır tabanlı `LocalResultListParser` (~3 ms/PDF)
  hızını korurken; boş zamanlarda / yarış sonu denetimlerinde (`canli_sonuc_denetle`)
  veya 0-satır kurtarma durumlarında yüksek doğruluklu geometrik çapraz kontrol sağlar.
- PDF içinde vektör tablo hücreleri bulunamazsa otomatik olarak `LocalResultListParser`'a düşer.
"""
import os
import re
from typing import Any, Dict, List, Optional, Tuple, Union

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

from sonuclar.local_resultlist_parser import LocalResultListParser


def _fold_header_label(text: str) -> str:
    """Türkçe tablo başlıklarını güvenli biçimde normalize eder ('Sıra' -> 'sira', 'FİNA' -> 'fina')."""
    t = (
        text.replace("İ", "i")
        .replace("I", "i")
        .replace("ı", "i")
        .replace("Ü", "u")
        .replace("ü", "u")
        .replace("Ö", "o")
        .replace("ö", "o")
        .replace("Ş", "s")
        .replace("ş", "s")
        .replace("Ç", "c")
        .replace("ç", "c")
        .replace("Ğ", "g")
        .replace("ğ", "g")
    )
    return re.sub(r"\s+", "", t.lower())


class VectorResultListParser:
    RE_TIME = LocalResultListParser.RE_TIME
    RE_KS = re.compile(r"^(\d+)/(\d+|[ABC])$")
    RE_INT = re.compile(r"^\d+$")
    RE_YEAR = LocalResultListParser.RE_YEAR
    RE_PAGE_FOOTER = LocalResultListParser.RE_PAGE_FOOTER
    RE_SPLIT_PAIR = LocalResultListParser.RE_SPLIT_PAIR
    RE_STATUS_START = re.compile(r"^(DSQ|DNS|DNF|EXH)\b", re.IGNORECASE)
    RE_FINAL_CODE = re.compile(r"^[ABC]$")

    HEADER_ROLE_MAP = {
        "sira": "rank",
        "rank": "rank",
        "k/s": "ks",
        "kulvar": "ks",
        "lane": "ks",
        "heat": "ks",
        "sporcu": "entity",
        "kulup": "entity",
        "takim": "entity",
        "d.yili": "year",
        "dyili": "year",
        "yb": "year",
        "derece": "time",
        "time": "time",
        "aqua": "points",
        "fina": "points",
        "pts": "points",
        "puan": "points",
    }

    def __init__(self):
        if fitz is None:
            raise ImportError("PyMuPDF (fitz) kütüphanesi gereklidir.")
        self._legacy = LocalResultListParser()

    def parse(self, pdf_source: Union[str, bytes], unmask: bool = False) -> Dict[str, Any]:
        if isinstance(pdf_source, bytes):
            doc = fitz.open(stream=pdf_source, filetype="pdf")
        elif isinstance(pdf_source, str) and os.path.exists(pdf_source):
            doc = fitz.open(pdf_source)
        else:
            raise ValueError(f"Geçersiz PDF kaynağı: {pdf_source}")

        try:
            total_pages = len(doc)
            if total_pages == 0:
                return self._empty_result(0)

            p0_lines = [l.strip() for l in self._extract_page_text(doc[0]).splitlines() if l.strip()]
            header_info = self._legacy._extract_header([p0_lines])
            header_info["toplam_sayfa"] = total_pages

            stil_lower = (header_info.get("stil") or "").lower()
            yaris_lower = (header_info.get("yaris") or "").lower()
            is_relay = (
                "bayrak" in stil_lower
                or "relay" in stil_lower
                or bool(re.search(r"\b\d+\s*x\s*\d+", yaris_lower))
            )

            p0_grid = self._extract_vector_grid(doc[0])
            if not p0_grid:
                return self._legacy.parse(pdf_source, unmask=unmask)

            results: List[Dict[str, Any]] = []
            col_roles: List[str] = []

            for pno in range(total_pages):
                page = doc[pno]
                grid = p0_grid if pno == 0 else self._extract_vector_grid(page)
                spans = self._extract_page_spans(page)

                max_grid_y = 0.0
                prev_y1 = 0.0
                if grid:
                    max_grid_y = grid[-1][1]
                    for band_idx, (y0, y1, col_bounds) in enumerate(grid):
                        # Çoklu yaş grubu tabloları arasındaki veya devam sayfası başındaki DSQ/DNS blokları
                        gap_start = prev_y1 if band_idx > 0 else (0.0 if pno > 0 else -1.0)
                        if gap_start >= 0.0 and (y0 - gap_start) > 8.0:
                            if any(
                                gap_start - 0.5 < sp["cy"] < y0 + 0.5
                                and self.RE_STATUS_START.match(sp["text"].strip())
                                for sp in spans
                            ):
                                results.extend(
                                    self._extract_dsq_in_band(page, gap_start, y0, pno + 1, is_relay=is_relay)
                                )
                        prev_y1 = y1

                        cell_spans = self._assign_spans_to_cells(spans, y0, y1, col_bounds)
                        detected_roles = self._detect_header_roles(cell_spans)
                        if detected_roles:
                            col_roles = detected_roles
                            continue

                        if not col_roles or len(cell_spans) != len(col_roles):
                            continue

                        row_dict = {role: c_spans for role, c_spans in zip(col_roles, cell_spans)}
                        parsed_row = (
                            self._parse_relay_cells(row_dict, pno + 1)
                            if is_relay
                            else self._parse_individual_cells(row_dict, pno + 1)
                        )
                        if parsed_row is not None:
                            results.append(parsed_row)

                if any(sp["y0"] > max_grid_y + 1.0 and self.RE_STATUS_START.match(sp["text"].strip()) for sp in spans):
                    results.extend(
                        self._extract_dsq_in_band(page, max_grid_y, page.rect.height, pno + 1, is_relay=is_relay)
                    )

            self._legacy._assign_temporary_ranks(results)
            results.sort(key=lambda x: (0 if x["sira"] is not None else 1, x["sira"] or 9999))

            if unmask:
                self._legacy._apply_unmasking(results, header_info.get("cinsiyet"))

            return {
                "doc_type": "sonuc_listesi",
                "musabaka_adi": header_info.get("musabaka_adi"),
                "sehir": header_info.get("sehir"),
                "tarih": header_info.get("tarih"),
                "yaris": header_info.get("yaris"),
                "tur": header_info.get("tur"),
                "cinsiyet": header_info.get("cinsiyet"),
                "mesafe": header_info.get("mesafe"),
                "stil": header_info.get("stil"),
                "yas_grubu": header_info.get("yas_grubu"),
                "toplam_sayfa": total_pages,
                "toplam_sonuc": len(results),
                "derece_alanlar": len([s for s in results if s["durum"] == "OK"]),
                "dsq_dns_sayisi": len([s for s in results if s["durum"] != "OK"]),
                "sonuclar": results,
            }
        finally:
            doc.close()

    @staticmethod
    def _empty_result(total_pages: int) -> Dict[str, Any]:
        return {
            "doc_type": "sonuc_listesi",
            "musabaka_adi": None,
            "sehir": None,
            "tarih": None,
            "yaris": None,
            "tur": None,
            "cinsiyet": None,
            "mesafe": None,
            "stil": None,
            "yas_grubu": None,
            "toplam_sayfa": total_pages,
            "toplam_sonuc": 0,
            "derece_alanlar": 0,
            "dsq_dns_sayisi": 0,
            "sonuclar": [],
        }

    # ------------------------------------------------------------------
    # Katman 1: Vektör Hücre & Span Çıkarımı
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_vector_grid(page: "fitz.Page") -> List[Tuple[float, float, List[Tuple[float, float]]]]:
        row_bands: Dict[Tuple[float, float], List[Tuple[float, float]]] = {}
        for d in page.get_drawings():
            r = d.get("rect")
            if not r or d.get("color") is None:
                continue
            if r.height < 10.0 or r.width < 18.0:
                continue
            key = (round(r.y0, 1), round(r.y1, 1))
            row_bands.setdefault(key, []).append((r.x0, r.x1))

        grid: List[Tuple[float, float, List[Tuple[float, float]]]] = []
        for (y0, y1), x_list in sorted(row_bands.items()):
            dedup_x: List[Tuple[float, float]] = []
            for cx0, cx1 in sorted(x_list):
                if not dedup_x or abs(cx0 - dedup_x[-1][0]) > 2.0 or abs(cx1 - dedup_x[-1][1]) > 2.0:
                    dedup_x.append((cx0, cx1))
            if len(dedup_x) >= 4:
                grid.append((y0, y1, dedup_x))
        return grid

    @staticmethod
    def _extract_page_text(page: "fitz.Page", clip: Optional["fitz.Rect"] = None) -> str:
        ignore_actual = getattr(fitz, "TEXT_IGNORE_ACTUALTEXT", 0)
        text_flags = fitz.TEXTFLAGS_TEXT | ignore_actual
        raw_text = page.get_text("text", clip=clip, flags=text_flags)
        if ignore_actual and "\ufffd" in raw_text:
            fallback_text = page.get_text("text", clip=clip)
            if "\ufffd" not in fallback_text:
                return fallback_text
        return raw_text

    @staticmethod
    def _extract_page_spans(page: "fitz.Page") -> List[Dict[str, Any]]:
        spans: List[Dict[str, Any]] = []
        ignore_actual = getattr(fitz, "TEXT_IGNORE_ACTUALTEXT", 0)
        dict_flags = fitz.TEXTFLAGS_DICT | ignore_actual
        pdict = page.get_text("dict", flags=dict_flags)
        if ignore_actual and any(
            "\ufffd" in (sp.get("text") or "")
            for b in pdict.get("blocks", [])
            if b.get("type", 0) == 0
            for ln in b.get("lines", [])
            for sp in ln.get("spans", [])
        ):
            fallback_dict = page.get_text("dict")
            if not any(
                "\ufffd" in (sp.get("text") or "")
                for b in fallback_dict.get("blocks", [])
                if b.get("type", 0) == 0
                for ln in b.get("lines", [])
                for sp in ln.get("spans", [])
            ):
                pdict = fallback_dict
        for b in pdict.get("blocks", []):
            if b.get("type", 0) != 0:
                continue
            for line in b.get("lines", []):
                for sp in line.get("spans", []):
                    txt = sp.get("text") or ""
                    if not txt.strip():
                        continue
                    x0, y0, x1, y1 = sp["bbox"]
                    spans.append({
                        "text": txt,
                        "x0": x0,
                        "y0": y0,
                        "x1": x1,
                        "y1": y1,
                        "cx": (x0 + x1) * 0.5,
                        "cy": (y0 + y1) * 0.5,
                        "size": round(float(sp.get("size") or 0.0), 1),
                        "font": sp.get("font") or "",
                        "color": int(sp.get("color") or 0),
                    })
        return spans

    @staticmethod
    def _assign_spans_to_cells(
        spans: List[Dict[str, Any]],
        y0: float,
        y1: float,
        col_bounds: List[Tuple[float, float]],
    ) -> List[List[Dict[str, Any]]]:
        cells: List[List[Dict[str, Any]]] = [[] for _ in col_bounds]
        for sp in spans:
            if not (y0 - 0.5 <= sp["cy"] <= y1 + 0.5):
                continue
            cx = sp["cx"]
            for idx, (cx0, cx1) in enumerate(col_bounds):
                if cx0 - 1.0 <= cx <= cx1 + 1.0:
                    cells[idx].append(sp)
                    break
        return cells

    @classmethod
    def _detect_header_roles(cls, cell_spans: List[List[Dict[str, Any]]]) -> Optional[List[str]]:
        roles: List[str] = []
        matched = 0
        for c_spans in cell_spans:
            raw = " ".join(sp["text"].strip() for sp in sorted(c_spans, key=lambda s: (s["y0"], s["x0"])))
            key = _fold_header_label(raw)
            role = cls.HEADER_ROLE_MAP.get(key)
            if role:
                matched += 1
                roles.append(role)
            else:
                roles.append(f"unknown_{len(roles)}")
        if matched >= 3 and "time" in roles and ("rank" in roles or "ks" in roles):
            return roles
        return None

    # ------------------------------------------------------------------
    # Katman 2: Hücre İçi Satır Birleştirme
    # ------------------------------------------------------------------

    @staticmethod
    def _spans_to_lines(cell_spans: List[Dict[str, Any]], y_tol: float = 3.0) -> List[List[Dict[str, Any]]]:
        if not cell_spans:
            return []
        ordered = sorted(cell_spans, key=lambda s: (s["y0"], s["x0"]))
        lines: List[List[Dict[str, Any]]] = [[ordered[0]]]
        for sp in ordered[1:]:
            if abs(sp["y0"] - lines[-1][0]["y0"]) <= y_tol:
                lines[-1].append(sp)
            else:
                lines.append([sp])
        for ln in lines:
            ln.sort(key=lambda s: s["x0"])
        return lines

    @staticmethod
    def _join_line_spans(line_spans: List[Dict[str, Any]]) -> str:
        if not line_spans:
            return ""
        parts: List[str] = []
        prev_x1: Optional[float] = None
        for sp in line_spans:
            t = sp["text"]
            if not parts:
                parts.append(t)
            else:
                gap = sp["x0"] - (prev_x1 if prev_x1 is not None else sp["x0"])
                if parts[-1].endswith("*") and t.startswith("*") and gap < 4.0:
                    parts.append(t)
                elif gap > 1.8 and not parts[-1].endswith(" ") and not t.startswith(" "):
                    parts.append(" " + t)
                else:
                    parts.append(t)
            prev_x1 = sp["x1"]
        return re.sub(r"\s+", " ", "".join(parts)).strip()

    @classmethod
    def _cell_plain_text(cls, cell_spans: List[Dict[str, Any]]) -> str:
        lines = cls._spans_to_lines(cell_spans)
        return " ".join(cls._join_line_spans(ln) for ln in lines).strip()

    # ------------------------------------------------------------------
    # Katman 3: Yarış Türüne Özel Hücre Yorumlayıcıları
    # ------------------------------------------------------------------

    @classmethod
    def _parse_rank_and_ks(
        cls, row_dict: Dict[str, List[Dict[str, Any]]]
    ) -> Tuple[Optional[int], Optional[int], Optional[int], Optional[str]]:
        sira: Optional[int] = None
        kulvar: Optional[int] = None
        seri: Optional[int] = None
        final_kodu: Optional[str] = None

        rank_txt = cls._cell_plain_text(row_dict.get("rank", []))
        if cls.RE_INT.match(rank_txt):
            sira = int(rank_txt)

        ks_txt = cls._cell_plain_text(row_dict.get("ks", []))
        if cls.RE_KS.match(ks_txt):
            kulvar, seri, final_kodu = LocalResultListParser._parse_ks_token(ks_txt)
        elif cls.RE_INT.match(ks_txt) and 0 <= int(ks_txt) <= 10:
            kulvar = int(ks_txt)

        return sira, kulvar, seri, final_kodu

    @classmethod
    def _parse_individual_cells(
        cls, row_dict: Dict[str, List[Dict[str, Any]]], pno: int
    ) -> Optional[Dict[str, Any]]:
        sira, kulvar, seri, final_kodu = cls._parse_rank_and_ks(row_dict)

        year_txt = cls._cell_plain_text(row_dict.get("year", []))
        d_yili = year_txt if cls.RE_YEAR.match(year_txt) else None

        pts_txt = cls._cell_plain_text(row_dict.get("points", []))
        fina_puan = int(pts_txt) if re.match(r"^\d{1,4}$", pts_txt) else None

        # Derece hücresi: önce split satırlarının üzerine oturabilen A/B/C rozetini ayır
        derece: Optional[str] = None
        split_texts: List[str] = []
        baraj_lines: List[str] = []
        filtered_time_spans: List[Dict[str, Any]] = []
        for sp in row_dict.get("time", []):
            st = sp["text"].strip()
            if cls.RE_FINAL_CODE.match(st) and sp["size"] >= 6.5:
                if final_kodu is None:
                    final_kodu = st
                continue
            filtered_time_spans.append(sp)

        for ln in cls._spans_to_lines(filtered_time_spans):
            lt = cls._join_line_spans(ln)
            max_size = max(sp["size"] for sp in ln)
            if cls.RE_FINAL_CODE.match(lt):
                if final_kodu is None:
                    final_kodu = lt
            elif LocalResultListParser._is_baraj_line(lt):
                baraj_lines.append(lt)
            elif max_size <= 6.8 or cls.RE_SPLIT_PAIR.search(lt) or "|" in lt:
                split_texts.append(lt)
            elif cls.RE_TIME.match(lt) and derece is None:
                derece = lt
            else:
                m_tf = re.match(r"^((?:\d{1,2}:)?\d{2}[.,]\d{2})\s+([ABC])$", lt)
                if m_tf:
                    derece = derece or m_tf.group(1)
                    final_kodu = final_kodu or m_tf.group(2)

        # Sporcu hücresi: baraj etiketi (yeşil / 6pt) split'ten ÖNCE kontrol edilir!
        entity_spans = row_dict.get("entity", [])
        name_spans: List[Dict[str, Any]] = []
        club_lines: List[str] = []

        for ln in cls._spans_to_lines(entity_spans):
            lt = cls._join_line_spans(ln)
            if not lt:
                continue
            max_size = max(sp["size"] for sp in ln)
            dominant_color = ln[0]["color"]

            # 1. Baraj etiketi (örn. '16-17-18 YAŞ BARAJ', yeşil color=32768, 6pt)
            if LocalResultListParser._is_baraj_line(lt) or (dominant_color == 32768 and max_size <= 7.5):
                baraj_lines.append(lt)
            # 2. Ara dereceler (splitler): <= 6.8pt veya '50m 27.04 | ...'
            elif max_size <= 6.8 or cls.RE_SPLIT_PAIR.search(lt) or "|" in lt or re.match(r"^\d+\s*m\s*:?$", lt, re.IGNORECASE):
                split_texts.append(lt)
            # 3. Kulüp adı: 7.0..8.8pt veya gri metin
            elif max_size <= 8.8 or (dominant_color != 0 and name_spans):
                club_lines.append(lt)
            # 4. Sporcu adı: >= 9.0pt siyah
            else:
                name_spans.extend(ln)

        athlete_lines = [cls._join_line_spans(ln) for ln in cls._spans_to_lines(name_spans, y_tol=4.5)]
        athlete_name = LocalResultListParser._join_athlete_parts(athlete_lines)
        club = " ".join(club_lines).strip() or None
        baraj = " ".join(baraj_lines).strip() or None

        if derece is None or not athlete_name:
            return None

        ara_dereceler: Dict[str, str] = {}
        if split_texts:
            joined_sp = " ".join(split_texts)
            for dm, st in cls.RE_SPLIT_PAIR.findall(joined_sp):
                ara_dereceler[f"{dm}m"] = st.replace(",", ".")

        if re.search(r"(?:türkiye\s+rekor|rekorlar[ıi]|world\s+record|european\s+record|\brekor\b)", athlete_name or "", re.IGNORECASE):
            return None

        return {
            "sira": sira,
            "kulvar": kulvar,
            "seri": seri,
            "dogum_yili": d_yili,
            "sporcu": athlete_name,
            "kulup": club,
            "derece": derece,
            "puan": fina_puan,
            "durum": "OK",
            "notlar": baraj,
            "final_kodu": final_kodu,
            "ara_dereceler": ara_dereceler or None,
            "sayfa": pno,
        }

    @classmethod
    def _parse_relay_cells(
        cls, row_dict: Dict[str, List[Dict[str, Any]]], pno: int
    ) -> Optional[Dict[str, Any]]:
        sira, kulvar, seri, _ = cls._parse_rank_and_ks(row_dict)

        pts_txt = cls._cell_plain_text(row_dict.get("points", []))
        fina_puan = int(pts_txt) if re.match(r"^\d{1,4}$", pts_txt) else None

        derece: Optional[str] = None
        for ln in cls._spans_to_lines(row_dict.get("time", [])):
            lt = cls._join_line_spans(ln)
            if cls.RE_TIME.match(lt):
                derece = lt
                break

        club_parts: List[str] = []
        swimmer_parts: List[str] = []
        for ln in cls._spans_to_lines(row_dict.get("entity", [])):
            lt = cls._join_line_spans(ln)
            if not lt:
                continue
            max_size = max(sp["size"] for sp in ln)
            if max_size <= 7.2 or "*" in lt or re.search(r"\(\s*(?:\d{1,2}:)?\d{2}[.,]\d{2}\s*\)", lt):
                swimmer_parts.append(lt)
            else:
                club_parts.append(lt)

        club = " ".join(club_parts).strip()
        if derece is None or not club or re.search(r"(?:türkiye\s+rekor|rekorlar[ıi]|world\s+record|european\s+record|\brekor\b)", club, re.IGNORECASE):
            return None

        if re.search(r"(?:türkiye\s+rekor|rekorlar[ıi]|world\s+record|european\s+record|\brekor\b)", athlete_name or "", re.IGNORECASE):
            return None

        return {
            "sira": sira,
            "kulvar": kulvar,
            "seri": seri,
            "dogum_yili": None,
            "sporcu": club,
            "kulup": club,
            "derece": derece,
            "puan": fina_puan,
            "durum": "OK",
            "notlar": " ".join(swimmer_parts).strip(),
            "sayfa": pno,
        }

    # ------------------------------------------------------------------
    # Katman 4: Tablo Arası / Altı DSQ, DNS, DNF, EXH Blokları
    # ------------------------------------------------------------------

    def _extract_dsq_in_band(
        self, page: "fitz.Page", min_y: float, max_y: float, pno: int, is_relay: bool
    ) -> List[Dict[str, Any]]:
        clip = fitz.Rect(0, min_y + 0.5, page.rect.width, max_y - 0.5)
        raw_below = self._extract_page_text(page, clip=clip)
        if not raw_below or not raw_below.strip():
            return []

        dsq_lines: List[str] = []
        in_dsq = False
        for ln in raw_below.splitlines():
            t = ln.strip()
            if not t:
                continue
            if (
                self.RE_PAGE_FOOTER.match(t)
                or "Türkiye Yüzme Federasyonu" in t
                or "Bu dosya" in t
                or "Splash Meet Manager" in t
                or "Registered to" in t
                or re.match(r"^Sayfa\s+\d+/\d+$", t, re.IGNORECASE)
            ):
                continue
            if not in_dsq and self.RE_STATUS_START.match(t):
                in_dsq = True
            if in_dsq:
                dsq_lines.append(t)

        if not dsq_lines:
            return []

        full_dsq = " ".join(dsq_lines)
        out: List[Dict[str, Any]] = []
        for part in re.split(r"(?=(?:^|\s)(?:DSQ|DNS|DNF|EXH)\s+)", full_dsq, flags=re.IGNORECASE):
            part = part.strip()
            if part:
                out.extend(self._legacy._parse_dsq_block(part, pno, is_relay=is_relay))
        return out


def parse_resultlist_pdf_vector(pdf_source: Union[str, bytes], unmask: bool = False) -> Dict[str, Any]:
    return VectorResultListParser().parse(pdf_source, unmask=unmask)
