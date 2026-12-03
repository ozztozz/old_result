# -*- coding: utf-8 -*-
"""
fix_or_remove_u13_errors.py
===========================
13 yaşından küçük (<13) olup 13 yaş TYF rekorunu geçen fiziksel olarak imkânsız kayıtları:
1. ham_satir'da sonuna harf yapışmış derece+puan (ör. 2:15.46530b) varsa gerçek
   derece/puan/mesafeyi kurtarır.
2. Aynı isimde daha büyük (gerçek yaşlı) bir sporcu kaydı varsa ve yaş->doğum yılı
   karışıklığı düzeltildiğinde rekor çelişkisi ortadan kalkıyorsa gerçek sporcuya taşır.
3. Kurtarılamayan (bayrak artığı, OCR hatası vb.) tüm <13 yaş rekor-üstü satırları siler.
"""

import argparse
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from scripts.audit_against_tyf_records import parse_tyf_records
from yuzme_projesi.sonuclar.ml_parser.db_validator import normalize_tr

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

RE_GLUED_PTS_ANY = re.compile(r"(\d{1,2}:\d{2}\.\d{2}|\d{2}\.\d{2})(\d{2,4})[A-Za-zçğıİöşüÇĞİÖŞÜ]?\b")
RE_TIME_TOK = re.compile(r"\b(?:(\d{1,2}):)?(\d{1,2})\.(\d{2})\b")


def to_sec(t: str):
    m = re.match(r"^(?:(\d{1,2}):)?(\d{1,2})\.(\d{2})$", t.strip())
    if not m:
        return None
    return int(m.group(1) or 0) * 60.0 + int(m.group(2)) + int(m.group(3)) / 100.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    records = parse_tyf_records()
    rec13 = {}
    fastest_rec = {}
    for r in records:
        k = (r["gender"], r["mesafe"], r["stil"])
        if r["age"] == 13 and (k not in rec13 or r["sec"] < rec13[k]["sec"]):
            rec13[k] = r
        ka = (r["age"], r["gender"], r["mesafe"], r["stil"])
        if ka not in fastest_rec or r["sec"] < fastest_rec[ka]["sec"]:
            fastest_rec[ka] = r

    conn = sqlite3.connect(args.db, timeout=120)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    # Aynı isimdeki sporcuları indeksle (cinsiyet gözetmeksizin veya uyumlu)
    sp_by_name = defaultdict(list)
    for sid, sname, dy, cins, cnt in cur.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, toplam_yaris_sayisi FROM sporcular WHERE dogum_yili IS NOT NULL"
    ).fetchall():
        sp_by_name[normalize_tr(sname)].append((sid, dy, cins, cnt))

    glued_rescues = []
    reassign_sp = []
    delete_ids = []

    for yid, sid, sname, dy, yc, sc, mes, stil, deg, ds, edate, ham in cur.execute(
        """
        SELECT y.id, y.sporcu_id, s.sporcu_adi, s.dogum_yili, y.cinsiyet, s.cinsiyet,
               y.mesafe, y.stil, y.derece, y.derece_saniye, e.yaris_tarihi_baslangic, y.ham_satir
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.derece_saniye IS NOT NULL AND y.derece_saniye > 0
          AND s.dogum_yili IS NOT NULL AND e.yaris_tarihi_baslangic IS NOT NULL
          AND y.mesafe IS NOT NULL AND y.stil IS NOT NULL
        """
    ).fetchall():
        if not edate[:4].isdigit():
            continue
        ey = int(edate[:4])
        age = ey - int(dy)
        if not (5 <= age < 13):
            continue
        c = yc or sc or ""
        g = "KADIN" if c.upper().startswith("K") else ("ERKEK" if c.upper().startswith("E") else "")
        if not g:
            continue
        rec = rec13.get((g, mes, stil))
        if not rec or ds >= rec["sec"] - 0.05:
            continue

        # 1. Glued derece+puan+harf kurtarma (ör. 2:15.46530b)
        rescued = False
        if ham:
            for m in RE_GLUED_PTS_ANY.finditer(ham):
                g_str, p_str = m.group(1), m.group(2)
                g_sec = to_sec(g_str)
                p_val = int(p_str)
                if not g_sec or not (10 <= p_val <= 1100) or g_sec <= ds + 5.0 or g_sec > 420.0:
                    continue
                tail = ham[m.end() :]
                splits = [to_sec(tm.group(0)) for tm in RE_TIME_TOK.finditer(tail)]
                splits = [s for s in splits if s is not None]
                n_sp = None
                if len(splits) >= 4 and abs(sum(splits[:4]) - g_sec) <= 0.35:
                    n_sp = 4
                elif len(splits) >= 2 and abs((splits[0] + splits[1]) - g_sec) <= 0.25:
                    n_sp = 2
                elif stil == "Karışık" and g_sec > 120.0 and any(abs(s - ds) <= 0.05 for s in splits):
                    n_sp = 4
                if n_sp is not None:
                    n_mes = 200 if (n_sp == 4 and mes in (50, 100)) else (100 if (n_sp == 2 and mes == 50) else mes)
                    glued_rescues.append((g_str, round(g_sec, 2), p_val, n_mes, yid, ham))
                    rescued = True
                    break
        if rescued:
            continue

        # 2. Aynı isimde yaş->doğum yılı karışıklığını çözen daha eski doğumlu sporcu var mı?
        expected_age = dy - 2000
        reassigned = False
        if dy >= 2008:
            for cand_sid, cand_dy, cand_cins, _ in sorted(sp_by_name.get(normalize_tr(sname), []), key=lambda x: x[1]):
                if cand_dy >= dy - 3:
                    continue
                if abs((ey - cand_dy) - expected_age) <= 1:
                    age_real = ey - cand_dy
                    ra = 13 if age_real <= 13 else (99 if age_real >= 19 else age_real)
                    r_real = fastest_rec.get((ra, g, mes, stil)) or fastest_rec.get((99, g, mes, stil))
                    if not r_real or ds >= r_real["sec"] - 0.05:
                        reassign_sp.append((cand_sid, yid, sname, dy, cand_dy))
                        reassigned = True
                        break
        if reassigned:
            continue

        # 3. Kurtarılamadı -> kesin imkânsız kayıt, sil!
        delete_ids.append(yid)

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  1. Yapisik derece+puan+harf kurtarilacak: {len(glued_rescues)}")
    for gs, gsec, pv, nmes, yid, ham in glued_rescues[:5]:
        print(f"     [{yid}] -> {gs!r} (p={pv}, mes={nmes}) | {ham!r}")
    print(f"  2. Gercek dogum yili sporcusuna tasinacak: {len(reassign_sp)}")
    for csid, yid, nm, ody, ndy in reassign_sp[:5]:
        print(f"     [{yid}] {nm!r} dy={ody} -> sid={csid} (dy={ndy})")
    print(f"  3. Kurtarilamayan imkansiz (<13y rekor-ustu) silinecek: {len(delete_ids)}")

    if args.dry_run:
        conn.close()
        return 0

    cur.executemany(
        "UPDATE yaris_sonuclari SET derece=?, derece_saniye=?, puan=?, mesafe=? WHERE id=?",
        [(gs, gsec, pv, nmes, yid) for gs, gsec, pv, nmes, yid, _ in glued_rescues],
    )
    cur.executemany(
        "UPDATE yaris_sonuclari SET sporcu_id=? WHERE id=?",
        [(csid, yid) for csid, yid, _, _, _ in reassign_sp],
    )
    for i in range(0, len(delete_ids), 900):
        chunk = delete_ids[i : i + 900]
        qm = ",".join("?" * len(chunk))
        cur.execute(f"DELETE FROM yaris_sonuclari WHERE id IN ({qm})", chunk)

    cur.execute(
        "DELETE FROM sporcular WHERE id NOT IN (SELECT DISTINCT sporcu_id FROM yaris_sonuclari WHERE sporcu_id IS NOT NULL)"
    )
    del_sp = cur.rowcount
    cur.execute(
        "UPDATE sporcular SET toplam_yaris_sayisi = COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.sporcu_id = sporcular.id), 0)"
    )
    conn.commit()
    ic = cur.execute("PRAGMA integrity_check").fetchall()
    conn.close()
    print(f"[OK] Temizlendi! Silinen yetim sporcu={del_sp} | integrity_check={ic}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
