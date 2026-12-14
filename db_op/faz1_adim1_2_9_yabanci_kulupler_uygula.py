"""Faz 1 - Adım 1.2.9 (Uygulama): Yabancı kulüpler ve ülke takımlarının 'Yurtdışı' standardizasyonu.

- Yerli/milli istisnalar (8972 Alfa Swim, 5199 Pro Swimming Academy, 5767 TOG Swim Academy, 15119 TURKEY JR-W) hariç tutulur.
- Kalan 144 yabancı kulübün il sütunu 'Yurtdışı' yapılır.
- Bariz yabancı mükerrerler (Azerbaijan/AZƏRBAYCAN, Georgian Aquatic Sports..., Gold Swim Masters) birleştirilir.
"""
import csv
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

EXCLUDE_IDS = {8972, 5199, 5767, 15119}

# (source_id, target_id, canonical_name)
DUPLICATE_MERGES = [
    (23793, 347, "Azerbaijan"),          # AZƏRBAYCAN + Azerbaijan -> Azerbaijan
    (16199, 2799, "Georgian Aquatic Sports National Federation"),
    (2800, 2799, "Georgian Aquatic Sports National Federation"),
    (24212, 24150, "Gold Swim Masters"),
]


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    dry_csv = REPORT_DIR / "faz1_adim1_2_9_yabanci_kulupler_dry_run.csv"
    with open(dry_csv, encoding="utf-8-sig") as f:
        foreign_ids = [int(r["id"]) for r in csv.DictReader(f) if int(r["id"]) not in EXCLUDE_IDS]

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    applied = []

    # 1. Bariz mükerrer yabancı kulüpleri birleştir
    merged_sources = set()
    for src_id, tgt_id, canon_name in DUPLICATE_MERGES:
        src = cur.execute("SELECT kulup_adi, il FROM kulupler WHERE id = ?", (src_id,)).fetchone()
        tgt = cur.execute("SELECT kulup_adi, il FROM kulupler WHERE id = ?", (tgt_id,)).fetchone()
        if src and tgt:
            merge_club(cur, src_id, tgt_id)
            merged_sources.add(src_id)
            if tgt[0] != canon_name and not cur.execute("SELECT 1 FROM kulupler WHERE kulup_adi = ? AND id != ?", (canon_name, tgt_id)).fetchone():
                cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (canon_name, tgt_id))
            applied.append((src_id, src[0], src[1] or "", canon_name, "Yurtdışı", "BIRLESTIRILDI", tgt_id))

    # 2. Tüm yabancı kulüplerde il = 'Yurtdışı' yap
    for cid in foreign_ids:
        if cid in merged_sources:
            continue
        row = cur.execute("SELECT kulup_adi, il FROM kulupler WHERE id = ?", (cid,)).fetchone()
        if not row:
            continue
        cname, old_il = row
        if old_il != "Yurtdışı":
            cur.execute("UPDATE kulupler SET il = 'Yurtdışı' WHERE id = ?", (cid,))
            applied.append((cid, cname, old_il or "", cname, "Yurtdışı", "IL_GUNCELLENDI", ""))

    conn.commit()
    rem_k = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_9_yabanci_kulupler_uygulanan.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "onceki_kulup_adi", "onceki_il", "yeni_kulup_adi", "yeni_il", "islem", "hedef_id"])
        w.writerows(applied)

    print(f"[APPLY] İşlenen yabancı kulüp işlemi: {len(applied)} (Birleştirme={len(merged_sources)}, İl='Yurtdışı'={len(applied)-len(merged_sources)})")
    print(f"[APPLY] Kalan kulupler sayısı: {rem_k}")
    print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
