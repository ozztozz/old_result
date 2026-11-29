# -*- coding: utf-8 -*-
"""
lenex_parser.py
===============
Lenex (.lxf ZIP arşivi veya .lef/.xml) yüzme müsabaka dosyalarını
veritabanı şemamıza uygun temiz satırlara dönüştürür.
"""

import io
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from yuzme_projesi.sonuclar.ml_parser.db_validator import (
    DISTANCE_TIME_BOUNDS,
    STYLE_DISTANCE_MIN_SECONDS,
)
from yuzme_projesi.sonuclar.sqlite_tr import normalize_il_adi

STROKE_MAP = {
    "FREE": "Serbest",
    "BACK": "Sırtüstü",
    "BREAST": "Kurbağalama",
    "FLY": "Kelebek",
    "MEDLEY": "Karışık",
}

STATUS_MAP = {
    "DSQ": "DISK",
    "DNS": "DNS",
    "DNF": "DNF",
    "SICK": "DNS",
    "WDR": "DNS",
}


def _parse_swimtime(swimtime: Optional[str]) -> Tuple[Optional[str], Optional[float]]:
    """Lenex 'HH:MM:SS.cc' formatını ('MM:SS.cc' veya 'SS.cc', saniye) çiftine çevirir."""
    if not swimtime:
        return None, None
    s = swimtime.strip()
    if not s or s in ("NT", "00:00:00.00"):
        return None, None
    parts = s.split(":")
    try:
        if len(parts) == 3:
            hh, mm, ss = int(parts[0]), int(parts[1]), float(parts[2])
            total = hh * 3600 + mm * 60 + ss
            if total <= 0:
                return None, None
            if hh > 0:
                disp = f"{hh}:{mm:02d}:{ss:05.2f}"
            elif mm > 0:
                disp = f"{mm:02d}:{ss:05.2f}"
            else:
                disp = f"{ss:05.2f}"
            return disp, round(total, 2)
        if len(parts) == 2:
            mm, ss = int(parts[0]), float(parts[1])
            total = mm * 60 + ss
            if total <= 0:
                return None, None
            return f"{mm:02d}:{ss:05.2f}" if mm > 0 else f"{ss:05.2f}", round(total, 2)
        total = float(s)
        if total <= 0:
            return None, None
        return f"{total:05.2f}", round(total, 2)
    except ValueError:
        return None, None


def _read_lenex_xml(source: Union[Path, bytes]) -> ET.Element:
    if isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
        if raw[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                xml_name = next((n for n in zf.namelist() if n.lower().endswith((".lef", ".xml"))), zf.namelist()[0])
                return ET.fromstring(zf.read(xml_name))
        return ET.fromstring(raw)

    path = Path(source)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            xml_name = next((n for n in zf.namelist() if n.lower().endswith((".lef", ".xml"))), zf.namelist()[0])
            return ET.fromstring(zf.read(xml_name))
    return ET.fromstring(path.read_bytes())


def parse_lenex(source: Union[Path, bytes]) -> Dict:
    """
    Lenex dosyasını veya byte içeriğini parse eder.
    Dönüş:
      {
        "meet": {"musabaka_adi", "sehir", "yaris_tarihi_baslangic", "yaris_tarihi_bitis", "havuz"},
        "results": [ {yaris_no, mesafe, stil, cinsiyet, sira, sporcu_adi, dogum_yili,
                      kulup_adi, derece, derece_saniye, puan, zaman_kontrolu, kulvar, giris_derecesi, is_valid, reject_reason}, ... ],
        "stats": {"total_results", "valid_results", "clubs", "athletes"}
      }
    """
    root = _read_lenex_xml(source)
    meet_el = root.find(".//MEET")
    meet_attr = meet_el.attrib if meet_el is not None else {}

    session_dates = sorted(
        d for d in (s.attrib.get("date") for s in root.findall(".//SESSION")) if d and len(d) >= 10
    )
    ybas = session_dates[0][:10] if session_dates else None
    ybit = session_dates[-1][:10] if session_dates else ybas
    sehir_raw = meet_attr.get("city", "").strip()
    sehir = normalize_il_adi(sehir_raw) or sehir_raw or None
    course = meet_attr.get("course", "")

    # eventid -> meta + ranking map
    events_meta: Dict[str, Dict] = {}
    rank_by_resultid: Dict[str, int] = {}

    for ev in root.findall(".//EVENT"):
        eid = ev.attrib.get("eventid")
        if not eid:
            continue
        sw = ev.find("SWIMSTYLE")
        sw_attr = sw.attrib if sw is not None else {}
        relay_cnt = int(sw_attr.get("relaycount", "1") or "1")
        dist_str = sw_attr.get("distance", "0") or "0"
        dist = int(dist_str) if dist_str.isdigit() else 0
        stroke = STROKE_MAP.get((sw_attr.get("stroke") or "").upper(), "")
        g = (ev.attrib.get("gender") or "").upper()
        cinsiyet = "Erkekler" if g == "M" else ("Kızlar" if g == "F" else ("Karışık" if g == "X" else ""))
        yno_str = ev.attrib.get("number") or ev.attrib.get("order") or ""
        yaris_no = int(yno_str) if str(yno_str).isdigit() else None

        events_meta[eid] = {
            "yaris_no": yaris_no,
            "mesafe": dist,
            "stil": stroke,
            "cinsiyet": cinsiyet,
            "relaycount": relay_cnt,
        }

        for rk in ev.findall(".//RANKING"):
            rid = rk.attrib.get("resultid")
            place = rk.attrib.get("place")
            if rid and place and place.isdigit() and int(place) > 0:
                if rid not in rank_by_resultid:
                    rank_by_resultid[rid] = int(place)

    parsed_rows: List[Dict] = []
    clubs_seen = 0
    athletes_seen = 0

    for club in root.findall(".//CLUB"):
        clubs_seen += 1
        kulup_adi = (club.attrib.get("name") or "").strip() or None
        for ath in club.findall("./ATHLETES/ATHLETE"):
            athletes_seen += 1
            a_attr = ath.attrib
            fname = (a_attr.get("firstname") or "").strip()
            lname = (a_attr.get("lastname") or "").strip()
            sporcu_adi = f"{fname} {lname}".strip()
            bdate = a_attr.get("birthdate") or ""
            dogum_yili = int(bdate[:4]) if len(bdate) >= 4 and bdate[:4].isdigit() else None
            ag = (a_attr.get("gender") or "").upper()
            ath_cins = "Erkekler" if ag == "M" else ("Kızlar" if ag == "F" else "")

            for res in ath.findall("./RESULTS/RESULT"):
                r_attr = res.attrib
                eid = r_attr.get("eventid")
                em = events_meta.get(eid or "")
                if not em or em["relaycount"] > 1:
                    continue

                mesafe = em["mesafe"]
                stil = em["stil"]
                cinsiyet = em["cinsiyet"] or ath_cins
                if not mesafe or not stil:
                    continue

                raw_status = (r_attr.get("status") or "").upper()
                zk = STATUS_MAP.get(raw_status, "GEÇERLİ")
                derece, sec = _parse_swimtime(r_attr.get("swimtime"))
                entry_disp, _ = _parse_swimtime(r_attr.get("entrytime"))
                pts_str = r_attr.get("points") or ""
                puan = int(pts_str) if pts_str.isdigit() and int(pts_str) > 0 else None
                lane_str = r_attr.get("lane") or ""
                kulvar = int(lane_str) if lane_str.isdigit() else None
                rid = r_attr.get("resultid")
                sira = rank_by_resultid.get(rid) if rid else None

                is_valid = 1
                reject_reason = None
                if not sporcu_adi:
                    is_valid = 0
                    reject_reason = "missing_athlete_name"
                elif zk == "GEÇERLİ":
                    if sec is None or sec <= 0:
                        is_valid = 0
                        reject_reason = "missing_time"
                    else:
                        if mesafe in DISTANCE_TIME_BOUNDS:
                            lo, hi = DISTANCE_TIME_BOUNDS[mesafe]
                            if not (lo <= sec <= hi):
                                is_valid = 0
                                reject_reason = "time_out_of_bounds"
                        min_s = STYLE_DISTANCE_MIN_SECONDS.get((mesafe, stil))
                        if is_valid and min_s and sec < min_s:
                            is_valid = 0
                            reject_reason = "below_style_min"

                parsed_rows.append(
                    {
                        "yaris_no": em["yaris_no"],
                        "mesafe": mesafe,
                        "stil": stil,
                        "cinsiyet": cinsiyet,
                        "sira": sira,
                        "sporcu_adi": sporcu_adi,
                        "dogum_yili": dogum_yili,
                        "kulup_adi": kulup_adi,
                        "derece": derece,
                        "derece_saniye": sec,
                        "puan": puan,
                        "zaman_kontrolu": zk,
                        "kulvar": kulvar,
                        "giris_derecesi": entry_disp,
                        "is_valid": is_valid,
                        "reject_reason": reject_reason,
                    }
                )

    valid_cnt = sum(1 for r in parsed_rows if r["is_valid"] == 1)
    return {
        "meet": {
            "musabaka_adi": (meet_attr.get("name") or "").strip() or None,
            "sehir": sehir,
            "yaris_tarihi_baslangic": ybas,
            "yaris_tarihi_bitis": ybit,
            "havuz": "50m" if course == "LCM" else ("25m" if course == "SCM" else course),
        },
        "results": parsed_rows,
        "stats": {
            "total_results": len(parsed_rows),
            "valid_results": valid_cnt,
            "clubs": clubs_seen,
            "athletes": athletes_seen,
        },
    }
