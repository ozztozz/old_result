# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.4.d.1: Basit Regex, Kesin Kural ve 30-Karakter Kesik Önek Eşleşmeleri

Kapsam:
1. BITISIK_AYRIK: 'Gençlik Spor' <-> 'Gençlikspor', 'Belediye Spor' <-> 'Belediyespor',
   'Ata Spor' <-> 'Ataspor', 'Demir Spor' <-> 'Demirspor' vb. (il uyumlu).
2. KESIK_SON_EK: Son kelimesi PDF sütununda kesilmiş kayıtlar ('... Ortaoku', '... İlkok',
   '... Kolej', '... Lises', '... Kulüb', '... Belediyes', '... Müdürlüğ') -> tam adı varsa birleştir.
3. ONEK_30_KARAKTER: 24-32 karakter uzunluğunda kesilmiş olup aynı ildeki tam adın
   birebir öneki (startswith) olan kayıtlar (okul/kulüp ayrımı ve sayı korumasıyla).
4. OZEL_ONEK_FARKI: Aynı ilde yalnızca baştaki/içteki 'Özel' kelimesiyle ayrılan birebir aynı okullar.

Varsayılan mod --dry-run (salt-okunur).
"""
import argparse
import csv
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "yuzme_projesi"))

from sonuclar.sqlite_tr import tr_fold
from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

SCHOOL_WORDS = ("ilkokulu", "ortaokulu", "lisesi", "koleji", "okullari", "okulu", "imam hatip", "anaokulu")
SCHOOL_LEVELS = ("ilkokulu", "ortaokulu", "lisesi", "anaokulu", "ilkogretim")

TRUNC_ENDINGS = [
    (r"\bortaok(?:ul?)?$", "ortaokulu"),
    (r"\bort\.?$", "ortaokulu"),
    (r"\bilkok(?:ul)?$", "ilkokulu"),
    (r"\blises$", "lisesi"),
    (r"\blise$", "lisesi"),
    (r"\bkolej$", "koleji"),
    (r"\bkulub$", "kulubu"),
    (r"\bbelediyes$", "belediyesi"),
    (r"\buniversites$", "universitesi"),
    (r"\bmudurlug$", "mudurlugu"),
    (r"\bokullar$", "okullari"),
    (r"\bokul$", "okulu"),
]


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def norm_base(name: str) -> str:
    s = tr_fold(name or "")
    s = re.sub(r"[.\-,/()'\"]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_compact(name: str) -> str:
    s = norm_base(name)
    for a, b in [
        ("genclik spor", "genclikspor"),
        ("belediye spor", "belediyespor"),
        ("belediyesi spor", "belediyespor"),
        ("ata spor", "ataspor"),
        ("demir spor", "demirspor"),
        ("su sporlari", "susporlari"),
        ("spor kulubu", "sporkulubu"),
        ("imam hatip", "imamhatip"),
        ("ilk ogretim", "ilkogretim"),
        ("anadolu lisesi", "anadolulisesi"),
    ]:
        s = s.replace(a, b)
    return s


def is_school(r: dict) -> bool:
    if r["okul_mu"]:
        return True
    nf = tr_fold(r["kulup_adi"])
    return any(w in nf for w in SCHOOL_WORDS)


def school_level(name: str) -> str:
    nf = tr_fold(name)
    for w in SCHOOL_LEVELS:
        if w in nf:
            return w
    return ""


def numbers_in(name: str):
    return tuple(re.findall(r"\d+", name))


def il_compatible(r1: dict, r2: dict, require_one_nonempty_for_school: bool = True) -> bool:
    il1, il2 = r1["il"] or "", r2["il"] or ""
    if il1 and il2:
        return tr_lower(il1) == tr_lower(il2)
    if require_one_nonempty_for_school and (is_school(r1) or is_school(r2)):
        # İkisi de boşsa veya okulsa şehir adı isimde geçiyorsa izin ver, aksi halde dikkatli ol
        return bool(il1 or il2)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi, toplam_sporcu_sayisi
            FROM kulupler
            ORDER BY id
            """
        ).fetchall()
        if "*" not in r["kulup_adi"]
    ]

    by_id = {r["id"]: r for r in rows}
    norm_map = defaultdict(list)
    compact_map = defaultdict(list)
    ozel_map = defaultdict(list)

    for r in rows:
        nb = norm_base(r["kulup_adi"])
        nc = norm_compact(r["kulup_adi"])
        no_ozel = re.sub(r"\bozel\s+", "", nb).strip()
        if nb:
            norm_map[nb].append(r)
        if nc:
            compact_map[nc].append(r)
        if no_ozel:
            ozel_map[no_ozel].append(r)

    proposals = {}  # kaynak_id -> dict

    def register(kural, src, tgt, reason):
        if src["id"] == tgt["id"]:
            return
        if not il_compatible(src, tgt, require_one_nonempty_for_school=False):
            return
        if numbers_in(src["kulup_adi"]) != numbers_in(tgt["kulup_adi"]):
            return
        # Eğer okul kademeleri ikisinde de açıkça varsa ve farklıysa birleştirme
        lv1, lv2 = school_level(src["kulup_adi"]), school_level(tgt["kulup_adi"])
        if lv1 and lv2 and lv1 != lv2:
            return
        # İlk bulguyu koru (en yüksek kesinlik sırası)
        if src["id"] not in proposals:
            proposals[src["id"]] = {
                "id": src["id"],
                "eski_ad": src["kulup_adi"],
                "il": src["il"] or "",
                "yaris_sayisi": src["toplam_yaris_sayisi"],
                "kural": kural,
                "islem": "BIRLESTIR_REGEX_KESIK",
                "hedef_id": tgt["id"],
                "hedef_ad": tgt["kulup_adi"],
                "hedef_il": tgt["il"] or "",
                "hedef_yaris_sayisi": tgt["toplam_yaris_sayisi"],
                "neden": reason,
            }

    # 1. BITISIK_AYRIK
    for nc, grp in compact_map.items():
        if len(grp) < 2:
            continue
        grp.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
        master = grp[0]
        for other in grp[1:]:
            if norm_base(master["kulup_adi"]) != norm_base(other["kulup_adi"]):
                if (is_school(master) or is_school(other)) and master["il"] and other["il"] and tr_lower(master["il"]) != tr_lower(other["il"]):
                    continue
                register("1_BITISIK_AYRIK", other, master, f"compact='{nc}'")

    # 2. KESIK_SON_EK
    for r in rows:
        nb = norm_base(r["kulup_adi"])
        for pat, rep in TRUNC_ENDINGS:
            if re.search(pat, nb):
                cand = re.sub(pat, rep, nb)
                matches = [m for m in norm_map.get(cand, []) if m["id"] != r["id"]]
                if matches:
                    matches.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
                    tgt = matches[0]
                    if (is_school(r) or is_school(tgt)) and r["il"] and tgt["il"] and tr_lower(r["il"]) != tr_lower(tgt["il"]):
                        continue
                    register("2_KESIK_SON_EK", r, tgt, f"{nb} -> {cand}")
                break

    # 3. ONEK_30_KARAKTER (startswith, 24-32 char kesik kayıtlar -> en uzun tam kayıt)
    for r in rows:
        raw = r["kulup_adi"].strip()
        if not (24 <= len(raw) <= 32):
            continue
        nb = norm_base(raw)
        if len(nb) < 20:
            continue
        cands = []
        for other in rows:
            if other["id"] == r["id"]:
                continue
            if len(other["kulup_adi"].strip()) <= len(raw) + 1:
                continue
            onb = norm_base(other["kulup_adi"])
            if onb.startswith(nb):
                is_mid_word_cut = len(onb) > len(nb) and onb[len(nb)] != " "
                tail = onb[len(nb):].strip()
                pure_suffixes = {
                    "kulubu", "dernegi", "spor kulubu", "genclik ve spor kulubu",
                    "mudurlugu", "kampusu", "egitim kurumlari",
                }
                # Yalnızca kelime ortasından kesilmiş (onb[len(nb)] != " ") veya yalnızca genel son ek ekleyenler
                if not is_mid_word_cut and tail not in pure_suffixes:
                    continue
                if r["il"] and other["il"] and tr_lower(r["il"]) != tr_lower(other["il"]):
                    continue
                if not r["il"] and not other["il"] and is_school(r):
                    continue
                cands.append(other)
        if len(cands) == 1:
            tgt = cands[0]
            register("3_ONEK_30_KARAKTER", r, tgt, f"prefix_len={len(raw)}")

    # 4. OZEL_ONEK_FARKI (aynı ilde sadece 'Özel' kelimesi farkı)
    for key, grp in ozel_map.items():
        if len(grp) < 2:
            continue
        # Aynı il içinde grupla
        by_il = defaultdict(list)
        for r in grp:
            if r["il"]:
                by_il[tr_lower(r["il"])].append(r)
        for il_k, igrp in by_il.items():
            if len(igrp) < 2:
                continue
            igrp.sort(key=lambda x: (-x["toplam_yaris_sayisi"], x["id"]))
            master = igrp[0]
            for other in igrp[1:]:
                if norm_base(master["kulup_adi"]) != norm_base(other["kulup_adi"]):
                    register("4_OZEL_ONEK_FARKI", other, master, f"ozel='{key}'")

    # Zincirleme hedef kontrolü: eğer bir hedef kendisi kaynak olarak silinecekse nihai hedefe bağla
    for src_id, p in list(proposals.items()):
        seen = {src_id}
        cur_tgt = p["hedef_id"]
        while cur_tgt in proposals and cur_tgt not in seen:
            seen.add(cur_tgt)
            cur_tgt = proposals[cur_tgt]["hedef_id"]
        if cur_tgt != p["hedef_id"]:
            tgt_row = by_id[cur_tgt]
            p["hedef_id"] = cur_tgt
            p["hedef_ad"] = tgt_row["kulup_adi"]
            p["hedef_il"] = tgt_row["il"] or ""
            p["hedef_yaris_sayisi"] = tgt_row["toplam_yaris_sayisi"]

    report_rows = sorted(proposals.values(), key=lambda x: (x["kural"], x["id"]))
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "uygulanan" if args.apply else "dry_run"
    csv_path = REPORT_DIR / f"faz1_adim1_2_4_d_1_regex_kesik_onek_{suffix}.csv"

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "eski_ad", "il", "yaris_sayisi", "kural", "islem",
                "hedef_id", "hedef_ad", "hedef_il", "hedef_yaris_sayisi", "neden",
            ],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    counts = defaultdict(int)
    for rr in report_rows:
        counts[rr["kural"]] += 1

    print(f"Mod: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Toplam birlestirilecek kayit: {len(report_rows)}")
    print("Kural dagilimi:", dict(counts))
    print(f"Rapor: {csv_path}")

    if args.apply:
        cur = conn.cursor()
        try:
            for rr in report_rows:
                merge_club(cur, rr["id"], rr["hedef_id"])
            conn.commit()
            print("Veritabani basariyla guncellendi.")
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    main()
