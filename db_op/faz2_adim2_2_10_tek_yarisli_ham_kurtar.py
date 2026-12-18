# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.10: 1-Yarisli Supheli Adlarin ham_satir Uzerinden Kurtarilmasi

Kapsam (1 yarisli, ham_satir DOLU supheli kayitlar):
1. COP_SIL: Bos / terk / parser artigi ('MERK TERK', '35. , BISER')
2. TAKIM_ISARETLE: Bayrak takimlari ('2. Bahcesehir 11 ...', '2. NILSPOR 12 ...', 'Ted Ankara Kolejliler...')
3. KULUP_KAYMASI: Kulup adi sporcu_adi olmus ('51. Saltuk Bugra COBANOGLU04 Enka ...')
4. TEK_KELIME_SOYAD_KURTAR: '1 Ceyda Iktu 00:46,60' gibi ham_satir'dan tam soyadini kurtarma
   (varsa ayni kulup/sehirdeki mevcut adasina birlestirme, yoksa ad duzeltme)
5. AD_TEMIZLE: sporcu_adi icinde kalan (TK)/(fd) veya kulup/okul adini ayiklama.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I")
        .replace("ı", "I")
        .replace("Ş", "S")
        .replace("ş", "S")
        .replace("Ğ", "G")
        .replace("ğ", "G")
        .replace("Ü", "U")
        .replace("ü", "U")
        .replace("Ö", "O")
        .replace("ö", "O")
        .replace("Ç", "C")
        .replace("ç", "C")
        .upper()
        .strip()
    )


def title_first_upper_last(first: str, last: str) -> str:
    def cap_word(w: str) -> str:
        if not w:
            return ""
        return w[0].replace("i", "İ").upper() + w[1:].replace("I", "ı").lower()

    f_clean = " ".join(cap_word(w) for w in first.split())
    l_clean = norm_tr(last).replace("I", "I")
    # Turkce buyuk harf koru
    l_upper = (
        last.replace("i", "İ")
        .replace("ı", "I")
        .replace("ş", "Ş")
        .replace("ğ", "Ğ")
        .replace("ü", "Ü")
        .replace("ö", "Ö")
        .replace("ç", "Ç")
        .upper()
        .strip()
    )
    return f"{f_clean} {l_upper}".strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Mevcut sporcu indeksi (norm_tr(ad), dy) -> list of (id, ad, bkid, cinsiyet)
    sp_by_name = defaultdict(list)
    for r in conn.execute("SELECT id, sporcu_adi, dogum_yili, birincil_kulup_id, cinsiyet FROM sporcular"):
        sp_by_name[norm_tr(r["sporcu_adi"])].append(dict(r))

    sp_races = defaultdict(set)
    for sid, eid, yno, mes, stil in conn.execute(
        "SELECT sporcu_id, event_id, yaris_no, mesafe, stil FROM yaris_sonuclari"
    ):
        sp_races[sid].add((eid, yno, mes, stil))

    rows = conn.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet, s.birincil_kulup_id,
               COUNT(ys.id) as ys_cnt, MAX(ys.ham_satir) as ham,
               MAX(e.yaris_tarihi_baslangic) as yaris_tarih
        FROM sporcular s
        JOIN yaris_sonuclari ys ON ys.sporcu_id = s.id
        LEFT JOIN events e ON e.id = ys.event_id
        WHERE (s.cinsiyet IS NULL OR s.cinsiyet != 'Takım')
          AND s.sporcu_adi NOT LIKE 'Maskeli%'
          AND s.sporcu_adi NOT LIKE '%*%'
        GROUP BY s.id
        HAVING ys_cnt = 1
        ORDER BY s.id
        """
    ).fetchall()

    actions = []
    for r in rows:
        sid = r["id"]
        ad = (r["sporcu_adi"] or "").strip()
        ham = (r["ham"] or "").strip()
        if not ham:
            continue
        toks = ad.split()
        is_susp = (
            not ad
            or len(toks) < 2
            or len(toks) > 4
            or bool(re.search(r"[0-9()\[\]{}/\\:;?!@#$%^&+=_]", ad))
            or len(ad) < 6
            or len(ad) > 35
            or any(len(t) == 1 for t in toks)
        )
        if not is_susp:
            continue

        # 1. Cop kayitlar
        if ad in ("MERK", "BISER") and (
            re.match(r"^\d+\s+MERK\s+TERK$", ham, re.I)
            or re.match(r"^\d+\.\s*,\s*BISER\b", ham, re.I)
        ):
            actions.append({
                "sporcu_id": sid, "eski_ad": ad, "islem": "COP_SIL",
                "yeni_ad": "", "hedef_id": "", "detay": ham[:80],
            })
            continue

        # 2. Bayrak takimi
        if (
            (ad == "Bahçeşehir" and "2. Bahçeşehir 11" in ham)
            or (ad == "NİLSPOR" and "2. NİLSPOR 12" in ham)
            or (ad == "Ted Ankara Kolejliler Spor KULUBU" and "Ted Ankara Kolejliler" in ham)
        ):
            actions.append({
                "sporcu_id": sid, "eski_ad": ad, "islem": "TAKIM_ISARETLE",
                "yeni_ad": "", "hedef_id": "", "detay": ham[:80],
            })
            continue

        # 3. Enka kulup kaymasi (144228)
        if ad == "Enka":
            m_enk = re.match(r"^\d+\.\s+(.+?)(\d{2})\s+Enka\s+", ham)
            if m_enk:
                raw_nm = m_enk.group(1).strip()
                dy = 2000 + int(m_enk.group(2))
                cands = [
                    x for x in sp_by_name.get(norm_tr(raw_nm), [])
                    if x["id"] != sid and x["dogum_yili"] == dy
                ]
                actions.append({
                    "sporcu_id": sid, "eski_ad": ad,
                    "islem": "KULUP_KAYMASI_BIRLESTIR" if len(cands) == 1 else "AD_DUZELT",
                    "yeni_ad": raw_nm,
                    "hedef_id": cands[0]["id"] if len(cands) == 1 else "",
                    "detay": ham[:80],
                })
                continue

        # 4. Tek kelimeli ad -> ham_satir'dan soyad kurtarma ('1  Ceyda  İktu  00:46,60')
        if len(toks) == 1:
            m_single = re.match(
                r"^\d+\s+([A-ZÇĞİÖŞÜa-zçğıöşü]+)\s+([A-ZÇĞİÖŞÜa-zçğıöşü]+)\s+\d{2}:\d{2}[,.]\d{2}",
                ham,
            )
            if m_single:
                w1, w2 = m_single.group(1), m_single.group(2)
                if norm_tr(w1) == norm_tr(ad):
                    full_nm = title_first_upper_last(w1, w2)
                    cands = [
                        x for x in sp_by_name.get(norm_tr(full_nm), [])
                        if x["id"] != sid
                        and (x["birincil_kulup_id"] == r["birincil_kulup_id"] or not x["dogum_yili"])
                        and not (sp_races.get(sid, set()) & sp_races.get(x["id"], set()))
                    ]
                    if len(cands) == 1:
                        actions.append({
                            "sporcu_id": sid, "eski_ad": ad, "islem": "SOYAD_KURTAR_BIRLESTIR",
                            "yeni_ad": cands[0]["sporcu_adi"], "hedef_id": cands[0]["id"],
                            "detay": ham[:80],
                        })
                    else:
                        actions.append({
                            "sporcu_id": sid, "eski_ad": ad, "islem": "SOYAD_KURTAR_AD",
                            "yeni_ad": full_nm, "hedef_id": "",
                            "detay": ham[:80],
                        })
                    continue

        # 5. (TK) / (fd) temizligi (151003, 151665, 151739, 161372)
        if "(TK)" in ad.upper() or "(FD)" in ad.upper():
            cleaned = re.sub(r"\((?:TK|FD)\)", "", ad, flags=re.I)
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
            cleaned = re.sub(r"(\D)\d{2}$", r"\1", cleaned).strip()
            ctoks = cleaned.split()
            if len(ctoks) >= 2:
                new_nm = title_first_upper_last(" ".join(ctoks[:-1]), ctoks[-1])
                cands = [
                    x for x in sp_by_name.get(norm_tr(new_nm), [])
                    if x["id"] != sid and x["dogum_yili"] == r["dogum_yili"]
                    and not (sp_races.get(sid, set()) & sp_races.get(x["id"], set()))
                ]
                if len(cands) == 1:
                    actions.append({
                        "sporcu_id": sid, "eski_ad": ad, "islem": "EK_TEMIZLE_BIRLESTIR",
                        "yeni_ad": cands[0]["sporcu_adi"], "hedef_id": cands[0]["id"],
                        "detay": ham[:80],
                    })
                else:
                    actions.append({
                        "sporcu_id": sid, "eski_ad": ad, "islem": "EK_TEMIZLE_AD",
                        "yeni_ad": new_nm, "hedef_id": "",
                        "detay": ham[:80],
                    })
                continue

        # 6. Bilinen adina okul/kulup yapismis tekil kayitlar (148452, 149509, 150474, 150997)
        explicit_fixes = {
            148452: "Zeynep Duru SÜRME",
            149509: "Arya Ada DİNÇ",
            150474: "Ali Fuat SELVİ",
            150997: "Egemen KULU",
            149150: "Yağmur GÜNGÖR",
        }
        if sid in explicit_fixes:
            actions.append({
                "sporcu_id": sid, "eski_ad": ad, "islem": "AD_DUZELT",
                "yeni_ad": explicit_fixes[sid], "hedef_id": "", "detay": ham[:80],
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_10_tek_yarisli_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f, fieldnames=["sporcu_id", "eski_ad", "islem", "yeni_ad", "hedef_id", "detay"]
        )
        w.writeheader()
        w.writerows(actions)

    counts = defaultdict(int)
    for a in actions:
        counts[a["islem"]] += 1
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} {dict(counts)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                sid = a["sporcu_id"]
                isl = a["islem"]
                if isl == "COP_SIL":
                    cur.execute("DELETE FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcular WHERE id = ?", (sid,))
                elif isl == "TAKIM_ISARETLE":
                    cur.execute("UPDATE sporcular SET cinsiyet = 'Takım' WHERE id = ?", (sid,))
                elif isl in ("KULUP_KAYMASI_BIRLESTIR", "SOYAD_KURTAR_BIRLESTIR", "EK_TEMIZLE_BIRLESTIR"):
                    merge_athlete(cur, sid, int(a["hedef_id"]))
                elif isl in ("AD_DUZELT", "SOYAD_KURTAR_AD", "EK_TEMIZLE_AD"):
                    cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["yeni_ad"], sid))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
