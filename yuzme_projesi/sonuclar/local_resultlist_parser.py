# -*- coding: utf-8 -*-
"""
local_resultlist_parser.py
==========================
Yerel (Local) PDF Sonuç Listesi (ResultList) Ayrıştırıcı.
Gemini veya harici yapay zeka API'si kullanmadan tamamen yerel PyMuPDF (fitz)
ve regex tabanlı kurallarla TYF ve Okul Sporları Sonuç Listesi PDF'lerini parse eder.

Özellikler:
- Okul Sporları ve TYF Sonuç Listesi formatlarını tam destekler.
- Sıra, Kulvar/Seri (K/S), Doğum Yılı, Maskeli Sporcu Adı, Kulüp, Derece ve FINA puanlarını eksiksiz çıkarır.
- DSQ (Diskalifiye), DNS (Yarışa Başlamadı), DNF (Terk), EXH (Değerlendirme Dışı) durumlarını ayrıştırır.
- Sayfa bölünmelerinden etkilenmez, çok sayfalı yarış sonuçlarını bir bütün olarak toplar.
- Opsiyonel olarak yerel veritabanından 'unmasking' (maske kaldırma) yaparak gerçek sporcu adını eşleştirir.
"""

import os
import sys
import re
import json
import logging
from typing import Dict, List, Any, Optional, Union

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

logger = logging.getLogger("local_resultlist_parser")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


_ROUND_PATTERNS = (
    (re.compile(r"\b(?:h[ıi]zl[ıi]\s+seri|fastest\s+heat)\b", re.IGNORECASE), "Hızlı Seri"),
    (re.compile(r"\b(?:yava[şs]\s+seri|slow(?:er)?\s+heats?)\b", re.IGNORECASE), "Yavaş Seri"),
    (re.compile(r"\bswim[\s-]*off\b", re.IGNORECASE), "Swim-Off"),
    (re.compile(r"\b(?:timed\s+final|zaman\s+final[ıi])\b", re.IGNORECASE), "Timed Final"),
    (re.compile(r"\b(?:a\s+final|final\s+a)\b", re.IGNORECASE), "A Final"),
    (re.compile(r"\b(?:b\s+final|final\s+b)\b", re.IGNORECASE), "B Final"),
    (re.compile(r"\b(?:yar[ıi]\s+final|semi[\s-]*final)\b", re.IGNORECASE), "Yarı Final"),
    (re.compile(r"\b(?:[öo]n\s+eleme|prelim(?:inary)?|heats?)\b", re.IGNORECASE), "Ön Eleme"),
    (re.compile(r"\bfinal\b", re.IGNORECASE), "Final"),
)


def extract_race_round(text: Optional[str]) -> Optional[str]:
    """Yarış başlığı veya HTML satır ipucundan tur/kategori bilgisini ayıklar."""
    if not text:
        return None
    norm = (
        str(text)
        .replace("İ", "i")
        .replace("I", "ı")
        .replace("Ö", "ö")
        .replace("Ü", "ü")
        .replace("Ş", "ş")
        .replace("Ğ", "ğ")
        .replace("Ç", "ç")
    )
    for pattern, canonical in _ROUND_PATTERNS:
        if pattern.search(norm):
            return canonical
    return None


class LocalResultListParser:
    """
    Yerel Sonuç Listesi (ResultList) PDF Ayrıştırıcı (Regex Tabanlı).
    """

    RE_TIME = re.compile(r"^(?:(\d{1,2}):)?(\d{2})[.,](\d{2})$")
    RE_KS = re.compile(r"^(\d+)/(\d+|[ABC])$")
    RE_INT = re.compile(r"^\d+$")
    RE_YEAR = re.compile(r"^(19\d\d|20[01]\d|202\d|\d{2})$")
    RE_YEAR_PREFIX = re.compile(r"^(19\d\d|20[01]\d|202\d)([A-Za-zçğıöşüÇĞİÖŞÜ*].*)$")
    RE_DATE = re.compile(r"(\d{2}[./-]\d{2}[./-]\d{4})")
    RE_EVENT_INFO = re.compile(
        r"(Erkekler|Kadınlar|Bayanlar|Kızlar|Karışık|Karma|Mixed|Mix|Men|Women|Boys|Girls)\s*,?\s*(\d+\s*x\s*\d+|\d+)\s*m\s+([A-Za-zçğıöşüÇĞİÖŞÜ]+)(?:\s+(Bayrak|Relay))?",
        re.IGNORECASE,
    )
    RE_TABLE_HEADER = re.compile(
        r"^(Sıra|Kulvar|K/S|Sporcu|D\.Yılı|Kulüp|Derece|Fina|Rank|Lane|Heat|Time|Pts)$",
        re.IGNORECASE,
    )
    RE_RECORD_LINE = re.compile(r"(?:türkiye\s+rekor|rekorlar[ıi]|world\s+record|european\s+record|\brekor\b)", re.IGNORECASE)
    RE_PAGE_FOOTER = re.compile(
        r"^(Sayfa\s+\d+/\d+|\d{2}[./-]\d{2}[./-]\d{4}\s+\d{2}:\d{2}\s*-\s*Sayfa\s+\d+|Türkiye Yüzme Federasyonu|Bu dosya.*oluşturuldu\.?|Splash Meet Manager.*|Registered to.*)$",
        re.IGNORECASE,
    )
    RE_NUMERIC_ONLY = re.compile(r"^\d{1,3}$")
    RE_FINAL_CODE = re.compile(r"^[ABC]$")
    RE_STATUS_INLINE = re.compile(r"^(DQ|DSQ|DNS|DNF|EXH|SW\s*\d+(?:\.\d+)*)$", re.IGNORECASE)
    RE_SPLIT_LINE = re.compile(
        r"^(?:\|\s*)?\d+\s*m\s*:?\s*(?:(?:\d{1,2}:)?\d{2}[.,]\d{2})\b",
        re.IGNORECASE,
    )
    RE_SPLIT_PAIR = re.compile(
        r"(\d+)\s*m\s*:?\s*((?:\d{1,2}:)?\d{2}[.,]\d{2})",
        re.IGNORECASE,
    )
    RE_STATUS_START = re.compile(r"^(DSQ|DNS|DNF|EXH)\s+(.+)$", re.IGNORECASE)

    def __init__(self):
        if fitz is None:
            raise ImportError("PyMuPDF (fitz) kütüphanesi gereklidir.")

    def parse(self, pdf_source: Union[str, bytes], unmask: bool = False) -> Dict[str, Any]:
        """
        Sonuç listesi PDF'ini yerel olarak düz metin + regex ile ayrıştırır.
        """
        if isinstance(pdf_source, bytes):
            doc = fitz.open(stream=pdf_source, filetype="pdf")
        elif isinstance(pdf_source, str) and os.path.exists(pdf_source):
            doc = fitz.open(pdf_source)
        else:
            raise ValueError(f"Geçersiz PDF kaynağı: {pdf_source}")

        try:
            total_pages = len(doc)
            page_lines_list: List[List[str]] = []
            ignore_actual = getattr(fitz, "TEXT_IGNORE_ACTUALTEXT", 0)
            text_flags = fitz.TEXTFLAGS_TEXT | ignore_actual
            for pno in range(total_pages):
                page = doc[pno]
                raw_text = page.get_text("text", flags=text_flags)
                if ignore_actual and "\ufffd" in raw_text:
                    fallback_text = page.get_text("text")
                    if "\ufffd" not in fallback_text:
                        raw_text = fallback_text
                lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
                page_lines_list.append(lines)

            header_info = self._extract_header(page_lines_list)
            header_info["toplam_sayfa"] = total_pages

            sonuclar = self._extract_results(page_lines_list, header_info)

            # Sıralamaya göre düzenle (önce derece alanlar, sonra DSQ/DNS/DNF/EXH)
            sonuclar.sort(key=lambda x: (0 if x["sira"] is not None else 1, x["sira"] or 9999))

            # Opsiyonel Unmasking
            if unmask:
                self._apply_unmasking(sonuclar, header_info.get("cinsiyet"))

            return {
                "tur": "sonuc_listesi",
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
                "toplam_sonuc": len(sonuclar),
                "derece_alanlar": len([s for s in sonuclar if s["durum"] == "OK"]),
                "dsq_dns_sayisi": len([s for s in sonuclar if s["durum"] != "OK"]),
                "sonuclar": sonuclar,
            }
        finally:
            doc.close()

    def _extract_header(self, page_lines_list: List[List[str]]) -> Dict[str, Any]:
        info: Dict[str, Any] = {
            "musabaka_adi": None,
            "sehir": None,
            "tarih": None,
            "yaris": None,
            "tur": None,
            "cinsiyet": None,
            "mesafe": None,
            "stil": None,
            "yas_grubu": None,
        }

        if not page_lines_list:
            return info

        for l in page_lines_list[0][:15]:
            if "Splash Meet Manager" in l or "Registered to" in l:
                continue

            if not info["musabaka_adi"] and len(l) > 5 and not self.RE_DATE.search(l) and "Sonuçlar" not in l:
                info["musabaka_adi"] = l

            if not info["sehir"] and "Splash Meet Manager" not in l and "Registered to" not in l:
                m_city = re.match(r"^([A-Za-zçğıöşüÇĞİÖŞÜ\s]{3,25}),\s*\d{1,2}\.", l)
                if m_city:
                    info["sehir"] = m_city.group(1).strip()

            if not info["tarih"]:
                m_dt = self.RE_DATE.search(l)
                if m_dt:
                    info["tarih"] = m_dt.group(1)

            if not info["yaris"]:
                m_ev = self.RE_EVENT_INFO.search(l)
                if m_ev:
                    g_raw = m_ev.group(1).lower()
                    if g_raw.startswith(("erkek", "men", "boy")):
                        info["cinsiyet"] = "Erkek"
                    elif g_raw.startswith(("karışık", "karisik", "karma", "mix")):
                        info["cinsiyet"] = "Karma"
                    else:
                        info["cinsiyet"] = "Kadın"
                    dist_str = m_ev.group(2).replace(" ", "")
                    if "x" in dist_str.lower():
                        nums = [int(n) for n in re.findall(r"\d+", dist_str)]
                        info["mesafe"] = nums[0] * nums[1] if len(nums) >= 2 else 400
                        raw_stil = m_ev.group(3).capitalize()
                        info["stil"] = f"{raw_stil} Bayrak" if "Bayrak" not in raw_stil else raw_stil
                    else:
                        info["mesafe"] = int(dist_str)
                        raw_stil = m_ev.group(3).capitalize()
                        if m_ev.group(4) or "bayrak" in l.lower():
                            info["stil"] = f"{raw_stil} Bayrak" if "Bayrak" not in raw_stil else raw_stil
                        else:
                            info["stil"] = raw_stil
                    info["yaris"] = f"{info['cinsiyet']} {info['mesafe']}m {info['stil']}"

            if not info["tur"] and l != info["musabaka_adi"]:
                if not re.search(r"\b(?:m[üu]sabaka|[şs]ampiyona|se[çc]me|ligi|turnuva)\b", l, re.IGNORECASE):
                    detected_round = extract_race_round(l)
                    if detected_round:
                        info["tur"] = detected_round

            if "baraj" in l.lower() and not info["yas_grubu"] and not self.RE_TABLE_HEADER.match(l):
                info["yas_grubu"] = l

        return info

    def _is_header_or_noise(self, line: str, header_info: Dict[str, Any]) -> bool:
        return (
            line == header_info.get("musabaka_adi")
            or line == header_info.get("yas_grubu")
            or line == header_info.get("yaris")
            or "Sonuçlar" in line
            or bool(self.RE_EVENT_INFO.search(line))
        )

    @staticmethod
    def _join_athlete_parts(parts: List[str]) -> str:
        athlete_parts: List[str] = []
        for rl in parts:
            rl = rl.strip()
            if not rl:
                continue
            if not athlete_parts:
                athlete_parts.append(rl)
            elif rl.startswith("*") and athlete_parts[-1].endswith("*"):
                athlete_parts[-1] += rl
            elif rl == "*":
                athlete_parts[-1] += rl
            else:
                athlete_parts.append(rl)
        joined = re.sub(r"\s+", " ", " ".join(athlete_parts)).strip()
        return re.sub(r"^\d+\s+", "", joined).strip()

    def _parse_dsq_block(self, full_txt: str, page_no: int, is_relay: bool = False) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        tokens = re.split(
            r"(?<=\))\s*(?=(?:DSQ|DNS|DNF|EXH)\b)|(?<=[a-zçğıöşü])\s+(?=(?:DSQ|DNS|DNF|EXH)\b)",
            full_txt,
            flags=re.IGNORECASE,
        )
        for token in tokens:
            token = token.strip()
            if not token:
                continue
            m_st = re.match(r"^(DSQ|DNS|DNF|EXH)\s+(.*)", token, re.IGNORECASE)
            if not m_st:
                continue
            status = m_st.group(1).upper()
            rest = m_st.group(2).strip()

            # Sondaki yaş grubu parantezini (ör. '(13 Yaş ve üzeri)') ayır
            rest = re.sub(r"\s*\([^)]*?\bya[sş]\b[^)]*\)\s*$", "", rest, flags=re.IGNORECASE).strip()

            reason = None
            m_reason = re.search(
                r"\((?:\d{1,2}:\d{2}\s*-\s*)?(?:SW\b|sw\b|KURBAĞALAMA|SERBEST|KELEBEK|SIRT|Bayrak|Takım).*\)$",
                rest,
                flags=re.DOTALL | re.IGNORECASE,
            )
            if not m_reason:
                m_reason = re.search(
                    r"\([^)]*?(?:yaptığından|atılmadığından|dokunmadan|dokunmayarak|hatalı|erken|tutarak|bekledi|ihlal|kural|SW)[^)]*?\)$",
                    rest,
                    flags=re.DOTALL | re.IGNORECASE,
                )
            if not m_reason:
                m_reason = re.search(r"\(([^)]+)\)$", rest)
            if m_reason:
                reason = rest[m_reason.start():].strip("() ")
                rest = rest[:m_reason.start()].strip()
            else:
                # Kapanış parantezi satır sonunda kesilmiş DSQ notu: '...  (Dönüşte veya bitirişte...'
                m_unclosed = re.search(r"\s+\((?!Tk\))([^()]{8,})$", rest, flags=re.IGNORECASE)
                if m_unclosed:
                    reason = m_unclosed.group(1).strip()
                    rest = rest[:m_unclosed.start()].strip()
                else:
                    # Parantezsiz veya açılış parantezi kırpılmış DSQ notu: '... atılmadığından - STARTTAN ...'
                    m_bare_reason = re.search(
                        r"\s+(?:[a-zçğıöşü]+ığından|atılmadığından|hatalı\s+çıkış|erken\s+çıkış|starttan\s+sonra)\b.*$",
                        rest,
                        flags=re.IGNORECASE,
                    )
                    if m_bare_reason:
                        reason = m_bare_reason.group(0).strip(" )")
                        rest = rest[:m_bare_reason.start()].strip()

            kulvar_val: Optional[int] = None
            seri_val: Optional[int] = None
            final_kodu_val: Optional[str] = None
            d_yili_val: Optional[str] = None

            m_ks = re.match(r"^(\d+)/(\d+|[ABC])\s+(.*)$", rest)
            if m_ks:
                kulvar_val = int(m_ks.group(1))
                s_part = m_ks.group(2)
                if s_part.isdigit():
                    seri_val = int(s_part)
                else:
                    final_kodu_val = s_part
                rest = m_ks.group(3).strip()

            m_dy = re.match(r"^(19\d\d|20\d\d)\s+(.*)$", rest)
            if m_dy:
                d_yili_val = m_dy.group(1)
                rest = m_dy.group(2).strip()

            sporcu_val = rest
            kulup_val = rest if ("(Tk)" in rest or is_relay) else None
            if " - " in rest:
                sp_part, cl_part = rest.split(" - ", 1)
                if is_relay:
                    if sp_part.strip() and len(cl_part.strip()) > 2:
                        sporcu_val = sp_part.strip()
                        kulup_val = sporcu_val
                        reason = f"{cl_part.strip()} {reason}".strip() if reason else cl_part.strip()
                elif not kulup_val:
                    if sp_part.strip() and len(cl_part.strip()) > 2:
                        sporcu_val = sp_part.strip()
                        kulup_val = cl_part.strip()

            if sporcu_val:
                m_open_clock = re.search(r"\s+\((\d{1,2}:\d{2})$", sporcu_val)
                if m_open_clock:
                    sporcu_val = sporcu_val[:m_open_clock.start()].strip()
                    if is_relay:
                        kulup_val = sporcu_val
                    reason = f"{m_open_clock.group(1)} - {reason}".strip(" -") if reason else m_open_clock.group(1)

            results.append({
                "sira": None,
                "kulvar": kulvar_val,
                "seri": seri_val,
                "dogum_yili": d_yili_val,
                "sporcu": sporcu_val,
                "kulup": kulup_val,
                "derece": None,
                "puan": None,
                "durum": status,
                "notlar": reason,
                "final_kodu": final_kodu_val,
                "sayfa": page_no,
            })
        return results

    @staticmethod
    def _time_to_seconds(time_str: str) -> float:
        """Derece metnini (ör. '1:05.23' veya '29.45') saniyeye çevirir."""
        if not time_str:
            return float("inf")
        clean = time_str.strip().replace(",", ".")
        parts = clean.split(":")
        try:
            if len(parts) == 2:
                return int(parts[0]) * 60.0 + float(parts[1])
            return float(parts[0])
        except ValueError:
            return float("inf")

    @classmethod
    def _assign_temporary_ranks(cls, results: List[Dict[str, Any]]) -> None:
        """PDF'te hiç sıra (rank) yoksa OK sonuçlarını dereceye göre geçici olarak sıralar."""
        ok_rows = [r for r in results if r.get("durum") == "OK" and r.get("derece")]
        if not ok_rows or any(r.get("sira") is not None for r in ok_rows):
            return
        ranked = sorted(
            enumerate(ok_rows),
            key=lambda item: (cls._time_to_seconds(item[1]["derece"]), item[0]),
        )
        prev_sec: Optional[float] = None
        current_rank = 0
        for pos, (_, row) in enumerate(ranked, start=1):
            sec = cls._time_to_seconds(row["derece"])
            if prev_sec is None or abs(sec - prev_sec) > 1e-6:
                current_rank = pos
                prev_sec = sec
            row["sira"] = current_rank

    def _parse_relay_after_lane(
        self,
        lines: List[str],
        idx: int,
        n_lines: int,
        sira: Optional[int],
        kulvar: Optional[int],
        seri: Optional[int],
        pno: int,
    ):
        """Kulvar/KS bilgisinden sonraki bayrak satırlarını (Format A ve B) ayrıştırır."""
        if idx >= n_lines:
            return None, idx

        derece = None
        club = ""
        fina_puan = None

        if self.RE_TIME.match(lines[idx]):
            derece = lines[idx]
            idx += 1

            if idx < n_lines and re.match(r"^\d{2,4}$", lines[idx]):
                fina_puan = int(lines[idx])
                idx += 1

            club_parts: List[str] = []
            while (
                idx < n_lines
                and len(club_parts) < 2
                and not self.RE_INT.match(lines[idx])
                and not self.RE_TIME.match(lines[idx])
                and not self.RE_STATUS_START.match(lines[idx])
                and not self.RE_PAGE_FOOTER.match(lines[idx])
                and not self.RE_TABLE_HEADER.match(lines[idx])
                and not self.RE_SPLIT_LINE.match(lines[idx])
                and not re.match(r"^\d{2,4}$", lines[idx])
                and (
                    not club_parts
                    or (
                        "*" not in lines[idx]
                        and "," not in lines[idx]
                        and not re.search(r"\(\s*(?:\d{1,2}:)?\d{2}[.,]\d{2}\s*\)", lines[idx])
                    )
                )
            ):
                club_parts.append(re.sub(r"\s+", " ", lines[idx]).strip())
                idx += 1
            club = " ".join(club_parts).strip()

            if (
                fina_puan is None
                and idx < n_lines
                and re.match(r"^\d{2,4}$", lines[idx])
                and not (
                    idx + 2 < n_lines
                    and (self.RE_INT.match(lines[idx + 1]) or self.RE_KS.match(lines[idx + 1]))
                    and not (self.RE_INT.match(lines[idx + 2]) or self.RE_KS.match(lines[idx + 2]))
                )
            ):
                fina_puan = int(lines[idx])
                idx += 1
        else:
            t_idx = None
            scan = idx
            limit = min(n_lines, idx + 5)
            while scan < limit:
                sl = lines[scan]
                if self.RE_TIME.match(sl):
                    t_idx = scan
                    break
                if (
                    self.RE_INT.match(sl)
                    or self.RE_STATUS_START.match(sl)
                    or self.RE_PAGE_FOOTER.match(sl)
                    or self.RE_TABLE_HEADER.match(sl)
                    or self.RE_SPLIT_LINE.match(sl)
                ):
                    break
                scan += 1
            if t_idx is not None and t_idx > idx:
                club = re.sub(r"\s+", " ", " ".join(lines[idx:t_idx])).strip()
                derece = lines[t_idx]
                idx = t_idx + 1
                if (
                    idx < n_lines
                    and re.match(r"^\d{2,4}$", lines[idx])
                    and not (
                        idx + 2 < n_lines
                        and (self.RE_INT.match(lines[idx + 1]) or self.RE_KS.match(lines[idx + 1]))
                        and not (self.RE_INT.match(lines[idx + 2]) or self.RE_KS.match(lines[idx + 2]))
                    )
                ):
                    fina_puan = int(lines[idx])
                    idx += 1

        if derece is None:
            return None, idx

        swimmer_notes: List[str] = []
        while idx < n_lines:
            nxt = lines[idx]
            if (
                self.RE_PAGE_FOOTER.match(nxt)
                or self.RE_STATUS_START.match(nxt)
                or self.RE_TABLE_HEADER.match(nxt)
                or self.RE_INT.match(nxt)
                or self.RE_KS.match(nxt)
            ):
                break
            swimmer_notes.append(nxt)
            idx += 1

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
            "notlar": " ".join(swimmer_notes).strip(),
            "sayfa": pno,
        }, idx

    def _is_split_block_line(self, lines: List[str], scan: int, n_lines: int, prev_ended_with_dist: bool) -> bool:
        """Satırın ara zaman (split) bloğunun bir parçası olup olmadığını belirler."""
        sl = lines[scan]
        if (
            self.RE_PAGE_FOOTER.match(sl)
            or self.RE_TABLE_HEADER.match(sl)
            or self.RE_STATUS_START.match(sl)
            or self.RE_KS.match(sl)
            or self.RE_EVENT_INFO.search(sl)
        ):
            return False
        if self.RE_SPLIT_LINE.match(sl):
            return True
        if "|" in sl and (
            self.RE_SPLIT_PAIR.search(sl)
            or re.search(r"\b(?:\d{1,2}:)?\d{2}[.,]\d{2}\b", sl)
            or re.search(r"\b\d+\s*m\s*:?$", sl, re.IGNORECASE)
        ):
            return True
        if prev_ended_with_dist and self.RE_TIME.match(sl):
            return True
        if (
            re.match(r"^(?:\|\s*)?\d+\s*m\s*:?$", sl, re.IGNORECASE)
            and scan + 1 < n_lines
            and self.RE_TIME.match(lines[scan + 1])
        ):
            return True
        return False

    def _collect_splits(self, lines: List[str], scan: int, n_lines: int) -> tuple:
        """Çok satırlı veya satır sonundan taşan ara zaman (split) bloklarını toplar."""
        split_lines: List[str] = []
        prev_ended_with_dist = False
        while scan < n_lines and self._is_split_block_line(lines, scan, n_lines, prev_ended_with_dist):
            sl = lines[scan]
            split_lines.append(sl)
            prev_ended_with_dist = bool(re.search(r"\b\d+\s*m\s*:?$", sl, re.IGNORECASE))
            scan += 1

        ara_dereceler: Dict[str, str] = {}
        if split_lines:
            joined = " ".join(split_lines)
            for dist_m, split_time in self.RE_SPLIT_PAIR.findall(joined):
                ara_dereceler[f"{dist_m}m"] = split_time.replace(",", ".")
        return ara_dereceler, scan

    @staticmethod
    def _is_baraj_line(txt: str) -> bool:
        low = txt.strip().lower()
        if "baraj" in low:
            return True
        is_club_kw = any(
            k in low
            for k in (
                "kulüb",
                "kulub",
                "s.k",
                "sk",
                "belediye",
                "kolej",
                "derne",
                "akademi",
                "üniversite",
                "gençlik",
            )
        )
        if is_club_kw:
            return False
        if any(k in low for k in ("katilim", "katılım", "harcirah", "harcırah")) and any(
            k in low for k in ("lcm", "scm", "yaş", "yas")
        ):
            return True
        if re.search(r"\b(?:LCM|SCM)\b", txt):
            return True
        return False

    @classmethod
    def _parse_ks_token(cls, token: str) -> tuple:
        """'4/2' -> (4, 2, None); '4/A' -> (4, None, 'A') biçiminde ayrıştırır."""
        k_str, s_str = token.split("/", 1)
        if s_str.isdigit():
            return int(k_str), int(s_str), None
        return int(k_str), None, s_str.upper()

    def _parse_individual_tail(
        self,
        lines: List[str],
        cur: int,
        n_lines: int,
        sira: Optional[int],
        kulvar: Optional[int],
        seri: Optional[int],
        d_yili: Optional[str],
        prefixed_name_part: Optional[str],
        pno: int,
    ) -> tuple:
        """Sıralı ve sırasız bireysel sonuç satırlarının ortak gövde/split ayrıştırıcısı."""
        mid_lines: List[str] = [prefixed_name_part] if prefixed_name_part else []
        scan = cur
        derece = None
        while scan < n_lines:
            sl = lines[scan]
            if self.RE_TIME.match(sl):
                derece = sl
                scan += 1
                break
            if (
                self.RE_PAGE_FOOTER.match(sl)
                or self.RE_STATUS_START.match(sl)
                or self.RE_TABLE_HEADER.match(sl)
                or self.RE_KS.match(sl)
            ):
                break
            if self.RE_INT.match(sl) and scan + 1 < n_lines and (
                self.RE_KS.match(lines[scan + 1])
                or (
                    self.RE_INT.match(lines[scan + 1])
                    and 0 <= int(lines[scan + 1]) <= 10
                    and scan + 2 < n_lines
                    and (self.RE_YEAR.match(lines[scan + 2]) or self.RE_YEAR_PREFIX.match(lines[scan + 2]))
                )
            ):
                break
            if (
                self.RE_INT.match(sl)
                and 0 <= int(sl) <= 10
                and scan + 1 < n_lines
                and (self.RE_YEAR.match(lines[scan + 1]) or self.RE_YEAR_PREFIX.match(lines[scan + 1]))
            ):
                break
            mid_lines.append(sl)
            scan += 1

        if derece is None or not mid_lines:
            return None, cur

        fina_puan = None
        if mid_lines and re.match(r"^\d{2,4}$", mid_lines[0]) and mid_lines[0] != d_yili:
            fina_puan = int(mid_lines.pop(0))

        baraj_parts: List[str] = []
        while mid_lines and self._is_baraj_line(mid_lines[-1]):
            baraj_parts.insert(0, mid_lines.pop())
            if (
                baraj_parts[0].strip().lower() in ("barajı", "baraj", "baraji", "katılım barajı")
                and mid_lines
                and not any(
                    k in mid_lines[-1].lower()
                    for k in ("kulübü", "kulubu", "s.k", "sk", "belediyesi", "koleji", "derneği")
                )
            ):
                baraj_parts.insert(0, mid_lines.pop())
        baraj = " ".join(baraj_parts).strip() or None

        while mid_lines and self.RE_NUMERIC_ONLY.match(mid_lines[-1]):
            mid_lines.pop()

        club = mid_lines.pop() if len(mid_lines) >= 2 else None
        if club and self._is_baraj_line(club):
            baraj = f"{baraj} {club}".strip() if baraj else club
            while mid_lines and self.RE_NUMERIC_ONLY.match(mid_lines[-1]):
                mid_lines.pop()
            club = mid_lines.pop() if len(mid_lines) >= 2 else None
        if club:
            club = re.sub(r"\s+", " ", club).strip()
        athlete_name = self._join_athlete_parts(mid_lines)
        if not athlete_name:
            return None, cur

        if (
            fina_puan is None
            and scan < n_lines
            and re.match(r"^\d{2,4}$", lines[scan])
            and lines[scan] != d_yili
        ):
            is_next_rank = (
                scan + 1 < n_lines
                and (
                    self.RE_KS.match(lines[scan + 1])
                    or (
                        self.RE_INT.match(lines[scan + 1])
                        and scan + 2 < n_lines
                        and self.RE_YEAR.match(lines[scan + 2])
                    )
                )
            )
            if not is_next_rank:
                fina_puan = int(lines[scan])
                scan += 1

        final_kodu: Optional[str] = None
        if scan < n_lines and self.RE_FINAL_CODE.match(lines[scan]):
            final_kodu = lines[scan].strip().upper()
            scan += 1

        ara_dereceler, scan = self._collect_splits(lines, scan, n_lines)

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
        }, scan

    def _extract_results(
        self,
        page_lines_list: List[List[str]],
        header_info: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        stil_lower = (header_info.get("stil") or "").lower()
        yaris_lower = (header_info.get("yaris") or "").lower()
        is_relay = "bayrak" in stil_lower or "relay" in stil_lower or bool(re.search(r"\b\d+\s*x\s*\d+", yaris_lower))

        for page_idx, lines in enumerate(page_lines_list):
            pno = page_idx + 1
            idx = 0
            n_lines = len(lines)

            while idx < n_lines:
                line = lines[idx]

                if self.RE_PAGE_FOOTER.match(line) or self.RE_TABLE_HEADER.match(line) or self.RE_RECORD_LINE.search(line):
                    idx += 1
                    continue

                if self._is_split_block_line(lines, idx, n_lines, False):
                    extra_splits, next_idx = self._collect_splits(lines, idx, n_lines)
                    if extra_splits and results and results[-1].get("durum") == "OK":
                        prev_splits = results[-1].get("ara_dereceler") or {}
                        prev_splits.update(extra_splits)
                        results[-1]["ara_dereceler"] = prev_splits
                    idx = max(next_idx, idx + 1)
                    continue

                if pno == 1 and idx < 10 and self._is_header_or_noise(line, header_info):
                    idx += 1
                    continue

                # 1. DSQ / DNS / DNF / EXH satırları
                if self.RE_STATUS_START.match(line):
                    dsq_lines = [line]
                    idx += 1
                    while idx < n_lines:
                        nxt = lines[idx]
                        if (
                            self.RE_PAGE_FOOTER.match(nxt)
                            or self.RE_STATUS_START.match(nxt)
                            or self.RE_INT.match(nxt)
                        ):
                            break
                        dsq_lines.append(nxt)
                        idx += 1
                    results.extend(self._parse_dsq_block(" ".join(dsq_lines), pno, is_relay=is_relay))
                    continue

                # 2. Sıra numarası ile başlayan sonuç satırı
                if self.RE_INT.match(line):
                    sira = int(line)

                    # 2a. Bayrak (Relay) Sonucu:
                    if is_relay and idx + 2 < n_lines:
                        nxt1 = lines[idx + 1]
                        if self.RE_INT.match(nxt1) or self.RE_KS.match(nxt1):
                            if self.RE_KS.match(nxt1):
                                kulvar, seri, _ = self._parse_ks_token(nxt1)
                            else:
                                kulvar, seri = int(nxt1), None
                            relay_row, next_idx = self._parse_relay_after_lane(
                                lines, idx + 2, n_lines, sira, kulvar, seri, pno
                            )
                            if relay_row is not None:
                                results.append(relay_row)
                                idx = next_idx
                                continue

                    # 2b. Bireysel Sporcu Sonucu: Sıra -> (K/S veya Kulvar) -> (D.Yılı) -> Sporcu -> Kulüp -> [Baraj] -> Derece
                    if idx + 2 < n_lines:
                        nxt1 = lines[idx + 1]
                        nxt2 = lines[idx + 2]

                        kulvar: Optional[int] = None
                        seri: Optional[int] = None
                        ks_final_kodu: Optional[str] = None
                        d_yili: Optional[str] = None
                        prefixed_name_part: Optional[str] = None
                        cur = idx + 1

                        if self.RE_KS.match(nxt1):
                            kulvar, seri, ks_final_kodu = self._parse_ks_token(nxt1)
                            cur = idx + 2
                            if cur < n_lines:
                                if self.RE_YEAR.match(lines[cur]):
                                    d_yili = lines[cur]
                                    cur += 1
                                else:
                                    m_yp = self.RE_YEAR_PREFIX.match(lines[cur])
                                    if m_yp:
                                        d_yili = m_yp.group(1)
                                        prefixed_name_part = m_yp.group(2).strip()
                                        cur += 1
                        elif self.RE_YEAR.match(nxt1) and self.RE_KS.match(nxt2):
                            d_yili = nxt1
                            kulvar, seri, ks_final_kodu = self._parse_ks_token(nxt2)
                            cur = idx + 3
                        elif self.RE_INT.match(nxt1) and 0 <= int(nxt1) <= 10:
                            if self.RE_YEAR.match(nxt2):
                                kulvar = int(nxt1)
                                d_yili = nxt2
                                cur = idx + 3
                            else:
                                m_yp = self.RE_YEAR_PREFIX.match(nxt2)
                                if m_yp:
                                    kulvar = int(nxt1)
                                    d_yili = m_yp.group(1)
                                    prefixed_name_part = m_yp.group(2).strip()
                                    cur = idx + 3

                        if kulvar is not None:
                            ind_row, next_idx = self._parse_individual_tail(
                                lines, cur, n_lines, sira, kulvar, seri, d_yili, prefixed_name_part, pno
                            )
                            if ind_row is not None:
                                if ks_final_kodu and not ind_row.get("final_kodu"):
                                    ind_row["final_kodu"] = ks_final_kodu
                                results.append(ind_row)
                                idx = next_idx
                                continue

                # 3. Sıra numarası olmayan (geçici sıralama gerektiren) satırlar:
                #    K/S (ör. "4/1") veya Kulvar (0..10) + D.Yılı/Derece
                rankless_kulvar: Optional[int] = None
                rankless_seri: Optional[int] = None
                rankless_final_kodu: Optional[str] = None
                rankless_d_yili: Optional[str] = None
                rankless_prefix: Optional[str] = None
                rankless_cur: Optional[int] = None

                if self.RE_KS.match(line):
                    rankless_kulvar, rankless_seri, rankless_final_kodu = self._parse_ks_token(line)
                    rankless_cur = idx + 1
                elif self.RE_INT.match(line) and 0 <= int(line) <= 10 and idx + 1 < n_lines:
                    nxt1 = lines[idx + 1]
                    if is_relay and not self.RE_INT.match(nxt1) and not self.RE_KS.match(nxt1):
                        rankless_kulvar = int(line)
                        rankless_cur = idx + 1
                    elif not is_relay and (self.RE_YEAR.match(nxt1) or self.RE_YEAR_PREFIX.match(nxt1)):
                        rankless_kulvar = int(line)
                        rankless_cur = idx + 1

                if rankless_cur is not None:
                    if is_relay:
                        relay_row, next_idx = self._parse_relay_after_lane(
                            lines, rankless_cur, n_lines, None, rankless_kulvar, rankless_seri, pno
                        )
                        if relay_row is not None:
                            results.append(relay_row)
                            idx = next_idx
                            continue
                    else:
                        if rankless_cur < n_lines:
                            if self.RE_YEAR.match(lines[rankless_cur]):
                                rankless_d_yili = lines[rankless_cur]
                                rankless_cur += 1
                            else:
                                m_yp = self.RE_YEAR_PREFIX.match(lines[rankless_cur])
                                if m_yp:
                                    rankless_d_yili = m_yp.group(1)
                                    rankless_prefix = m_yp.group(2).strip()
                                    rankless_cur += 1
                        ind_row, next_idx = self._parse_individual_tail(
                            lines, rankless_cur, n_lines, None, rankless_kulvar, rankless_seri, rankless_d_yili, rankless_prefix, pno
                        )
                        if ind_row is not None:
                            if rankless_final_kodu and not ind_row.get("final_kodu"):
                                ind_row["final_kodu"] = rankless_final_kodu
                            results.append(ind_row)
                            idx = next_idx
                            continue

                idx += 1

        self._assign_temporary_ranks(results)
        return results

    def _apply_unmasking(self, sonuclar: List[Dict[str, Any]], gender: Optional[str]):
        """
        athlete_matcher ile veritabanından sporcu unmasking işlemi yapar.
        """
        try:
            current_dir = os.path.dirname(os.path.abspath(__file__))
            proj_dir = os.path.dirname(current_dir)
            if proj_dir not in sys.path:
                sys.path.insert(0, proj_dir)

            import django
            from django.apps import apps
            if not apps.ready:
                os.environ.setdefault("DJANGO_SETTINGS_MODULE", "yuzme_projesi.settings")
                django.setup()

            from sonuclar.athlete_matcher import match_athlete
        except Exception as exc:
            logger.warning(f"athlete_matcher yüklenemedi, unmasking atlandı: {exc}")
            return

        for s in sonuclar:
            if not s.get("sporcu"):
                continue
            # Doğum yılı yoksa (örn: DSQ / EXH satırları) tam DB taramasından kaçınmak için atla
            if not s.get("dogum_yili"):
                s["unmasked"] = False
                s["cozulen_ad"] = None
                s["sporcu_id"] = None
                s["eslesme_durumu"] = "dogum_yili_yok"
                continue

            m = match_athlete(
                name=s["sporcu"],
                birth_year_or_date=s.get("dogum_yili"),
                club=s.get("kulup"),
                gender=gender,
            )
            is_exact = (m.get("sonuc") == "tam_eslesme")
            s["unmasked"] = is_exact
            s["cozulen_ad"] = m.get("sporcu", {}).get("sporcu_adi") if is_exact else None
            s["sporcu_id"] = m.get("bulunan_id")
            s["eslesme_durumu"] = m.get("sonuc")


def parse_resultlist_pdf(pdf_source: Union[str, bytes], unmask: bool = False) -> Dict[str, Any]:
    """
    Kullanım kolaylığı sağlayan sarmalayıcı fonksiyon.
    """
    parser = LocalResultListParser()
    return parser.parse(pdf_source, unmask=unmask)


if __name__ == "__main__":
    target = r"C:\Users\OZDEN\Desktop\ResultList_1080.pdf"
    do_unmask = True

    if len(sys.argv) > 1:
        target = sys.argv[1]
    if "--no-unmask" in sys.argv:
        do_unmask = False

    print("=" * 80)
    print(f"AYRIŞTIRILIYOR (ResultList): {target}")
    print(f"Unmasking Aktif: {do_unmask}")
    print("=" * 80)

    parser = LocalResultListParser()
    res = parser.parse(target, unmask=do_unmask)

    print(f"Müsabaka    : {res['musabaka_adi']}")
    print(f"Tarih       : {res['tarih']}")
    print(f"Yarış       : {res['yaris']}")
    print(f"Toplam Sayfa: {res['toplam_sayfa']}")
    print(f"Toplam Sonuç: {res['toplam_sonuc']} (Derece Alan: {res['derece_alanlar']}, DSQ/DNS: {res['dsq_dns_sayisi']})")
    print("-" * 80)

    for item in res["sonuclar"][:25]:
        sira = f"{item['sira']:2d}." if item['sira'] is not None else f"[{item['durum']}]"
        ks = f"K{item['kulvar']}/S{item['seri']}" if item['kulvar'] else "   -   "
        dy = item['dogum_yili'] or "----"
        derece = item['derece'] or "--:--"
        sporcu = item['sporcu']
        cozulen = f"-> {item['cozulen_ad']}" if item.get('cozulen_ad') else ""
        print(f"{sira:<5} {ks:<8} {dy:<6} {derece:<8} {sporcu:<25} {cozulen}")

    if len(res["sonuclar"]) > 25:
        print(f"... ({len(res['sonuclar']) - 25} sporcu daha var)")

    if res["dsq_dns_sayisi"] > 0:
        print("\n--- Diskalifiye / Özel Durumlar ---")
        for item in [s for s in res["sonuclar"] if s["durum"] != "OK"]:
            print(f"[{item['durum']}] {item['sporcu']} (Not: {item['notlar']})")
