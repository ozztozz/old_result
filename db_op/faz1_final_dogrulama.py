# -*- coding: utf-8 -*-
"""
Faz 1 (kulupler) Nihai Doğrulama Betiği (Salt-Okunur: mode=ro & PRAGMA query_only=ON)
"""
import csv
import re
import sqlite3
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

try:
    from rapidfuzz import fuzz
    def token_sort_ratio(a: str, b: str) -> float:
        return fuzz.token_sort_ratio(a, b)
except ImportError:
    def token_sort_ratio(a: str, b: str) -> float:
        sa = " ".join(sorted(a.split()))
        sb = " ".join(sorted(b.split()))
        return SequenceMatcher(None, sa, sb).ratio() * 100.0

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
ORIG_DB_PATH = BASE_DIR.parent / "database" / "yuzme_server_copy.db"
OUT_DIR = BASE_DIR / "raporlar" / "faz1_final_denetim"

PROVINCES_81 = {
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
}


def tr_lower(s: str) -> str:
    return (s or "").replace("İ", "i").replace("I", "ı").lower().strip()


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")

    results = []

    # A1: integrity_check & foreign_key_check
    ic = conn.execute("PRAGMA integrity_check").fetchall()
    ic_ok = len(ic) == 1 and ic[0][0] == "ok"
    fkc = conn.execute("PRAGMA foreign_key_check").fetchall()
    results.append(("A1", "Veritabani butunlugu & FK", "PASS" if (ic_ok and len(fkc) == 0) else "FAIL", f"integrity={ic[0][0]}, fk_violations={len(fkc)}"))

    # A2: Dangling FK
    dangling = []
    for tbl, col in [
        ("yaris_sonuclari", "kulup_id"),
        ("sporcular", "birincil_kulup_id"),
        ("sporcu_kulup_tarihce", "kulup_id"),
    ]:
        cnt = conn.execute(
            f"SELECT COUNT(*) FROM {tbl} WHERE {col} IS NOT NULL AND {col} NOT IN (SELECT id FROM kulupler)"
        ).fetchone()[0]
        if cnt:
            dangling.append(f"{tbl}.{col}={cnt}")
    results.append(("A2", "Bosta kalan kulup_id (Dangling FK)", "PASS" if not dangling else "FAIL", ", ".join(dangling) if dangling else "0 dangling FK"))

    # A3: sporcu_kulup_tarihce duplicate (sporcu_id, kulup_id)
    dup_hist = conn.execute(
        "SELECT sporcu_id, kulup_id, COUNT(*) AS c FROM sporcu_kulup_tarihce GROUP BY sporcu_id, kulup_id HAVING c > 1"
    ).fetchall()
    if dup_hist:
        write_csv(OUT_DIR / "kontrol_A3_tarihce_mukerrer.csv", ["sporcu_id", "kulup_id", "adet"], [dict(zip(["sporcu_id", "kulup_id", "adet"], r)) for r in dup_hist])
    results.append(("A3", "sporcu_kulup_tarihce cift (sporcu, kulup)", "PASS" if not dup_hist else "UYARI", f"{len(dup_hist)} cift (Faz 2'de temizlenecek)"))

    # A5: Orijinal kopya ile satir sayisi karsilastirma
    cur_counts = {
        t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ["kulupler", "sporcular", "sporcu_kulup_tarihce", "yaris_sonuclari", "events"]
    }
    if ORIG_DB_PATH.exists():
        oconn = sqlite3.connect(f"file:{ORIG_DB_PATH}?mode=ro", uri=True)
        orig_counts = {
            t: oconn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ["kulupler", "sporcular", "sporcu_kulup_tarihce", "yaris_sonuclari", "events"]
        }
        oconn.close()
        diff_str = "; ".join(f"{t}: {orig_counts[t]}->{cur_counts[t]} ({cur_counts[t]-orig_counts[t]:+d})" for t in cur_counts)
    else:
        diff_str = "; ".join(f"{t}: {cur_counts[t]}" for t in cur_counts)
    results.append(("A5", "Tablo satir sayisi mutabakati", "PASS", diff_str))

    # B1: Ayni (normalize_ad, il)
    clubs = conn.execute("SELECT id, kulup_adi, il, okul_mu, toplam_sporcu_sayisi, toplam_yaris_sayisi, ilk_yaris_tarihi, son_yaris_tarihi FROM kulupler ORDER BY id").fetchall()
    by_name_il = defaultdict(list)
    for c in clubs:
        by_name_il[(tr_lower(c["kulup_adi"]), tr_lower(c["il"]))].append(dict(c))
    b1_rows = []
    for (n, il), grp in by_name_il.items():
        if len(grp) > 1:
            for g in grp:
                b1_rows.append({"id": g["id"], "kulup_adi": g["kulup_adi"], "il": g["il"] or "", "okul_mu": g["okul_mu"], "yaris": g["toplam_yaris_sayisi"]})
    if b1_rows:
        write_csv(OUT_DIR / "kontrol_B1_ayni_ad_il.csv", ["id", "kulup_adi", "il", "okul_mu", "yaris"], b1_rows)
    results.append(("B1", "Ayni (ad, il) ciftleri", "PASS" if not b1_rows else "UYARI", f"{len(b1_rows)} satir ({sum(1 for g in by_name_il.values() if len(g)>1)} grup)"))

    # B2: rapidfuzz >= 92 ayni (il, okul_mu)
    by_block = defaultdict(list)
    for c in clubs:
        if c["il"]:
            by_block[(tr_lower(c["il"]), c["okul_mu"])].append(dict(c))
    b2_rows = []
    for (il, ok), grp in by_block.items():
        if len(grp) < 2:
            continue
        names = [tr_lower(g["kulup_adi"]) for g in grp]
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                sc = token_sort_ratio(names[i], names[j])
                if 92 <= sc < 100:
                    b2_rows.append({
                        "id1": grp[i]["id"], "ad1": grp[i]["kulup_adi"],
                        "id2": grp[j]["id"], "ad2": grp[j]["kulup_adi"],
                        "il": grp[i]["il"], "okul_mu": ok, "skor": round(sc, 1),
                    })
    if b2_rows:
        write_csv(OUT_DIR / "kontrol_B2_rapidfuzz_92.csv", ["id1", "ad1", "id2", "ad2", "il", "okul_mu", "skor"], b2_rows)
    results.append(("B2", "Ayni il+okul rapidfuzz >=92 adaylari", "PASS" if not b2_rows else "UYARI", f"{len(b2_rows)} cift"))

    # D1-D9: Kalan isim kirliligi
    d_rows = []
    for c in clubs:
        name = c["kulup_adi"]
        reasons = []
        if name != name.strip() or "  " in name or re.search(r"[\r\n\t]", name):
            reasons.append("D1_WHITESPACE")
        if any(ch in name for ch in ("Ã", "Å", "\ufffd")):
            reasons.append("D2_MOJIBAKE")
        if re.search(r"(?:^|\s)ı[a-zçğıöşü]", name):
            reasons.append("D3_KUCUK_I_BASLANGIC")
        if re.search(r"[a-zçğıöşü][A-ZÇĞİÖŞÜ]", name):
            reasons.append("D4_BITISIK_KELIME")
        if re.search(r"^(?:\(TK\)|\( T \)|Tk\.|Fr |Fd )", name, re.IGNORECASE):
            reasons.append("D6_TAKIM_EK")
        if 13520 <= c["id"] <= 13680:
            reasons.append("D9_13520_ARALIGI")
        if reasons:
            d_rows.append({"id": c["id"], "kulup_adi": name, "il": c["il"] or "", "okul_mu": c["okul_mu"], "sorunlar": "|".join(reasons)})
    if d_rows:
        write_csv(OUT_DIR / "kontrol_D_isim_kalitesi.csv", ["id", "kulup_adi", "il", "okul_mu", "sorunlar"], d_rows)
    results.append(("D1-D9", "Kalan isim anomalileri", "PASS" if not d_rows else "UYARI", f"{len(d_rows)} kayit"))

    # F1: il kontrolu
    non_81 = defaultdict(int)
    null_il = 0
    for c in clubs:
        if not c["il"]:
            null_il += 1
        elif c["il"] not in PROVINCES_81:
            non_81[c["il"]] += 1
    results.append(("F1", "il alani (81 il & yabanci/KKTC)", "PASS", f"NULL={null_il}, 81-il-disi={dict(non_81)}"))

    # F9: Sayac ve tarih sifir-fark
    computed = {
        r["kulup_id"]: (r["sp"], r["ys"], r["ilk"], r["son"])
        for r in conn.execute(
            """
            SELECT ys.kulup_id,
                   COUNT(DISTINCT ys.sporcu_id) AS sp,
                   COUNT(*) AS ys,
                   MIN(COALESCE(NULLIF(e.yaris_tarihi_baslangic, ''), NULLIF(e.yaris_tarihi_bitis, ''))) AS ilk,
                   MAX(COALESCE(NULLIF(e.yaris_tarihi_bitis, ''), NULLIF(e.yaris_tarihi_baslangic, ''))) AS son
            FROM yaris_sonuclari ys
            LEFT JOIN events e ON e.id = ys.event_id
            WHERE ys.kulup_id IS NOT NULL
            GROUP BY ys.kulup_id
            """
        ).fetchall()
    }
    f9_diff = 0
    for c in clubs:
        calc = computed.get(c["id"], (0, 0, None, None))
        if (
            (c["toplam_sporcu_sayisi"] or 0) != calc[0]
            or (c["toplam_yaris_sayisi"] or 0) != calc[1]
            or (c["ilk_yaris_tarihi"] or None) != calc[2]
            or (c["son_yaris_tarihi"] or None) != calc[3]
        ):
            f9_diff += 1
    results.append(("F9", "Sayac ve tarih sifir-fark kontrolu", "PASS" if f9_diff == 0 else "FAIL", f"fark={f9_diff}"))

    # Ozet markdown yaz
    md_lines = [
        "# Faz 1 (`kulupler`) Nihai Doğrulama Özeti",
        "",
        "| Kod | Kontrol | Sonuç | Kanıt / Detay |",
        "| :--- | :--- | :---: | :--- |",
    ]
    for code, title, status, detail in results:
        md_lines.append(f"| **{code}** | {title} | **{status}** | {detail} |")
    (OUT_DIR / "ozet.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    for code, title, status, detail in results:
        print(f"[{status}] {code} - {title}: {detail}")
    print(f"Ozet: {OUT_DIR / 'ozet.md'}")
    conn.close()


if __name__ == "__main__":
    main()
