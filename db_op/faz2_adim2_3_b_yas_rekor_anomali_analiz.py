# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.3.b (Analiz): Yas Ortalamasi/Std Sapma + TYF Yas Rekorlari Anomali Raporu

Salt-okunur analiz betigi (veritabaninda degisiklik yapmaz).
Kriterler:
1. ORT_ALTI: n>=6 yarista diger sporcularin std<=1.5 ve (ort - yas) >= 4.0
2. COCUK_YARIS_USTU: n>=6, digerlerinin ort<=12.5 ve std<=1.5 iken (yas - ort) >= 4.0
3. REKOR_ALTI_LT13: yas<=12 iken TYF 13 Yas rekorundan hizli (derece_saniye > 19.0)
4. REKOR_ALTI_EXACT: 13<=yas<=19 iken TYF kendi yas rekorundan hizli (derece_saniye > 19.0)

Cikti: db_op/raporlar/faz2_adim2_3_b_yas_rekor_anomali_analiz.csv
"""
import csv
import json
import re
import sqlite3
import statistics
import urllib.request
from collections import defaultdict
from pathlib import Path

from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"
CACHE_PATH = REPORT_DIR / "tyf_rekorlar.json"
TYF_URL = "https://www.tyf.gov.tr/spor/yuzme/rekorlar.html"


def parse_time(s: str):
    s = s.strip()
    m = re.match(r"^(\d{1,2}):(\d{2}\.\d{2})$", s)
    if m:
        return int(m.group(1)) * 60 + float(m.group(2))
    m2 = re.match(r"^(\d{2}\.\d{2})$", s)
    if m2:
        return float(m2.group(1))
    return None


def norm_stil(s: str) -> str:
    u = (
        s.upper()
        .replace("İ", "I")
        .replace("Ü", "U")
        .replace("Ş", "S")
        .replace("Ğ", "G")
        .replace("Ö", "O")
        .replace("Ç", "C")
    )
    if "SERBEST" in u:
        return "Serbest"
    if "SIRT" in u:
        return "Sırtüstü"
    if "KURBA" in u:
        return "Kurbağalama"
    if "KELEBEK" in u:
        return "Kelebek"
    if "KARIS" in u:
        return "Karışık"
    return s


def load_tyf_records():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if CACHE_PATH.exists():
        raw = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        return {tuple(k.split("|")): v for k, v in raw.items()}

    req = urllib.request.Request(TYF_URL, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    records = {}
    for t in soup.find_all("table"):
        cur_age, cur_gen, cur_havuz = None, None, None
        for tr in t.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            if len(cells) == 1 and "Rekorları" in cells[0]:
                m = re.match(r"^(\d+)\+?\s+Yaş\s+(Erkek|Kadın|Karma)\s+.*\((25m|50m)", cells[0])
                if m:
                    cur_age = int(m.group(1))
                    cur_gen = m.group(2).upper().replace("İ", "I")
                    cur_havuz = m.group(3)
            elif len(cells) >= 3 and cur_age and cur_gen in ("ERKEK", "KADIN"):
                ev_str, _, tm_str = cells[0], cells[1], cells[2]
                if "Bayrak" in ev_str or "4x" in ev_str:
                    continue
                m_ev = re.match(r"^(\d+)m\s+(.+)$", ev_str)
                sec = parse_time(tm_str)
                if m_ev and sec:
                    key = (str(cur_age), cur_gen, cur_havuz, m_ev.group(1), norm_stil(m_ev.group(2)))
                    if key not in records or sec < records[key]:
                        records[key] = sec

    CACHE_PATH.write_text(
        json.dumps({"|".join(k): v for k, v in records.items()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return records


def main():
    records = load_tyf_records()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    by_name = defaultdict(list)
    sp_meta = {}
    sp_ys_count = defaultdict(int)
    for r in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi FROM sporcular"
    ):
        sp_meta[r["id"]] = dict(r)
        by_name[(r["sporcu_adi"] or "").strip().upper()].append((r["id"], r["dogum_yili"]))

    rows = conn.execute(
        """
        SELECT ys.id, ys.sporcu_id, s.sporcu_adi, s.dogum_yili, s.cinsiyet,
               ys.event_id, ys.yaris_no, ys.mesafe, ys.stil, COALESCE(ys.yas_grubu, '') as yas_grubu,
               ys.derece, ys.derece_saniye, ys.dosya_adi, ys.ham_satir,
               e.havuz, CAST(substr(e.yaris_tarihi_baslangic, 1, 4) AS INT) as ey
        FROM yaris_sonuclari ys
        JOIN sporcular s ON s.id = ys.sporcu_id
        JOIN events e ON e.id = ys.event_id
        WHERE s.dogum_yili IS NOT NULL
          AND s.cinsiyet IN ('Erkek', 'Kadın', 'ERKEK', 'KADIN')
          AND e.yaris_tarihi_baslangic IS NOT NULL
        """
    ).fetchall()

    races = defaultdict(list)
    for r in rows:
        sp_ys_count[r["sporcu_id"]] += 1
        ag = r["ey"] - r["dogum_yili"]
        if 4 <= ag <= 95:
            races[(r["event_id"], r["yaris_no"], r["mesafe"], r["stil"], r["yas_grubu"], r["cinsiyet"])].append(
                (dict(r), ag)
            )

    findings = defaultdict(list)

    for rkey, items in races.items():
        ages = [ag for _, ag in items]
        for idx, (r, ag) in enumerate(items):
            flags = []
            m_val, sd_val = None, None
            if len(items) >= 6:
                others = ages[:idx] + ages[idx + 1 :]
                m_val = statistics.mean(others)
                sd_val = statistics.stdev(others)
                if sd_val <= 1.5:
                    if m_val - ag >= 4.0:
                        flags.append("ORT_ALTI")
                    elif m_val <= 12.5 and ag - m_val >= 4.0:
                        flags.append("COCUK_YARIS_USTU")

            rec_sec = None
            sec = r["derece_saniye"]
            if sec is not None and sec > 19.0 and 4 <= ag <= 19:
                g = r["cinsiyet"].upper().replace("İ", "I")
                hv = "25m" if r["havuz"] == "25m" else ("50m" if r["havuz"] == "50m" else None)
                check_age = "13" if ag <= 12 else str(ag)
                if hv:
                    rec_sec = records.get((check_age, g, hv, str(r["mesafe"]), r["stil"]))
                else:
                    cands = [
                        records.get((check_age, g, h, str(r["mesafe"]), r["stil"]))
                        for h in ("25m", "50m")
                        if records.get((check_age, g, h, str(r["mesafe"]), r["stil"]))
                    ]
                    rec_sec = min(cands) if cands else None
                if rec_sec and sec < rec_sec:
                    flags.append("REKOR_ALTI_LT13" if ag <= 12 else "REKOR_ALTI_EXACT")

            if flags:
                findings[r["sporcu_id"]].append({
                    "flags": flags,
                    "r": r,
                    "ag": ag,
                    "m": m_val,
                    "sd": sd_val,
                    "rec": rec_sec,
                })

    out_rows = []
    group_counts = defaultdict(int)
    for sid, flist in sorted(findings.items()):
        meta = sp_meta[sid]
        all_flags = sorted({fl for x in flist for fl in x["flags"]})
        # Oncelikli ornek satiri sec (ORT_ALTI > REKOR_ALTI_LT13 > COCUK_YARIS_USTU > REKOR_ALTI_EXACT)
        prio = {"ORT_ALTI": 0, "REKOR_ALTI_LT13": 1, "COCUK_YARIS_USTU": 2, "REKOR_ALTI_EXACT": 3}
        best = min(flist, key=lambda x: min(prio[f] for f in x["flags"]))
        r0 = best["r"]

        if "ORT_ALTI" in all_flags:
            grup = "YAS_DY_KAYMASI"
        elif "COCUK_YARIS_USTU" in all_flags and "REKOR_ALTI_LT13" not in all_flags:
            grup = "KARISMIS_ADAS"
        elif "REKOR_ALTI_LT13" in all_flags:
            grup = "DERECE_MESAFE_HATASI"
        else:
            grup = "REKOR_KONTROL"
        group_counts[grup] += 1

        # Tahmini gercek dogum yili (yas->dy kaymasi icin)
        dy = meta["dogum_yili"]
        est_dy = ""
        if "ORT_ALTI" in all_flags and dy >= 2010:
            est_dy = str(r0["ey"] - (dy - 2000))

        twins = [
            f"{tid}({tdy})"
            for tid, tdy in by_name[(meta["sporcu_adi"] or "").strip().upper()]
            if tid != sid
        ]

        out_rows.append({
            "sporcu_id": sid,
            "sporcu_adi": meta["sporcu_adi"],
            "dogum_yili": dy,
            "cinsiyet": meta["cinsiyet"],
            "birincil_kulup_id": meta["birincil_kulup_id"] or "",
            "toplam_ys": sp_ys_count[sid],
            "anomali_grubu": grup,
            "bayraklar": ",".join(all_flags),
            "anomali_yaris_sayisi": len(flist),
            "ornek_yaris_yili": r0["ey"],
            "ornek_yas": best["ag"],
            "ornek_yaris_ort": f"{best['m']:.1f}" if best["m"] is not None else "",
            "ornek_yaris_std": f"{best['sd']:.2f}" if best["sd"] is not None else "",
            "ornek_mesafe_stil": f"{r0['mesafe']} {r0['stil']}",
            "ornek_derece": r0["derece"] or "",
            "tyf_rekor": f"{best['rec']:.2f}" if best["rec"] is not None else "",
            "tahmini_gercek_dy": est_dy,
            "ayni_isim_adaylar": "; ".join(twins[:5]),
            "ornek_dosya": r0["dosya_adi"] or "",
            "ornek_ham_satir": (r0["ham_satir"] or "")[:120],
        })

    csv_path = REPORT_DIR / "faz2_adim2_3_b_yas_rekor_anomali_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()) if out_rows else [])
        w.writeheader()
        w.writerows(out_rows)

    print(f"Toplam bayraklanan sporcu: {len(out_rows)}")
    print(f"Gruplar: {dict(group_counts)}")
    print(f"Rapor: {csv_path}")
    conn.close()


if __name__ == "__main__":
    main()
