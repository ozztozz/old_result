"""Faz 1 - Adım 1.2.6.b.3 (Dry-Run Analiz): event=1132, 1133, 1146 soyadı taşması kümesi.

Tek sporculu (COUNT(DISTINCT sporcu_id)=1) ve başında soyadı/kesik soyadı taşıyan
kulüpleri tespit eder; soyadını ayıklayıp eşleştiği hedef kulübü ve kopan soyadını raporlar.
Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez.
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club
from faz1_adim1_2_2_b_kucuk_harf_temizle import tr_title_case

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

FOLD = str.maketrans("İIĞÜŞÖÇığüşöç", "iigusocigusoc")

# Bilinen kulüp başlangıçları (soyadından sonraki gerçek kulüp kısmını yakalamak için)
INNER_CLUB_PAT = re.compile(
    r'^(?P<leaked>.+?)(?P<sep>\s+|(?<=BAYRAKTA)|(?<=DURNA))'
    r'(?P<club>(?:'
    r'ENKA|FENERBAHÇE|GALATASARAY|BİLFEN|PAMUKKALE|SELÇUK|DENİZKIZI|DENİZ YILDIZI|'
    r'OLİMPİK AKADEMİ|FERDİ|GÖLCÜK AKADEMİ|TÜRK TELEKOM|TELEKOM|KINALIADA|RUMELİ|'
    r'TSYD|AYSİ|DSİ|GSİM|TED ANKARA|FMV IŞIK|AYAS|ANKARA ÜNİVERSİTESİ|ANKARA YÜZME|'
    r'GAZİ ÜNİVERSİTESİ|ANTALYA KOLEJİ|KONYA BELEDİYESPOR|ADANA HEKİMSAN|'
    r'KASTAMONU MERKEZ|EDİRNE GENÇLİK|ÖRNEK KOLEJİ|ÇEVRE|YILDIZLAR|BEYKENT|'
    r'MARMARA|İTÜ|ODTÜ|BÜYÜK KOLEJ|SAĞLIK GÜCÜ|SARAR|AR-EL|MAVİ MERCAN|'
    r'KÖY HİZMETLERİ|GAZİ SPOR|KALE SPOR|ÇAMLICA|APEYK|HAN BATUR|YENİMAHALLE|'
    r'DENİZLİ YÜZME|FIRTINA SLAM|KARŞIYAKA|ARKAS|ŞİŞLİ|BEŞİKTAŞ|EYÜP|'
    r'YEŞİLYURT SPOR|TUZLA BARBAROS|ŞİRİNTEPE SPOR|DENİZ KUVVETLERİ|'
    r'BURSA|MERSİN|ANTALYA|İZMİR|ANKARA|İSTANBUL|SAMSUN|TRABZON|KOCAELİ|KONYA|ADANA'
    r').*)$',
    re.IGNORECASE,
)

# Zaten gerçek kulüp adı olduğu bilinen tek sporculu kayıtlar (yanlış pozitif engelleme)
SAFE_PREFIXES = {
    "canakkale", "çanakkale", "kastamonu", "deniz", "turk", "türk", "turkuaz",
    "gaziantep", "maraş", "maras", "yenimahalle", "apeyk", "rumeli", "cengiz",
    "maltepe", "tanju", "beykent", "marmara", "kinaliada", "kınalıada", "uskudar",
    "üsküdar", "han", "arkas", "slam", "pev", "ayintap", "ayıntap", "rota",
}


def norm(s: str) -> str:
    return re.sub(r'[^a-z0-9\s]', ' ', s.translate(FOLD).lower())


def norm_compact(s: str) -> str:
    return re.sub(r'\s+', ' ', norm(s)).strip()


def strip_trailing_il(s: str) -> str:
    return re.sub(r'[\s\-/,]+(İSTANBUL|İST|ANKARA|ANK|İZMİR|İZM|ADANA|KONYA|GİRESUN|SAMSUN|KOCAELİ|DENİZLİ|BURSA|EDİRNE|ANTALYA|MARAŞ)\.?$', '', s, flags=re.IGNORECASE).strip()


def build_rows(cur):
    cur.execute("SELECT id, kulup_adi, il FROM kulupler")
    all_clubs = cur.fetchall()
    norm_to_club = {}
    for cid, cname, cil in all_clubs:
        norm_to_club.setdefault(norm_compact(cname), []).append((cid, cname, cil or ""))

    cur.execute("""
        SELECT k.id, k.kulup_adi, k.il,
               COUNT(y.id) AS ys_cnt,
               COUNT(DISTINCT y.sporcu_id) AS sp_cnt,
               MIN(y.sporcu_id) AS sp_id,
               MIN(s.sporcu_adi) AS sp_ad,
               MIN(y.dosya_adi) AS dosya,
               MIN(y.ham_satir) AS ham
        FROM yaris_sonuclari y
        JOIN kulupler k ON k.id = y.kulup_id
        JOIN sporcular s ON s.id = y.sporcu_id
        WHERE y.event_id IN (1132, 1133, 1146)
          AND COALESCE(s.cinsiyet, '') != 'Takım'
        GROUP BY k.id
        HAVING sp_cnt = 1 AND k.id BETWEEN 14160 AND 14650
        ORDER BY k.id
    """)
    candidates = cur.fetchall()

    rows = []
    for cid, name, il, ys_cnt, sp_cnt, sp_id, sp_ad, dosya, ham in candidates:
        w0 = norm_compact(name.split()[0]) if name.split() else ""
        if w0 in SAFE_PREFIXES:
            continue

        m = INNER_CLUB_PAT.match(name)
        if not m:
            rows.append((cid, name, "INCELE_MANUEL", "", name, "", "", "", ys_cnt, sp_id, sp_ad, dosya or "", ham or ""))
            continue

        leaked = m.group("leaked").strip()
        club_part = m.group("club").strip()
        if norm_compact(leaked) in SAFE_PREFIXES:
            continue

        club_no_il = strip_trailing_il(club_part)

        tgt = None
        for cand_str in [club_no_il, club_part]:
            nc = norm_compact(cand_str)
            matches = [x for x in norm_to_club.get(nc, []) if x[0] != cid]
            if matches:
                tgt = matches[0]
                break

        rows.append((
            cid, name, "SOYADI_TASMA", leaked, club_no_il,
            tgt[0] if tgt else "", tgt[1] if tgt else "", tgt[2] if tgt else "",
            ys_cnt, sp_id, sp_ad, dosya or "", ham or "",
        ))
    return rows


def main():
    parser = argparse.ArgumentParser(description="1.2.6.b.3: Soyadı taşması kümesi.")
    parser.add_argument("--apply", action="store_true", help="SOYADI_TASMA kayıtlarını uygula")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        rows = build_rows(conn.cursor())
        conn.close()

        out_csv = REPORT_DIR / "faz1_adim1_2_6_b_3_soyadi_tasma_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow([
                "id", "mevcut_kulup_adi", "durum", "kopan_soyad_adayi", "temiz_kulup_adayi",
                "hedef_id", "hedef_kulup_adi", "hedef_il",
                "ys_cnt", "sporcu_id", "mevcut_sporcu_adi", "dosya_adi", "ornek_ham_satir",
            ])
            w.writerows(rows)

        tasma_cnt = sum(1 for r in rows if r[2] == "SOYADI_TASMA")
        manuel_cnt = sum(1 for r in rows if r[2] == "INCELE_MANUEL")
        hedef_found = sum(1 for r in rows if r[5] != "")
        print(f"[DRY-RUN] Veritabanında değişiklik yapılmadı.")
        print(f"[DRY-RUN] Toplam aday: {len(rows)} (SOYADI_TASMA={tasma_cnt}, INCELE_MANUEL={manuel_cnt}, hedef_bulunan={hedef_found})")
        print(f"[DRY-RUN] Rapor: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        rows = build_rows(cur)
        tasma_rows = [r for r in rows if r[2] == "SOYADI_TASMA"]

        cur.execute("SELECT id, kulup_adi FROM kulupler")
        norm_existing = {norm_compact(n): (i, n) for i, n in cur.fetchall()}
        created_in_batch = {}

        applied = []
        for r in tasma_rows:
            cid, old_name, _, leaked, club_no_il, tgt_id, tgt_ad, _, ys_cnt, sp_id, sp_ad, _, _ = r
            if tgt_id:
                merge_club(cur, cid, int(tgt_id))
                applied.append((cid, old_name, tgt_ad, "BIRLESTIRILDI", int(tgt_id), leaked, ys_cnt))
            else:
                clean_title = tr_title_case(club_no_il)
                nc = norm_compact(clean_title)
                if nc in norm_existing and norm_existing[nc][0] != cid:
                    ex_id, ex_name = norm_existing[nc]
                    merge_club(cur, cid, ex_id)
                    applied.append((cid, old_name, ex_name, "BIRLESTIRILDI", ex_id, leaked, ys_cnt))
                elif nc in created_in_batch:
                    ex_id, ex_name = created_in_batch[nc]
                    merge_club(cur, cid, ex_id)
                    applied.append((cid, old_name, ex_name, "BIRLESTIRILDI_GRUP", ex_id, leaked, ys_cnt))
                else:
                    cur.execute("UPDATE kulupler SET kulup_adi = ? WHERE id = ?", (clean_title, cid))
                    created_in_batch[nc] = (cid, clean_title)
                    norm_existing[nc] = (cid, clean_title)
                    applied.append((cid, old_name, clean_title, "GUNCELLENDI", "", leaked, ys_cnt))

        conn.commit()
        out_csv = REPORT_DIR / "faz1_adim1_2_6_b_3_soyadi_tasma_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "onceki_kulup_adi", "yeni_kulup_adi", "islem", "hedef_id", "ayiklanan_soyad", "ys_cnt"])
            w.writerows(applied)

        remaining = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()
        print(f"[APPLY] İşlenen SOYADI_TASMA kaydı: {len(applied)}")
        print(f"[APPLY] Kalan kulupler sayısı: {remaining}")
        print(f"[APPLY] Rapor: {out_csv}")


if __name__ == "__main__":
    main()
