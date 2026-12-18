# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.3.d: sporcu_adi Kulüp/Okul İçeren Kayıtların ham_satir Üzerinden Kurtarılması

Kapsam:
- cinsiyet != 'Takım' olup sporcu_adi içinde kulüp/okul anahtar kelimesi geçen ~1.645 kayıt:
  1. ham_satir içinden (Türkçe normalize eşleştirmeyle) kulüp adından önceki gerçek sporcu adı
     ve varsa 2 haneli doğum yılı ayrıştırılır.
  2. Çıkarılan sporcu adı Ad SOYAD biçimine çekilir; mevcut sporcular içinde
     (norm_ad, dogum_yili, cinsiyet) uyumlu tekil eşleşme varsa yaris_sonuclari.sporcu_id
     oraya aktarılır, yoksa yeni temiz sporcu açılır.
  3. yaris_sonuclari.kulup_id NULL ise kulüp adından kulupler.id bağlanır.
  4. Gerçek bayrak takımı olanlar (ham_satir'da sporcu adı olmayıp kulüp adı geçenler)
     cinsiyet='Takım' olarak işaretlenir.
  5. Tüm yarışları başka sporculara aktarılan sahte kulüp-adlı sporcu kayıtları silinir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

CLUB_KW_RE = re.compile(
    r"(?:\bOKULLARI|\bORTAOKUL|\bİLKOKUL|\bILKOKUL|\bLLKOKUL|\bLİSESİ|\bLİSE\b|\bLISESI|"
    r"KULÜB|KULUB|\bSPOR\b|\bSPORLARI\b|KOLEJ|ÜNİVERSİTE|UNIVERSITE|BELEDİYE|BELEDIYE|"
    r"GENÇLİK|GENCLIK|SWIM\s*TEAM|SWIMMING)",
    re.IGNORECASE,
)

SKIP_ATHLETE_IDS = {161672}  # Lise Casagrande (Belgium)

LEAD_NOISE_RE = re.compile(
    r"^\s*(?:td\.\s*)?(?:\d+\.?\s*)?(?:\((?:Fd|Td|Tk|A|B|E|K)\)\s*)*",
    re.IGNORECASE,
)
TIME_START_RE = re.compile(r"\s+(?:\d{1,2}:)?\d{1,2}\.\d{2}\b|\s+(?:DSQ|DNF|DNS|DQ)\b")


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


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def tr_title_part(w: str) -> str:
    if not w:
        return w
    first = "İ" if w[0] in ("i", "İ") else ("I" if w[0] in ("ı", "I") else w[0].upper())
    rest = w[1:].replace("İ", "i").replace("I", "ı").lower()
    return first + rest


def format_ad_soyad(raw: str) -> str:
    # 'TEMEROĞLU, Sabahat Yağmur' veya 'Alisa, RAMAZANOĞULLARI' temizliği
    if "," in raw:
        parts = [p.strip() for p in raw.split(",", 1)]
        if parts[0] and parts[1]:
            if parts[0] == parts[0].upper() and not (parts[1] == parts[1].upper()):
                raw = f"{parts[1]} {parts[0]}"
            else:
                raw = f"{parts[0]} {parts[1]}"
    toks = [t for t in raw.split() if t]
    if len(toks) < 2:
        return raw.strip()
    return " ".join([tr_title_part(t) for t in toks[:-1]] + [tr_upper(toks[-1])])


def two_digit_to_year(d2: str) -> int | None:
    if not d2 or not d2.isdigit():
        return None
    v = int(d2)
    if len(d2) == 2:
        return 2000 + v if v <= 26 else 1900 + v
    return None


def extract_athlete_before_club(ham: str, club_name: str) -> tuple[str, int | None]:
    s = LEAD_NOISE_RE.sub("", ham).strip()
    if not s:
        return "", None

    ns = norm_tr(s)
    nc = norm_tr(club_name)

    cut_idx = None
    if nc and nc in ns:
        cut_idx = ns.index(nc)
    else:
        ctoks = [t for t in nc.split() if len(t) >= 3]
        if len(ctoks) >= 2:
            prefix = f"{ctoks[0]} {ctoks[1]}"
            if prefix in ns:
                cut_idx = ns.index(prefix)

    if cut_idx is None:
        m_kw = CLUB_KW_RE.search(s)
        if not m_kw:
            return "", None
        before = s[: m_kw.start()].rstrip()
        # Eğer s kulüp adıyla başlıyorsa (before boş veya tek kısa kelimeyse)
        if not before:
            return "", None
    else:
        before = s[:cut_idx].strip()
        if not before:
            return "", None

    before = TIME_START_RE.split(before)[0].strip()
    dy = None
    m_age = re.search(r"^(.*?)(?:\s+|(?<=[A-Za-zÇĞİÖŞÜçğıöşü]))(\d{2})$", before)
    if m_age:
        cand_name = m_age.group(1).strip(" ,.-")
        if len(cand_name.split()) >= 2:
            before = cand_name
            dy = two_digit_to_year(m_age.group(2))
    else:
        # Tek haneli yaş eki (ör. ALTIPARMAK9)
        m_age1 = re.search(r"^(.*?)(?<=[A-Za-zÇĞİÖŞÜçğıöşü])(\d)$", before)
        if m_age1 and len(m_age1.group(1).split()) >= 2:
            before = m_age1.group(1).strip(" ,.-")

    before = before.strip(" ,.-")
    # '12 yas' gibi yaş metinleri bireysel sporcu değildir
    if re.fullmatch(r"\d+\s*ya[sş]", before, re.IGNORECASE):
        return "", None
    return before, dy


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    kulupler_by_norm = {}
    for k in conn.execute("SELECT id, kulup_adi FROM kulupler"):
        if k["kulup_adi"]:
            kulupler_by_norm[norm_tr(k["kulup_adi"])] = k["id"]

    # Temiz mevcut sporcular indeksi (kulüp-adlı olmayanlar)
    clean_sp_index = defaultdict(list)
    for r in conn.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular"):
        nm = r["sporcu_adi"] or ""
        if not nm or nm.startswith("Maskeli") or r["cinsiyet"] == "Takım" or CLUB_KW_RE.search(nm):
            continue
        clean_sp_index[norm_tr(nm)].append(dict(r))

    sp_rows = [
        r for r in conn.execute(
            "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular ORDER BY id"
        )
        if r["id"] not in SKIP_ATHLETE_IDS
        and r["sporcu_adi"]
        and not r["sporcu_adi"].startswith("Maskeli")
        and r["cinsiyet"] != "Takım"
        and CLUB_KW_RE.search(r["sporcu_adi"])
    ]

    counts = Counter()
    actions = []
    new_athletes = {}  # (norm_name, dy, cins) -> temp key

    for sp in sp_rows:
        sid = sp["id"]
        sname = sp["sporcu_adi"]
        sp_cins = sp["cinsiyet"]
        sp_dy = sp["dogum_yili"]
        sp_kulup = sp["birincil_kulup_id"] or kulupler_by_norm.get(norm_tr(sname))

        ys_rows = conn.execute(
            "SELECT id, kulup_id, cinsiyet, ham_satir FROM yaris_sonuclari WHERE sporcu_id = ?",
            (sid,),
        ).fetchall()

        transferred = 0
        for ys in ys_rows:
            ham = ys["ham_satir"] or ""
            extracted, dy_ham = extract_athlete_before_club(ham, sname) if ham.strip() else ("", None)
            if extracted and len(extracted.split()) >= 2 and not CLUB_KW_RE.search(extracted):
                clean_name = format_ad_soyad(extracted)
                eff_dy = dy_ham if len(ys_rows) > 1 else (dy_ham or sp_dy)
                eff_cins = sp_cins or ys["cinsiyet"]
                eff_kulup = ys["kulup_id"] or sp_kulup

                cands = [
                    c for c in clean_sp_index.get(norm_tr(clean_name), [])
                    if (eff_dy is None or c["dogum_yili"] is None or eff_dy == c["dogum_yili"])
                    and (not eff_cins or not c["cinsiyet"] or eff_cins.upper() == c["cinsiyet"].upper())
                ]
                if len(cands) == 1:
                    islem = "YARIS_SPORCU_AKTAR"
                    hedef = str(cands[0]["id"])
                else:
                    islem = "YENI_SPORCU_AKTAR"
                    nkey = (norm_tr(clean_name), eff_dy, eff_cins or "")
                    if nkey not in new_athletes:
                        new_athletes[nkey] = clean_name
                    hedef = clean_name

                counts[islem] += 1
                transferred += 1
                if len(actions) < 2000:
                    actions.append({
                        "sporcu_id": sid,
                        "ys_id": ys["id"],
                        "eski_sporcu_adi": sname,
                        "yeni_sporcu_adi": clean_name,
                        "dogum_yili": eff_dy or "",
                        "cinsiyet": eff_cins or "",
                        "kulup_id": eff_kulup or "",
                        "islem": islem,
                        "hedef": hedef,
                    })

        if transferred == len(ys_rows) and len(ys_rows) > 0:
            counts["SIL_SAHTE_KULUP_SPORCU"] += 1
        elif transferred == 0 and len(ys_rows) > 0:
            # Tamamı bayrak takımı / ham_satir boş -> Takım olarak işaretle
            counts["TAKIM_ISARETLE"] += 1
        elif transferred > 0:
            counts["KISMI_KALAN_TAKIM"] += 1

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_3_d_kulup_kaymasi_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "sporcu_id", "ys_id", "eski_sporcu_adi", "yeni_sporcu_adi",
                "dogum_yili", "cinsiyet", "kulup_id", "islem", "hedef",
            ],
        )
        w.writeheader()
        w.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Yeni olusacak tekil sporcu sayisi: {len(new_athletes)}")
    print("Islem ozeti:", dict(counts))
    print(f"Rapor (ilk {len(actions)} satir): {csv_path}")

    if args.apply:
        cur = conn.cursor()
        created_map = {}  # (norm_name, dy, cins) -> new sporcu_id
        try:
            for sp in sp_rows:
                sid = sp["id"]
                sname = sp["sporcu_adi"]
                sp_cins = sp["cinsiyet"]
                sp_dy = sp["dogum_yili"]
                sp_kulup = sp["birincil_kulup_id"] or kulupler_by_norm.get(norm_tr(sname))
                ys_rows = cur.execute(
                    "SELECT id, kulup_id, cinsiyet, ham_satir FROM yaris_sonuclari WHERE sporcu_id = ?",
                    (sid,),
                ).fetchall()

                transferred = 0
                for ys in ys_rows:
                    ham = ys["ham_satir"] or ""
                    extracted, dy_ham = extract_athlete_before_club(ham, sname) if ham.strip() else ("", None)
                    if extracted and len(extracted.split()) >= 2 and not CLUB_KW_RE.search(extracted):
                        clean_name = format_ad_soyad(extracted)
                        eff_dy = dy_ham if len(ys_rows) > 1 else (dy_ham or sp_dy)
                        eff_cins = sp_cins or ys["cinsiyet"]
                        eff_kulup = ys["kulup_id"] or sp_kulup

                        cands = [
                            c for c in clean_sp_index.get(norm_tr(clean_name), [])
                            if (eff_dy is None or c["dogum_yili"] is None or eff_dy == c["dogum_yili"])
                            and (not eff_cins or not c["cinsiyet"] or eff_cins.upper() == c["cinsiyet"].upper())
                        ]
                        if len(cands) == 1:
                            target_sid = cands[0]["id"]
                        else:
                            nkey = (norm_tr(clean_name), eff_dy, eff_cins or "")
                            if nkey not in created_map:
                                cur.execute(
                                    "INSERT INTO sporcular (sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id) VALUES (?, ?, ?, ?)",
                                    (clean_name, eff_dy, eff_cins, eff_kulup),
                                )
                                new_sid = cur.lastrowid
                                created_map[nkey] = new_sid
                                clean_sp_index[norm_tr(clean_name)].append({
                                    "id": new_sid,
                                    "sporcu_adi": clean_name,
                                    "dogum_yili": eff_dy,
                                    "cinsiyet": eff_cins,
                                })
                            target_sid = created_map[nkey]

                        cur.execute(
                            "UPDATE yaris_sonuclari SET sporcu_id = ?, kulup_id = COALESCE(kulup_id, ?) WHERE id = ?",
                            (target_sid, eff_kulup, ys["id"]),
                        )
                        transferred += 1

                if transferred == len(ys_rows) and len(ys_rows) > 0:
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcular WHERE id = ?", (sid,))
                elif transferred == 0 and len(ys_rows) > 0:
                    cur.execute(
                        "UPDATE sporcular SET cinsiyet = 'Takım', birincil_kulup_id = COALESCE(birincil_kulup_id, ?) WHERE id = ?",
                        (sp_kulup, sid),
                    )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
