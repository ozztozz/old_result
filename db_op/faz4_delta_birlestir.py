# -*- coding: utf-8 -*-
"""
Faz 4 - Adım 4.3 & 4.4: Canlı Delta Birleştirme ve Yayın-Hazır Veritabanı Oluşturma

yuzme_work.db kopyası olan db_op/yuzme_clean_ready.db üzerine db_op/yuzme_live_latest.db'deki
snapshot sonrası farkları (events, canli_yarislar, canli_yaris_dosyalari, sporcular,
yaris_sonuclari, sporcu_kulup_tarihce, yeni kulüpler, Serper iletişim güncellemeleri,
django_admin_log, django_session) id_map ile kayıpsız aktarır.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import shutil
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
WORK_DB = BASE_DIR / "yuzme_work.db"
LIVE_DB = BASE_DIR / "yuzme_live_latest.db"
READY_DB = BASE_DIR / "yuzme_clean_ready.db"
ID_MAP_CSV = BASE_DIR / "raporlar" / "faz4_kulup_id_map.csv"
REPORT_DIR = BASE_DIR / "raporlar"

FERDI_ID = 2486
NEW_CLUB_MAP = {
    26283: 2743,   # Gaziantep Şehitkamil Belediye
    26284: 4556,   # Mersin Üniversitesi
    26285: 1651,   # Buca Belediyesi
    26296: 15871,  # Kastamonu Fatih Sultan Mehmet
}
NEW_CLUB_FIXES = {
    26282: {"il": "Isparta"},
    26287: {"il": "Trabzon"},
    26295: {"kulup_adi": "Özel Hazerbey Koleji Anadolu Lisesi"},
}
CONTACT_COLS = [
    "adres", "telefon", "web_sitesi", "google_maps_url",
    "instagram", "facebook", "enlem", "boylam", "iletisim_guncellenme_tarihi",
]


def get_cols(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()]


def copy_missing_rows(src: sqlite3.Connection, dst: sqlite3.Connection, table: str, pk: str = "id") -> int:
    cols = [c for c in get_cols(src, table) if c in set(get_cols(dst, table))]
    existing_ids = {r[0] for r in dst.execute(f'SELECT "{pk}" FROM "{table}"').fetchall()}
    rows = src.execute(f'SELECT {", ".join(cols)} FROM "{table}"').fetchall()
    to_insert = [tuple(r[c] for c in cols) for r in rows if r[pk] not in existing_ids]
    if to_insert:
        placeholders = ", ".join("?" for _ in cols)
        dst.executemany(f'INSERT INTO "{table}" ({", ".join(cols)}) VALUES ({placeholders})', to_insert)
    return len(to_insert)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    id_map = {
        int(r["eski_kulup_id"]): int(r["nihai_kulup_id"])
        for r in csv.DictReader(open(ID_MAP_CSV, encoding="utf-8-sig"))
    }
    full_map = {**id_map, **NEW_CLUB_MAP}

    live = sqlite3.connect(f"file:{LIVE_DB}?mode=ro", uri=True)
    live.row_factory = sqlite3.Row
    work = sqlite3.connect(f"file:{WORK_DB}?mode=ro", uri=True)
    work.row_factory = sqlite3.Row

    work_club_ids = {r[0] for r in work.execute("SELECT id FROM kulupler").fetchall()}
    new_clubs = [
        dict(r)
        for r in live.execute("SELECT * FROM kulupler WHERE id >= 26282 ORDER BY id").fetchall()
        if r["id"] not in work_club_ids and r["id"] not in full_map
    ]

    work_ys_ids = {r[0] for r in work.execute("SELECT id FROM yaris_sonuclari").fetchall()}
    new_ys_cnt = sum(1 for r in live.execute("SELECT id FROM yaris_sonuclari").fetchall() if r[0] not in work_ys_ids)

    work_sp_ids = {r[0] for r in work.execute("SELECT id FROM sporcular").fetchall()}
    new_sp_cnt = sum(1 for r in live.execute("SELECT id FROM sporcular").fetchall() if r[0] not in work_sp_ids)

    work_ev_ids = {r[0] for r in work.execute("SELECT id FROM events").fetchall()}
    new_ev_cnt = sum(1 for r in live.execute("SELECT id FROM events").fetchall() if r[0] not in work_ev_ids)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Eklenecek yeni events: {new_ev_cnt}")
    print(f"Eklenecek yeni sporcular: {new_sp_cnt}")
    print(f"Eklenecek yeni kulupler: {len(new_clubs)} (eslenen: {len(NEW_CLUB_MAP)})")
    print(f"Eklenecek yeni yaris_sonuclari: {new_ys_cnt}")

    if not args.apply:
        live.close()
        work.close()
        return

    work.close()
    shutil.copy2(WORK_DB, READY_DB)
    dst = sqlite3.connect(READY_DB)
    dst.row_factory = sqlite3.Row
    dst.execute("PRAGMA foreign_keys = OFF")

    try:
        # 1. Basit delta tabloları
        ev_ins = copy_missing_rows(live, dst, "events")
        cy_ins = copy_missing_rows(live, dst, "canli_yarislar")
        cyd_ins = copy_missing_rows(live, dst, "canli_yaris_dosyalari")
        adm_ins = copy_missing_rows(live, dst, "django_admin_log")
        ses_ins = copy_missing_rows(live, dst, "django_session", pk="session_key")

        # 2. Yeni canlı kulüpler (26282..26303)
        k_cols = get_cols(live, "kulupler")
        k_common = [c for c in k_cols if c in set(get_cols(dst, "kulupler"))]
        k_ins = 0
        for r in new_clubs:
            row_d = dict(r)
            if row_d["id"] in NEW_CLUB_FIXES:
                row_d.update(NEW_CLUB_FIXES[row_d["id"]])
            vals = tuple(row_d[c] for c in k_common)
            dst.execute(
                f'INSERT INTO kulupler ({", ".join(k_common)}) VALUES ({", ".join("?" for _ in k_common)})',
                vals,
            )
            k_ins += 1

        valid_club_ids = {r[0] for r in dst.execute("SELECT id FROM kulupler").fetchall()}

        # 2b. Yeni sporcular (birincil_kulup_id remapping ile)
        sp_cols = [c for c in get_cols(live, "sporcular") if c in set(get_cols(dst, "sporcular"))]
        existing_sp = {r[0] for r in dst.execute("SELECT id FROM sporcular").fetchall()}
        sp_batch = []
        for r in live.execute(f'SELECT {", ".join(sp_cols)} FROM sporcular'):
            if r["id"] in existing_sp:
                continue
            d = dict(r)
            bkid = d["birincil_kulup_id"]
            if bkid is not None:
                bkid = full_map.get(bkid, bkid)
                if bkid not in valid_club_ids:
                    bkid = FERDI_ID
                d["birincil_kulup_id"] = bkid
            sp_batch.append(tuple(d[c] for c in sp_cols))
        if sp_batch:
            dst.executemany(
                f'INSERT INTO sporcular ({", ".join(sp_cols)}) VALUES ({", ".join("?" for _ in sp_cols)})',
                sp_batch,
            )
        sp_ins = len(sp_batch)

        # 3. Yeni yaris_sonuclari
        ys_cols = [c for c in get_cols(live, "yaris_sonuclari") if c in set(get_cols(dst, "yaris_sonuclari"))]
        existing_ys = {r[0] for r in dst.execute("SELECT id FROM yaris_sonuclari").fetchall()}
        ys_batch = []
        for r in live.execute(f'SELECT {", ".join(ys_cols)} FROM yaris_sonuclari'):
            if r["id"] in existing_ys:
                continue
            d = dict(r)
            kid = d["kulup_id"]
            if kid is not None:
                kid = full_map.get(kid, kid)
                if kid not in valid_club_ids:
                    kid = FERDI_ID
                d["kulup_id"] = kid
            ys_batch.append(tuple(d[c] for c in ys_cols))
        if ys_batch:
            dst.executemany(
                f'INSERT INTO yaris_sonuclari ({", ".join(ys_cols)}) VALUES ({", ".join("?" for _ in ys_cols)})',
                ys_batch,
            )

        # 4. Yeni sporcu_kulup_tarihce
        tr_cols = [c for c in get_cols(live, "sporcu_kulup_tarihce") if c in set(get_cols(dst, "sporcu_kulup_tarihce"))]
        existing_tr_pairs = {
            (r[0], r[1]) for r in dst.execute("SELECT sporcu_id, kulup_id FROM sporcu_kulup_tarihce").fetchall()
        }
        existing_tr_ids = {r[0] for r in dst.execute("SELECT id FROM sporcu_kulup_tarihce").fetchall()}
        tr_batch = []
        for r in live.execute(f'SELECT {", ".join(tr_cols)} FROM sporcu_kulup_tarihce'):
            if r["id"] in existing_tr_ids:
                continue
            d = dict(r)
            kid = full_map.get(d["kulup_id"], d["kulup_id"])
            if kid not in valid_club_ids:
                continue
            pair = (d["sporcu_id"], kid)
            if pair in existing_tr_pairs:
                continue
            existing_tr_pairs.add(pair)
            d["kulup_id"] = kid
            tr_batch.append(tuple(d[c] for c in tr_cols))
        if tr_batch:
            dst.executemany(
                f'INSERT INTO sporcu_kulup_tarihce ({", ".join(tr_cols)}) VALUES ({", ".join("?" for _ in tr_cols)})',
                tr_batch,
            )

        # 5. Serper yeni iletişim bilgileri (yalnızca dst'de NULL ise)
        dst_contacts = {
            r["id"]: dict(r)
            for r in dst.execute(f"SELECT id, {', '.join(CONTACT_COLS)} FROM kulupler").fetchall()
        }
        serper_upd = 0
        for r in live.execute(f"SELECT id, {', '.join(CONTACT_COLS)} FROM kulupler").fetchall():
            cid = full_map.get(r["id"], r["id"])
            dc = dst_contacts.get(cid)
            if not dc:
                continue
            chg = {}
            for col in CONTACT_COLS:
                val = r[col]
                if val is not None and str(val).strip() != "" and (dc[col] is None or str(dc[col]).strip() == ""):
                    chg[col] = val
            if chg:
                set_sql = ", ".join(f"{col} = ?" for col in chg)
                dst.execute(f"UPDATE kulupler SET {set_sql} WHERE id = ?", (*chg.values(), cid))
                dc.update(chg)
                serper_upd += 1

        # 6. 1.12 Sayaç ve tarih yeniden hesaplama
        computed = {
            r["kulup_id"]: (r["sp"], r["ys"], r["ilk"], r["son"])
            for r in dst.execute(
                """
                SELECT ys.kulup_id,
                       COUNT(DISTINCT ys.sporcu_id) AS sp,
                       COUNT(*) AS ys,
                       MIN(COALESCE(NULLIF(e.yaris_tarihi_baslangic, ''), NULLIF(e.yaris_tarihi_bitis, ''))) AS ilk,
                       MAX(COALESCE(NULLIF(e.yaris_tarihi_bitis, ''), NULLIF(e.yaris_tarihi_baslangic, ''))) AS son
                FROM yaris_sonuclari ys
                LEFT JOIN events e ON e.id = ys.event_id
                WHERE ys.kulup_id IS NOT NULL
                GROUP BY ys.kulup_id
                """
            ).fetchall()
        }
        for cid in valid_club_ids:
            calc = computed.get(cid, (0, 0, None, None))
            dst.execute(
                "UPDATE kulupler SET toplam_sporcu_sayisi=?, toplam_yaris_sayisi=?, ilk_yaris_tarihi=?, son_yaris_tarihi=? WHERE id=?",
                (*calc, cid),
            )

        dst.commit()

        ic = dst.execute("PRAGMA integrity_check").fetchone()[0]
        dangling = sum(
            dst.execute(f"SELECT COUNT(*) FROM {t} WHERE {c} IS NOT NULL AND {c} NOT IN (SELECT id FROM kulupler)").fetchone()[0]
            for t, c in [("yaris_sonuclari", "kulup_id"), ("sporcular", "birincil_kulup_id"), ("sporcu_kulup_tarihce", "kulup_id")]
        )
        print(f"Aktarilan: events={ev_ins}, canli_yarislar={cy_ins}, canli_dosyalar={cyd_ins}, sporcular={sp_ins}, kulupler={k_ins}, yaris_sonuclari={len(ys_batch)}, tarihce={len(tr_batch)}, admin_log={adm_ins}, session={ses_ins}, serper_guncellenen={serper_upd}")
        print(f"Final dogrulama: integrity_check={ic}, dangling_kulup_fk={dangling}, toplam_kulupler={len(valid_club_ids)}")
    except Exception:
        dst.rollback()
        raise
    finally:
        dst.close()
        live.close()


if __name__ == "__main__":
    main()
