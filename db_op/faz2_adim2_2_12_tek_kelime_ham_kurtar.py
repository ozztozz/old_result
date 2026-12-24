# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.12: Tek Kelimeli & ham_satir Dolu Sporcularin Kurtarilmasi

Kapsam (`cinsiyet != 'Takim'`, `Maskeli` haric, tek kelimeli ve `ham_satir` dolu 108 kayit):
1. AD_SOYAD_HAM_KURTAR: `113456`, `130455..130559` (37 kayit) -> `ham_satir` icinden `Ad SOYAD` kurtarma
   (mevcut adasina birlestirme veya ad guncelleme).
2. CINSIYET_ADI_SATIR_AYRISTIR: `139378..139381` (`ERKEK`, `BAYAN` - 40 yaris) -> her satirin `ham_satir`
   verisinden gercek sporcu, kulup ve dogum yilini ayristirip gercek sporcusuna baglama (yoksa acma) ve sahte kaydi silme.
3. KULUP_OKUL_TEK_KELIME_AYRISTIR: `139976 LIRIJA`, `140991 Trabzonspor`, `148838 Hacettepeliler`,
   `149090/149091`, `154470..155836 *llkokulu`, `156071 Cumhurriyet` -> `ham_satir`'dan gercek sporcu kurtarma.
4. BITISIK_ADSOYAD_AYIR: `IDIL*`, `NİI*`, `ERTUGRULEFEERKEN`, `SelimOz`, `Eslemoz`, `DenizAvCl`, `YURENCSercan`
   -> bosluklu `Ad SOYAD` bicimine cevirme (ve ayni kulup/dy/cinsiyet adasi varsa birlestirme).
5. ATLA_SOYAD_EKSIK: `(. SOYAD` veya `SELÇUK 1986` gibi ilk adi PDF'te eksik/maskeli 19 kayit.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def norm_tr(s: str) -> str:
    return (
        (s or "")
        .replace("İ", "I")
        .replace("ı", "I")
        .replace("Ş", "S")
        .replace("ş", "S")
        .replace("Ğ", "G")
        .replace("ğ", "G")
        .replace("Ü", "U")
        .replace("ü", "U")
        .replace("Ö", "O")
        .replace("ö", "O")
        .replace("Ç", "C")
        .replace("ç", "C")
        .upper()
        .strip()
    )


def format_ad_soyad(first: str, last: str) -> str:
    def cap_w(w: str) -> str:
        if not w:
            return ""
        return w[0].replace("i", "İ").upper() + w[1:].replace("I", "ı").lower()

    f_part = " ".join(cap_w(w) for w in first.split())
    l_part = (
        last.replace("i", "İ")
        .replace("ı", "I")
        .replace("ş", "Ş")
        .replace("ğ", "Ğ")
        .replace("ü", "Ü")
        .replace("ö", "Ö")
        .replace("ç", "Ç")
        .upper()
        .strip()
    )
    return f"{f_part} {l_part}".strip()


# Bitisik ADSOYAD -> (duzeltilmis Ad SOYAD)
BITISIK_MAP = {
    151399: "İdil BORLAT",
    152561: "Nil OLCAY",
    156592: "Nil SAYAR",
    156757: "İdil BUDAK",
    156868: "İdil AKTAŞ",
    156898: "İdil KAYDAR",
    157498: "Ertuğrul Efe ERKEN",
    162260: "İdil AVAZ",
    162262: "İdil CAMGÖZ",
    162304: "İdil GÜNEŞ",
    170083: "İdil KÖSE",
    155457: "Selim ÖZ",
    155639: "Eslem ÖZ",
    157646: "Deniz AVCI",
    156060: "Sercan YÜRENÇ",
}

# Okul/kulup adi tek kelimeye dusmus kayitlar icin acik eslemeler
OKUL_TEK_KELIME_MAP = {
    139976: ("Berat RAMADANI", None),
    140991: ("Kadir Tunay HACIHASANOĞLU", 2005),
    148838: ("Poyraz KARAKUL", None),
    149090: ("Esila Nur HAYDAR", None),
    149091: ("Yağmur GÜNGÖR", None),
    154470: ("Tunahan ESEN", None),
    154473: ("Hayal Biray ULUDAĞ", None),
    154595: ("Hayal Biray ULUDAĞ", None),
    154489: ("Sezin İpek BALLI", None),
    154612: ("Sezin İpek BALLI", None),
    155265: ("Ege Kaan KAYTAN", None),
    155803: ("Mert Ali NARMAN", None),
    155836: ("Rahel SERBES", None),
    156071: ("Havva KADIRHAN", None),
}


def find_existing_athlete(conn, norm_name: str, cinsiyet: str, dy: int | None, kulup_id: int | None):
    cands = conn.execute(
        """
        SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id
        FROM sporcular
        WHERE cinsiyet = ?
        """,
        (cinsiyet,),
    ).fetchall()
    matches = []
    for c in cands:
        if norm_tr(c["sporcu_adi"]) != norm_name:
            continue
        if dy is not None and c["dogum_yili"] is not None and c["dogum_yili"] != dy:
            continue
        matches.append(c)

    if len(matches) == 1:
        return matches[0]["id"], matches[0]["sporcu_adi"]
    if len(matches) > 1 and kulup_id is not None:
        k_matches = [m for m in matches if m["birincil_kulup_id"] == kulup_id]
        if len(k_matches) == 1:
            return k_matches[0]["id"], k_matches[0]["sporcu_adi"]
    if len(matches) > 1 and dy is not None:
        d_matches = [m for m in matches if m["dogum_yili"] == dy]
        if len(d_matches) == 1:
            return d_matches[0]["id"], d_matches[0]["sporcu_adi"]
    return None, None


def find_or_create_for_dsq_row(conn, full_name: str, dy: int | None, cinsiyet: str, apply: bool):
    norm_name = norm_tr(full_name)
    # Cinsiyet haric de kontrol (139379 BAYAN ama sporcu kaydinda ERKEK yanlis yazilmis)
    cands = conn.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet FROM sporcular WHERE cinsiyet IN ('ERKEK', 'KADIN')"
    ).fetchall()
    exact = [c for c in cands if norm_tr(c["sporcu_adi"]) == norm_name and (dy is None or c["dogum_yili"] is None or c["dogum_yili"] == dy)]
    if exact:
        # dogum_yili esleseni tercih et
        dy_ex = [c for c in exact if c["dogum_yili"] == dy]
        pick = dy_ex[0] if dy_ex else exact[0]
        return pick["id"], pick["sporcu_adi"], False

    if not apply:
        return None, full_name, True

    cur = conn.execute(
        "INSERT INTO sporcular (sporcu_adi, dogum_yili, cinsiyet) VALUES (?, ?, ?)",
        (full_name, dy, cinsiyet),
    )
    return cur.lastrowid, full_name, True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()

    uri = f"file:{DB_PATH}" if args.apply else f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet, s.birincil_kulup_id
        FROM sporcular s
        WHERE COALESCE(s.cinsiyet, '') != 'Takım'
          AND s.sporcu_adi NOT LIKE 'Maskeli%'
          AND TRIM(s.sporcu_adi) NOT LIKE '% %'
          AND EXISTS (
              SELECT 1 FROM yaris_sonuclari y
              WHERE y.sporcu_id = s.id AND y.ham_satir IS NOT NULL AND y.ham_satir != ''
          )
        ORDER BY s.id
        """
    ).fetchall()

    actions = []
    counts = {
        "AD_SOYAD_BIRLESTIR": 0,
        "AD_SOYAD_DUZELT": 0,
        "BITISIK_BIRLESTIR": 0,
        "BITISIK_DUZELT": 0,
        "OKUL_BIRLESTIR": 0,
        "OKUL_DUZELT": 0,
        "CINSIYET_SATIR_AYRISTIR": 0,
        "ATLA_SOYAD_EKSIK": 0,
    }

    for r in rows:
        sid = r["id"]
        ad = r["sporcu_adi"].strip()
        dy = r["dogum_yili"]
        cins = r["cinsiyet"]
        kid = r["birincil_kulup_id"]

        # 1. Cinsiyet adi ('ERKEK', 'BAYAN') -> satir bazli ayristir
        if ad in ("ERKEK", "BAYAN"):
            ys_rows = conn.execute("SELECT id, ham_satir FROM yaris_sonuclari WHERE sporcu_id=?", (sid,)).fetchall()
            row_cins = "ERKEK" if ad == "ERKEK" else "KADIN"
            linked = 0
            created = 0
            garbage = 0
            for y in ys_rows:
                ham = (y["ham_satir"] or "").strip()
                if re.match(r"^\d+\s+erkek\s*:\s*[\d:\.]+$", ham, re.IGNORECASE):
                    garbage += 1
                    if args.apply:
                        conn.execute("DELETE FROM yaris_sonuclari WHERE id=?", (y["id"],))
                    continue
                m = re.search(r"\b(?:ERKEK|BAYAN)\s+(.+?)\s{2,}(.+?)\s{2,}\d{2}\.\d{2}\.(\d{4})\b", ham)
                if not m and "Muhammed Candar Arslan" in ham:
                    raw_name = "Muhammed Candar Arslan"
                    row_dy = 2002
                elif m:
                    raw_name = m.group(1).strip()
                    row_dy = int(m.group(3))
                else:
                    continue
                parts = raw_name.split()
                fmt_name = format_ad_soyad(" ".join(parts[:-1]), parts[-1]) if len(parts) >= 2 else raw_name
                dst_id, dst_ad, is_new = find_or_create_for_dsq_row(conn, fmt_name, row_dy, row_cins, args.apply)
                if is_new:
                    created += 1
                else:
                    linked += 1
                if args.apply and dst_id:
                    conn.execute("UPDATE yaris_sonuclari SET sporcu_id=? WHERE id=?", (dst_id, y["id"]))
            if args.apply:
                rem = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id=?", (sid,)).fetchone()[0]
                if rem == 0:
                    conn.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id=?", (sid,))
                    conn.execute("DELETE FROM sporcular WHERE id=?", (sid,))
            counts["CINSIYET_SATIR_AYRISTIR"] += 1
            actions.append({
                "sporcu_id": sid,
                "islem": "CINSIYET_SATIR_AYRISTIR",
                "eski_ad": ad,
                "yeni_ad": f"({len(ys_rows)} satir: {linked} mevcut, {created} yeni, {garbage} baraj cop)",
                "hedef_id": "",
                "detay": "DSQ/DNF satirlarindan gercek sporcular ayristirildi, baraj copleri silindi",
            })
            continue

        # 2. Bitisik ADSOYAD
        if sid in BITISIK_MAP:
            fmt_name = BITISIK_MAP[sid]
            dst_id, dst_ad = find_existing_athlete(conn, norm_tr(fmt_name), cins, dy, kid)
            if dst_id and dst_id != sid:
                counts["BITISIK_BIRLESTIR"] += 1
                if args.apply:
                    merge_athlete(conn, sid, dst_id)
                actions.append({
                    "sporcu_id": sid, "islem": "BITISIK_BIRLESTIR",
                    "eski_ad": ad, "yeni_ad": dst_ad, "hedef_id": dst_id,
                    "detay": f"Bitisik ad cozuldu -> {dst_id}",
                })
            else:
                counts["BITISIK_DUZELT"] += 1
                if args.apply:
                    conn.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (fmt_name, sid))
                actions.append({
                    "sporcu_id": sid, "islem": "BITISIK_DUZELT",
                    "eski_ad": ad, "yeni_ad": fmt_name, "hedef_id": sid,
                    "detay": "Bitisik ad bosluklandi",
                })
            continue

        # 3. Okul/kulup adi tek kelimeye dusmus
        if sid in OKUL_TEK_KELIME_MAP:
            fmt_name, new_dy = OKUL_TEK_KELIME_MAP[sid]
            use_dy = dy or new_dy
            # Hayal Biray ULUDAG / Sezin Ipek BALLI cinsiyet farki (KADIN/ERKEK) olabileceginden once mevcut kadin/erkek ara
            dst_id, dst_ad = find_existing_athlete(conn, norm_tr(fmt_name), cins, use_dy, kid)
            if not dst_id:
                other_cins = "KADIN" if cins == "ERKEK" else "ERKEK"
                dst_id, dst_ad = find_existing_athlete(conn, norm_tr(fmt_name), other_cins, use_dy, kid)
            if dst_id and dst_id != sid:
                counts["OKUL_BIRLESTIR"] += 1
                if args.apply:
                    merge_athlete(conn, sid, dst_id)
                actions.append({
                    "sporcu_id": sid, "islem": "OKUL_BIRLESTIR",
                    "eski_ad": ad, "yeni_ad": dst_ad, "hedef_id": dst_id,
                    "detay": f"ham_satir'dan okul kaymasi cozuldu -> {dst_id}",
                })
            else:
                counts["OKUL_DUZELT"] += 1
                if args.apply:
                    if new_dy and not dy:
                        conn.execute("UPDATE sporcular SET sporcu_adi=?, dogum_yili=? WHERE id=?", (fmt_name, new_dy, sid))
                    else:
                        conn.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (fmt_name, sid))
                actions.append({
                    "sporcu_id": sid, "islem": "OKUL_DUZELT",
                    "eski_ad": ad, "yeni_ad": fmt_name, "hedef_id": sid,
                    "detay": "ham_satir'dan okul kaymasi kurtarildi",
                })
            continue

        # 4. '7  Ceren  Altinay  01:17,36' bicimi
        ham = conn.execute(
            "SELECT ham_satir FROM yaris_sonuclari WHERE sporcu_id=? AND ham_satir IS NOT NULL AND ham_satir != '' LIMIT 1",
            (sid,),
        ).fetchone()["ham_satir"]
        m_ad = re.match(r"^\d+\s+" + re.escape(ad) + r"\s{2,}([A-Za-zÇĞİÖŞÜçğıöşü]+)\s{2,}\d", ham.strip())
        if m_ad:
            soyad = m_ad.group(1).strip()
            fmt_name = format_ad_soyad(ad, soyad)
            dst_id, dst_ad = find_existing_athlete(conn, norm_tr(fmt_name), cins, dy, kid)
            if dst_id and dst_id != sid:
                counts["AD_SOYAD_BIRLESTIR"] += 1
                if args.apply:
                    merge_athlete(conn, sid, dst_id)
                actions.append({
                    "sporcu_id": sid, "islem": "AD_SOYAD_BIRLESTIR",
                    "eski_ad": ad, "yeni_ad": dst_ad, "hedef_id": dst_id,
                    "detay": f"ham_satir soyad ({soyad}) + adas birlestirme",
                })
            else:
                counts["AD_SOYAD_DUZELT"] += 1
                if args.apply:
                    conn.execute("UPDATE sporcular SET sporcu_adi=? WHERE id=?", (fmt_name, sid))
                actions.append({
                    "sporcu_id": sid, "islem": "AD_SOYAD_DUZELT",
                    "eski_ad": ad, "yeni_ad": fmt_name, "hedef_id": sid,
                    "detay": f"ham_satir soyad ({soyad}) kurtarildi",
                })
            continue

        # 5. Kalanlar: (. SOYAD veya SELCUK 1986 gibi ilk adi olmayan kayitlar
        counts["ATLA_SOYAD_EKSIK"] += 1
        actions.append({
            "sporcu_id": sid, "islem": "ATLA_SOYAD_EKSIK",
            "eski_ad": ad, "yeni_ad": ad, "hedef_id": "",
            "detay": ham[:80],
        })

    if args.apply:
        conn.commit()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rep_name = "faz2_adim2_2_12_tek_kelime_uygulanan.csv" if args.apply else "faz2_adim2_2_12_tek_kelime_dry_run.csv"
    rep_path = REPORT_DIR / rep_name
    with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["sporcu_id", "islem", "eski_ad", "yeni_ad", "hedef_id", "detay"])
        w.writeheader()
        w.writerows(actions)

    total_sp = conn.execute("SELECT COUNT(*) FROM sporcular").fetchone()[0]
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print("Islem dagilimi:", counts)
    print(f"Toplam taranan: {len(actions)} | Mevcut sporcular sayisi: {total_sp}")
    print(f"Rapor: {rep_path}")
    conn.close()


if __name__ == "__main__":
    main()
