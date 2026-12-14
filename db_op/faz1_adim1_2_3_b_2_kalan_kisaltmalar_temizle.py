# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.3.b.2: Kalan Kısaltmaların Açılımı ve Standardizasyonu

Kapsam:
- Kulüp/kurum: G.S.K./GSK -> Gençlik Ve Spor Kulübü, S.S.K. -> Su Sporları Kulübü,
               Y.S.K. -> Yüzme Spor Kulübü, B.Şehir -> Büyükşehir,
               Bld.Spor -> Belediyespor, Bld./Bel./Beld. -> Belediyesi,
               Hiz. -> Hizmetleri, Sp. -> Spor, Gen. -> Gençlik
- İl/ilçe (kulüp adı içi): K.Maraş -> Kahramanmaraş, D.Bakir/D.Bakır -> Diyarbakır,
                           T.Dağ -> Tekirdağ, Y.Mahalle -> Yenimahalle
- Unvan/okul: Şht. -> Şehit, Öğrt. -> Öğretmeni,
              M.T.A.L./MTAL/M.T.Anadolu Lisesi -> Mesleki Ve Teknik Anadolu Lisesi,
              A.İ.H.L./AİHL -> Anadolu İmam Hatip Lisesi,
              İ.H.O./Iho -> İmam Hatip Ortaokulu, İHL -> İmam Hatip Lisesi,
              O.O.(TAKIM) -> Ortaokulu (TAKIM)

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

EXCLUDE_IDS = {
    13947,  # DAVRAZ DOĞA S PORLARI GENÇ. VE
    13952,  # DAVRAZ DOĞA SPORL ARI GENÇ. VE
}

TR_WORD = r"[A-Za-zÇĞİÖŞÜçğıöşü]"
TR_WB = r"[A-Za-zÇĞİÖŞÜçğıöşü.]"


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def expand_name(name: str) -> str:
    s = name

    # 1. İl / ilçe kısaltmaları
    s = re.sub(rf"(?<!{TR_WORD})[Kk]\.Maraş(?=\s|$|[-,/)])", "Kahramanmaraş", s)
    s = re.sub(rf"(?<!{TR_WORD})D\.Bak[ıi]r(?=\s|$|[-,/)])", "Diyarbakır", s)
    s = re.sub(rf"(?<!{TR_WORD})T\.Dağ(?=\s|$|[-,/)])", "Tekirdağ", s)
    s = re.sub(rf"(?<!{TR_WORD})Y\.Mahalle(?=\s|$|[-,/)])", "Yenimahalle", s)

    # 2. Büyükşehir / Belediye
    s = re.sub(rf"(?<!{TR_WB})B\.Şehir(?=\s|$|[-,/)])", "Büyükşehir", s)
    s = re.sub(rf"(?<!{TR_WORD})Bld\.Spor(?=\s|$|[-,/)])", "Belediyespor", s)
    s = re.sub(rf"(?<!{TR_WORD})(?:Bld|Beld|Bel)\.(?=\s|$|[-,/)])", "Belediyesi", s)
    s = re.sub(rf"(?<!{TR_WORD})(?:Bld|Beld)(?=\s|$|[-,/)])", "Belediyesi", s)

    # 3. G.S.K. / GSK / G.H.S.K. / S.S.K. / Y.S.K. / kalan S.K.
    s = re.sub(rf"(?<!{TR_WB})(?:G\.S\.K\.?|GSK\.?|Gsk\.?)(?=\s|$|[-,/)])", "Gençlik Ve Spor Kulübü", s)
    s = re.sub(rf"(?<!{TR_WB})G\.H\.S\.K\.?(?=\s|$|[-,/)])", "Gençlik Hizmetleri Spor Kulübü", s)
    s = re.sub(rf"(?<!{TR_WB})(?:S\.S\.K\.?|S\.S\.Sk)(?=\s|$|[-,/)])", "Su Sporları Kulübü", s)
    s = re.sub(rf"(?<!{TR_WB})Y\.S\.K\.?(?=\s|$|[-,/)])", "Yüzme Spor Kulübü", s)

    # 4. Hiz. / Gen. / Glş. / Kol. / Sp.
    s = re.sub(rf"(?<!{TR_WORD})Hiz\.\s*", "Hizmetleri ", s)
    s = re.sub(rf"(?<!{TR_WORD})Gen\.\s*", "Gençlik ", s)
    s = re.sub(rf"(?<!{TR_WORD})Glş\.\s*", "Geliştirme ", s)
    s = re.sub(rf"(?<!{TR_WORD})Kol\.\s*", "Koleji ", s)
    s = re.sub(rf"(?<!{TR_WORD})Sp\.(?=\s|$|[-,/)])", "Spor", s)
    s = re.sub(rf"(?<!{TR_WORD})Sp(?=\s|$|[-,/)])", "Spor", s)

    # 4b. Kalan S.K. / S K . / SK. / SK (Kol., Hiz., Glş. sonrası)
    s = re.sub(rf"(?<!{TR_WB})(?:S\s+K\s*\.|S\.K\.?|Sk\.?|SK\.?)(?=\s|$|[-,/)])", "Spor Kulübü", s)

    # 5. Unvanlar: Şht. / Öğrt.
    s = re.sub(rf"(?<!{TR_WORD})Şht\.\s*", "Şehit ", s)
    s = re.sub(rf"(?<!{TR_WORD})Öğrt\.\s*", "Öğretmeni ", s)

    # 6. Okul kısaltmaları: M.T.A.L., A.İ.H.L., İ.H.O., İHL, O.O.(TAKIM)
    s = re.sub(rf"(?<!{TR_WB})(?:M\.T\.A\.L\.?|MTAL|Mtal|M\.T\.Anadolu Lisesi)(?=\s|$|[-,/)])", "Mesleki Ve Teknik Anadolu Lisesi", s)
    s = re.sub(rf"(?<!{TR_WB})(?:A\.İ\.H\.L\.?|AİHL|Aihl)(?=\s|$|[-,/)])", "Anadolu İmam Hatip Lisesi", s)
    s = re.sub(rf"(?<!{TR_WB})(?:İ\.H\.O\.?|Iho)(?=\s|$|[-,/)])", "İmam Hatip Ortaokulu", s)
    s = re.sub(rf"(?<!{TR_WB})İHL(?=\s|$|[-,/)])", "İmam Hatip Lisesi", s)
    s = re.sub(rf"(?<!{TR_WB})O\.O\.\(TAKIM\)", "Ortaokulu (TAKIM)", s)

    if s != name:
        s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi, toplam_sporcu_sayisi FROM kulupler ORDER BY id"
    ).fetchall()

    name_to_rows = {}
    for r in rows:
        key = tr_lower(r["kulup_adi"].strip())
        name_to_rows.setdefault(key, []).append(dict(r))

    proposals = []
    for r in rows:
        cid = r["id"]
        name = r["kulup_adi"]
        if "*" in name or cid in EXCLUDE_IDS:
            continue
        new_name = expand_name(name)
        if new_name != name:
            proposals.append({
                "id": cid,
                "eski_ad": name,
                "yeni_ad": new_name,
                "okul_mu": r["okul_mu"],
                "il": r["il"] or "",
                "yaris_sayisi": r["toplam_yaris_sayisi"],
                "sporcu_sayisi": r["toplam_sporcu_sayisi"],
            })

    def is_school_name(n: str, okul_mu: int) -> bool:
        return bool(okul_mu) or any(
            kw in n for kw in ("İlkokulu", "Ortaokulu", "Lisesi", "İlköğretim Okulu")
        )

    def city_in_name(city: str, n: str) -> bool:
        if not city:
            return False
        nl = tr_lower(n)
        return tr_lower(city) in nl

    for p in proposals:
        k = tr_lower(p["yeni_ad"])
        existing = [er for er in name_to_rows.get(k, []) if er["id"] != p["id"]]
        if existing:
            existing.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
            master = existing[0]
            m_il = master["il"] or ""
            p_il = p["il"]
            if (
                is_school_name(p["yeni_ad"], p["okul_mu"])
                and p_il
                and m_il
                and tr_lower(p_il) != tr_lower(m_il)
                and not city_in_name(p_il, p["yeni_ad"])
                and not city_in_name(m_il, p["yeni_ad"])
            ):
                p["yeni_ad"] = f"{p['yeni_ad']} ({p_il})"

    target_groups = {}
    for p in proposals:
        k = tr_lower(p["yeni_ad"])
        target_groups.setdefault(k, []).append(p)

    report_rows = []
    for k, group in target_groups.items():
        existing = [er for er in name_to_rows.get(k, []) if er["id"] not in {g["id"] for g in group}]
        if existing:
            existing.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
            master = existing[0]
            for g in group:
                report_rows.append({
                    **g,
                    "islem": "BIRLESTIR_MEVCUT_ILE",
                    "hedef_id": master["id"],
                    "hedef_mevcut_ad": master["kulup_adi"],
                    "hedef_il": master["il"] or "",
                })
        elif len(group) > 1:
            group_sorted = sorted(group, key=lambda x: (-x["yaris_sayisi"], x["id"]))
            master = group_sorted[0]
            report_rows.append({
                **master,
                "islem": "ISIM_GUNCELLE_ANA",
                "hedef_id": master["id"],
                "hedef_mevcut_ad": master["yeni_ad"],
                "hedef_il": master["il"],
            })
            for g in group_sorted[1:]:
                report_rows.append({
                    **g,
                    "islem": "BIRLESTIR_GRUP_ICI",
                    "hedef_id": master["id"],
                    "hedef_mevcut_ad": master["yeni_ad"],
                    "hedef_il": master["il"],
                })
        else:
            g = group[0]
            report_rows.append({
                **g,
                "islem": "ISIM_GUNCELLE",
                "hedef_id": g["id"],
                "hedef_mevcut_ad": "",
                "hedef_il": "",
            })

    report_rows.sort(key=lambda x: x["id"])
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_3_b_2_kalan_kisaltmalar_{suffix}.csv"

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "yeni_ad", "islem", "hedef_id",
                "hedef_mevcut_ad", "il", "hedef_il", "okul_mu",
                "yaris_sayisi", "sporcu_sayisi",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    counts = {}
    for rr in report_rows:
        counts[rr["islem"]] = counts.get(rr["islem"], 0) + 1

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam etkilenen kayit: {len(report_rows)}")
    print("Islem dagilimi:", counts)
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for rr in report_rows:
                if rr["islem"] in ("ISIM_GUNCELLE", "ISIM_GUNCELLE_ANA"):
                    cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (rr["yeni_ad"], rr["id"]))
            for rr in report_rows:
                if rr["islem"] in ("BIRLESTIR_MEVCUT_ILE", "BIRLESTIR_GRUP_ICI"):
                    merge_club(cur, rr["id"], rr["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
