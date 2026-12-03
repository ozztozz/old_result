# -*- coding: utf-8 -*-
"""
normalize_names_in_merged.py
============================
database/yuzme_veritabani_merged.db içindeki sporcu ve kulüp isimlerini normalize eder:
1. Đ -> İ, đ -> i encoding düzeltmesi (sporcular ve kulupler).
2. Fazla boşluk temizliği (strip + çoklu boşluk -> tek boşluk).
3. sporcular.cinsiyet standardizasyonu ('Erkek' -> 'ERKEK', 'Kadın' -> 'KADIN').
4. Maskeli sporcu (...) sonuna yapışan DQ açıklamalarının temizlenmesi.
5. Takım kayıtlarının sonuna yapışan DQ açıklamalarının temizlenmesi.
6. Virgüllü sporcu adlarının ('Soyad, Ad' veya 'Ad, Soyad') virgülsüzleştirilmesi.
7. Normalize adı birebir aynı olan kulüplerin ve Takım kayıtlarının tekilleştirilmesi.
"""

import argparse
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

MERGED_DB = BASE_DIR / "database" / "yuzme_veritabani_merged.db"

RE_MASKED_DQ = re.compile(
    r"^(Maskeli sporcu \([^()]+?)\s*\((?:\d{1,2}:\d{2}\s*-\s*)?SW\s*\d+\.\d+.*$",
    re.I,
)
RE_TEAM_DQ = re.compile(
    r"^(.+?)\s+-\s+(?:Dönüşte|Bayrak takım|Sinyalden|Yüzülen her).*$",
    re.I,
)


def fold_tr(s: str) -> str:
    if not s:
        return ""
    m = {
        "ç": "c", "ğ": "g", "ı": "i", "İ": "i", "ö": "o", "ş": "s", "ü": "u",
        "Ç": "c", "Ğ": "g", "I": "i", "Ö": "o", "Ş": "s", "Ü": "u",
    }
    return re.sub(r"\s+", " ", "".join(m.get(c, c) for c in s)).strip().lower()


def fix_common_text(s: str) -> str:
    s = s.replace("Đ", "İ").replace("đ", "i")
    return re.sub(r"\s+", " ", s).strip()


def normalize_sporcu_name(name: str) -> str:
    s = fix_common_text(name)
    if s.startswith("Maskeli sporcu ("):
        m = RE_MASKED_DQ.match(s)
        if m:
            s = m.group(1).strip() + ")"
        return s

    m_team = RE_TEAM_DQ.match(s)
    if m_team:
        s = m_team.group(1).strip()

    if "," in s:
        parts = [p.strip() for p in s.split(",", 1)]
        p1, p2 = parts[0], parts[1]
        if p1 and p2:
            # Eğer ilk parça tamamen BÜYÜK HARF ve ikinci parça küçük harf içeriyorsa: SOYAD, Ad -> Ad SOYAD
            if p1 == p1.upper() and p2 != p2.upper():
                s = f"{p2} {p1}"
            else:
                s = f"{p1} {p2}"
            s = re.sub(r"\s+", " ", s).strip()
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=str, default=str(MERGED_DB))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    cur = conn.cursor()

    # 1. Kulüp adlarını normalize et
    club_updates = []
    for kid, kname in cur.execute("SELECT id, kulup_adi FROM kulupler").fetchall():
        if not kname:
            continue
        new_name = fix_common_text(kname)
        if new_name != kname:
            club_updates.append((new_name, kid, kname))

    # 2. Sporcu adlarını ve cinsiyetlerini normalize et
    sp_updates = []
    gender_updates = []
    for sid, sname, cins in cur.execute("SELECT id, sporcu_adi, cinsiyet FROM sporcular").fetchall():
        if sname:
            new_name = normalize_sporcu_name(sname)
            if new_name != sname:
                sp_updates.append((new_name, sid, sname))
        if cins in ("Erkek", "Kadın"):
            new_cins = "ERKEK" if cins == "Erkek" else "KADIN"
            gender_updates.append((new_cins, sid))

    print(f"[DRY-RUN={args.dry_run}]")
    print(f"  Kulup adi guncellenecek: {len(club_updates)}")
    for nn, kid, on in club_updates[:8]:
        print(f"    [{kid}] {on!r} -> {nn!r}")
    print(f"  Sporcu adi guncellenecek: {len(sp_updates)}")
    for nn, sid, on in sp_updates[:8]:
        print(f"    [{sid}] {on!r} -> {nn!r}")
    print(f"  Sporcu cinsiyet standardizasyonu: {len(gender_updates)}")

    if args.dry_run:
        # Tahmini kulüp dedup sayısı
        kl_groups = defaultdict(list)
        upd_map = {kid: nn for nn, kid, _ in club_updates}
        for kid, kname in cur.execute("SELECT id, kulup_adi FROM kulupler").fetchall():
            eff = upd_map.get(kid, kname or "")
            kl_groups[fold_tr(eff)].append(kid)
        dup_kl = sum(len(v) - 1 for v in kl_groups.values() if len(v) > 1)
        print(f"  Tahmini birlestirilecek mukerrer kulup: {dup_kl}")
        conn.close()
        return 0

    # --- UYGULA ---
    existing_club_by_name = {
        kname: kid for kid, kname in cur.execute("SELECT id, kulup_adi FROM kulupler").fetchall() if kname
    }
    merged_on_rename = 0
    for nn, kid, old_name in club_updates:
        target_id = existing_club_by_name.get(nn)
        if target_id is not None and target_id != kid:
            cur.execute("UPDATE yaris_sonuclari SET kulup_id = ? WHERE kulup_id = ?", (target_id, kid))
            cur.execute("UPDATE sporcular SET birincil_kulup_id = ? WHERE birincil_kulup_id = ?", (target_id, kid))
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id = ?", (kid,))
            cur.execute("DELETE FROM kulupler WHERE id = ?", (kid,))
            existing_club_by_name.pop(old_name, None)
            merged_on_rename += 1
        else:
            cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (nn, kid))
            existing_club_by_name.pop(old_name, None)
            existing_club_by_name[nn] = kid

    cur.executemany("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", [(nn, sid) for nn, sid, _ in sp_updates])
    cur.executemany("UPDATE sporcular SET cinsiyet = ? WHERE id = ?", gender_updates)

    # 3. Birebir normalize adı aynı olan kulüpleri birleştir
    kl_counts = dict(cur.execute("SELECT kulup_id, COUNT(*) FROM yaris_sonuclari WHERE kulup_id IS NOT NULL GROUP BY kulup_id").fetchall())
    kl_groups = defaultdict(list)
    for kid, kname, il in cur.execute("SELECT id, kulup_adi, il FROM kulupler").fetchall():
        if kname:
            kl_groups[fold_tr(kname)].append((kid, kname, il, kl_counts.get(kid, 0)))

    merged_clubs = 0
    for key, items in kl_groups.items():
        if len(items) < 2:
            continue
        # En çok sonucu olan -> Türkçe karakter içeren -> en düşük ID
        items.sort(key=lambda x: (-x[3], 0 if any(c in x[1] for c in "çğıİöşüÇĞÖŞÜ") else 1, x[0]))
        keeper_id = items[0][0]
        dup_ids = [x[0] for x in items[1:]]
        for did in dup_ids:
            cur.execute("UPDATE yaris_sonuclari SET kulup_id = ? WHERE kulup_id = ?", (keeper_id, did))
            cur.execute("UPDATE sporcular SET birincil_kulup_id = ? WHERE birincil_kulup_id = ?", (keeper_id, did))
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE kulup_id = ?", (did,))
            cur.execute("DELETE FROM kulupler WHERE id = ?", (did,))
            merged_clubs += 1

    # 4. Takım (cinsiyet='Takım') mükerrerlerini birleştir
    sp_counts = dict(cur.execute("SELECT sporcu_id, COUNT(*) FROM yaris_sonuclari WHERE sporcu_id IS NOT NULL GROUP BY sporcu_id").fetchall())
    team_groups = defaultdict(list)
    for sid, sname in cur.execute("SELECT id, sporcu_adi FROM sporcular WHERE cinsiyet = 'Takım'").fetchall():
        if sname:
            team_groups[fold_tr(sname)].append((sid, sname, sp_counts.get(sid, 0)))

    merged_teams = 0
    for key, items in team_groups.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda x: (-x[2], x[0]))
        keeper_id = items[0][0]
        for did, _, _ in items[1:]:
            cur.execute("UPDATE yaris_sonuclari SET sporcu_id = ? WHERE sporcu_id = ?", (keeper_id, did))
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (did,))
            cur.execute("DELETE FROM sporcular WHERE id = ?", (did,))
            merged_teams += 1

    # Sayaçları güncelle
    cur.execute(
        "UPDATE kulupler SET toplam_yaris_sayisi = COALESCE((SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id), 0), "
        "toplam_sporcu_sayisi = COALESCE((SELECT COUNT(DISTINCT y.sporcu_id) FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id), 0)"
    )

    conn.commit()
    conn.close()
    print(f"  Birlestirilen mukerrer kulup: {merged_clubs}")
    print(f"  Birlestirilen mukerrer takim: {merged_teams}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
