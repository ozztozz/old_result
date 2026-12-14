# -*- coding: utf-8 -*-
"""
merge_canli_cs_and_dedup.py
===========================
1. downloads/canli_cs_staging.db (ve varsa downloads/canli_cs_ocr.db) içindeki
   status='OK' ve is_valid=1 kayıtlarını database/yuzme_veritabani_merged.db içine birleştirir.
2. Tüm kaynaklar (server, PDF_ML_V2, PDF_OCR_V2, CANLI_CS) arasında çapraz mükerrerlik
   (cross-source deduplication) kontrolü ve temizliği yapar:
   - Aynı şehir + çakışan/yakın tarih (±3 gün) + benzer müsabaka adına sahip duplicate eventleri birleştirir.
   - Farklı isimle açılmış olsa bile aynı sporcu+branş+derece setini yüksek oranda paylaşan duplicate eventleri birleştirir.
   - Aynı event içinde birebir aynı (sporcu_id, mesafe, stil, cinsiyet, derece_saniye) mükerrer satırları temizler.
3. Sayaçları günceller, indeksleri onarır ve PRAGMA integrity_check çalıştırır.
"""

import json
import re
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from rapidfuzz import fuzz

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr
from yuzme_projesi.sonuclar.sqlite_tr import format_club_display_name, normalize_il_adi

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"
CANLI_STAGING_DB = BASE_DIR / "downloads" / "canli_cs_staging.db"
CANLI_OCR_DB = BASE_DIR / "downloads" / "canli_cs_ocr.db"
MERKEZ_STAGING_DB = BASE_DIR / "downloads" / "tyf_merkez_staging.db"
MERKEZ_OCR_DB = BASE_DIR / "downloads" / "tyf_merkez_ocr.db"
REPORT_PATH = BASE_DIR / "downloads" / "canli_cs_merge_dedup_report.json"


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


def _parse_iso(d: Optional[str]) -> Optional[date]:
    if not d or len(d) < 10:
        return None
    try:
        return date.fromisoformat(d[:10])
    except ValueError:
        return None


def _dates_close_or_overlap(
    s1: Optional[str], e1: Optional[str], s2: Optional[str], e2: Optional[str], tol_days: int = 3
) -> bool:
    d1s = _parse_iso(s1)
    d2s = _parse_iso(s2)
    if not d1s or not d2s:
        return False
    d1e = _parse_iso(e1) or d1s
    d2e = _parse_iso(e2) or d2s
    return not (d1e.toordinal() + tol_days < d2s.toordinal() or d2e.toordinal() + tol_days < d1s.toordinal())


def merge_canli_source(
    conn: sqlite3.Connection,
    src_db: Path,
    source_tag: str,
    club_by_norm: Dict[str, int],
    ath_by_key: Dict[Tuple[str, Optional[int], Optional[str]], int],
    ath_by_norm: Dict[str, List[Tuple[int, Optional[int], Optional[str]]]],
    events_list: List[Dict],
    existing_keys: Set[Tuple],
    existing_row_map: Dict[Tuple, int],
    stats: Dict,
) -> None:
    if not src_db.exists():
        print(f"Kaynak bulunamadi, atlaniyor: {src_db}", flush=True)
        return

    cur = conn.cursor()
    sconn = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True)
    scur = sconn.cursor()

    tbls = {r[0] for r in scur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "cs_files" in tbls and "cs_results" in tbls:
        ftbl, rtbl, fk_col = "cs_files", "cs_results", "cs_file_id"
    elif "cs_ocr_files" in tbls and "cs_ocr_results" in tbls:
        ftbl, rtbl, fk_col = "cs_ocr_files", "cs_ocr_results", "cs_ocr_file_id"
    else:
        print(f"{src_db.name}: uygun tablo yok, atlaniyor.", flush=True)
        sconn.close()
        return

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

    def get_or_create_athlete(
        sid: Optional[int], sname: Optional[str], dy: Optional[int], cins: Optional[str], kid: Optional[int]
    ) -> Optional[int]:
        if sid is not None:
            return sid
        if not sname or not sname.strip():
            return None
        n = normalize_tr(sname)
        if not n:
            return None
        gcode = _norm_gender_code(cins)
        c_norm = "Erkek" if gcode == "E" else ("Kadın" if gcode == "K" else None)
        if (n, dy, c_norm) in ath_by_key:
            return ath_by_key[(n, dy, c_norm)]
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

    # cs_files'ı (il, cs_id) bazında grupla (bir müsabakanın tüm ResultList_*.pdf dosyaları tek müsabaka)
    files = scur.execute(
        f"""
        SELECT id, pdf_path, il, cs_id, musabaka_adi, sehir, yaris_tarihi_baslangic, yaris_tarihi_bitis
        FROM {ftbl}
        WHERE status = 'OK'
        ORDER BY il, cs_id, id
        """
    ).fetchall()

    meets: Dict[Tuple[str, str], List[Tuple]] = defaultdict(list)
    for row in files:
        meets[(row[2] or "", row[3] or str(row[0]))].append(row)

    print(f"{src_db.name}: {len(files)} OK PDF, {len(meets)} musabaka isleniyor...", flush=True)

    for (il_slug, cs_id), flist in meets.items():
        # Müsabaka meta verisini en dolu kayıttan seç
        madi = next((f[4] for f in flist if f[4] and f[4].strip()), None)
        sehir_raw = next((f[5] for f in flist if f[5] and f[5].strip()), None) or (
            None if il_slug.lower() in ("tyf", "merkez", "") else il_slug.title()
        )
        n_city = normalize_il_adi(sehir_raw or "") or sehir_raw
        ybas = min((f[6] for f in flist if f[6]), default=None)
        ybit = max((f[7] or f[6] for f in flist if (f[7] or f[6])), default=None)
        norm_madi = normalize_tr(madi or "")

        file_ids = [f[0] for f in flist]
        ph = ",".join("?" * len(file_ids))
        r_rows = scur.execute(
            f"""
            SELECT r.{fk_col}, r.yaris_no, r.cinsiyet, r.mesafe, r.stil, r.sira,
                   r.sporcu_id, r.sporcu_adi, r.dogum_yili, r.kulup_id, r.kulup_adi,
                   r.derece, r.derece_saniye, r.puan, r.zaman_kontrolu, r.ham_satir
            FROM {rtbl} r
            WHERE r.{fk_col} IN ({ph}) AND r.is_valid = 1
            """,
            file_ids,
        ).fetchall()
        if not r_rows:
            continue

        file_name_map = {f[0]: Path(f[1]).name for f in flist if f[1]}

        # Mevcut event eşleştirme (aynı şehir + tarih aralığı çakışması + başlık benzerliği)
        target_eid = None
        best_score = -1.0
        for ev in events_list:
            ev_city = normalize_il_adi(ev["sehir"] or "") or (ev["sehir"] or "")
            if n_city and ev_city and n_city != ev_city:
                continue
            if ybas and ev["ybas"]:
                if _dates_close_or_overlap(ybas, ybit, ev["ybas"], ev["ybit"], tol_days=2):
                    score = fuzz.token_sort_ratio(norm_madi, ev["norm_title"]) if (norm_madi and ev["norm_title"]) else 60.0
                    if score >= 55.0 and score > best_score:
                        best_score = score
                        target_eid = ev["id"]
            elif norm_madi and ev["norm_title"] and norm_madi == ev["norm_title"]:
                target_eid = ev["id"]
                break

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
                ((madi or f"{il_slug} {cs_id}")[:500], n_city, f"{ybas or ''} - {ybit or ''}".strip(" -"), ybas, ybit, source_tag),
            )
            target_eid = cur.lastrowid
            events_list.append(
                {
                    "id": target_eid,
                    "musabaka_adi": madi or f"{il_slug} {cs_id}",
                    "norm_title": norm_madi,
                    "sehir": n_city,
                    "ybas": ybas,
                    "ybit": ybit,
                }
            )
            stats["new_events"] += 1

        inserts = []
        for fid, yno, cins, mes, stil, sira, sid, sname, dy, kid, kname, der, sec, puan, zk, ham in r_rows:
            final_kid = get_or_create_club(kid, kname, n_city)
            final_sid = get_or_create_athlete(sid, sname, dy, cins, final_kid)
            if final_sid is None:
                continue
            dkey = (target_eid, mes, stil, _norm_gender_code(cins), final_sid, round(float(sec), 2) if sec is not None else -1.0)
            if dkey in existing_keys:
                stats["skipped_duplicates"] += 1
                if puan is not None:
                    ex_rid = existing_row_map.get(dkey)
                    if ex_rid:
                        cur.execute("UPDATE yaris_sonuclari SET puan = COALESCE(puan, ?) WHERE id = ?", (puan, ex_rid))
                continue
            existing_keys.add(dkey)
            inserts.append(
                (
                    final_sid,
                    final_kid,
                    source_tag,
                    file_name_map.get(fid),
                    yno,
                    _db_result_gender(cins),
                    mes,
                    stil,
                    sira,
                    der,
                    sec,
                    puan,
                    zk or "GEÇERLİ",
                    ham,
                    target_eid,
                )
            )

        if inserts:
            cur.executemany(
                """
                INSERT INTO yaris_sonuclari (
                    sporcu_id, kulup_id, kaynak_turu, dosya_adi, yaris_no, cinsiyet, mesafe, stil,
                    sira, derece, derece_saniye, puan, zaman_kontrolu, ham_satir, event_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                inserts,
            )
            stats["inserted_results"] += len(inserts)

    conn.commit()
    sconn.close()


def dedup_merged_db(conn: sqlite3.Connection) -> Dict:
    """Tüm DB üzerinde çapraz kaynak mükerrerlik temizliği yapar."""
    cur = conn.cursor()
    dedup_stats = {
        "merged_duplicate_events_by_meta": 0,
        "merged_duplicate_events_by_overlap": 0,
        "deleted_within_event_duplicate_rows": 0,
        "deleted_cross_event_duplicate_rows": 0,
    }

    # Farklı CanliYaris kaydına bağlı event'leri asla birbiriyle birleştirme
    canli_event_ids: Set[int] = {
        r[0] for r in cur.execute("SELECT DISTINCT event_id FROM canli_yarislar WHERE event_id IS NOT NULL").fetchall()
    }

    def _extract_category_tokens(name_norm: str) -> Set[str]:
        cats: Set[str] = set()
        for kw in ("minikler", "kucukler", "yildizlar", "gencler", "acik yas", "master", "tesvik"):
            if kw in name_norm:
                cats.add(kw)
        for m in re.findall(r"\b(\d{1,2}\s*\+?\s*yas)\b", name_norm):
            cats.add(re.sub(r"\s+", "", m))
        # Minikler A / Minikler B ayrımı
        if "minikler a" in name_norm:
            cats.add("minikler_a")
        if "minikler b" in name_norm:
            cats.add("minikler_b")
        return cats

    # 1. Aynı/çakışan müsabaka tespiti (Meta + Tarih + Şehir)
    evs = cur.execute(
        """
        SELECT e.id, e.musabaka_adi, e.sehir, e.yaris_tarihi_baslangic, e.yaris_tarihi_bitis, e.kaynak_turu,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.event_id = e.id) as cnt
        FROM events e
        ORDER BY cnt DESC, e.id ASC
        """
    ).fetchall()

    # Şehir -> event listesi
    by_city: Dict[str, List[Tuple]] = defaultdict(list)
    for eid, madi, sehir, ybas, ybit, ktur, cnt in evs:
        nc = normalize_il_adi(sehir or "") or (sehir or "")
        nt = normalize_tr(madi or "")
        by_city[nc].append((eid, madi or "", nt, _extract_category_tokens(nt), ybas, ybit, ktur, cnt))

    merge_map: Dict[int, int] = {}  # duplicate_eid -> primary_eid
    for nc, clist in by_city.items():
        if not nc:
            continue
        for i in range(len(clist)):
            eid1, _, nt1, cats1, s1, e1, _, cnt1 = clist[i]
            if eid1 in merge_map:
                continue
            for j in range(i + 1, len(clist)):
                eid2, _, nt2, cats2, s2, e2, _, cnt2 = clist[j]
                if eid2 in merge_map:
                    continue
                # İkisi de ayrı canlı takip oturumuna bağlıysa birleştirme
                if eid1 in canli_event_ids and eid2 in canli_event_ids:
                    continue
                # Farklı yaş/kategori belirteçleri varsa birleştirme (Minikler vs Küçükler vs Yıldızlar vs Gençler)
                if cats1 and cats2 and cats1 != cats2:
                    continue
                if s1 and s2 and _dates_close_or_overlap(s1, e1, s2, e2, tol_days=2):
                    sim = fuzz.token_sort_ratio(nt1, nt2) if (nt1 and nt2) else 0.0
                    if sim >= 84.0:
                        merge_map[eid2] = eid1
                        dedup_stats["merged_duplicate_events_by_meta"] += 1

    # 2. Çapraz kaynak içerik çakışması tespiti:
    # Farklı event_id ama aynı (sporcu_id, mesafe, stil, gender_code, round(derece_saniye, 2)) >= 15 ortak satır
    # VE tarihleri ±3 gün içinde çakışıyorsa -> kesinlikle aynı müsabakanın farklı kaynak kopyasıdır!
    ev_dates = {
        eid: (_parse_iso(ybas), _parse_iso(ybit) or _parse_iso(ybas), cnt)
        for eid, _, _, ybas, ybit, _, cnt in evs
    }

    sig_to_events: Dict[Tuple, List[int]] = defaultdict(list)
    for eid, mes, stil, cins, sid, sec in cur.execute(
        "SELECT event_id, mesafe, stil, cinsiyet, sporcu_id, derece_saniye FROM yaris_sonuclari WHERE derece_saniye > 0"
    ).fetchall():
        real_eid = merge_map.get(eid, eid)
        sig = (sid, mes, stil, _norm_gender_code(cins), round(float(sec), 2))
        ev_list = sig_to_events[sig]
        if real_eid not in ev_list:
            ev_list.append(real_eid)

    pair_overlap: Dict[Tuple[int, int], int] = defaultdict(int)
    for sig, eids in sig_to_events.items():
        if len(eids) < 2 or len(eids) > 8:
            continue
        for i in range(len(eids)):
            for j in range(i + 1, len(eids)):
                a, b = (eids[i], eids[j]) if eids[i] < eids[j] else (eids[j], eids[i])
                pair_overlap[(a, b)] += 1

    for (a, b), ov_cnt in sorted(pair_overlap.items(), key=lambda x: -x[1]):
        if ov_cnt < 15:
            break
        ra = merge_map.get(a, a)
        rb = merge_map.get(b, b)
        if ra == rb:
            continue
        da = ev_dates.get(ra)
        db = ev_dates.get(rb)
        if not da or not db:
            continue
        d1s, d1e, cnt1 = da
        d2s, d2e, cnt2 = db
        if d1s and d2s and not (d1e.toordinal() + 3 < d2s.toordinal() or d2e.toordinal() + 3 < d1s.toordinal()):
            if ra in canli_event_ids and rb in canli_event_ids:
                continue
            min_cnt = min(cnt1, cnt2)
            if min_cnt > 0 and ov_cnt < max(15, int(min_cnt * 0.30)):
                continue
            primary, dup = (ra, rb) if cnt1 >= cnt2 else (rb, ra)
            merge_map[dup] = primary
            dedup_stats["merged_duplicate_events_by_overlap"] += 1

    # Zincirleme merge_map hedeflerini köküne indirge
    for k in list(merge_map.keys()):
        target = merge_map[k]
        while target in merge_map and merge_map[target] != target:
            target = merge_map[target]
        merge_map[k] = target

    # Duplicate event'lerin satırlarını ve canlı yarış referanslarını primary event'e taşı
    if merge_map:
        for dup_eid, pri_eid in merge_map.items():
            cur.execute("UPDATE yaris_sonuclari SET event_id = ? WHERE event_id = ?", (pri_eid, dup_eid))
            cur.execute("UPDATE canli_yarislar SET event_id = ? WHERE event_id = ?", (pri_eid, dup_eid))
            cur.execute("UPDATE canli_yaris_dosyalari SET event_id = ? WHERE event_id = ?", (pri_eid, dup_eid))
        dup_ids = list(merge_map.keys())
        for i in range(0, len(dup_ids), 500):
            chunk = dup_ids[i : i + 500]
            ph = ",".join("?" * len(chunk))
            cur.execute(f"DELETE FROM events WHERE id IN ({ph})", chunk)
        conn.commit()

    # 3. Event içi birebir mükerrer satırları temizle
    seen: Dict[Tuple, Tuple[int, int]] = {}  # key -> (best_rid, quality_score)
    to_delete: List[int] = []
    for rid, eid, mes, stil, cins, sid, sec, puan, kid, yno, sira in cur.execute(
        """
        SELECT id, event_id, mesafe, stil, cinsiyet, sporcu_id, derece_saniye, puan, kulup_id, yaris_no, sira
        FROM yaris_sonuclari
        """
    ).fetchall():
        k = (eid, mes, stil, _norm_gender_code(cins), sid, round(float(sec), 2) if sec is not None else -1.0)
        q = (1 if puan is not None else 0) + (1 if kid is not None else 0) + (1 if yno is not None else 0) + (1 if sira is not None else 0)
        if k not in seen:
            seen[k] = (rid, q)
        else:
            best_rid, best_q = seen[k]
            if q > best_q:
                to_delete.append(best_rid)
                seen[k] = (rid, q)
            else:
                to_delete.append(rid)

    for i in range(0, len(to_delete), 500):
        chunk = to_delete[i : i + 500]
        ph = ",".join("?" * len(chunk))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({ph})", chunk)
    dedup_stats["deleted_within_event_duplicate_rows"] = len(to_delete)
    conn.commit()

    return dedup_stats


def main() -> int:
    t0 = time.time()
    conn = sqlite3.connect(str(MERGED_DB))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    cur = conn.cursor()

    # Mevcut indeksleri belleğe al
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

    events_list: List[Dict] = []
    for eid, madi, sehir, ybas, ybit in cur.execute(
        "SELECT id, musabaka_adi, sehir, yaris_tarihi_baslangic, yaris_tarihi_bitis FROM events"
    ).fetchall():
        events_list.append(
            {
                "id": eid,
                "musabaka_adi": madi or "",
                "norm_title": normalize_tr(madi or ""),
                "sehir": sehir or "",
                "ybas": ybas,
                "ybit": ybit,
            }
        )

    existing_keys: Set[Tuple] = set()
    existing_row_map: Dict[Tuple, int] = {}
    for rid, eid, mes, stil, cins, sid, sec in cur.execute(
        "SELECT id, event_id, mesafe, stil, cinsiyet, sporcu_id, derece_saniye FROM yaris_sonuclari"
    ).fetchall():
        k = (eid, mes, stil, _norm_gender_code(cins), sid, round(float(sec), 2) if sec is not None else -1.0)
        existing_keys.add(k)
        existing_row_map[k] = rid

    stats = {
        "new_events": 0,
        "matched_events": 0,
        "new_clubs": 0,
        "new_athletes": 0,
        "inserted_results": 0,
        "skipped_duplicates": 0,
    }

    print("Adim 1: canli_cs_staging.db birlestiriliyor...", flush=True)
    merge_canli_source(
        conn, CANLI_STAGING_DB, "CANLI_CS",
        club_by_norm, ath_by_key, ath_by_norm, events_list,
        existing_keys, existing_row_map, stats,
    )

    if CANLI_OCR_DB.exists():
        print("Adim 1b: canli_cs_ocr.db birlestiriliyor...", flush=True)
        merge_canli_source(
            conn, CANLI_OCR_DB, "CANLI_CS_OCR",
            club_by_norm, ath_by_key, ath_by_norm, events_list,
            existing_keys, existing_row_map, stats,
        )

    if MERKEZ_STAGING_DB.exists():
        print("Adim 1c: tyf_merkez_staging.db birlestiriliyor...", flush=True)
        merge_canli_source(
            conn, MERKEZ_STAGING_DB, "TYF_MERKEZ",
            club_by_norm, ath_by_key, ath_by_norm, events_list,
            existing_keys, existing_row_map, stats,
        )

    if MERKEZ_OCR_DB.exists():
        print("Adim 1d: tyf_merkez_ocr.db birlestiriliyor...", flush=True)
        merge_canli_source(
            conn, MERKEZ_OCR_DB, "TYF_MERKEZ_OCR",
            club_by_norm, ath_by_key, ath_by_norm, events_list,
            existing_keys, existing_row_map, stats,
        )

    print("Adim 2: Capraz kaynak mukerrerlik (deduplication) kontrolu ve temizligi...", flush=True)
    dedup_stats = dedup_merged_db(conn)

    print("Adim 3: Sayaclar guncelleniyor ve indeksler onariliyor...", flush=True)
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
            toplam_yaris_sayisi = (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = sporcular.id)
        """
    )
    cur.execute(
        """
        UPDATE kulupler SET
            toplam_yaris_sayisi = (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id),
            toplam_sporcu_sayisi = (SELECT COUNT(DISTINCT y.sporcu_id) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id)
        """
    )
    cur.execute("REINDEX;")
    conn.commit()

    integrity = cur.execute("PRAGMA integrity_check;").fetchall()
    if integrity != [("ok",)]:
        # Rebuild any corrupted non-autoindex indexes from sqlite_master
        idx_defs = cur.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
        ).fetchall()
        for idx_name, idx_sql in idx_defs:
            cur.execute(f'DROP INDEX IF EXISTS "{idx_name}"')
            cur.execute(idx_sql)
        conn.commit()
        integrity = cur.execute("PRAGMA integrity_check;").fetchall()
    totals = {
        "events": cur.execute("SELECT COUNT(*) FROM events").fetchone()[0],
        "yaris_sonuclari": cur.execute("SELECT COUNT(*) FROM yaris_sonuclari").fetchone()[0],
        "sporcular": cur.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0],
        "kulupler": cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0],
        "min_date": cur.execute("SELECT MIN(yaris_tarihi_baslangic) FROM events WHERE yaris_tarihi_baslangic IS NOT NULL").fetchone()[0],
        "max_date": cur.execute("SELECT MAX(yaris_tarihi_baslangic) FROM events WHERE yaris_tarihi_baslangic IS NOT NULL").fetchone()[0],
        "integrity_check": integrity,
        "elapsed_sec": round(time.time() - t0, 2),
    }

    report = {
        "merge_stats": stats,
        "dedup_stats": dedup_stats,
        "final_totals": totals,
    }
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
