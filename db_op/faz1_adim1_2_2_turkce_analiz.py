"""Faz 1 - Adım 1.2.2 (Salt-Okunur Analiz): Türkçe karakter, İ/I/ı/i, llkokulu ve casing analizi.

Veritabanını değiştirmez; alt kategorilerdeki kayıt sayılarını ve örneklerini raporlar.
"""
import re
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "yuzme_work.db"


def main():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    cur = conn.cursor()
    cur.execute("SELECT id, kulup_adi FROM kulupler ORDER BY id")
    rows = [(cid, name) for cid, name in cur.fetchall() if "*" not in name]
    conn.close()

    mojibake = []
    ll_typo = []
    all_upper = []
    all_lower = []
    bad_i_upper = []   # Başında 'I' olup Türkçe 'İ' olması gerekenler (Istanbul, Izmir, Ilkokulu, Itü, Idv vb.)
    bad_i_lower = []   # Başında 'ı' olup 'İ' veya 'I' olması gerekenler (ılker, ızmir vb.)

    BAD_I_WORDS = re.compile(
        r'\b(Istanbul\w*|Izmir\w*|Izmit\w*|Itü|Idv|Ilkokul\w*|Ilkogret\w*|Ilköğret\w*|Ilçe\w*|Il\b|Imkb\b|Inönü\w*|Inonu\w*|Ismet\w*|Ibrahim\w*|Ilhan\w*|Ilker\w*|Irem\w*|Ihsan\w*|Ileri\w*|Inegöl\w*|Inegol\w*|Iskenderun\w*|Iznik\w*|Işık\w*|Isik\w*|Istek\w*|Istiklal\w*|Ihlara\w*|Ihlas\w*|Ilyas\w*|Irfan\w*|Ipek\w*|Idil\w*|Ilgaz\w*|Ilgi\w*|Ilke\w*|Ilkim\w*)\b'
    )

    for cid, name in rows:
        if any(x in name for x in ["\ufffd", "Ã", "Å", "Ä"]):
            mojibake.append((cid, name))
        if re.search(r'\bll[ckkğoö]', name, re.IGNORECASE) or "llkokul" in name.lower():
            ll_typo.append((cid, name))
        letters = [c for c in name if c.isalpha()]
        if letters and all(c.isupper() for c in letters):
            all_upper.append((cid, name))
        elif letters and all(c.islower() for c in letters):
            all_lower.append((cid, name))
        if BAD_I_WORDS.search(name):
            bad_i_upper.append((cid, name))
        if re.search(r'(?:^|\s)ı[a-zçğıöşü]', name):
            bad_i_lower.append((cid, name))

    print(f"Toplam kulüp (* hariç): {len(rows)}")
    print(f"1) Mojibake (Ã, Å, Ä, \\ufffd): {len(mojibake)}")
    for r in mojibake[:10]: print("  ", r)

    print(f"\n2) 'llkokul' vb. l/İ karışıklığı: {len(ll_typo)}")
    for r in ll_typo[:15]: print("  ", r)

    print(f"\n3) Tamamı BÜYÜK harfli kulüp: {len(all_upper)}")
    for r in all_upper[:10]: print("  ", r)

    print(f"\n4) Tamamı küçük harfli kulüp: {len(all_lower)}")
    for r in all_lower[:10]: print("  ", r)

    print(f"\n5) Başında 'I' olup 'İ' olması gereken kelimeler (Istanbul, Izmir, Ilkokulu, Itü vb.): {len(bad_i_upper)}")
    for r in bad_i_upper[:15]: print("  ", r)

    print(f"\n6) Küçük 'ı' ile başlayan kelimeler (ılker vb.): {len(bad_i_lower)}")
    for r in bad_i_lower[:10]: print("  ", r)


if __name__ == "__main__":
    main()
