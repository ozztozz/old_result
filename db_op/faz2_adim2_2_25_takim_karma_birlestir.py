# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.25: Takim ve Karma Etiketli Bireysel Sporcularin Kurtarilmasi

Kapsam:
1. TAKIM_BIREYSEL: `cinsiyet='Takım'` icinde kalmis gercek bireysel sporcular (~60 kayit):
   - Okul/kulup sizintilari temizlenir (`Berat Karan ERYILMAZ Emlak Konut...` -> `Berat Karan ERYILMAZ`,
     `Melike Sirnak YuzmeAkademisi SporKulub ALINAK` -> `Melike ALINAK`,
     `145579 AZƏRBAYCAN` -> `Mariam SHEİKHALİZADEHKHANGHAH`, dy=2004, KADIN),
   - `Anastasiia POGORİELOVA` -> dy=1988, KADIN,
   - `cinsiyet` DB isim korpusundan (%90+ baskinlikla ERKEK/KADIN, unisex ise NULL) guncellenir,
   - Kendi aralarinda veya mevcut sporcularda (norm_ad, kulup_id) / (norm_ad, dy, cinsiyet) eslesmesi varsa birlestirilir.
2. KARMA_BIREYSEL: `cinsiyet='Karma'` icinde kalmis 33 acik bireysel sporcu (`126196 Birant ARDIÇ` .. `138678`):
   - DB isim korpusundan cinsiyet atanir (unisex ise NULL), mevcut adas varsa birlestirilir.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

# Takim icindeki gercek bireysel sporcular: sid -> (temiz_ad, opsiyonel_dy, opsiyonel_cinsiyet)
TAKIM_BIREYSEL = {
    145579: ("Mariam SHEİKHALİZADEHKHANGHAH", 2004, "KADIN"),
    148453: ("Buğlem BORAN", None, "KADIN"),
    148783: ("Hazal SÜMBÜL", None, "KADIN"),
    148861: ("Zeynep Berra ÖZDEMİR", None, "KADIN"),
    148880: ("Sibel Neslihan ŞAHİN", None, "KADIN"),
    149126: ("Özge TÜRE", None, "KADIN"),
    149163: ("Nehir ÇAKIR", None, "KADIN"),
    149168: ("Çağan ALPTEKİN", None, "ERKEK"),
    149348: ("Arya Ada DİNÇ", None, "KADIN"),
    149560: ("Mete ÇİÇEK", None, "ERKEK"),
    149575: ("Yekta Türker KAPAR", None, "ERKEK"),
    150594: ("Asel ÖZ", None, "KADIN"),
    150961: ("Nilüfer ATAY", None, "KADIN"),
    150962: ("Gülnur SUNAR", None, "KADIN"),
    151332: ("Ada FERİK", None, "KADIN"),
    152304: ("Atlas Baha ÇELİK", None, "ERKEK"),
    152374: ("Ahsen Yağmur DOĞAN", None, "KADIN"),
    152860: ("Efruz GÜLTEKİN", None, None),
    152957: ("Ömer Musab BOZYİĞİT", None, "ERKEK"),
    153010: ("Efruz GÜLTEKİN", None, None),
    153028: ("Emre ALYENİ", None, "ERKEK"),
    153082: ("Ömer Musab BOZYİĞİT", None, "ERKEK"),
    153153: ("Uygar Ateş ÇETİN", None, "ERKEK"),
    153667: ("Ömer CEBECİ", None, "ERKEK"),
    153766: ("Ömer CEBECİ", None, "ERKEK"),
    154221: ("Bora BAŞ", None, "ERKEK"),
    154573: ("Berat Karan ERYILMAZ", None, "ERKEK"),
    154679: ("Muhammed ADAK", None, "ERKEK"),
    154879: ("Ahmet YALÇINYİĞİT", None, "ERKEK"),
    154880: ("Ahmet TUNCER", None, "ERKEK"),
    155070: ("Sare YAŞAR", None, "KADIN"),
    155125: ("Faruk Erdem AKYILDIZ", None, "ERKEK"),
    155210: ("Selim ÖZ", None, "ERKEK"),
    155269: ("Selim ÖZ", None, "ERKEK"),
    155271: ("Çağan ŞALVARCI", None, "ERKEK"),
    155286: ("Hasan Berat YILDIZ", None, "ERKEK"),
    155605: ("Yusuf Tuna ÖZDEMİR", None, "ERKEK"),
    155727: ("Ada Lina TOPRAK", None, "KADIN"),
    155750: ("Defne CANBAZ", None, "KADIN"),
    155763: ("Kumsal GEBESOY", None, "KADIN"),
    155774: ("Mehmet Bera PARLADI", None, "ERKEK"),
    155810: ("Asel YILMAZ", None, "KADIN"),
    155819: ("Meva GÜRPINAR", None, "KADIN"),
    155821: ("Enes Kaan ÇAĞIN", None, "ERKEK"),
    155823: ("Ömer Asaf MERTOĞLU", None, "ERKEK"),
    155825: ("Ilgaz DEMİR", None, None),
    155829: ("Tuna ÖZSOY", None, None),
    156079: ("Melike ALINAK", None, "KADIN"),
    156107: ("Ferhat ÇOBAN", None, "ERKEK"),
    156496: ("Yekta YILDIZ", None, "ERKEK"),
    156981: ("Ayşe KENT", None, "KADIN"),
    156982: ("Can ÖZMEL", None, "ERKEK"),
    156986: ("Ahmet Talha AŞIKKARİP", None, "ERKEK"),
    156989: ("Mete CAN", None, "ERKEK"),
    157008: ("Mete CAN", None, "ERKEK"),
    157011: ("Beril ÇAĞRI", None, "KADIN"),
    157023: ("Ege GÖÇGELDİ", None, "ERKEK"),
    157455: ("Ali Emre TESLİMOĞLU", None, "ERKEK"),
    157632: ("Beyza GİLÖZDEN", None, "KADIN"),
    157690: ("Derin GÜR", None, None),
    157699: ("Alisa TEKİN", None, "KADIN"),
    157732: ("Can Deniz DAŞÇI", None, "ERKEK"),
    157740: ("Zeynep Ela ADIGÜZEL", None, "KADIN"),
    158293: ("Anastasiia POGORİELOVA", 1988, "KADIN"),
}


def norm_tr(s: str) -> str:
    return (
        (s or "")
        .replace("İ", "I").replace("ı", "I")
        .replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G")
        .replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O")
        .replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    # DB isim korpusundan cinsiyet cikarimi
    fn_counts = defaultdict(Counter)
    for nm, cins in conn.execute("SELECT sporcu_adi, cinsiyet FROM sporcular WHERE cinsiyet IN ('ERKEK', 'KADIN')"):
        if nm and not nm.startswith("Maskeli"):
            toks = norm_tr(nm).split()
            if toks:
                fn_counts[toks[0]][cins] += 1

    def infer_cins(ad: str):
        toks = norm_tr(ad).split()
        if not toks:
            return None
        c = fn_counts[toks[0]]
        tot = c["ERKEK"] + c["KADIN"]
        if tot >= 5:
            if c["ERKEK"] / tot >= 0.90:
                return "ERKEK"
            if c["KADIN"] / tot >= 0.90:
                return "KADIN"
        return None

    sp_races = defaultdict(set)
    for sid, eid, mes, stil in conn.execute("SELECT sporcu_id, event_id, mesafe, stil FROM yaris_sonuclari"):
        if eid:
            sp_races[sid].add((eid, mes, stil))

    # Temiz havuz indeksleri
    clean_by_knc = defaultdict(list)
    clean_by_ndc = defaultdict(list)
    for r in conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular WHERE COALESCE(cinsiyet,'') NOT IN ('Takım','Karma')"
    ):
        d = dict(r)
        n = norm_tr(d["sporcu_adi"])
        if d["birincil_kulup_id"] and d["birincil_kulup_id"] != 2486:
            clean_by_knc[(d["birincil_kulup_id"], n, d["cinsiyet"])].append(d)
        if d["dogum_yili"] and d["cinsiyet"]:
            clean_by_ndc[(n, d["dogum_yili"], d["cinsiyet"])].append(d)

    actions = []
    counts = {"TAKIM_BIRLESTIR": 0, "TAKIM_KURTAR": 0, "KARMA_BIRLESTIR": 0, "KARMA_DUZELT": 0}
    merged_away = set()

    # 1. Takim icindeki bireysel sporcular
    seen_self = {}  # (norm_ad, kid) -> dst_id (kendi aralarinda birlestirme icin)
    for sid, (temiz_ad, new_dy, new_cins) in sorted(TAKIM_BIREYSEL.items()):
        r = conn.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular WHERE id=?", (sid,)).fetchone()
        if not r:
            continue
        dy = r["dogum_yili"] or new_dy
        cins = new_cins
        kid = r["birincil_kulup_id"]
        n = norm_tr(temiz_ad)

        dst_id = None
        dst_ad = None
        # Once mevcut temiz kayitlarda ara
        if dy and cins:
            cands = [c for c in clean_by_ndc.get((n, dy, cins), []) if not (sp_races[sid] & sp_races[c["id"]])]
            if len(cands) == 1:
                dst_id, dst_ad = cands[0]["id"], cands[0]["sporcu_adi"]
        if not dst_id and kid and kid != 2486:
            cands = [c for c in clean_by_knc.get((kid, n, cins), []) if not (sp_races[sid] & sp_races[c["id"]])]
            if len(cands) == 1 and (dy is None or cands[0]["dogum_yili"] is None or cands[0]["dogum_yili"] == dy):
                dst_id, dst_ad = cands[0]["id"], cands[0]["sporcu_adi"]
        if not dst_id and kid and (n, kid) in seen_self:
            cand_id = seen_self[(n, kid)]
            if not (sp_races[sid] & sp_races[cand_id]):
                dst_id, dst_ad = cand_id, temiz_ad

        if dst_id:
            counts["TAKIM_BIRLESTIR"] += 1
            merged_away.add(sid)
            if args.apply:
                merge_athlete(conn, sid, dst_id)
            actions.append({
                "sporcu_id": sid, "grup": "Takım", "islem": "TAKIM_BIRLESTIR",
                "eski_ad": r["sporcu_adi"], "yeni_ad": dst_ad, "cinsiyet": cins or "", "dy": dy or "", "hedef_id": dst_id,
            })
        else:
            counts["TAKIM_KURTAR"] += 1
            if kid:
                seen_self[(n, kid)] = sid
            if args.apply:
                conn.execute("UPDATE sporcular SET sporcu_adi=?, dogum_yili=?, cinsiyet=? WHERE id=?", (temiz_ad, dy, cins, sid))
            actions.append({
                "sporcu_id": sid, "grup": "Takım", "islem": "TAKIM_KURTAR",
                "eski_ad": r["sporcu_adi"], "yeni_ad": temiz_ad, "cinsiyet": cins or "", "dy": dy or "", "hedef_id": sid,
            })

    # 2. Karma icindeki acik bireysel sporcular
    karma_rows = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular WHERE cinsiyet='Karma' AND sporcu_adi NOT LIKE 'Maskeli%' ORDER BY id"
    ).fetchall()
    for r in karma_rows:
        sid = r["id"]
        ad = r["sporcu_adi"]
        dy = r["dogum_yili"]
        cins = infer_cins(ad)
        n = norm_tr(ad)
        dst = None
        if dy and cins:
            cands = [c for c in clean_by_ndc.get((n, dy, cins), []) if not (sp_races[sid] & sp_races[c["id"]])]
            if len(cands) == 1:
                dst = cands[0]
        if dst:
            counts["KARMA_BIRLESTIR"] += 1
            if args.apply:
                merge_athlete(conn, sid, dst["id"])
            actions.append({
                "sporcu_id": sid, "grup": "Karma", "islem": "KARMA_BIRLESTIR",
                "eski_ad": ad, "yeni_ad": dst["sporcu_adi"], "cinsiyet": cins or "", "dy": dy or "", "hedef_id": dst["id"],
            })
        else:
            counts["KARMA_DUZELT"] += 1
            if args.apply:
                conn.execute("UPDATE sporcular SET cinsiyet=? WHERE id=?", (cins, sid))
            actions.append({
                "sporcu_id": sid, "grup": "Karma", "islem": "KARMA_DUZELT",
                "eski_ad": ad, "yeni_ad": ad, "cinsiyet": cins or "", "dy": dy or "", "hedef_id": sid,
            })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_25_takim_karma_uygulanan.csv" if args.apply else "faz2_adim2_2_25_takim_karma_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f, fieldnames=["sporcu_id", "grup", "islem", "eski_ad", "yeni_ad", "cinsiyet", "dy", "hedef_id"]
        )
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print("Islem dagilimi:", counts)
    print(f"Toplam islem: {len(actions)} | Mevcut sporcular sayisi: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
