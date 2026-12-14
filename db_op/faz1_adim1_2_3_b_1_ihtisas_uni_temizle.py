# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.3.b.1: İhtisas, Yüzme İhtisas, Üniversite ve Esk. Kısaltmalarının Açılımı

Kapsam:
- İhtisas: İh., İh, İht., İht, Ih., Y.İh., Y.İh, Yüz.İht., Yüz.İh.
- Yüzme İhtisas / Kulübü: Yİ., Yİ, Y.İ., Y.İ, Y.İ.K., Y.İ.K, Y.I.K., Y.I.K
- Üniversite: Üni., Üni, Ünv., Ünv, Üniv., Üniv, Ün.
- İl (kulüp adı içi): Esk. -> Eskişehir
- Hariç tutulanlar: '*' maskeli kayıtlar, 1.2.6.b sütun kayması / soyad yapışık kayıtlar, İ.Y.İ.K. (1.2.3.d)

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

# 1.2.6.b sütun kayması / soyad yapışması / 1.2.3.d hariç tutulan ID'ler
EXCLUDE_IDS = {
    13265,  # KENDERUN YÜZME İH
    13267,  # ERDOĞ ÇUKUROVA ÜNİ.
    13274,  # YILDIKENDERUN YÜZME İH
    13736,  # ZM R EGE ÜN .
    13753,  # GAZ ÜN . S.K.-ANKARA
    13767,  # İ.Y.İ.K. (1.2.3.d)
    13978,  # ÇEVRE SPOR K.-İ S TANBUL
    14091,  # YAKIN DOĞU ÜN İ. KKTC
    14141,  # ÇALIŞKAN EGE ÜNİ.-İZMİR
    14158,  # ÖZKAYAHA EGE ÜNİ.-İZMİR
    14172,  # DÜLGER SELÇUK ÜNİ.-KONYA
    14175,  # ÇİÇEK YILM SELÇUK ÜNİ.-KONYA
    14216,  # GÖRKEM SELÇUK ÜNİ.-KONYA
    14219,  # BENİNGTON YEŞİLYURT SPOR K.-İSTANBUL
    14267,  # 1996 EDİRNE YÜZME İHT.
    13947,  # DAVRAZ DOĞA S PORLARI GENÇ. VE (1.2.6.b sütun kayması)
    13952,  # DAVRAZ DOĞA SPORL ARI GENÇ. VE (1.2.6.b sütun kayması)
    23500,  # TYF Y.K.ÜYESİ VE MASTERLAR BRANSI (1.2.6.b protokol unvanı)
}

TR_WORD = r"[A-Za-zÇĞİÖŞÜçğıöşü]"


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def expand_name(name: str) -> str:
    s = name

    # 1. Esk. / Ç.Kale -> Eskişehir / Çanakkale
    s = re.sub(rf"(?<!{TR_WORD})Esk\.\s*", "Eskişehir ", s)
    s = re.sub(rf"(?<!{TR_WORD})Ç\.Kale(?=\s|$|[-,/)])", "Çanakkale", s)

    # 2. B.Ş.B. / B.B. -> Büyükşehir Belediyesi / Büyükşehir
    s = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])B\.Ş\.B\.?\s*", "Büyükşehir Belediyesi ", s)
    s = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])B\.B\.?\s*", "Büyükşehir ", s)

    # 3. Y.İ.S.K. -> Yüzme İhtisas Spor Kulübü
    s = re.sub(rf"(?<!{TR_WORD})Y\.[İI]\.S\.K\.?\s*", "Yüzme İhtisas Spor Kulübü ", s)

    # 4. Y.İ.K. / Y.İ.K / Y.I.K. / Y.I.K -> Yüzme İhtisas Kulübü
    s = re.sub(rf"(?<!{TR_WORD})Y\.[İI]\.K\.?\s*", "Yüzme İhtisas Kulübü ", s)

    # 5. Üniv. / Ünv. / Üni. / Ün. -> Üniversitesi (Y.K. öncesinde ki Ünv.Y.K. ayrılsın)
    s = re.sub(rf"(?<!{TR_WORD})(?:Üniv|Ünv|Üni|Ün)\.\s*", "Üniversitesi ", s)
    s = re.sub(rf"(?<!{TR_WORD})(?:Üniv|Ünv|Üni)(?=\s|$|[-,/)])", "Üniversitesi", s)

    # 6. Y.K. -> Yüzme Kulübü (Y.İ.K. ve Ünv. sonrası)
    s = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])Y\.K\.?\s*", "Yüzme Kulübü ", s)

    # 7. Yİ. / Y.İ. -> Yüzme İhtisas
    s = re.sub(rf"(?<!{TR_WORD})(?:Yİ\.|Y\.İ\.)\s*", "Yüzme İhtisas ", s)
    s = re.sub(rf"(?<!{TR_WORD})Y\.İ(?![A-Za-zÇĞİÖŞÜçğıöşü.])\s*", "Yüzme İhtisas ", s)

    # 8. Y.İh. / Y.İh -> Yüzme İhtisas
    s = re.sub(rf"(?<!{TR_WORD})Y\.İh\.?\s*", "Yüzme İhtisas ", s)

    # 9. Yüz.İht. / Yüz.İh. -> Yüzme İhtisas
    s = re.sub(rf"(?<!{TR_WORD})Yüz\.\s*(?:İht|İh)\.?\s*", "Yüzme İhtisas ", s)

    # 10. İht. / İht / İh. / İh / Ih. -> İhtisas
    s = re.sub(rf"(?<!{TR_WORD})(?:İht|İh|Ih)\.\s*", "İhtisas ", s)
    s = re.sub(rf"(?<!{TR_WORD})(?:İht|İh)(?=\s|$|[-,/)])", "İhtisas", s)

    # 11. Genç. -> Gençlik, Vak. -> Vakfı, Eğt. -> Eğitim
    s = re.sub(rf"(?<!{TR_WORD})Genç\.\s*", "Gençlik ", s)
    s = re.sub(rf"(?<!{TR_WORD})Vak\.\s*", "Vakfı ", s)
    s = re.sub(rf"(?<!{TR_WORD})[Ee]ğt\.\s*", "Eğitim ", s)

    # 12. S.K. / S. K. / S K. / Sk. / SK. / SK / Sk / S.k -> Spor Kulübü (S.S.K. ve G.S.K. korunur)
    s = re.sub(
        rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])(?:S\.K\.|S\.\s+K\.|S\s+K\.|Sk\.|SK\.|S\.k\.?)\s*",
        "Spor Kulübü ",
        s,
    )
    s = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])(?:SK|Sk|S\.K)(?=\s|$|[-,/)])", "Spor Kulübü", s)

    # 13. Klb. / Klb / tekil K. -> Kulübü
    s = re.sub(rf"(?<!{TR_WORD})Klb\.?\s*", "Kulübü ", s)
    s = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])K\.(?=\s|$|[-,/)])", "Kulübü", s)

    # 14. Okul kısaltmaları: Öz.O (tekil), Öz., And.Lis., A.L., ANDL, And., Lis., İ.H.O.O., İ.Ö.O., İ.O., O.O., OO, O.Okulu
    s = re.sub(rf"(?<!{TR_WORD})(?:Öz\.O\.?|Özel O\.?)(?=\s|$|[-,/)])", "Özel Okulu", s)
    s = re.sub(rf"(?<!{TR_WORD})Öz\.\s*", "Özel ", s)
    s = re.sub(rf"(?<!{TR_WORD})And\.\s*Lis(?:esi|\.)\s*", "Anadolu Lisesi ", s)
    s = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])(?:A\.L\.?|ANDL)(?=\s|$|[-,/)])", "Anadolu Lisesi", s)
    s = re.sub(rf"(?<!{TR_WORD})And\.\s*", "Anadolu ", s)
    s = re.sub(rf"(?<!{TR_WORD})Lis\.(?=\s|$|[-,/)])", "Lisesi", s)

    s = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])(?:İ\.H\.O\.O\.?|I\.H\.O\.O\.?)(?=\s|$|[-,/)])", "İmam Hatip Ortaokulu", s)
    s = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])(?:İ\.Ö\.O\.?|I\.Ö\.O\.?)(?=\s|$|[-,/)])", "İlköğretim Okulu", s)
    s = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])(?:İ\.O\.?|I\.O\.)(?=\s|$|[-,/)])", "İlkokulu", s)
    s = re.sub(rf"(?<![A-Za-zÇĞİÖŞÜçğıöşü.])(?:O\.Okulu|O\s*\.O\.?|OO|Oo\.?)(?=\s|$|[-,/)])", "Ortaokulu", s)

    if s != name:
        s = re.sub(r"\bEğitim\s+Eğitim\b", "Eğitim", s)
        s = re.sub(r"\s+([-,/)])", r"\1", s)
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

    # Mevcut kulüp adlarını küçük harf (Türkçe) ile haritala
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

    # Hedef isim bazında grupla (mevcut çakışma veya grup içi birleşme)
    # Farklı ildeki aynı isimli okulları yanlış birleştirmemek için il etiketi koruması:
    def is_school_name(n: str, okul_mu: int) -> bool:
        return bool(okul_mu) or any(
            kw in n for kw in ("İlkokulu", "Ortaokulu", "Lisesi", "İlköğretim Okulu")
        )

    def city_in_name(city: str, n: str) -> bool:
        if not city:
            return False
        nl = tr_lower(n)
        cl = tr_lower(city)
        if cl in nl:
            return True
        # Özel ilçe/semt eşleşmeleri (ör. Adapazarı -> Sakarya, Üsküdar -> İstanbul)
        if city == "İstanbul" and "üsküdar" in nl:
            return True
        if city == "Sakarya" and "adapazarı" in nl:
            return True
        return False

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
            # En yüksek yarış sayısına sahip mevcut kaydı ana hedef seç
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
            # Grup içi birleşme: en yüksek yarış sayısına sahip olanı ana seç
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
    csv_path = REPORT_DIR / f"faz1_adim1_2_3_b_1_ihtisas_uni_{suffix}.csv"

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
