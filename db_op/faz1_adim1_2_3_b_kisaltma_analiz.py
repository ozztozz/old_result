# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.2.3.b: Kısaltma ve Kesik Kelime Frekans Analizi (Salt-Okunur)
"""
import sqlite3
import re
from collections import Counter, defaultdict

DB_PATH = "db_op/yuzme_work.db"


def main():
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        "SELECT id, kulup_adi, okul_mu, il, toplam_yaris_sayisi FROM kulupler"
    ).fetchall()

    dot_tokens = Counter()
    dot_examples = defaultdict(list)

    no_dot_targets = {
        "ih", "iht", "yi", "yik", "yisk",
        "uni", "üniv", "üni", "ünv", "unv", "ün",
        "sk", "gsk", "bbsk", "bsb", "bşb", "gsim", "gsım", "yk",
        "klb", "kl", "sp", "spr", "bld", "bel", "beld",
        "oo", "io", "ioo", "iöo", "al", "fl", "mtal", "aihl", "iho", "eml", "teml",
        "esk", "ank", "ist", "izm",
    }
    nodot_tokens = Counter()
    nodot_examples = defaultdict(list)

    # Also catch glued dot tokens like "Esk.Yüzme" or "S.K.İzmir"
    glued_dot = Counter()
    glued_examples = defaultdict(list)

    for cid, name, okul, il, ys in rows:
        if "*" in name:
            continue
        for raw_t in name.split():
            t_clean = raw_t.strip(",;()\"'")
            if not t_clean:
                continue
            if "." in t_clean:
                # Check if glued word after dot (e.g. Esk.Yüzme or S.K.İzmir)
                if re.search(r"\.[A-Za-zÇĞİÖŞÜçğıöşü]{2,}", t_clean):
                    glued_dot[t_clean] += 1
                    if len(glued_examples[t_clean]) < 3:
                        glued_examples[t_clean].append((cid, name))
                k = t_clean.lower()
                dot_tokens[k] += 1
                if len(dot_examples[k]) < 3:
                    dot_examples[k].append((cid, name))
            else:
                k = t_clean.lower().replace("i̇", "i").replace("ı", "i")
                k_tr = t_clean.lower().replace("i̇", "i")
                if k in no_dot_targets or k_tr in no_dot_targets or (
                    len(t_clean) in (2, 3, 4) and t_clean.isupper() and t_clean.isalpha()
                ):
                    nodot_tokens[t_clean] += 1
                    if len(nodot_examples[t_clean]) < 3:
                        nodot_examples[t_clean].append((cid, name))

    print(f"Toplam kulup (* haric): {sum(1 for _, n, *_ in rows if '*' not in n)}")
    print("\n=== EN SIK NOKTALI TOKENLAR (ILK 80) ===")
    for k, v in dot_tokens.most_common(80):
        ex = " | ".join(f"{c}:{n}" for c, n in dot_examples[k])
        print(f"{v:4d}  {k:24s} -> {ex}")

    print("\n=== NOKTAYA BITISIK KELIMELER (ILK 40) ===")
    for k, v in glued_dot.most_common(40):
        ex = " | ".join(f"{c}:{n}" for c, n in glued_examples[k])
        print(f"{v:4d}  {k:24s} -> {ex}")

    print("\n=== NOKTASIZ HEDEF KISALTMALAR / KISA BUYUK HARF TOKENLAR (ILK 80) ===")
    for k, v in nodot_tokens.most_common(80):
        ex = " | ".join(f"{c}:{n}" for c, n in nodot_examples[k])
        print(f"{v:4d}  {k:24s} -> {ex}")


if __name__ == "__main__":
    main()
