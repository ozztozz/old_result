# -*- coding: utf-8 -*-
from unittest.mock import patch
from django.db import connection
from django.test import TransactionTestCase
from sonuclar.models import Event, CanliYaris, CanliYarisDosya, Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu
from sonuclar.local_live_engine import LocalLiveEngine


class StartResultMatchingTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        existing_tables = set(connection.introspection.table_names())
        unmanaged_models = [Kulup, Sporcu, Event, SporcuKulupTarihce, CanliYaris, CanliYarisDosya, YarisSonucu]
        with connection.cursor() as cur:
            cur.execute("PRAGMA foreign_keys = OFF;")
        try:
            with connection.schema_editor() as schema_editor:
                for model in unmanaged_models:
                    if model._meta.db_table not in existing_tables:
                        model._meta.managed = True
                        schema_editor.create_model(model)
                        model._meta.managed = False
        finally:
            with connection.cursor() as cur:
                cur.execute("PRAGMA foreign_keys = ON;")

    def tearDown(self):
        from sonuclar.athlete_matcher import _MASKED_POOL_CACHE
        from sonuclar.live_helpers import _CLUB_LOOKUP_CACHE
        _MASKED_POOL_CACHE.clear()
        _CLUB_LOOKUP_CACHE["ts"] = 0.0
        _CLUB_LOOKUP_CACHE["count"] = -1
        YarisSonucu.objects.all().delete()
        CanliYarisDosya.objects.all().delete()
        CanliYaris.objects.all().delete()
        Event.objects.all().delete()
        Sporcu.objects.all().delete()
        Kulup.objects.all().delete()

    def setUp(self):
        self.club_ank = Kulup.objects.create(kulup_adi="Ankara Üniversitesi S.K.")
        self.club_nova = Kulup.objects.create(kulup_adi="Nova Akademi Spor Kulübü")

        self.sp_elif = Sporcu.objects.create(
            sporcu_adi="Elif Öykü BOSTAN",
            dogum_yili=2018,
            cinsiyet="Kadın",
            birincil_kulup=self.club_ank,
        )
        self.sp_zeynep = Sporcu.objects.create(
            sporcu_adi="Zeynep KAYA",
            dogum_yili=2018,
            cinsiyet="Kadın",
            birincil_kulup=self.club_nova,
        )
        self.sp_zehra = Sporcu.objects.create(
            sporcu_adi="Zehra KAYA",
            dogum_yili=2018,
            cinsiyet="Kadın",
            birincil_kulup=self.club_nova,
        )
        self.sp_mert = Sporcu.objects.create(
            sporcu_adi="Mert YILMAZ",
            dogum_yili=2018,
            cinsiyet="Kadın",
            birincil_kulup=self.club_nova,
        )

        self.event = Event.objects.create(
            musabaka_adi="ANKARA 8 YAŞ TEST MÜSABAKASI",
            sehir="Ankara",
            yaris_tarihi_baslangic="2026-11-21",
            yaris_tarihi_bitis="2026-11-21",
            kaynak_turu="CANLI_TAKIP",
        )
        self.yaris = CanliYaris.objects.create(
            event=self.event,
            canli_url="https://canli.tyf.gov.tr/live/2026/9999999/",
            musabaka_adi=self.event.musabaka_adi,
            durum="ISLENIYOR",
        )
        self.engine = LocalLiveEngine()

    def _run_prefetched(self, filename, doc_type, yaris_no, swimmers):
        item = {
            "filename": filename,
            "url": f"https://canli.tyf.gov.tr/live/2026/9999999/{filename}?v=1",
            "doc_type": doc_type,
            "yaris_no": str(yaris_no),
        }
        key = "sporcular" if doc_type == "start_listesi" else "sonuclar"
        prefetched = {
            "parsed": {
                "cinsiyet": "Kadınlar",
                "mesafe": 50,
                "stil": "Sırtüstü",
                "yas_grubu": "8 Yaş",
                "yaris_no": str(yaris_no),
                key: swimmers,
            },
            "file_size": 12345,
            "etag": "etag-1",
            "last_modified": "Sat, 21 Nov 2026 10:00:00 GMT",
        }
        return self.engine._process_single_pdf(self.yaris, self.event, item, doc_type, prefetched=prefetched)

    def test_result_links_directly_to_startlist_without_db_rematch(self):
        # 1. StartList:
        #    - Kulvar 7: Elif Öykü BOSTAN (DB'de çözülecek)
        #    - Kulvar 2: A** *e*i* (DB'de yok -> Maskeli sporcu olarak kalacak)
        #    - Kulvar 5: Z*** K** (çok kapalı -> Maskeli sporcu kalacak)
        #    - Kulvar 6: D**u A*d*n (DSQ senaryosu için kulüplü StartList kaydı)
        start_swimmers = [
            {"seri": "1", "kulvar": 7, "sporcu": "Elif Ö**ü B*s*a*", "dogum_yili": 2018, "kulup": "Ankara Üniversitesi S.K.", "giris_derecesi": "46.00"},
            {"seri": "1", "kulvar": 2, "sporcu": "A** *e*i*", "dogum_yili": 2018, "kulup": "Ankara Üniversitesi S.K.", "giris_derecesi": "49.00"},
            {"seri": "1", "kulvar": 5, "sporcu": "**** K**", "dogum_yili": 2018, "kulup": "Nova Akademi Spor Kulübü", "giris_derecesi": "50.00"},
            {"seri": "1", "kulvar": 6, "sporcu": "D**u A*d*n", "dogum_yili": 2018, "kulup": "Nova Akademi Spor Kulübü", "giris_derecesi": "51.00"},
        ]
        self._run_prefetched("StartList_1316.pdf", "start_listesi", "3", start_swimmers)
        self.assertEqual(YarisSonucu.objects.filter(event=self.event).count(), 4)

        # 2. ResultList (1. Yayın):
        #    - Kulvar 7 ve 2 yeni rastgele maskeyle geliyor -> DB match_athlete ÇAĞRILMAMALI!
        #    - Kulvar 5 açık isimle ('Zeynep KAYA') geliyor -> DB match_athlete çağrılıp yükseltilmeli!
        #    - Kulvar 4 (Seri 2): StartList'te olmayan yedek sporcu ('Mert YILMAZ') -> DB match_athlete çağrılmalı!
        #    - Kulvar/Seri yok (DSQ): 'D**u A*d*n' kulüp bilgisi olmadan geliyor -> StartList'ten kulübü miras almalı!
        result_swimmers_1 = [
            {"seri": "1", "kulvar": 7, "sporcu": "E**f **k* *o*t*n", "dogum_yili": 2018, "kulup": "Ankara Üniversitesi S.K.", "derece": "45.77", "sira": "1"},
            {"seri": "1", "kulvar": 2, "sporcu": "A*i **m*r", "dogum_yili": 2018, "kulup": "Ankara Üniversitesi S.K.", "derece": "48.10", "sira": "2"},
            {"seri": "1", "kulvar": 5, "sporcu": "Zeynep KAYA", "dogum_yili": 2018, "kulup": "Nova Akademi Spor Kulübü", "derece": "49.50", "sira": "3"},
            {"seri": "2", "kulvar": 4, "sporcu": "Mert YILMAZ", "dogum_yili": 2018, "kulup": "Nova Akademi Spor Kulübü", "derece": "50.12", "sira": "4"},
            {"seri": None, "kulvar": None, "sporcu": "D**u A*d*n", "dogum_yili": 2018, "kulup": "", "durum": "DSQ", "notlar": "SW 6.4", "sira": "DSQ"},
        ]

        with patch("sonuclar.local_live_engine.match_athlete", wraps=self.engine._cached_match_athlete) as _:
            pass

        with patch.object(self.engine, "_cached_match_athlete", wraps=self.engine._cached_match_athlete) as spy_match:
            self._run_prefetched("ResultList_1316.pdf", "sonuc_listesi", "3", result_swimmers_1)
            called_names = [call.args[0] for call in spy_match.call_args_list]
            # Kulvar 7 (Elif), Kulvar 2 (A** *e*i*) ve DSQ (D**u A*d*n) için DB match_athlete ÇAĞRILMAMALI!
            self.assertNotIn("E**f **k* *o*t*n", called_names)
            self.assertNotIn("A*i **m*r", called_names)
            self.assertNotIn("D**u A*d*n", called_names)
            # Yalnızca açık isim veren Zeynep KAYA ve yedek Mert YILMAZ için çağrılmalı
            self.assertIn("Zeynep KAYA", called_names)
            self.assertIn("Mert YILMAZ", called_names)

        # Toplam 5 satır olmalı (4 StartList + 1 yeni yedek Mert YILMAZ), 0 mükerrer!
        self.assertEqual(YarisSonucu.objects.filter(event=self.event).count(), 5)

        r7 = YarisSonucu.objects.get(event=self.event, seri="1", kulvar=7)
        self.assertEqual(r7.sporcu_id, self.sp_elif.id)
        self.assertEqual(r7.derece, "45.77")
        self.assertEqual(r7.kaynak_turu, "CANLI_SONUC")

        r5 = YarisSonucu.objects.get(event=self.event, seri="1", kulvar=5)
        self.assertEqual(r5.sporcu_id, self.sp_zeynep.id)
        self.assertEqual(r5.derece, "49.50")

        r2 = YarisSonucu.objects.get(event=self.event, seri="1", kulvar=2)
        self.assertTrue(r2.sporcu.sporcu_adi.startswith("Maskeli sporcu"))
        self.assertEqual(r2.derece, "48.10")

        r_dsq = YarisSonucu.objects.get(event=self.event, derece="DSQ")
        self.assertEqual(r_dsq.kulup_id, self.club_nova.id)

        # 3. ResultList (2. Güncelleme — tamamen farklı rastgele maskelerle tekrar yayın):
        #    Hiçbir DB match_athlete çağrısı olmamalı ve satır sayısı yine 5 kalmalı!
        result_swimmers_2 = [
            {"seri": "1", "kulvar": 7, "sporcu": "*l*f O*k* B***n", "dogum_yili": 2018, "kulup": "Ankara Üniversitesi S.K.", "derece": "45.77", "sira": "1"},
            {"seri": "1", "kulvar": 2, "sporcu": "*li D***r", "dogum_yili": 2018, "kulup": "Ankara Üniversitesi S.K.", "derece": "48.10", "sira": "2"},
            {"seri": "1", "kulvar": 5, "sporcu": "Z*yn*p K*Y*", "dogum_yili": 2018, "kulup": "Nova Akademi Spor Kulübü", "derece": "49.50", "sira": "3"},
            {"seri": "2", "kulvar": 4, "sporcu": "M*rt Y*LM*Z", "dogum_yili": 2018, "kulup": "Nova Akademi Spor Kulübü", "derece": "50.12", "sira": "4"},
            {"seri": None, "kulvar": None, "sporcu": "D**u A*d*n", "dogum_yili": 2018, "kulup": "", "durum": "DSQ", "notlar": "SW 6.4", "sira": "DSQ"},
        ]
        with patch.object(self.engine, "_cached_match_athlete", wraps=self.engine._cached_match_athlete) as spy_match_2:
            self._run_prefetched("ResultList_1316.pdf", "sonuc_listesi", "3", result_swimmers_2)
            self.assertEqual(spy_match_2.call_count, 0)

        self.assertEqual(YarisSonucu.objects.filter(event=self.event).count(), 5)
        self.assertEqual(YarisSonucu.objects.get(event=self.event, seri="1", kulvar=7).sporcu_id, self.sp_elif.id)
        self.assertEqual(YarisSonucu.objects.get(event=self.event, seri="1", kulvar=5).sporcu_id, self.sp_zeynep.id)

    def test_html_304_and_md5_skip_and_views_live(self):
        from types import SimpleNamespace
        from django.test import RequestFactory
        from mobile_api.views_live import get_live_meets

        html_v1 = b"<html><title>TEST</title><body><a href='StartList_1.pdf?v=1'>S</a></body></html>"
        html_v2 = b"<html><title>TEST</title><body><a href='StartList_1.pdf?v=1'>S</a><a href='ResultList_1.pdf?v=2'>R</a></body></html>"

        responses = [
            SimpleNamespace(status_code=200, content=html_v1, headers={"ETag": '"e1"', "Last-Modified": "Sat, 21 Nov 2026 10:00:00 GMT"}),
            SimpleNamespace(status_code=304, content=b"", headers={}),
            SimpleNamespace(status_code=200, content=html_v1, headers={"ETag": '"e1"'}),
            SimpleNamespace(status_code=200, content=html_v2, headers={"ETag": '"e2"'}),
        ]
        sent_headers = []

        def fake_get(url, headers=None, timeout=None):
            sent_headers.append(headers or {})
            return responses.pop(0)

        with patch.object(self.engine.session, "get", side_effect=fake_get):
            m1, items1 = self.engine.fetch_meet_pdf_catalog(self.yaris.canli_url, cache_id=self.yaris.id)
            self.assertFalse(m1.get("__unchanged__", False))
            self.assertEqual(len(items1), 1)

            # 2. istek: 304 Not Modified -> atlanmalı ve If-None-Match gönderilmeli
            m2, items2 = self.engine.fetch_meet_pdf_catalog(self.yaris.canli_url, cache_id=self.yaris.id)
            self.assertTrue(m2.get("__unchanged__", False))
            self.assertEqual(items2, [])
            self.assertEqual(sent_headers[1].get("If-None-Match"), '"e1"')

            # 3. istek: Sunucu 200 dönse bile aynı MD5 -> yine atlanmalı
            m3, items3 = self.engine.fetch_meet_pdf_catalog(self.yaris.canli_url, cache_id=self.yaris.id)
            self.assertTrue(m3.get("__unchanged__", False))

            # 4. istek: HTML değişti -> yeniden ayrıştırılmalı
            m4, items4 = self.engine.fetch_meet_pdf_catalog(self.yaris.canli_url, cache_id=self.yaris.id)
            self.assertFalse(m4.get("__unchanged__", False))
            self.assertEqual(len(items4), 2)

        # Mobile API ön-filtresi testi: start listesi olmayan yarış gelmemeli, olan gelmeli
        self.yaris.toplam_start_listesi = 1
        self.yaris.save(update_fields=["toplam_start_listesi"])
        rf = RequestFactory()
        req = rf.get("/api/v1/live/")
        resp = get_live_meets(req)
        self.assertEqual(resp.status_code, 200)
        import json
        payload = json.loads(resp.content.decode("utf-8"))
        self.assertEqual(len(payload["data"]), 1)
        self.assertEqual(payload["data"][0]["id"], self.yaris.id)

    def test_same_club_relay_teams_preserved_and_mixed_relay_header(self):
        from sonuclar.local_resultlist_parser import LocalResultListParser
        from sonuclar.local_startlist_parser import LocalStartListParser

        # 1. Aynı kulüpten 2 bayrak takımı (Sıra 1 ve Sıra 2) birbirini ezmemeli
        relay_item = {
            "filename": "ResultList_1081.pdf",
            "url": "https://canli.tyf.gov.tr/live/2026/9999999/ResultList_1081.pdf?v=1",
            "doc_type": "sonuc_listesi",
            "yaris_no": "10",
        }
        relay_prefetched = {
            "parsed": {
                "cinsiyet": "Erkek",
                "mesafe": 200,
                "stil": "Karışık Bayrak",
                "yas_grubu": "7-24",
                "yaris": "Erkek 200m Karışık Bayrak",
                "yaris_no": "10",
                "sonuclar": [
                    {
                        "sira": 1,
                        "kulvar": 3,
                        "seri": 1,
                        "dogum_yili": None,
                        "sporcu": "Ankara Üniversitesi S.K.",
                        "kulup": "Ankara Üniversitesi S.K.",
                        "derece": "3:37.76",
                        "puan": None,
                        "durum": "OK",
                        "notlar": "Yüzücü A, B, C, D",
                    },
                    {
                        "sira": 2,
                        "kulvar": 4,
                        "seri": 1,
                        "dogum_yili": None,
                        "sporcu": "Ankara Üniversitesi S.K.",
                        "kulup": "Ankara Üniversitesi S.K.",
                        "derece": "4:57.27",
                        "puan": None,
                        "durum": "OK",
                        "notlar": "Yüzücü E, F, G, H",
                    },
                    {
                        "sira": None,
                        "kulvar": None,
                        "seri": None,
                        "dogum_yili": None,
                        "sporcu": "Nova Akademi Spor Kulübü",
                        "kulup": "Nova Akademi Spor Kulübü",
                        "derece": None,
                        "puan": None,
                        "durum": "DSQ",
                        "notlar": "SW 9.4",
                    },
                ],
            },
            "file_size": 1000,
            "etag": "r1",
            "last_modified": "",
        }
        self.engine._process_single_pdf(self.yaris, self.event, relay_item, "sonuc_listesi", prefetched=relay_prefetched)

        rows = list(YarisSonucu.objects.filter(event=self.event, yaris_no="10").order_by("sira", "kulvar"))
        self.assertEqual(len(rows), 3)
        ranks = [str(r.sira) for r in rows if r.sira is not None]
        self.assertEqual(sorted(ranks), ["1", "2"])
        self.assertEqual([r.derece for r in rows if str(r.sira) in ("1", "2")], ["3:37.76", "4:57.27"])

        # 2. "Karışık 4x100m Karışık Bayrak" başlığı her iki parser tarafından da tanınmalı
        rl_header = LocalResultListParser()._extract_header([
            ["TEST MÜSABAKASI", "Sonuçlar | 21.11.2026", "Karışık 4x100m Karışık Bayrak"]
        ])
        self.assertEqual(rl_header["cinsiyet"], "Karma")
        self.assertEqual(rl_header["mesafe"], 400)
        self.assertEqual(rl_header["stil"], "Karışık Bayrak")

        sl_header = LocalStartListParser()._extract_header_info(
            [["TEST MÜSABAKASI", "Start Listesi | 21.11.2026", "Karışık 4x100m Karışık Bayrak"]]
        )
        self.assertEqual(sl_header["cinsiyet"], "Karma")
        self.assertEqual(sl_header["mesafe"], 400)
        self.assertEqual(sl_header["stil"], "Karışık Bayrak")

    def test_relay_club_before_time_and_dsq_reason_not_club(self):
        from sonuclar.local_resultlist_parser import LocalResultListParser
        from sonuclar.local_startlist_parser import LocalStartListParser

        rl_parser = LocalResultListParser()
        header = {"stil": "Serbest Bayrak", "yaris": "Erkekler 200m Serbest Bayrak"}
        lines = [
            "Sıra", "Kulvar", "Kulüp", "Derece", "Fina",
            "1", "4", "Ankara Üniversitesi Spor Kulübü", "2:29.21",
            "2", "8", "Ankara Yüzme Kulübü Spor Kulübü", "2:32.97",
            "DSQ Pursaklar Belediye Spor Kulübü - Sinyalden önce başlangıç (çıkış)", "yaptığından",
        ]
        res = rl_parser._extract_results([lines], header)
        self.assertEqual(len(res), 3)
        self.assertEqual(res[0]["sporcu"], "Ankara Üniversitesi Spor Kulübü")
        self.assertEqual(res[0]["kulup"], "Ankara Üniversitesi Spor Kulübü")
        self.assertEqual(res[0]["derece"], "2:29.21")
        self.assertEqual(res[1]["sporcu"], "Ankara Yüzme Kulübü Spor Kulübü")
        self.assertEqual(res[1]["derece"], "2:32.97")
        self.assertEqual(res[2]["durum"], "DSQ")
        self.assertEqual(res[2]["sporcu"], "Pursaklar Belediye Spor Kulübü")
        self.assertEqual(res[2]["kulup"], "Pursaklar Belediye Spor Kulübü")
        self.assertIn("Sinyalden önce başlangıç", res[2]["notlar"])

        sl_parser = LocalStartListParser()
        sl_header = {"musabaka_adi": "TEST", "stil": "Serbest Bayrak", "yaris": "Erkekler 200m Serbest Bayrak"}
        sl_lines = [
            "Seri 1/1", "Kulvar", "Kulüp", "Giriş",
            "3 Tan Okulları Spor Kulübü", "2:14.09",
            "Ali *ok*et*n, Eren H**, Ömer *a*uş*u, Poyraz ****a",
            "4 Yıldırım Belediyesi Jimnastik S.K.", "2:05.57",
        ]
        sl_res = sl_parser._extract_swimmers([sl_lines], sl_header)
        self.assertEqual(len(sl_res), 2)
        self.assertEqual(sl_res[0]["kulup"], "Tan Okulları Spor Kulübü")
        self.assertEqual(sl_res[1]["kulup"], "Yıldırım Belediyesi Jimnastik S.K.")

    def test_rankless_results_get_temporary_sorted_ranks(self):
        from sonuclar.local_resultlist_parser import LocalResultListParser

        rl_parser = LocalResultListParser()
        # 1. Bireysel rankless (K/S ile + beraberlik)
        ind_header = {"stil": "Serbest", "yaris": "Erkekler 50m Serbest"}
        ind_lines = [
            "K/S", "D.Yılı", "Sporcu", "Kulüp", "Derece",
            "4/1", "2014", "Ali Y*lm*z", "Enka Spor Kulübü", "29.50",
            "5/1", "2014", "Veli K*y*", "Galatasaray Spor Kulübü", "28.10",
            "3/1", "2014", "Can D*m*r", "Fenerbahçe Spor Kulübü", "29.50",
        ]
        ind_res = rl_parser._extract_results([ind_lines], ind_header)
        self.assertEqual(len(ind_res), 3)
        by_name = {r["sporcu"]: r["sira"] for r in ind_res}
        self.assertEqual(by_name["Veli K*y*"], 1)
        self.assertEqual(by_name["Ali Y*lm*z"], 2)
        self.assertEqual(by_name["Can D*m*r"], 2)

        # 2. Bayrak rankless (Kulvar ile)
        rel_header = {"stil": "Serbest Bayrak", "yaris": "Kadınlar 4x50m Serbest Bayrak"}
        rel_lines = [
            "Kulvar", "Kulüp", "Derece",
            "3", "Hitit Su Sporları Spor Kulübü", "2:38.70",
            "4", "Çorum Gençlik Spor Kulübü", "2:22.42",
        ]
        rel_res = rl_parser._extract_results([rel_lines], rel_header)
        self.assertEqual(len(rel_res), 2)
        by_club = {r["kulup"]: r["sira"] for r in rel_res}
        self.assertEqual(by_club["Çorum Gençlik Spor Kulübü"], 1)
        self.assertEqual(by_club["Hitit Su Sporları Spor Kulübü"], 2)

    def test_masked_athlete_deduplication_across_and_within_startlists(self):
        # 1. StartList (50m): DB'de olmayan sporcu A*** Y*lm*z olarak geliyor -> yeni Maskeli sporcu oluşmalı
        self._run_prefetched(
            "StartList_2001.pdf",
            "start_listesi",
            "20",
            [
                {"seri": "1", "kulvar": 4, "sporcu": "A*** Y*lm*z", "dogum_yili": 2016, "kulup": "Ankara Üniversitesi S.K.", "giris_derecesi": "42.00"},
            ],
        )
        masked_count_1 = Sporcu.objects.filter(sporcu_adi__startswith="Maskeli sporcu").count()
        self.assertEqual(masked_count_1, 1)
        first_masked = Sporcu.objects.get(sporcu_adi__startswith="Maskeli sporcu")

        # 2. Farklı StartList (100m): Aynı sporcu farklı maskeyle (*hm*t Y*lm**) geliyor ->
        #    aynı event + kulüp + yaş + cinsiyet + uyumlu maske olduğu için AYNI sporcuya bağlanmalı!
        self._run_prefetched(
            "StartList_2002.pdf",
            "start_listesi",
            "21",
            [
                {"seri": "1", "kulvar": 2, "sporcu": "*hm*t Y*lm**", "dogum_yili": 2016, "kulup": "Ankara Üniversitesi S.K.", "giris_derecesi": "1:35.00"},
                # Aynı StartList içinde aynı kulüp + yaş + cinsiyetteki ikinci bir yüzücü (*m*r K*y*) aynı kişiye bağlanmamalı,
                # ayrıca harf uzunluğu uyumlu olsa bile aynı PDF'te iki kayıt aynı athlete_id almamalı:
                {"seri": "1", "kulvar": 3, "sporcu": "*y** *ı***z", "dogum_yili": 2016, "kulup": "Ankara Üniversitesi S.K.", "giris_derecesi": "1:38.00"},
            ],
        )
        row_21_lane2 = YarisSonucu.objects.get(event=self.event, yaris_no="21", kulvar=2)
        row_21_lane3 = YarisSonucu.objects.get(event=self.event, yaris_no="21", kulvar=3)
        self.assertEqual(row_21_lane2.sporcu_id, first_masked.id)
        self.assertNotEqual(row_21_lane3.sporcu_id, first_masked.id)
        self.assertEqual(Sporcu.objects.filter(sporcu_adi__startswith="Maskeli sporcu").count(), 2)

    def test_masked_first_token_index_lookup(self):
        from sonuclar.athlete_matcher import match_masked_athlete_exact, _MASKED_POOL_CACHE
        _MASKED_POOL_CACHE.clear()
        res = match_masked_athlete_exact(
            "Elif Ö**ü B*s*a*",
            birth_year=2018,
            gender="Kadın",
            club="Ankara Üniversitesi S.K.",
        )
        self.assertEqual(res.get("sonuc"), "tam_eslesme")
        self.assertEqual(res.get("bulunan_id"), self.sp_elif.id)

    def test_cleanup_removed_files_from_tyf(self):
        # Eski StartList ve ResultList kayıtları oluştur
        self._run_prefetched(
            "StartList_old.pdf",
            "start_listesi",
            "1",
            [{"seri": "1", "kulvar": 4, "sporcu": "Zeynep KAYA", "dogum_yili": 2018, "kulup": "Nova Akademi Spor Kulübü", "giris_derecesi": "50.00"}],
        )
        self._run_prefetched(
            "ResultList_old.pdf",
            "sonuc_listesi",
            "2",
            [{"seri": "1", "kulvar": 5, "sporcu": "Elif Öykü Bostan", "dogum_yili": 2018, "kulup": "Ankara Üniversitesi S.K.", "derece": "45.00", "sira": "1"}],
        )
        self._run_prefetched(
            "StartList_new.pdf",
            "start_listesi",
            "3",
            [{"seri": "1", "kulvar": 3, "sporcu": "Zeynep KAYA", "dogum_yili": 2018, "kulup": "Nova Akademi Spor Kulübü", "giris_derecesi": "49.00"}],
        )
        self.assertEqual(CanliYarisDosya.objects.filter(canli_yaris=self.yaris).count(), 3)
        self.assertEqual(YarisSonucu.objects.filter(event=self.event).count(), 3)

        # TYF kataloğu artık yalnızca StartList_new.pdf içeriyor -> eski 2 dosya ve 2 kayıt temizlenmeli
        meta = {"musabaka_adi": self.event.musabaka_adi, "sehir": "Ankara", "tarih": "", "start_date": "", "end_date": ""}
        items = [{"filename": "StartList_new.pdf", "url": "https://canli.tyf.gov.tr/live/2026/9999999/StartList_new.pdf?v=1", "doc_type": "start_listesi", "yaris_no": "3"}]
        with patch.object(self.engine, "fetch_meet_pdf_catalog", return_value=(meta, items)):
            self.engine.process_meet(self.yaris, prefetched_catalog=(meta, items))

        remaining_files = list(CanliYarisDosya.objects.filter(canli_yaris=self.yaris).values_list("dosya_adi", flat=True))
        self.assertEqual(remaining_files, ["StartList_new.pdf"])
        self.assertEqual(YarisSonucu.objects.filter(event=self.event).count(), 1)
        self.yaris.refresh_from_db()
        self.assertEqual(self.yaris.toplam_start_listesi, 1)
        self.assertEqual(self.yaris.islenen_start_listesi, 1)
        self.assertEqual(self.yaris.toplam_sonuc_listesi, 0)
        self.assertEqual(self.yaris.islenen_sonuc_listesi, 0)
        self.assertEqual(self.yaris.eklenen_kayit_sayisi, 1)

        # Güvenlik: boş katalog (ör. geçici TYF hatası) geldiğinde mevcut dosyalar silinmemeli
        known = {d.dosya_adi: d for d in CanliYarisDosya.objects.filter(canli_yaris=self.yaris)}
        removed_f, removed_r = self.engine._cleanup_removed_files(self.yaris, known, set())
        self.assertEqual((removed_f, removed_r), (0, 0))
        self.assertEqual(CanliYarisDosya.objects.filter(canli_yaris=self.yaris).count(), 1)

    def test_filter_due_meets_skips_more_than_two_days_away(self):
        y_far = CanliYaris.objects.create(
            musabaka_adi="Uzak Yarış",
            canli_url="https://canli.tyf.gov.tr/live/2026/1000001/",
            tarih="27.11.2026 - 29.11.2026",
            durum="BEKLIYOR",
        )
        y_near = CanliYaris.objects.create(
            musabaka_adi="Yakın Yarış",
            canli_url="https://canli.tyf.gov.tr/live/2026/1000002/",
            tarih="26.11.2026 - 28.11.2026",
            durum="BEKLIYOR",
        )
        y_nodate = CanliYaris.objects.create(
            musabaka_adi="Tarihsiz Yarış",
            canli_url="https://canli.tyf.gov.tr/live/2026/1000003/",
            tarih="",
            durum="BEKLIYOR",
        )
        due = self.engine.filter_due_meets([y_far, y_near, y_nodate], "2026-11-24")
        due_ids = [y.id for y in due]
        self.assertNotIn(y_far.id, due_ids)
        self.assertIn(y_near.id, due_ids)
        self.assertIn(y_nodate.id, due_ids)

    def test_cleanup_far_future_meets(self):
        from datetime import timedelta
        from sonuclar.local_live_engine import cleanup_far_future_meets, get_current_tr_time

        today_d = get_current_tr_time().date()
        far_start = today_d + timedelta(days=5)
        near_start = today_d + timedelta(days=1)

        ev_far = Event.objects.create(
            musabaka_adi="Uzak Müsabaka",
            sehir="Ankara",
            yaris_tarihi_baslangic=far_start.isoformat(),
            yaris_tarihi_bitis=(far_start + timedelta(days=1)).isoformat(),
            kaynak_turu="CANLI_TAKIP",
        )
        y_far = CanliYaris.objects.create(
            event=ev_far,
            musabaka_adi="Uzak Müsabaka",
            canli_url="https://canli.tyf.gov.tr/live/2026/1000010/",
            durum="ISLENIYOR",
            toplam_start_listesi=1,
            islenen_start_listesi=1,
            eklenen_kayit_sayisi=1,
        )
        d_far = CanliYarisDosya.objects.create(
            event=ev_far,
            canli_yaris=y_far,
            dosya_adi="StartList_far.pdf",
            dosya_url="https://canli.tyf.gov.tr/live/2026/1000010/StartList_far.pdf",
            dosya_turu="START_LISTESI",
            durum="ISLENDI",
        )
        YarisSonucu.objects.create(
            event=ev_far,
            canli_dosya=d_far,
            sporcu=self.sp_elif,
            mesafe=50,
            stil="Serbest",
            cinsiyet="Kadın",
            seri="1",
            kulvar=4,
            derece="Bekleniyor",
            kaynak_turu="CANLI_START_LISTESI",
        )

        # Yakın yarışa dokunulmamalı
        self.event.yaris_tarihi_baslangic = near_start.isoformat()
        self.event.save(update_fields=["yaris_tarihi_baslangic"])
        self._run_prefetched(
            "StartList_near.pdf",
            "start_listesi",
            "1",
            [{"seri": "1", "kulvar": 4, "sporcu": "Zeynep KAYA", "dogum_yili": 2018, "kulup": "Nova Akademi Spor Kulübü", "giris_derecesi": "50.00"}],
        )

        cleaned = cleanup_far_future_meets(min_days_ahead=2)
        self.assertEqual(cleaned, 1)
        self.assertEqual(CanliYarisDosya.objects.filter(canli_yaris=y_far).count(), 0)
        self.assertEqual(YarisSonucu.objects.filter(event=ev_far).count(), 0)
        y_far.refresh_from_db()
        self.assertEqual(y_far.durum, "BEKLIYOR")
        self.assertEqual(y_far.eklenen_kayit_sayisi, 0)
        # Yakın yarış korunmalı
        self.assertEqual(CanliYarisDosya.objects.filter(canli_yaris=self.yaris).count(), 1)

    def test_empty_yaris_no_gets_deterministic_fallback_and_reused_by_result(self):
        self._run_prefetched(
            "StartList_1099.pdf",
            "start_listesi",
            "",
            [{"seri": "1", "kulvar": 1, "sporcu": "Elif Ö**ü B*s*a*", "dogum_yili": 2018, "kulup": "Ankara Üniversitesi S.K.", "giris_derecesi": "36.39"}],
        )
        dosya_start = CanliYarisDosya.objects.get(canli_yaris=self.yaris, dosya_adi="StartList_1099.pdf")
        row_start = YarisSonucu.objects.get(event=self.event, canli_dosya=dosya_start)
        self.assertEqual(dosya_start.yaris_no, "1")
        self.assertEqual(row_start.yaris_no, "1")

        self._run_prefetched(
            "ResultList_1099.pdf",
            "sonuc_listesi",
            "",
            [{"seri": "1", "kulvar": 1, "sporcu": "E**f **k* *o*t*n", "dogum_yili": 2018, "kulup": "Ankara Üniversitesi S.K.", "derece": "35.90", "sira": "1"}],
        )
        dosya_res = CanliYarisDosya.objects.get(canli_yaris=self.yaris, dosya_adi="ResultList_1099.pdf")
        row_res = YarisSonucu.objects.get(event=self.event, id=row_start.id)
        self.assertEqual(dosya_res.yaris_no, "1")
        self.assertEqual(row_res.yaris_no, "1")
        self.assertEqual(row_res.derece, "35.90")

    def test_rankless_1500m_multiline_splits_and_points_parsed(self):
        from sonuclar.local_resultlist_parser import LocalResultListParser

        rl_parser = LocalResultListParser()
        header = {"stil": "Serbest", "yaris": "Kadınlar 1500m Serbest"}
        lines = [
            "K/S", "Sporcu", "D.Yılı", "Derece", "Aqua",
            "0/2", "2014", "598", "enekşnur *u u**u*", "Yıldırım Belediyesi Jimnastik S.K.", "18:54.26",
            "50m 31.47 | 100m 1:06.10 | 150m 1:41.29 | 200m 2:16.68 | 250m 2:52.20 | 300m 3:27.75 |",
            "350m 4:03.22 | 400m 4:39.05 | 450m 5:14.84 | 500m 5:50.73 | 550m 6:26.86 | 600m 7:03.11",
            "| 650m 7:39.41 | 700m 8:15.92 | 750m 8:52.52 | 800m 9:29.32 | 850m 10:05.93 | 900m",
            "10:42.78 | 950m 11:19.43 | 1000m 11:56.48 | 1050m 12:33.32 | 1100m 13:10.34 | 1150m",
            "13:47.83 | 1200m 14:24.88 | 1250m 15:03.37 | 1300m 15:41.15 | 1350m 16:18.74 | 1400m",
            "16:56.09 | 1450m 17:32.91 | 1500m 18:54.26",
        ]
        res = rl_parser._extract_results([lines], header)
        self.assertEqual(len(res), 1)
        row = res[0]
        self.assertEqual(row["kulvar"], 0)
        self.assertEqual(row["seri"], 2)
        self.assertEqual(row["puan"], 598)
        self.assertEqual(row["kulup"], "Yıldırım Belediyesi Jimnastik S.K.")
        self.assertIsNotNone(row["ara_dereceler"])
        self.assertEqual(len(row["ara_dereceler"]), 30)
        self.assertEqual(row["ara_dereceler"]["50m"], "31.47")
        self.assertEqual(row["ara_dereceler"]["650m"], "7:39.41")
        self.assertEqual(row["ara_dereceler"]["900m"], "10:42.78")
        self.assertEqual(row["ara_dereceler"]["1500m"], "18:54.26")

    def test_lane_zero_cross_matching_and_splits_saved(self):
        self._run_prefetched(
            "StartList_2101.pdf",
            "start_listesi",
            "21",
            [{"seri": "Seri 2/4", "kulvar": 0, "sporcu": "Elif Ö**ü B*s*a*", "dogum_yili": 2018, "kulup": "Ankara Üniversitesi S.K.", "giris_derecesi": "18:50.00"}],
        )
        self._run_prefetched(
            "ResultList_2101.pdf",
            "sonuc_listesi",
            "21",
            [{
                "seri": 2,
                "kulvar": 0,
                "sporcu": "lif *y*ü *o*t**",
                "dogum_yili": 2018,
                "kulup": "Ankara Üniversitesi S.K.",
                "derece": "18:54.26",
                "sira": 1,
                "puan": 598,
                "ara_dereceler": {"50m": "31.47", "1500m": "18:54.26"},
            }],
        )
        rows = list(YarisSonucu.objects.filter(event=self.event, yaris_no="21"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].sporcu_id, self.sp_elif.id)
        self.assertEqual(rows[0].kulvar, 0)
        self.assertEqual(rows[0].derece, "18:54.26")
        self.assertEqual(rows[0].ara_dereceler, {"50m": "31.47", "1500m": "18:54.26"})

    def test_round_extraction_and_prelim_final_same_swimmer_preserved(self):
        from sonuclar.local_resultlist_parser import LocalResultListParser, extract_race_round
        from sonuclar.local_startlist_parser import LocalStartListParser

        self.assertEqual(extract_race_round("1 17:00 1500m Serbest Timed Final Kadınlar"), "Timed Final")
        self.assertEqual(extract_race_round("1 00:00 1500m Serbest Hızlı Seri Kadınlar"), "Hızlı Seri")
        self.assertEqual(extract_race_round("1 10:00 800m Serbest Yavaş Seri Kadınlar"), "Yavaş Seri")
        self.assertEqual(extract_race_round("50m Serbest Swim-Off"), "Swim-Off")
        self.assertEqual(extract_race_round("100m Serbest Ön Eleme"), "Ön Eleme")
        self.assertEqual(extract_race_round("100m Serbest A Final"), "A Final")
        self.assertEqual(extract_race_round("100m Serbest Yarı Final"), "Yarı Final")

        # Müsabaka adındaki "FİNAL" kelimesi yarış turu olarak algılanmamalı
        rl_header = LocalResultListParser()._extract_header([
            ["11-12 YAŞ ULUSAL GELİŞİM LİGİ FİNAL SEÇME", "Sonuçlar | 21.11.2026", "Kadınlar 100m Serbest", "Ön Eleme"]
        ])
        self.assertEqual(rl_header["tur"], "Ön Eleme")
        sl_header = LocalStartListParser()._extract_header_info([
            ["11-12 YAŞ ULUSAL GELİŞİM LİGİ FİNAL SEÇME", "Start Listesi | 21.11.2026", "Kadınlar 100m Serbest", "Timed Final"]
        ])
        self.assertEqual(sl_header["tur"], "Timed Final")

        # Aynı sporcu hem Ön Eleme hem Final'de yüzebilmeli ve iki ayrı kayıt oluşmalı
        for item_fn, tur_name, time_val, yno in [
            ("ResultList_3001.pdf", "Ön Eleme", "1:02.50", "5"),
            ("ResultList_3002.pdf", "Final", "1:00.80", "5"),
        ]:
            pref = {
                "parsed": {
                    "cinsiyet": "Kadın",
                    "mesafe": 100,
                    "stil": "Serbest",
                    "yas_grubu": "Açık",
                    "yaris": "Kadın 100m Serbest",
                    "tur": tur_name,
                    "yaris_no": yno,
                    "sonuclar": [
                        {
                            "sira": 1,
                            "kulvar": 4,
                            "seri": 1,
                            "dogum_yili": 2018,
                            "sporcu": "Elif Öykü BOSTAN",
                            "kulup": "Ankara Üniversitesi S.K.",
                            "derece": time_val,
                            "puan": 650,
                            "durum": "OK",
                            "notlar": None,
                        }
                    ],
                },
                "file_size": 1000,
                "etag": item_fn,
                "last_modified": "",
            }
            self.engine._process_single_pdf(
                self.yaris,
                self.event,
                {
                    "filename": item_fn,
                    "url": f"https://canli.tyf.gov.tr/live/2026/9999999/{item_fn}?v=1",
                    "doc_type": "sonuc_listesi",
                    "yaris_no": yno,
                    "tur": tur_name,
                },
                "sonuc_listesi",
                prefetched=pref,
            )

        rows = list(YarisSonucu.objects.filter(event=self.event, sporcu=self.sp_elif, mesafe=100, stil="Serbest").order_by("id"))
        self.assertEqual(len(rows), 2)
        self.assertEqual([(r.tur, r.derece) for r in rows], [("Ön Eleme", "1:02.50"), ("Final", "1:00.80")])

    def test_prelim_final_qualification_abc_and_splits_parsed(self):
        from sonuclar.local_resultlist_parser import LocalResultListParser

        rl_parser = LocalResultListParser()
        header = {"stil": "Serbest", "yaris": "Kadınlar 200m Serbest", "tur": "Ön Eleme"}
        lines = [
            "Sıra", "K/S", "Sporcu", "D.Yılı", "Derece", "Aqua",
            "1", "4/6", "2011", "774", "Bri **ğ*ı", "Galatasaray Spor Kulübü", "2:02.23", "A",
            "50m 28.80 | 100m 59.46 | 150m 1:30.96 | 200m 2:02.23",
            "12", "7/8", "2010", "668", "Ei A*", "Fenerbahçe Spor Kulübü", "2:07.96", "B",
            "50m 30.00 | 100m 1:02.18 | 150m 1:35.54 | 200m 2:07.96",
            "22", "1/5", "2012", "610", "Deniz K*", "Enka Spor Kulübü", "2:12.10", "C",
            "50m 31.00 | 100m 1:04.50 | 150m 1:38.20 | 200m 2:12.10",
        ]
        res = rl_parser._extract_results([lines], header)
        self.assertEqual(len(res), 3)
        self.assertEqual([r["final_kodu"] for r in res], ["A", "B", "C"])
        for r in res:
            self.assertIsNotNone(r["ara_dereceler"])
            self.assertEqual(len(r["ara_dereceler"]), 4)

    def test_corrupted_pdf_actualtext_ignored_in_all_parsers(self):
        import fitz
        from sonuclar.local_resultlist_parser import LocalResultListParser
        from sonuclar.local_startlist_parser import LocalStartListParser
        from sonuclar.vector_resultlist_parser import VectorResultListParser

        # Gerçek gliflerde 'Kaan **o**n' yazarken bozuk PDF /ActualText katmanında 'an **o*n' bulunan PDF üret
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((150, 40), "ANKARA - 10 YAS BARAJ YARISMALARI", fontsize=10)
        page.insert_text((240, 55), "Sonuclar | 20.12.2026", fontsize=8)
        page.insert_text((220, 95), "Erkekler 200m Serbest", fontsize=12)
        headers = [(35, "Sira"), (80, "K/S"), (240, "Sporcu"), (420, "D.Yili"), (475, "Derece"), (534, "Aqua")]
        col_xs = [(28, 62), (62, 113), (113, 408), (408, 459), (459, 527), (527, 567)]
        for cx0, cx1 in col_xs:
            page.draw_rect(fitz.Rect(cx0, 112, cx1, 132), color=(0, 0, 0))
            page.draw_rect(fitz.Rect(cx0, 132, cx1, 166), color=(0, 0, 0))
        for hx, htxt in headers:
            page.insert_text((hx, 125), htxt, fontsize=9)
        page.insert_text((42, 140), "1", fontsize=10)
        page.insert_text((80, 140), "4/1", fontsize=10)
        page.insert_text((421, 141), "2016", fontsize=10)
        page.insert_text((538, 142), "401", fontsize=10)
        page.insert_text((119, 145), "Kaan **o**n", fontsize=10)
        page.insert_text((119, 154), "Vamos Spor Kulubu", fontsize=8)
        page.insert_text((472, 160), "2:18.27", fontsize=10)

        # 'Kaan **o**n' çizimini bozuk /ActualText ('an **o*n') BDC etiketiyle sar
        for xref in page.get_contents():
            stream_bytes = doc.xref_stream(xref)
            if b"Kaan **o**n" in stream_bytes:
                idx_pos = stream_bytes.find(b"BT")
                # Sadece Kaan **o**n içeren BT..ET bloğunu bozuk ActualText ile sarmala
                patched = stream_bytes.replace(
                    b"(Kaan **o**n) Tj",
                    b"/Span <</ActualText <FEFF0061006E0020002A002A006F002A006E>>> BDC (Kaan **o**n) Tj EMC",
                )
                doc.update_stream(xref, patched)

        pdf_bytes = doc.tobytes()
        doc.close()

        loc_res = LocalResultListParser().parse(pdf_bytes, unmask=False)
        vec_res = VectorResultListParser().parse(pdf_bytes, unmask=False)
        self.assertEqual(len(loc_res["sonuclar"]), 1)
        self.assertEqual(loc_res["sonuclar"][0]["sporcu"], "Kaan **o**n")
        self.assertEqual(len(vec_res["sonuclar"]), 1)
        self.assertEqual(vec_res["sonuclar"][0]["sporcu"], "Kaan **o**n")

        # StartList üzerinde de bozuk /ActualText yoksayılmalı
        sdoc = fitz.open()
        spage = sdoc.new_page(width=595, height=842)
        spage.insert_text((150, 40), "ANKARA - 10 YAS BARAJ YARISMALARI", fontsize=10)
        spage.insert_text((240, 55), "Start Listesi | 20.12.2026", fontsize=8)
        spage.insert_text((220, 95), "Erkekler 200m Serbest", fontsize=12)
        spage.insert_text((40, 115), "Seri 1/1", fontsize=10)
        spage.insert_text((40, 130), "4", fontsize=10)
        spage.insert_text((80, 130), "Kaan **o**n", fontsize=10)
        spage.insert_text((400, 130), "2016", fontsize=10)
        spage.insert_text((120, 142), "Vamos Spor Kulubu", fontsize=8)
        spage.insert_text((480, 130), "2:24.84", fontsize=10)
        for xref in spage.get_contents():
            sb = sdoc.xref_stream(xref)
            if b"Kaan **o**n" in sb:
                sdoc.update_stream(
                    xref,
                    sb.replace(
                        b"(Kaan **o**n) Tj",
                        b"/Span <</ActualText <FEFF0061006E0020002A002A006F002A006E>>> BDC (Kaan **o**n) Tj EMC",
                    ),
                )
        spdf_bytes = sdoc.tobytes()
        sdoc.close()
        sl_res = LocalStartListParser().parse(spdf_bytes)
        self.assertEqual(len(sl_res["sporcular"]), 1)
        self.assertEqual(sl_res["sporcular"][0]["sporcu"], "Kaan **o**n")

    def test_mismatched_fallback_yaris_no_merges_with_official_result_and_cleans_broken_masked(self):
        from sonuclar.local_live_engine import deduplicate_live_results

        club_vamos = Kulup.objects.create(kulup_adi="Vamos Spor Kulübü")
        sp_kaan = Sporcu.objects.create(
            sporcu_adi="Kaan DOĞAN",
            dogum_yili=2016,
            cinsiyet="Erkek",
            birincil_kulup=club_vamos,
        )

        # 1. StartList_1112.pdf başlangıçta program numarası yokken eski fallback yaris_no='1109' ile kaydedilmiş olsun
        item_st = {
            "filename": "StartList_1112.pdf",
            "url": "https://canli.tyf.gov.tr/live/2026/9999999/StartList_1112.pdf?v=1",
            "doc_type": "start_listesi",
            "yaris_no": "1109",
        }
        pref_st = {
            "parsed": {
                "cinsiyet": "Erkek",
                "mesafe": 200,
                "stil": "Serbest",
                "sporcular": [
                    {
                        "seri": "Seri 1/6",
                        "kulvar": 4,
                        "sporcu": "Kaan **o**n",
                        "dogum_yili": 2016,
                        "kulup": "Vamos Spor Kulübü",
                        "giris_derecesi": "2:24.84",
                    }
                ],
            },
            "file_size": 1000,
            "etag": "st1",
            "last_modified": "",
        }
        self.engine._process_single_pdf(self.yaris, self.event, item_st, "start_listesi", prefetched=pref_st)
        st_row = YarisSonucu.objects.get(event=self.event, yaris_no="1109")
        self.assertEqual(st_row.sporcu_id, sp_kaan.id)

        # Simüle: Daha önce bozuk ActualText yüzünden yaris_no='25' altında oluşmuş sahte Maskeli sporcu kaydı da bulunsun
        broken_sp = Sporcu.objects.create(
            sporcu_adi="Maskeli sporcu (an **o *n)",
            dogum_yili=2016,
            cinsiyet="Erkek",
            birincil_kulup=club_vamos,
        )
        rs_dosya_old = CanliYarisDosya.objects.create(
            event=self.event,
            canli_yaris=self.yaris,
            dosya_adi="ResultList_1112.pdf",
            dosya_url="https://canli.tyf.gov.tr/live/2026/9999999/ResultList_1112.pdf?v=1",
            dosya_turu="SONUC_LISTESI",
            yaris_no="25",
            mesafe=200,
            stil="Serbest",
            cinsiyet="Erkek",
            durum="ISLENDI",
            kayit_sayisi=1,
        )
        YarisSonucu.objects.create(
            event=self.event,
            canli_dosya=rs_dosya_old,
            dosya_adi="ResultList_1112.pdf",
            kaynak_turu="CANLI_SONUC",
            yaris_no="25",
            mesafe=200,
            stil="Serbest",
            cinsiyet="Erkek",
            seri="1",
            kulvar=4,
            sira="1",
            derece="2:18.27",
            derece_saniye=138.27,
            sporcu=broken_sp,
            kulup=club_vamos,
            sporcu_maskeli="an **o *n",
        )

        # 2. ResultList_1112.pdf resmi yaris_no='25' ile yeniden işlendiğinde:
        #    StartList_1112 kaydını bulup yaris_no='25'e taşımalı, gerçek sporcuyu (Kaan DOĞAN) ve giriş derecesini korumalı,
        #    eski bozuk satırı ve sahipsiz 'Maskeli sporcu (an **o *n)' kaydını silmeli!
        item_rs = {
            "filename": "ResultList_1112.pdf",
            "url": "https://canli.tyf.gov.tr/live/2026/9999999/ResultList_1112.pdf?v=2",
            "doc_type": "sonuc_listesi",
            "yaris_no": "25",
        }
        pref_rs = {
            "parsed": {
                "cinsiyet": "Erkek",
                "mesafe": 200,
                "stil": "Serbest",
                "sonuclar": [
                    {
                        "sira": 1,
                        "seri": 1,
                        "kulvar": 4,
                        "sporcu": "Kaan **o**n",
                        "dogum_yili": 2016,
                        "kulup": "Vamos Spor Kulübü",
                        "derece": "2:18.27",
                        "puan": 401,
                        "durum": "OK",
                    }
                ],
            },
            "file_size": 1200,
            "etag": "rs2",
            "last_modified": "",
        }
        self.engine._process_single_pdf(self.yaris, self.event, item_rs, "sonuc_listesi", prefetched=pref_rs)

        all_rows = list(YarisSonucu.objects.filter(event=self.event, mesafe=200, stil="Serbest"))
        self.assertEqual(len(all_rows), 1)
        merged = all_rows[0]
        self.assertEqual(merged.yaris_no, "25")
        self.assertEqual(merged.sporcu_id, sp_kaan.id)
        self.assertEqual(merged.giris_derecesi, "2:24.84")
        self.assertEqual(merged.derece, "2:18.27")
        self.assertFalse(Sporcu.objects.filter(id=broken_sp.id).exists())
        self.assertEqual(CanliYarisDosya.objects.get(canli_yaris=self.yaris, dosya_adi="StartList_1112.pdf").yaris_no, "25")

        # Ayrıca deduplicate_live_results de karşıt dosyalar arasında yaris_no farkı varsa sonucu koruyarak birleştirmeli
        self.assertEqual(deduplicate_live_results(event_id=self.event.id), 0)

    def test_unseeded_headerless_relay_startlist_and_relay_baraj_not_polluted(self):
        from sonuclar.local_startlist_parser import LocalStartListParser

        sl_parser = LocalStartListParser()
        header = {
            "musabaka_adi": "ANKARA - 10 YAŞ(2016) BARAJ GEÇME YARIŞMALARI",
            "stil": "Karışık Bayrak",
            "yaris": "Erkek 200m Karışık Bayrak",
        }
        lines = [
            "ANKARA - 10 YAŞ(2016) BARAJ GEÇME YARIŞMALARI",
            "Start Listesi | 18.12.2026",
            "Erkekler 4x50m Karışık Bayrak",
            "3:00.78",
            "Aren Athletıcs Spor Kulübü",
            "Baybars *k***, Ege *k***, Kerem *oğ**, Mert **mirk*n",
            "Enva Çevre Spor Kulübü",
            "Alp *a*h* *kbu**u*, Cem ***n *ıca**ı*, Emir ***tü*k, Bilgehan **l*h *iray*a**",
            "2:51.93",
            "Hacettepeliler Spor Kulübü",
            "Sadi ****s *a**k, Kerem *ek***ş, Ali ***n *eşi*ba**, Deniz **oy**",
        ]
        parsed_teams = sl_parser._extract_swimmers([lines], header)
        self.assertEqual(len(parsed_teams), 3)
        self.assertEqual(parsed_teams[0]["kulup"], "Aren Athletıcs Spor Kulübü")
        self.assertEqual(parsed_teams[0]["giris_derecesi"], "3:00.78")
        self.assertEqual(parsed_teams[1]["kulup"], "Enva Çevre Spor Kulübü")
        self.assertIsNone(parsed_teams[1]["giris_derecesi"])
        self.assertEqual(parsed_teams[2]["kulup"], "Hacettepeliler Spor Kulübü")
        self.assertEqual(parsed_teams[2]["giris_derecesi"], "2:51.93")

        # Bayrak sonuçlarındaki yüzücü listesi ('notlar') YarisSonucu.baraj alanına YAZILMAMALI
        relay_item = {
            "filename": "ResultList_1060.pdf",
            "url": "https://canli.tyf.gov.tr/live/2026/9999999/ResultList_1060.pdf?v=1",
            "doc_type": "sonuc_listesi",
            "yaris_no": "1",
        }
        relay_pref = {
            "parsed": {
                "cinsiyet": "Erkek",
                "mesafe": 400,
                "stil": "Serbest Bayrak",
                "yaris": "Erkek 400m Serbest Bayrak",
                "sonuclar": [
                    {
                        "sira": 1,
                        "kulvar": 4,
                        "seri": 1,
                        "dogum_yili": None,
                        "sporcu": "Vamos Spor Kulübü",
                        "kulup": "Vamos Spor Kulübü",
                        "derece": "4:41.97",
                        "puan": 297,
                        "durum": "OK",
                        "notlar": "Rüzgar *yd***cak, Atlas ****zet, Kılıçarslan *rs**n, Kaan **o**n",
                    }
                ],
            },
            "file_size": 1000,
            "etag": "rb1",
            "last_modified": "",
        }
        self.engine._process_single_pdf(self.yaris, self.event, relay_item, "sonuc_listesi", prefetched=relay_pref)
        relay_row = YarisSonucu.objects.get(event=self.event, yaris_no="1")
        self.assertIsNone(relay_row.baraj)

    def test_corrupted_masked_athlete_upgraded_in_place_when_not_in_db(self):
        broken_sp = Sporcu.objects.create(
            sporcu_adi="Maskeli sporcu (ert *y***l*i*)",
            dogum_yili=2017,
            cinsiyet="Erkek",
            birincil_kulup=self.club_ank,
        )
        d_res = CanliYarisDosya.objects.create(
            event=self.event,
            canli_yaris=self.yaris,
            dosya_adi="ResultList_1063.pdf",
            dosya_url="https://canli.tyf.gov.tr/live/2026/9999999/ResultList_1063.pdf?v=1",
            dosya_turu="SONUC_LISTESI",
            yaris_no="2",
            mesafe=50,
            stil="Sırtüstü",
            cinsiyet="Erkek",
            durum="ISLENDI",
            kayit_sayisi=1,
        )
        YarisSonucu.objects.create(
            event=self.event,
            canli_dosya=d_res,
            dosya_adi="ResultList_1063.pdf",
            kaynak_turu="CANLI_SONUC",
            yaris_no="2",
            mesafe=50,
            stil="Sırtüstü",
            cinsiyet="Erkek",
            seri="1",
            kulvar=3,
            sira="1",
            derece="42.61",
            derece_saniye=42.61,
            sporcu=broken_sp,
            kulup=self.club_ank,
            sporcu_maskeli="ert *y***l*i*",
        )

        item = {
            "filename": "ResultList_1063.pdf",
            "url": "https://canli.tyf.gov.tr/live/2026/9999999/ResultList_1063.pdf?v=1",
            "doc_type": "sonuc_listesi",
            "yaris_no": "2",
        }
        pref = {
            "parsed": {
                "cinsiyet": "Erkek",
                "mesafe": 50,
                "stil": "Sırtüstü",
                "sonuclar": [
                    {
                        "sira": 1,
                        "seri": 1,
                        "kulvar": 3,
                        "sporcu": "Mert *y***l*i*",
                        "dogum_yili": 2017,
                        "kulup": "Ankara Üniversitesi S.K.",
                        "derece": "42.61",
                        "durum": "OK",
                    }
                ],
            },
            "file_size": 1000,
            "etag": "r1063",
            "last_modified": "",
        }
        self.engine._process_single_pdf(self.yaris, self.event, item, "sonuc_listesi", prefetched=pref)
        broken_sp.refresh_from_db()
        self.assertEqual(broken_sp.sporcu_adi, "Maskeli sporcu (Mert *y***l*i*)")
        row = YarisSonucu.objects.get(event=self.event, yaris_no="2")
        self.assertEqual(row.sporcu_maskeli, "Mert *y***l*i*")

    def test_extract_age_bounds_and_two_digit_age_guard(self):
        ev_13 = Event.objects.create(
            musabaka_adi="2025 13+ YAŞ KISA KULVAR BARAJ GEÇME",
            sehir="İstanbul",
            yaris_tarihi_baslangic="2025-11-01",
            kaynak_turu="CANLI_TAKIP",
        )
        self.assertEqual(self.engine._extract_age_bounds("", ev_13), (13, 99))
        ev_10_12 = Event.objects.create(
            musabaka_adi="TYF 10-11-12 YAŞ UGL",
            sehir="Konya",
            yaris_tarihi_baslangic="2026-05-01",
            kaynak_turu="CANLI_TAKIP",
        )
        self.assertEqual(self.engine._extract_age_bounds("", ev_10_12), (10, 12))

    def test_cached_match_athlete_filters_by_race_age_bounds(self):
        ev_10_12 = Event.objects.create(
            musabaka_adi="TYF 10-11-12 YAŞ UGL",
            sehir="Konya",
            yaris_tarihi_baslangic="2026-05-01",
            kaynak_turu="CANLI_TAKIP",
        )
        sp_old = Sporcu.objects.create(
            sporcu_adi="Eslem ÇELİK",
            dogum_yili=2011,
            cinsiyet="Kadın",
            birincil_kulup=self.club_ank,
            toplam_yaris_sayisi=40,
        )
        sp_young = Sporcu.objects.create(
            sporcu_adi="Eslem ÇELİK",
            dogum_yili=2015,
            cinsiyet="Kadın",
            birincil_kulup=self.club_ank,
            toplam_yaris_sayisi=5,
        )
        mock_res = {
            "bulunan_id": None,
            "muhtemel_eslesmeler": [
                {"id": sp_old.id, "sporcu_adi": "Eslem ÇELİK", "dogum_yili": 2011, "toplam_yaris_sayisi": 40, "benzerlik_orani": 100.0},
                {"id": sp_young.id, "sporcu_adi": "Eslem ÇELİK", "dogum_yili": 2015, "toplam_yaris_sayisi": 5, "benzerlik_orani": 100.0},
            ],
        }
        with patch("sonuclar.local_live_engine.match_athlete", return_value=mock_res):
            matched_id = self.engine._cached_match_athlete(
                "Eslem ÇELİK",
                birth_year=None,
                club_str="Ankara Üniversitesi S.K.",
                gender="Kadın",
                event=ev_10_12,
                yas_grubu="10-12 Yaş",
            )
        self.assertEqual(matched_id, sp_young.id)






