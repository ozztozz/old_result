# -*- coding: utf-8 -*-
"""
local_startlist_parser.py
=========================
Yerel (Local) PDF Start Listesi Ayrıştırıcı.
Gemini veya harici yapay zeka API'si kullanmadan tamamen yerel PyMuPDF (fitz)
ve regex tabanlı kurallarla TYF ve Okul Sporları Start Listesi PDF'lerini parse eder.

Özellikler:
- Okul Sporları ve TYF Splash Meet Manager formatlarını destekler.
- Sayfa bölünmelerinde serilerin kesilmesini (sayfa 1'de başlayan serinin sayfa 2'de devam etmesi) çözer.
- Maskelenmiş sporcu isimlerini (ör. '(Fd) *o**k **e *onb**cı'), kulvar, seri, kulüp ve giriş derecesini eksiksiz çıkarır.
- Mevcut hiçbir modülü (live_engine vb.) değiştirmez; bağımsız çalışır.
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

logger = logging.getLogger("local_startlist_parser")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


class LocalStartListParser:
    """
    Yerel Start Listesi PDF Ayrıştırıcı.
    """

    # Regex Tanımları
    RE_SERI = re.compile(
        r"^\s*Seri\s+(\d+|None)(?:\s*(?:/|of)\s*(\d+))?(?:\s*[·•\|\-–—]\s*(.+?))?(?:\s+(\d{1,2}:\d{2}))?\s*$",
        re.IGNORECASE,
    )
    RE_FINAL_HEAT = re.compile(
        r"^\s*([ABC])\s+F[İI]NAL[İI]?(?:\s*[·•\|\-–—]\s*(.+?))?(?:\s+(\d{1,2}:\d{2}))?\s*$",
        re.IGNORECASE,
    )
    RE_TABLE_HEADER = re.compile(r"^(Kulvar|Sporcu|D\.Yılı|Kulüp|Giriş|YB|Sıra|Lane|Heat)$", re.IGNORECASE)
    RE_RECORD_LINE = re.compile(r"(?:türkiye\s+rekor|rekorlar[ıi]|world\s+record|european\s+record|\brekor\b)", re.IGNORECASE)
    RE_PAGE_FOOTER = re.compile(
        r"^(Sayfa\s+\d+/\d+|\d{2}[./-]\d{2}[./-]\d{4}\s+\d{2}:\d{2}\s*-\s*Sayfa\s+\d+|Türkiye Yüzme Federasyonu|Bu dosya.*oluşturuldu\.?|Splash Meet Manager.*|Registered to.*)$",
        re.IGNORECASE,
    )
    RE_TIME = re.compile(r"^(?:(\d{1,2}):)?(\d{2})[.,](\d{2})$|^NT$", re.IGNORECASE)
    RE_CLOCK = re.compile(r"^\d{1,2}:\d{2}$")
    RE_YEAR = re.compile(r"^(19\d\d|20[01]\d|202\d|\d{2})$")
    RE_NUMERIC_ONLY = re.compile(r"^\d{1,3}$")
    RE_LANE_ONLY = re.compile(r"^([0-9]|10)$")
    RE_LANE_AND_NAME = re.compile(r"^([0-9]|10)\s+(.+)$")
    RE_DATE = re.compile(r"(\d{2}[./-]\d{2}[./-]\d{4})")
    RE_EVENT_INFO = re.compile(
        r"(Erkekler|Kadınlar|Bayanlar|Kızlar|Karışık|Karma|Mixed|Mix|Men|Women|Boys|Girls)\s*,?\s*(\d+\s*x\s*\d+|\d+)\s*m\s+([A-Za-zçğıöşüÇĞİÖŞÜ]+)(?:\s+(Bayrak|Relay))?",
        re.IGNORECASE,
    )

    def __init__(self):
        if fitz is None:
            raise ImportError("PyMuPDF (fitz) kütüphanesi yüklü değil. 'pip install pymupdf' gereklidir.")

    def parse(self, pdf_source: Union[str, bytes]) -> Dict[str, Any]:
        """
        PDF dosya yolunu veya byte verisini ayrıştırıp yapılandırılmış dict döner.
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
                # Satırları temizle ve boş satırları ele (bozuk /ActualText katmanını yoksay)
                raw_text = page.get_text("text", flags=text_flags)
                if ignore_actual and "\ufffd" in raw_text:
                    fallback_text = page.get_text("text")
                    if "\ufffd" not in fallback_text:
                        raw_text = fallback_text
                lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
                page_lines_list.append(lines)

            # 1. Başlık Bilgilerini Çıkar
            header_info = self._extract_header_info(page_lines_list)
            header_info["toplam_sayfa"] = total_pages

            # 2. Seriler ve Sporcuları Çıkar
            swimmers = self._extract_swimmers(page_lines_list, header_info)

            # 3. Serilere göre grupla
            series_dict: Dict[str, List[Dict[str, Any]]] = {}
            unique_ages: List[str] = []
            first_saat: Optional[str] = None
            for s in swimmers:
                s_key = s["seri"] or "Bilinmeyen Seri"
                if s_key not in series_dict:
                    series_dict[s_key] = []
                series_dict[s_key].append(s)
                s_age = (s.get("yas_grubu") or "").strip()
                if s_age and s_age not in unique_ages:
                    unique_ages.append(s_age)
                if not first_saat and s.get("tahmini_saat"):
                    first_saat = s.get("tahmini_saat")

            return {
                "musabaka_adi": header_info.get("musabaka_adi"),
                "sehir": header_info.get("sehir"),
                "tarih": header_info.get("tarih"),
                "yaris": header_info.get("yaris"),
                "tur": header_info.get("tur"),
                "cinsiyet": header_info.get("cinsiyet"),
                "mesafe": header_info.get("mesafe"),
                "stil": header_info.get("stil"),
                "yas_grubu": ", ".join(unique_ages) if unique_ages else None,
                "tahmini_saat": first_saat,
                "toplam_sayfa": total_pages,
                "toplam_seri": len(series_dict),
                "toplam_sporcu": len(swimmers),
                "seriler": series_dict,
                "sporcular": swimmers,
            }
        finally:
            doc.close()

    def _extract_header_info(self, page_lines_list: List[List[str]]) -> Dict[str, Any]:
        """
        İlk sayfanın tepe satırlarından müsabaka adı, tarih ve yarış bilgilerini çıkarır.
        """
        info: Dict[str, Any] = {
            "musabaka_adi": None,
            "sehir": None,
            "tarih": None,
            "yaris": None,
            "tur": None,
            "cinsiyet": None,
            "mesafe": None,
            "stil": None,
        }

        if not page_lines_list:
            return info

        p1_lines = page_lines_list[0]

        # Müsabaka adı genellikle 1. veya 2. satırdadır
        for i in range(min(5, len(p1_lines))):
            l = p1_lines[i]
            if "Splash Meet Manager" in l or "Registered to" in l:
                continue
            if not info["musabaka_adi"] and len(l) > 5 and not self.RE_DATE.search(l):
                info["musabaka_adi"] = l
                break

        # Şehir, Tarih ve Yarış tespiti (ilk 25 satırı tara)
        for l in p1_lines[:25]:
            if not info["sehir"] and "Splash Meet Manager" not in l and "Registered to" not in l:
                m_city = re.match(r"^([A-Za-zçğıöşüÇĞİÖŞÜ\s]{3,25}),\s*\d{1,2}\.", l)
                if m_city:
                    info["sehir"] = m_city.group(1).strip()
            # Tarih
            if not info["tarih"]:
                m_dt = self.RE_DATE.search(l)
                if m_dt:
                    info["tarih"] = m_dt.group(1)

            # Yarış adı
            if not info["yaris"]:
                m_ev = self.RE_EVENT_INFO.search(l)
                if m_ev:
                    g_txt = m_ev.group(1).lower()
                    if g_txt.startswith(("erkek", "men", "boy")):
                        info["cinsiyet"] = "Erkek"
                    elif g_txt.startswith(("karışık", "karisik", "karma", "mix")):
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
                    from sonuclar.local_resultlist_parser import extract_race_round
                    detected_round = extract_race_round(l)
                    if detected_round:
                        info["tur"] = detected_round

        return info

    @classmethod
    def _extract_entry_time(cls, lines: List[str], idx: int, n_lines: int, club: Optional[str]):
        """Giriş derecesini sonraki satırdan veya kulüp satırının sonundan çıkarır."""
        entry_time = None
        if idx < n_lines and cls.RE_TIME.match(lines[idx]):
            entry_time = lines[idx]
            idx += 1
        elif club:
            m_time = re.search(r"((?:(?:\d{1,2}:)?\d{2}[.,]\d{2})|NT)$", club, re.IGNORECASE)
            if m_time:
                entry_time = m_time.group(1)
                club = club[:m_time.start()].strip()
        return entry_time, club, idx

    @staticmethod
    def _is_relay_swimmers_line(txt: str) -> bool:
        """Bayrak takımının altındaki virgüllü/maskeli sporcu isimleri satırını ayırt eder."""
        if not txt:
            return False
        if "*" in txt and "," in txt:
            return True
        if txt.count(",") >= 2:
            return True
        return False

    def _is_valid_club_line(self, line: str) -> bool:
        """Kulüp satırı olamayacak gürültü/sayı/derece/başlık satırlarını eler."""
        if not line:
            return False
        if (
            self.RE_LANE_ONLY.match(line)
            or self.RE_SERI.match(line)
            or self.RE_FINAL_HEAT.match(line)
            or self.RE_PAGE_FOOTER.match(line)
            or self.RE_TABLE_HEADER.match(line)
            or self.RE_TIME.match(line)
            or self.RE_NUMERIC_ONLY.match(line)
        ):
            return False
        return True

    def _consume_club_and_entry_time(
        self, lines: List[str], idx: int, n_lines: int, disallow_lane_and_name: bool = False
    ):
        """
        Kulüp (gerekirse 2 satıra taşan uzun kulüp adı dahil) ve opsiyonel giriş derecesini okur.
        Tip 1, Tip 2 ve Tip 4 tarafından ortak kullanılır.
        """
        def _can_be_club(txt: str) -> bool:
            if not self._is_valid_club_line(txt):
                return False
            if disallow_lane_and_name and self.RE_LANE_AND_NAME.match(txt):
                return False
            return True

        club = None
        if idx < n_lines and _can_be_club(lines[idx]):
            club = lines[idx]
            idx += 1
        elif idx < n_lines and self.RE_NUMERIC_ONLY.match(lines[idx]):
            # Bazen kulüp öncesi veya kulüp yerine tek/iki haneli sayı ('0' vb.) gelir, atla
            if idx + 1 < n_lines and _can_be_club(lines[idx + 1]) and not self.RE_TIME.match(lines[idx + 1]):
                idx += 1
                club = lines[idx]
                idx += 1
            else:
                idx += 1

        # Uzun kulüp adı 2. satıra taştıysa ve ardından giriş derecesi geliyorsa birleştir
        if (
            club
            and idx + 1 < n_lines
            and _can_be_club(lines[idx])
            and not self.RE_LANE_AND_NAME.match(lines[idx])
            and not self.RE_YEAR.match(lines[idx])
            and not self.RE_YEAR.match(lines[idx + 1])
            and self.RE_TIME.match(lines[idx + 1])
        ):
            club = f"{club} {lines[idx]}".strip()
            idx += 1

        entry_time, club, idx = self._extract_entry_time(lines, idx, n_lines, club)
        return club, entry_time, idx

    def _consume_birth_year_and_name(
        self, lines: List[str], idx: int, n_lines: int, athlete_name: str
    ):
        """Doğum yılını tüketir; sporcu adı 2 satıra taşmışsa birleştirip bir sonraki satırdan yılı alır."""
        birth_year = None
        if idx < n_lines:
            if self.RE_YEAR.match(lines[idx]):
                birth_year = lines[idx]
                idx += 1
            elif (
                idx + 1 < n_lines
                and self.RE_YEAR.match(lines[idx + 1])
                and not self.RE_LANE_ONLY.match(lines[idx])
                and not self.RE_LANE_AND_NAME.match(lines[idx])
                and not self.RE_SERI.match(lines[idx])
                and not self.RE_PAGE_FOOTER.match(lines[idx])
                and not self.RE_TIME.match(lines[idx])
            ):
                athlete_name = f"{athlete_name} {lines[idx]}".strip()
                birth_year = lines[idx + 1]
                idx += 2
        return athlete_name, birth_year, idx

    def _extract_swimmers(
        self,
        page_lines_list: List[List[str]],
        header_info: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """
        Tüm sayfaları sırayla gezip seri ve kulvar sporcularını toplar.
        Sayfa geçişlerinde seri devamlılığını korur.
        """
        swimmers: List[Dict[str, Any]] = []
        current_seri: Optional[str] = None
        current_seri_no: Optional[int] = None
        current_seri_yas: Optional[str] = None
        current_seri_saat: Optional[str] = None
        toplam_seri: Optional[int] = None
        stil_lower = (header_info.get("stil") or "").lower()
        yaris_lower = (header_info.get("yaris") or "").lower()
        is_relay = "bayrak" in stil_lower or "relay" in stil_lower or bool(re.search(r"\b\d+\s*x\s*\d+", yaris_lower))
        has_seen_seri_or_lane = False
        has_seen_table_header = False
        relay_time_before_club = False

        for page_idx, lines in enumerate(page_lines_list):
            pno = page_idx + 1
            idx = 0
            n_lines = len(lines)

            while idx < n_lines:
                line = lines[idx]

                # Alt bilgi / Sayfa numarası / Rekor satırlarını atla
                if self.RE_PAGE_FOOTER.match(line) or self.RE_RECORD_LINE.search(line):
                    idx += 1
                    continue

                # İlk sayfa başlık satırlarını atla
                if pno == 1 and idx < 10:
                    if (
                        line == header_info.get("musabaka_adi")
                        or "Start Listesi" in line
                        or "Start listesi" in line
                        or line == header_info.get("yaris")
                        or (header_info.get("tur") and line.lower() == str(header_info.get("tur")).lower())
                        or self.RE_EVENT_INFO.search(line)
                    ):
                        idx += 1
                        continue

                # Seri Başlığı kontrolü (Örn: "Seri 1/9", "Seri 1/14 · 11 Yaş", "Seri 1 of 31" veya "Seri None/11")
                m_seri = self.RE_SERI.match(line)
                if m_seri:
                    has_seen_seri_or_lane = True
                    raw_seri_no = m_seri.group(1)
                    if raw_seri_no.lower() == "none":
                        current_seri_no = None
                        current_seri = None
                    else:
                        current_seri_no = int(raw_seri_no)
                        if m_seri.group(2):
                            toplam_seri = int(m_seri.group(2))
                            current_seri = f"Seri {current_seri_no}/{toplam_seri}"
                        else:
                            current_seri = f"Seri {current_seri_no}"
                    raw_age = (m_seri.group(3) or "").strip()
                    inline_saat = (m_seri.group(4) or "").strip()
                    if raw_age and not inline_saat:
                        m_inline_clock = re.search(r"\s+(\d{1,2}:\d{2})\s*$", raw_age)
                        if m_inline_clock:
                            inline_saat = m_inline_clock.group(1)
                            raw_age = raw_age[:m_inline_clock.start()].strip()
                    current_seri_yas = raw_age if (raw_age and not self.RE_CLOCK.match(raw_age)) else None
                    current_seri_saat = inline_saat or None
                    idx += 1
                    continue

                # Final Serisi başlığı kontrolü (Örn: "A FİNALİ", "B FİNALİ", "C FİNALİ")
                m_final_heat = self.RE_FINAL_HEAT.match(line)
                if m_final_heat:
                    has_seen_seri_or_lane = True
                    current_seri_no = None
                    current_seri = f"{m_final_heat.group(1).upper()} Final"
                    raw_age = (m_final_heat.group(2) or "").strip()
                    inline_saat = (m_final_heat.group(3) or "").strip()
                    current_seri_yas = raw_age if (raw_age and not self.RE_CLOCK.match(raw_age)) else None
                    current_seri_saat = inline_saat or None
                    idx += 1
                    continue

                # Tablo Başlığı veya saat ("09:00") kontrolü
                if self.RE_TABLE_HEADER.match(line):
                    has_seen_table_header = True
                    idx += 1
                    continue
                if self.RE_CLOCK.match(line):
                    if current_seri_saat is None:
                        current_seri_saat = line.strip()
                    idx += 1
                    continue

                # SPORCU / TAKIM SATIRI KONTROLÜ
                # Tip 1: Okul Sporları / TYF Formatı (Kulvar tek başına ayrı bir satırda: "1", "2"..)
                if self.RE_LANE_ONLY.match(line):
                    has_seen_seri_or_lane = True
                    lane = int(line)
                    idx += 1
                    if idx >= n_lines:
                        break

                    if is_relay:
                        entry_time = None
                        club = ""
                        if idx < n_lines and self.RE_TIME.match(lines[idx]):
                            entry_time = lines[idx]
                            idx += 1
                            if idx < n_lines and self._is_valid_club_line(lines[idx]):
                                club = lines[idx]
                                idx += 1
                        else:
                            club = lines[idx]
                            idx += 1
                            entry_time, club, idx = self._extract_entry_time(lines, idx, n_lines, club)
                        while idx < n_lines and self._is_relay_swimmers_line(lines[idx]):
                            idx += 1
                        swimmers.append({
                            "seri": current_seri,
                            "kulvar": lane,
                            "sporcu": club,
                            "dogum_yili": None,
                            "kulup": club,
                            "giris_derecesi": entry_time,
                            "yas_grubu": current_seri_yas,
                            "tahmini_saat": current_seri_saat,
                        })
                        continue

                    athlete_name = lines[idx]

                    # Doğum yılı satırı (ve varsa 2. satıra taşan sporcu adı)
                    idx += 1
                    athlete_name, birth_year, idx = self._consume_birth_year_and_name(
                        lines, idx, n_lines, athlete_name
                    )

                    # Kulüp ve giriş derecesi (opsiyonel)
                    club, entry_time, idx = self._consume_club_and_entry_time(lines, idx, n_lines)

                    swimmers.append({
                        "seri": current_seri,
                        "kulvar": lane,
                        "sporcu": athlete_name,
                        "dogum_yili": birth_year,
                        "kulup": club,
                        "giris_derecesi": entry_time,
                        "yas_grubu": current_seri_yas,
                        "tahmini_saat": current_seri_saat,
                    })
                    continue

                # Tip 2: Splash Meet Manager Formatı ("1 Arda MUTLU" -> Kulvar ve Ad aynı satırda)
                m_lane_name = self.RE_LANE_AND_NAME.match(line)
                if m_lane_name:
                    has_seen_seri_or_lane = True
                    lane = int(m_lane_name.group(1))
                    first_val = m_lane_name.group(2).strip()

                    if is_relay:
                        idx += 1
                        entry_time, club, idx = self._extract_entry_time(lines, idx, n_lines, first_val)
                        while idx < n_lines and self._is_relay_swimmers_line(lines[idx]):
                            idx += 1
                        swimmers.append({
                            "seri": current_seri,
                            "kulvar": lane,
                            "sporcu": club,
                            "dogum_yili": None,
                            "kulup": club,
                            "giris_derecesi": entry_time,
                            "yas_grubu": current_seri_yas,
                            "tahmini_saat": current_seri_saat,
                        })
                        continue

                    # Doğum Yılı satırı (ve varsa 2. satıra taşan sporcu adı)
                    idx += 1
                    first_val, birth_year, idx = self._consume_birth_year_and_name(
                        lines, idx, n_lines, first_val
                    )

                    # Kulüp ve giriş derecesi
                    club, entry_time, idx = self._consume_club_and_entry_time(
                        lines, idx, n_lines, disallow_lane_and_name=True
                    )

                    swimmers.append({
                        "seri": current_seri,
                        "kulvar": lane,
                        "sporcu": first_val,
                        "dogum_yili": birth_year,
                        "kulup": club,
                        "giris_derecesi": entry_time,
                        "yas_grubu": current_seri_yas,
                        "tahmini_saat": current_seri_saat,
                    })
                    continue

                # Tip 3: Kulvarsız Bayrak Satırı (Seri içinde 0. kulvar boş bırakılmışsa kulvar=0; serisiz giriş listesinde kulvar=None)
                if is_relay and (current_seri is not None or not has_seen_seri_or_lane):
                    # Tip 3a: Derece satırı kulüp adından önce geliyorsa (ör. serisiz/başlıksız yeni TYF bayrak StartList)
                    if (
                        self.RE_TIME.match(line)
                        and idx + 1 < n_lines
                        and self._is_valid_club_line(lines[idx + 1])
                        and not self.RE_LANE_AND_NAME.match(lines[idx + 1])
                        and not self._is_relay_swimmers_line(lines[idx + 1])
                        and lines[idx + 1] not in (header_info.get("musabaka_adi") or "")
                    ):
                        relay_time_before_club = True
                        entry_time = line
                        club = re.sub(r"\s+", " ", lines[idx + 1]).strip()
                        idx += 2
                        while idx < n_lines and self._is_relay_swimmers_line(lines[idx]):
                            idx += 1
                        swimmers.append({
                            "seri": current_seri,
                            "kulvar": 0 if current_seri is not None else None,
                            "sporcu": club,
                            "dogum_yili": None,
                            "kulup": club,
                            "giris_derecesi": entry_time,
                            "yas_grubu": current_seri_yas,
                            "tahmini_saat": current_seri_saat,
                        })
                        continue

                    # Tip 3b: Kulüp adı satırı ile başlayan kulvarsız bayrak takımı
                    has_unseeded_relay_context = (
                        has_seen_table_header
                        or (
                            idx + 1 < n_lines
                            and (
                                self._is_relay_swimmers_line(lines[idx + 1])
                                or self.RE_TIME.match(lines[idx + 1])
                            )
                        )
                    )
                    if (
                        has_unseeded_relay_context
                        and not self.RE_TIME.match(line)
                        and not self.RE_CLOCK.match(line)
                        and not self.RE_NUMERIC_ONLY.match(line)
                        and not self._is_relay_swimmers_line(line)
                        and line not in (header_info.get("musabaka_adi") or "")
                    ):
                        club = re.sub(r"\s+", " ", line).strip()
                        idx += 1
                        # Eğer PDF'te derece kulüpten önce geliyorsa (veya sıradaki derece bir sonraki kulübe aitse) sonraki kulübün derecesini alma
                        next_time_belongs_to_next_club = (
                            idx + 1 < n_lines
                            and self.RE_TIME.match(lines[idx])
                            and self._is_valid_club_line(lines[idx + 1])
                            and not self._is_relay_swimmers_line(lines[idx + 1])
                            and (
                                relay_time_before_club
                                or (idx + 2 < n_lines and self._is_relay_swimmers_line(lines[idx + 2]))
                            )
                        )
                        if next_time_belongs_to_next_club:
                            entry_time = None
                        else:
                            entry_time, club, idx = self._extract_entry_time(lines, idx, n_lines, club)
                        while idx < n_lines and self._is_relay_swimmers_line(lines[idx]):
                            idx += 1
                        swimmers.append({
                            "seri": current_seri,
                            "kulvar": 0 if current_seri is not None else None,
                            "sporcu": club,
                            "dogum_yili": None,
                            "kulup": club,
                            "giris_derecesi": entry_time,
                            "yas_grubu": current_seri_yas,
                            "tahmini_saat": current_seri_saat,
                        })
                        continue

                # Tip 4: Kulvarsız Bireysel Sporcu Satırı (Seri içinde 0. kulvar boş bırakılmışsa kulvar=0; "Seri None" ise kulvar=None)
                if (
                    not is_relay
                    and idx + 1 < n_lines
                    and not self.RE_TIME.match(line)
                    and not self.RE_NUMERIC_ONLY.match(line)
                    and not self.RE_YEAR.match(line)
                    and self.RE_YEAR.match(lines[idx + 1])
                ):
                    athlete_name = line
                    idx += 1
                    athlete_name, birth_year, idx = self._consume_birth_year_and_name(
                        lines, idx, n_lines, athlete_name
                    )
                    club, entry_time, idx = self._consume_club_and_entry_time(lines, idx, n_lines)
                    swimmers.append({
                        "seri": current_seri,
                        "kulvar": 0 if current_seri is not None else None,
                        "sporcu": athlete_name,
                        "dogum_yili": birth_year,
                        "kulup": club,
                        "giris_derecesi": entry_time,
                        "yas_grubu": current_seri_yas,
                        "tahmini_saat": current_seri_saat,
                    })
                    continue

                idx += 1

        return swimmers


def parse_startlist_pdf(pdf_path_or_bytes: Union[str, bytes]) -> Dict[str, Any]:
    """
    Kullanım kolaylığı için yardımcı fonksiyon.
    """
    parser = LocalStartListParser()
    return parser.parse(pdf_path_or_bytes)


if __name__ == "__main__":
    import argparse

    # Argüman parse veya varsayılan dosya
    target_pdf = r"C:\Users\OZDEN\Desktop\StartList_1080.pdf"
    if len(sys.argv) > 1:
        target_pdf = sys.argv[1]

    print(f"[*] Ayrıştırılıyor: {target_pdf}\n")
    parser = LocalStartListParser()
    result = parser.parse(target_pdf)

    print("=" * 70)
    print(f"Müsabaka Adı : {result['musabaka_adi']}")
    print(f"Tarih        : {result['tarih']}")
    print(f"Yarış        : {result['yaris']} ({result['cinsiyet']}, {result['mesafe']}m {result['stil']})")
    print(f"Toplam Sayfa : {result['toplam_sayfa']}")
    print(f"Toplam Seri  : {result['toplam_seri']}")
    print(f"Toplam Sporcu: {result['toplam_sporcu']}")
    print("=" * 70)

    for seri_adi, sporcular in result["seriler"].items():
        print(f"\n--- {seri_adi} ({len(sporcular)} Sporcu) ---")
        for sp in sporcular:
            kulvar = sp["kulvar"]
            sporcu = sp["sporcu"]
            dy = sp["dogum_yili"] or "----"
            kulup = sp["kulup"] or "-"
            derece = sp["giris_derecesi"] or "--:--"
            print(f"  Kulvar {kulvar:2d} | {sporcu:30s} | {dy} | {derece:7s} | {kulup}")
