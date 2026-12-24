# -*- coding: utf-8 -*-
"""
Faz 3 - Adim 3.9: Kulup/Takim Adli Sporcuya Baglanmis Bireysel Yarislarin Kurtarilmasi

Kapsam:
- yaris_sonuclari icinde sporcular.cinsiyet IN ('Takım', 'Karma') veya sporcu_adi
  kulup/okul iceren, ancak yarisi bireysel (mesafe 4x... degil, cinsiyet Erkek/Kadın)
  olan satirlarda ham_satir'dan kulup adini ayiklayarak gercek sporcu adini cikarir.
- Mevcut sporcular tablosunda tekil (veya kulup eslesmeli) karsiligi varsa
  yaris_sonuclari.sporcu_id'yi o sporcuya aktarir.
- Karsiligi yoksa (ath_norm, cinsiyet) bazinda tekil yeni sporcu kaydi olusturup baglar.
- Tum yarislari aktarildigi icin 0 yarista kalan eski Takim/Okul sporcularini siler.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

TR_MAP = str.maketrans("çğıöşüÇĞİÖŞÜıİ", "cgiosucgiosuii")
TIME_TAIL_RE = re.compile(
    r"\s+(?:\d{1,2}:)?\d{1,2}\.\d{2}(?:\s+\d{1,4})?(?:\s+.*)?$"
    r"|\s+(?:DSQ|DNS|DNF|EXH|DQ|Disk\.?|T\.?D\.?)(?:\s+.*)?$",
    re.IGNORECASE,
)
RANK_PREFIX_RE = re.compile(r"^\s*\d{1,4}\.\s*")
TAG_PREFIX_RE = re.compile(r"^(?:\((?:Fd|Td|Tk|FD|TD|TK)\)\s*)+")
TAG_ANY_RE = re.compile(r"\((?:Fd|Td|Tk|FD|TD|TK)\)", re.IGNORECASE)
YEAR_TAIL_RE = re.compile(r"\s+(19\d{2}|20[0-2]\d|\d{2})$")


def norm_ascii(text: str) -> str:
    if not text:
        return ""
    t = text.translate(TR_MAP).lower()
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def format_athlete_name(raw_name: str) -> str:
    parts = [p for p in raw_name.replace(",", " ").strip().split() if p]
    if len(parts) <= 1:
        return raw_name.strip()
    # Son kelime soyad (buyuk), oncekiler ad (Bas Harf Buyuk)
    first = " ".join(p.capitalize() for p in parts[:-1])
    last = parts[-1].upper()
    return f"{first} {last}"


def parse_year_2d(tok: str):
    if not tok:
        return None
    if len(tok) == 4 and tok.isdigit():
        y = int(tok)
        return y if 1950 <= y <= 2022 else None
    if len(tok) == 2 and tok.isdigit():
        v = int(tok)
        y = 2000 + v if v <= 23 else 1900 + v
        return y if 1950 <= y <= 2022 else None
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    clubs = {r["id"]: r["kulup_adi"] for r in conn.execute("SELECT id, kulup_adi FROM kulupler")}

    sp_by_norm = defaultdict(list)
    for r in conn.execute("SELECT id, sporcu_adi, cinsiyet, dogum_yili, birincil_kulup_id FROM sporcular"):
        if r["cinsiyet"] in ("Takım", "Karma"):
            continue
        na = norm_ascii(r["sporcu_adi"])
        if na:
            sp_by_norm[na].append(r)

    rows = conn.execute(
        """
        SELECT y.id, y.event_id, y.sporcu_id, y.kulup_id, y.cinsiyet, y.mesafe, y.ham_satir,
               s.sporcu_adi AS eski_sporcu_adi
        FROM yaris_sonuclari y
        JOIN sporcular s ON s.id = y.sporcu_id
        WHERE y.ham_satir IS NOT NULL
          AND y.cinsiyet IN ('Erkek', 'Kadın')
          AND (y.mesafe IS NULL OR LOWER(CAST(y.mesafe AS TEXT)) NOT LIKE '%x%')
          AND (
              s.cinsiyet IN ('Takım', 'Karma')
              OR LOWER(s.sporcu_adi) LIKE '%kulub%'
              OR LOWER(s.sporcu_adi) LIKE '%kulüb%'
              OR LOWER(s.sporcu_adi) LIKE '%ilkokul%'
              OR LOWER(s.sporcu_adi) LIKE '%llkokul%'
              OR LOWER(s.sporcu_adi) LIKE '%ortaokul%'
              OR LOWER(s.sporcu_adi) LIKE '%lisesi%'
          )
        """
    ).fetchall()

    transfer_rows = []  # (yaris_id, eski_sp_id, yeni_sp_id, yeni_sp_adi, tip, ham_satir)
    new_sp_groups = defaultdict(list)  # (ath_norm, y_cins) -> list of (row, raw_ath, dy)
    touched_old_sp_ids = set()

    for r in rows:
        body = RANK_PREFIX_RE.sub("", r["ham_satir"].strip())
        body = TAG_PREFIX_RE.sub("", body)
        body = TIME_TAIL_RE.sub("", body)
        body = TAG_ANY_RE.sub(" ", body)
        body_clean = re.sub(r"\s+", " ", body).strip()
        body_n = norm_ascii(body_clean)

        club_names = []
        if r["kulup_id"] and r["kulup_id"] in clubs:
            club_names.append(norm_ascii(clubs[r["kulup_id"]]))
        club_names.append(norm_ascii(r["eski_sporcu_adi"]))

        ath_n = None
        for cn in club_names:
            if not cn:
                continue
            c_words = cn.split()
            for k in range(len(c_words), 1, -1):
                pref = " ".join(c_words[:k])
                if (" " + pref) in (" " + body_n):
                    idx = body_n.find(pref)
                    if idx > 3:
                        ath_n = body_n[:idx].strip()
                        break
            if ath_n:
                break

        if not ath_n:
            continue

        dy = None
        m_yr = YEAR_TAIL_RE.search(ath_n)
        if m_yr:
            dy = parse_year_2d(m_yr.group(1))
            ath_n = YEAR_TAIL_RE.sub("", ath_n).strip()

        if len(ath_n.split()) < 2 or len(ath_n.split()) > 4:
            continue
        if re.search(r"\d", ath_n) or re.search(r"\b(?:yas|takim|karma|bayrak|ferdi)\b", ath_n):
            continue
        if body_clean.count("-") >= 2:
            continue

        y_cins = norm_ascii(r["cinsiyet"])
        cands = [c for c in sp_by_norm.get(ath_n, []) if norm_ascii(c["cinsiyet"] or "") == y_cins]
        if len(cands) == 1:
            transfer_rows.append((r["id"], r["sporcu_id"], cands[0]["id"], cands[0]["sporcu_adi"], "MEVCUT_TEKIL", r["ham_satir"]))
            touched_old_sp_ids.add(r["sporcu_id"])
        elif len(cands) > 1:
            c_k = [c for c in cands if r["kulup_id"] and c["birincil_kulup_id"] == r["kulup_id"]]
            if len(c_k) == 1:
                transfer_rows.append((r["id"], r["sporcu_id"], c_k[0]["id"], c_k[0]["sporcu_adi"], "MEVCUT_KULUP", r["ham_satir"]))
                touched_old_sp_ids.add(r["sporcu_id"])
        else:
            # Orijinal harflerle raw_ath yakala
            tok_cnt = len(ath_n.split())
            raw_ath = " ".join(body_clean.split()[:tok_cnt])
            new_sp_groups[(ath_n, r["cinsiyet"])].append((r, raw_ath, dy))
            touched_old_sp_ids.add(r["sporcu_id"])

    with open(REPORT_DIR / "faz3_9_mevcut_sporcuya_aktar.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["yaris_id", "eski_sporcu_id", "yeni_sporcu_id", "yeni_sporcu_adi", "eslesme_tipi", "ham_satir"])
        for x in transfer_rows:
            w.writerow(x)

    with open(REPORT_DIR / "faz3_9_yeni_sporcu_olustur.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["onerilen_sporcu_adi", "cinsiyet", "dogum_yili", "kulup_id", "yaris_sayisi", "ornek_ham_satir"])
        for (ath_n, cins), items in sorted(new_sp_groups.items()):
            raw_name = format_athlete_name(items[0][1])
            dys = [it[2] for it in items if it[2] is not None]
            dy_val = dys[0] if dys else None
            kids = [it[0]["kulup_id"] for it in items if it[0]["kulup_id"] is not None]
            kid_val = kids[0] if kids else None
            w.writerow([raw_name, cins, dy_val, kid_val, len(items), items[0][0]["ham_satir"]])

    new_yaris_cnt = sum(len(v) for v in new_sp_groups.values())
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Mevcut sporcuya aktarilacak yaris satiri: {len(transfer_rows)}")
    print(f"Yeni olusturulacak tekil sporcu: {len(new_sp_groups)} (baglanacak yaris satiri: {new_yaris_cnt})")
    print(f"Toplam kurtarilacak yaris satiri: {len(transfer_rows) + new_yaris_cnt}")

    if args.apply:
        cur = conn.cursor()
        try:
            cur.execute("BEGIN")
            cur.executemany(
                "UPDATE yaris_sonuclari SET sporcu_id = ? WHERE id = ?",
                [(new_sid, yid) for yid, _, new_sid, _, _, _ in transfer_rows],
            )

            created_cnt = 0
            for (ath_n, cins), items in new_sp_groups.items():
                raw_name = format_athlete_name(items[0][1])
                sp_cins = "ERKEK" if cins == "Erkek" else "KADIN"
                dys = [it[2] for it in items if it[2] is not None]
                dy_val = dys[0] if dys else None
                kids = [it[0]["kulup_id"] for it in items if it[0]["kulup_id"] is not None]
                kid_val = kids[0] if kids else None
                cur.execute(
                    """
                    INSERT INTO sporcular (sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi)
                    VALUES (?, ?, ?, ?, 0)
                    """,
                    (raw_name, dy_val, sp_cins, kid_val),
                )
                new_sid = cur.lastrowid
                created_cnt += 1
                cur.executemany(
                    "UPDATE yaris_sonuclari SET sporcu_id = ? WHERE id = ?",
                    [(new_sid, it[0]["id"]) for it in items],
                )

            # 0 yarisi kalan eski Takim/Okul sporcularini temizle
            deleted_old = 0
            if touched_old_sp_ids:
                ph = ",".join("?" for _ in touched_old_sp_ids)
                empty_olds = [
                    r[0]
                    for r in cur.execute(
                        f"""
                        SELECT s.id FROM sporcular s
                        WHERE s.id IN ({ph})
                          AND NOT EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.sporcu_id = s.id)
                        """,
                        list(touched_old_sp_ids),
                    ).fetchall()
                ]
                if empty_olds:
                    ph2 = ",".join("?" for _ in empty_olds)
                    cur.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id IN ({ph2})", empty_olds)
                    cur.execute(f"DELETE FROM sporcular WHERE id IN ({ph2})", empty_olds)
                    deleted_old = len(empty_olds)

            conn.commit()
            print(f"Aktarim tamamlandi. Olusturulan yeni sporcu: {created_cnt}, silinen bos eski sporcu: {deleted_old}")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
