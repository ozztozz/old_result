"""
Adım 2.3.f: 1612 ve 1618 numaralı yarışlarda bayrak (Serbest/Karışık Bayrak)
satırlarına yanlışlıkla bağlanmış bireysel sporcuları kulüplerinin
cinsiyet='Takım' bayrak kayıtlarına aktarır ve etkilenen sporcuların
toplam_yaris_sayisi / birincil_kulup_id / tarihçe kayıtlarını günceller.
"""

import argparse
import os
import sqlite3
import unicodedata


def norm_tr(s: str) -> str:
    s = (s or "").strip().upper()
    for a, b in [("İ", "I"), ("I", "I"), ("Ş", "S"), ("Ğ", "G"), ("Ü", "U"), ("Ö", "O"), ("Ç", "C")]:
        s = s.replace(a, b)
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if c.isalnum())


def resolve_or_create_team(conn: sqlite3.Connection, kulup_id: int, apply: bool) -> tuple[int | None, str]:
    krow = conn.execute("SELECT id, kulup_adi FROM kulupler WHERE id=?", (kulup_id,)).fetchone()
    kulup_adi = krow[1] if krow else f"Kulüp #{kulup_id}"
    teams = conn.execute(
        "SELECT id, sporcu_adi FROM sporcular WHERE cinsiyet='Takım' AND birincil_kulup_id=? ORDER BY id",
        (kulup_id,),
    ).fetchall()
    if teams:
        target_norm = norm_tr(kulup_adi)
        for tid, tname in teams:
            if norm_tr(tname) == target_norm:
                return tid, tname
        return teams[0][0], teams[0][1]

    if not apply:
        return None, f"[NEW Takım] {kulup_adi}"

    cur = conn.execute(
        """
        INSERT INTO sporcular (sporcu_adi, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi)
        VALUES (?, 'Takım', ?, 0)
        """,
        (kulup_adi, kulup_id),
    )
    return cur.lastrowid, kulup_adi


def refresh_athlete_stats(conn: sqlite3.Connection, sporcu_id: int) -> None:
    cnt_row = conn.execute(
        """
        SELECT COUNT(*), MIN(e.yaris_tarihi_baslangic), MAX(e.yaris_tarihi_baslangic)
        FROM yaris_sonuclari ys
        LEFT JOIN events e ON e.id = ys.event_id
        WHERE ys.sporcu_id = ?
        """,
        (sporcu_id,),
    ).fetchone()
    cnt, min_dt, max_dt = cnt_row[0], cnt_row[1], cnt_row[2]

    # En son bireysel yarışındaki (veya kalan herhangi bir yarışındaki) kulübü birincil kulüp yap
    last_club_row = conn.execute(
        """
        SELECT ys.kulup_id
        FROM yaris_sonuclari ys
        LEFT JOIN events e ON e.id = ys.event_id
        WHERE ys.sporcu_id = ? AND ys.kulup_id IS NOT NULL
        ORDER BY COALESCE(e.yaris_tarihi_baslangic, '') DESC, ys.id DESC
        LIMIT 1
        """,
        (sporcu_id,),
    ).fetchone()
    primary_club = last_club_row[0] if last_club_row else None

    conn.execute(
        """
        UPDATE sporcular
        SET toplam_yaris_sayisi = ?,
            ilk_yaris_tarihi = ?,
            son_yaris_tarihi = ?,
            birincil_kulup_id = ?
        WHERE id = ?
        """,
        (cnt, min_dt, max_dt, primary_club, sporcu_id),
    )

    # Artık yaris_sonuclari kalmayan tarihçe satırlarını temizle
    conn.execute(
        """
        DELETE FROM sporcu_kulup_tarihce
        WHERE sporcu_id = ?
          AND id NOT IN (
              SELECT DISTINCT sporcu_kulup_tarihce_id
              FROM yaris_sonuclari
              WHERE sporcu_id = ? AND sporcu_kulup_tarihce_id IS NOT NULL
          )
        """,
        (sporcu_id, sporcu_id),
    )


def run(db_path: str, apply: bool) -> None:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT ys.id, ys.event_id, ys.sporcu_id, s.sporcu_adi, s.cinsiyet,
                   ys.kulup_id, ys.stil
            FROM yaris_sonuclari ys
            JOIN sporcular s ON s.id = ys.sporcu_id
            WHERE ys.event_id IN (1612, 1618)
              AND ys.stil LIKE '%Bayrak%'
              AND COALESCE(s.cinsiyet, '') != 'Takım'
            ORDER BY ys.event_id, ys.sporcu_id, ys.id
            """
        ).fetchall()

        print(f"DB: {db_path} | Mode: {'APPLY' if apply else 'DRY-RUN'}")
        print(f"Bulunan yanlis bayrak satiri: {len(rows)}")
        if not rows:
            return

        affected_athletes = set()
        affected_teams = set()
        club_team_cache: dict[int, tuple[int | None, str]] = {}

        for r in rows:
            kid = r["kulup_id"]
            if kid is None:
                print(f"  [SKIP] ys_id={r['id']} kulup_id=NULL")
                continue
            if kid not in club_team_cache:
                club_team_cache[kid] = resolve_or_create_team(conn, kid, apply=apply)
            team_id, team_name = club_team_cache[kid]
            affected_athletes.add(r["sporcu_id"])
            if team_id:
                affected_teams.add(team_id)
            print(
                f"  ys_id={r['id']} (event={r['event_id']}, {r['stil']}): "
                f"sporcu #{r['sporcu_id']} ({r['sporcu_adi']}) -> takım #{team_id} ({team_name})"
            )
            if apply and team_id is not None:
                conn.execute(
                    "UPDATE yaris_sonuclari SET sporcu_id=?, sporcu_kulup_tarihce_id=NULL WHERE id=?",
                    (team_id, r["id"]),
                )

        if apply:
            for sid in sorted(affected_athletes):
                refresh_athlete_stats(conn, sid)
            for tid in sorted(affected_teams):
                cnt = conn.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id=?", (tid,)).fetchone()[0]
                conn.execute("UPDATE sporcular SET toplam_yaris_sayisi=? WHERE id=?", (cnt, tid))
            conn.commit()
            print(f"[OK] {len(rows)} satir tasindi, {len(affected_athletes)} sporcu ve {len(affected_teams)} takim guncellendi.")
        else:
            print("[DRY-RUN] Degisiklik yazilmadi.")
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
