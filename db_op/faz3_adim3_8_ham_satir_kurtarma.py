# -*- coding: utf-8 -*-
"""
Faz 3 - Adim 3.8: ham_satir Uzerinden Eksik kulup_id ve Yanlis Baglanmis Bireysel Sporcu Kurtarma

Kapsam:
1. Bolum A (kulup_id IS NULL & ham_satir IS NOT NULL):
   - ham_satir icindeki 'Ferdi' ibaresini kulup_id=2486 ile eslestirir.
   - Bitisik/OCR bozuk kulup ve okul adlarini (SamsunSu SporlariSpor Kulubu,
     Aksemsettin llkokulu, Istanbul Buyuksehir Belediyesi Spor Kulut vb.)
     normalize + bosluksuz anahtar + sehir-ici fuzzy (>= 0.90) ile kulupler
     tablosuna baglar.
2. Bolum B (Kulup/Okul/Takim Adli Sporcuya Baglanmis Bireysel Yarislar):
   - sporcular.cinsiyet IN ('Takım', 'Karma') veya sporcu_adi kulup/okul iceren,
     ancak yaris_sonuclari bireysel (4x... degil, cinsiyet Erkek/Kadın) olan
     satirlarda ham_satir'dan gercek sporcu adini cikarir ve mevcut sporcular
     kaydina (bulunamazsa yeni sporcu olusturma adayina) esler.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TR_MAP = str.maketrans("çğıöşüÇĞİÖŞÜıİ", "cgiosucgiosuii")

CLUB_KEYWORDS = (
    "kulub", "kulup", "kulut", "kulu", "belediye", "ilkokul", "llkokul",
    "ortaokul", "lise", "kolej", "okul", "egitim", "akademi", "yuzme",
    "spor", "su spor", "genclik", "ferdi", "takim", "karmasi", "gsim",
)

TIME_TAIL_RE = re.compile(
    r"\s+(?:\d{1,2}:)?\d{1,2}\.\d{2}(?:\s+\d{1,4})?(?:\s+.*)?$"
    r"|\s+(?:DSQ|DNS|DNF|EXH|DQ|Disk\.?|T\.?D\.?)(?:\s+.*)?$",
    re.IGNORECASE,
)
RANK_PREFIX_RE = re.compile(r"^\s*\d{1,4}\.\s*")
TAG_PREFIX_RE = re.compile(r"^(?:\((?:Fd|Td|Tk|FD|TD|TK)\)\s*)+")
TAG_ANY_RE = re.compile(r"\((?:Fd|Td|Tk|FD|TD|TK)\)", re.IGNORECASE)
BIRTH_OR_AGE_RE = re.compile(r"\s+(?:19\d{2}|20[0-2]\d|\d{2})$")


def norm_ascii(text: str) -> str:
    if not text:
        return ""
    t = text.translate(TR_MAP).lower()
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def club_norm(text: str) -> str:
    t = norm_ascii(text)
    # OCR düzeltmeleri
    t = re.sub(r"\bllkokul(u|lari)?\b", lambda m: "ilkokul" + (m.group(1) or ""), t)
    t = re.sub(r"llkokul", "ilkokul", t)
    t = re.sub(r"\bkulu[btp]\b", "kulubu", t)
    t = re.sub(r"\bkulu\b", "kulubu", t)
    t = re.sub(r"\bsp\s+k\b", "spor kulubu", t)
    t = re.sub(r"\bsk\b", "spor kulubu", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def club_spaceless(text: str) -> str:
    return club_norm(text).replace(" ", "")


def is_club_like(text: str) -> bool:
    t = norm_ascii(text)
    if not t:
        return True
    return any(k in t for k in ("kulub", "kulup", "kulut", "ilkokul", "ortaokul", "lise", "kolej", "belediye", "okullar", "karmasi", "gsim"))


def extract_body(ham: str) -> str:
    s = RANK_PREFIX_RE.sub("", ham.strip())
    s = TAG_PREFIX_RE.sub("", s)
    s = TIME_TAIL_RE.sub("", s)
    s = TAG_ANY_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    # Kulupler indexi
    clubs_by_spaceless = defaultdict(list)
    clubs_by_il = defaultdict(list)
    all_clubs = []
    for r in conn.execute("SELECT id, kulup_adi, il, okul_mu FROM kulupler"):
        sp = club_spaceless(r["kulup_adi"])
        cn = club_norm(r["kulup_adi"])
        il_n = norm_ascii(r["il"] or "")
        item = (r["id"], r["kulup_adi"], il_n, cn, sp, r["okul_mu"])
        all_clubs.append(item)
        if sp:
            clubs_by_spaceless[sp].append(item)
        if il_n:
            clubs_by_il[il_n].append(item)

    def match_club_text(cand_text: str, event_il: str):
        sp = club_spaceless(cand_text)
        if not sp or len(sp) < 4:
            return None, None
        if sp == "ferdi":
            return 2486, "FERDI"
        hits = clubs_by_spaceless.get(sp)
        if hits:
            if len(hits) == 1:
                return hits[0][0], "TAM_BOSLUKSUZ"
            il_hits = [h for h in hits if h[2] == event_il]
            if len(il_hits) == 1:
                return il_hits[0][0], "TAM_BOSLUKSUZ_IL"
            return hits[0][0], "TAM_BOSLUKSUZ_ILK"

        # Kisaltma / kesik son ek (min 15 char)
        if len(sp) >= 15:
            pool = clubs_by_il.get(event_il, []) if event_il else all_clubs
            pref_hits = [h for h in pool if h[4].startswith(sp)]
            if len(pref_hits) == 1:
                return pref_hits[0][0], "ONEK_KESIK_IL"

        # Fuzzy sehir ici (>= 0.90)
        if event_il and event_il in clubs_by_il and len(sp) >= 8:
            best_score = 0.0
            best_item = None
            for h in clubs_by_il[event_il]:
                if abs(len(h[4]) - len(sp)) > max(6, int(len(sp) * 0.25)):
                    continue
                sc = SequenceMatcher(None, sp, h[4]).ratio()
                if sc > best_score:
                    best_score = sc
                    best_item = h
            if best_item and best_score >= 0.90:
                return best_item[0], f"FUZZY_IL_{best_score:.2f}"
        return None, None

    # --- BOLUM A: kulup_id IS NULL & ham_satir IS NOT NULL ---
    rows_a = conn.execute(
        """
        SELECT y.id, y.event_id, y.sporcu_id, y.ham_satir,
               s.sporcu_adi, e.sehir
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.kulup_id IS NULL
          AND y.ham_satir IS NOT NULL
        """
    ).fetchall()

    part_a_matches = []
    a_stats = defaultdict(int)
    for r in rows_a:
        ham = r["ham_satir"]
        body = extract_body(ham)
        if not body:
            continue
        event_il = norm_ascii(r["sehir"] or "")
        # 1. Ferdi son kelime kontrolu
        if re.search(r"\bferd[iı]\s*$", body, re.IGNORECASE):
            part_a_matches.append((r["id"], 2486, "FERDI", ham))
            a_stats["FERDI"] += 1
            continue

        # 2. Sporcu adini bastan dusurerek kulup kismini al, olmazsa son 2..6 kelimede dene
        sp_norm = norm_ascii(r["sporcu_adi"])
        body_norm = norm_ascii(body)
        cand_club = None
        if sp_norm and not is_club_like(r["sporcu_adi"]) and body_norm.startswith(sp_norm + " "):
            rest = body_norm[len(sp_norm) :].strip()
            rest = re.sub(r"^(?:19\d{2}|20[0-2]\d|\d{2})\s+", "", rest)
            if rest and is_club_like(rest):
                cand_club = rest

        matched_id, match_type = (None, None)
        if cand_club:
            matched_id, match_type = match_club_text(cand_club, event_il)

        if not matched_id:
            tokens = body.split()
            for k in range(min(7, len(tokens)), 1, -1):
                tail = " ".join(tokens[-k:])
                if not is_club_like(tail):
                    continue
                mid, mtype = match_club_text(tail, event_il)
                if mid:
                    matched_id, match_type = mid, mtype
                    break

        if matched_id:
            part_a_matches.append((r["id"], matched_id, match_type, ham))
            a_stats[match_type.split("_")[0] if match_type.startswith("FUZZY") else match_type] += 1

    # --- BOLUM B: Kulup/Okul/Takim adli sporculara baglanmis bireysel yarislar ---
    sp_by_norm = defaultdict(list)
    for r in conn.execute("SELECT id, sporcu_adi, cinsiyet, dogum_yili, birincil_kulup_id FROM sporcular"):
        if r["cinsiyet"] in ("Takım", "Karma") or is_club_like(r["sporcu_adi"]):
            continue
        na = norm_ascii(r["sporcu_adi"])
        if na:
            sp_by_norm[na].append(r)

    rows_b = conn.execute(
        """
        SELECT y.id, y.event_id, y.sporcu_id, y.kulup_id, y.cinsiyet, y.mesafe, y.ham_satir,
               s.sporcu_adi AS eski_sporcu_adi, s.cinsiyet AS eski_cinsiyet, e.sehir
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.ham_satir IS NOT NULL
          AND y.cinsiyet IN ('Erkek', 'Kadın')
          AND (y.mesafe IS NULL OR LOWER(CAST(y.mesafe AS TEXT)) NOT LIKE '%x%')
          AND (
              s.cinsiyet IN ('Takım', 'Karma')
              OR LOWER(s.sporcu_adi) LIKE '%kulub%'
              OR LOWER(s.sporcu_adi) LIKE '%kulüb%'
              OR LOWER(s.sporcu_adi) LIKE '%ilkokul%'
              OR LOWER(s.sporcu_adi) LIKE '%llkokul%'
              OR LOWER(s.sporcu_adi) LIKE '%ortaokul%'
              OR LOWER(s.sporcu_adi) LIKE '%lisesi%'
          )
        """
    ).fetchall()

    part_b_matches = []
    b_stats = defaultdict(int)
    club_trigger_re = re.compile(
        r"\b(?:"
        r"[A-Za-zÇĞİÖŞÜçğıöşü]+(?:ilkokul|llkokul|ortaokul|lise|kolej|belediye|akademi|kulub|kulut)"
        r")\b",
        re.IGNORECASE,
    )
    for r in rows_b:
        body = extract_body(r["ham_satir"])
        if not body:
            continue
        # Eger eski_sporcu_adi body icinde geciyorsa onun onundeki kismi al
        eski_norm = norm_ascii(r["eski_sporcu_adi"])
        body_norm = norm_ascii(body)
        ath_cand = None
        # Bitisik kulup/okul ekini kes
        tokens = body.split()
        # Ilk kulup/okul anahtar kelimesinin basladigi indeksi bul (en az 2 token sonra)
        cut_idx = None
        for idx in range(2, len(tokens)):
            tn = club_norm(tokens[idx])
            if any(k in tn for k in ("ilkokul", "ortaokul", "lise", "kolej", "kulubu", "belediye", "ferdi", "akademi", "okullari")):
                # Eger bir onceki kelime kulup adinin ilk kelimesi olabilirse kontrol et
                cut_idx = idx
                break
        if cut_idx:
            ath_cand = " ".join(tokens[:cut_idx])
            ath_cand = BIRTH_OR_AGE_RE.sub("", ath_cand).strip()
        if not ath_cand or is_club_like(ath_cand):
            continue
        ath_norm = norm_ascii(ath_cand)
        ath_tokens = ath_norm.split()
        if len(ath_tokens) < 2 or len(ath_tokens) > 4:
            continue

        # Mevcut sporcular icinde ara
        cands = sp_by_norm.get(ath_norm, [])
        cands_cins = [c for c in cands if c["cinsiyet"] == r["cinsiyet"]]
        if len(cands_cins) == 1:
            part_b_matches.append((r["id"], r["sporcu_id"], cands_cins[0]["id"], cands_cins[0]["sporcu_adi"], "MEVCUT_TEKIL", r["ham_satir"]))
            b_stats["MEVCUT_TEKIL"] += 1
        elif len(cands_cins) > 1:
            # Kulup ile daralt
            if r["kulup_id"]:
                c_k = [c for c in cands_cins if c["birincil_kulup_id"] == r["kulup_id"]]
                if len(c_k) == 1:
                    part_b_matches.append((r["id"], r["sporcu_id"], c_k[0]["id"], c_k[0]["sporcu_adi"], "MEVCUT_KULUP", r["ham_satir"]))
                    b_stats["MEVCUT_KULUP"] += 1
                    continue
            b_stats["COKLU_ADAS_BELIRSIZ"] += 1
        else:
            b_stats["YENI_SPORCU_ADAYI"] += 1

    # Raporlari yaz
    with open(REPORT_DIR / "faz3_8_kulup_kurtarma.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["yaris_id", "yeni_kulup_id", "eslesme_tipi", "ham_satir"])
        for row in part_a_matches:
            w.writerow(row)

    with open(REPORT_DIR / "faz3_8_bireysel_sporcu_kurtarma.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["yaris_id", "eski_sporcu_id", "yeni_sporcu_id", "yeni_sporcu_adi", "eslesme_tipi", "ham_satir"])
        for row in part_b_matches:
            w.writerow(row)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Bolum A (kulup_id=NULL & ham_satir): {len(rows_a)} tarandi -> {len(part_a_matches)} eslesti")
    for k, v in sorted(a_stats.items()):
        print(f"  A - {k}: {v}")
    print(f"Bolum B (Kulup/Takim sporcusunda bireysel yaris): {len(rows_b)} tarandi")
    for k, v in sorted(b_stats.items()):
        print(f"  B - {k}: {v}")

    if args.apply:
        cur = conn.cursor()
        try:
            cur.execute("BEGIN")
            cur.executemany(
                "UPDATE yaris_sonuclari SET kulup_id = ? WHERE id = ? AND kulup_id IS NULL",
                [(kid, yid) for yid, kid, _, _ in part_a_matches],
            )
            cur.executemany(
                "UPDATE yaris_sonuclari SET sporcu_id = ? WHERE id = ?",
                [(new_sid, yid) for yid, _, new_sid, _, _, _ in part_b_matches],
            )
            conn.commit()
            print("Guncellemeler uygulandi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
