# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.11: Kısa, Şüpheli Rakamlı, Paralimpik Ön Ekli ve Kaymış Kulüp Kayıtlarının Temizlenmesi

Kapsam:
1. Paralimpik sınıf kodu ön eki (S1..S14, SB1..SB14, SM1..SM14) taşıyan kulüp/ülke kayıtları:
   - Ön eki temizle; hedef ad veritabanında varsa birleştir, yoksa yeniden adlandır.
2. OCR / yapışık rakam / e-posta bozulmaları:
   - 21307 'Fmv 1sik Okulları' -> 2614 'Fmv Işık Okulları' (birleştir)
   - 18845 'Yıldızkent Borsa İstanbul Ortaokul2500' -> 'Yıldızkent Borsa İstanbul Ortaokulu'
   - 1880 'Cengizhanilkokulu06©Gmail.Com' -> 'Cengizhan İlkokulu'
3. Kırık kısa adlar:
   - 18843 'Sa' -> 18708 'Sabancı Ortaokulu' (birleştir)
   - 10198 't Kulübü' -> 2486 'Ferdi' (birleştir)
4. 2-sütun PDF sporcu adı+yaşı kaymaları (10 kayıt) ve KISA_AD soyad kaymaları (15 kayıt):
   - Bağlı sporcunun doğrulanmış gerçek kulübüne (yoksa 2486 Ferdi'ye) aktar ve sahte kulüp kaydını sil/birleştir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

PARA_RE = re.compile(r"^(?:S|SB|SM)\d{1,2}\s+(.+)$")

NAME_AGE_SHIFT_IDS = {22203, 22204, 22205, 22206, 22224, 22642, 22643, 25262, 25435, 25436}
SHORT_SURNAME_IDS = {
    13524, 13541, 13543, 13556, 13571, 13573, 13574, 13580,
    13582, 13625, 13638, 13640, 13642, 13653, 13656,
}

FERDI_ID = 2486


def find_athlete_real_club(conn, club_id: int) -> tuple[int, str]:
    """Tek sporculu kaymada sporcunun en sık/son geçerli kulübünü bulur, yoksa Ferdi döner."""
    sp = conn.execute(
        "SELECT sporcu_id FROM yaris_sonuclari WHERE kulup_id = ? LIMIT 1",
        (club_id,),
    ).fetchone()
    if not sp:
        return FERDI_ID, "Ferdi"
    other = conn.execute(
        """
        SELECT k.id, k.kulup_adi, COUNT(*) AS cnt
        FROM yaris_sonuclari ys
        JOIN kulupler k ON k.id = ys.kulup_id
        WHERE ys.sporcu_id = ?
          AND k.id != ?
          AND LENGTH(k.kulup_adi) > 4
          AND k.id NOT BETWEEN 13520 AND 13680
        GROUP BY k.id
        ORDER BY cnt DESC, k.id ASC
        LIMIT 1
        """,
        (sp["sporcu_id"], club_id),
    ).fetchone()
    if other:
        return other["id"], other["kulup_adi"]
    return FERDI_ID, "Ferdi"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    clubs = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, kulup_adi, il, okul_mu, toplam_yaris_sayisi FROM kulupler ORDER BY id"
        ).fetchall()
    }
    by_lower = {}
    for cid, c in clubs.items():
        key = c["kulup_adi"].lower()
        if key not in by_lower or c["toplam_yaris_sayisi"] > by_lower[key]["toplam_yaris_sayisi"]:
            by_lower[key] = c

    actions = []

    # 1. Sabit OCR / kırık kısa adlar
    fixed_merges = {
        21307: (2614, "OCR_1SIK_BIRLESTIR"),
        18843: (18708, "KIRIK_SA_BIRLESTIR"),
        10198: (FERDI_ID, "BOZUK_T_KULUBU_FERDI"),
    }
    for cid, (tid, reason) in fixed_merges.items():
        if cid in clubs and tid in clubs:
            actions.append({
                "id": cid,
                "eski_ad": clubs[cid]["kulup_adi"],
                "il": clubs[cid]["il"] or "",
                "kategori": reason,
                "islem": "BIRLESTIR",
                "hedef_id": tid,
                "hedef_ad": clubs[tid]["kulup_adi"],
            })

    fixed_renames = {
        18845: ("Yıldızkent Borsa İstanbul Ortaokulu", "YAPISIK_2500_TEMIZLE"),
        1880: ("Cengizhan İlkokulu", "EPOSTA_OKUL_DUZELT"),
    }
    for cid, (new_name, reason) in fixed_renames.items():
        if cid in clubs:
            existing = by_lower.get(new_name.lower())
            if existing and existing["id"] != cid:
                actions.append({
                    "id": cid,
                    "eski_ad": clubs[cid]["kulup_adi"],
                    "il": clubs[cid]["il"] or "",
                    "kategori": reason,
                    "islem": "BIRLESTIR",
                    "hedef_id": existing["id"],
                    "hedef_ad": existing["kulup_adi"],
                })
            else:
                actions.append({
                    "id": cid,
                    "eski_ad": clubs[cid]["kulup_adi"],
                    "il": clubs[cid]["il"] or "",
                    "kategori": reason,
                    "islem": "YENIDEN_ADLANDIR",
                    "hedef_id": cid,
                    "hedef_ad": new_name,
                })

    # 2. Paralimpik sınıf kodu ön eki temizliği
    for cid, c in clubs.items():
        m = PARA_RE.match(c["kulup_adi"])
        if not m:
            continue
        new_name = m.group(1).strip()
        if new_name == "Ağrı İbrahim Çeçen Üniversites":
            new_name = "Ağrı İbrahim Çeçen Üniversitesi"
        existing = by_lower.get(new_name.lower())
        if existing and existing["id"] != cid:
            actions.append({
                "id": cid,
                "eski_ad": c["kulup_adi"],
                "il": c["il"] or "",
                "kategori": "PARALIMPIK_SINIF_ONEK",
                "islem": "BIRLESTIR",
                "hedef_id": existing["id"],
                "hedef_ad": existing["kulup_adi"],
            })
        else:
            actions.append({
                "id": cid,
                "eski_ad": c["kulup_adi"],
                "il": c["il"] or "",
                "kategori": "PARALIMPIK_SINIF_ONEK",
                "islem": "YENIDEN_ADLANDIR",
                "hedef_id": cid,
                "hedef_ad": new_name,
            })
            by_lower[new_name.lower()] = {**c, "kulup_adi": new_name}

    # 3. Sporcu adı+yaşı kaymaları ve kısa soyad kaymaları
    for cid in sorted(NAME_AGE_SHIFT_IDS | SHORT_SURNAME_IDS):
        if cid not in clubs:
            continue
        tid, tname = find_athlete_real_club(conn, cid)
        cat = "SPORCU_AD_YAS_KAYMASI" if cid in NAME_AGE_SHIFT_IDS else "KISA_SOYAD_KAYMASI"
        actions.append({
            "id": cid,
            "eski_ad": clubs[cid]["kulup_adi"],
            "il": clubs[cid]["il"] or "",
            "kategori": cat,
            "islem": "BIRLESTIR",
            "hedef_id": tid,
            "hedef_ad": tname,
        })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_11_kisa_rakam_kayma_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "eski_ad", "il", "kategori", "islem", "hedef_id", "hedef_ad"],
        )
        writer.writeheader()
        writer.writerows(actions)

    merges = sum(1 for a in actions if a["islem"] == "BIRLESTIR")
    renames = sum(1 for a in actions if a["islem"] == "YENIDEN_ADLANDIR")
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam islem: {len(actions)} (Birlestirme: {merges}, Yeniden adlandirma: {renames})")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                if a["islem"] == "BIRLESTIR":
                    merge_club(cur, a["id"], a["hedef_id"])
            for a in actions:
                if a["islem"] == "YENIDEN_ADLANDIR":
                    cur.execute(
                        "UPDATE kulupler SET kulup_adi = ? WHERE id = ?",
                        (a["hedef_ad"], a["id"]),
                    )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise
    conn.close()


if __name__ == "__main__":
    main()
