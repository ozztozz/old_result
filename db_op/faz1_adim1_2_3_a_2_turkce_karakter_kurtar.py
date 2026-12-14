"""Faz 1 - Adım 1.2.3.a.2: 3 Katmanlı Genel Türkçe Karakter Kurtarma.

ASCII-uyumlu (ç, ğ, ı, İ, ö, ş, ü eksik) yazılmış Türkçe kulüp adlarını 3 katmanda tespit eder:
  1. Katman (1_YUKSEK_KULUP_SOZLUK): `kulupler` tablosunun kendi öz-sözlüğünde `tr_cnt >= 2` ve
     `tr_cnt >= ascii_cnt` olan tekil/baskın Türkçe karşılıklar (ör. Ozel->Özel, Sehit->Şehit,
     Kulubu->Kulübü, Yuzme->Yüzme, Kecioren->Keçiören, Gokkusagi->Gökkuşağı).
  2. Katman (2_ORTA_YARDIMCI_DB): `kulupler.il/adres`, `sporcular` ve `events` öz-sözlüğünde baskın
     (`aux_tr >= 3` ve `aux_tr >= 2 * aux_asc`) Türkçe karşılığı bulunan `len >= 4` Türkçe kelimeler.
  3. Katman (3_INCELEME_DUSUK_FREKANS): `kulupler` içinde `tr_cnt == 1` olan çiftler.
  4. Katman (4_INCELEME_MORFOLOJI): DB'de Türkçe karşılığı hiç geçmeyen nadir özel/yer adları için
     morfolojik kök/son-ek kalıpları (-oğlu, -şehir, -köy, -pınar, -çay, -dağ, -göl, -özü, akça-, yeşil-,
     çukur-, küçük-, büyük-, güneş-, çiçek-, ağaç- vb.).

Koruma Kuralları:
- '*' maskeli kayıtlar, yabancı kulüpler (1.2.9) ve 1.2.6.b sahte/kural satırları hariç tutulur.
- İngilizce/yabancı kelimeler ve eşsesli belirsiz kökler (Can/Çan, Kurt/Kürt, Com/Çom, Akil/Akıl, San/Şan,
  Tur/Tür, Gol/Göl, Kor/Kör, Kar/Kâr, On/Ön, Gun/Gün, Un/Ün, Oz/Öz, Acik/Açık, Bas/Baş, Sah/Şah,
  Georgia vb.) otomatik listeye alınmaz.
- Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez, ayrıntılı CSV raporu üretir.
"""
import argparse
import csv
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

ASCII_FOLD = str.maketrans("İIĞÜŞÖÇığüşöç", "iigusocigusoc")


def afold(s: str) -> str:
    return s.translate(ASCII_FOLD).lower()


def tr_title(s: str) -> str:
    if not s:
        return s
    low = s.replace("İ", "i").replace("I", "ı").lower()
    first = "İ" if low[0] == "i" else ("I" if low[0] == "ı" else low[0].upper())
    return first + low[1:]


# Yabancı kulüp ve 1.2.6.b sahte kayıt ID'leri + e-posta/yabancı kelime koruması
EXCLUDE_IDS = {
    332, 347, 1203, 1656, 1880, 1926, 3079, 3647, 3648, 3657, 4258, 4755, 4759,
    4899, 5321, 5689, 6286, 8840, 12933, 13170, 14635, 14637, 14638, 14679,
    14683, 14835, 14859, 16156, 16205, 16206, 16210, 22206, 22641, 23406, 23419,
    23433, 23596, 23608, 23611, 23614, 23638, 23648, 23794, 23798, 23886, 23896,
    23930, 23949, 24039, 24119, 24149, 24170, 24191, 24216, 24267, 24290, 24296,
    24436, 24588, 25435, 25937, 26264, 26267,
}
EXCLUDE_IDS.update(range(15078, 15159))

# Eşsesli / İngilizce / marka / yabancı / kesik kelime çakışma riski taşıyan dokunulmaz tokenlar (afold)
AMBIGUOUS_OR_PROTECTED_TOKENS = {
    "can", "kurt", "akil", "san", "com", "tur", "gol", "kor", "kar", "gun",
    "oz", "acik", "bas", "sah", "ortac", "sadi", "akcan", "georgia", "club", "sport", "sports", "swim",
    "swimming", "team", "masters", "master", "star", "stars", "time", "alpha",
    "aqua", "arena", "delta", "ocean", "blue", "dolphin", "dolphins", "elite",
    "energy", "force", "golden", "grand", "olympic", "prime", "pro", "royal",
    "speed", "spirit", "style", "super", "top", "ultra", "wave", "win", "winner",
    "zone", "american", "english", "british", "french", "german", "college",
    "school", "international", "academy", "maritime", "campus", "center",
    "bulgar", "bulgaria", "azerbaijan", "sofia", "nika", "karpos", "iris",
    "bak", "bar", "bek", "bir", "bot", "dal", "das", "din", "dis", "don",
    "dur", "dus", "efe", "ela", "el", "en", "er", "es", "et", "faz", "fer",
    "fen", "fil", "gar", "gel", "gen", "gir", "goz", "hak", "hal", "han",
    "har", "hat", "haz", "il", "in", "is", "it", "iz", "kal", "kam", "kan",
    "kap", "kas", "kat", "kay", "kaz", "kel", "kem", "kes", "kil", "kin",
    "kir", "kis", "kit", "kod", "kol", "kon", "kop", "kos", "koy", "koz",
    "kral", "kul", "kum", "kup", "kur", "kus", "kut", "kuz", "lal", "lim",
    "lis", "mad", "mal", "man", "mar", "mas", "mat", "mav", "may", "mec",
    "med", "mef", "mek", "mel", "mem", "men", "mer", "mes", "met", "mev",
    "mey", "mil", "mir", "mis", "mod", "mol", "mor", "mot", "mut", "muz",
    "nal", "nam", "nar", "naz", "neb", "ned", "nef", "neh", "nem", "ner",
    "nes", "net", "nev", "ney", "nil", "nis", "niz", "nok", "nor", "not",
    "nur", "oba", "oda", "ok", "ol", "on", "or", "ova", "oya", "pak", "pal",
    "pam", "pan", "par", "pas", "pat", "pay", "paz", "pek", "pel", "pem",
    "pen", "per", "pet", "pir", "pis", "pol", "pop", "por", "pos", "pot",
    "poz", "pul", "pus", "rab", "rad", "raf", "rah", "rak", "ram", "ran",
    "rap", "ras", "rat", "ray", "raz", "rec", "red", "ref", "reh", "rek",
    "rem", "ren", "res", "rev", "rey", "rez", "rik", "rim", "ris", "rit",
    "riy", "riz", "rob", "rod", "rok", "rol", "rom", "rot", "roy", "ruh",
    "rum", "rus", "saat", "sab", "sac", "sad", "saf", "sag", "sai", "sak",
    "sal", "sam", "sap", "sar", "sat", "sav", "say", "saz", "seb", "sec",
    "sed", "sef", "seg", "seh", "sek", "sel", "sem", "sen", "sep", "ser",
    "ses", "set", "sev", "sey", "sez", "sib", "sic", "sid", "sif", "sig",
    "sih", "sik", "sil", "sim", "sin", "sip", "sir", "sis", "sit", "siv",
    "siy", "siz", "sob", "sof", "soh", "sok", "sol", "som", "son", "sop",
    "sor", "sos", "soy", "sok", "soz", "spa", "spo", "sta", "ste", "str",
    "stu", "sub", "suc", "sud", "suf", "suh", "sul", "sum", "sun", "sup",
    "sur", "sus", "sut", "suy", "suz", "tab", "tac", "tad", "taf", "tah",
    "tai", "tak", "tal", "tam", "tan", "tap", "tar", "tas", "tat", "tav",
    "tay", "taz", "teb", "tec", "ted", "tef", "teh", "tek", "tel", "tem",
    "ten", "tep", "ter", "tes", "tet", "tev", "tey", "tez", "tib", "tig",
    "tik", "tin", "tip", "tir", "tiy", "tiz", "toh", "tok", "tol", "tom",
    "ton", "top", "tor", "tos", "toy", "toz", "tug", "tuh", "tuk", "tul",
    "tum", "tun", "tus", "tut", "tuz", "tub", "tuf", "tuk", "tul", "tum",
    "tun", "tup", "tut", "tuy", "tuz", "uca", "uck", "ucu", "ufa", "ufu",
    "ugr", "ugu", "ula", "ulu", "uma", "umd", "umr", "umu", "una", "unl",
    "unu", "ura", "urg", "url", "uru", "usl", "ust", "uta", "utk", "uya",
    "uyg", "uyk", "uyl", "uym", "uyu", "uza", "uzm", "uzu", "vad", "vah",
    "vai", "vak", "val", "vam", "van", "var", "vas", "vat", "vay", "vaz",
    "vec", "ved", "vef", "veh", "vek", "vel", "ven", "ver", "ves", "vet",
    "vey", "vez", "vic", "vid", "vil", "vin", "vir", "vis", "vit", "viz",
    "vod", "vol", "vur", "vuc", "yab", "yag", "yah", "yak", "yal", "yam",
    "yan", "yap", "yar", "yas", "yat", "yav", "yay", "yaz", "yed", "yeg",
    "yek", "yel", "yem", "yen", "yer", "yes", "yet", "yev", "yez", "yig",
    "yik", "yil", "yir", "yid", "yit", "yiy", "yog", "yok", "yol", "yon",
    "yor", "yos", "yoz", "yud", "yuf", "yuk", "yul", "yum", "yun", "yur",
    "yut", "yuv", "yuc", "yul", "yun", "yus", "yuz", "zaa", "zab", "zad",
    "zaf", "zah", "zai", "zak", "zal", "zam", "zan", "zar", "zat", "zav",
    "zay", "zeb", "zec", "zed", "zef", "zeh", "zek", "zel", "zem", "zen",
    "zer", "zev", "zey", "zib", "zid", "zih", "zim", "zip", "zir", "zit",
    "zif", "zik", "zil", "zin", "ziy", "zor", "zuh", "zul", "zum", "zur",
}

# Katman 3 (Morfoloji / Kök-Ek kuralları) için bilinen Türkçe yer/özel ad parçaları
MORPH_RULES = [
    (re.compile(r"^(.{2,})oglu$"), r"\1oğlu"),
    (re.compile(r"^(.{2,})sehir$"), r"\1şehir"),
    (re.compile(r"^(.{2,})koy$"), r"\1köy"),
    (re.compile(r"^(.{2,})koyu$"), r"\1köyü"),
    (re.compile(r"^(.{2,})pinar$"), r"\1pınar"),
    (re.compile(r"^(.{2,})pinari$"), r"\1pınarı"),
    (re.compile(r"^(.{2,})ozu$"), r"\1özü"),
    (re.compile(r"^(.{2,})gozu$"), r"\1gözü"),
    (re.compile(r"^(.{2,})golu$"), r"\1gölü"),
    (re.compile(r"^(.{2,})dagi$"), r"\1dağı"),
    (re.compile(r"^(.{2,})cayi$"), r"\1çayı"),
    (re.compile(r"^(.{2,})tasi$"), r"\1taşı"),
    (re.compile(r"^(.{2,})basi$"), r"\1başı"),
    (re.compile(r"^(.{2,})agac$"), r"\1ağaç"),
    (re.compile(r"^(.{2,})agaci$"), r"\1ağacı"),
    (re.compile(r"^(.{2,})cik$"), None),  # inceleme için aşağıda ses uyumu kontrolü
]

# Bilinen yer/özel ad morfolojisi doğrudan sözlüğü (DB'de tekil kalan nadir Türkçe adlar)
MORPH_EXACT = {
    "Akcaalan": "Akçaalan",
    "Akcaagac": "Akçaağaç",
    "Akcaglayan": "Akçağlayan",
    "Atakoseoglu": "Ataköseoğlu",
    "Baburoglu": "Babüroğlu",
    "Caliskan": "Çalışkan",
    "Çaliskan": "Çalışkan",
    "Caybasi": "Çaybaşı",
    "Cayyolu": "Çayyolu",
    "Cinarkoy": "Çınarköy",
    "Cukurambar": "Çukurambar",
    "Durusehir": "Duruşehir",
    "Kampusi": "Kampüsü",
    "Kayserı": "Kayseri",
    "Kazim": "Kazım",
    "Kusoglu": "Kuşoğlu",
    "lsmail": "İsmail",
    "Ovegler": "Öveçler",
    "Sekerpinar": "Şekerpınar",
    "Tascioglu": "Taşçıoğlu",
    "Tevfık": "Tevfik",
    "Uguroglu": "Uğuroğlu",
    "Isik": "Işık",
}

# Farklı illerdeki aynı adlı genel okulları il etiketiyle ayıran istisnalar (id -> hedef ad)
ID_OVERRIDES = {
    18733: "Yaşar Doğu Ortaokulu - Samsun",
    18791: "Merkez Atatürk Ortaokulu - Çanakkale",
    21005: "15 Temmuz Şehitleri - İstanbul",
    22084: "Kılıçarslan İlkokulu - Sivas",
}


def morph_suggest(tok: str) -> str | None:
    if tok in MORPH_EXACT:
        return MORPH_EXACT[tok]
    if not tok.isascii() or len(tok) < 5 or not tok[0].isupper():
        return None
    low = tok.lower()
    for rx, repl in MORPH_RULES:
        if repl and rx.match(low):
            cand = rx.sub(repl, low)
            return tr_title(cand)
    # Baş/orta kalıp örnekleri
    if low.startswith("kucuk"):
        return tr_title("küçük" + low[5:])
    if low.startswith("buyuk"):
        return tr_title("büyük" + low[5:])
    if low.startswith("yesil"):
        return tr_title("yeşil" + low[5:])
    if low.startswith("cicek"):
        return tr_title("çiçek" + low[5:])
    if low.startswith("gunes"):
        return tr_title("güneş" + low[5:])
    if low.startswith("yildiz"):
        return tr_title("yıldız" + low[6:])
    if low.startswith("gok") and not low.startswith("gokh"):
        return tr_title("gök" + low[3:])
    if low.startswith("akca") and len(low) >= 7:
        return tr_title("akça" + low[4:])
    return None


def build_dictionaries(cur):
    club_toks = defaultdict(Counter)
    for cid, name in cur.execute("SELECT id, kulup_adi FROM kulupler"):
        if "*" in name or cid in EXCLUDE_IDS:
            continue
        for t in re.split(r"[\s\-/(),.]+", name):
            if len(t) >= 3 and any(c.isalpha() for c in t) and not t.isupper():
                club_toks[afold(t)][t] += 1

    aux_all = defaultdict(Counter)
    for il, adr in cur.execute("SELECT il, adres FROM kulupler"):
        for extra in (il, adr):
            if extra:
                for t in re.split(r"[\s\-/(),.]+", extra):
                    if len(t) >= 3 and any(c.isalpha() for c in t):
                        aux_all[afold(t)][tr_title(t) if t.isupper() else t] += 1
    for (sname,) in cur.execute("SELECT sporcu_adi FROM sporcular"):
        if "Maskeli" in sname:
            continue
        for t in re.split(r"[\s\-/(),.]+", sname):
            if len(t) >= 3 and any(c.isalpha() for c in t):
                aux_all[afold(t)][tr_title(t) if t.isupper() else t] += 1
    for (ename,) in cur.execute("SELECT musabaka_adi FROM events WHERE musabaka_adi IS NOT NULL"):
        for t in re.split(r"[\s\-/(),.]+", ename):
            if len(t) >= 3 and any(c.isalpha() for c in t):
                aux_all[afold(t)][tr_title(t) if t.isupper() else t] += 1

    token_map = {}  # ascii_tok -> (target_tr, tier, evidence)
    for af, counts in club_toks.items():
        if af in AMBIGUOUS_OR_PROTECTED_TOKENS or len(af) < 3:
            continue
        asc_vars = {k: v for k, v in counts.items() if k.isascii()}
        if not asc_vars:
            continue
        tr_vars = {k: v for k, v in counts.items() if not k.isascii()}
        if tr_vars:
            best_tr, tr_cnt = max(tr_vars.items(), key=lambda x: x[1])
            tot_asc = sum(asc_vars.values())
            # Türkçe hedefin kendi içinde baskın olması (örn. 'ilkokulu' -> 'İlkokulu')
            if tr_cnt >= 2 and tr_cnt >= tot_asc:
                tier = "1_YUKSEK_KULUP_SOZLUK"
                ev = f"kulup_tr={tr_cnt},asc={tot_asc}"
                for av in asc_vars:
                    if av != best_tr:
                        token_map[av] = (best_tr, tier, ev)
            elif tr_cnt == 1 and tot_asc <= 3 and len(tr_vars) == 1:
                tier = "3_INCELEME_DUSUK_FREKANS"
                ev = f"kulup_tr=1,asc={tot_asc}"
                for av in asc_vars:
                    if av != best_tr:
                        token_map[av] = (best_tr, tier, ev)
        elif af in aux_all and len(af) >= 4:
            ac = aux_all[af]
            aux_tr = {k: v for k, v in ac.items() if not k.isascii()}
            if aux_tr:
                best_aux, tr_c = max(aux_tr.items(), key=lambda x: x[1])
                asc_c = sum(v for k, v in ac.items() if k.isascii())
                if tr_c >= 3 and tr_c >= 2 * max(1, asc_c):
                    tier = "2_ORTA_YARDIMCI_DB"
                    ev = f"aux_tr={tr_c},aux_asc={asc_c}"
                    for av in asc_vars:
                        if av != best_aux:
                            token_map[av] = (best_aux, tier, ev)

    # Katman 3 (Morfoloji) -> yalnızca henüz eşleşmemiş kalan tokenlar
    for af, counts in club_toks.items():
        if af in AMBIGUOUS_OR_PROTECTED_TOKENS or len(af) < 5:
            continue
        for av in counts:
            if av not in token_map and (av in MORPH_EXACT or av.isascii()):
                ms = morph_suggest(av)
                if ms and ms != av:
                    token_map[av] = (ms, "4_INCELEME_MORFOLOJI", "morfoloji/kural")

    return token_map


TIER_ORDER = {
    "1_YUKSEK_KULUP_SOZLUK": 1,
    "2_ORTA_YARDIMCI_DB": 2,
    "3_INCELEME_DUSUK_FREKANS": 3,
    "4_INCELEME_MORFOLOJI": 4,
}


def analyze(cur, allowed_tiers=None):
    token_map = build_dictionaries(cur)
    rows = cur.execute("""
        SELECT k.id, k.kulup_adi, k.il,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        ORDER BY k.id
    """).fetchall()

    name_to_id = {r[1]: r[0] for r in rows}
    planned = []
    new_name_first_id = {}

    for cid, old_name, il, ys_cnt, sp_cnt, tr_cnt in rows:
        if "*" in old_name or cid in EXCLUDE_IDS:
            continue
        if cid in ID_OVERRIDES and (allowed_tiers is None or "1_YUKSEK_KULUP_SOZLUK" in allowed_tiers):
            new_name = ID_OVERRIDES[cid]
            if new_name == old_name:
                continue
            worst_tier = "1_YUKSEK_KULUP_SOZLUK"
            changed_toks = [f"{old_name}->{new_name}[il_etiketi_koruma]"]
        else:
            parts = re.split(r"(\s+|[-/(),.])", old_name)
            out = []
            changed_toks = []
            worst_tier_rank = 0
            worst_tier = ""
            for p in parts:
                if not p or re.fullmatch(r"\s+|[-/(),.]", p):
                    out.append(p)
                    continue
                hit = token_map.get(p)
                if hit and (allowed_tiers is None or hit[1] in allowed_tiers):
                    tgt, tier, ev = hit
                    out.append(tgt)
                    changed_toks.append(f"{p}->{tgt}[{tier}:{ev}]")
                    if TIER_ORDER[tier] > worst_tier_rank:
                        worst_tier_rank = TIER_ORDER[tier]
                        worst_tier = tier
                else:
                    out.append(p)

            new_name = re.sub(r"\s+", " ", "".join(out)).strip()
            if new_name == old_name:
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

        planned.append((
            cid, old_name, new_name, il or "", worst_tier,
            " | ".join(changed_toks), action, target_id, ys_cnt, sp_cnt, tr_cnt
        ))

    return planned


def main():
    parser = argparse.ArgumentParser(description="Adım 1.2.3.a.2: 3 Katmanlı Türkçe karakter kurtarma.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    parser.add_argument(
        "--tiers",
        default="1_YUKSEK_KULUP_SOZLUK",
        help="Uygulanacak güven katmanları (virgülle ayrılmış; varsayılan sadece 1_YUKSEK_KULUP_SOZLUK)",
    )
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        planned = analyze(cur, allowed_tiers=None)
        conn.close()

        out_csv = REPORT_DIR / "faz1_adim1_2_3_a_2_turkce_karakter_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow([
                "id", "mevcut_kulup_adi", "yeni_kulup_adi", "il",
                "en_dusuk_guven_katmani", "degisen_kelimeler",
                "islem", "hedef_id", "ys_cnt", "sp_cnt", "tr_cnt",
            ])
            writer.writerows(planned)

        by_tier = Counter(p[4] for p in planned)
        by_action = Counter(p[6] for p in planned)
        print("[DRY-RUN] Veritabanında değişiklik yapılmadı.")
        print(f"[DRY-RUN] Toplam aday kulüp kaydı: {len(planned)}")
        print("  İşlem dağılımı:", dict(by_action))
        print("  Güven katmanı dağılımı:")
        for t in sorted(by_tier):
            print(f"    - {t}: {by_tier[t]} kulüp")

        for t in ("1_YUKSEK_KULUP_SOZLUK", "2_ORTA_YARDIMCI_DB", "3_INCELEME_DUSUK_FREKANS", "4_INCELEME_MORFOLOJI"):
            sub = [p for p in planned if p[4] == t]
            if sub:
                print(f"\n--- Örnekler [{t}] (ilk 15 / {len(sub)}) ---")
                for p in sub[:15]:
                    print(f"  id={p[0]:6d} ({p[3]}) [{p[6]}] | {p[1]!r} -> {p[2]!r}")

        print(f"\n[DRY-RUN] Rapor dosyası: {out_csv}")
    else:
        allowed = set(x.strip() for x in args.tiers.split(",") if x.strip())
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        planned = analyze(cur, allowed_tiers=allowed)
        applied_rows = []
        for cid, old_name, new_name, il, tier, chg, action, target_id, ys_cnt, sp_cnt, tr_cnt in planned:
            if action == "ISIM_GUNCELLE":
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
                applied_rows.append((cid, old_name, new_name, il, tier, chg, "GUNCELLENDI", None, ys_cnt, sp_cnt, tr_cnt))
            else:
                merge_club(cur, cid, target_id)
                applied_rows.append((cid, old_name, new_name, il, tier, chg, "BIRLESTIRILDI", target_id, ys_cnt, sp_cnt, tr_cnt))
        conn.commit()

        out_csv = REPORT_DIR / "faz1_adim1_2_3_a_2_turkce_karakter_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow([
                "id", "onceki_kulup_adi", "yeni_kulup_adi", "il",
                "guven_katmani", "degisen_kelimeler", "islem", "hedef_id",
                "aktarilan_ys", "aktarilan_sp", "aktarilan_tr",
            ])
            writer.writerows(applied_rows)

        remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()
        print(f"[APPLY] Seçilen katmanlar: {sorted(allowed)}")
        print(f"[APPLY] İşlenen toplam kayıt: {len(applied_rows)}")
        print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
        print(f"[APPLY] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
