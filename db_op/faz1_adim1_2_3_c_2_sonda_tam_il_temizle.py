"""Faz 1 - Adım 1.2.3.c.2 (Alt Grup 4: 4_SONDA_TAM_IL): Sonda boşluk/nokta ile tam il adı olan kayıtlar.

88 kaydı şu sınıflara ayırır:
  - HARIC_TOHM / HARIC_FERDI / HARIC_1_2_6_B / HARIC_ZINCIR_OKUL / HARIC_OKUL_FARKLI_IL
  - BIRLESTIR_AYNI_IL / BIRLESTIR_GRUP_ICI / ISIM_GUNCELLE

Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez, CSV üretir.
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club
from faz1_adim1_2_3_c_2_tire_slash_il_temizle import ILLER, FOLD, ZINCIR_KW, OKUL_KW, norm, load_126b_ids

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

PAT = re.compile(r'([\s\.]+)(' + '|'.join(re.escape(x) for x in ILLER) + r')\.?$', re.IGNORECASE)
ZINCIR_EXTRA = ZINCIR_KW + ("bilnet", "simya", "aci", "açı", "kavram", "amerikankultur", "amerikan kultur")
GENERIC_CITY_REQ = {
    "genclik spor", "yuzme ihtisas", "yildizlar", "yildizlar yuzme", "akademispor",
    "buyuksehir elediye", "buyuksehir belediye", "buyuksehir belediyespor",
    "gsim", "tsyd", "dsi", "ykm spor", "spor kulubu", "yuzme", "yuzme kulubu",
}


def analyze(cur):
    leak_ids = load_126b_ids()
    cur.execute("""
        SELECT k.id, k.kulup_adi, k.il, k.okul_mu,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt,
               (SELECT COUNT(*) FROM sporcular s WHERE s.birincil_kulup_id = k.id) AS sp_cnt,
               (SELECT COUNT(*) FROM sporcu_kulup_tarihce t WHERE t.kulup_id = k.id) AS tr_cnt
        FROM kulupler k
        ORDER BY k.id
    """)
    rows = cur.fetchall()
    norm_map = {}
    for r in rows:
        norm_map.setdefault(norm(r[1]), []).append(r)

    planned = []
    new_name_first_id = {}

    for cid, name, il, okul_mu, ys_cnt, sp_cnt, tr_cnt in rows:
        if "*" in name:
            continue
        m = PAT.search(name)
        if not m or len(name) <= len(m.group(0)) + 3:
            continue
        # Tire/slash olmayanlar (onlar Alt Grup 3'teydi)
        prefix_raw = name[:m.start()].rstrip(" ")
        if "-" in m.group(1) or "/" in m.group(1) or "," in m.group(1) or prefix_raw.endswith(("-", "/", ",")):
            continue

        il_tok = m.group(2)
        il_norm = norm(il_tok)
        stripped = prefix_raw.strip()
        if m.group(1).startswith("."):
            stripped = stripped + "."
        if not stripped:
            continue

        # 1_TEKRAR_IL olanları hariç tut (Alt Grup 1'deydi; 818, 14413, 16017)
        if norm(stripped).startswith(il_norm + " ") or (" " + il_norm + " ") in (" " + norm(stripped) + " "):
            continue

        n_str = norm(stripped)
        if n_str in GENERIC_CITY_REQ:
            planned.append((cid, "HARIC_JENERIK_IL_ZORUNLU", name, stripped, il or "", "", "", ys_cnt, sp_cnt, tr_cnt))
            continue
        if n_str == "tohm" or n_str.startswith("tohm "):
            planned.append((cid, "HARIC_TOHM", name, stripped, il or "", "", "", ys_cnt, sp_cnt, tr_cnt))
            continue
        if n_str == "ferdi" or n_str.startswith("ferdi "):
            planned.append((cid, "HARIC_FERDI", name, stripped, il or "", "", "", ys_cnt, sp_cnt, tr_cnt))
            continue
        if cid in leak_ids or cid in {14143, 14184, 14214, 14220, 14633} or re.match(r'^(19[5-9]\d|20[0-2]\d)\b', stripped):
            planned.append((cid, "HARIC_1_2_6_B", name, stripped, il or "", "", "", ys_cnt, sp_cnt, tr_cnt))
            continue

        is_chain = any(k in n_str for k in ZINCIR_EXTRA)
        is_school = bool(okul_mu) or any(k in n_str for k in OKUL_KW)
        matches = [x for x in norm_map.get(n_str, []) if x[0] != cid]

        if is_chain:
            planned.append((cid, "HARIC_ZINCIR_OKUL", name, stripped, il or "", matches[0][0] if matches else "", matches[0][1] if matches else "", ys_cnt, sp_cnt, tr_cnt))
            continue

        if matches:
            tgt = matches[0]
            tgt_il = tgt[2] or ""
            src_il = il or norm(il_tok)
            same_il = (not tgt_il) or (norm(tgt_il) == il_norm) or (norm(tgt_il) == norm(src_il))
            if is_school and not same_il:
                planned.append((cid, "HARIC_OKUL_FARKLI_IL", name, stripped, il or "", tgt[0], f"{tgt[1]} ({tgt_il})", ys_cnt, sp_cnt, tr_cnt))
            else:
                planned.append((cid, "BIRLESTIR_AYNI_IL", name, tgt[1], il or "", tgt[0], tgt[1], ys_cnt, sp_cnt, tr_cnt))
        elif n_str in new_name_first_id:
            tgt_id, tgt_name, tgt_il = new_name_first_id[n_str]
            if is_school and tgt_il and il and norm(tgt_il) != norm(il):
                planned.append((cid, "HARIC_OKUL_FARKLI_IL", name, stripped, il or "", tgt_id, f"{tgt_name} ({tgt_il})", ys_cnt, sp_cnt, tr_cnt))
            else:
                planned.append((cid, "BIRLESTIR_GRUP_ICI", name, tgt_name, il or "", tgt_id, tgt_name, ys_cnt, sp_cnt, tr_cnt))
        else:
            new_name_first_id[n_str] = (cid, stripped, il or il_tok)
            planned.append((cid, "ISIM_GUNCELLE", name, stripped, il or "", "", "", ys_cnt, sp_cnt, tr_cnt))

    return planned


def main():
    parser = argparse.ArgumentParser(description="1.2.3.c.2 Alt Grup 4 (4_SONDA_TAM_IL) analizi/temizliği.")
    parser.add_argument("--apply", action="store_true", help="Yalnızca ISIM_GUNCELLE ve BIRLESTIR_AYNI_IL/GRUP_ICI kayıtlarını uygula")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        planned = analyze(conn.cursor())
        conn.close()
        out_csv = REPORT_DIR / "faz1_adim1_2_3_c_2_sonda_tam_il_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "sinif", "mevcut_kulup_adi", "aday_kulup_adi", "il", "hedef_id", "hedef_ad", "ys_cnt", "sp_cnt", "tr_cnt"])
            w.writerows(planned)

        counts = {}
        for p in planned:
            counts[p[1]] = counts.get(p[1], 0) + 1
        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı. Toplam: {len(planned)}")
        for k, v in sorted(counts.items()):
            print(f"  - {k}: {v}")
        print("\nTemiz uygulanabilir örnekler (ISIM_GUNCELLE / BIRLESTIR_AYNI_IL):")
        for p in [x for x in planned if x[1] in ("ISIM_GUNCELLE", "BIRLESTIR_AYNI_IL", "BIRLESTIR_GRUP_ICI")][:30]:
            print(f"  id={p[0]:6d} | {p[1]:18s} | {p[2]!r} -> {p[3]!r} (hedef={p[5]})")
        print(f"\n[DRY-RUN] Rapor: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        planned = analyze(cur)
        applied_rows = []
        for cid, sinif, old_name, new_name, il, hedef_id, hedef_ad, ys_cnt, sp_cnt, tr_cnt in planned:
            if sinif == "ISIM_GUNCELLE":
                existing = cur.execute("SELECT id FROM kulupler WHERE kulup_adi = ? AND id != ?", (new_name, cid)).fetchone()
                if existing:
                    merge_club(cur, cid, existing[0])
                    applied_rows.append((cid, sinif, old_name, new_name, "BIRLESTIRILDI", existing[0], ys_cnt, sp_cnt, tr_cnt))
                else:
                    cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (new_name, cid))
                    applied_rows.append((cid, sinif, old_name, new_name, "GUNCELLENDI", None, ys_cnt, sp_cnt, tr_cnt))
            elif sinif in ("BIRLESTIR_AYNI_IL", "BIRLESTIR_GRUP_ICI") and hedef_id:
                merge_club(cur, cid, int(hedef_id))
                applied_rows.append((cid, sinif, old_name, new_name, "BIRLESTIRILDI", int(hedef_id), ys_cnt, sp_cnt, tr_cnt))
        conn.commit()

        out_csv = REPORT_DIR / "faz1_adim1_2_3_c_2_sonda_tam_il_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "sinif", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "aktarilan_ys", "aktarilan_sp", "aktarilan_tr"])
            w.writerows(applied_rows)

        remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()
        print(f"[APPLY] İşlenen temiz kayıt sayısı: {len(applied_rows)}")
        print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
        print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
