"""Faz 1 - Adım 1.2.2.e: Tamamı BÜYÜK harfli kulüplerin Türkçe Title Case'e çevrilmesi.

Kurallar:
- Kısaltma kodları (FB, GS, TDİ, TYK, ABC, ANKÜN, GSİM, DSİ, TED, FMV, İTÜ, ODTÜ, SK, S.K. vb.) BÜYÜK korunur.
- ASCII 'I' ile yazılmış Türkçe kelimeler (LISESI->Lisesi, KOLEJI->Koleji, FERDI->Ferdi, IZMIR->İzmir vb.)
  doğrulanmış sözlükle düzeltilir; gerçek 'I' ('ı') içerenler (SPORLARI->Sporları, IŞIK->Işık, ISPARTA->Isparta vb.) korunur.
- Sonraki özel adımların konusu olan kayıtlar bu adımda gizlenmemesi/bozulmaması için hariç tutulur ve ayrı CSV'de raporlanır:
  * 1.2.2.f: Tamamı bitişik yazılmış okullar (19030, 19048)
  * 1.2.6: Sahte / süre-soyad-doğum yılı yapışmış / sütun kesilmeli / eksik harfli / protokol unvanlı satırlar
  * 1.2.9: Yabancı kulüpler ve uluslararası müsabaka ülke/yaş takımları

Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez, CSV raporlarını üretir.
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
SAHTE_CSV = REPORT_DIR / "faz1_adim1_2_6_sahte_kulupler_dry_run.csv"

# Tamamen büyük harf kalması gereken kısaltma ve özel kulüp kodları (noktalı ve noktasız)
UPPER_ACRONYMS = {
    "ABC", "ANKÜN", "FB", "GS", "BJK", "TDİ", "TDİ.", "T.D.İ.", "TYK",
    "İYİK", "İ.Y.İ.K.", "EYİK", "AYSİ", "A.Y.S.İ", "AYİK", "ATDSK", "BSYK",
    "ASSK", "SASFİT", "HSSK", "İSSK", "İ.S.S.K.", "İBBSK", "THOM", "TOHM", "SEM",
    "SK", "SK.", "S.K.", "S.K", "GSK", "G.S.K.", "G.S.K", "BBSK", "BSK", "DSK",
    "YK", "Y.K.", "Yİ", "Yİ.", "Y.İ.", "Y.İ", "Y.İ.K.", "Y.İ.K", "Y.İ.S.K.", "O.S.K.",
    "İK", "İK.", "SS", "SS.",
    "GSİM", "G.S.İ.M.", "GSGM", "DSİ", "DSİ.", "İTÜ", "GVO", "İDV", "TED", "FMV",
    "ODTÜ", "OMÜ", "O.M.Ü", "OMÜSAS", "SAS", "KKTC", "K.K.T.C",
    "TSYD", "T.S.Y.D.", "TEDAŞ", "T.E.D.A.Ş.", "BUSKİ", "TOKİ", "TOBB",
    "MTSO", "MTAL", "MTL", "AİHL", "A.İ.H.L.", "İHL", "İHO", "İ.H.O.",
    "İO", "İ.O.", "İ.Ö.O.", "İ.Ö.O", "O.O.", "O.O", "Ö.O.", "A.L.", "A.L",
    "E.K.", "TD", "YİBO", "PEV", "YKM", "TCK", "TYF", "MHK", "SC", "PYA",
    "İBB", "İMKB", "İTO", "İELEV", "SEV", "OSB", "BTSO",
}

# ASCII 'I' harfinin aslında 'İ' olduğu doğrulanmış kelimeler (tam eşleşme -> hedef yazım)
ASCII_DOT_I_TOKEN_MAP = {
    "IST": "İst",
    "IST.": "İst.",
    "ISTANBUL": "İstanbul",
    "IZMIR": "İzmir",
    "ISKENDERUN": "İskenderun",
    "ICDAS": "İcdas",
    "IHT": "İht",
    "IHT.": "İht.",
    "IO": "İO",
    "I.S.S.K.": "İ.S.S.K.",
    "IBBSK": "İBBSK",
    "LISESI": "Lisesi",
    "KOLEJI": "Koleji",
    "FERDI": "Ferdi",
    "MERZIFON": "Merzifon",
    "SEHIT": "Sehit",
    "SEHIR": "Sehir",
    "VALI": "Vali",
    "UNI": "Uni",
    "UNI.": "Uni.",
    "BILGE": "Bilge",
    "RAHMI": "Rahmi",
    "MARMARIS": "Marmaris",
    "DENIZLI": "Denizli",
    "DEMIR": "Demir",
    "GIRESUN": "Giresun",
    "ANABILIM": "Anabilim",
    "EDIRNE": "Edirne",
    "YIGITLER": "Yigitler",
    "SURIYE": "Suriye",
    "TURKMENISTAN": "Turkmenistan",
}

# Adım 1.2.2.f (Bitişik kelimeler) kapsamında ele alınacak kayıtlar
BITISIK_1_2_2_F_IDS = {19030, 19048}

# Adım 1.2.6 (Sahte / parsing hatası / sabit sütun kesilmesi / eksik harf / protokol unvanı) kapsamında ele alınacak ek kayıtlar
EK_SAHTE_PARSING_1_2_6_IDS = {
    # 2005-temmuz sabit sütun kayması (sporcu soyadı yapışması veya kulüp başından harf kesilmesi)
    13237, 13241, 13243, 13247, 13249, 13250, 13252, 13261, 13263, 13264,
    13265, 13266, 13267, 13268, 13270, 13271, 13272, 13273, 13274, 13278,
    13279, 13280, 13296, 13332,
    # 2007-haziran 'İ' harfi boşluğa düşmüş bozuk PDF encoding satırları
    13735, 13736, 13738, 13744, 13746, 13747, 13750, 13751, 13753, 13755,
    13756, 13757, 13759, 13760, 13762, 13763, 13764, 13766,
    # 2009-aralik kelime içi boşluk kırılmaları (KUL Ü BÜ, YÜZ M E vb.)
    13938, 13941, 13944, 13945, 13947, 13952, 13978, 14064, 14079, 14091,
    # 2009-kasim 3 kelimeli sporcu soyadının kulüp başına yapışması
    14141, 14142, 14143, 14158, 14161, 14162, 14164, 14165, 14170, 14171,
    14172, 14175, 14176, 14177, 14179, 14181, 14183, 14184, 14187, 14191,
    14192, 14193, 14194, 14195, 14196, 14197, 14198, 14199, 14201, 14203,
    14204, 14205, 14206, 14208, 14209, 14210, 14211, 14213, 14214, 14215,
    14216, 14217, 14218, 14219, 14220, 14221, 14222, 14224, 14225, 14226,
    14227, 14229, 14230, 14234, 14237, 14241,
    # Doğum yılının (1995/1996/1997) kulüp başına yapışması
    14263, 14265, 14267, 14268, 14269, 14270, 14271, 14272, 14633,
    # Protokol / unvan satırları (ResultList_39.pdf)
    23494, 23495, 23496, 23497, 23498, 23499, 23500, 23501, 23502,
}

# Adım 1.2.9 (Yabancı kulüpler ve uluslararası müsabaka takımları — Türkçe casing zorlanmaz)
YABANCI_1_2_9_IDS = {
    332, 347, 3647, 3648, 4258, 4755, 5321, 6286, 12933, 13170,
    14635, 14637, 14638, 14679, 14683, 14835, 14859,
    # Skopje / Nemo Cup (15078..15116)
    15078, 15079, 15083, 15084, 15085, 15087, 15088, 15089, 15091, 15092,
    15093, 15094, 15095, 15096, 15097, 15099, 15100, 15101, 15104, 15106,
    15108, 15110, 15113, 15114, 15115, 15116,
    # Selanik Alexandreia yaş/cinsiyet ülke-kulüp takımları (15119..15158)
    15119, 15120, 15121, 15122, 15123, 15124, 15127, 15128, 15129, 15131,
    15132, 15133, 15134, 15135, 15136, 15137, 15138, 15139, 15140, 15141,
    15142, 15143, 15145, 15146, 15147, 15148, 15149, 15150, 15151, 15152,
    15153, 15154, 15155, 15158,
    # Diğer uluslararası kulüp/ülke kayıtları
    23419, 23611, 24039, 24170, 24191, 24588,
}


def tr_lower(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


def tr_upper_char(c: str) -> str:
    if c == "i":
        return "İ"
    if c == "ı":
        return "I"
    return c.upper()


def tr_capitalize_word(word: str) -> str:
    if not word:
        return word
    if word in ASCII_DOT_I_TOKEN_MAP:
        return ASCII_DOT_I_TOKEN_MAP[word]
    if word in UPPER_ACRONYMS:
        return word
    low = tr_lower(word)
    chars = list(low)
    for idx, ch in enumerate(chars):
        if ch.isalpha():
            chars[idx] = tr_upper_char(ch)
            break
    return "".join(chars)


# Bilinen birleşik noktalı kısaltma önekleri (ör. S.K.İSTANBUL -> S.K.İstanbul, I.S.S.K. -> İ.S.S.K.)
DOTTED_ACRONYM_PREFIXES = (
    ("I.S.S.K.", "İ.S.S.K."),
    ("İ.S.S.K.", "İ.S.S.K."),
    ("G.S.İ.M.", "G.S.İ.M."),
    ("T.E.D.A.Ş.", "T.E.D.A.Ş."),
    ("A.İ.H.L.", "A.İ.H.L."),
    ("Y.İ.S.K.", "Y.İ.S.K."),
    ("T.S.Y.D.", "T.S.Y.D."),
    ("İ.Y.İ.K.", "İ.Y.İ.K."),
    ("K.K.T.C", "K.K.T.C"),
    ("A.Y.S.İ", "A.Y.S.İ"),
    ("G.S.K.", "G.S.K."),
    ("G.S.K", "G.S.K"),
    ("O.S.K.", "O.S.K."),
    ("Y.İ.K.", "Y.İ.K."),
    ("Y.İ.K", "Y.İ.K"),
    ("T.D.İ.", "T.D.İ."),
    ("İ.Ö.O.", "İ.Ö.O."),
    ("İ.Ö.O", "İ.Ö.O"),
    ("İ.H.O.", "İ.H.O."),
    ("O.M.Ü", "O.M.Ü"),
    ("S.K.", "S.K."),
    ("S.K", "S.K"),
    ("O.O.", "O.O."),
    ("O.O", "O.O"),
    ("Ö.O.", "Ö.O."),
    ("A.L.", "A.L."),
    ("A.L", "A.L"),
    ("E.K.", "E.K."),
    ("Y.K.", "Y.K."),
    ("Y.İ.", "Y.İ."),
    ("Y.İ", "Y.İ"),
    ("İ.O.", "İ.O."),
)


def format_subsegment(seg: str) -> str:
    """Boşluk, tire, eğik çizgi ve parantezlerden ayrılmış tekil parçayı biçimlendirir."""
    if not seg:
        return seg
    if seg in ASCII_DOT_I_TOKEN_MAP:
        return ASCII_DOT_I_TOKEN_MAP[seg]
    if seg in UPPER_ACRONYMS:
        return seg

    # Başında noktalı kısaltma varsa (ör. S.K.İSTANBUL -> S.K. + İstanbul)
    for raw_pref, clean_pref in DOTTED_ACRONYM_PREFIXES:
        if seg == raw_pref:
            return clean_pref
        if seg.startswith(raw_pref) and (raw_pref.endswith(".") or not seg[len(raw_pref)].isalpha()):
            rest = seg[len(raw_pref):]
            return clean_pref + format_subsegment(rest)

    # Sonuna bitişik yazılmış okul kısaltmaları (ör. 50.YILİ.Ö.O -> 50.Yılİ.Ö.O, İLYASAKSOYO.O -> İlyasaksoyO.O; 1.2.2.f'de ayrılır)
    for suf in ("İ.Ö.O.", "İ.Ö.O", "O.O.", "O.O"):
        if seg.endswith(suf) and len(seg) > len(suf):
            return format_subsegment(seg[:-len(suf)]) + suf

    # Nokta ile ayrılmış alt parçalar (ör. B.BELEDİYE -> B.Belediye, İHT.SK. -> İht.SK.)
    if "." in seg:
        parts = seg.split(".")
        formatted_parts = []
        for i, p in enumerate(parts):
            if p == "":
                formatted_parts.append("")
                continue
            has_trailing_dot = (i < len(parts) - 1)
            with_dot = p + "." if has_trailing_dot else p
            if with_dot in ASCII_DOT_I_TOKEN_MAP:
                val = ASCII_DOT_I_TOKEN_MAP[with_dot]
                formatted_parts.append(val[:-1] if (has_trailing_dot and val.endswith(".")) else val)
            elif with_dot in UPPER_ACRONYMS or p in UPPER_ACRONYMS:
                formatted_parts.append(p)
            else:
                formatted_parts.append(tr_capitalize_word(p))
        return ".".join(formatted_parts)

    return tr_capitalize_word(seg)


def convert_all_caps_tr(text: str) -> str:
    # Boşluk, tire, slash ve parantez ayırıcılarını koruyarak parçala
    parts = re.split(r'(\s+|[-/()])', text.strip())
    out = []
    for part in parts:
        if not part or re.fullmatch(r'\s+|[-/()]', part):
            out.append(part)
        else:
            out.append(format_subsegment(part))
    res = "".join(out)
    # Çoklu boşlukları tek boşluğa indir
    return re.sub(r'\s+', ' ', res).strip()


def load_sahte_1_2_6_ids() -> set:
    ids = set()
    if SAHTE_CSV.exists():
        with open(SAHTE_CSV, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                ids.add(int(row["id"]))
    return ids


def analyze(cur):
    sahte_csv_ids = load_sahte_1_2_6_ids()

    cur.execute("""
        SELECT k.id, k.kulup_adi, k.il,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        ORDER BY k.id
    """)
    rows = cur.fetchall()
    name_to_id = {r[1]: r[0] for r in rows}

    planned = []
    excluded = []
    new_name_first_id = {}

    for cid, old_name, il, ys_cnt, sp_cnt, tr_cnt in rows:
        if "*" in old_name:
            continue
        letters = [c for c in old_name if c.isalpha()]
        if not letters or not all(c.isupper() for c in letters):
            continue

        if cid in BITISIK_1_2_2_F_IDS:
            excluded.append((cid, old_name, il, "HARIC_1_2_2_F_BITISIK", ys_cnt, sp_cnt, tr_cnt))
            continue
        if cid in YABANCI_1_2_9_IDS:
            excluded.append((cid, old_name, il, "HARIC_1_2_9_YABANCI", ys_cnt, sp_cnt, tr_cnt))
            continue
        if cid in EK_SAHTE_PARSING_1_2_6_IDS:
            excluded.append((cid, old_name, il, "HARIC_1_2_6_PARSING_KAYMASI", ys_cnt, sp_cnt, tr_cnt))
            continue

        if old_name.strip() in UPPER_ACRONYMS:
            excluded.append((cid, old_name, il, "KORUNAN_KISALTMA", ys_cnt, sp_cnt, tr_cnt))
            continue
        if cid in sahte_csv_ids:
            excluded.append((cid, old_name, il, "HARIC_1_2_6_SAHTE_CSV", ys_cnt, sp_cnt, tr_cnt))
            continue

        new_name = convert_all_caps_tr(old_name)
        if new_name == old_name:
            excluded.append((cid, old_name, il, "KORUNAN_KISALTMA", ys_cnt, sp_cnt, tr_cnt))
            continue

        existing_id = name_to_id.get(new_name)
        if existing_id and existing_id != cid:
            action = "BIRLESTIR_MEVCUT_ILE"
            target_id = existing_id
        elif new_name in new_name_first_id:
            action = "BIRLESTIR_GRUP_ICI"
            target_id = new_name_first_id[new_name]
        else:
            action = "ISIM_GUNCELLE"
            target_id = None
            new_name_first_id[new_name] = cid

        planned.append((cid, old_name, new_name, action, target_id, ys_cnt, sp_cnt, tr_cnt))

    return planned, excluded


def main():
    parser = argparse.ArgumentParser(description="Adım 1.2.2.e: Tamamı BÜYÜK harfli kulüpler.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        planned, excluded = analyze(cur)
        conn.close()

        out_csv = REPORT_DIR / "faz1_adim1_2_2_e_buyuk_harf_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "mevcut_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "ys_cnt", "sp_cnt", "tr_cnt"])
            writer.writerows(planned)

        excl_csv = REPORT_DIR / "faz1_adim1_2_2_e_buyuk_harf_haric_tutulanlar.csv"
        with open(excl_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "mevcut_kulup_adi", "il", "haric_tutulma_nedeni", "ys_cnt", "sp_cnt", "tr_cnt"])
            writer.writerows(excluded)

        counts = {}
        for p in planned:
            counts[p[3]] = counts.get(p[3], 0) + 1

        excl_counts = {}
        for e in excluded:
            excl_counts[e[3]] = excl_counts.get(e[3], 0) + 1

        print("[DRY-RUN] Veritabanında değişiklik yapılmadı.")
        print(f"[DRY-RUN] Toplam incelenen tamamı BÜYÜK kulüp (* hariç): {len(planned) + len(excluded)}")
        print(f"[DRY-RUN] Dönüştürülecek / birleştirilecek kayıt sayısı: {len(planned)}")
        for k, v in counts.items():
            print(f"  - {k}: {v}")
        print(f"[DRY-RUN] Korunan / ilgili özel adıma bırakılan kayıt sayısı: {len(excluded)}")
        for k, v in excl_counts.items():
            print(f"  - {k}: {v}")

        print("\nÖrnek birleşmeler (ilk 15):")
        for p in [x for x in planned if x[3] != "ISIM_GUNCELLE"][:15]:
            print(f"  id={p[0]:6d} -> hedef={p[4]:6d} | {p[1]!r} -> {p[2]!r} (ys={p[5]})")

        print("\nÖrnek isim güncellemeleri (ilk 20):")
        for p in [x for x in planned if x[3] == "ISIM_GUNCELLE"][:20]:
            print(f"  id={p[0]:6d} | {p[1]!r} -> {p[2]!r} (ys={p[5]})")

        print(f"\n[DRY-RUN] Ana rapor: {out_csv}")
        print(f"[DRY-RUN] Hariç tutulanlar raporu: {excl_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        planned, _ = analyze(cur)
        applied_rows = []
        for cid, old_name, new_name, action, target_id, ys_cnt, sp_cnt, tr_cnt in planned:
            if action == "ISIM_GUNCELLE":
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
                applied_rows.append((cid, old_name, new_name, "GUNCELLENDI", None, ys_cnt, sp_cnt, tr_cnt))
            else:
                merge_club(cur, cid, target_id)
                applied_rows.append((cid, old_name, new_name, "BIRLESTIRILDI", target_id, ys_cnt, sp_cnt, tr_cnt))
        conn.commit()

        out_csv = REPORT_DIR / "faz1_adim1_2_2_e_buyuk_harf_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
            writer.writerows(applied_rows)

        remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()
        print(f"[APPLY] İşlenen toplam kayıt: {len(applied_rows)}")
        print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
        print(f"[APPLY] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
