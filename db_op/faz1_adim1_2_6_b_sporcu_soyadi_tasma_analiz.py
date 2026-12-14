"""Faz 1 - Adım 1.2.6.b (Dry-Run Analiz): Sporcu adı/soyadı taşması karışmış kulüp isimleri.

Takım kayıtlarını (cinsiyet='Takım') hariç tutar; kulübün TÜM sporcularının
adı/soyadıyla eşleşen (ys <= 10) veya bilinen kulüp adı öncesinde anlamsız/soyad
ön eki taşıyan kayıtları yüksek kesinlikle tespit eder.
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

FOLD = str.maketrans("İIĞÜŞÖÇığüşöç", "iigusocigusoc")

COMMON_CLUB_WORDS = {
    "spor", "kulubu", "kulup", "yuzme", "ihtisas", "genclik", "belediye", "belediyesi",
    "buyuksehir", "koleji", "okullari", "okulu", "ilkokulu", "ortaokulu", "lisesi",
    "anadolu", "ozel", "vakfi", "akademi", "olimpik", "deniz", "yildiz", "yildizlar",
    "turk", "turkiye", "istanbul", "ankara", "izmir", "bursa", "antalya", "adana",
    "mersin", "kocaeli", "konya", "giresun", "denizli", "hatay", "samsun", "trabzon",
    "kayseri", "eskisehir", "gaziantep", "mugla", "edirne", "tekirdag", "sakarya",
    "fatih", "mustafa", "kemal", "ataturk", "mehmet", "ahmet", "ali", "hasan",
    "huseyin", "ibrahim", "ismail", "osman", "yavuz", "selim", "sultan", "sehit",
    "gazi", "cumhuriyet", "istiklal", "zafer", "milli", "egitim", "gelistirme",
    "kartal", "atasehir", "kadikoy", "besiktas", "bakirkoy", "uskudar", "pendik",
    "halkali", "esensehir", "sanliurfa", "ortahisar", "nilufer", "osmangazi",
}

KNOWN_CLUB_INNER = re.compile(
    r'^(\S+(?:\s+\S+)?)\s+(ENKA|FENERBAHÇE|GALATASARAY|BİLFEN|PAMUKKALE|SELÇUK|DENİZKIZI|DENİZ YILDIZI|OLİMPİK|FERDİ|GÖLCÜK|TÜRK TELEKOM|TELEKOM|KINALIADA|RUMELİ|TSYD|AYSİ|DSİ|GSİM)\b',
    re.IGNORECASE,
)


def norm(s: str) -> str:
    return re.sub(r'[^a-z0-9\s]', ' ', s.translate(FOLD).lower()).strip()


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    cur = conn.cursor()

    cur.execute("""
        SELECT k.id, k.kulup_adi, k.il, COUNT(y.id) AS ys_cnt
        FROM kulupler k
        JOIN yaris_sonuclari y ON y.kulup_id = k.id
        GROUP BY k.id
        HAVING ys_cnt <= 15
        ORDER BY k.id
    """)
    clubs = cur.fetchall()

    findings = []
    for cid, name, il, ys_cnt in clubs:
        if "*" in name:
            continue
        words = name.split()
        if len(words) < 2:
            continue
        w0_norm = norm(words[0])

        cur.execute("""
            SELECT DISTINCT s.sporcu_adi, y.dosya_adi, y.ham_satir
            FROM yaris_sonuclari y
            JOIN sporcular s ON s.id = y.sporcu_id
            WHERE y.kulup_id = ? AND COALESCE(s.cinsiyet, '') != 'Takım'
        """, (cid,))
        sp_rows = cur.fetchall()
        if not sp_rows:
            continue

        reason = None
        # 1) İlk kelime (veya 4+ harfli prefixi) bağlı TÜM sporcuların ad/soyadında geçiyorsa
        if len(w0_norm) >= 3 and w0_norm not in COMMON_CLUB_WORDS:
            all_match = True
            for sp_name, _, _ in sp_rows:
                sp_tokens = [norm(t) for t in sp_name.split() if len(norm(t)) >= 3]
                if not any(w0_norm == tok or (len(w0_norm) >= 4 and tok.startswith(w0_norm)) for tok in sp_tokens):
                    all_match = False
                    break
            if all_match:
                reason = "TUM_SPORCU_ESLESME"

        # 2) Bilinen büyük kulüp adı içeride başlıyor ve öncesi genel kulüp/il kelimesi değil
        if not reason:
            m_inner = KNOWN_CLUB_INNER.match(name)
            if m_inner:
                first_tokens = [norm(t) for t in m_inner.group(1).split()]
                if first_tokens and not any(t in COMMON_CLUB_WORDS for t in first_tokens):
                    reason = "ICERIDE_BILINEN_KULUP"

        if reason:
            sample = sp_rows[0]
            findings.append((
                cid, name, reason, il or "", ys_cnt, len(sp_rows),
                sample[0], sample[1] or "", sample[2] or "",
            ))

    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_6_b_sporcu_soyadi_tasma_dry_run.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "kulup_adi", "tespit_nedeni", "il", "ys_cnt", "tekil_sporcu", "ornek_sporcu", "ornek_dosya", "ornek_ham_satir"])
        writer.writerows(findings)

    print(f"[DRY-RUN] Tespit edilen kulüp sayısı: {len(findings)}")
    for r in findings[:40]:
        print(f"  id={r[0]:6d} | {r[2]:21s} | ys={r[4]:2d} sp={r[5]:2d} | {r[1]!r} | sp={r[6]!r}")
    if len(findings) > 40:
        print(f"  ... ve {len(findings) - 40} kayıt daha (tamamı CSV'de).")
    print(f"[DRY-RUN] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
