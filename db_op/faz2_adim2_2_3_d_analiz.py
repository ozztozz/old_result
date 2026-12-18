# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.3.d (Analiz): sporcu_adi Kulüp/Okul İçeren 1.645 Kaydın ham_satir Taraması (Salt-Okunur)

Her yaris_sonuclari satırını ham_satir üzerinden sınıflandırır:
1. BAYRAK_TAKIMI: ham_satir içinde kulüp/okul adı tekrar ediyor veya 'bayrak'/'takım' vb. (bireysel sporcu yok).
2. SPORCU_KURTARILABILIR: ham_satir başından (sıra no + opsiyonel (Fd)/(Td) sonrası) bireysel sporcu adı ayrıştırılabiliyor.
3. HAM_SATIR_BOS: ham_satir NULL/boş.
4. BELIRSIZ: Diğerleri.
"""
import csv
import re
import sqlite3
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_PATH = BASE_DIR / "raporlar" / "faz2_adim2_2_3_d_analiz.csv"

CLUB_KW_RE = re.compile(
    r"(?:\bOKULLARI|\bORTAOKUL|\bİLKOKUL|\bILKOKUL|\bLLKOKUL|\bLİSESİ|\bLİSE\b|\bLISESI|"
    r"KULÜB|KULUB|\bSPOR\b|\bSPORLARI\b|KOLEJ|ÜNİVERSİTE|UNIVERSITE|BELEDİYE|BELEDIYE|"
    r"GENÇLİK|GENCLIK|SWIM\s*TEAM|SWIMMING)",
    re.IGNORECASE,
)

# ham_satir başındaki sıra no ve (Fd)/(Td)/(A) gibi etiketleri temizle
LEAD_NOISE_RE = re.compile(r"^\s*(?:td\.\s*)?(?:\d+\.?\s*)?(?:\((?:Fd|Td|Tk|A|B|E|K)\)\s*)*", re.IGNORECASE)
# Derece/saat başlangıcı (34.03, 1:18.36, DSQ, DNF, DNS)
TIME_START_RE = re.compile(r"\s+(?:\d{1,2}:)?\d{1,2}\.\d{2}\b|\s+(?:DSQ|DNF|DNS|DQ)\b")


def extract_athlete_before_club(ham: str, club_name: str) -> tuple[str, str | None]:
    """ham_satir başından kulüp adı başlamadan önceki sporcu adını ve opsiyonel 2-haneli yaşı ayırır."""
    s = LEAD_NOISE_RE.sub("", ham).strip()
    # Eğer kulüp adı ham_satir içinde geçiyorsa öncesini al
    # Önce tam eşleşme veya ilk 2 kelimesiyle ara
    ctoks = [t for t in club_name.split() if len(t) >= 3]
    cut_idx = None
    low_s = s.lower()
    if club_name.lower() in low_s:
        cut_idx = low_s.index(club_name.lower())
    elif len(ctoks) >= 2:
        prefix = f"{ctoks[0]} {ctoks[1]}".lower()
        if prefix in low_s:
            cut_idx = low_s.index(prefix)
    if cut_idx is None:
        m_kw = CLUB_KW_RE.search(s)
        if m_kw:
            # Kulüp adının başladığı kelime sınırına geri git (en fazla 3 kelime geri)
            before = s[: m_kw.start()].rstrip()
            # Eğer before boşsa bu satır kulüp adıyla başlıyordur
            if not before:
                return "", None
    else:
        before = s[:cut_idx].strip()
        if not before:
            return "", None

    if cut_idx is None:
        return "", None

    # Zaman/derece sızmışsa kes
    before = TIME_START_RE.split(before)[0].strip()
    # Sondaki 2 haneli doğum yılı veya tek haneli yaş (ör. GÜLÖKSÜZ14, ALTIPARMAK9)
    yas_2d = None
    m_age = re.search(r"^(.*?)(?:\s+|(?<=[A-Za-zÇĞİÖŞÜçğıöşü]))(\d{1,2})$", before)
    if m_age:
        before = m_age.group(1).strip(" ,.-")
        yas_2d = m_age.group(2)
    before = before.strip(" ,.-")
    return before, yas_2d


def main():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    sp_rows = [
        r for r in conn.execute(
            "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular ORDER BY id"
        )
        if r["sporcu_adi"]
        and not r["sporcu_adi"].startswith("Maskeli")
        and r["cinsiyet"] != "Takım"
        and CLUB_KW_RE.search(r["sporcu_adi"])
    ]

    counts = Counter()
    samples = []
    for sp in sp_rows:
        sid = sp["id"]
        sname = sp["sporcu_adi"]
        ys_rows = conn.execute(
            "SELECT id, kulup_id, ham_satir FROM yaris_sonuclari WHERE sporcu_id = ?",
            (sid,),
        ).fetchall()
        for ys in ys_rows:
            ham = ys["ham_satir"] or ""
            if not ham.strip():
                counts["HAM_SATIR_BOS"] += 1
                cat = "HAM_SATIR_BOS"
                extracted, age = "", ""
            else:
                extracted, age = extract_athlete_before_club(ham, sname)
                if extracted and len(extracted.split()) >= 2 and not CLUB_KW_RE.search(extracted):
                    counts["SPORCU_KURTARILABILIR"] += 1
                    cat = "SPORCU_KURTARILABILIR"
                elif sname.lower() in ham.lower() and not extracted:
                    counts["BAYRAK_TAKIMI"] += 1
                    cat = "BAYRAK_TAKIMI"
                else:
                    counts["BELIRSIZ"] += 1
                    cat = "BELIRSIZ"
            if len(samples) < 300:
                samples.append({
                    "sporcu_id": sid,
                    "ys_id": ys["id"],
                    "mevcut_sporcu_adi": sname,
                    "kategori": cat,
                    "cikarilan_ad": extracted,
                    "yas_eki": age or "",
                    "ham_satir": ham[:140],
                })

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT_PATH, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["sporcu_id", "ys_id", "mevcut_sporcu_adi", "kategori", "cikarilan_ad", "yas_eki", "ham_satir"],
        )
        w.writeheader()
        w.writerows(samples)

    print(f"Taranan sporcu: {len(sp_rows)}, Toplam yaris_sonuclari: {sum(counts.values())}")
    print("Dagilim:", dict(counts))
    print(f"Ornek rapor (ilk 300): {REPORT_PATH}")
    conn.close()


if __name__ == "__main__":
    main()
