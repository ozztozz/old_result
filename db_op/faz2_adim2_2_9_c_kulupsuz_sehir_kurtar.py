# -*- coding: utf-8 -*-
"""
Faz 2 - Adım 2.2.9.c: Kalan 784 Kulüpsüz Sporcunun Virgül/Etiket/İl Destekli Kulüp Kurtarması

Kapsam:
- ham_satir içindeki virgül (Ural Ege, AYDIN), (Tk)/( TK )/(E) etiketleri ve llkokulu->Ilkokulu
  OCR bozulmaları temizlenir; sporcu_adi boşluksuz/virgülsüz eşleştirme ile ham_satir kesilir.
- Çıkarılan kulüp metni events.sehir (il) önceliğiyle kulupler tablosundan eşleştirilir.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import difflib
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

LEAD_NOISE_RE = re.compile(
    r"^\s*(?:td\.\s*)?(?:\d+\.?\s*)?(?:\(\s*(?:Fd|Td|Tk|A|B|E|K)\s*\)\s*)*",
    re.IGNORECASE,
)
TIME_START_RE = re.compile(r"\s*(?:\d{1,2}:)?\d{1,2}\.\d{2}\b|\s+(?:DSQ|DNF|DNS|DQ)\b")
INLINE_TAG_RE = re.compile(r"\(\s*(?:Tk|Fd|Td|E|K|A|B)\s*\)", re.IGNORECASE)
NOISE_WORDS_RE = re.compile(
    r"\b(?:DERNEGI|DERNEG|SU\s+SPORLARI|SPORLARI|YUZME|SPOR|KULUBU|KULUB|KULUBI|KULUT|GENCLIK|IHTISAS|VE|SK|GSK|BSK)\b"
)


def norm_tr(s: str) -> str:
    return (
        s.replace("İ", "I").replace("ı", "I").replace("Ş", "S").replace("ş", "S")
        .replace("Ğ", "G").replace("ğ", "G").replace("Ü", "U").replace("ü", "U")
        .replace("Ö", "O").replace("ö", "O").replace("Ç", "C").replace("ç", "C")
        .upper().strip()
    )


def compact(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", norm_tr(s))


def core_club(s: str) -> str:
    ns = re.sub(r"[^A-Z0-9\s]", " ", norm_tr(s))
    ns = NOISE_WORDS_RE.sub(" ", ns)
    return re.sub(r"\s+", " ", ns).strip()


def extract_after_name(ham_clean: str, sname: str) -> str | None:
    # Virgülleri ve etiketleri temizle, llkokulu -> Ilkokulu düzelt
    h = INLINE_TAG_RE.sub(" ", ham_clean.replace(",", " "))
    h = re.sub(r"\bllkokul", "Ilkokul", h, flags=re.IGNORECASE)
    h = re.sub(r"\s+", " ", h).strip()

    cs = compact(sname)
    if not cs:
        return None

    # h içinde karakter bazlı kompakt eşleşme ile bitiş indeksini bul
    nh = norm_tr(h)
    comp_chars = []
    orig_indices = []
    for idx, ch in enumerate(nh):
        if ch.isalnum():
            comp_chars.append(ch)
            orig_indices.append(idx)
    comp_str = "".join(comp_chars)
    pos = comp_str.find(cs)
    if pos == -1:
        return None
    end_orig = orig_indices[pos + len(cs) - 1] + 1
    after = h[end_orig:].strip()
    after = re.sub(r"^\d{1,2}\s+", "", after).strip(" ,.-")
    return after if len(after) >= 4 and not after.isdigit() else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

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
            "il_norm": norm_tr(k["il"] or ""),
            "cnt": k["cnt"],
        }
        kulupler.append(rec)
        by_compact[compact(nm)].append(rec)
        cc = core_club(nm)
        if len(cc) >= 5:
            by_core[cc].append(rec)

    # Tüm iller seti (il çakışması koruması için)
    all_ils = {norm_tr(k["il_norm"]) for k in kulupler if k["il_norm"]}
    # Bilinen uzun->kısa kulüp aliasları (Faz 1'de kısaltılanlar)
    ibb_rec = next((k for k in kulupler if k["id"] == 3182), None)
    if ibb_rec:
        for alias in ("ISTANBULBUYUKSEHIRBELEDIYESISPORKULUT", "ISTANBULBUYUKSEHIRBELEDIYESISPORKULUBU", "ISTANBULBUYUKSEHIRBELEDIYESI"):
            by_compact[alias].append(ibb_rec)
    target_sps = conn.execute(
        """
        SELECT s.id, s.sporcu_adi
        FROM sporcular s
        WHERE s.birincil_kulup_id IS NULL
          AND NOT EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.sporcu_id = s.id AND y.kulup_id IS NOT NULL)
          AND EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.sporcu_id = s.id AND y.ham_satir IS NOT NULL AND TRIM(y.ham_satir) != '')
        ORDER BY s.id
        """
    ).fetchall()

    actions = []
    for sp in target_sps:
        sid = sp["id"]
        sname = sp["sporcu_adi"] or ""
        if sname.startswith("Maskeli"):
            continue
        ys_rows = conn.execute(
            "SELECT y.ham_satir, e.sehir FROM yaris_sonuclari y LEFT JOIN events e ON e.id = y.event_id "
            "WHERE y.sporcu_id = ? AND y.ham_satir IS NOT NULL AND TRIM(y.ham_satir) != ''",
            (sid,),
        ).fetchall()

        best = None
        for ys in ys_rows:
            ham = LEAD_NOISE_RE.sub("", ys["ham_satir"]).strip()
            ham_clean = TIME_START_RE.split(ham)[0].strip()
            after = extract_after_name(ham_clean, sname)
            if not after:
                continue

            sehir_norm = norm_tr(ys["sehir"] or "")
            ca = compact(after)

            # 1. Tam kompakt eşleşme (il öncelikli)
            if ca in by_compact:
                cands = by_compact[ca]
                il_cands = [c for c in cands if sehir_norm and c["il_norm"] == sehir_norm] if sehir_norm else []
                pick = sorted(il_cands or cands, key=lambda x: -x["cnt"])[0]
                if len(cands) == 1 or len(il_cands) == 1 or pick["cnt"] >= 5:
                    best = (after, pick, "TAM", 1.0)
                    break

            # 2. Çekirdek eşleşme
            cc = core_club(after)
            if cc in by_core:
                cands = by_core[cc]
                il_cands = [c for c in cands if sehir_norm and c["il_norm"] == sehir_norm] if sehir_norm else []
                pool = sorted(il_cands or cands, key=lambda x: -x["cnt"])
                if len(pool) == 1 or (len(pool) >= 2 and pool[0]["cnt"] >= max(10, pool[1]["cnt"] * 5)):
                    best = (after, pool[0], "CEKIRDEK", 1.0)
                    break

            # 3. Fuzzy >= 0.88 (sehir varsa il eşleşenlere öncelik, farklı il adı korumalı)
            na = norm_tr(after)
            na_toks = na.split()
            na_city = na_toks[0] if na_toks and na_toks[0] in all_ils else ""
            pool_k = [k for k in kulupler if sehir_norm and k["il_norm"] == sehir_norm] if sehir_norm else []
            for search_pool in ([pool_k, kulupler] if pool_k else [kulupler]):
                top_score = 0.0
                top_cand = None
                for k in search_pool:
                    if na_city and k["il_norm"] and k["il_norm"] != na_city:
                        continue
                    k_toks = k["norm"].split()
                    if na_city and k_toks and k_toks[0] in all_ils and k_toks[0] != na_city:
                        continue
                    if abs(len(k["norm"]) - len(na)) > max(8, int(len(na) * 0.35)):
                        continue
                    r = difflib.SequenceMatcher(None, na, k["norm"]).ratio()
                    if r > top_score:
                        top_score = r
                        top_cand = k
                if top_cand and top_score >= 0.88:
                    best = (after, top_cand, "FUZZY", top_score)
                    break
            if best:
                break

        if best:
            after, cand, tur, score = best
            actions.append({
                "id": sid,
                "sporcu_adi": sname,
                "ham_kulup_metni": after,
                "kulup_id": cand["id"],
                "kulup_adi": cand["kulup_adi"],
                "tur": tur,
                "oran": f"{score:.3f}",
            })

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz2_adim2_2_9_c_kulupsuz_sehir_{suffix}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["id", "sporcu_adi", "ham_kulup_metni", "kulup_id", "kulup_adi", "tur", "oran"],
        )
        w.writeheader()
        w.writerows(actions)

    by_type = {}
    for a in actions:
        by_type[a["tur"]] = by_type.get(a["tur"], 0) + 1
    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Taranan: {len(target_sps)} | Kurtarilan: {len(actions)} {by_type}")
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for a in actions:
                cur.execute(
                    "UPDATE sporcular SET birincil_kulup_id = ? WHERE id = ?",
                    (a["kulup_id"], a["id"]),
                )
                cur.execute(
                    "UPDATE yaris_sonuclari SET kulup_id = COALESCE(kulup_id, ?) WHERE sporcu_id = ?",
                    (a["kulup_id"], a["id"]),
                )
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise

    conn.close()


if __name__ == "__main__":
    main()
