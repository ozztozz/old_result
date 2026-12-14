# -*- coding: utf-8 -*-
"""
merge_to_production_db.py
=========================
Adım 1 & Adım 2:
1. database/yuzme_veritabani_server.db dosyasını bozmadan database/yuzme_veritabani_merged.db olarak kopyalar.
2. Mevcut kopyadaki tespit edilen hatalı kayıtları temizler (time_out_of_bounds, tr_age_record_impossible, null mesafe/stil).
3. Yeni Parser Öncelikli Hibrit Merge uygular:
   - Önce Faz 1 (downloads/staging_results.db, is_valid=1 -> 861.424 kayıt)
   - Sonra Faz 2 (downloads/ocr_results.db, is_valid=1 -> 160.168 kayıt)
   - Ortak müsabakalarda mevcut kayıtların derece/puan/kulüp bilgilerini iyileştirir, eksikleri ekler.
   - Yeni müsabakaları çift-kilitli dedup ile ekler; eksik kulüp/sporcuları kontrollü oluşturur.
4. Sayaçları günceller ve bütünlük + örnek sporcu testlerini çalıştırır.
"""

import json
import re
import shutil
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from rapidfuzz import fuzz

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.audit_advanced_consistency import _load_tr_age_bounds
from yuzme_projesi.sonuclar.ml_parser.db_validator import (
    DISTANCE_TIME_BOUNDS,
    STYLE_DISTANCE_MIN_SECONDS,
    normalize_tr,
)
from yuzme_projesi.sonuclar.sqlite_tr import format_club_display_name, normalize_il_adi

SERVER_DB = BASE_DIR / "database" / "yuzme_veritabani_server.db"
MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"
STAGING_DB = BASE_DIR / "downloads" / "staging_results.db"
OCR_DB = BASE_DIR / "downloads" / "ocr_results.db"
REPORT_PATH = BASE_DIR / "downloads" / "merge_report.json"


def _norm_gender_code(cins: Optional[str]) -> str:
    s = (cins or "").strip().lower()
    if s in ("erkek", "erkekler", "e", "men", "boys"):
        return "E"
    if s in ("kadın", "kadin", "kızlar", "kizlar", "bayanlar", "bayan", "k", "women", "girls"):
        return "K"
    if s in ("karışık", "karisik", "karma", "mixed", "mix"):
        return "X"
    return ""


def _db_result_gender(cins: Optional[str]) -> str:
    code = _norm_gender_code(cins)
    if code == "E":
        return "Erkekler"
    if code == "K":
        return "Kızlar"
    if code == "X":
        return "Karışık"
    return cins or ""


def _is_school(club_name: str) -> int:
    if not club_name:
        return 0
    nl = club_name.strip().replace("\u0307", "").replace("İ", "i").replace("I", "ı").lower()
    if re.search(r"(?:spor\s*kul[uü]b[uü]|\bsk\b|\bgsk\b|y[uü]zme\s*kul[uü]b[uü]|ihtisas|belediye)", nl):
        return 0
    return 1 if re.search(r"(?:[iı]lkokul|ortaokul|l[iı]se|kolej|okull?ar[ıi]|okulu|l[iı]ses[iı])", nl) else 0


def _clean_server_copy(cur: sqlite3.Cursor, tr_bounds: Dict) -> int:
    """Ana DB kopyasındaki fiziksel/yaş rekoru/boş meta hatalı satırları temizler."""
    bad_ids: List[int] = []
    for rid, mesafe, stil, cins, sec, zk, dy, ev_start in cur.execute(
        """
        SELECT y.id, y.mesafe, y.stil, y.cinsiyet, y.derece_saniye, y.zaman_kontrolu, s.dogum_yili, e.yaris_tarihi_baslangic
        FROM yaris_sonuclari y
        LEFT JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        """
    ).fetchall():
        if not mesafe or not stil or not str(stil).strip():
            bad_ids.append(rid)
            continue
        if (zk in ("GEÇERLİ", None, "")) and sec is not None and sec > 0:
            if int(mesafe) in DISTANCE_TIME_BOUNDS:
                lo, hi = DISTANCE_TIME_BOUNDS[int(mesafe)]
                if not (lo <= sec <= hi):
                    bad_ids.append(rid)
                    continue
            age_b = 19
            if dy and ev_start and len(ev_start) >= 4 and ev_start[:4].isdigit():
                eff = (int(ev_start[:4]) - int(dy)) + 1
                age_b = 13 if eff <= 13 else (eff if eff <= 18 else 19)
            tr_min = tr_bounds.get((age_b, cins, int(mesafe), stil)) or STYLE_DISTANCE_MIN_SECONDS.get((int(mesafe), stil))
            if tr_min and sec < tr_min:
                bad_ids.append(rid)
                continue

    for i in range(0, len(bad_ids), 500):
        chunk = bad_ids[i : i + 500]
        ph = ",".join("?" * len(chunk))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({ph})", chunk)
    return len(bad_ids)


def main() -> int:
    t0 = time.time()
    print(f"Sunucu DB kopyalaniyor: {SERVER_DB} -> {MERGED_DB}", flush=True)
    shutil.copy2(SERVER_DB, MERGED_DB)

    tr_bounds = _load_tr_age_bounds()
    conn = sqlite3.connect(str(MERGED_DB))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    cur = conn.cursor()
    print("Mevcut DB indeksleri onariliyor (REINDEX)...", flush=True)
    cur.execute("REINDEX;")
    conn.commit()

    cleaned_base = _clean_server_copy(cur, tr_bounds)
    conn.commit()
    print(f"Ana DB kopyasindan temizlenen hatali satir: {cleaned_base}", flush=True)

    # Mevcut indeksleri belleğe yükle
    club_by_norm: Dict[str, int] = {}
    for cid, cname in cur.execute("SELECT id, kulup_adi FROM kulupler").fetchall():
        n = normalize_tr(cname)
        if n and n not in club_by_norm:
            club_by_norm[n] = cid

    ath_by_key: Dict[Tuple[str, Optional[int], Optional[str]], int] = {}
    ath_by_norm: Dict[str, List[Tuple[int, Optional[int], Optional[str]]]] = defaultdict(list)
    for sid, sname, dy, cins in cur.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular").fetchall():
        n = normalize_tr(sname)
        if not n:
            continue
        c_norm = "Erkek" if (cins or "").strip().upper() in ("ERKEK", "E") else (
            "Kadın" if (cins or "").strip().upper() in ("KADIN", "KADİN", "K", "BAYAN") else None
        )
        ath_by_key[(n, dy, c_norm)] = sid
        ath_by_norm[n].append((sid, dy, c_norm))

    # Mevcut events & dedup anahtarları
    events_by_dc: Dict[Tuple[str, str], List[Tuple[int, str]]] = defaultdict(list)
    events_by_title: Dict[str, int] = {}
    for eid, madi, sehir, ytar in cur.execute(
        "SELECT id, musabaka_adi, sehir, yaris_tarihi_baslangic FROM events"
    ).fetchall():
        n_city = normalize_il_adi(sehir or "")
        if ytar and n_city:
            events_by_dc[(ytar, n_city)].append((eid, madi or ""))
        if madi:
            events_by_title[normalize_tr(madi)] = eid

    # Satır bazlı dedup seti: (event_id, mesafe, stil, gender_code, sporcu_id, round(sec or -1, 2))
    existing_keys: Set[Tuple] = set()
    existing_row_map: Dict[Tuple, int] = {}
    for rid, eid, mes, stil, cins, sid, sec in cur.execute(
        "SELECT id, event_id, mesafe, stil, cinsiyet, sporcu_id, derece_saniye FROM yaris_sonuclari"
    ).fetchall():
        k = (eid, mes, stil, _norm_gender_code(cins), sid, round(float(sec), 2) if sec is not None else -1.0)
        existing_keys.add(k)
        existing_row_map[k] = rid

    stats = {
        "cleaned_base_invalid": cleaned_base,
        "new_events": 0,
        "matched_events": 0,
        "new_clubs": 0,
        "new_athletes": 0,
        "inserted_results": 0,
        "updated_results": 0,
        "skipped_duplicates": 0,
    }

    def get_or_create_club(kid: Optional[int], kname: Optional[str], sehir: Optional[str]) -> Optional[int]:
        if kid is not None:
            return kid
        if not kname or not kname.strip():
            return None
        n = normalize_tr(kname)
        if not n:
            return None
        if n in club_by_norm:
            return club_by_norm[n]
        display_kname = format_club_display_name(kname.strip())[:255]
        cur.execute(
            "INSERT INTO kulupler (kulup_adi, toplam_sporcu_sayisi, toplam_yaris_sayisi, okul_mu, il) VALUES (?, 0, 0, ?, ?)",
            (display_kname, _is_school(display_kname), sehir),
        )
        new_id = cur.lastrowid
        club_by_norm[n] = new_id
        stats["new_clubs"] += 1
        return new_id

    def get_or_create_athlete(sid: Optional[int], sname: Optional[str], dy: Optional[int], cins: Optional[str], kid: Optional[int]) -> Optional[int]:
        if sid is not None:
            return sid
        if not sname or not sname.strip():
            return None
        n = normalize_tr(sname)
        if not n:
            return None
        c_norm = cins if cins in ("Erkek", "Kadın") else None
        if (n, dy, c_norm) in ath_by_key:
            return ath_by_key[(n, dy, c_norm)]
        # ±1 doğum yılı kontrolü
        for ex_sid, ex_dy, ex_c in ath_by_norm.get(n, []):
            if (not c_norm or not ex_c or c_norm == ex_c) and (not dy or not ex_dy or abs(int(dy) - int(ex_dy)) <= 1):
                return ex_sid
        db_cins = "ERKEK" if c_norm == "Erkek" else ("KADIN" if c_norm == "Kadın" else None)
        cur.execute(
            "INSERT INTO sporcular (sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi) VALUES (?, ?, ?, ?, 0)",
            (sname.strip()[:255], dy, db_cins, kid),
        )
        new_id = cur.lastrowid
        ath_by_key[(n, dy, c_norm)] = new_id
        ath_by_norm[n].append((new_id, dy, c_norm))
        stats["new_athletes"] += 1
        return new_id

    def merge_source(src_db_path: Path, ev_table: str, res_table: str, fk_col: str, source_tag: str) -> None:
        sconn = sqlite3.connect(f"file:{src_db_path}?mode=ro", uri=True)
        scur = sconn.cursor()

        ev_rows = scur.execute(
            f"""
            SELECT id, musabaka_adi, sehir, yaris_tarihi_ham, yaris_tarihi_baslangic, yaris_tarihi_bitis, pdf_path
            FROM {ev_table}
            WHERE status = 'OK'
            """
        ).fetchall()

        for st_eid, madi, sehir, yham, ybas, ybit, pdf_path in ev_rows:
            r_rows = scur.execute(
                f"""
                SELECT yaris_no, cinsiyet, mesafe, stil, sira, sporcu_id, sporcu_adi, dogum_yili,
                       kulup_id, kulup_adi, derece, derece_saniye, puan, zaman_kontrolu, ham_satir
                FROM {res_table}
                WHERE {fk_col} = ? AND is_valid = 1
                """,
                (st_eid,),
            ).fetchall()
            if not r_rows:
                continue

            n_city = normalize_il_adi(sehir or "") or sehir
            # Mevcut event eşleştir
            target_eid = None
            if ybas and n_city and (ybas, n_city) in events_by_dc:
                cands = events_by_dc[(ybas, n_city)]
                if len(cands) == 1:
                    target_eid = cands[0][0]
                else:
                    best = max(cands, key=lambda c: fuzz.token_sort_ratio(normalize_tr(madi or ""), normalize_tr(c[1])))
                    if fuzz.token_sort_ratio(normalize_tr(madi or ""), normalize_tr(best[1])) >= 60:
                        target_eid = best[0]
            elif madi and normalize_tr(madi) in events_by_title and ybas is None:
                target_eid = events_by_title[normalize_tr(madi)]

            if target_eid is not None:
                stats["matched_events"] += 1
            else:
                cur.execute(
                    """
                    INSERT INTO events (
                        musabaka_adi, sehir, yaris_tarihi_ham, yaris_tarihi_baslangic, yaris_tarihi_bitis,
                        kaynak_turu, toplam_yaris_sayisi, toplam_sporcu_sayisi
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, 0)
                    """,
                    ((madi or Path(pdf_path).stem)[:500], n_city, yham, ybas, ybit, source_tag),
                )
                target_eid = cur.lastrowid
                if ybas and n_city:
                    events_by_dc[(ybas, n_city)].append((target_eid, madi or ""))
                if madi:
                    events_by_title[normalize_tr(madi)] = target_eid
                stats["new_events"] += 1

            dosya_adi = Path(pdf_path).name if pdf_path else None
            inserts = []
            for yno, cins, mes, stil, sira, sid, sname, dy, kid, kname, der, sec, puan, zk, ham in r_rows:
                final_kid = get_or_create_club(kid, kname, n_city)
                final_sid = get_or_create_athlete(sid, sname, dy, cins, final_kid)
                if final_sid is None:
                    continue
                dkey = (target_eid, mes, stil, _norm_gender_code(cins), final_sid, round(float(sec), 2) if sec is not None else -1.0)
                if dkey in existing_keys:
                    stats["skipped_duplicates"] += 1
                    # Yeni parser'dan puan eksikse zenginleştir
                    if puan is not None:
                        ex_rid = existing_row_map.get(dkey)
                        if ex_rid:
                            cur.execute("UPDATE yaris_sonuclari SET puan = COALESCE(puan, ?) WHERE id = ?", (puan, ex_rid))
                            stats["updated_results"] += 1
                    continue

                existing_keys.add(dkey)
                inserts.append((
                    final_sid, final_kid, source_tag, dosya_adi, yno, _db_result_gender(cins), mes, stil,
                    str(dy) if dy else None, sira, der, sec, puan, zk, ham, target_eid,
                ))

            if inserts:
                cur.executemany(
                    """
                    INSERT INTO yaris_sonuclari (
                        sporcu_id, kulup_id, kaynak_turu, dosya_adi, yaris_no, cinsiyet, mesafe, stil,
                        sporcu_yas, sira, derece, derece_saniye, puan, zaman_kontrolu, ham_satir, event_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    inserts,
                )
                stats["inserted_results"] += len(inserts)

        sconn.close()
        conn.commit()

    print("Faz 1 (staging_results.db) birlestiriliyor...", flush=True)
    merge_source(STAGING_DB, "staging_events", "staging_results", "staging_event_id", "PDF_ML_V2")

    print("Faz 2 (ocr_results.db) birlestiriliyor...", flush=True)
    merge_source(OCR_DB, "ocr_events", "ocr_results", "ocr_event_id", "PDF_OCR_V2")

    # Sayaçları güncelle
    print("Sayaclar ve tarihler guncelleniyor...", flush=True)
    cur.execute(
        """
        UPDATE events SET
            toplam_yaris_sayisi = (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.event_id = events.id),
            toplam_sporcu_sayisi = (SELECT COUNT(DISTINCT y.sporcu_id) FROM yaris_sonuclari y WHERE y.event_id = events.id)
        """
    )
    cur.execute(
        """
        UPDATE sporcular SET
            toplam_yaris_sayisi = (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = sporcular.id),
            ilk_yaris_tarihi = (SELECT MIN(e.yaris_tarihi_baslangic) FROM yaris_sonuclari y JOIN events e ON e.id = y.event_id WHERE y.sporcu_id = sporcular.id AND e.yaris_tarihi_baslangic IS NOT NULL AND e.yaris_tarihi_baslangic != ''),
            son_yaris_tarihi = (SELECT MAX(e.yaris_tarihi_baslangic) FROM yaris_sonuclari y JOIN events e ON e.id = y.event_id WHERE y.sporcu_id = sporcular.id AND e.yaris_tarihi_baslangic IS NOT NULL AND e.yaris_tarihi_baslangic != '')
        """
    )
    cur.execute(
        """
        UPDATE kulupler SET
            toplam_yaris_sayisi = (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id),
            toplam_sporcu_sayisi = (SELECT COUNT(DISTINCT y.sporcu_id) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id),
            ilk_yaris_tarihi = (SELECT MIN(e.yaris_tarihi_baslangic) FROM yaris_sonuclari y JOIN events e ON e.id = y.event_id WHERE y.kulup_id = kulupler.id AND e.yaris_tarihi_baslangic IS NOT NULL AND e.yaris_tarihi_baslangic != ''),
            son_yaris_tarihi = (SELECT MAX(e.yaris_tarihi_baslangic) FROM yaris_sonuclari y JOIN events e ON e.id = y.event_id WHERE y.kulup_id = kulupler.id AND e.yaris_tarihi_baslangic IS NOT NULL AND e.yaris_tarihi_baslangic != '')
        """
    )
    conn.commit()
    print("REINDEX + VACUUM + integrity_check calistiriliyor...", flush=True)
    cur.execute("REINDEX;")
    conn.commit()
    conn.execute("PRAGMA journal_mode=DELETE;")
    conn.execute("VACUUM;")

    # Adım 2: Bütünlük & doğrulama kontrolleri
    integrity = cur.execute("PRAGMA integrity_check").fetchone()[0]
    final_counts = {
        "events": cur.execute("SELECT COUNT(*) FROM events").fetchone()[0],
        "yaris_sonuclari": cur.execute("SELECT COUNT(*) FROM yaris_sonuclari").fetchone()[0],
        "sporcular": cur.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0],
        "kulupler": cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0],
        "min_date": cur.execute("SELECT MIN(yaris_tarihi_baslangic) FROM events WHERE yaris_tarihi_baslangic IS NOT NULL AND yaris_tarihi_baslangic != ''").fetchone()[0],
        "max_date": cur.execute("SELECT MAX(yaris_tarihi_baslangic) FROM events WHERE yaris_tarihi_baslangic IS NOT NULL AND yaris_tarihi_baslangic != ''").fetchone()[0],
        "cagan_yusuf_tunc_rows": cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = 1169").fetchone()[0],
    }
    conn.close()

    report = {
        "elapsed_seconds": round(time.time() - t0, 1),
        "integrity_check": integrity,
        "merge_stats": stats,
        "final_counts": final_counts,
        "merged_db": str(MERGED_DB),
    }
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== MERGE VE DOGRULAMA RAPORU ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
