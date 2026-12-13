"""Faz 1 - Adım 1.1 & 1.2.1: Salt-Okunur (Read-Only) Analiz Betiği.

kulupler.id referanssız kayıtları ve kulup_adi üzerindeki gürültü, tırnak,
parantez ön/son ekleri ile çöp kayıtları analiz eder. Veritabanını değiştirmez.
"""
import sqlite3
import re
from pathlib import Path

DB_PATH = Path(__file__).parent / "yuzme_work.db"


def main():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    cur = conn.cursor()

    print("=" * 70)
    print("1.1. REFERANSSIZ VE 0 YARIŞLI KULÜPLER ANALİZİ")
    print("=" * 70)

    cur.execute("""
        SELECT k.id, k.kulup_adi, k.okul_mu, k.il, k.toplam_yaris_sayisi,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt,
               CASE WHEN COALESCE(k.adres, k.telefon, k.web_sitesi, k.instagram, k.facebook, k.google_maps_url) IS NOT NULL THEN 1 ELSE 0 END AS has_contact
        FROM kulupler k
    """)
    rows = cur.fetchall()

    unref = [r for r in rows if r[5] == 0 and r[6] == 0 and r[7] == 0]
    zero_ys = [r for r in rows if r[5] == 0 and not (r[5] == 0 and r[6] == 0 and r[7] == 0)]

    print(f"Toplam kulüp: {len(rows)}")
    print(f"Hiçbir tabloda referansı olmayan kulüp: {len(unref)}")
    for r in unref:
        print(f"  id={r[0]:6d} | ad={r[1]!r} | okul={r[2]} | il={r[3]} | iletisim={r[8]}")

    print(f"\nyaris_sonuclari=0 ama sporcular/tarihce referansı olan kulüp: {len(zero_ys)}")
    for r in zero_ys[:15]:
        print(f"  id={r[0]:6d} | ys={r[5]} sp={r[6]} tr={r[7]} | ad={r[1]!r}")

    print("\n" + "=" * 70)
    print("1.2.1. KULUP_ADI GÜRÜLTÜ, TIRNAK, PARANTEZ EKLERİ VE ÇÖP KAYITLAR")
    print("=" * 70)

    cur.execute("SELECT id, kulup_adi FROM kulupler ORDER BY id")
    all_clubs = cur.fetchall()
    existing_names = {r[1]: r[0] for r in all_clubs}

    # Kategoriler
    quote_issues = []
    leading_punct = []
    tk_prefix = []
    trailing_group_suffix = []
    leading_group_prefix = []
    short_or_garbage = []

    for cid, name in all_clubs:
        s = name.strip()
        if '"' in s or "'" in s:
            # Sadece başta/sonda tırnak veya tırnak artığı olanları kontrol edelim
            if s.startswith(('"', "'")) or s.endswith(('"', "'")) or s.count('"') % 2 == 1:
                quote_issues.append((cid, name))
        if re.match(r'^[\)\]\}\*\-\.,:;!?\s]+', s) and not s.startswith('('):
            leading_punct.append((cid, name))
        if re.match(r'^\(\s*TK\s*\)', s, re.IGNORECASE):
            tk_prefix.append((cid, name))
        elif re.match(r'^\([A-Za-z0-9]{1,2}\)\s*', s):
            leading_group_prefix.append((cid, name))
        if re.search(r'\s*\([EKABCDekabcd]\)\s*$', s):
            trailing_group_suffix.append((cid, name))
        alnum_len = len(re.sub(r'[^0-9A-Za-zÇĞİÖŞÜçğıöşü]', '', s))
        if alnum_len <= 3 or re.search(r'[\*\?\!\@\#\$\%\^\&\=\+\<\>~`_;]', s):
            short_or_garbage.append((cid, name))

    print(f"Tırnak artığı içerenler (baş/son/tek tırnak): {len(quote_issues)}")
    for r in quote_issues[:15]:
        print("  ", r)

    print(f"\nBaşında gürültü noktalama olanlar: {len(leading_punct)}")
    for r in leading_punct[:15]:
        print("  ", r)

    print(f"\n'( TK )' ön eki olanlar: {len(tk_prefix)}")
    for r in tk_prefix[:15]:
        print("  ", r)

    print(f"\n'(A)/(B)/...' grup ön eki olanlar: {len(leading_group_prefix)}")
    for r in leading_group_prefix[:15]:
        print("  ", r)

    print(f"\n'(E)/(K)/(A)...' son eki olanlar: {len(trailing_group_suffix)}")
    for r in trailing_group_suffix[:15]:
        print("  ", r)

    print(f"\nÇok kısa (<=3 alfanümerik) veya garip sembollü (*, ?, ; vb.): {len(short_or_garbage)}")
    for cid, name in short_or_garbage[:25]:
        cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id = ?", (cid,))
        ycnt = cur.fetchone()[0]
        cur.execute("SELECT dosya_adi, ham_satir FROM yaris_sonuclari WHERE kulup_id = ? LIMIT 1", (cid,))
        sample = cur.fetchone()
        print(f"  id={cid:6d} | ys={ycnt:4d} | ad={name!r} | ornek={sample}")

    conn.close()


if __name__ == "__main__":
    main()
