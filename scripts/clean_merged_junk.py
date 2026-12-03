# -*- coding: utf-8 -*-
"""
clean_merged_junk.py
====================
database/yuzme_veritabani_merged.db içindeki çöp (parse artığı) kayıtları temizler:
1. Gerçek yüzme sonucu olmayan rekor/baraj/yaş-grubu/DQ-kuralı/başlık satırlarını
   yaris_sonuclari tablosundan siler.
2. 'yarış terk <Ad Soyad>' gibi ön-ek yapışmış sporcu adlarını temizler.
3. 1 sütun kaymış satırlarda (kulup_adi derece formatında ve sporcu_adi kulüp/Ferdi ise)
   ham_satir üzerinden gerçek sporcu ve kulübü kurtarmaya çalışır; kurtarılamayan
   sahte kulüp referanslarını NULL yapar.
4. Sadece rakam/noktalama veya saat/derece formatındaki sahte kulup_id referanslarını
   NULL yapar.
5. Hiçbir yaris_sonuclari satırı kalmayan çöp/yetim sporcular ve çöp/yetim kulüpleri
   temizler, sayaçları günceller ve integrity_check çalıştırır.
"""

import argparse
import re
import sqlite3
import sys
from pathlib import Path
from typing import Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

RE_JUNK_SPORCU = re.compile(
    r"^(?:metre|mt|ytr|yaş|yas|yaş\s*:|yas\s*:|yaş\s+kadin\s*:|yaş\s+erkek\s*:|"
    r"bayanlar|erkekler|kizlar|kızlar|rekorlar|katilim|katılım|toplam)$"
    r"|rekorlar|baraj|katilim|katılım|regleman|seçmes|secmes|şampiyona|sampiyona|"
    r"kupası|kupasi|müsabaka|musabaka|yüzücünün|yuzucunun|sinyalden|dokunmadan|"
    r"platformundan|sw\s*\d+\.\d+|\byaş\s+grubu\b|^yaş\b|^yas\b",
    re.I,
)

RE_TIME_OR_AGE_CLUB = re.compile(
    r"^(?:\d{1,2}:\d{2}(?:[.:]\d{2})?|\d{1,2}:|\d{1,3}\.\d{2})$"
)
RE_ONLY_DIGITS_PUNCT = re.compile(r"^[\d\W_]+$")

RE_SHIFTED_HAM = re.compile(
    r"^\s*\d{1,4}\.?\s+(?:\([A-Za-zÇĞIİÖŞÜçğıöşü]{1,4}\)\s+)?"
    r"([A-Za-zÇĞIİÖŞÜçğıöşü][A-Za-zÇĞIİÖŞÜçğıöşü\s\.\-\']{2,40}?)\s{2,}"
    r"(.+?)\s{2,}"
    r"(\d{1,2}:\d{2}\.\d{2}|\d{2}\.\d{2}|DSQ|DNS|DNF|DQ)\b",
    re.I,
)

RE_YARIS_TERK_PREFIX = re.compile(r"^\s*yar[ıi][şs]\s+terk\s+", re.I)


def is_junk_sporcu_name(name: Optional[str]) -> bool:
    s = (name or "").strip()
    if not s:
        return True
    if s.startswith("Maskeli"):
        return False
    return bool(RE_JUNK_SPORCU.search(s))


def is_junk_club_name(name: Optional[str]) -> bool:
    s = (name or "").strip()
    if not s:
        return True
    if RE_ONLY_DIGITS_PUNCT.match(s):
        return True
    if RE_TIME_OR_AGE_CLUB.match(s):
        return True
    if re.search(r"(?:REKORLAR|BARAJ|REGLEMAN|SW\s*\d+\.\d+|TÜRKİYE FİNALİ|YARIŞ\s+TERK)", s, re.I):
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    db_path = Path(args.db)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    # 1. Kesin çöp yaris_sonuclari satırları (sporcu_adi çöp olanlar; 'Ferdi' hariç - onu kurtarmayı deneyeceğiz)
    all_sp = cur.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular").fetchall()
    junk_sp_ids = set()
    ferdi_sp_ids = set()
    terk_sp_fixes = []

    for sid, name, dy, cins in all_sp:
        s = (name or "").strip()
        if s.lower() == "ferdi":
            ferdi_sp_ids.add(sid)
            continue
        if RE_YARIS_TERK_PREFIX.match(s):
            cleaned = RE_YARIS_TERK_PREFIX.sub("", s).strip()
            if cleaned and not is_junk_sporcu_name(cleaned):
                terk_sp_fixes.append((sid, s, cleaned))
                continue
        if is_junk_sporcu_name(s):
            junk_sp_ids.add(sid)

    # Ayrıca kulup_adi '18:', '16:', '17:', '15:' gibi yaş sınırı etiketi olanlar da baraj satırıdır
    age_colon_club_ids = {
        r[0]
        for r in cur.execute("SELECT id, kulup_adi FROM kulupler").fetchall()
        if r[1] and re.match(r"^\d{1,2}:$", r[1].strip())
    }

    junk_result_ids = set()
    if junk_sp_ids:
        q_marks = ",".join("?" * len(junk_sp_ids))
        for (yid,) in cur.execute(f"SELECT id FROM yaris_sonuclari WHERE sporcu_id IN ({q_marks})", tuple(junk_sp_ids)):
            junk_result_ids.add(yid)

    if age_colon_club_ids:
        q_marks = ",".join("?" * len(age_colon_club_ids))
        for (yid,) in cur.execute(f"SELECT id FROM yaris_sonuclari WHERE kulup_id IN ({q_marks})", tuple(age_colon_club_ids)):
            junk_result_ids.add(yid)

    # 'Ferdi' sporcu_id'li satırlar: ham_satir'dan gerçek sporcuyu bulamazsak silinecek çöp satırlardır
    ferdi_rows = []
    if ferdi_sp_ids:
        q_marks = ",".join("?" * len(ferdi_sp_ids))
        ferdi_rows = cur.execute(
            f"SELECT id, ham_satir, cinsiyet FROM yaris_sonuclari WHERE sporcu_id IN ({q_marks})",
            tuple(ferdi_sp_ids),
        ).fetchall()

    # Sahte kulüpler (sadece rakam/noktalama, saat/derece, çöp metin)
    all_kl = cur.execute("SELECT id, kulup_adi FROM kulupler").fetchall()
    junk_club_ids = {kid for kid, kname in all_kl if is_junk_club_name(kname)}

    # Sahte kulübe bağlı ama silinmeyecek sonuç satırları
    null_club_res_cnt = 0
    if junk_club_ids:
        q_marks = ",".join("?" * len(junk_club_ids))
        for (yid,) in cur.execute(f"SELECT id FROM yaris_sonuclari WHERE kulup_id IN ({q_marks})", tuple(junk_club_ids)):
            if yid not in junk_result_ids:
                null_club_res_cnt += 1

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  1. Silinecek cop sporcu kaydi (junk_sp_ids): {len(junk_sp_ids)}")
    print(f"  2. Yas-etiketi ('18:' vb.) kulup kaydi: {len(age_colon_club_ids)}")
    print(f"  3. Silinecek cop yaris_sonuclari satiri: {len(junk_result_ids)}")
    print(f"  4. 'Ferdi' sporcu_id'li satir (ham_satir kurtarma adayi): {len(ferdi_rows)}")
    print(f"  5. 'yaris terk' oneki temizlenecek sporcu: {len(terk_sp_fixes)}")
    print(f"  6. Toplam sahte kulup (rakam/saat/cop): {len(junk_club_ids)} (kulup_id=NULL yapilacak sonuc: {null_club_res_cnt})")

    if args.dry_run:
        conn.close()
        return 0

    # --- GERÇEK UYGULAMA ---
    # A. 'yarış terk ' ön-ekini temizle
    for sid, _, cleaned in terk_sp_fixes:
        cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (cleaned, sid))

    # B. 'Ferdi' sporcu_id'li satırları ham_satir'dan kurtar veya sil
    sp_lookup = {}
    for sid, sname, dy, cins in cur.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular").fetchall():
        if sname and not is_junk_sporcu_name(sname) and sname.strip().lower() != "ferdi":
            sp_lookup.setdefault(normalize_tr(sname), sid)

    rescued_ferdi = 0
    for yid, ham, cins in ferdi_rows:
        m = RE_SHIFTED_HAM.match(ham or "")
        if m:
            real_name = m.group(1).strip()
            real_sid = sp_lookup.get(normalize_tr(real_name))
            if real_sid is None:
                cur.execute(
                    "INSERT INTO sporcular (sporcu_adi, cinsiyet) VALUES (?, ?)",
                    (real_name, cins),
                )
                real_sid = cur.lastrowid
                sp_lookup[normalize_tr(real_name)] = real_sid
            cur.execute("UPDATE yaris_sonuclari SET sporcu_id = ?, kulup_id = NULL WHERE id = ?", (real_sid, yid))
            rescued_ferdi += 1
        else:
            junk_result_ids.add(yid)

    # C. Çöp yaris_sonuclari satırlarını sil (batch)
    junk_list = list(junk_result_ids)
    for i in range(0, len(junk_list), 900):
        chunk = junk_list[i : i + 900]
        q_marks = ",".join("?" * len(chunk))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({q_marks})", chunk)

    # D. Sahte kulüplere bağlı kalan sonuçlarda kulup_id = NULL yap
    junk_cl_list = list(junk_club_ids)
    for i in range(0, len(junk_cl_list), 900):
        chunk = junk_cl_list[i : i + 900]
        q_marks = ",".join("?" * len(chunk))
        cur.execute(f"UPDATE yaris_sonuclari SET kulup_id = NULL WHERE kulup_id IN ({q_marks})", chunk)

    # E. Sonucu kalmayan çöp/yetim sporcuları ve sahte/yetim kulüpleri sil
    cur.execute(
        "DELETE FROM sporcular WHERE id NOT IN (SELECT DISTINCT sporcu_id FROM yaris_sonuclari WHERE sporcu_id IS NOT NULL)"
    )
    deleted_orphan_sp = cur.rowcount

    cur.execute(
        "DELETE FROM kulupler WHERE id NOT IN (SELECT DISTINCT kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL)"
    )
    deleted_orphan_kl = cur.rowcount

    # F. Sayaçları güncelle
    cur.execute(
        """
        UPDATE sporcular SET
            toplam_yaris_sayisi = COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = sporcular.id), 0)
        """
    )
    cur.execute(
        """
        UPDATE kulupler SET
            toplam_yaris_sayisi = COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id), 0),
            toplam_sporcu_sayisi = COALESCE((SELECT COUNT(DISTINCT y.sporcu_id) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id), 0)
        """
    )

    conn.commit()
    ic = cur.execute("PRAGMA integrity_check").fetchall()
    totals = {
        "events": cur.execute("SELECT COUNT(*) FROM events").fetchone()[0],
        "yaris_sonuclari": cur.execute("SELECT COUNT(*) FROM yaris_sonuclari").fetchone()[0],
        "sporcular": cur.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0],
        "kulupler": cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0],
    }
    conn.close()

    print(f"  Kurtarilan 'Ferdi' satir: {rescued_ferdi}")
    print(f"  Silinen yetim/cop sporcu: {deleted_orphan_sp}")
    print(f"  Silinen yetim/sahte kulup: {deleted_orphan_kl}")
    print(f"  integrity_check: {ic}")
    print(f"  Final sayaclar: {totals}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
