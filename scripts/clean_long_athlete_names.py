# -*- coding: utf-8 -*-
"""
clean_long_athlete_names.py
===========================
yuzme_veritabani_merged.db içindeki uzun/bozuk sporcu adlarını temizler ve kurtarır:
1. Tamamen DQ kural cümlesi olan (sporcu adı içermeyen) sahte sporcuların
   yaris_sonuclari satırlarını ve sporcu kayıtlarını siler.
2. Sporcu adı + DQ kuralı yapışmış kayıtlardan gerçek sporcu adını ayırır,
   DQ metnini yaris_sonuclari.uyari_notu alanına taşır.
3. Sporcu adı + Kulüp adı yapışmış OCR satırlarında ('Ad SOYAD Kulüp Adı')
   sporcu adını ayırır; mevcut sporcu/kulüp kayıtlarına bağlar.
4. Çift yazılmış (tekrarlı) uzun isim/kulüp metinlerini tekilleştirir.
"""

import argparse
import re
import sqlite3
import sys
from pathlib import Path
from typing import Dict, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

RE_PURE_DQ = re.compile(
    r"^(?:sporcu|yüzücü|yuzucu|yüzücünün|yuzucunun|sırt\s*üstü|sirt\s*ustu|"
    r"serbest\s+stil|kelebek\s+stil|kurbağalama|dönüş\s+için|bitiriş|çıkış|"
    r"bayrak\s+takım|doktor\s+tarafından|15\s*m\s+işaretinde)\b",
    re.I,
)

RE_TRAILING_DQ = re.compile(
    r"^(.+?)\s+(?:Ferdi\s+)?("
    r"(?:dönüşü|donusu)\s+başlatmak\b.*|"
    r"serbest\s+stil\s+bölümünde\b.*|"
    r"(?:yüzücü|yuzucu)\s+çıkış\s+sinyalinden\b.*|"
    r"vuruşundan\s+önce\b.*|"
    r"bozduğundan\b.*|"
    r"ayak\s+vuruşu\b.*|"
    r"duvardan\s+ayrıldıktan\b.*"
    r")$",
    re.I,
)

RE_PREFIX_DQ_ATHLETE = re.compile(
    r"^(15\s*M\s+İşaretinde\s+Veya\s+Öncesinde\s+.+?)\s+([A-ZÇĞIİÖŞÜ][a-zçğıöşü]+(?:\s+[A-ZÇĞIİÖŞÜ][a-zçğıöşü]+)*\s+[A-ZÇĞIİÖŞÜ]{2,})$"
)

# Ad [İkinciAd] SOYAD (en az 2 büyük harf, Türkçe dahil) + Kulüp Adı
RE_ATHLETE_PLUS_CLUB = re.compile(
    r"^([A-ZÇĞIİÖŞÜ][a-zçğıöşüA-ZÇĞIİÖŞÜ\.\'\-]+(?:\s+[A-ZÇĞIİÖŞÜ][a-zçğıöşüA-ZÇĞIİÖŞÜ\.\'\-]+){0,2}\s+"
    r"[A-ZÇĞIİÖŞÜ]{3,}(?:\s+[A-ZÇĞIİÖŞÜ]{3,})?)\s+"
    r"([A-ZÇĞIİÖŞÜ][a-zçğıöşüA-ZÇĞIİÖŞÜ0-9\.\'\-\s]+(?:Kulub|Kulüb|Kuli|Kulu|Spor|Kolej|Ortaok|Lise|Okul|Belediye|Universite|Üniversite|Genclik|Gençlik|Yuzme|Yüzme|Atletik|Vakf|Akademi|Derne).*)$"
)

RE_CLUB_WORD = re.compile(
    r"\b(?:kulübü|kulubu|kulub|kulubi|kuli|kulu|belediyesi|belediyespor|üniversitesi|universitesi|müdürlüğü|mudurlugu|okulları|okullari|ortaokulu|lisesi|koleji|vakfı|vakfi)\b",
    re.I,
)


def deduplicate_repeated_phrase(s: str) -> str:
    words = s.split()
    if len(words) >= 6:
        # İlk 3 kelimenin tekrarını ara
        prefix = [w.lower()[:4] for w in words[:3]]
        for idx in range(3, len(words) - 2):
            cand = [w.lower()[:4] for w in words[idx : idx + 3]]
            if cand == prefix:
                # Daha uzun olan yarımı seç (genelde ikincisi tam, ilki kesik olabiliyor)
                first_half = " ".join(words[:idx])
                second_half = " ".join(words[idx:])
                return second_half if len(second_half) >= len(first_half) else first_half
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    # Mevcut temiz sporcu & kulüp indeksleri
    sp_by_norm: Dict[str, int] = {}
    for sid, sname in cur.execute("SELECT id, sporcu_adi FROM sporcular").fetchall():
        if sname and len(sname) <= 35 and not sname.startswith("Maskeli"):
            sp_by_norm.setdefault(normalize_tr(sname), sid)

    kl_by_norm: Dict[str, int] = {}
    for kid, kname in cur.execute("SELECT id, kulup_adi FROM kulupler").fetchall():
        if kname:
            kl_by_norm.setdefault(normalize_tr(kname), kid)

    long_rows = cur.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet
        FROM sporcular
        WHERE LENGTH(sporcu_adi) > 35
          AND sporcu_adi NOT LIKE 'Maskeli sporcu%'
        """
    ).fetchall()

    # Ayrıca 35 karakterden kısa ama BOZDUĞUNDAN / Vuruşundan Önce içerenler
    extra_dq_rows = cur.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet
        FROM sporcular
        WHERE LENGTH(sporcu_adi) <= 35
          AND (sporcu_adi LIKE '%BOZDUĞUNDAN%' OR sporcu_adi LIKE '%Vuruşundan Önce%')
        """
    ).fetchall()

    targets = list({r[0]: r for r in (long_rows + extra_dq_rows)}.values())

    pure_dq_ids = []
    dq_splits = []       # (sid, old_name, new_name, dq_note)
    club_splits = []     # (sid, old_name, new_athlete, club_name)
    dedup_renames = []   # (sid, old_name, new_name)

    for sid, sname, dy, cins in targets:
        s = sname.strip()

        # 1. Başına DQ yapışmış sporcu (15 M İşaretinde ... Arda AKTAŞ)
        m_pre = RE_PREFIX_DQ_ATHLETE.match(s)
        if m_pre:
            dq_splits.append((sid, s, m_pre.group(2).strip(), m_pre.group(1).strip()))
            continue

        # 2. Tamamen DQ cümlesi
        if RE_PURE_DQ.match(s):
            pure_dq_ids.append((sid, s))
            continue

        # 3. Sporcu + DQ metni
        m_dq = RE_TRAILING_DQ.match(s)
        if m_dq:
            ath = m_dq.group(1).strip()
            note = m_dq.group(2).strip()
            if ath and len(ath.split()) <= 5 and not RE_CLUB_WORD.search(ath):
                dq_splits.append((sid, s, ath, note))
                continue

        # 4. Sporcu + Kulüp yapışması (Ad SOYAD Kulüp...)
        if not RE_CLUB_WORD.search(s.split()[0]):
            m_ac = RE_ATHLETE_PLUS_CLUB.match(s)
            if m_ac:
                ath = m_ac.group(1).strip()
                clb = m_ac.group(2).strip()
                if not RE_CLUB_WORD.search(ath) and 2 <= len(ath.split()) <= 4:
                    club_splits.append((sid, s, ath, clb))
                    continue

        # 5. Çift yazılmış tekrar (Kulüp veya uzun isim iki kez yazılmış)
        deduped = deduplicate_repeated_phrase(s)
        if deduped != s:
            dedup_renames.append((sid, s, deduped))

    print(f"[DRY-RUN={args.dry_run}] Hedef uzun/DQ kayit: {len(targets)}")
    print(f"  1. Tamamen DQ cumlesi (silinecek): {len(pure_dq_ids)}")
    for sid, s in pure_dq_ids[:5]:
        print(f"     [{sid}] {s!r}")
    print(f"  2. Sporcu + DQ ayrilacak: {len(dq_splits)}")
    for sid, os_, ns, nt in dq_splits[:5]:
        print(f"     [{sid}] {os_!r} -> {ns!r} (not: {nt[:30]}...)")
    print(f"  3. Sporcu + Kulup ayrilacak: {len(club_splits)}")
    for sid, os_, ath, clb in club_splits[:5]:
        print(f"     [{sid}] {os_!r} -> sporcu={ath!r}, kulup={clb!r}")
    print(f"  4. Cift yazilmis metin tekillestirilecek: {len(dedup_renames)}")
    for sid, os_, ns in dedup_renames[:5]:
        print(f"     [{sid}] {os_!r} -> {ns!r}")

    if args.dry_run:
        conn.close()
        return 0

    # --- GERÇEK UYGULAMA ---
    # 1. Tamamen DQ cümlesi olanların yarış sonuçlarını ve sporcusunu sil
    if pure_dq_ids:
        id_list = [sid for sid, _ in pure_dq_ids]
        for i in range(0, len(id_list), 900):
            chunk = id_list[i : i + 900]
            qm = ",".join("?" * len(chunk))
            cur.execute(f"DELETE FROM yaris_sonuclari WHERE sporcu_id IN ({qm})", chunk)
            cur.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id IN ({qm})", chunk)
            cur.execute(f"DELETE FROM sporcular WHERE id IN ({qm})", chunk)

    # 2. Sporcu + DQ ayrımı
    for sid, _, ath, note in dq_splits:
        cur.execute(
            "UPDATE yaris_sonuclari SET uyari_notu = COALESCE(NULLIF(uyari_notu, ''), ?) WHERE sporcu_id = ?",
            (note, sid),
        )
        cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (ath, sid))

    # 3. Sporcu + Kulüp ayrımı
    for sid, _, ath, clb in club_splits:
        kid = kl_by_norm.get(normalize_tr(clb))
        if kid is not None:
            cur.execute(
                "UPDATE yaris_sonuclari SET kulup_id = COALESCE(kulup_id, ?) WHERE sporcu_id = ?",
                (kid, sid),
            )
        cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (ath, sid))

    # 4. Çift yazılmış metinleri güncelle
    for sid, _, ns in dedup_renames:
        cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (ns, sid))

    conn.commit()
    conn.close()
    print("[OK] Uzun/DQ isim temizligi tamamlandi.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
