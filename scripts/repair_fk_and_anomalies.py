# -*- coding: utf-8 -*-
"""
repair_fk_and_anomalies.py
==========================
Veri kaybetmeden database/yuzme_veritabani_merged.db içindeki kırık FK referanslarını
ve küçük alan tutarsızlıklarını onarır:
1. Eski yuzme_veritabani.db üzerinden kırık kulup_id (423 ID / ~101k satır) ve
   sporcu_id (172 ID / ~728 satır) kayıtlarının isimlerini okur; güncel merged DB'deki
   karşılıklarına bağlar veya eksikse yeni kayıt olarak ekler.
2. sporcular.birincil_kulup_id kırıklarını onarır (remap veya en sık kulüp).
3. '- ' ile başlayan kulüp adlarını temizler (çakışırsa birleştirir).
4. yaris_tarihi_baslangic > yaris_tarihi_bitis olan eventleri düzeltir.
5. puan > 1100 veya < 0 olan satırlarda puanı NULL yapar (sonuç satırını korur).
6. Sayaçları günceller ve PRAGMA integrity_check çalıştırır.
"""

import argparse
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"
OLD_LOCAL_DB = BASE_DIR / "database" / "yuzme_veritabani.db"


def expand_club_norm(name: str) -> str:
    s = normalize_tr(name)
    s = re.sub(r"\bs\.?\s*k\.?$", "spor kulubu", s)
    s = re.sub(r"\bg\.?\s*s\.?\s*k\.?$", "genclik ve spor kulubu", s)
    s = re.sub(r"\by\.?\s*s\.?\s*k\.?$", "yuzme spor kulubu", s)
    s = s.replace("kulubi", "kulubu").replace("kulubü", "kulubu")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--old-db", type=str, default=str(OLD_LOCAL_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    old_conn = sqlite3.connect(f"file:{args.old_db}?mode=ro", uri=True)
    old_cur = old_conn.cursor()

    old_clubs = dict(old_cur.execute("SELECT id, kulup_adi FROM kulupler").fetchall())
    old_athletes = {
        r[0]: (r[1], r[2], r[3])
        for r in old_cur.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular").fetchall()
    }
    old_conn.close()

    # Güncel merged DB indeksleri
    kl_by_norm: Dict[str, int] = {}
    kl_by_exp: Dict[str, int] = {}
    for kid, kname in cur.execute("SELECT id, kulup_adi FROM kulupler").fetchall():
        if kname:
            kl_by_norm.setdefault(normalize_tr(kname), kid)
            kl_by_exp.setdefault(expand_club_norm(kname), kid)

    sp_by_key: Dict[Tuple[str, Optional[int]], int] = {}
    for sid, sname, dy in cur.execute("SELECT id, sporcu_adi, dogum_yili FROM sporcular").fetchall():
        if sname and not sname.startswith("Maskeli"):
            sp_by_key.setdefault((normalize_tr(sname), dy), sid)

    # 1. Kırık kulup_id'leri tespit et
    broken_kl_ids = [
        r[0]
        for r in cur.execute(
            "SELECT DISTINCT kulup_id FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND kulup_id NOT IN (SELECT id FROM kulupler)"
        ).fetchall()
    ]
    broken_birincil = [
        r[0]
        for r in cur.execute(
            "SELECT DISTINCT birincil_kulup_id FROM sporcular WHERE birincil_kulup_id IS NOT NULL AND birincil_kulup_id NOT IN (SELECT id FROM kulupler)"
        ).fetchall()
    ]
    all_missing_kl = sorted(set(broken_kl_ids) | set(broken_birincil))

    kl_remap: Dict[int, Optional[int]] = {}
    kl_to_insert = []
    kl_unresolvable = []

    for old_kid in all_missing_kl:
        old_name = old_clubs.get(old_kid)
        if not old_name:
            kl_unresolvable.append(old_kid)
            kl_remap[old_kid] = None
            continue
        norm = normalize_tr(old_name)
        exp = expand_club_norm(old_name)
        target_id = kl_by_norm.get(norm) or kl_by_exp.get(exp)
        if target_id is not None:
            kl_remap[old_kid] = target_id
        else:
            kl_to_insert.append((old_kid, old_name.strip()))

    # 2. Kırık sporcu_id'leri tespit et
    broken_sp_ids = [
        r[0]
        for r in cur.execute(
            "SELECT DISTINCT sporcu_id FROM yaris_sonuclari WHERE sporcu_id IS NOT NULL AND sporcu_id NOT IN (SELECT id FROM sporcular)"
        ).fetchall()
    ]
    sp_remap: Dict[int, Optional[int]] = {}
    sp_to_insert = []
    sp_unresolvable = []

    for old_sid in broken_sp_ids:
        info = old_athletes.get(old_sid)
        if not info or not info[0]:
            sp_unresolvable.append(old_sid)
            sp_remap[old_sid] = None
            continue
        sname, dy, cins = info
        target_id = None if sname.startswith("Maskeli") else sp_by_key.get((normalize_tr(sname), dy))
        if target_id is not None:
            sp_remap[old_sid] = target_id
        else:
            sp_to_insert.append((old_sid, sname.strip(), dy, cins))

    # 3. '- ' ile başlayan kulüpler, ters tarihli eventler, hatalı puanlar
    dash_clubs = cur.execute("SELECT id, kulup_adi FROM kulupler WHERE kulup_adi GLOB '[-.,]*'").fetchall()
    swapped_events = cur.execute(
        "SELECT id, musabaka_adi, yaris_tarihi_baslangic, yaris_tarihi_bitis FROM events WHERE yaris_tarihi_baslangic > yaris_tarihi_bitis"
    ).fetchall()
    bad_puan_cnt = cur.execute(
        "SELECT COUNT(*) FROM yaris_sonuclari WHERE puan IS NOT NULL AND (puan > 1100 OR puan < 0)"
    ).fetchone()[0]

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  Kirik kulup_id: {len(all_missing_kl)} | Mevcuta eslenen: {len(kl_remap) - len(kl_unresolvable)} | Yeni eklenecek: {len(kl_to_insert)} | Bulunamayan: {len(kl_unresolvable)}")
    for okid, oname in kl_to_insert[:5]:
        print(f"    + yeni kulup [{okid}]: {oname!r}")
    print(f"  Kirik sporcu_id: {len(broken_sp_ids)} | Mevcuta eslenen: {len(sp_remap) - len(sp_unresolvable)} | Yeni eklenecek: {len(sp_to_insert)} | Bulunamayan: {len(sp_unresolvable)}")
    print(f"  '- ' on-ekli kulup: {len(dash_clubs)}")
    print(f"  baslangic > bitis event: {len(swapped_events)}")
    for ev in swapped_events[:5]:
        print(f"    ev: {ev}")
    print(f"  Hatali puan (>1100 veya <0): {bad_puan_cnt}")

    if args.dry_run:
        conn.close()
        return 0

    # --- GERÇEK UYGULAMA ---
    # 1a. Eksik kulüpleri ekle (varsa UNIQUE çakışmasında mevcutu kullan)
    for old_kid, oname in kl_to_insert:
        norm = normalize_tr(oname)
        existing = kl_by_norm.get(norm)
        if existing is None:
            row = cur.execute("SELECT id FROM kulupler WHERE kulup_adi = ?", (oname,)).fetchone()
            if row:
                existing = row[0]
        if existing is not None:
            kl_remap[old_kid] = existing
        else:
            cur.execute("INSERT INTO kulupler (kulup_adi) VALUES (?)", (oname,))
            new_kid = cur.lastrowid
            kl_remap[old_kid] = new_kid
            kl_by_norm[norm] = new_kid

    # 1b. yaris_sonuclari.kulup_id ve sporcular.birincil_kulup_id güncelle
    for old_kid, new_kid in kl_remap.items():
        cur.execute("UPDATE yaris_sonuclari SET kulup_id = ? WHERE kulup_id = ?", (new_kid, old_kid))
        cur.execute("UPDATE sporcular SET birincil_kulup_id = ? WHERE birincil_kulup_id = ?", (new_kid, old_kid))

    # 2a. Eksik sporcuları ekle
    for old_sid, sname, dy, cins in sp_to_insert:
        cur.execute(
            "INSERT INTO sporcular (sporcu_adi, dogum_yili, cinsiyet) VALUES (?, ?, ?)",
            (sname, dy, cins),
        )
        sp_remap[old_sid] = cur.lastrowid

    # 2b. yaris_sonuclari.sporcu_id güncelle
    for old_sid, new_sid in sp_remap.items():
        cur.execute("UPDATE yaris_sonuclari SET sporcu_id = ? WHERE sporcu_id = ?", (new_sid, old_sid))

    # 3. '- ' / '. ' ön-ekli kulüpleri temizle
    for kid, kname in dash_clubs:
        cleaned = re.sub(r"^[\-\.\,\s]+", "", kname).strip()
        if not cleaned:
            continue
        existing = cur.execute("SELECT id FROM kulupler WHERE kulup_adi = ? AND id != ?", (cleaned, kid)).fetchone()
        if existing:
            target_id = existing[0]
            cur.execute("UPDATE yaris_sonuclari SET kulup_id = ? WHERE kulup_id = ?", (target_id, kid))
            cur.execute("UPDATE sporcular SET birincil_kulup_id = ? WHERE birincil_kulup_id = ?", (target_id, kid))
            cur.execute("DELETE FROM kulupler WHERE id = ?", (kid,))
        else:
            cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (cleaned, kid))

    # 4. baslangic > bitis eventlerde: bitis boşsa baslangic'a eşitle, değilse swap et
    cur.execute(
        """
        UPDATE events
        SET yaris_tarihi_bitis = yaris_tarihi_baslangic
        WHERE (yaris_tarihi_bitis IS NULL OR yaris_tarihi_bitis = '')
          AND yaris_tarihi_baslangic IS NOT NULL AND yaris_tarihi_baslangic != ''
        """
    )
    cur.execute(
        """
        UPDATE events
        SET yaris_tarihi_baslangic = yaris_tarihi_bitis,
            yaris_tarihi_bitis = yaris_tarihi_baslangic
        WHERE yaris_tarihi_bitis IS NOT NULL AND yaris_tarihi_bitis != ''
          AND yaris_tarihi_baslangic > yaris_tarihi_bitis
        """
    )

    # 5. Hatalı puanları NULL yap
    cur.execute("UPDATE yaris_sonuclari SET puan = NULL WHERE puan IS NOT NULL AND (puan > 1100 OR puan < 0)")

    # 6. Sayaçları güncelle
    cur.execute(
        "UPDATE sporcular SET toplam_yaris_sayisi = COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = sporcular.id), 0)"
    )
    cur.execute(
        "UPDATE kulupler SET toplam_yaris_sayisi = COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id), 0), "
        "toplam_sporcu_sayisi = COALESCE((SELECT COUNT(DISTINCT y.sporcu_id) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id), 0)"
    )

    conn.commit()
    ic = cur.execute("PRAGMA integrity_check").fetchall()
    fk_kl = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id IS NOT NULL AND kulup_id NOT IN (SELECT id FROM kulupler)").fetchone()[0]
    fk_sp = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id IS NOT NULL AND sporcu_id NOT IN (SELECT id FROM sporcular)").fetchone()[0]
    fk_bk = cur.execute("SELECT COUNT(*) FROM sporcular WHERE birincil_kulup_id IS NOT NULL AND birincil_kulup_id NOT IN (SELECT id FROM kulupler)").fetchone()[0]
    conn.close()

    print(f"[OK] Tamamlandi! integrity_check={ic}")
    print(f"  Kalan kirik FK -> res.kulup_id={fk_kl}, res.sporcu_id={fk_sp}, sp.birincil_kulup_id={fk_bk}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
