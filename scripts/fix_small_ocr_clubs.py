# -*- coding: utf-8 -*-
"""
fix_small_ocr_clubs.py
======================
3'ten az sporcusu olan şüpheli kulüpleri (parsing/OCR hatalı kayıtlar)
büyük/doğru kulüplerle güvenli kurallar çerçevesinde eşleştirip birleştirir.

Kurallar:
1. Yalnızca `okul_mu=0` resmi kulüpler içinde (< 3 tekil sporcu -> >= 3 tekil sporcu) çalışır.
2. Eşleştirme katmanları:
   - EXACT_CLEAN: Ön-ek/son-ek temizliği (TUR, CYP, S13/S14, (Ferdi), SW6.4, S.K./GSK/K. açılımı,
     kuluebue/klubu/kulüb OCR düzeltmeleri) sonrası birebir eşleşme.
   - PREFIX_TRUNC: En az 18 karakterlik uzatılmış adın diğerinin ön-eki olması (kırpılmış PDF satırları).
   - SHARED_ATHLETE_FUZZY: En az 1 ortak sporcu + >=82 token benzerliği + çelişen il/şube adı yok.
   - STEM_UNIQUE: Benzersiz kulüp kökü (>=5 karakter) + >=78 benzerlik + çelişen il/şube adı yok.
3. Birleştirme sırasında `yaris_sonuclari.kulup_id`, `sporcular.birincil_kulup_id`,
   `sporcu_kulup_tarihce` kayıtları ve kulüp sayaçları atomik olarak güncellenir.

Kullanım:
    python scripts/fix_small_ocr_clubs.py --dry-run
    python scripts/fix_small_ocr_clubs.py --apply
"""

import argparse
import os
import re
import sys
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Set, Tuple

import django

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
YUZME_APP_DIR = os.path.join(ROOT_DIR, "yuzme_projesi")
if YUZME_APP_DIR not in sys.path:
    sys.path.insert(0, YUZME_APP_DIR)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "yuzme_projesi.settings")
django.setup()

from django.db import connection, transaction
from sonuclar.models import Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu

_KULUP_FIELDS = (
    "id",
    "kulup_adi",
    "il",
    "okul_mu",
    "toplam_sporcu_sayisi",
    "toplam_yaris_sayisi",
    "ilk_yaris_tarihi",
    "son_yaris_tarihi",
)

TR_PROVINCES_NORM = {
    "adana", "adiyaman", "afyon", "afyonkarahisar", "agri", "aksaray", "amasya", "ankara",
    "antalya", "ardahan", "artvin", "aydin", "balikesir", "bartin", "batman", "bayburt",
    "bilecik", "bingol", "bitlis", "bolu", "burdur", "bursa", "canakkale", "cankiri",
    "corum", "denizli", "diyarbakir", "duzce", "edirne", "elazig", "erzincan", "erzurum",
    "eskisehir", "gaziantep", "giresun", "gumushane", "hakkari", "hatay", "igdir", "isparta",
    "istanbul", "izmir", "kahramanmaras", "karabuk", "karaman", "kars", "kastamonu", "kayseri",
    "kirikkale", "kirklareli", "kirsehir", "kilis", "kocaeli", "konya", "kutahya", "malatya",
    "manisa", "mardin", "mersin", "mugla", "mus", "nevsehir", "nigde", "ordu", "osmaniye",
    "rize", "sakarya", "samsun", "siirt", "sinop", "sivas", "sanliurfa", "sirnak", "tekirdag",
    "tokat", "trabzon", "tunceli", "usak", "van", "yalova", "yozgat", "zonguldak",
    "corlu", "eregli", "alanya", "manavgat", "bodrum", "fethiye", "marmaris", "iskenderun", "karesi",
    "gebze", "talas", "karsiyaka", "bornova", "konak", "besiktas", "kadikoy", "uskudar", "bakirkoy",
    "fatih", "beylikduzu", "kartal", "pendik", "maltepe", "ataşehir", "atasehir", "cankaya", "yenimahalle",
    "mamak", "kecioren", "etimesgut", "sincan", "nilufer", "osmangazi", "yildirim", "inegol", "pamukkale",
    "merkezefendi", "sehitkamil", "sahinbey", "tepebasi", "odunpazari", "atakum", "ilkadim", "ortahisar",
}


def normalize_tr(s: str) -> str:
    trans = str.maketrans("çğıİöşüÇĞİÖŞÜə", "cgiiOsuCGIOSUe".replace("O", "o"))
    s = (s or "").replace("\u0307", "").translate(trans)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9\s]", " ", s).strip()


def token_sort_ratio(a: str, b: str) -> float:
    sa = " ".join(sorted(a.split()))
    sb = " ".join(sorted(b.split()))
    return SequenceMatcher(None, sa, sb).ratio() * 100.0


def clean_club_raw(s: str) -> str:
    s = (s or "").strip()
    s = re.sub(r"^(?:\(Ferdi\)|TUR\s+|CYP\s+|S\d{1,2}\s+|19[89]\d\s+|34M/|3AMA|[\-\.\,\s]+)", "", s, flags=re.IGNORECASE)
    # Yapışık yarış derecesi ve sonrasındaki puan/parça kalıntılarını temizle (ör. 3:04.89227ib, /2:41.30252ib)
    s = re.sub(r"[\s/\.]*\d{1,2}:\d{2}\.\d{2}.*$", "", s)
    s = re.sub(r"\s+SW(?:\d+(?:\.\d+)?)?$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\.[A-Z]\s+[A-Z]{2,4}$", "", s)
    s = re.sub(r"\(\s*\d{1,2}\s*-\s*\d{1,2}\s*Ya[şs]\s*\)\s*$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*-\s*(?:ist(?:anbul)?|ank(?:ara)?|izm(?:ir)?|bursa|adana|antalya)\.?\s*$", "", s, flags=re.IGNORECASE)
    return s.strip()


def expand_norm(s: str) -> str:
    n = normalize_tr(clean_club_raw(s))
    n = re.sub(r"\bsporkulub\w*\b", "spor kulubu", n)
    n = re.sub(r"\bs\.?\s*k\.?\b", "spor kulubu", n)
    n = re.sub(r"\bg\.?\s*s\.?\s*k\.?\b", "genclik ve spor kulubu", n)
    n = re.sub(r"\by\.?\s*s\.?\s*k\.?\b", "yuzme spor kulubu", n)
    n = re.sub(r"\bk\.?$", "kulubu", n)
    n = re.sub(r"\bbld\.?\b", "belediyesi", n)
    n = re.sub(r"\b(kulubi|kulub|klubu|klupu|kuli|kulu|kulut|kuluebue|kulubue)\b", "kulubu", n)
    n = re.sub(r"\b(derneg|dern|derne)\b", "dernegi", n)
    n = re.sub(r"\b(sp\.?\s*kl\.?|sp\.?\s*kul\.?)\b", "spor kulubu", n)
    n = re.sub(r"\bsu\s+sporlari\b", "su sporlari", n)
    n = re.sub(r"\s+", " ", n).strip()
    return n


def stem_norm(n: str) -> str:
    st = re.sub(
        r"\b(genclik ve spor kulubu|genclik spor kulubu|yuzme ve sualti sporlari kulubu|"
        r"sualti sporlari ihtisas ve yuzme kulubu|yuzme spor kulubu|spor kulubu dernegi|"
        r"spor kulubu|kulubu|dernegi|belediyespor|belediye spor|belediyesi|ihtisas|ve)\b",
        " ",
        n,
    )
    return re.sub(r"\s+", " ", st).strip()


def _has_conflicting_location(e1: str, e2: str, raw1: str = "", raw2: str = "") -> bool:
    t1 = set(e1.split()) & TR_PROVINCES_NORM
    t2 = set(e2.split()) & TR_PROVINCES_NORM
    if t1 and t2 and not (t1 & t2):
        return True
    m1 = re.search(r"\(([A-Z0-9]{1,2})\)\s*$", (raw1 or "").strip())
    m2 = re.search(r"\(([A-Z0-9]{1,2})\)\s*$", (raw2 or "").strip())
    if m1 and m2 and m1.group(1) != m2.group(1):
        return True
    return False


def _merge_club_into(source_id: int, target_id: int) -> Tuple[int, int]:
    """`source_id` kulübünü `target_id` kulübüne taşır ve siler."""
    source = Kulup.objects.only(*_KULUP_FIELDS).get(id=source_id)
    canonical = Kulup.objects.only(*_KULUP_FIELDS).get(id=target_id)

    with transaction.atomic():
        for th in SporcuKulupTarihce.objects.filter(kulup_id=source_id):
            existing_th = SporcuKulupTarihce.objects.filter(
                sporcu_id=th.sporcu_id,
                kulup_id=target_id,
            ).first()
            if existing_th:
                YarisSonucu.objects.filter(sporcu_kulup_tarihce=th).update(
                    sporcu_kulup_tarihce=existing_th,
                    kulup_id=target_id,
                )
                existing_th.toplam_yaris_sayisi = (existing_th.toplam_yaris_sayisi or 0) + (th.toplam_yaris_sayisi or 0)
                if th.ilk_yaris_tarihi and (not existing_th.ilk_yaris_tarihi or th.ilk_yaris_tarihi < existing_th.ilk_yaris_tarihi):
                    existing_th.ilk_yaris_tarihi = th.ilk_yaris_tarihi
                if th.son_yaris_tarihi and (not existing_th.son_yaris_tarihi or th.son_yaris_tarihi > existing_th.son_yaris_tarihi):
                    existing_th.son_yaris_tarihi = th.son_yaris_tarihi
                if th.aktif_kulup_mu:
                    existing_th.aktif_kulup_mu = 1
                existing_th.save(
                    update_fields=[
                        "toplam_yaris_sayisi",
                        "ilk_yaris_tarihi",
                        "son_yaris_tarihi",
                        "aktif_kulup_mu",
                    ]
                )
                th.delete()
            else:
                th.kulup_id = target_id
                th.save(update_fields=["kulup"])

        ys_updated = YarisSonucu.objects.filter(kulup_id=source_id).update(kulup_id=target_id)
        sp_updated = Sporcu.objects.filter(birincil_kulup_id=source_id).update(birincil_kulup_id=target_id)

        canonical.toplam_sporcu_sayisi = YarisSonucu.objects.filter(kulup_id=target_id).values("sporcu_id").distinct().count()
        canonical.toplam_yaris_sayisi = YarisSonucu.objects.filter(kulup_id=target_id).count()
        if source.ilk_yaris_tarihi and (not canonical.ilk_yaris_tarihi or source.ilk_yaris_tarihi < canonical.ilk_yaris_tarihi):
            canonical.ilk_yaris_tarihi = source.ilk_yaris_tarihi
        if source.son_yaris_tarihi and (not canonical.son_yaris_tarihi or source.son_yaris_tarihi > canonical.son_yaris_tarihi):
            canonical.son_yaris_tarihi = source.son_yaris_tarihi
        canonical.save(
            update_fields=[
                "toplam_sporcu_sayisi",
                "toplam_yaris_sayisi",
                "ilk_yaris_tarihi",
                "son_yaris_tarihi",
            ]
        )

        source.delete()
        return ys_updated, sp_updated


def find_small_club_merges() -> List[Dict]:
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT k.id, k.kulup_adi, COALESCE(k.okul_mu, 0),
                   COUNT(DISTINCT ys.sporcu_id) AS sp_cnt,
                   COUNT(ys.id) AS ys_cnt
            FROM kulupler k
            LEFT JOIN yaris_sonuclari ys ON ys.kulup_id = k.id
            GROUP BY k.id
            """
        )
        clubs = cur.fetchall()

        club_aths: Dict[int, Set[int]] = defaultdict(set)
        cur.execute(
            "SELECT DISTINCT sporcu_id, kulup_id FROM yaris_sonuclari WHERE sporcu_id IS NOT NULL AND kulup_id IS NOT NULL"
        )
        for sid, kid in cur.fetchall():
            club_aths[kid].add(sid)

    off_big = [c for c in clubs if c[2] == 0 and c[3] >= 3]
    off_small = [c for c in clubs if c[2] == 0 and c[3] < 3]

    big_by_exp = defaultdict(list)
    big_by_stem = defaultdict(list)
    big_exp_list = []
    for c in off_big:
        e = expand_norm(c[1])
        st = stem_norm(e)
        big_by_exp[e].append(c)
        big_exp_list.append((c, e))
        if st and len(st) >= 5:
            big_by_stem[st].append(c)

    matches = []
    for c in off_small:
        cid, cname, _, sp_cnt, ys_cnt = c
        e = expand_norm(cname)
        if not e or len(e) < 3:
            continue
        e_ns = e.replace(" ", "")
        st = stem_norm(e)
        aths = club_aths[cid]

        # 1. EXACT_CLEAN
        if e in big_by_exp:
            target = max(big_by_exp[e], key=lambda x: (x[3], x[4], -x[0]))
            sh = len(aths & club_aths[target[0]])
            matches.append({
                "src": c, "dst": target, "tier": "EXACT_CLEAN", "score": 100.0, "shared": sh
            })
            continue

        # 2. PREFIX_TRUNC (kırpılmış veya boşluksuz yapışık uzun kulüp adları)
        trunc_cands = []
        if len(e) >= 16 or len(e_ns) >= 16:
            for bc, be in big_exp_list:
                be_ns = be.replace(" ", "")
                if _has_conflicting_location(e, be, cname, bc[1]):
                    continue
                sh = len(aths & club_aths[bc[0]])
                if len(e) >= 18 and len(be) >= 18 and (be.startswith(e) or e.startswith(be)):
                    ratio = min(len(e), len(be)) / max(len(e), len(be))
                    if ratio >= 0.78:
                        trunc_cands.append((ratio, sh, bc))
                        continue
                # Boşluksuz ön-ek eşleşmesi (ör. 'fatihkarakurtalphaacade' -> 'fatihkarakurtalphaacademysporkulubu')
                # Son 1 karakter OCR gürültüsü olabilir (ör. 'acadei' -> 'acade')
                e_ns_trim = e_ns[:-1] if len(e_ns) >= 18 and not be_ns.startswith(e_ns) and be_ns.startswith(e_ns[:-1]) else e_ns
                if len(e_ns_trim) >= 16 and be_ns.startswith(e_ns_trim):
                    ratio = len(e_ns_trim) / len(be_ns)
                    if ratio >= (0.55 if sh > 0 else 0.70):
                        trunc_cands.append((ratio, sh, bc))
        if trunc_cands:
            trunc_cands.sort(key=lambda x: (-x[1], -x[0], -x[2][3]))
            best_ratio, sh, target = trunc_cands[0]
            matches.append({
                "src": c, "dst": target, "tier": "PREFIX_TRUNC", "score": round(best_ratio * 100, 1), "shared": sh
            })
            continue

        # 3. SHARED_ATHLETE_FUZZY
        best_sh = None
        for bc, be in big_exp_list:
            sh = len(aths & club_aths[bc[0]])
            if sh == 0:
                continue
            if _has_conflicting_location(e, be, cname, bc[1]):
                continue
            be_ns = be.replace(" ", "")
            sc = max(
                token_sort_ratio(e, be),
                SequenceMatcher(None, e_ns, be_ns).ratio() * 100.0,
            )
            if sc >= 82.0:
                if not best_sh or (sh, sc, bc[3]) > (best_sh[1], best_sh[0], best_sh[2][3]):
                    best_sh = (sc, sh, bc)
        if best_sh:
            sc, sh, target = best_sh
            matches.append({
                "src": c, "dst": target, "tier": "SHARED_ATHLETE_FUZZY", "score": round(sc, 1), "shared": sh
            })
            continue

        # 4. STEM_UNIQUE (yalnızca tekil kök ve yüksek benzerlik)
        if st in big_by_stem and len(big_by_stem[st]) == 1:
            target = big_by_stem[st][0]
            be = expand_norm(target[1])
            if not _has_conflicting_location(e, be, cname, target[1]):
                sc = token_sort_ratio(e, be)
                sh = len(aths & club_aths[target[0]])
                if sc >= 78.0 or sh > 0:
                    matches.append({
                        "src": c, "dst": target, "tier": "STEM_UNIQUE", "score": round(sc, 1), "shared": sh
                    })
                    continue

    return matches


def main() -> int:
    parser = argparse.ArgumentParser(description="3'ten az sporculu OCR/parsing hatalı kulüpleri birleştirir.")
    parser.add_argument("--apply", action="store_true", help="Değişiklikleri veritabanına uygular")
    parser.add_argument("--dry-run", action="store_true", help="Değişiklik yapmadan önizleme gösterir (varsayılan)")
    args = parser.parse_args()

    do_apply = bool(args.apply and not args.dry_run)
    matches = find_small_club_merges()

    by_tier = defaultdict(int)
    total_ys = 0
    total_sp = 0
    for m in matches:
        by_tier[m["tier"]] += 1
        src = m["src"]
        dst = m["dst"]
        if do_apply:
            ys_u, sp_u = _merge_club_into(src[0], dst[0])
        else:
            ys_u, sp_u = src[4], src[3]
        total_ys += ys_u
        total_sp += sp_u
        print(
            f"  [{m['tier']} sc={m['score']} sh={m['shared']}] "
            f"ID={src[0]} '{src[1]}' (sp={src[3]}, ys={src[4]}) ===> "
            f"ID={dst[0]} '{dst[1]}' (sp={dst[3]})"
        )

    if do_apply:
        with connection.cursor() as cur:
            cur.execute(
                """
                DELETE FROM kulupler
                WHERE NOT EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id)
                  AND NOT EXISTS (SELECT 1 FROM sporcular s WHERE s.birincil_kulup_id = kulupler.id)
                  AND NOT EXISTS (SELECT 1 FROM sporcu_kulup_tarihce t WHERE t.kulup_id = kulupler.id)
                """
            )
            orphan_deleted = cur.rowcount
    else:
        with connection.cursor() as cur:
            orphan_deleted = cur.execute(
                """
                SELECT COUNT(*) FROM kulupler
                WHERE NOT EXISTS (SELECT 1 FROM yaris_sonuclari y WHERE y.kulup_id = kulupler.id)
                  AND NOT EXISTS (SELECT 1 FROM sporcular s WHERE s.birincil_kulup_id = kulupler.id)
                  AND NOT EXISTS (SELECT 1 FROM sporcu_kulup_tarihce t WHERE t.kulup_id = kulupler.id)
                """
            ).fetchone()[0]

    mode = "UYGULANDI" if do_apply else "DRY-RUN"
    print(f"\n[+] İŞLEM {mode}:")
    print(f"    - Birleştirilen kulüp : {len(matches)} ({dict(by_tier)})")
    print(f"    - Etkilenen yarış     : {total_ys}")
    print(f"    - Etkilenen sporcu    : {total_sp}")
    print(f"    - Boş/yetim kulüp     : {orphan_deleted}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
