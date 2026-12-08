# -*- coding: utf-8 -*-
"""
Adil Kulüp Başarı Kartı Motoru — Kapsamlı Birim ve Entegrasyon Testleri.

Kapsam:
- Lig sınırları (25/26/75/76) ve tekil `league_basis` tanımı
- Wilson alt güven sınırı (z=1.96) ve Empirical-Bayes shrinkage (n/(n+k))
- Sonlu örneklem düzeltmeli Gini (eşit dağılım=0, tek sporcu yığılması, min 5 sporcu)
- Z-skoru (`sigma_source`: athlete vs age_event_group) ve ±4 MAD aykırı değer dışlama
- Debutant startların PB paydasından dışlanması ve debutant sayacı
- DSQ filtresi, min. 8 start eşiği -> "Kulüp İçi Takım Özeti" (sıralama/yüzdelik yok)
- Bazalı olmayan sporcunun Kategori B'den dışlanması (min 5 bazalı sporcu)
- Kırılım < 5 kulüp olduğunda `rank_available=False`
- Kategori E–I doğrulaması, kulüp başına 1–2 kart sınırı, madalyanın ana metrik olmaması
- Renderer (Post 1080x1080 & Story 1080x1920) ve eksik fontta `FontConfigurationError`
- Management command (`--format`, `--dry-run`) ve canlı SQLite API entegrasyonu
"""

from __future__ import annotations

import io
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest import TestCase

from PIL import Image

from analytics.club_cards import (
    LEAGUE_BASIS_TEXT,
    ClubAchievementEngine,
    EngineConfig,
    LeagueTier,
    build_methodology_footnote,
    classify_club_in_specs,
    classify_league,
    compute_dynamic_league_specs,
    compute_inverse_gini,
    compute_normalized_shannon_entropy,
    compute_scope_rankings,
    detect_meet_age_scope,
    empirical_bayes_shrinkage,
    filter_mad_outliers,
    wilson_lower_bound,
)
from cards.renderer import CARD_DIMENSIONS, ClubCardRenderer, FontConfigurationError


def _create_synthetic_db(db_path: Path) -> None:
    """
    6 Gelişim Ligi kulübü (≥5 grup eşiği geçsin), 1 Yükselen kulüp (<5 -> lig rank_available=False),
    1 eşik altı kulüp (<8 geçerli start), 1 Ferdi kaydı içeren deterministik SQLite veritabanı.
    """
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE events (
            id INTEGER PRIMARY KEY,
            musabaka_adi TEXT,
            sehir TEXT,
            yaris_tarihi_ham TEXT,
            yaris_tarihi_baslangic TEXT,
            yaris_tarihi_bitis TEXT,
            kaynak_turu TEXT,
            havuz TEXT
        );
        CREATE TABLE kulupler (
            id INTEGER PRIMARY KEY,
            kulup_adi TEXT,
            il TEXT,
            okul_mu INTEGER DEFAULT 0
        );
        CREATE TABLE sporcular (
            id INTEGER PRIMARY KEY,
            sporcu_adi TEXT,
            dogum_yili INTEGER,
            cinsiyet TEXT
        );
        CREATE TABLE yaris_sonuclari (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER,
            sporcu_id INTEGER,
            kulup_id INTEGER,
            cinsiyet TEXT,
            mesafe INTEGER,
            stil TEXT,
            hesaplanan_yas INTEGER,
            sira TEXT,
            seri TEXT,
            derece TEXT,
            derece_saniye REAL,
            puan INTEGER,
            baraj TEXT,
            zaman_kontrolu TEXT,
            dosya_adi TEXT
        );
        """
    )

    events = [
        (1, "2026 Ocak Kupası 50m", "İstanbul", "2026-01-20", "2026-01-20", "2026-01-21", "TYF", "50m"),
        (2, "2026 Şubat Seçme 50m", "İstanbul", "2026-02-20", "2026-02-20", "2026-02-21", "TYF", "50m"),
        (3, "2026 Mart Baraj 50m", "İstanbul", "2026-03-20", "2026-03-20", "2026-03-21", "TYF", "50m"),
        (4, "2026 Mayıs Kupa 50m", "İstanbul", "2026-05-10", "2026-05-10", "2026-05-11", "TYF", "50m"),
        (100, "2026 Temmuz Şampiyonası 50m", "İstanbul", "2026-07-10", "2026-07-10", "2026-07-12", "TYF", "50m"),
    ]
    cur.executemany("INSERT INTO events VALUES (?,?,?,?,?,?,?,?)", events)

    # Kulüpler:
    # 1..5: Gelişim Ligi (İstanbul) -> lig_bazli >= 5, il_bazli >= 5
    # 6: Gelişim Ligi (Ankara) -> lig_bazli >= 5, il_bazli == 1 (<5 -> rank_available=False!)
    # 7: Yükselen Ligi (30 aktif sporcu, İstanbul) -> lig_bazli == 1 (<5 -> rank_available=False!)
    # 8: Eşik Altı Kulüp (7 geçerli start + 2 DNS + 1 DSQ) -> Kulüp İçi Takım Özeti
    # 9: Ferdi (dışlanmalı)
    clubs = [
        (1, "Anadolu Atılım Spor Kulübü", "İstanbul", 0),
        (2, "Ege Denge Yüzme Spor Kulübü", "İstanbul", 0),
        (3, "Marmara Tek Yıldız Spor Kulübü", "İstanbul", 0),
        (4, "Kuzey Çeşitlilik Spor Kulübü", "İstanbul", 0),
        (5, "Güney Sabit Sigma Spor Kulübü", "İstanbul", 0),
        (6, "Başkent Gelişim Spor Kulübü", "Ankara", 0),
        (7, "Boğaziçi Yükselen Spor Kulübü", "İstanbul", 0),
        (8, "Küçük Ada Spor Kulübü", "İstanbul", 0),
        (9, "Ferdi", "", 0),
    ]
    cur.executemany("INSERT INTO kulupler VALUES (?,?,?,?)", clubs)

    ath_id = 1
    club_aths = {}
    sizes = {1: 6, 2: 6, 3: 6, 4: 6, 5: 6, 6: 6, 7: 30, 8: 4, 9: 3}
    for cid, cnt in sizes.items():
        club_aths[cid] = []
        for i in range(cnt):
            # Kulüp 2 (Denge) aynı yaş grubunda birebir eşit TR-Rudolph skoru (Gini=0) üretir;
            # diğer kulüplerde 10-12 yaş karışık (Kategori H alt yaş grubu testi için)
            by = 2014 if cid == 2 else (2016 if (i % 3 == 0) else 2014)
            cur.execute(
                "INSERT INTO sporcular VALUES (?,?,?,?)",
                (ath_id, f"Sporcu_{cid}_{i}", by, "Erkek"),
            )
            club_aths[cid].append(ath_id)
            ath_id += 1

    def add_res(eid, sid, cid, dist, stil, sec, sira="4", derece=None, baraj="HAYIR", zk="GEÇERLİ"):
        d_str = derece if derece is not None else f"{sec:.2f}"
        cur.execute(
            """
            INSERT INTO yaris_sonuclari
            (event_id, sporcu_id, kulup_id, cinsiyet, mesafe, stil, hesaplanan_yas, sira, seri, derece, derece_saniye, puan, baraj, zaman_kontrolu, dosya_adi)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (eid, sid, cid, "Erkek", dist, stil, 12, sira, "Seri 1", d_str, sec, 350, baraj, zk, "sonuc.pdf"),
        )

    # Kulüp 1 (Atılım): 6 sporcu, geçmişte 4 yarış (+1 hatalı 120s MAD aykırı kayıt!), güncel yarışta dev PB + Z>=1.5 + baraj EVET
    for idx, sid in enumerate(club_aths[1]):
        add_res(1, sid, 1, 50, "Serbest", 36.2)
        add_res(2, sid, 1, 50, "Serbest", 35.8)
        add_res(3, sid, 1, 50, "Serbest", 35.4)
        add_res(4, sid, 1, 50, "Serbest", 35.0)
        if idx == 0:
            # Hatalı süre kaydı (medyan ~35.6s, 120.0s -> ±4 MAD dışında dışlanmalı!)
            add_res(2, sid, 1, 50, "Serbest", 120.0)
        add_res(1, sid, 1, 100, "Serbest", 79.5)
        add_res(2, sid, 1, 100, "Serbest", 78.8)
        add_res(3, sid, 1, 100, "Serbest", 78.2)
        add_res(4, sid, 1, 100, "Serbest", 77.6)
        # Güncel müsabaka (12 karşılaştırılabilir start + 2 debutant 50m Kelebek)
        add_res(100, sid, 1, 50, "Serbest", 31.0, sira="1", baraj="EVET")
        add_res(100, sid, 1, 100, "Serbest", 68.5, sira="1", baraj="EVET")
        if idx < 2:
            add_res(100, sid, 1, 50, "Kelebek", 36.5, baraj="EVET")  # Debutant!

    # Kulüp 2 (Denge): 6 sporcu birebir eşit süreler (Gini=0, Depth=1.0), 0 DSQ
    for sid in club_aths[2]:
        for eid, t50, t100 in [(1, 33.4, 74.2), (2, 33.2, 73.8), (3, 33.0, 73.5), (4, 32.9, 73.2)]:
            add_res(eid, sid, 2, 50, "Serbest", t50)
            add_res(eid, sid, 2, 100, "Serbest", t100)
        add_res(100, sid, 2, 50, "Serbest", 32.95, baraj="EVET")
        add_res(100, sid, 2, 100, "Serbest", 73.30, baraj="EVET")

    # Kulüp 3 (Tek Yıldız + 2 DSQ + sadece 2 bazalı sporcu -> Kategori B eligible=False!)
    for idx, sid in enumerate(club_aths[3]):
        t50 = 28.5 if idx == 0 else 44.0
        t100 = 62.0 if idx == 0 else 98.0
        if idx < 2:
            # Sadece 2 sporcunun bazalı var (<5 -> Kategori B hesaplanmamalı!)
            add_res(3, sid, 3, 50, "Serbest", t50 + 0.5)
            add_res(4, sid, 3, 50, "Serbest", t50 + 0.2)
        add_res(100, sid, 3, 50, "Serbest", t50, baraj="HAYIR")
        add_res(100, sid, 3, 100, "Serbest", t100, baraj="HAYIR")
    add_res(100, club_aths[3][1], 3, 50, "Kelebek", None, sira="DQ", derece="DQ")
    add_res(100, club_aths[3][2], 3, 50, "Kelebek", None, sira="DSQ", derece="DSQ")

    # Kulüp 4 (Çeşitlilik): 6 sporcu, 6 farklı branşa dengeli dağılım (yüksek Shannon entropisi)
    diverse_events = [
        (50, "Serbest", 34.0),
        (100, "Serbest", 76.0),
        (50, "Sırtüstü", 39.0),
        (100, "Sırtüstü", 84.0),
        (50, "Kurbağalama", 44.0),
        (50, "Kelebek", 37.5),
    ]
    for idx, sid in enumerate(club_aths[4]):
        ev1 = diverse_events[idx]
        ev2 = diverse_events[(idx + 1) % len(diverse_events)]
        for ev in (ev1, ev2):
            for eid, off in [(1, 1.2), (2, 0.9), (3, 0.6), (4, 0.3)]:
                add_res(eid, sid, 4, ev[0], ev[1], ev[2] + off)
            add_res(100, sid, 4, ev[0], ev[1], ev[2], baraj="EVET")

    # Kulüp 5 (Sabit Sigma): geçmiş 4 yarışta BİREBİR AYNI süre (athlete_sigma=0 -> age_event_group fallback!)
    for sid in club_aths[5]:
        for eid in (1, 2, 3, 4):
            add_res(eid, sid, 5, 50, "Serbest", 34.00)
            add_res(eid, sid, 5, 100, "Serbest", 76.00)
        add_res(100, sid, 5, 50, "Serbest", 32.20, baraj="EVET")
        add_res(100, sid, 5, 100, "Serbest", 72.50, baraj="EVET")

    # Kulüp 6 (Ankara - Gelişim Ligi, Ankara'daki tek kulüp -> il_bazli rank_available=False!)
    for sid in club_aths[6]:
        for eid, off in [(1, 0.9), (2, 0.6), (3, 0.3), (4, 0.1)]:
            add_res(eid, sid, 6, 50, "Serbest", 34.5 + off)
            add_res(eid, sid, 6, 100, "Serbest", 77.0 + off)
        add_res(100, sid, 6, 50, "Serbest", 33.8, baraj="EVET")
        add_res(100, sid, 6, 100, "Serbest", 75.5, baraj="HAYIR")

    # Kulüp 7 (Yükselen Ligi: 30 aktif sporcu 180g'de, Yükselen'deki tek kulüp -> lig_bazli rank_available=False!)
    for idx, sid in enumerate(club_aths[7]):
        add_res(2, sid, 7, 50, "Serbest", 35.0)
        if idx < 6:
            for eid, off in [(1, 0.8), (3, 0.4), (4, 0.2)]:
                add_res(eid, sid, 7, 50, "Serbest", 34.8 + off)
                add_res(eid, sid, 7, 100, "Serbest", 77.5 + off)
            add_res(100, sid, 7, 50, "Serbest", 33.5, baraj="EVET")
            add_res(100, sid, 7, 100, "Serbest", 74.5, baraj="EVET")

    # Kulüp 8 (Eşik Altı: 7 geçerli start + 2 DNS + 1 DSQ -> Takım Özeti)
    for idx, sid in enumerate(club_aths[8]):
        add_res(3, sid, 8, 50, "Serbest", 36.0)
        add_res(100, sid, 8, 50, "Serbest", 35.0, baraj="EVET")
        if idx < 3:
            add_res(100, sid, 8, 100, "Serbest", 79.0, baraj="HAYIR")
    add_res(100, club_aths[8][0], 8, 50, "Kelebek", None, sira="DNS", derece="DNS")
    add_res(100, club_aths[8][1], 8, 50, "Kelebek", None, sira="DNS", derece="DNS")
    add_res(100, club_aths[8][2], 8, 50, "Kelebek", None, sira="DQ", derece="DQ")

    # Kulüp 9 (Ferdi - dışlanmalı)
    for sid in club_aths[9]:
        for _ in range(3):
            add_res(100, sid, 9, 50, "Serbest", 30.0, baraj="EVET")

    conn.commit()
    conn.close()


class StatisticalPrimitivesTests(TestCase):
    def test_league_boundaries_25_26_75_76(self) -> None:
        self.assertEqual(classify_league(1).code, LeagueTier.GELISIM.value)
        self.assertEqual(classify_league(25).code, LeagueTier.GELISIM.value)
        self.assertEqual(classify_league(26).code, LeagueTier.YUKSELEN.value)
        self.assertEqual(classify_league(75).code, LeagueTier.YUKSELEN.value)
        self.assertEqual(classify_league(76).code, LeagueTier.ELIT.value)
        self.assertEqual(classify_league(76).range_label, "76+ Aktif Sporcu")

    def test_wilson_lower_bound_penalizes_small_n(self) -> None:
        # Aynı %100 ham oran: n=8 vs n=40 -> büyük örneklem kesinlikle daha yüksek Wilson alt sınırına sahip olmalı
        w_small = wilson_lower_bound(8, 8, z=1.96)
        w_large = wilson_lower_bound(40, 40, z=1.96)
        self.assertGreater(w_small, 0.65)
        self.assertLess(w_small, 0.72)
        self.assertGreater(w_large, w_small)
        self.assertEqual(wilson_lower_bound(0, 10), 0.0)
        self.assertEqual(wilson_lower_bound(0, 0), 0.0)

    def test_empirical_bayes_shrinkage(self) -> None:
        # n=8, k=8 -> tam yarı ağırlık (0.5 * 10 + 0.5 * 2 = 6.0)
        self.assertAlmostEqual(empirical_bayes_shrinkage(10.0, 8, 2.0, k=8.0), 6.0, places=9)
        # n büyüdükçe kulüp ortalamasına yaklaşır
        eb_n2 = empirical_bayes_shrinkage(10.0, 2, 2.0, k=8.0)
        eb_n32 = empirical_bayes_shrinkage(10.0, 32, 2.0, k=8.0)
        self.assertLess(eb_n2, eb_n32)
        self.assertAlmostEqual(eb_n32, 8.4, places=9)

    def test_gini_equal_skewed_and_min_5_athletes(self) -> None:
        # < 5 sporcu -> None
        self.assertIsNone(compute_inverse_gini([50.0, 50.0, 50.0, 50.0], min_athletes=5))
        # Eşit dağılım -> Gini=0.0, Depth=1.0
        g_eq, d_eq = compute_inverse_gini([60.0, 60.0, 60.0, 60.0, 60.0], min_athletes=5)  # type: ignore[misc]
        self.assertEqual(g_eq, 0.0)
        self.assertEqual(d_eq, 1.0)
        # Tek sporcu yığılması -> yüksek Gini, düşük Depth
        g_sk, d_sk = compute_inverse_gini([1.0, 1.0, 1.0, 1.0, 500.0], min_athletes=5)  # type: ignore[misc]
        self.assertGreater(g_sk, 0.90)
        self.assertLess(d_sk, 0.10)

    def test_mad_outlier_filter(self) -> None:
        kept, excluded = filter_mad_outliers([35.0, 35.2, 35.1, 35.3, 120.0], multiplier=4.0)
        self.assertEqual(excluded, [4])
        self.assertEqual(kept, [0, 1, 2, 3])

    def test_normalized_shannon_entropy(self) -> None:
        # 4 branşa tam eşit dağılım (K_meet=4) -> 1.0
        self.assertAlmostEqual(
            compute_normalized_shannon_entropy([5, 5, 5, 5], alphabet_size=4), 1.0, places=9
        )
        # Tek branş -> 0.0
        self.assertAlmostEqual(
            compute_normalized_shannon_entropy([20], alphabet_size=4), 0.0, places=9
        )

    def test_rank_available_false_under_5_clubs(self) -> None:
        small_group = {1: (0.9, 1.0, 10), 2: (0.8, 1.0, 10), 3: (0.7, 1.0, 10), 4: (0.6, 1.0, 10)}
        res = compute_scope_rankings(small_group, min_group_size=5)
        for cid in small_group:
            self.assertFalse(res[cid]["rank_available"])
            self.assertIsNone(res[cid]["rank"])
            self.assertIsNone(res[cid]["percentile"])
            self.assertIn("5", res[cid]["reason"])

    def test_footnote_two_line_exact_format(self) -> None:
        fn = build_methodology_footnote(
            "Gelişim Ligi",
            eligible_for_ranking=True,
            n_starts=24,
            percentile=91.7,
            computed_date="2026-12-08",
        )
        self.assertEqual(
            fn["line1"],
            "TYF resmi sonuçları üzerinden Gelişim Ligi kategorisinde, "
            "yaş/branş normalize TR-Rudolph ve min. 8 start filtresiyle hesaplanmıştır.",
        )
        self.assertEqual(fn["line2"], "n=24, yüzdelik=%91.7, hesap tarihi=2026-12-08.")
        self.assertEqual(fn["league_basis"], LEAGUE_BASIS_TEXT)

    def test_detect_meet_age_scope_cases(self) -> None:
        # Kapalı 11-12 yaş bandı (hatalı tekil 8 ve 25 yaş kayıtlarını dışlar)
        sc_band = detect_meet_age_scope(
            "11-12 Yaş Sem Baraj Geçme",
            [11] * 60 + [12] * 40 + [8, 25],
        )
        self.assertEqual(sc_band["min_age"], 11)
        self.assertEqual(sc_band["max_age"], 12)
        self.assertTrue(sc_band["is_age_restricted"])
        self.assertFalse(sc_band["is_single_age"])
        self.assertEqual(sc_band["label"], "11–12 Yaş")

        # Tek yaş (11 Yaş) — birkaç yazım hatası olsa bile tek yaş olarak tanınır
        sc_single = detect_meet_age_scope(
            "11 Yaş Ankara İl Baraj Geçme",
            [11] * 98 + [9, 13],
        )
        self.assertEqual(sc_single["min_age"], 11)
        self.assertEqual(sc_single["max_age"], 11)
        self.assertTrue(sc_single["is_single_age"])
        self.assertEqual(sc_single["label"], "11 Yaş")

        # Üstü açık (15+ Yaş)
        sc_open = detect_meet_age_scope(
            "15+ Yaş Sem Baraj Geçme",
            [15] * 40 + [16] * 30 + [17] * 15 + [18] * 5 + [21] * 3,
        )
        self.assertEqual(sc_open["min_age"], 15)
        self.assertIsNone(sc_open["max_age"])
        self.assertTrue(sc_open["is_age_restricted"])
        self.assertEqual(sc_open["label"], "15+ Yaş")

    def test_dynamic_league_specs_3_tier_2_tier_and_single(self) -> None:
        # 18 kulüp -> 3 dengeli lig (her biri >= 5 kulüp)
        counts_18 = [2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 18, 20, 25, 30, 40, 55]
        specs_3, basis_3 = compute_dynamic_league_specs(counts_18, min_group_size=5)
        self.assertEqual([s.code for s in specs_3], ["gelisim", "yukselen", "elit"])
        self.assertIn("dinamik 3 lig", basis_3)
        bucket_sizes = {s.code: 0 for s in specs_3}
        for c in counts_18:
            bucket_sizes[classify_club_in_specs(c, specs_3).code] += 1
        for sz in bucket_sizes.values():
            self.assertGreaterEqual(sz, 5)

        # 12 kulüp -> 2 dengeli lig (Gelişim / Elit)
        counts_12 = [3, 4, 5, 6, 7, 8, 10, 12, 15, 18, 22, 30]
        specs_2, basis_2 = compute_dynamic_league_specs(counts_12, min_group_size=5)
        self.assertEqual([s.code for s in specs_2], ["gelisim", "elit"])
        self.assertIn("dinamik 2 lig", basis_2)
        b2 = {s.code: 0 for s in specs_2}
        for c in counts_12:
            b2[classify_club_in_specs(c, specs_2).code] += 1
        self.assertEqual(b2["gelisim"], 6)
        self.assertEqual(b2["elit"], 6)

        # 7 kulüp -> tek grup (Müsabaka Geneli)
        specs_1, basis_1 = compute_dynamic_league_specs([3, 5, 6, 8, 10, 12, 15], min_group_size=5)
        self.assertEqual([s.code for s in specs_1], ["genel"])
        self.assertIn("tek grupta", basis_1)


class ClubAchievementEngineEndToEndTests(TestCase):
    def test_full_rules_on_synthetic_database(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "tyf_synth.db"
            _create_synthetic_db(db_path)

            engine = ClubAchievementEngine(
                db_path=str(db_path),
                computed_date="2026-12-08",
                league_mode="fixed_180d",
            )
            report = engine.analyze_meet(100)
            clubs = {c["club_id"]: c for c in report["clubs"]}

            # 1) Ferdi dışlanmalı; league_basis JSON'da mevcut olmalı
            self.assertNotIn(9, clubs)
            self.assertEqual(report["meet"]["league_basis"], LEAGUE_BASIS_TEXT)

            # 2) Min. 8 geçerli start eşiği: Kulüp 8 (7 geçerli + 2 DNS + 1 DSQ) -> Takım Özeti
            c8 = clubs[8]
            self.assertFalse(c8["eligible_for_ranking"])
            self.assertEqual(c8["valid_starts"], 7)
            self.assertEqual(c8["dsq_count"], 1)
            self.assertEqual(c8["dns_count"], 2)
            self.assertEqual(c8["primary_card"]["card_type"], "club_summary")
            self.assertIsNone(c8["primary_card"]["rankings"])
            self.assertIsNone(c8["primary_card"]["transparency"])

            # 3) Debutant start PB paydasına GİRMEZ, debutant sayacına yazılır (Kulüp 1: 12 PB + 2 debutant)
            c1_a = clubs[1]["metrics"]["category_a"]
            self.assertEqual(c1_a["pb_comparable_starts"], 12)
            self.assertEqual(c1_a["debutant_starts"], 2)
            self.assertEqual(c1_a["pb_improved_starts"], 12)
            self.assertAlmostEqual(c1_a["raw_value"], 1.0, places=9)
            self.assertLess(c1_a["ci_lower_bound"], 1.0)  # Wilson alt sınırı

            # 4) Kategori B: bazalı olmayan sporcular dışlanır; Kulüp 3 (sadece 2 bazalı sporcu < 5) eligible=False
            c3_b = clubs[3]["metrics"]["category_b"]
            self.assertFalse(c3_b["eligible"])
            self.assertEqual(c3_b["n"], 2)
            self.assertEqual(c3_b["excluded_no_baseline_athletes"], 4)
            # Kulüp 1 (6 bazalı sporcu >= 5): EB shrinkage uygulanmış olmalı
            c1_b = clubs[1]["metrics"]["category_b"]
            self.assertTrue(c1_b["eligible"])
            self.assertEqual(c1_b["n"], 6)
            self.assertIsNotNone(c1_b["ci_lower_bound"])

            # 5) Kategori C: ±4 MAD aykırı dışlama (Kulüp 1'deki 120.0s kaydı dışlanmalı)
            c1_c = clubs[1]["metrics"]["category_c"]
            self.assertGreaterEqual(c1_c["mad_outlier_excluded_count"], 1)
            self.assertEqual(c1_c["sigma_source"], "athlete")
            # Kulüp 5'te geçmiş 4 yarış özdeş (athlete_sigma=0) -> age_event_group fallback!
            c5_c = clubs[5]["metrics"]["category_c"]
            self.assertIn(c5_c["sigma_source"], ("age_event_group", "global_event_fallback"))

            # 6) Kategori D: Eşit dağılım (Kulüp 2) > Tek yıldız + 2 DSQ (Kulüp 3)
            c2_d = clubs[2]["metrics"]["category_d"]
            c3_d = clubs[3]["metrics"]["category_d"]
            self.assertEqual(c2_d["depth_inverse_gini"], 1.0)
            self.assertEqual(c2_d["dsq_count"], 0)
            self.assertEqual(c3_d["dsq_count"], 2)
            self.assertGreater(c2_d["ranking_score"], c3_d["ranking_score"])

            # 7) rank_available=False kontrolleri:
            # Kulüp 6 (Ankara'daki tek kulüp) -> il_bazli rank_available=False, lig_bazli True (6 Gelişim kulübü)
            c6_a_rk = clubs[6]["metrics"]["category_a"]["rankings"]
            self.assertTrue(c6_a_rk["lig_bazli"]["rank_available"])
            self.assertFalse(c6_a_rk["il_bazli"]["rank_available"])
            self.assertIsNotNone(c6_a_rk["il_bazli"]["reason"])
            # Kulüp 7 (Yükselen'deki tek kulüp) -> lig_bazli rank_available=False, turkiye_genel True
            c7_a_rk = clubs[7]["metrics"]["category_a"]["rankings"]
            self.assertFalse(c7_a_rk["lig_bazli"]["rank_available"])
            self.assertTrue(c7_a_rk["turkiye_genel"]["rank_available"])

            # 8) Ek kategoriler (E, F, G, H, I) ve kart sayısı sınırı (1 <= kart <= 2)
            self.assertTrue(clubs[1]["metrics"]["category_e"]["available"])
            self.assertGreater(
                clubs[4]["metrics"]["category_g"]["raw_value"],
                clubs[2]["metrics"]["category_g"]["raw_value"],
            )
            self.assertTrue(clubs[1]["metrics"]["category_f"]["eligible"])
            self.assertTrue(clubs[1]["metrics"]["category_i"]["available"])

            for cid in (1, 2, 3, 4, 5, 6, 7):
                cards = clubs[cid]["achievement_cards"]
                self.assertGreaterEqual(len(cards), 1)
                self.assertLessEqual(len(cards), 2)
                for card in cards:
                    self.assertNotEqual(card["category"], "medals")
                    self.assertIn("transparency", card)
                    self.assertEqual(card["league_basis"], LEAGUE_BASIS_TEXT)

    def test_renderer_post_story_and_strict_missing_font_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Eksik font dizini -> açık FontConfigurationError fırlatmalı
            with self.assertRaises(FontConfigurationError):
                ClubCardRenderer(font_dir=Path(tmp) / "nonexistent_fonts_dir")

            db_path = Path(tmp) / "tyf_synth.db"
            _create_synthetic_db(db_path)
            report = ClubAchievementEngine(db_path=str(db_path), computed_date="2026-12-08").analyze_meet(100)
            clubs = {c["club_id"]: c for c in report["clubs"]}

            renderer = ClubCardRenderer()
            logo_img = Image.new("RGBA", (180, 180), (6, 182, 212, 255))

            for cid in (1, 6, 8):  # 1: achievement, 6: il_bazli rank_available=False, 8: summary
                card = clubs[cid]["primary_card"]
                for fmt in ("post", "story"):
                    png = renderer.render_png_bytes(
                        card,
                        card_format=fmt,  # type: ignore[arg-type]
                        logo_image=logo_img if cid == 1 else None,
                    )
                    self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
                    with Image.open(io.BytesIO(png)) as im:
                        self.assertEqual(im.size, CARD_DIMENSIONS[fmt])

    def test_age_restricted_meet_fair_participation_and_retention(self) -> None:
        """
        Yaş sınırı olan müsabakada (11–12 Yaş):
        - 35 aktif sporculu kulübün (25'i 16+ yaş, 10'u 11–12 yaş) 9 sporcusu katılırsa:
          * Ligi hâlâ Yükselen Kulüpler Ligi (35 toplam aktif sporcu) kalır.
          * Kategori F paydası 35 değil 10 (yaşa uygun aktif sporcu) olur -> %90.0!
          * Kategori I, 1 hafta önceki ilgisiz 16+ Yaş müsabakasını atlayıp 1 ay önceki
            11–12 Yaş müsabakasındaki sporcularla devamlılığı ölçer!
        - Tek yaş (11 Yaş) müsabakasında herkes aynı yaşta olduğu için `lower_age_cutoff` None olur.
        """
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "tyf_age_restricted.db"
            conn = sqlite3.connect(str(db_path))
            cur = conn.cursor()
            cur.executescript(
                """
                CREATE TABLE events (
                    id INTEGER PRIMARY KEY,
                    musabaka_adi TEXT, sehir TEXT, yaris_tarihi_ham TEXT,
                    yaris_tarihi_baslangic TEXT, yaris_tarihi_bitis TEXT,
                    kaynak_turu TEXT, havuz TEXT
                );
                CREATE TABLE kulupler (
                    id INTEGER PRIMARY KEY, kulup_adi TEXT, il TEXT, okul_mu INTEGER DEFAULT 0
                );
                CREATE TABLE sporcular (
                    id INTEGER PRIMARY KEY, sporcu_adi TEXT, dogum_yili INTEGER, cinsiyet TEXT
                );
                CREATE TABLE yaris_sonuclari (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id INTEGER, sporcu_id INTEGER, kulup_id INTEGER,
                    cinsiyet TEXT, mesafe INTEGER, stil TEXT, yas_grubu TEXT,
                    hesaplanan_yas INTEGER, sira TEXT, seri TEXT,
                    derece TEXT, derece_saniye REAL, puan INTEGER,
                    baraj TEXT, zaman_kontrolu TEXT, dosya_adi TEXT
                );
                """
            )
            cur.executemany(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (1, "11-12 Yaş İl Seçme (Önceki)", "Ankara", "", "2026-06-01", "2026-06-02", "PDF", "LC"),
                    (2, "15+ Yaş İl Seçme (İlgisiz)", "Ankara", "", "2026-07-05", "2026-07-06", "PDF", "LC"),
                    (3, "11-12 Yaş Sem Baraj Geçme", "Ankara", "", "2026-07-17", "2026-07-18", "PDF", "LC"),
                    (4, "11 Yaş Ankara İl Müsabakası", "Ankara", "", "2026-07-20", "2026-07-20", "PDF", "LC"),
                ],
            )
            cur.execute("INSERT INTO kulupler VALUES (10, 'Büyük Karma SK', 'Ankara', 0)")

            # 10 sporcu 11–12 yaş (doğum yılı 2014 ve 2015), 25 sporcu 16 yaş (doğum yılı 2010)
            for i in range(1, 6):
                cur.execute("INSERT INTO sporcular VALUES (?, ?, 2015, 'M')", (i, f"U11_{i}"))
            for i in range(6, 11):
                cur.execute("INSERT INTO sporcular VALUES (?, ?, 2014, 'M')", (i, f"U12_{i}"))
            for i in range(11, 36):
                cur.execute("INSERT INTO sporcular VALUES (?, ?, 2010, 'M')", (i, f"U16_{i}"))

            def _ins(ev_id: int, aid: int, age: int, dist: int = 50, sec: float = 34.0) -> None:
                cur.execute(
                    """
                    INSERT INTO yaris_sonuclari
                    (event_id, sporcu_id, kulup_id, cinsiyet, mesafe, stil, yas_grubu,
                     hesaplanan_yas, sira, seri, derece, derece_saniye, puan, baraj, zaman_kontrolu, dosya_adi)
                    VALUES (?, ?, 10, 'M', ?, 'Serbest', ?, ?, '1', '1', '34.00', ?, 400, NULL, NULL, 'r.pdf')
                    """,
                    (ev_id, aid, dist, f"{age} Yaş", age, sec),
                )

            # Event 1 (11–12 Yaş önceki): 10 sporcunun 8'i (1..8) yüzdü
            for aid in range(1, 9):
                _ins(1, aid, 11 if aid <= 5 else 12)
            # Event 2 (15+ Yaş ilgisiz, daha yeni tarihli!): 25 adet 16 yaş sporcu (11..35) yüzdü
            for aid in range(11, 36):
                _ins(2, aid, 16)
            # Ayrıca 10. sporcu (12 yaş) Event 1'de yoktu ama 180g içinde Event 2'de değil, Event 1'de 9 ve 10 da aktif olsun:
            _ins(1, 9, 12)
            _ins(1, 10, 12)
            # Event 3 (11–12 Yaş hedef müsabaka): 1..9 (9 sporcu, her biri 2 start = 18 geçerli start)
            for aid in range(1, 10):
                age = 11 if aid <= 5 else 12
                _ins(3, aid, age, 50, 33.5)
                _ins(3, aid, age, 100, 72.0)

            # Event 4 (Tek yaş: 11 Yaş): sadece 1..5 (5 sporcu, 2'şer start = 10 start)
            for aid in range(1, 6):
                _ins(4, aid, 11, 50, 33.2)
                _ins(4, aid, 11, 100, 71.5)

            conn.commit()
            conn.close()

            engine = ClubAchievementEngine(db_path=str(db_path), computed_date="2026-12-08")

            # 1) 11–12 Yaş müsabakası kontrolü
            rep3 = engine.analyze_meet(3)
            self.assertEqual(rep3["meet"]["age_scope"]["label"], "11–12 Yaş")
            self.assertTrue(rep3["meet"]["age_scope"]["is_age_restricted"])
            c10 = rep3["clubs"][0]
            # Tek kulüplü yarışta dinamik mod -> tek grup ('genel'), ama Katılım Oranı (F) paydası 10!
            self.assertEqual(c10["active_athletes_180d"], 35)
            self.assertEqual(c10["eligible_active_athletes_180d"], 10)
            self.assertEqual(c10["league"]["code"], "genel")
            cf = c10["metrics"]["category_f"]
            self.assertEqual(cf["n"], 10)
            self.assertAlmostEqual(cf["raw_value"], 0.9, places=9)
            # Kategori I: daha yeni olan Event 2 (15+ Yaş) yerine Event 1 (11–12 Yaş) seçilmeli!
            ci = c10["metrics"]["category_i"]
            self.assertTrue(ci["available"])
            self.assertEqual(ci["previous_meet_id"], 1)
            self.assertEqual(ci["previous_meet_athletes"], 10)
            self.assertEqual(ci["retained_athletes"], 9)
            self.assertAlmostEqual(ci["raw_value"], 0.9, places=9)
            # Alt yaş sınırı 11–12 yaş bandında 11 olmalı (< 12)
            self.assertEqual(c10["metrics"]["category_h"]["lower_age_cutoff"], 11)

            # 2) Tek yaş (11 Yaş) müsabakası kontrolü: lower_age_cutoff None olmalı
            rep4 = engine.analyze_meet(4)
            self.assertTrue(rep4["meet"]["age_scope"]["is_single_age"])
            self.assertEqual(rep4["meet"]["age_scope"]["label"], "11 Yaş")
            self.assertIsNone(rep4["clubs"][0]["metrics"]["category_h"]["lower_age_cutoff"])


class ClubCardsDjangoIntegrationTests(TestCase):
    """Gerçek SQLite veritabanı üzerinde API ve management command (--format, --dry-run) testi."""

    def test_api_and_management_command_dry_run(self) -> None:
        from django.core.management import call_command
        from django.test import Client

        client = Client()
        resp = client.get("/api/v1/meets/5/club-cards/?league=gelisim")
        self.assertEqual(resp.status_code, 200)
        payload = json.loads(resp.content.decode("utf-8"))
        self.assertEqual(payload["meet"]["id"], 5)
        self.assertEqual(payload["meet"]["league_basis"], LEAGUE_BASIS_TEXT)
        self.assertGreater(len(payload["clubs"]), 0)

        sample_cid = payload["clubs"][0]["club_id"]
        for fmt in ("post", "story"):
            img_resp = client.get(f"/api/v1/meets/5/club-cards/{sample_cid}/image/?format={fmt}")
            self.assertEqual(img_resp.status_code, 200)
            self.assertEqual(img_resp["Content-Type"], "image/png")
            with Image.open(io.BytesIO(img_resp.content)) as im:
                self.assertEqual(im.size, CARD_DIMENSIONS[fmt])

        # --dry-run: analiz çalışmalı ama diske HİÇBİR dosya yazmamalı
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "dry_out"
            stdout_buf = io.StringIO()
            call_command(
                "generate_meet_cards",
                meet_id=5,
                format="both",
                dry_run=True,
                output_dir=str(out_dir),
                stdout=stdout_buf,
            )
            self.assertIn("[DRY-RUN]", stdout_buf.getvalue())
            self.assertFalse(out_dir.exists())
