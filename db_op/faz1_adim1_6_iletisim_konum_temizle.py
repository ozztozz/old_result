# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.6: İletişim, Web, Sosyal Medya ve Yetim Zaman Damgası Temizliği

Kapsam:
1. adres = '' -> NULL
2. web_sitesi içindeki sosyal medya linklerini (boşsa) instagram/facebook sütununa taşı + web_sitesi = NULL
3. Şemasız web_sitesi değerlerine https:// ekle
4. instagram / facebook URL'lerini kanonik https://www.instagram.com/... ve https://www.facebook.com/...
   biçimine getir, gereksiz takip/dil query parametrelerini (?hl=, ?locale=, ?igsh=, ?utm_*, ?fref=, ?mibextid=) temizle
5. Tüm iletişim/konum alanları boş olan kayıtlarda yetim iletisim_guncellenme_tarihi = NULL yap

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

CONTACT_COLS = [
    "adres", "telefon", "web_sitesi", "google_maps_url",
    "instagram", "facebook", "enlem", "boylam",
]
KEEP_QUERY_KEYS = {"id", "fbid", "set"}


def canonicalize_social(url: str, platform: str) -> str:
    u = url.strip()
    if not u:
        return u
    if not u.lower().startswith(("http://", "https://")):
        u = "https://" + u
    p = urlparse(u)
    netloc = f"www.{platform}.com"
    kept = [(k, v) for k, v in parse_qsl(p.query) if k.lower() in KEEP_QUERY_KEYS]
    new_query = urlencode(kept)
    path = p.path or "/"
    return urlunparse(("https", netloc, path, "", new_query, ""))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        """
        SELECT id, kulup_adi, adres, telefon, web_sitesi, google_maps_url,
               instagram, facebook, enlem, boylam, iletisim_guncellenme_tarihi
        FROM kulupler
        ORDER BY id
        """
    ).fetchall()

    actions = []
    updates = []

    for r in rows:
        cid = r["id"]
        row_changes = {}

        # 1. adres = '' -> NULL
        if isinstance(r["adres"], str) and r["adres"].strip() == "":
            row_changes["adres"] = None
            actions.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "adres", "eski": repr(r["adres"]), "yeni": "NULL"})

        # 2. web_sitesi
        web = (r["web_sitesi"] or "").strip()
        if web:
            low = web.lower()
            if "instagram.com" in low:
                row_changes["web_sitesi"] = None
                actions.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "web_sitesi", "eski": web, "yeni": "NULL (->instagram)"})
                if not (r["instagram"] or "").strip():
                    canon = canonicalize_social(web, "instagram")
                    row_changes["instagram"] = canon
                    actions.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "instagram", "eski": "", "yeni": canon})
            elif "facebook.com" in low or "fb.com" in low:
                row_changes["web_sitesi"] = None
                actions.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "web_sitesi", "eski": web, "yeni": "NULL (->facebook)"})
                if not (r["facebook"] or "").strip():
                    canon = canonicalize_social(web, "facebook")
                    row_changes["facebook"] = canon
                    actions.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "facebook", "eski": "", "yeni": canon})
            elif not low.startswith(("http://", "https://")) and " " not in web:
                new_web = "https://" + web
                row_changes["web_sitesi"] = new_web
                actions.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "web_sitesi", "eski": web, "yeni": new_web})

        # 3. instagram / facebook kanonikleştirme
        ig = (r["instagram"] or "").strip()
        if ig and "instagram" not in row_changes:
            canon_ig = canonicalize_social(ig, "instagram")
            if canon_ig != ig:
                row_changes["instagram"] = canon_ig
                actions.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "instagram", "eski": ig, "yeni": canon_ig})

        fb = (r["facebook"] or "").strip()
        if fb and "facebook" not in row_changes:
            canon_fb = canonicalize_social(fb, "facebook")
            if canon_fb != fb:
                row_changes["facebook"] = canon_fb
                actions.append({"id": cid, "kulup_adi": r["kulup_adi"], "sutun": "facebook", "eski": fb, "yeni": canon_fb})

        # 4. Yetim iletisim_guncellenme_tarihi
        if r["iletisim_guncellenme_tarihi"]:
            eff = {c: row_changes.get(c, r[c]) for c in CONTACT_COLS}
            all_empty = all(v is None or (isinstance(v, str) and v.strip() == "") for v in eff.values())
            if all_empty:
                row_changes["iletisim_guncellenme_tarihi"] = None
                actions.append({
                    "id": cid,
                    "kulup_adi": r["kulup_adi"],
                    "sutun": "iletisim_guncellenme_tarihi",
                    "eski": r["iletisim_guncellenme_tarihi"],
                    "yeni": "NULL",
                })

        if row_changes:
            updates.append((cid, row_changes))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_6_iletisim_konum_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "kulup_adi", "sutun", "eski", "yeni"])
        writer.writeheader()
        writer.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Etkilenen kulup: {len(updates)}, Toplam alan guncellemesi: {len(actions)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for cid, chg in updates:
                set_clause = ", ".join(f"{col} = ?" for col in chg.keys())
                cur.execute(f"UPDATE kulupler SET {set_clause} WHERE id = ?", (*chg.values(), cid))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise
    conn.close()


if __name__ == "__main__":
    main()
