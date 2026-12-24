"""
Adım 1.2.10: Yarış 823'te eski parser sürümüyle yeni açılmış 12 (+1: #26287)
mükerrer kulübü gerçek kanonik kulüplerine birleştirir ve #26310 (Pamukkale Elit
Performans Spor Kulübü) ilini Denizli olarak düzeltir.
"""

import argparse
import os
import sqlite3

MERGE_PAIRS = [
    (26307, 6848),
    (26311, 1989),
    (26312, 6625),
    (26313, 6535),
    (26287, 6535),
    (26314, 1617),
    (26315, 1651),
    (26319, 3791),
    (26321, 4398),
    (26325, 5948),
    (26332, 6083),
    (26333, 4836),
    (26334, 4356),
]
IL_UPDATES = [
    (26310, "Denizli"),
]


def merge_club(conn: sqlite3.Connection, src_id: int, dst_id: int) -> None:
    s_row = conn.execute("SELECT id, kulup_adi FROM kulupler WHERE id=?", (src_id,)).fetchone()
    d_row = conn.execute("SELECT id, kulup_adi FROM kulupler WHERE id=?", (dst_id,)).fetchone()
    if not s_row or not d_row:
        print(f"  [SKIP] #{src_id} -> #{dst_id} (kayit yok)")
        return

    ys_cnt = conn.execute(
        "UPDATE yaris_sonuclari SET kulup_id=? WHERE kulup_id=?", (dst_id, src_id)
    ).rowcount
    sp_cnt = conn.execute(
        "UPDATE sporcular SET birincil_kulup_id=? WHERE birincil_kulup_id=?", (dst_id, src_id)
    ).rowcount

    dup_th_ids = [
        r[0]
        for r in conn.execute(
            """
            SELECT t1.id FROM sporcu_kulup_tarihce t1
            WHERE t1.kulup_id = ?
              AND EXISTS (
                  SELECT 1 FROM sporcu_kulup_tarihce t2
                  WHERE t2.sporcu_id = t1.sporcu_id AND t2.kulup_id = ?
              )
            """,
            (src_id, dst_id),
        ).fetchall()
    ]
    if dup_th_ids:
        ph = ",".join("?" * len(dup_th_ids))
        conn.execute(
            f"UPDATE yaris_sonuclari SET sporcu_kulup_tarihce_id=NULL WHERE sporcu_kulup_tarihce_id IN ({ph})",
            dup_th_ids,
        )
        conn.execute(f"DELETE FROM sporcu_kulup_tarihce WHERE id IN ({ph})", dup_th_ids)

    th_cnt = conn.execute(
        "UPDATE sporcu_kulup_tarihce SET kulup_id=? WHERE kulup_id=?", (dst_id, src_id)
    ).rowcount
    conn.execute("DELETE FROM kulupler WHERE id=?", (src_id,))

    tot_sp = conn.execute(
        "SELECT COUNT(*) FROM sporcular WHERE birincil_kulup_id=?", (dst_id,)
    ).fetchone()[0]
    tot_ys = conn.execute(
        "SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id=?", (dst_id,)
    ).fetchone()[0]
    conn.execute(
        "UPDATE kulupler SET toplam_sporcu_sayisi=?, toplam_yaris_sayisi=? WHERE id=?",
        (tot_sp, tot_ys, dst_id),
    )
    print(
        f"  [MERGED] #{src_id} ({s_row[1]}) -> #{dst_id} ({d_row[1]}) "
        f"[ys={ys_cnt}, sp={sp_cnt}, th={th_cnt}]"
    )


def run(db_path: str, apply: bool) -> None:
    conn = sqlite3.connect(db_path, timeout=60.0)
    try:
        print(f"DB: {db_path} | Mode: {'APPLY' if apply else 'DRY-RUN'}")
        if not apply:
            for src, dst in MERGE_PAIRS:
                print(f"  [DRY-RUN] #{src} -> #{dst}")
            for kid, il in IL_UPDATES:
                print(f"  [DRY-RUN] #{kid} il -> {il}")
            return

        for src, dst in MERGE_PAIRS:
            merge_club(conn, src, dst)
        for kid, il in IL_UPDATES:
            cur = conn.execute("UPDATE kulupler SET il=? WHERE id=?", (il, kid))
            print(f"  [IL] #{kid} -> {il} (rows={cur.rowcount})")
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--db",
        default=os.path.join(os.path.dirname(__file__), "yuzme_work.db"),
        help="SQLite DB yolu",
    )
    parser.add_argument("--apply", action="store_true", help="Degisiklikleri uygula")
    args = parser.parse_args()
    run(args.db, apply=args.apply)
