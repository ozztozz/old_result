# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.2: Sembol/Etiket Temizliği, DSQ Metin Silme ve Soyadlı (.) Kayıtları Gerçek Sporcuyla Eşleştirme

Kapsam:
1. DSQ / TERK açıklama metni sporcu sütununa kaymış 49 sahte kayıt -> SIL_DSQ_METIN.
2. (T.D.), (Down), (Otizm) etiketleri ile '(. ' / ' (.' / ' (' artıkları temizlenir.
3. '(. ' / ' (.' soyad kayıtları, aynı (soyad, dogum_yili, cinsiyet, il) üzerinden gerçek tam adlı
   tekil sporcusuyla eşleşirse -> BIRLESTIR_GERCEK_SPORCU; eşleşemezse adı temizlenir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))

from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete, norm_key

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

DSQ_FAKE_RE = re.compile(
    r"(?:döndüğünden|bozduğundan|olduğundan|yaptığından|dokunmadığından|çıkmadığından|"
    r"yapılmadığından|kesmediğinden|olmadığından|BAŞLANGIÇTA|METEREDE|METREDEYARIŞ)",
    re.IGNORECASE,
)
TAG_RE = re.compile(r"\((?:T\.?D\.?|Down|Otizm)\)", re.IGNORECASE)
EDGE_PAREN_RE = re.compile(r"^(?:\(\.\s*)|(?:\s*\(\.|\s*\()$")

SCHOOL_SPLIT_MAP = {
    149068: ("DEMİRKAYIK", 360, "Abdulhakim Arvasi Ortaokulu"),
    149139: ("GÖĞEBAKAN", 7457, "Özel Eryaman Artıfen Koleji Ortaokulu"),
    157722: ("TUNÇYÜREKLİ", 4453, "Mehmet Emin Yurdakul Ortaokulu"),
}


def clean_symbol_name(name: str) -> str:
    s = TAG_RE.sub(" ", name)
    s = EDGE_PAREN_RE.sub("", s)
    s = EDGE_PAREN_RE.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    all_sp = conn.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet, s.birincil_kulup_id, k.il
        FROM sporcular s
        LEFT JOIN kulupler k ON k.id = s.birincil_kulup_id
        ORDER BY s.id
        """
    ).fetchall()

    by_norm = defaultdict(list)
    by_surname = defaultdict(list)
    for r in all_sp:
        name = r["sporcu_adi"] or ""
        if name.startswith("Maskeli sporcu"):
            continue
        k = norm_key(name)
        if k:
            by_norm[k].append(dict(r))
        if not EDGE_PAREN_RE.search(name) and r["dogum_yili"] is not None:
            toks = [t for t in name.split() if t]
            if len(toks) >= 2:
                sk = (norm_key(toks[-1]), r["dogum_yili"], (r["cinsiyet"] or "").upper())
                by_surname[sk].append(dict(r))

    actions = []
    for r in all_sp:
        sid = r["id"]
        name = r["sporcu_adi"] or ""
        if name.startswith("Maskeli sporcu"):
            continue

        if DSQ_FAKE_RE.search(name):
            ys_cnt = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,)).fetchone()[0]
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": "",
                "dogum_yili": r["dogum_yili"] or "",
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "SIL_DSQ_METIN",
                "hedef_id": "",
                "hedef_ad": f"ys={ys_cnt}",
            })
            continue

        if sid in SCHOOL_SPLIT_MAP:
            soyad, kulup_id, kulup_adi = SCHOOL_SPLIT_MAP[sid]
            actions.append({
                "id": sid,
                "eski_ad": name,
                "yeni_ad": soyad,
                "dogum_yili": r["dogum_yili"] or "",
                "cinsiyet": r["cinsiyet"] or "",
                "islem": "OKUL_AYIR_VE_BAGLA",
                "hedef_id": kulup_id,
                "hedef_ad": kulup_adi,
            })
            continue

        new_name = clean_symbol_name(name)
        if new_name == name or not new_name:
            continue

        dy = r["dogum_yili"]
        c_val = r["cinsiyet"]

        # Tam ad eşleşmesi (yalnızca çok kelimeli tam adlar için; tek kelimeli soyad birleştirmeleri 2.2.4'e bırakılır)
        if " " in new_name:
            nk = norm_key(new_name)
            cands = [
                c for c in by_norm.get(nk, [])
                if c["id"] != sid
                and (dy is None or c["dogum_yili"] is None or c["dogum_yili"] == dy)
                and (not c_val or not c["cinsiyet"] or c_val.upper() == c["cinsiyet"].upper())
            ]
            if len(cands) == 1:
                t = cands[0]
                actions.append({
                    "id": sid,
                    "eski_ad": name,
                    "yeni_ad": new_name,
                    "dogum_yili": dy or "",
                    "cinsiyet": c_val or "",
                    "islem": "BIRLESTIR",
                    "hedef_id": t["id"],
                    "hedef_ad": t["sporcu_adi"],
                })
                continue

        actions.append({
            "id": sid,
            "eski_ad": name,
            "yeni_ad": new_name,
            "dogum_yili": dy or "",
            "cinsiyet": c_val or "",
            "islem": "AD_TEMIZLE",
            "hedef_id": sid,
            "hedef_ad": new_name,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_2_sembol_dsq_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "yeni_ad", "dogum_yili", "cinsiyet", "islem", "hedef_id", "hedef_ad"],
        )
        w.writeheader()
        w.writerows(actions)

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(
        f"Toplam islem: {len(actions)} ("
        f"SIL_DSQ_METIN: {sum(1 for a in actions if a['islem']=='SIL_DSQ_METIN')}, "
        f"OKUL_AYIR_VE_BAGLA: {sum(1 for a in actions if a['islem']=='OKUL_AYIR_VE_BAGLA')}, "
        f"BIRLESTIR: {sum(1 for a in actions if a['islem']=='BIRLESTIR')}, "
        f"AD_TEMIZLE: {sum(1 for a in actions if a['islem']=='AD_TEMIZLE')})"
    )
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                sid = a["id"]
                if a["islem"] == "SIL_DSQ_METIN":
                    cur.execute("DELETE FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcular WHERE id = ?", (sid,))
                elif a["islem"] == "OKUL_AYIR_VE_BAGLA":
                    kid = int(a["hedef_id"])
                    cur.execute(
                        "UPDATE sporcular SET sporcu_adi = ?, birincil_kulup_id = COALESCE(birincil_kulup_id, ?) WHERE id = ?",
                        (a["yeni_ad"], kid, sid),
                    )
                    cur.execute(
                        "UPDATE yaris_sonuclari SET kulup_id = ? WHERE sporcu_id = ? AND kulup_id IS NULL",
                        (kid, sid),
                    )
                elif a["islem"] == "AD_TEMIZLE":
                    cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (a["yeni_ad"], sid))
                elif a["islem"] == "BIRLESTIR":
                    merge_athlete(cur, sid, int(a["hedef_id"]))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise
    conn.close()


if __name__ == "__main__":
    main()
