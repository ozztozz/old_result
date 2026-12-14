"""Faz 1 - Adım 1.2.7 (Alt Uygulama 1): SADECE_IL_ADI (45) ve IL_KARMASI_KW (75) standardizasyonu.

Hiçbir yarış sonucu, müsabaka veya sporcu silinmez.
Tüm il karması kayıtları '<İl> İl Karması' standardına çekilir (İstanbul Anadolu/Avrupa ve KKTC Karması korunur)
ve aynı il karmasına düşen mükerrer kulüpler merge_club ile birleştirilir.
"""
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

IL_CANON = {norm(x): x for x in ILLER_TR}
IL_CANON["afyon"] = "Afyonkarahisar"
IL_CANON["icel"] = "Mersin"


def canonical_karma_name(name: str):
    if name in ("İstanbul Anadolu İl Karması", "İstanbul Avrupa İl Karması"):
        return name
    if norm(name) == "kktc karmasi":
        return "KKTC Karması"
    n = norm(name)
    if n in IL_CANON:
        return f"{IL_CANON[n]} İl Karması"
    m = re.match(r'^([A-ZÇĞİÖŞÜa-zçğıöşü]+)\s+(?:İl\s+)?Karması$', name, re.IGNORECASE)
    if m:
        il_n = norm(m.group(1))
        il_proper = IL_CANON.get(il_n, m.group(1).capitalize())
        return f"{il_proper} İl Karması"
    return name


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    dry_csv = REPORT_DIR / "faz1_adim1_2_7_analig_il_karmasi_dry_run.csv"
    with open(dry_csv, encoding="utf-8-sig") as f:
        target_ids = [int(r["id"]) for r in csv.DictReader(f) if r["kategori"] in ("SADECE_IL_ADI", "IL_KARMASI_KW")]

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    ph = ",".join("?" for _ in target_ids)
    cur.execute(f"""
        SELECT k.id, k.kulup_adi,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        WHERE k.id IN ({ph})
        ORDER BY k.id
    """, target_ids)
    rows = cur.fetchall()

    groups = defaultdict(list)
    for cid, old_name, ys_cnt, sp_cnt, tr_cnt in rows:
        canon = canonical_karma_name(old_name)
        groups[canon].append((cid, old_name, ys_cnt, sp_cnt, tr_cnt))

    # Ayrıca veritabanında bu kanonik isim zaten başka ID ile varsa kontrol et
    cur.execute("SELECT id, kulup_adi FROM kulupler")
    existing_by_name = {cname: cid for cid, cname in cur.fetchall()}

    applied = []
    for canon, items in sorted(groups.items()):
        # En çok yarışa sahip olanı (veya halihazırda kanonik ada sahip olanı) ana kulüp seç
        items.sort(key=lambda x: (0 if x[1] == canon else 1, -x[2], x[0]))
        master_id, master_old, m_ys, m_sp, m_tr = items[0]

        ext_id = existing_by_name.get(canon)
        if ext_id and ext_id != master_id and ext_id not in {x[0] for x in items}:
            # Dışarıda zaten aynı kanonik isim varsa hepsini ona birleştir
            for cid, old_name, ys_cnt, sp_cnt, tr_cnt in items:
                merge_club(cur, cid, ext_id)
                applied.append((cid, old_name, canon, "BIRLESTIRILDI", ext_id, ys_cnt, sp_cnt, tr_cnt))
            continue

        # Önce gruptaki diğerlerini master_id'ye birleştir (isim çakışması olmasın diye önce merge)
        for cid, old_name, ys_cnt, sp_cnt, tr_cnt in items[1:]:
            merge_club(cur, cid, master_id)
            applied.append((cid, old_name, canon, "BIRLESTIRILDI", master_id, ys_cnt, sp_cnt, tr_cnt))

        if master_old != canon:
            cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (canon, master_id))
            applied.append((master_id, master_old, canon, "GUNCELLENDI", "", m_ys, m_sp, m_tr))

    conn.commit()
    rem_k = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
    conn.close()

    out_csv = REPORT_DIR / "faz1_adim1_2_7_il_karmasi_uygulanan.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
        w.writerows(applied)

    upd_c = sum(1 for a in applied if a[3] == "GUNCELLENDI")
    mrg_c = sum(1 for a in applied if a[3] == "BIRLESTIRILDI")
    print(f"[APPLY] İşlenen kayıt: {len(applied)} (Güncellenen: {upd_c}, Birleştirilen: {mrg_c})")
    print(f"[APPLY] Kalan kulupler sayısı: {rem_k}")
    print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
