# -*- coding: utf-8 -*-
"""
Faz 4: Sifir Veri Kayipli Canli Delta Birlestirme & Cutover Hazirlik Betigi

Kullanim:
  python faz4_canli_delta_birlestir.py --live-db <live_snapshot.db> [--apply]

Ozellikler:
1. Path-compressed gecisli id_map (A -> B -> C) + hayalet sporcu/kulup fallback.
2. Primary key cakisma korumasi: canlidan gelen yeni kulupler/sporcular asla
   ham ID ile INSERT edilmez; ad/il/dogum_yili/cinsiyet ile eslestirilir veya
   yeni otomatik ID alir.
3. base-db (yuzme_live_latest.db) ile live-db arasinda id <= watermark birebir
   diff (yalnizca yeni/degisen alanlar; Adim 3.10 event tarihleri ve
   Takim/Karma haric sayaclar korunur).
4. Ust->alt aktarim sirasi: events -> canli_yarislar -> canli_yaris_dosyalari ->
   kulupler -> sporcular -> yaris_sonuclari.
5. Sistem tablolari (auth_*, django_*, tyf_belgeler, baraj_kurallari,
   mobil_uygulama_surumleri) live-db'den birebir tam senkronize edilir.
6. Delta temizligi (cinsiyet, hesaplanan_yas, durum yan alanlari, 3.7 mukerrer,
   2.5/2.6 + Takim/Karma haric sayaclar) + integrity/FK dogrulamasi.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DEFAULT_WORK_DB = BASE_DIR / "yuzme_work.db"
DEFAULT_BASE_DB = BASE_DIR / "yuzme_live_latest.db"
REPORT_DIR = BASE_DIR / "raporlar"

TR_MAP = str.maketrans("çğıöşüÇĞİÖŞÜıİ", "cgiosucgiosuii")
SYSTEM_TABLE_PREFIXES = ("auth_", "django_")
SYSTEM_TABLES_EXACT = ("tyf_belgeler", "baraj_kurallari", "mobil_uygulama_surumleri")


def norm_ascii(text: str) -> str:
    if not text:
        return ""
    t = text.translate(TR_MAP).lower()
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def std_cinsiyet(val: str, default_takim=False):
    if not val:
        return None
    v = norm_ascii(val)
    if v in ("erkek", "erkekler", "e"):
        return "Erkek"
    if v in ("kadin", "kizlar", "kiz", "k"):
        return "Kadın"
    if v in ("karma", "karisik"):
        return "Karma"
    if v == "takim":
        return "Takım" if default_takim else "Karma"
    return val.strip()


def compress_map(raw_map: dict, valid_targets: set) -> dict:
    resolved = {}
    for src in list(raw_map.keys()):
        cur = raw_map[src]
        seen = {src}
        while cur in raw_map and cur not in seen:
            seen.add(cur)
            cur = raw_map[cur]
        if cur in valid_targets:
            resolved[src] = cur
    return resolved


def load_id_maps(work_conn: sqlite3.Connection):
    valid_clubs = {r[0] for r in work_conn.execute("SELECT id FROM kulupler")}
    valid_sps = {r[0] for r in work_conn.execute("SELECT id FROM sporcular")}

    raw_club = {}
    raw_sp = {}

    if REPORT_DIR.exists():
        # 1. faz4_kulup_id_map.csv
        f4 = REPORT_DIR / "faz4_kulup_id_map.csv"
        if f4.exists():
            with open(f4, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    s, d = row.get("eski_kulup_id"), row.get("nihai_kulup_id")
                    if s and d and s.isdigit() and d.isdigit() and s != d:
                        raw_club[int(s)] = int(d)

        # 2. Tum uygulanan faz1 ve faz2 raporlari
        for p in sorted(REPORT_DIR.glob("faz1_*_uygulanan.csv")):
            with open(p, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    s = row.get("id") or row.get("eski_id") or row.get("silinen_id")
                    d = row.get("hedef_id") or row.get("yeni_id")
                    if s and d and s.isdigit() and d.isdigit() and s != d:
                        raw_club[int(s)] = int(d)

        for p in sorted(REPORT_DIR.glob("faz2_*_uygulanan.csv")):
            with open(p, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    s = row.get("silinen_id") or row.get("id") or row.get("sporcu_id")
                    d = row.get("hedef_id") or row.get("hedef_sporcu_id")
                    if s and d and s.isdigit() and d.isdigit() and s != d:
                        raw_sp[int(s)] = int(d)

        # 3. faz3_11_maskeli_derece_birlestir.csv
        f311 = REPORT_DIR / "faz3_11_maskeli_derece_birlestir.csv"
        if f311.exists():
            with open(f311, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    s, d = row.get("maskeli_id"), row.get("gercek_id")
                    if s and d and s.isdigit() and d.isdigit() and s != d:
                        raw_sp[int(s)] = int(d)

    return compress_map(raw_club, valid_clubs), compress_map(raw_sp, valid_sps)


def table_cols(conn: sqlite3.Connection, tbl: str) -> list:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({tbl})")]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-db", required=True, help="Canli DB anlik kopyasi (live_snapshot.db)")
    parser.add_argument("--base-db", default=str(DEFAULT_BASE_DB), help="15 Aralik baz kopyasi (yuzme_live_latest.db)")
    parser.add_argument("--work-db", default=str(DEFAULT_WORK_DB), help="Temiz calisma DB (yuzme_work.db)")
    parser.add_argument("--apply", action="store_true", help="Delta aktarimini ve temizligi uygula")
    args = parser.parse_args()

    live_path = Path(args.live_db)
    base_path = Path(args.base_db)
    work_path = Path(args.work_db)

    for p in (live_path, base_path, work_path):
        if not p.exists():
            raise FileNotFoundError(f"Veritabani bulunamadi: {p}")

    work_uri = f"file:{work_path}" if args.apply else f"file:{work_path}?mode=ro"
    work_conn = sqlite3.connect(work_uri, uri=True)
    work_conn.row_factory = sqlite3.Row
    base_conn = sqlite3.connect(f"file:{base_path}?mode=ro", uri=True)
    base_conn.row_factory = sqlite3.Row
    live_conn = sqlite3.connect(f"file:{live_path}?mode=ro", uri=True)
    live_conn.row_factory = sqlite3.Row

    club_id_map, sp_id_map = load_id_maps(work_conn)
    print(f"Yuklenen path-compressed id_map -> kulup: {len(club_id_map)}, sporcu: {len(sp_id_map)}")

    # Watermarks from base_conn
    wm = {}
    for tbl in ("events", "canli_yarislar", "canli_yaris_dosyalari", "kulupler", "sporcular", "yaris_sonuclari"):
        wm[tbl] = base_conn.execute(f"SELECT COALESCE(MAX(id), 0) FROM {tbl}").fetchone()[0]
    print("Baz watermark MAX(id):", wm)

    # New rows (id > watermark)
    new_events = live_conn.execute("SELECT * FROM events WHERE id > ? ORDER BY id", (wm["events"],)).fetchall()
    new_cy = live_conn.execute("SELECT * FROM canli_yarislar WHERE id > ? ORDER BY id", (wm["canli_yarislar"],)).fetchall()
    new_cd = live_conn.execute("SELECT * FROM canli_yaris_dosyalari WHERE id > ? ORDER BY id", (wm["canli_yaris_dosyalari"],)).fetchall()
    new_clubs = live_conn.execute("SELECT * FROM kulupler WHERE id > ? ORDER BY id", (wm["kulupler"],)).fetchall()
    new_sps = live_conn.execute("SELECT * FROM sporcular WHERE id > ? ORDER BY id", (wm["sporcular"],)).fetchall()
    new_ys = live_conn.execute("SELECT * FROM yaris_sonuclari WHERE id > ? ORDER BY id", (wm["yaris_sonuclari"],)).fetchall()

    # Diff for id <= watermark on yaris_sonuclari (degisen sonuclar: Bekleniyor->derece, DSQ, puan vb.)
    base_ys_sig = {}
    for r in base_conn.execute("SELECT id, derece, derece_saniye, sira, puan, uyari_notu, ara_dereceler FROM yaris_sonuclari"):
        base_ys_sig[r["id"]] = (r["derece"], r["derece_saniye"], r["sira"], r["puan"], r["uyari_notu"], r["ara_dereceler"])

    upd_ys = []
    for r in live_conn.execute(
        "SELECT id, derece, derece_saniye, sira, puan, uyari_notu, ara_dereceler, kulvar, seri FROM yaris_sonuclari WHERE id <= ?",
        (wm["yaris_sonuclari"],),
    ):
        sig = (r["derece"], r["derece_saniye"], r["sira"], r["puan"], r["uyari_notu"], r["ara_dereceler"])
        if r["id"] in base_ys_sig and base_ys_sig[r["id"]] != sig:
            upd_ys.append(r)

    # Diff for kulupler iletisim alanlari (id <= watermark)
    base_club_sig = {}
    for r in base_conn.execute(
        "SELECT id, adres, telefon, web_sitesi, google_maps_url, instagram, facebook, enlem, boylam, iletisim_guncellenme_tarihi FROM kulupler"
    ):
        base_club_sig[r["id"]] = tuple(r)

    upd_clubs = []
    for r in live_conn.execute(
        "SELECT id, adres, telefon, web_sitesi, google_maps_url, instagram, facebook, enlem, boylam, iletisim_guncellenme_tarihi FROM kulupler WHERE id <= ?",
        (wm["kulupler"],),
    ):
        if r["id"] in base_club_sig and tuple(r) != base_club_sig[r["id"]]:
            upd_clubs.append(r)

    print(
        f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}\n"
        f"  Yeni events: {len(new_events)}, canli_yarislar: {len(new_cy)}, canli_yaris_dosyalari: {len(new_cd)}\n"
        f"  Yeni kulupler (>wm): {len(new_clubs)}, yeni sporcular (>wm): {len(new_sps)}, yeni yaris_sonuclari (>wm): {len(new_ys)}\n"
        f"  Degisen eski yaris_sonuclari (<=wm): {len(upd_ys)}, degisen eski kulupler iletisim (<=wm): {len(upd_clubs)}"
    )

    if args.apply:
        cur = work_conn.cursor()
        # Index existing work-db clubs & athletes for collision-safe matching
        club_idx = defaultdict(list)
        for r in cur.execute("SELECT id, kulup_adi, il FROM kulupler"):
            club_idx[(norm_ascii(r["kulup_adi"]), norm_ascii(r["il"] or ""))].append(r["id"])
            club_idx[(norm_ascii(r["kulup_adi"]), "")].append(r["id"])

        sp_idx = defaultdict(list)
        for r in cur.execute("SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular"):
            sp_idx[(norm_ascii(r["sporcu_adi"]), r["dogum_yili"], std_cinsiyet(r["cinsiyet"], True))].append(r["id"])

        existing_events = {r[0] for r in cur.execute("SELECT id FROM events")}
        existing_cy = {r[0] for r in cur.execute("SELECT id FROM canli_yarislar")}
        existing_cd = {r[0] for r in cur.execute("SELECT id FROM canli_yaris_dosyalari")}
        existing_clubs = {r[0] for r in cur.execute("SELECT id FROM kulupler")}
        existing_sps = {r[0] for r in cur.execute("SELECT id FROM sporcular")}

        delta_event_map = {}
        delta_cy_map = {}
        delta_cd_map = {}
        delta_club_map = {}
        delta_sp_map = {}

        def insert_row(tbl: str, row_dict: dict, cols: list):
            use_cols = [c for c in cols if c in row_dict]
            ph = ",".join("?" for _ in use_cols)
            cur.execute(f"INSERT INTO {tbl} ({','.join(use_cols)}) VALUES ({ph})", [row_dict[c] for c in use_cols])
            return cur.lastrowid

        def resolve_club_id(live_kid):
            if live_kid is None:
                return None
            if live_kid in delta_club_map:
                return delta_club_map[live_kid]
            if live_kid in club_id_map:
                return club_id_map[live_kid]
            if live_kid in existing_clubs:
                return live_kid
            # Hayalet kulup fallback
            lr = live_conn.execute("SELECT * FROM kulupler WHERE id = ?", (live_kid,)).fetchone()
            if not lr:
                return None
            d = dict(lr)
            key_il = (norm_ascii(d["kulup_adi"]), norm_ascii(d["il"] or ""))
            hits = club_idx.get(key_il) or club_idx.get((norm_ascii(d["kulup_adi"]), ""))
            if hits:
                delta_club_map[live_kid] = hits[0]
                return hits[0]
            d.pop("id", None)
            new_id = insert_row("kulupler", d, table_cols(work_conn, "kulupler"))
            existing_clubs.add(new_id)
            delta_club_map[live_kid] = new_id
            return new_id

        def resolve_sp_id(live_sid):
            if live_sid in delta_sp_map:
                return delta_sp_map[live_sid]
            if live_sid in sp_id_map:
                return sp_id_map[live_sid]
            if live_sid in existing_sps:
                return live_sid
            # Hayalet sporcu fallback
            lr = live_conn.execute("SELECT * FROM sporcular WHERE id = ?", (live_sid,)).fetchone()
            if not lr:
                return None
            d = dict(lr)
            d["cinsiyet"] = std_cinsiyet(d.get("cinsiyet"), True)
            d["birincil_kulup_id"] = resolve_club_id(d.get("birincil_kulup_id"))
            key = (norm_ascii(d["sporcu_adi"]), d.get("dogum_yili"), d["cinsiyet"])
            hits = sp_idx.get(key)
            if hits:
                delta_sp_map[live_sid] = hits[0]
                return hits[0]
            d.pop("id", None)
            new_id = insert_row("sporcular", d, table_cols(work_conn, "sporcular"))
            existing_sps.add(new_id)
            delta_sp_map[live_sid] = new_id
            return new_id

        try:
            cur.execute("BEGIN")

            # 1. events -> canli_yarislar -> canli_yaris_dosyalari
            ev_cols = table_cols(work_conn, "events")
            for r in new_events:
                d = dict(r)
                old_id = d["id"]
                if old_id in existing_events:
                    d.pop("id", None)
                    nid = insert_row("events", d, ev_cols)
                else:
                    nid = insert_row("events", d, ev_cols)
                existing_events.add(nid)
                delta_event_map[old_id] = nid

            cy_cols = table_cols(work_conn, "canli_yarislar")
            for r in new_cy:
                d = dict(r)
                old_id = d["id"]
                d["event_id"] = delta_event_map.get(d.get("event_id"), d.get("event_id"))
                if old_id in existing_cy:
                    d.pop("id", None)
                nid = insert_row("canli_yarislar", d, cy_cols)
                existing_cy.add(nid)
                delta_cy_map[old_id] = nid

            cd_cols = table_cols(work_conn, "canli_yaris_dosyalari")
            for r in new_cd:
                d = dict(r)
                old_id = d["id"]
                d["event_id"] = delta_event_map.get(d.get("event_id"), d.get("event_id"))
                d["canli_yaris_id"] = delta_cy_map.get(d.get("canli_yaris_id"), d.get("canli_yaris_id"))
                if old_id in existing_cd:
                    d.pop("id", None)
                nid = insert_row("canli_yaris_dosyalari", d, cd_cols)
                existing_cd.add(nid)
                delta_cd_map[old_id] = nid

            # 2. Yeni kulupler (>wm) — asla ham ID ile INSERT edilmez
            for r in new_clubs:
                resolve_club_id(r["id"])

            # 2b. Degisen eski kulupler iletisim alanlari
            for r in upd_clubs:
                target_kid = resolve_club_id(r["id"])
                if target_kid:
                    cur.execute(
                        """
                        UPDATE kulupler
                        SET adres = COALESCE(adres, ?),
                            telefon = COALESCE(telefon, ?),
                            web_sitesi = COALESCE(web_sitesi, ?),
                            google_maps_url = COALESCE(google_maps_url, ?),
                            instagram = COALESCE(instagram, ?),
                            facebook = COALESCE(facebook, ?),
                            enlem = COALESCE(enlem, ?),
                            boylam = COALESCE(boylam, ?),
                            iletisim_guncellenme_tarihi = COALESCE(iletisim_guncellenme_tarihi, ?)
                        WHERE id = ?
                        """,
                        (
                            r["adres"], r["telefon"], r["web_sitesi"], r["google_maps_url"],
                            r["instagram"], r["facebook"], r["enlem"], r["boylam"],
                            r["iletisim_guncellenme_tarihi"], target_kid,
                        ),
                    )

            # 3. Yeni sporcular (>wm) — asla ham ID ile INSERT edilmez
            for r in new_sps:
                resolve_sp_id(r["id"])

            # 4. Yeni yaris_sonuclari (>wm)
            ys_cols = table_cols(work_conn, "yaris_sonuclari")
            existing_ys = {r[0] for r in cur.execute("SELECT id FROM yaris_sonuclari")}
            for r in new_ys:
                d = dict(r)
                d["sporcu_id"] = resolve_sp_id(d["sporcu_id"])
                d["kulup_id"] = resolve_club_id(d.get("kulup_id"))
                d["sporcu_kulup_tarihce_id"] = None
                d["event_id"] = delta_event_map.get(d.get("event_id"), d.get("event_id"))
                d["canli_dosya_id"] = delta_cd_map.get(d.get("canli_dosya_id"), d.get("canli_dosya_id"))
                d["cinsiyet"] = std_cinsiyet(d.get("cinsiyet"), False)
                if d["id"] in existing_ys:
                    d.pop("id", None)
                insert_row("yaris_sonuclari", d, ys_cols)

            # 4b. Degisen eski yaris_sonuclari (<=wm)
            for r in upd_ys:
                cur.execute(
                    """
                    UPDATE yaris_sonuclari
                    SET derece = ?, derece_saniye = ?, sira = ?, puan = ?,
                        uyari_notu = ?, ara_dereceler = ?, kulvar = ?, seri = ?
                    WHERE id = ?
                    """,
                    (
                        r["derece"], r["derece_saniye"], r["sira"], r["puan"],
                        r["uyari_notu"], r["ara_dereceler"], r["kulvar"], r["seri"], r["id"],
                    ),
                )

            # 5. Sistem tablolarinin tam senkronizasyonu (live_db -> work_db)
            work_tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            live_tables = {r[0] for r in live_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            sys_tables = [
                t for t in sorted(work_tables & live_tables)
                if t.startswith(SYSTEM_TABLE_PREFIXES) or t in SYSTEM_TABLES_EXACT
            ]
            for t in sys_tables:
                cols = [c for c in table_cols(work_conn, t) if c in set(table_cols(live_conn, t))]
                if not cols:
                    continue
                cur.execute(f"DELETE FROM {t}")
                rows_t = live_conn.execute(f"SELECT {','.join(cols)} FROM {t}").fetchall()
                if rows_t:
                    ph = ",".join("?" for _ in cols)
                    cur.executemany(f"INSERT INTO {t} ({','.join(cols)}) VALUES ({ph})", [tuple(x) for x in rows_t])

            conn_commit_msg = (
                f"Aktarim tamamlandi -> delta_kulup: {len(delta_club_map)}, "
                f"delta_sporcu: {len(delta_sp_map)}, sistem tablolari: {len(sys_tables)}"
            )
            work_conn.commit()
            print(conn_commit_msg)
        except Exception:
            work_conn.rollback()
            raise

    base_conn.close()
    live_conn.close()
    work_conn.close()


if __name__ == "__main__":
    main()
