# -*- coding: utf-8 -*-
"""
Faz 1 - Adım 1.3.b (Analiz): Kesin Okul Yarışlarında Yer Alan `okul_mu = 0` Takımlar

Kurallar:
- `events.musabaka_adi` içinde 'okul spor', 'okullar', 'meb', 'liseler' geçen kesin okul yarışları seçilir.
- Bu yarışlarda yer alan ve `okul_mu = 0` olan tüm takımlar (Ferdi hariç) listelenir;
  toplam yarışları, okul yarışlarındaki payı ve örnek yarış adları raporlanır.

Salt-okunur analiz betiğidir.
"""
import csv
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Kesin okul yarışlarını belirle
    events = conn.execute("SELECT id, musabaka_adi FROM events").fetchall()
    school_event_ids = {
        e["id"]
        for e in events
        if e["musabaka_adi"]
        and any(
            kw in e["musabaka_adi"].lower()
            for kw in ("okul spor", "okullar", "meb", "okul müsabak", "okul musabak", "okullararası", "okullar arasi")
        )
    }

    rows = conn.execute("""
        SELECT k.id, k.kulup_adi, k.il, k.okul_mu,
               ys.event_id, e.musabaka_adi
        FROM yaris_sonuclari ys
        JOIN kulupler k ON k.id = ys.kulup_id
        JOIN events e ON e.id = ys.event_id
        WHERE k.okul_mu = 0 AND k.id != 2486
    """).fetchall()

    from collections import defaultdict
    stats = defaultdict(lambda: {"total_ys": 0, "okul_ys": 0, "okul_events": set(), "kulup_adi": "", "il": ""})
    for r in rows:
        cid = r["id"]
        st = stats[cid]
        st["kulup_adi"] = r["kulup_adi"]
        st["il"] = r["il"] or ""
        st["total_ys"] += 1
        if r["event_id"] in school_event_ids:
            st["okul_ys"] += 1
            st["okul_events"].add(r["musabaka_adi"])

    out = []
    for cid, st in stats.items():
        if st["okul_ys"] == 0:
            continue
        oran = st["okul_ys"] / st["total_ys"]
        out.append({
            "id": cid,
            "kulup_adi": st["kulup_adi"],
            "il": st["il"],
            "toplam_yaris": st["total_ys"],
            "okul_yaris": st["okul_ys"],
            "okul_orani": f"{oran:.2f}",
            "ornek_okul_yarislari": " | ".join(sorted(st["okul_events"])[:3]),
        })

    out.sort(key=lambda x: (-float(x["okul_orani"]), -x["okul_yaris"], x["id"]))

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "faz1_adim1_3_b_okul_yarisi_kulup_analiz.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["id", "kulup_adi", "il", "toplam_yaris", "okul_yaris", "okul_orani", "ornek_okul_yarislari"],
        )
        writer.writeheader()
        writer.writerows(out)

    print(f"Kesin okul yarisi sayisi: {len(school_event_ids)}")
    print(f"Bu yarislarda yer alan okul_mu=0 kayit sayisi: {len(out)}")
    print(f"Rapor: {csv_path}")


if __name__ == "__main__":
    main()
