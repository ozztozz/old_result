"""Faz 1 - Adım 1.2.1 (Onaylı Uygulama): kulup_adi tırnak ve baş/son gürültü noktalama temizliği.

Sadece kullanıcı tarafından onaylanan 7 kayıt güncellenir/birleştirilir.
11781, 11787, 11788 kayıtlarına dokunulmaz (Adım 1.2.6 kapsamında bırakılır).
Her işlem sonrası db_op/raporlar/ altına rapor CSV kaydedilir.
"""
import argparse
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

APPROVED_UPDATES = {
    11876: "Yalova Geleneksel Eğitim",
    11877: "Olimpik Dolphin Spor Kulübü",
    15090: "Barakuda",
    15616: "Viranşehir 75. Yıl Ortaokulu",
    15773: "Özel Türk Ortaokulu",
    19002: "Hasim Iscan İlkokulu",
    26101: "Antalya Toplum Koleji",
}

CONTACT_COLS = [
    "il", "adres", "telefon", "web_sitesi", "google_maps_url",
    "instagram", "facebook", "iletisim_guncellenme_tarihi", "enlem", "boylam",
]


def merge_club(cur, source_id: int, target_id: int):
    """source_id kulübünü tüm FK'ları ve dolu meta verileriyle target_id'ye birleştirir."""
    # 1. Dolu iletişim/konum alanlarını target_id'ye aktar (target NULL ise)
    cur.execute(f"SELECT {', '.join(CONTACT_COLS)} FROM kulupler WHERE id = ?", (source_id,))
    src_vals = cur.fetchone()
    cur.execute(f"SELECT {', '.join(CONTACT_COLS)} FROM kulupler WHERE id = ?", (target_id,))
    tgt_vals = cur.fetchone()
    if src_vals and tgt_vals:
        updates = []
        params = []
        for col, s_val, t_val in zip(CONTACT_COLS, src_vals, tgt_vals):
            if (t_val is None or t_val == "") and (s_val is not None and s_val != ""):
                updates.append(f"{col} = ?")
                params.append(s_val)
        if updates:
            params.append(target_id)
            cur.execute(f"UPDATE kulupler SET {', '.join(updates)} WHERE id = ?", params)

    # 2. yaris_sonuclari.kulup_id aktarımı
    cur.execute("UPDATE yaris_sonuclari SET kulup_id = ? WHERE kulup_id = ?", (target_id, source_id))

    # 3. sporcular.birincil_kulup_id aktarımı
    cur.execute("UPDATE sporcular SET birincil_kulup_id = ? WHERE birincil_kulup_id = ?", (target_id, source_id))

    # 4. sporcu_kulup_tarihce aktarımı (UNIQUE(sporcu_id, kulup_id) çakışma kontrolü ile)
    cur.execute("SELECT id, sporcu_id FROM sporcu_kulup_tarihce WHERE kulup_id = ?", (source_id,))
    for tr_id, sporcu_id in cur.fetchall():
        cur.execute(
            "SELECT id FROM sporcu_kulup_tarihce WHERE sporcu_id = ? AND kulup_id = ?",
            (sporcu_id, target_id),
        )
        existing_tr = cur.fetchone()
        if existing_tr:
            target_tr_id = existing_tr[0]
            cur.execute(
                "UPDATE yaris_sonuclari SET sporcu_kulup_tarihce_id = ? WHERE sporcu_kulup_tarihce_id = ?",
                (target_tr_id, tr_id),
            )
            cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE id = ?", (tr_id,))
        else:
            cur.execute("UPDATE sporcu_kulup_tarihce SET kulup_id = ? WHERE id = ?", (target_id, tr_id))

    # 5. Kaynak kulübü sil
    cur.execute("DELETE FROM kulupler WHERE id = ?", (source_id,))


def plan_actions(cur):
    actions = []
    for cid, new_name in APPROVED_UPDATES.items():
        cur.execute("""
            SELECT k.kulup_adi,
                   (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id),
                   (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id),
                   (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id)
            FROM kulupler k WHERE k.id = ?
        """, (cid,))
        row = cur.fetchone()
        if not row:
            continue
        old_name, ys_cnt, sp_cnt, tr_cnt = row
        cur.execute("SELECT id FROM kulupler WHERE kulup_adi = ? AND id != ?", (new_name, cid))
        existing = cur.fetchone()
        if existing:
            actions.append((cid, old_name, new_name, "BIRLESTIRILDI", existing[0], ys_cnt, sp_cnt, tr_cnt))
        else:
            actions.append((cid, old_name, new_name, "GUNCELLENDI", None, ys_cnt, sp_cnt, tr_cnt))
    return actions


def main():
    parser = argparse.ArgumentParser(description="Adım 1.2.1 onaylı 7 kayıt güncellemesi.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        actions = plan_actions(cur)
        conn.close()
        for a in actions:
            print(f"[DRY-RUN] id={a[0]} | {a[3]} (hedef={a[4]}) | {a[1]!r} -> {a[2]!r} | ys={a[5]} sp={a[6]} tr={a[7]}")
        return

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    actions = plan_actions(cur)
    for cid, old_name, new_name, op, target_id, ys_cnt, sp_cnt, tr_cnt in actions:
        if op == "BIRLESTIRILDI" and target_id is not None:
            merge_club(cur, cid, target_id)
        else:
            cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
    conn.commit()

    out_csv = REPORT_DIR / "faz1_adim1_2_1_gurultu_noktalama_uygulanan.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
        writer.writerows(actions)

    remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
    conn.close()
    print(f"[APPLY] İşlenen kayıt sayısı: {len(actions)}")
    print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
    print(f"[APPLY] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
