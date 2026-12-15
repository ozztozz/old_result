# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.4.b (Final Denetim Analizi): `il` Bilgisi ve Çok-İlli Yarış Şüphelileri

Kontroller:
1. Güncel `il` dağılımı (NULL, 81 il, KKTC, Skopje vb.)
2. İsim/adres ile `il` çelişkisi veya `il=NULL` olup isimden il/ilçe çıkarılabilenler
3. Birden fazla ile ait kulüplerin bulunduğu yarışlarda (çok-illi yarış) yer alıp,
   yalnızca bu yarışların yapıldığı şehirle (events.sehir == kulupler.il) etiketlenmiş
   ve yerel başka il yarışı olmayan şüpheli kulüpler.

Salt-okunur analiz betiğidir.
"""
import csv
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold, normalize_il_adi

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

DISTRICT_TO_IL = {
    "alanya": "Antalya", "manavgat": "Antalya", "kemer": "Antalya", "kumluca": "Antalya", "muratpasa": "Antalya",
    "bodrum": "Muğla", "marmaris": "Muğla", "fethiye": "Muğla", "ortaca": "Muğla", "datca": "Muğla",
    "corlu": "Tekirdağ", "cerkezkoy": "Tekirdağ", "suleymanpasa": "Tekirdağ",
    "iskenderun": "Hatay", "antakya": "Hatay",
    "gebze": "Kocaeli", "izmit": "Kocaeli", "karamursel": "Kocaeli", "golcuk": "Kocaeli", "darica": "Kocaeli", "cayirova": "Kocaeli",
    "bandirma": "Balıkesir", "karesi": "Balıkesir", "edremit": "Balıkesir", "ayvalik": "Balıkesir",
    "bafra": "Samsun", "atakum": "Samsun", "tekkekoy": "Samsun", "ilkadim": "Samsun",
    "karsiyaka": "İzmir", "bornova": "İzmir", "gaziemir": "İzmir", "buca": "İzmir", "konak": "İzmir", "cigli": "İzmir", "narlidere": "İzmir", "menemen": "İzmir",
    "cankaya": "Ankara", "yenimahalle": "Ankara", "kecioren": "Ankara", "etimesgut": "Ankara", "mamak": "Ankara", "golbasi": "Ankara", "eryaman": "Ankara", "ostim": "Ankara",
    "kadikoy": "İstanbul", "besiktas": "İstanbul", "uskudar": "İstanbul", "bakirkoy": "İstanbul", "atasehir": "İstanbul",
    "maltepe": "İstanbul", "kartal": "İstanbul", "pendik": "İstanbul", "beylikduzu": "İstanbul", "basaksehir": "İstanbul",
    "sariyer": "İstanbul", "sisli": "İstanbul", "umraniye": "İstanbul", "cekmekoy": "İstanbul", "bahcelievler": "İstanbul",
    "osmangazi": "Bursa", "nilufer": "Bursa", "yildirim": "Bursa", "inegol": "Bursa", "mudanya": "Bursa",
    "sehitkamil": "Gaziantep", "sahinbey": "Gaziantep",
    "odunpazari": "Eskişehir", "tepebasi": "Eskişehir",
    "pamukkale": "Denizli", "merkezefendi": "Denizli",
    "melikgazi": "Kayseri", "kocasinan": "Kayseri",
    "adapazari": "Sakarya", "hendek": "Sakarya",
    "bulancak": "Giresun", "ardesen": "Rize", "bor": "Niğde", "salihli": "Manisa", "yunusemre": "Manisa", "soke": "Aydın", "ciftlikkoy": "Yalova",
}


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    null_cnt = conn.execute("SELECT COUNT(*) FROM kulupler WHERE il IS NULL OR il = ''").fetchone()[0]
    distinct_il = conn.execute(
        "SELECT il, COUNT(*) AS c FROM kulupler GROUP BY il ORDER BY c DESC"
    ).fetchall()
    print(f"Toplam kulup: 8123 | NULL/bos il: {null_cnt} | Tekil il degeri: {len(distinct_il)}")
    non_std = [f"{r['il']!r}:{r['c']}" for r in distinct_il if r["il"] and r["il"] in ("Skopje", "Kıbrıs (KKTC)", "Tyf")]
    if non_std:
        print("Ozel il degerleri:", ", ".join(non_std))

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, okul_mu, il, adres, toplam_yaris_sayisi FROM kulupler"
        ).fetchall()
    }

    # Çok-illi yarışları tespit et (en az 2 farklı dolu kulüp ili katılan yarışlar)
    event_ils = defaultdict(set)
    club_events = defaultdict(set)
    for r in conn.execute("""
        SELECT DISTINCT ys.event_id, ys.kulup_id, k.il, e.sehir, e.musabaka_adi
        FROM yaris_sonuclari ys
        JOIN kulupler k ON k.id = ys.kulup_id
        JOIN events e ON e.id = ys.event_id
        WHERE ys.kulup_id IS NOT NULL AND k.id != 2486
    """).fetchall():
        club_events[r["kulup_id"]].add((r["event_id"], r["sehir"] or "", r["musabaka_adi"] or ""))
        if r["il"]:
            event_ils[r["event_id"]].add(r["il"])

    multi_il_events = {eid for eid, ils in event_ils.items() if len(ils) >= 2}
    print(f"Cok-illi yaris sayisi (>=2 il): {len(multi_il_events)} / {len(event_ils)}")

    rows_out = []
    for cid, c in clubs.items():
        if cid == 2486 or "İl Karması" in c["kulup_adi"]:
            continue
        cur_il = (c["il"] or "").strip()
        nf = tr_fold(c["kulup_adi"])
        tokens = re.findall(r"[a-z]+", nf)

        # 1) İsimden il/ilçe ipucu kontrolü
        hint_il = None
        for t in tokens:
            if t in DISTRICT_TO_IL:
                hint_il = DISTRICT_TO_IL[t]
                break
        if not hint_il:
            # İl adını doğrudan tokenlardan kontrol et
            for cand_raw in tokens:
                norm_c = normalize_il_adi(cand_raw)
                if norm_c and norm_c in (
                    "Adana", "Adıyaman", "Afyonkarahisar", "Ağrı", "Aksaray", "Amasya", "Ankara", "Antalya",
                    "Ardahan", "Artvin", "Aydın", "Balıkesir", "Bartın", "Batman", "Bayburt", "Bilecik",
                    "Bingöl", "Bitlis", "Bolu", "Burdur", "Bursa", "Çanakkale", "Çankırı", "Çorum",
                    "Denizli", "Diyarbakır", "Düzce", "Edirne", "Elazığ", "Erzincan", "Erzurum", "Eskişehir",
                    "Gaziantep", "Giresun", "Gümüşhane", "Hakkari", "Hatay", "Iğdır", "Isparta", "İstanbul",
                    "İzmir", "Kahramanmaraş", "Karabük", "Karaman", "Kars", "Kastamonu", "Kayseri", "Kırıkkale",
                    "Kırklareli", "Kırşehir", "Kilis", "Kocaeli", "Konya", "Kütahya", "Malatya", "Manisa",
                    "Mardin", "Mersin", "Muğla", "Muş", "Nevşehir", "Niğde", "Ordu", "Osmaniye", "Rize",
                    "Sakarya", "Samsun", "Siirt", "Sinop", "Sivas", "Şanlıurfa", "Şırnak", "Tekirdağ",
                    "Tokat", "Trabzon", "Tunceli", "Uşak", "Van", "Yalova", "Yozgat", "Zonguldak",
                ):
                    hint_il = norm_c
                    break

        if hint_il and hint_il != cur_il:
            # '19 Mayıs', 'Gazi', 'Fatih', 'Atatürk', 'Cumhuriyet' vb. değil; il/ilçe çelişkisi!
            rows_out.append({
                "kategori": "A_ISIM_IL_CELISKISI" if cur_il else "A_BOS_IL_ISIMDEN",
                "id": cid,
                "kulup_adi": c["kulup_adi"],
                "okul_mu": c["okul_mu"],
                "mevcut_il": cur_il,
                "onerilen_il": hint_il,
                "yaris_sayisi": c["toplam_yaris_sayisi"],
                "adres": (c["adres"] or "")[:80],
                "aciklama": f"İsimden '{hint_il}' tespit edildi",
            })
            continue

        # 2) Çok-illi yarış şüphelisi: mevcut_il dolu, yalnızca çok-illi yarışlarda yüzmüş,
        #    ve katıldığı tüm çok-illi yarışların sehir'i mevcut_il ile aynı (yerel il yarışı yok)
        evs = club_events.get(cid, set())
        if cur_il and evs:
            all_multi = all(eid in multi_il_events for eid, _, _ in evs)
            local_evs = [1 for eid, _, _ in evs if eid not in multi_il_events]
            if all_multi and not local_evs:
                sehirler = {normalize_il_adi(s) or s for _, s, _ in evs if s}
                if sehirler == {cur_il}:
                    rows_out.append({
                        "kategori": "B_YALNIZCA_COK_ILLI_SEHIR",
                        "id": cid,
                        "kulup_adi": c["kulup_adi"],
                        "okul_mu": c["okul_mu"],
                        "mevcut_il": cur_il,
                        "onerilen_il": "",
                        "yaris_sayisi": c["toplam_yaris_sayisi"],
                        "adres": (c["adres"] or "")[:80],
                        "aciklama": " | ".join(m for _, _, m in sorted(evs)[:2]),
                    })

    rows_out.sort(key=lambda x: (x["kategori"], -x["yaris_sayisi"], x["id"]))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_4_b_il_final_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "kategori", "id", "kulup_adi", "okul_mu", "mevcut_il",
                "onerilen_il", "yaris_sayisi", "adres", "aciklama",
            ],
        )
        writer.writeheader()
        writer.writerows(rows_out)

    cnts = Counter(r["kategori"] for r in rows_out)
    print(f"Toplam bulgu: {len(rows_out)}")
    for k, v in sorted(cnts.items()):
        print(f"  {k}: {v}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
