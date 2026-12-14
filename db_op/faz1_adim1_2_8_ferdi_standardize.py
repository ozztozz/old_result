"""Faz 1 - Adım 1.2.8 (Seçenek A): Ferdi / Unattached / Bireysel kayıtlarının standardizasyonu.

- İl/bölge adı içerenler '<İl/Bölge> Ferdi' standardına çekilir ve aynı ile düşenler birleştirilir (il sütunu da güncellenir).
- İl adı olmayanlar ('Ferdi Sporcu', 'Ferdi Lisans', 'unattached', 'Bireysel') id=2486 ('Ferdi') altında birleştirilir.
- 6894 ('Ö.Beyoğlu Saint Benoit Fransız Lisesi Ferdi') okul olduğu için sonundaki 'Ferdi' temizlenir.
- 12461 ('ELKHODERI Ferdi') ve 13025 ('Rusya Ferdi') korunur / incelenir.

Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez.
"""
import argparse
import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club
from faz1_adim1_2_7_analig_il_karmasi_analiz import ILLER_TR, norm

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

FERDI_ID = 2486
IL_CANON = {norm(x): x for x in ILLER_TR}
IL_CANON["kuyahya"] = "Kütahya"
IL_CANON["alanya"] = "Alanya"
IL_CANON["manavgat"] = "Manavgat"
IL_CANON["marmaris"] = "Marmaris"

# İl adı olmayan saf Ferdi kayıtları
NO_CITY_FERDI_IDS = {2559, 2555, 1575, 25762}


def map_ferdi_target(cid: int, name: str):
    if cid == 2486:
        return ("Ferdi", None)
    if cid == 6894:
        return ("Özel Beyoğlu Saint Benoit Fransız Lisesi", "İstanbul")
    if cid in (12461, 13025):
        return (name, None)  # ELKHODERI Ferdi, Rusya Ferdi korunur
    if cid in NO_CITY_FERDI_IDS:
        return ("Ferdi", None)

    # Özel bölge / ilçe adları
    n = norm(name)
    if "istanbul anadolu" in n:
        return ("İstanbul Anadolu Ferdi", "İstanbul")
    if "istanbul avrupa" in n:
        return ("İstanbul Avrupa Ferdi", "İstanbul")
    if "alanya" in n:
        return ("Alanya Ferdi", "Antalya")
    if "manavgat" in n:
        return ("Manavgat Ferdi", "Antalya")
    if "marmaris" in n:
        return ("Marmaris Ferdi", "Muğla")
    if "tekirda" in n:
        return ("Tekirdağ Ferdi", "Tekirdağ")

    # Diğer tüm iller: adın içindeki ili bul
    cleaned = re.sub(r'(?i)(\bferd[iı]\b|lisansl[ıi]\s*sporcu|sporcu|\(|\)|\-)', ' ', name)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    nc = norm(cleaned)
    for k, proper in IL_CANON.items():
        if k == nc:
            il_val = proper if proper in ILLER_TR else None
            return (f"{proper} Ferdi", il_val)
    return (name, None)


def plan(cur):
    dry_csv = REPORT_DIR / "faz1_adim1_2_8_ferdi_dry_run.csv"
    with open(dry_csv, encoding="utf-8-sig") as f:
        ids = [int(r["id"]) for r in csv.DictReader(f)]

    ph = ",".join("?" for _ in ids)
    cur.execute(f"""
        SELECT k.id, k.kulup_adi, k.il,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        WHERE k.id IN ({ph})
        ORDER BY k.id
    """, ids)
    rows = cur.fetchall()

    cur.execute("SELECT id, kulup_adi FROM kulupler")
    existing_by_name = {cname: cid for cid, cname in cur.fetchall()}

    groups = defaultdict(list)
    for cid, old_name, old_il, ys_cnt, sp_cnt, tr_cnt in rows:
        target_name, target_il = map_ferdi_target(cid, old_name)
        groups[target_name].append((cid, old_name, old_il, target_il, ys_cnt, sp_cnt, tr_cnt))

    actions = []
    for target_name, items in sorted(groups.items()):
        if target_name == "Ferdi":
            master_id = FERDI_ID
            for cid, old_name, old_il, target_il, ys_cnt, sp_cnt, tr_cnt in items:
                if cid != master_id:
                    actions.append((cid, old_name, "Ferdi", "BIRLESTIRILDI", master_id, "", ys_cnt, sp_cnt, tr_cnt))
            continue

        ext_id = existing_by_name.get(target_name)
        if ext_id and ext_id not in {x[0] for x in items}:
            for cid, old_name, old_il, target_il, ys_cnt, sp_cnt, tr_cnt in items:
                actions.append((cid, old_name, target_name, "BIRLESTIRILDI", ext_id, target_il or "", ys_cnt, sp_cnt, tr_cnt))
            continue

        items.sort(key=lambda x: (0 if x[1] == target_name else 1, -x[4], x[0]))
        master_id, master_old, master_il, target_il, m_ys, m_sp, m_tr = items[0]
        for cid, old_name, old_il, _, ys_cnt, sp_cnt, tr_cnt in items[1:]:
            actions.append((cid, old_name, target_name, "BIRLESTIRILDI", master_id, target_il or "", ys_cnt, sp_cnt, tr_cnt))
        if master_old != target_name or (target_il and master_il != target_il):
            actions.append((master_id, master_old, target_name, "GUNCELLENDI", "", target_il or "", m_ys, m_sp, m_tr))

    return actions


def main():
    parser = argparse.ArgumentParser(description="1.2.8 Ferdi standardizasyonu (Seçenek A).")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        actions = plan(conn.cursor())
        conn.close()
        out_csv = REPORT_DIR / "faz1_adim1_2_8_ferdi_standardize_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "hedef_il", "ys_cnt", "sp_cnt", "tr_cnt"])
            w.writerows(actions)
        upd = sum(1 for a in actions if a[3] == "GUNCELLENDI")
        mrg = sum(1 for a in actions if a[3] == "BIRLESTIRILDI")
        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı. İşlem={len(actions)} (Güncelleme={upd}, Birleştirme={mrg})")
        for a in actions:
            print(f"  id={a[0]:5d} | {a[3]:13s} (hedef={str(a[4]):5s}) | {a[1]!r} -> {a[2]!r} (il={a[5]!r})")
        print(f"[DRY-RUN] Rapor: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        actions = plan(cur)
        for cid, old_name, new_name, op, target_id, target_il, ys_cnt, sp_cnt, tr_cnt in actions:
            if op == "BIRLESTIRILDI" and target_id:
                merge_club(cur, cid, int(target_id))
            else:
                if target_il:
                    cur.execute("UPDATE kulupler SET kulup_adi = ?, il = ? WHERE id = ?", (new_name, target_il, cid))
                else:
                    cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
        # Ferdi (2486) ulusal olduğu için il = NULL yap
        cur.execute("UPDATE kulupler SET il = NULL WHERE id = ?", (FERDI_ID,))
        conn.commit()
        rem_k = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()

        out_csv = REPORT_DIR / "faz1_adim1_2_8_ferdi_standardize_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "hedef_il", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
            w.writerows(actions)
        print(f"[APPLY] İşlenen kayıt: {len(actions)}")
        print(f"[APPLY] Kalan kulupler sayısı: {rem_k}")
        print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
