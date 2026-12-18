# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.9: Kulüpsüz Sporcuların ham_satir Üzerinden Kulüp & İsim Kurtarma

Kapsam:
- birincil_kulup_id IS NULL ve tüm yaris_sonuclari.kulup_id IS NULL olan
  1.586 ham_satir'lı sporcu taranır.
- ham_satir içinden:
  1. KULUP_BAGLA: sporcu_adi temiz olup ham_satir'daki kulüp metni kulupler ile eşleşenler.
  2. AD_AYIR_VE_BAGLA: sporcu_adi içine kulüp/Ferdi adı karışmış olanlar
     (ör. 'Elif Sena DURSUNCU Ferdi', 'Yusuf Andac ASLAN Petrol Ofisi', 'Petrol Ofisi' -> 'Ecrin Ikra MORKOC').

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

LEAD_NOISE_RE = re.compile(
    r"^\s*(?:td\.\s*)?(?:\d+\.?\s*)?(?:\((?:Fd|Td|Tk|A|B|E|K)\)\s*)*",
    re.IGNORECASE,
)
TIME_START_RE = re.compile(r"\s+(?:\d{1,2}:)?\d{1,2}\.\d{2}\b|\s+(?:DSQ|DNF|DNS|DQ|DNS)\b")


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def compact(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", norm_tr(s))


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def tr_title_part(w: str) -> str:
    if not w:
        return w
    first = "İ" if w[0] in ("i", "İ") else ("I" if w[0] in ("ı", "I") else w[0].upper())
    rest = w[1:].replace("İ", "i").replace("I", "ı").lower()
    return first + rest


def format_ad_soyad(raw: str) -> str:
    raw = raw.replace(",", " ")
    toks = [t for t in raw.split() if t]
    if len(toks) < 2:
        return raw.strip()
    return " ".join([tr_title_part(t) for t in toks[:-1]] + [tr_upper(toks[-1])])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Kulüp indeksi (en çok sporcusu olan kulüp öncelikli)
    kulup_by_compact = {}
    kulup_names = {}
    for k in conn.execute(
        "SELECT id, kulup_adi FROM kulupler ORDER BY COALESCE(toplam_sporcu_sayisi, 0) DESC, id ASC"
    ):
        kid, kname = k["id"], k["kulup_adi"] or ""
        kulup_names[kid] = kname
        ck = compact(kname)
        if ck and ck not in kulup_by_compact:
            kulup_by_compact[ck] = kid
    # Bilinen ek eşlemeler (ör. Kulubi -> Kulübü OCR)
    kulup_by_compact.setdefault("FERDI", 2486)

    # Uzunluğa göre sıralı (en uzun önce) arama listesi (en az 5 char, FERDI hariç)
    club_keys_desc = sorted(
        [k for k in kulup_by_compact.keys() if len(k) >= 6],
        key=len,
        reverse=True,
    )

    def match_club(text: str) -> int | None:
        ct = compact(text)
        if not ct:
            return None
        if ct in kulup_by_compact:
            return kulup_by_compact[ct]
        # Son harf OCR düzeltmesi (KULUBI -> KULUBU, ORTAOKUL -> ORTAOKULU)
        ct2 = re.sub(r"KULUBI$", "KULUBU", ct)
        ct2 = re.sub(r"KULUT$", "KULUBU", ct2)
        if ct2 in kulup_by_compact:
            return kulup_by_compact[ct2]
        return None

    target_sps = conn.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet
        FROM sporcular s
        WHERE s.birincil_kulup_id IS NULL
          AND NOT EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.sporcu_id = s.id AND y.kulup_id IS NOT NULL)
          AND EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.sporcu_id = s.id AND y.ham_satir IS NOT NULL AND TRIM(y.ham_satir) != '')
        ORDER BY s.id
        """
    ).fetchall()

    actions = []
    counts = Counter()

    for sp in target_sps:
        sid = sp["id"]
        sname = sp["sporcu_adi"] or ""
        if sname.startswith("Maskeli"):
            continue

        ys_rows = conn.execute(
            "SELECT id, ham_satir FROM yaris_sonuclari WHERE sporcu_id = ? AND ham_satir IS NOT NULL AND TRIM(ham_satir) != ''",
            (sid,),
        ).fetchall()

        best_kid = None
        new_sname = None
        islem = None

        for ys in ys_rows:
            ham = LEAD_NOISE_RE.sub("", ys["ham_satir"]).strip()
            ham_clean = TIME_START_RE.split(ham)[0].strip()
            if not ham_clean:
                continue

            # Durum A: sporcu_adi doğrudan bir kulüp adıysa
            if match_club(sname) is not None and len(ys_rows) == 1:
                kid = match_club(sname)
                # ham_clean içinden kulübü çıkar
                idx = norm_tr(ham_clean).find(norm_tr(sname))
                if idx > 0:
                    cand_ad = ham_clean[:idx].strip(" ,.-0123456789")
                    if len(cand_ad.split()) >= 2:
                        best_kid = kid
                        new_sname = format_ad_soyad(cand_ad)
                        islem = "AD_AYIR_VE_BAGLA"
                        break

            # Durum B: sporcu_adi temiz, ham_clean içinde sporcu_adi sonrası kulüp var
            ns = norm_tr(sname)
            nh = norm_tr(ham_clean)
            if ns and ns in nh:
                after = ham_clean[nh.index(ns) + len(sname):].strip()
                after = re.sub(r"^\d{1,2}\s+", "", after).strip()
                kid = match_club(after)
                if kid is not None:
                    best_kid = kid
                    islem = "KULUP_BAGLA"
                    break

            # Durum C: sporcu_adi sonuna kulüp/Ferdi yapışmış (ör. 'Elif Sena DURSUNCU Ferdi')
            # Tek kelimeli soyadların (ör. ALTAY, YILDIZLAR) kulüp sanılmasını önlemek için len(tail.split()) >= 2 veya FERDI şartı
            toks = sname.split()
            if len(toks) >= 3:
                for split_at in range(2, len(toks)):
                    tail = " ".join(toks[split_at:])
                    if len(tail.split()) < 2 and compact(tail) != "FERDI":
                        continue
                    kid = match_club(tail)
                    if kid is not None:
                        best_kid = kid
                        new_sname = format_ad_soyad(" ".join(toks[:split_at]))
                        islem = "AD_AYIR_VE_BAGLA"
                        break
                if best_kid is not None:
                    break

        if best_kid is not None:
            counts[islem] += 1
            actions.append({
                "id": sid,
                "eski_ad": sname,
                "yeni_ad": new_sname or sname,
                "kulup_id": best_kid,
                "kulup_adi": kulup_names.get(best_kid, ""),
                "islem": islem,
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_9_kulupsuz_kurtar_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "kulup_id", "kulup_adi", "islem"],
        )
        w.writeheader()
        w.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Taranan kulupsuz ham_satir'li sporcu: {len(target_sps)} | Kurtarilan: {len(actions)} {dict(counts)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "AD_AYIR_VE_BAGLA":
                    cur.execute(
                        "UPDATE sporcular SET sporcu_adi = ?, birincil_kulup_id = ? WHERE id = ?",
                        (a["yeni_ad"], a["kulup_id"], a["id"]),
                    )
                else:
                    cur.execute(
                        "UPDATE sporcular SET birincil_kulup_id = ? WHERE id = ?",
                        (a["kulup_id"], a["id"]),
                    )
                cur.execute(
                    "UPDATE yaris_sonuclari SET kulup_id = COALESCE(kulup_id, ?) WHERE sporcu_id = ?",
                    (a["kulup_id"], a["id"]),
                )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
