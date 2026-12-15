# -*- coding: utf-8 -*-
"""
Faz 4 - Adım 4.1: Kümülatif kulup_id_map Çıkarılması ve Doğrulanması

db_op/raporlar/*uygulanan*.csv dosyalarındaki tüm kulüp birleştirmelerini tarar,
zincirleme birleşmeleri (A -> B -> C) son hedefe çözer ve db_op/raporlar/faz4_kulup_id_map.csv üretir.
"""
import csv
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
REPORT_DIR = BASE_DIR / "raporlar"
WORK_DB = BASE_DIR / "yuzme_work.db"
ORIG_DB = BASE_DIR.parent / "database" / "yuzme_server_copy.db"
OUT_CSV = REPORT_DIR / "faz4_kulup_id_map.csv"


def main():
    direct_map: dict[int, int] = {7757: 26105}
    source_step: dict[int, str] = {7757: "manual_bridge_26105"}
    deleted_ids: set[int] = set()

    for p in sorted(REPORT_DIR.glob("*uygulanan*.csv")):
        with open(p, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            continue

        if p.name == "faz1_adim1_2_6_a_skor_kaymasi_uygulanan.csv":
            for r in rows:
                s = r.get("eski_kulup_id", "").strip()
                t = r.get("hedef_kulup_id", "").strip()
                if s.isdigit() and t.isdigit() and int(s) != int(t):
                    direct_map[int(s)] = int(t)
                    source_step[int(s)] = p.name
            continue

        if p.name == "faz1_adim1_5_serper_celiski_uygulanan.csv":
            for r in rows:
                if r.get("islem") == "BIRLESTIR":
                    m = re.search(r"->\s*(\d+)", r.get("detay", ""))
                    if m and r.get("id", "").isdigit():
                        sid, tid = int(r["id"]), int(m.group(1))
                        if sid != tid:
                            direct_map[sid] = tid
                            source_step[sid] = p.name
            continue

        for r in rows:
            islem = (r.get("islem") or "").upper()
            if islem == "SIL_TARIHCE":
                continue
            sid_s = (r.get("id") or "").strip()
            tid_s = (r.get("hedef_id") or "").strip()
            if not sid_s.isdigit():
                continue
            sid = int(sid_s)
            if "SIL" in islem and not tid_s:
                deleted_ids.add(sid)
                continue
            if tid_s.isdigit():
                tid = int(tid_s)
                if sid != tid:
                    direct_map[sid] = tid
                    source_step[sid] = p.name

    # Zincirleme çözümleme (A -> B -> C)
    resolved: dict[int, int] = {}
    for sid in sorted(direct_map):
        cur = direct_map[sid]
        seen = {sid}
        while cur in direct_map and cur not in seen:
            seen.add(cur)
            cur = direct_map[cur]
        resolved[sid] = cur

    conn = sqlite3.connect(f"file:{WORK_DB}?mode=ro", uri=True)
    work_ids = {r[0] for r in conn.execute("SELECT id FROM kulupler").fetchall()}
    work_names = {r[0]: r[1] for r in conn.execute("SELECT id, kulup_adi FROM kulupler").fetchall()}
    conn.close()

    broken = [(s, t) for s, t in resolved.items() if t not in work_ids]
    still_in_work = [(s, t) for s, t in resolved.items() if s in work_ids]

    missing_from_orig = set()
    if ORIG_DB.exists():
        oconn = sqlite3.connect(f"file:{ORIG_DB}?mode=ro", uri=True)
        orig_ids = {r[0] for r in oconn.execute("SELECT id FROM kulupler").fetchall()}
        oconn.close()
        missing_from_orig = orig_ids - work_ids - set(resolved.keys()) - deleted_ids

    with open(OUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["eski_kulup_id", "nihai_kulup_id", "nihai_kulup_adi", "kaynak_rapor"],
        )
        w.writeheader()
        for sid, tid in sorted(resolved.items()):
            w.writerow({
                "eski_kulup_id": sid,
                "nihai_kulup_id": tid,
                "nihai_kulup_adi": work_names.get(tid, ""),
                "kaynak_rapor": source_step.get(sid, ""),
            })

    print(f"Toplam eslenen eski_kulup_id: {len(resolved)}")
    print(f"Silinen (hedefsiz) kulup: {len(deleted_ids)}")
    print(f"Mevcut work DB kulupler: {len(work_ids)}")
    print(f"Hedefi work DB'de bulunamayan (kirik): {len(broken)}")
    print(f"eski_id hala work DB'de duran: {len(still_in_work)}")
    if ORIG_DB.exists():
        print(f"Orijinal snapshot'tan eksik/acikta kalan ID: {len(missing_from_orig)}")
        if missing_from_orig:
            print("  Ornekler:", sorted(missing_from_orig)[:15])
    print(f"Cikti: {OUT_CSV}")


if __name__ == "__main__":
    main()
