# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.4: Yarış Bazlı İl Sınıflandırması ve Kulüp İl Analizi (Salt-Okunur)

Mantık:
1. Tüm yarışları (events) inceler:
   - Adında 'Türkiye', 'Şampiyona', 'Grup', 'Bölge', 'TYF', 'Analig', 'Yarı Final',
     'Final', 'Uluslararası', 'Açık Yaş', 'Milli Takım' geçen VEYA
     içinde 2+ farklı bilinen ile ait kulübün yarıştığı müsabakaları
     'GENEL_BOLGE_TYF' olarak işaretler (kulüp ili belirlemede KAPSAM DIŞI).
   - Yalnızca tek bir ilin kulüplerinin katıldığı ve 'sehir' alanı geçerli olan
     yerel yarışları 'YEREL_IL_YARISI' olarak işaretler.
2. Mevcut kulupler.il değerlerini (NULL, 'Tyf', standart dışı değerler) ve
   kulup_adi / adres / YEREL_IL_YARISI üzerinden elde edilen il sinyallerini raporlar.
"""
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
    "kupa", "baraj gecme", "federasyon", "vize", "master", "boğaz", "bogaz",
)

CITY_FOLD_TO_CANON = {tr_fold(c): c for c in VALID_81 if c != "Kıbrıs (KKTC)"}
CITY_FOLD_TO_CANON["kktc"] = "Kıbrıs (KKTC)"
CITY_FOLD_TO_CANON["kibris"] = "Kıbrıs (KKTC)"
CITY_FOLD_TO_CANON["afyon"] = "Afyonkarahisar"
CITY_FOLD_TO_CANON["icel"] = "Mersin"
CITY_FOLD_TO_CANON["izmit"] = "Kocaeli"


def extract_city_from_text(text: str) -> str:
    if not text:
        return ""
    tf = tr_fold(text)
    # Başta veya kelime sınırı ile bilinen il adı (uzun olanlar önce)
    for k in sorted(CITY_FOLD_TO_CANON, key=len, reverse=True):
        if len(k) < 3:
            continue
        if re.search(rf"\b{re.escape(k)}\b", tf):
            return CITY_FOLD_TO_CANON[k]
    return ""


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # 1. Mevcut il dağılımı
    clubs = conn.execute(
        "SELECT id, kulup_adi, il, adres, okul_mu, toplam_yaris_sayisi FROM kulupler ORDER BY id"
    ).fetchall()
    il_counts = Counter((c["il"] or "NULL") for c in clubs)
    non_81 = {k: v for k, v in il_counts.items() if k != "NULL" and k not in VALID_81}
    print(f"Toplam kulup: {len(clubs)}, NULL il: {il_counts['NULL']}, 81+KKTC disi il degerleri: {non_81}")

    # Kulübün adından kesin il çıkarılabilenler (referans için)
    club_name_city = {}
    for c in clubs:
        ec = extract_city_from_text(c["kulup_adi"])
        if ec:
            club_name_city[c["id"]] = ec

    # 2. Event bazlı katılım illeri (kulüp adı veya adresinden kesin ili bilinen kulüpler üzerinden)
    event_club_cities = defaultdict(Counter)
    for r in conn.execute("SELECT DISTINCT event_id, kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL").fetchall():
        cid = r["kulup_id"]
        if cid in club_name_city:
            event_club_cities[r["event_id"]][club_name_city[cid]] += 1

    events = conn.execute("SELECT id, musabaka_adi, sehir FROM events ORDER BY id").fetchall()
    local_event_city = {}
    ev_stats = Counter()

    for ev in events:
        eid = ev["id"]
        mname = ev["musabaka_adi"] or ""
        mf = tr_fold(mname)
        ev_sehir = normalize_il_adi(ev["sehir"]) if ev["sehir"] else ""
        if ev_sehir not in VALID_81:
            ev_sehir = extract_city_from_text(mname)

        c_dist = event_club_cities[eid]
        # En az 2 farklı ilin kulübü (her biri >=1 kulüp) varsa genel/bölge yarışıdır
        distinct_cities = [city for city, cnt in c_dist.items() if cnt >= 1]
        is_general_kw = any(kw in mf for kw in GENERAL_MEET_KW)
        has_multi_city = len(distinct_cities) >= 2

        if is_general_kw or has_multi_city:
            ev_stats["GENEL_BOLGE_TYF"] += 1
        elif ev_sehir in VALID_81:
            ev_stats["YEREL_IL_YARISI"] += 1
            local_event_city[eid] = ev_sehir
        else:
            ev_stats["SEHIR_BELIRSIZ"] += 1

    print(f"Event siniflandirmasi ({len(events)}): {dict(ev_stats)}")

    # 3. Kulüplerin YEREL_IL_YARISI dağılımını topla
    club_local_cities = defaultdict(Counter)
    for r in conn.execute("SELECT kulup_id, event_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL").fetchall():
        eid = r["event_id"]
        if eid in local_event_city:
            club_local_cities[r["kulup_id"]][local_event_city[eid]] += 1

    # 4. Özet analiz
    summary = Counter()
    sample_rows = []
    for c in clubs:
        cid = c["id"]
        name = c["kulup_adi"]
        if "*" in name or "ferdi" in tr_fold(name):
            continue
        cur_il = c["il"] or ""
        name_il = club_name_city.get(cid, "")
        addr_il = extract_city_from_text(c["adres"] or "")
        local_dist = club_local_cities[cid]
        local_il = local_dist.most_common(1)[0][0] if len(local_dist) == 1 else ""

        if cur_il in ("", "Tyf") or cur_il not in VALID_81:
            if name_il:
                summary["EKSIK_IL_ISIMDEN_BULUNAN"] += 1
            elif addr_il:
                summary["EKSIK_IL_ADRESTEN_BULUNAN"] += 1
            elif local_il:
                summary["EKSIK_IL_YEREL_YARISTAN_BULUNAN"] += 1
            elif len(local_dist) > 1:
                summary["EKSIK_IL_COKLU_YEREL_YARIS"] += 1
            else:
                summary["EKSIK_IL_BULUNAMADI"] += 1
        else:
            # Mevcut il ile isim/yerel yarış çelişiyor mu?
            if name_il and name_il != cur_il:
                summary["MEVCUT_IL_ISIMLE_CELISEN"] += 1
                sample_rows.append({
                    "tur": "ISIMLE_CELISEN",
                    "id": cid,
                    "kulup_adi": name,
                    "mevcut_il": cur_il,
                    "isim_ili": name_il,
                    "adres_ili": addr_il,
                    "yerel_yaris_ili": dict(local_dist),
                })
            elif local_il and local_il != cur_il and not name_il and not addr_il:
                summary["MEVCUT_IL_YEREL_YARISLA_CELISEN"] += 1

    print("Il analiz ozeti:", dict(summary))
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_4_il_celiski_ornekleri.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["tur", "id", "kulup_adi", "mevcut_il", "isim_ili", "adres_ili", "yerel_yaris_ili"],
        )
        writer.writeheader()
        writer.writerows(sample_rows)
    print(f"Celiski ornekleri raporu: {csv_path} ({len(sample_rows)} satir)")


if __name__ == "__main__":
    main()
