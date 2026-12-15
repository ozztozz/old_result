# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.5–1.11 (Analiz): İletişim, Sosyal Medya, Konum ve Zaman Damgası Denetimi (Salt-Okunur)
"""
import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_PATH = BASE_DIR / "raporlar" / "faz1_adim1_6_iletisim_konum_analiz.csv"

CONTACT_COLS = [
    "adres", "telefon", "web_sitesi", "google_maps_url",
    "instagram", "facebook", "enlem", "boylam",
]


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        """
        SELECT id, kulup_adi, il, adres, telefon, web_sitesi, google_maps_url,
               instagram, facebook, enlem, boylam, iletisim_guncellenme_tarihi
        FROM kulupler
        ORDER BY id
        """
    ).fetchall()

    findings = []
    counts = defaultdict(int)
    phone_groups = defaultdict(list)

    for r in rows:
        cid = r["id"]

        # 1. Boş stringler ('')
        for col in CONTACT_COLS[:-2] + ["iletisim_guncellenme_tarihi"]:
            val = r[col]
            if isinstance(val, str) and val.strip() == "":
                counts[f"BOS_STRING_{col}"] += 1
                findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": col, "sorun": "BOS_STRING", "deger": repr(val)})

        # 2. adres whitespace
        adres = r["adres"]
        if adres and (re.search(r"[\r\n\t]", adres) or "  " in adres):
            counts["ADRES_WHITESPACE"] += 1
            findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "adres", "sorun": "WHITESPACE", "deger": adres})

        # 3. telefon
        tel = (r["telefon"] or "").strip()
        if tel:
            digits = re.sub(r"\D", "", tel)
            if digits.startswith("90") and len(digits) == 12:
                norm_tel = "0" + digits[2:]
            else:
                norm_tel = digits
            phone_groups[norm_tel].append((cid, r["kulup_adi"], r["il"] or "", tel))
            if len(norm_tel) not in (7, 10, 11) or re.search(r"[a-zA-Z]", tel):
                counts["TELEFON_FORMAT_ANOMALI"] += 1
                findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "telefon", "sorun": "FORMAT_ANOMALI", "deger": tel})

        # 4. web_sitesi
        web = (r["web_sitesi"] or "").strip()
        if web:
            low = web.lower()
            if "instagram.com" in low or "facebook.com" in low or "fb.com" in low:
                counts["WEB_SOSYAL_MEDYA"] += 1
                findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "web_sitesi", "sorun": "SOSYAL_MEDYA_LINKI", "deger": web})
            elif not low.startswith(("http://", "https://")) or " " in web:
                counts["WEB_FORMAT"] += 1
                findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "web_sitesi", "sorun": "SEMASIZ_VEYA_BOSLUK", "deger": web})

        # 5. google_maps_url
        gmaps = (r["google_maps_url"] or "").strip()
        if gmaps:
            low = gmaps.lower()
            if not any(d in low for d in ("google.com/maps", "goo.gl/maps", "maps.app.goo.gl", "maps.google.com")):
                counts["GMAPS_FORMAT"] += 1
                findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "google_maps_url", "sorun": "FORMAT_DISI", "deger": gmaps})

        # 6. instagram / facebook
        ig = (r["instagram"] or "").strip()
        if ig:
            low = ig.lower()
            if "facebook.com" in low:
                counts["IG_ICINDE_FB"] += 1
                findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "instagram", "sorun": "YANLIS_PLATFORM", "deger": ig})
            elif "?" in ig or not low.startswith("https://www.instagram.com/"):
                counts["IG_KANONIK_DEGIL"] += 1
                findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "instagram", "sorun": "KANONIK_DEGIL", "deger": ig})

        fb = (r["facebook"] or "").strip()
        if fb:
            low = fb.lower()
            if "instagram.com" in low:
                counts["FB_ICINDE_IG"] += 1
                findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "facebook", "sorun": "YANLIS_PLATFORM", "deger": fb})
            elif "?" in fb or not low.startswith("https://www.facebook.com/"):
                counts["FB_KANONIK_DEGIL"] += 1
                findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "facebook", "sorun": "KANONIK_DEGIL", "deger": fb})

        # 7. Koordinatlar
        lat, lon = r["enlem"], r["boylam"]
        if (lat is None) != (lon is None):
            counts["KOORD_KISMI"] += 1
            findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "enlem/boylam", "sorun": "KISMI_KOORDINAT", "deger": f"{lat},{lon}"})
        elif lat is not None and lon is not None:
            if lat == 0 or lon == 0 or not (35.0 <= lat <= 43.0 and 25.0 <= lon <= 46.0):
                counts["KOORD_SINIR_DISI"] += 1
                findings.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "enlem/boylam", "sorun": "TR_SINIR_DISI_VEYA_0", "deger": f"{lat},{lon}"})

        # 8. Yetim iletisim_guncellenme_tarihi
        if r["iletisim_guncellenme_tarihi"]:
            all_empty = all(r[c] is None or (isinstance(r[c], str) and r[c].strip() == "") for c in CONTACT_COLS)
            if all_empty:
                counts["YETIM_ILETISIM_TARIHI"] += 1

    shared_phones = {k: v for k, v in phone_groups.items() if len(v) > 1 and k}
    counts["ORTAK_TELEFON_GRUBU"] = len(shared_phones)

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT_PATH, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "kulup_adi", "sutun", "sorun", "deger"])
        writer.writeheader()
        writer.writerows(findings)

    print(f"Taranan kulup: {len(rows)}")
    print("Bulgular:")
    for k, v in sorted(counts.items()):
        print(f"  - {k}: {v}")
    print(f"Rapor ({len(findings)} satir): {REPORT_PATH}")


if __name__ == "__main__":
    main()
