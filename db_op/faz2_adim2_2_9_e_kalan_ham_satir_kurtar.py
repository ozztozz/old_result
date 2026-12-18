# -*- coding: utf-8 -*-
"""
Faz 2 - Adim 2.2.9.e: Kalan ham_satir Kayitlarindan Kulup Kurtarma & Son Artik Temizligi

Kapsam (birincil_kulup_id IS NULL, ham_satir DOLU):
1. COP_SIL: Kalan DSQ/DQ/Yarış Terk/ISG RECORD/Kategori çöp kayıtları
2. TAKIM_ISARETLE: Bayrak takımı kayıtları (R1/R3 veya kulüp tekrarı)
3. KULUP_ADI_KAYMASI: sporcu_adi yerine kulüp adı yazılmış + soyadına 2 haneli yaş bitişmiş
   ('5. Muhammed Kerem ASLAN04  Bosch S.K.  4:24.42') kayıtlarını ham_satir'dan kurtarma
4. HAM_KULUP_KURTAR: disk./yarış terk veya isim+kulüp bitişmiş satırlardan (Enka Spor Kulub,
   Denizli Büyükşehir Belediyespor Kulübü, Uskudar BurhanFelek Spor Kulubu vb.) okul_mu=0
   gerçek kulüp eşleştirme.

Varsayilan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import difflib
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
from faz2_adim2_2_1_cop_ve_onek_temizle import merge_athlete

DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

GARBAGE_EXACT_RE = re.compile(
    r"^(?:Kol ÇEKTİĞİNDEN|Bitirişini Sırt Üstü Pozisyonda YAPMADIĞINDAN|YILDIZLAR|Mt YARISI|Isg RECORD)$",
    re.I,
)


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I")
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


def compact(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", norm_tr(s))


def core_club(s: str) -> str:
    u = norm_tr(s)
    for w in (
        "SPOR KULUBU DERNEGI", "YUZME SPOR KULUBU", "SU SPORLARI KULUBU",
        "SPOR KULUBU", "SPOR KULUB", "SPOR KUL", "SPOR K", "S.K.", "S.K", "SK",
        "DERNEGI", "KULUBU", "KULUB", "KULUP", "GENCLIK VE", "GENCLIK",
        "BELEDIYESPOR", "BELEDIYESI", "BELEDIYE", "YUZME", "VE",
    ):
        u = u.replace(w, " ")
    return re.sub(r"[^A-Z0-9]", "", u)


def infer_birth_year(two_digits: str, event_date: str | None) -> int | None:
    yy = int(two_digits)
    ey = int(event_date[:4]) if event_date and len(event_date) >= 4 and event_date[:4].isdigit() else 2024
    cand_2000 = 2000 + yy
    cand_1900 = 1900 + yy
    if cand_2000 <= ey - 5:
        return cand_2000
    return cand_1900


def extract_club_candidate(ham: str, sname: str) -> str | None:
    h = ham.strip()
    # Sonda kalan derece + puanlari temizle: 1:31.65 17 veya 2:32.87368 33.88...
    h = re.sub(r"\s+\d{1,2}[:.]\d{2}(?:[.,]\d{2})?.*$", "", h)
    # Bazen kulup ile derece bitisik: 'Enka Spor Kulub 2:32.87' veya 'Kul1:44.50'
    h = re.sub(r"\d{1,2}:\d{2}\.\d{2}.*$", "", h)
    # Basindaki sira no / disk. / yaris terk temizle
    h = re.sub(r"^(?:\d+\.|disk\.|yarış terk|yaris terk)\s*", "", h, flags=re.I).strip()

    # Eger arada derece kalmissa (disk.Ahmet Eren UZUNDEMİR 13  1:21.94  Denizli ...)
    m_mid_time = re.search(r"\s+\d{1,2}:\d{2}\.\d{2}\s+(.+)$", ham)
    if m_mid_time:
        cand = m_mid_time.group(1).strip()
        if len(cand) >= 4 and not cand[0].isdigit():
            return cand

    # sporcu_adi tokenlarini veya SOYAD, Ad kalibini bastan at
    # Ornek: 'ALOĞLU, Anıl Deniz  11  Ataşehir Ada Spor Kulübü Derneği'
    m_comma = re.match(r"^[A-ZÇĞİÖŞÜa-zçğıöşü\s]+,\s*[A-ZÇĞİÖŞÜa-zçğıöşü\s]+\s+\d{1,2}\s+(.+)$", h)
    if m_comma:
        return m_comma.group(1).strip()

    # Kompakt eslesme ile sname sonrasini bul
    cs = compact(sname)
    nh = norm_tr(h)
    comp_chars, orig_idx = [], []
    for idx, ch in enumerate(nh):
        if ch.isalnum():
            comp_chars.append(ch)
            orig_idx.append(idx)
    comp_str = "".join(comp_chars)
    pos = comp_str.find(cs)
    if pos != -1:
        end_orig = orig_idx[pos + len(cs) - 1] + 1
        after = h[end_orig:].strip()
        after = re.sub(r"^(?:\(Tk\)|\(Fd\)|\(Td\)|\(S\d+\)|\d{1,2})\s*", "", after, flags=re.I).strip(" ,.-")
        if len(after) >= 4 and not after.isdigit():
            return after
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Gercek kulupler (okul_mu = 0)
    kulupler = []
    by_compact = defaultdict(list)
    by_core = defaultdict(list)
    for k in conn.execute("SELECT id, kulup_adi, il, COALESCE(toplam_sporcu_sayisi, 0) as cnt FROM kulupler WHERE okul_mu = 0"):
        nm = k["kulup_adi"] or ""
        if not nm:
            continue
        rec = {
            "id": k["id"],
            "kulup_adi": nm,
            "norm": norm_tr(nm),
            "compact": compact(nm),
            "il_norm": norm_tr(k["il"] or ""),
            "cnt": k["cnt"],
        }
        kulupler.append(rec)
        by_compact[rec["compact"]].append(rec)
        cc = core_club(nm)
        if len(cc) >= 5:
            by_core[cc].append(rec)

    # Bilinen aliaslar
    aliases = {
        3182: ["ISTANBULBBSK", "ISTANBULBUYUKSEHIRBELEDIYESISPORKUL", "ISTANBULBUYUKSEHIRBELEDIYESISPORKULUBU"],
        2829: ["GALATASARAYSK", "ISTGALATASARAY", "GALATASARAY"],
        2594: ["FENERBAHCE", "FENERBAHCIESK", "FENERBAHCESK"],
        1672: ["USKUDARBURHANFELEKSPORKULUBU", "BURHANFELEKSPORKULUBU"],
        1517: ["BOSCHSK", "BOSCHSPORKULUBU"],
    }
    for kid, als in aliases.items():
        rec = next((k for k in kulupler if k["id"] == kid), None)
        if rec:
            for a in als:
                by_compact[a].append(rec)

    all_ils = {k["il_norm"] for k in kulupler if k["il_norm"]}

    def match_club(cand: str):
        if not cand or len(cand) < 4:
            return None, "", 0.0
        comp = compact(cand)
        if len(comp) < 4:
            return None, "", 0.0
        if comp in by_compact:
            best = max(by_compact[comp], key=lambda x: x["cnt"])
            return best, "TAM", 1.0
        cc = core_club(cand)
        if len(cc) >= 5 and cc in by_core and len(by_core[cc]) == 1:
            return by_core[cc][0], "CEKIRDEK", 1.0
        nc = norm_tr(cand)
        nc_toks = nc.split()
        cand_city = nc_toks[0] if nc_toks and nc_toks[0] in all_ils else ""
        best_rec, best_r = None, 0.0
        for k in kulupler:
            if cand_city and k["il_norm"] and k["il_norm"] != cand_city:
                continue
            r = difflib.SequenceMatcher(None, nc, k["norm"]).ratio()
            if r > best_r:
                best_r = r
                best_rec = k
        if best_rec and best_r >= 0.86:
            return best_rec, "FUZZY", best_r
        return None, "", best_r

    # Mevcut temiz sporcu indeksi (norm_tr, dy) -> id
    sp_index = defaultdict(list)
    for r in conn.execute("SELECT id, sporcu_adi, dogum_yili FROM sporcular WHERE birincil_kulup_id IS NOT NULL"):
        sp_index[(norm_tr(r["sporcu_adi"]), r["dogum_yili"])].append(r["id"])

    rows = conn.execute(
        """
        SELECT s.id, s.sporcu_adi, s.dogum_yili, s.cinsiyet,
               ys.id as ys_id, ys.ham_satir, ys.event_id, e.yaris_tarihi_baslangic
        FROM sporcular s
        JOIN yaris_sonuclari ys ON ys.sporcu_id = s.id
        LEFT JOIN events e ON e.id = ys.event_id
        WHERE s.birincil_kulup_id IS NULL
          AND (s.cinsiyet IS NULL OR s.cinsiyet != 'Takım')
          AND ys.ham_satir IS NOT NULL AND TRIM(ys.ham_satir) != ''
        ORDER BY s.id, ys.id
        """
    ).fetchall()

    by_sp = defaultdict(list)
    for r in rows:
        by_sp[r["id"]].append(dict(r))

    actions = []
    for sid, rlist in by_sp.items():
        sname = rlist[0]["sporcu_adi"]
        ham0 = rlist[0]["ham_satir"].strip()

        # 1. Cop kayitlar
        if GARBAGE_EXACT_RE.match(sname.strip()):
            actions.append({
                "sporcu_id": sid, "sporcu_adi": sname, "islem": "COP_SIL",
                "hedef_kulup_id": "", "hedef_kulup": "", "hedef_sporcu_id": "",
                "yeni_ad": "", "detay": ham0[:80],
            })
            continue

        # 2. Bayrak takimi R1/R3 veya kulup tekrari
        if re.match(r"^\d+\.\s+(?:R\d+|.+\s+1)\s+", ham0) or compact(sname) in ham0.replace(" ", "").upper() and (
            re.search(r"^\d+\.\s+" + re.escape(sname.split()[0]), ham0, re.I) and ham0.upper().count(sname.split()[0].upper()) >= 2
        ):
            k_rec, m_tur, _ = match_club(sname)
            actions.append({
                "sporcu_id": sid, "sporcu_adi": sname, "islem": "TAKIM_ISARETLE",
                "hedef_kulup_id": k_rec["id"] if k_rec else "",
                "hedef_kulup": k_rec["kulup_adi"] if k_rec else "",
                "hedef_sporcu_id": "", "yeni_ad": "", "detay": ham0[:80],
            })
            continue

        # 3. sporcu_adi aslinda kulup adi ise (ham_satir'da Ad SOYADdd + kulup)
        # Ornek: '5. Muhammed Kerem ASLAN04  Bosch S.K.  4:24.42'
        # veya: '65. KÜÇÜKKAVRUK, Mehmet Tarık08  Istanbul Bbsk  1:30.65'
        k_self, k_self_tur, _ = match_club(sname)
        if k_self and compact(sname) in compact(ham0):
            m_ath = re.match(r"^\d+\.\s+(.+?)(\d{2})\s{2,}(.+?)\s+\d{1,2}[:.]\d{2}", ham0)
            if m_ath:
                raw_name = m_ath.group(1).strip()
                yy = m_ath.group(2)
                dy = infer_birth_year(yy, rlist[0]["yaris_tarihi_baslangic"])
                if "," in raw_name:
                    parts = [p.strip() for p in raw_name.split(",", 1)]
                    clean_name = f"{parts[1]} {parts[0]}".strip()
                else:
                    clean_name = raw_name
                cands = sp_index.get((norm_tr(clean_name), dy), [])
                actions.append({
                    "sporcu_id": sid, "sporcu_adi": sname,
                    "islem": "KULUP_KAYMASI_BIRLESTIR" if len(cands) == 1 else "KULUP_KAYMASI_DUZELT",
                    "hedef_kulup_id": k_self["id"], "hedef_kulup": k_self["kulup_adi"],
                    "hedef_sporcu_id": cands[0] if len(cands) == 1 else "",
                    "yeni_ad": f"{clean_name} ({dy})", "detay": ham0[:80],
                })
                continue

        # 4. Normal sporcu ama ham_satir'dan kulup kurtarma
        found_club = None
        found_tur = ""
        found_ratio = 0.0
        for rr in rlist:
            cand = extract_club_candidate(rr["ham_satir"], sname)
            if cand:
                k_rec, m_tur, r_val = match_club(cand)
                if k_rec:
                    found_club = k_rec
                    found_tur = m_tur
                    found_ratio = r_val
                    break
        if found_club:
            actions.append({
                "sporcu_id": sid, "sporcu_adi": sname,
                "islem": f"KULUP_BAGLA_{found_tur}",
                "hedef_kulup_id": found_club["id"], "hedef_kulup": found_club["kulup_adi"],
                "hedef_sporcu_id": "", "yeni_ad": "", "detay": f"{found_ratio:.3f} | {ham0[:70]}",
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_9_e_kalan_ham_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "sporcu_id", "sporcu_adi", "islem",
                "hedef_kulup_id", "hedef_kulup", "hedef_sporcu_id",
                "yeni_ad", "detay",
            ],
        )
        w.writeheader()
        w.writerows(actions)

    counts = defaultdict(int)
    for a in actions:
        counts[a["islem"]] += 1
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Taranan: {len(by_sp)} | Islem: {len(actions)} {dict(counts)}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                sid = a["sporcu_id"]
                isl = a["islem"]
                if isl == "COP_SIL":
                    cur.execute("DELETE FROM yaris_sonuclari WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (sid,))
                    cur.execute("DELETE FROM sporcular WHERE id = ?", (sid,))
                elif isl == "TAKIM_ISARETLE":
                    if a["hedef_kulup_id"]:
                        cur.execute("UPDATE sporcular SET cinsiyet = 'Takım', birincil_kulup_id = ? WHERE id = ?", (a["hedef_kulup_id"], sid))
                        cur.execute("UPDATE yaris_sonuclari SET kulup_id = ? WHERE sporcu_id = ? AND kulup_id IS NULL", (a["hedef_kulup_id"], sid))
                    else:
                        cur.execute("UPDATE sporcular SET cinsiyet = 'Takım' WHERE id = ?", (sid,))
                elif isl == "KULUP_KAYMASI_BIRLESTIR":
                    cur.execute("UPDATE yaris_sonuclari SET kulup_id = ? WHERE sporcu_id = ? AND kulup_id IS NULL", (a["hedef_kulup_id"], sid))
                    merge_athlete(cur, sid, int(a["hedef_sporcu_id"]))
                elif isl == "KULUP_KAYMASI_DUZELT":
                    m_ny = re.match(r"^(.+)\s+\((\d{4})\)$", a["yeni_ad"])
                    if m_ny:
                        cur.execute(
                            "UPDATE sporcular SET sporcu_adi = ?, dogum_yili = COALESCE(dogum_yili, ?), birincil_kulup_id = ? WHERE id = ?",
                            (m_ny.group(1), int(m_ny.group(2)), a["hedef_kulup_id"], sid),
                        )
                        cur.execute("UPDATE yaris_sonuclari SET kulup_id = ? WHERE sporcu_id = ? AND kulup_id IS NULL", (a["hedef_kulup_id"], sid))
                elif isl.startswith("KULUP_BAGLA_"):
                    kid = int(a["hedef_kulup_id"])
                    cur.execute("UPDATE sporcular SET birincil_kulup_id = ? WHERE id = ?", (kid, sid))
                    cur.execute("UPDATE yaris_sonuclari SET kulup_id = ? WHERE sporcu_id = ? AND kulup_id IS NULL", (kid, sid))
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
