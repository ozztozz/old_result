# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.4: il (İl Bilgisi) Standardizasyonu ve Eksik/Hatalı İl Güncellemesi

Kurallar:
1. Yarış sınıflandırması: Genel/bölge/TYF/çok-illi yarışlar (GENEL_BOLGE_TYF) kapsam dışı
   bırakılır; yalnızca tek ilin katıldığı yerel müsabakalar (YEREL_IL_YARISI) kullanılır.
2. İsimden il çıkarımı yalnızca baştaki (<İl> ..., Özel <İl> ..., Ted <İl> ...) veya
   ayraçlı sondaki (... - <İl>, ..., <İl>) il adlarıyla sınırlandırılır.
3. Eksik (NULL) veya geçersiz ('Tyf') il değerleri: İsim -> Adres -> Tekil Yerel Yarış
   sırasıyla doldurulur; bulunamayan 'Tyf' değerleri NULL yapılır ('Skopje' korunur).
4. Mevcut il çelişkileri: İsimden kesin il ile çelişenler (adres mevcut ili doğrulamıyorsa)
   veya isim/adres boşken >=2 yerel yarışla tek bir başka ilde yarışanlar düzeltilir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import normalize_il_adi, tr_fold

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

VALID_81 = {
    "Adana", "Adıyaman", "Afyonkarahisar", "Ağrı", "Aksaray", "Amasya", "Ankara",
    "Antalya", "Ardahan", "Artvin", "Aydın", "Balıkesir", "Bartın", "Batman",
    "Bayburt", "Bilecik", "Bingöl", "Bitlis", "Bolu", "Burdur", "Bursa",
    "Çanakkale", "Çankırı", "Çorum", "Denizli", "Diyarbakır", "Düzce", "Edirne",
    "Elazığ", "Erzincan", "Erzurum", "Eskişehir", "Gaziantep", "Giresun",
    "Gümüşhane", "Hakkari", "Hatay", "Iğdır", "Isparta", "İstanbul", "İzmir",
    "Kahramanmaraş", "Karabük", "Karaman", "Kars", "Kastamonu", "Kayseri",
    "Kırıkkale", "Kırklareli", "Kırşehir", "Kilis", "Kocaeli", "Konya",
    "Kütahya", "Malatya", "Manisa", "Mardin", "Mersin", "Muğla", "Muş",
    "Nevşehir", "Niğde", "Ordu", "Osmaniye", "Rize", "Sakarya", "Samsun",
    "Siirt", "Sinop", "Sivas", "Şanlıurfa", "Şırnak", "Tekirdağ", "Tokat",
    "Trabzon", "Tunceli", "Uşak", "Van", "Yalova", "Yozgat", "Zonguldak",
    "Kıbrıs (KKTC)",
}

GENERAL_MEET_KW = (
    "turkiye", "sampiyona", "grup", "bolge", "tyf", "analig", "yari final",
    "finalleri", "uluslararasi", "acik yas", "milli takim", "arena", "turkcell",
    "kupa", "baraj gecme", "federasyon", "vize", "master", "bogaz",
)

CITY_FOLD_TO_CANON = {tr_fold(c): c for c in VALID_81 if c != "Kıbrıs (KKTC)"}
CITY_FOLD_TO_CANON["kktc"] = "Kıbrıs (KKTC)"
CITY_FOLD_TO_CANON["kibris"] = "Kıbrıs (KKTC)"
CITY_FOLD_TO_CANON["afyon"] = "Afyonkarahisar"
CITY_FOLD_TO_CANON["icel"] = "Mersin"
CITY_FOLD_TO_CANON["izmit"] = "Kocaeli"


def extract_leading_or_sep_city(name: str) -> str:
    if not name:
        return ""
    s = name.strip()
    # Başta: "<İl> ...", "Özel <İl> ...", "Ted <İl> ...", "İstek <İl> ..."
    tf = tr_fold(s)
    tf_no_prefix = re.sub(r"^(?:ozel|ted|istek|tvo|fmv)\s+", "", tf).strip()
    first_tok = re.split(r"[\s,\-/]+", tf_no_prefix)[0] if tf_no_prefix else ""
    if first_tok in CITY_FOLD_TO_CANON:
        return CITY_FOLD_TO_CANON[first_tok]
    # '<İl>spor' (ör. Edirnespor, Trabzonspor)
    if first_tok.endswith("spor") and first_tok[:-4] in CITY_FOLD_TO_CANON:
        return CITY_FOLD_TO_CANON[first_tok[:-4]]
    # Sonda ayraçlı: "... - İstanbul", "..., Adana", ".../İzmir"
    m = re.search(r"[-/,]\s*([a-z0-9()]+)\s*$", tf)
    if m and m.group(1) in CITY_FOLD_TO_CANON:
        return CITY_FOLD_TO_CANON[m.group(1)]
    return ""


def extract_city_from_text(text: str) -> str:
    if not text:
        return ""
    tf = tr_fold(text)
    for k in sorted(CITY_FOLD_TO_CANON, key=len, reverse=True):
        if len(k) < 3:
            continue
        if re.search(rf"\b{re.escape(k)}\b", tf):
            return CITY_FOLD_TO_CANON[k]
    return ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = conn.execute(
        "SELECT id, kulup_adi, il, adres, okul_mu, toplam_yaris_sayisi FROM kulupler ORDER BY id"
    ).fetchall()

    club_name_city = {}
    for c in clubs:
        ec = extract_leading_or_sep_city(c["kulup_adi"])
        if ec:
            club_name_city[c["id"]] = ec

    # Event sınıflandırması
    event_club_cities = defaultdict(Counter)
    for r in conn.execute("SELECT DISTINCT event_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL").fetchall():
        cid = r["kulup_id"]
        if cid in club_name_city:
            event_club_cities[r["event_id"]][club_name_city[cid]] += 1

    events = conn.execute("SELECT id, musabaka_adi, sehir FROM events ORDER BY id").fetchall()
    local_event_city = {}
    for ev in events:
        eid = ev["id"]
        mname = ev["musabaka_adi"] or ""
        mf = tr_fold(mname)
        ev_sehir = normalize_il_adi(ev["sehir"]) if ev["sehir"] else ""
        if ev_sehir not in VALID_81:
            ev_sehir = extract_city_from_text(mname)

        distinct_cities = [city for city, cnt in event_club_cities[eid].items() if cnt >= 1]
        if any(kw in mf for kw in GENERAL_MEET_KW) or len(distinct_cities) >= 2:
            continue
        if ev_sehir in VALID_81:
            local_event_city[eid] = ev_sehir

    club_local_cities = defaultdict(Counter)
    for r in conn.execute("SELECT kulup_id, event_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL").fetchall():
        eid = r["event_id"]
        if eid in local_event_city:
            club_local_cities[r["kulup_id"]][local_event_city[eid]] += 1

    report_rows = []
    for c in clubs:
        cid = c["id"]
        name = c["kulup_adi"]
        nf = tr_fold(name)
        if "*" in name or "ferdi" in nf or any(w in nf for w in ("tohm", "thom", "karmasi", "olmp")):
            continue
        cur_il = c["il"] or ""
        if cur_il == "Skopje" or cid == 3787:
            continue

        name_il = club_name_city.get(cid, "")
        addr_il = extract_city_from_text(c["adres"] or "")
        local_dist = club_local_cities[cid]
        local_il, local_cnt = local_dist.most_common(1)[0] if len(local_dist) == 1 else ("", 0)

        yeni_il = None
        kural = None

        if cur_il in ("", "Tyf") or cur_il not in VALID_81:
            if name_il:
                yeni_il = name_il
                kural = "1_EKSIK_ISIMDEN"
            elif addr_il:
                yeni_il = addr_il
                kural = "2_EKSIK_ADRESTEN"
            elif local_il:
                yeni_il = local_il
                kural = "3_EKSIK_YEREL_YARISTAN"
            elif cur_il == "Tyf":
                yeni_il = ""
                kural = "4_TYF_TEMIZLE"
        else:
            if name_il and name_il != cur_il and addr_il != cur_il:
                yeni_il = name_il
                kural = "5_CELISKI_ISIM_ONCELIKLI"
            elif not name_il and not addr_il and local_il and local_il != cur_il and local_cnt >= 5:
                yeni_il = local_il
                kural = "6_CELISKI_YEREL_YARIS"

        if yeni_il is not None:
            report_rows.append({
                "id": cid,
                "kulup_adi": name,
                "eski_il": cur_il,
                "yeni_il": yeni_il,
                "kural": kural,
                "isim_ili": name_il,
                "adres_ili": addr_il,
                "yerel_yaris_dagilimi": str(dict(local_dist)) if local_dist else "",
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_4_il_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "kulup_adi", "eski_il", "yeni_il", "kural",
                "isim_ili", "adres_ili", "yerel_yaris_dagilimi",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    counts = Counter(rr["kural"] for rr in report_rows)
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam guncellenecek kayit: {len(report_rows)}")
    print("Kural dagilimi:", dict(counts))
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for rr in report_rows:
                val = rr["yeni_il"] if rr["yeni_il"] else None
                cur.execute("UPDATE kulupler SET il = ? WHERE id = ?", (val, rr["id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
