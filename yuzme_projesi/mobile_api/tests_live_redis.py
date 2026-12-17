# -*- coding: utf-8 -*-
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'yuzme_projesi.settings')

import django
django.setup()

from django.core.cache import cache
from django.test import RequestFactory, override_settings
from types import SimpleNamespace

from mobile_api.utils import api_response, cache_api_response
from mobile_api.views_live import build_live_meet_snapshot, get_live_feed
from sonuclar import live_redis


class _FakePipeline:
    def __init__(self, store, decode_responses=True):
        self._store = store
        self._decode = decode_responses
        self._ops = []

    def incr(self, key):
        self._ops.append(('incr', key))
        return self

    def expire(self, key, ttl):
        self._ops.append(('expire', key, ttl))
        return self

    def set(self, key, val, ex=None):
        self._ops.append(('set', key, val))
        return self

    def delete(self, key):
        self._ops.append(('delete', key))
        return self

    def publish(self, channel, message):
        self._ops.append(('publish', channel, message))
        return self

    def execute(self):
        results = []
        for op in self._ops:
            kind = op[0]
            if kind == 'incr':
                key = op[1]
                cur = int(self._store.get(key, 0) or 0) + 1
                self._store[key] = str(cur)
                results.append(cur)
            elif kind == 'expire':
                results.append(True)
            elif kind == 'set':
                self._store[op[1]] = op[2]
                results.append(True)
            elif kind == 'delete':
                self._store.pop(op[1], None)
                results.append(1)
            elif kind == 'publish':
                results.append(1)
        self._ops.clear()
        return results


class _FakeRedisClient:
    def __init__(self, store, decode_responses=True):
        self._store = store
        self._decode = decode_responses

    def get(self, key):
        val = self._store.get(key)
        if val is None:
            return None
        if self._decode and isinstance(val, bytes):
            return val.decode('utf-8')
        if not self._decode and isinstance(val, str):
            return val.encode('utf-8')
        return val

    def set(self, key, val, ex=None):
        self._store[key] = val
        return True

    def delete(self, key):
        self._store.pop(key, None)
        return 1

    def pipeline(self, transaction=False):
        return _FakePipeline(self._store, decode_responses=self._decode)


class LiveRedisSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.store = {}
        self.factory = RequestFactory()

    def _fake_get_client(self, decode_responses=True):
        return _FakeRedisClient(self.store, decode_responses=decode_responses)

    def test_snapshot_compression_version_and_invalidation(self):
        with patch.object(live_redis, 'get_redis_client', side_effect=self._fake_get_client):
            ver0 = live_redis.get_live_meet_version(42)
            self.assertEqual(ver0, 0)

            sample = {'version': ver0, 'live_id': 42, 'status': 'ISLENIYOR', 'events': [], 'data': [{'id': 1}]}
            self.assertTrue(live_redis.set_live_meet_snapshot(42, sample, ttl=600))
            raw_stored = self.store.get(live_redis.live_meet_snapshot_key(42))
            self.assertIsInstance(raw_stored, bytes)

            loaded = live_redis.get_live_meet_snapshot(42, expected_version=0)
            self.assertEqual(loaded['data'], [{'id': 1}])
            self.assertIsNone(live_redis.get_live_meet_snapshot(42, expected_version=1))

            new_ver = live_redis.publish_live_update(42, event_type='result_update', payload={'added_count': 3})
            self.assertEqual(new_ver, 1)
            self.assertEqual(live_redis.get_live_meet_version(42), 1)
            self.assertEqual(live_redis.get_live_global_version(), 1)
            self.assertIsNone(live_redis.get_live_meet_snapshot(42))

            bumped = live_redis.bump_live_version(42)
            self.assertEqual(bumped, 2)
            self.assertEqual(live_redis.get_live_global_version(), 2)

    def test_cache_api_response_separates_redis_ttl_and_http_max_age(self):
        @cache_api_response(600, http_max_age=5)
        def dummy_view(request):
            return api_response({'ok': True}, request=request, cache_seconds=5)

        with override_settings(
            DEBUG=False,
            DISABLE_API_CACHE=False,
            CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'live-test'}},
        ):
            cache.clear()
            req1 = self.factory.get('/api/v1/live/99/feed/')
            res1 = dummy_view(req1)
            self.assertEqual(res1['X-Cache'], 'MISS')
            self.assertEqual(res1['Cache-Control'], 'public, max-age=5')

            req2 = self.factory.get('/api/v1/live/99/feed/')
            res2 = dummy_view(req2)
            self.assertEqual(res2['X-Cache'], 'HIT')
            self.assertEqual(res2['Cache-Control'], 'public, max-age=5')

    def test_get_live_feed_serves_all_modes_from_redis_snapshot_without_db(self):
        snapshot = {
            'version': 3,
            'live_id': 77,
            'status': 'ISLENIYOR',
            'events': [
                {'event_no': '1', 'name': '50m Serbest', 'is_pending': False, 'status': 'Sonuçlandı'},
                {'event_no': '2', 'name': '100m Kelebek', 'is_pending': True, 'status': 'Bekliyor'},
            ],
            'data': [
                {
                    'id': 10,
                    'event_no': '1',
                    'time': '25.10',
                    'result_status': 'OK',
                    'split_times': {'50m': '25.10'},
                    'athlete': {'id': 501, 'name': 'Ali Veli'},
                    'club': {'id': 12, 'name': 'Enka Spor Kulübü'},
                },
                {
                    'id': 11,
                    'event_no': '1',
                    'time': '25.90',
                    'result_status': 'OK',
                    'split_times': {'50m': '25.90'},
                    'athlete': {'id': 502, 'name': 'Ayşe Fatma'},
                    'club': {'id': 13, 'name': 'FB SK'},
                },
                {
                    'id': 12,
                    'event_no': '1',
                    'time': '26.20',
                    'result_status': 'OK',
                    'split_times': None,
                    'athlete': {'id': 503, 'name': 'Mehmet Can'},
                    'club': {'id': 14, 'name': 'GS SK'},
                },
                {
                    'id': 13,
                    'event_no': '1',
                    'time': '27.00',
                    'result_status': 'OK',
                    'split_times': None,
                    'athlete': {'id': 504, 'name': 'Zeynep Ak'},
                    'club': {'id': 99, 'name': 'Bursa Yüzme Kulübü'},
                },
                {
                    'id': 14,
                    'event_no': '2',
                    'time': None,
                    'result_status': 'WAITING',
                    'split_times': None,
                    'athlete': {'id': 505, 'name': 'Deniz Kaya'},
                    'club': {'id': 99, 'name': 'Bursa Yüzme Kulübü'},
                },
            ],
        }

        self.store[live_redis.live_meet_version_key(77)] = '3'
        self.store[live_redis.live_global_version_key()] = '3'
        with patch.object(live_redis, 'get_redis_client', side_effect=self._fake_get_client):
            live_redis.set_live_meet_snapshot(77, snapshot, ttl=600)

        with override_settings(DEBUG=True), \
             patch('mobile_api.views_live.get_live_meet_version', return_value=3), \
             patch('mobile_api.views_live.get_live_meet_snapshot', side_effect=lambda lid, expected_version=None: snapshot if expected_version == 3 else None), \
             patch('mobile_api.views_live.CanliYaris.objects') as mock_qs:
            mock_qs.select_related.side_effect = AssertionError('SQLite sorgusu çalışmamalı!')

            # 1) events_only=1
            res_ev = get_live_feed(self.factory.get('/api/v1/live/77/feed/?events_only=1'), 77)
            self.assertEqual(res_ev.status_code, 200)
            self.assertEqual(res_ev['X-Data-Source'], 'redis-snapshot')
            self.assertEqual(res_ev['X-Live-Version'], '3')
            body_ev = __import__('json').loads(res_ev.content)
            self.assertEqual(len(body_ev['events']), 2)
            self.assertEqual(body_ev['data'], [])

            # 2) event_no=1&include_events=0&status=finished
            res_e1 = get_live_feed(self.factory.get('/api/v1/live/77/feed/?event_no=1&include_events=0&status=finished'), 77)
            body_e1 = __import__('json').loads(res_e1.content)
            self.assertEqual(body_e1['events'], [])
            self.assertEqual(len(body_e1['data']), 4)

            # 3) status=pending
            res_pend = get_live_feed(self.factory.get('/api/v1/live/77/feed/?status=pending'), 77)
            body_pend = __import__('json').loads(res_pend.content)
            self.assertEqual([r['id'] for r in body_pend['data']], [14])

            # 4) summary=1&club_id=99 -> ilk 3 + odak kulüp (id=13), split_times=None
            res_sum = get_live_feed(self.factory.get('/api/v1/live/77/feed/?summary=1&club_id=99'), 77)
            body_sum = __import__('json').loads(res_sum.content)
            self.assertEqual([r['id'] for r in body_sum['data']], [10, 11, 12, 13, 14])
            self.assertIsNone(body_sum['data'][0]['split_times'])

            # 5) summary=1&athlete_ids=504
            res_ath = get_live_feed(self.factory.get('/api/v1/live/77/feed/?summary=1&athlete_ids=504'), 77)
            body_ath = __import__('json').loads(res_ath.content)
            self.assertEqual([r['id'] for r in body_ath['data']], [10, 11, 12, 13, 14])

    def test_build_live_meet_snapshot_groups_events_and_sorts_results(self):
        r1 = SimpleNamespace(
            id=1, event_id=10, yaris_no='2', gun=1, tahmini_saat='10:15',
            mesafe=100, stil='Kelebek', cinsiyet='Kadın', seri='1', kulvar=4,
            sira='1', derece='1:02.10', derece_saniye=62.10, giris_derecesi='1:03.00',
            puan=650, baraj='A1', uyari_notu=None, hesaplanan_yas=15, sporcu_yas=15,
            yas_grubu='15', sporcu_id=201, sporcu=SimpleNamespace(id=201, sporcu_adi='Deniz A', dogum_yili=2011),
            kulup_id=5, kulup=SimpleNamespace(id=5, kulup_adi='Enka Spor Kulübü'),
            ara_dereceler={'50m': '29.10'},
        )
        r2 = SimpleNamespace(
            id=2, event_id=10, yaris_no='1', gun=1, tahmini_saat='09:30',
            mesafe=50, stil='Serbest', cinsiyet='Erkek', seri='2', kulvar=3,
            sira='', derece='Bekleniyor', derece_saniye=None, giris_derecesi='25.00',
            puan=0, baraj=None, uyari_notu=None, hesaplanan_yas=16, sporcu_yas=16,
            yas_grubu='16', sporcu_id=202, sporcu=SimpleNamespace(id=202, sporcu_adi='Can B', dogum_yili=2010),
            kulup_id=6, kulup=SimpleNamespace(id=6, kulup_adi='FB SK'),
            ara_dereceler=None,
        )

        class _FakeQS:
            def select_related(self, *args):
                return self

            def only(self, *args):
                return [r1, r2]

        fake_event = SimpleNamespace(
            id=10,
            musabaka_adi='Test Kış Kupası 50m',
            havuz='50m',
            yaris_tarihi_baslangic='2026-12-17',
            yaris_tarihi_bitis='2026-12-18',
            yaris_sonuclari=_FakeQS(),
        )
        fake_live = SimpleNamespace(
            id=88,
            event_id=10,
            event=fake_event,
            musabaka_adi='Test Kış Kupası',
            gosterilen_tarih='2026-12-17',
            tarih='2026-12-17',
            durum='ISLENIYOR',
            barajlar={},
        )

        with patch('mobile_api.views_live._build_baraj_rule_index', return_value={}), \
             patch('mobile_api.views_live.build_athlete_pb_map', return_value={(201, 100, 'fly', 'LC'): ('1:01.50', 6150)}):
            snap = build_live_meet_snapshot(fake_live, version=5)

        self.assertEqual(snap['version'], 5)
        self.assertEqual(snap['live_id'], 88)
        self.assertEqual([e['event_no'] for e in snap['events']], ['1', '2'])
        self.assertTrue(snap['events'][0]['is_pending'])
        self.assertFalse(snap['events'][1]['is_pending'])
        self.assertEqual([d['id'] for d in snap['data']], [2, 1])
        self.assertEqual(snap['data'][1]['pb_time'], '1:01.50')
        self.assertEqual(snap['data'][1]['qualifying_standard'], {'passed': True, 'badge': 'A1'})

    def test_perf_engine_api_bridge_csv_and_redis_hash(self):
        import tempfile
        from pathlib import Path
        from tyf_perf_engine import api_bridge

        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            (out_dir / 'athlete_development.csv').write_text(
                'sporcu_id,dev_score,dev_index_50,dev_percentile,cal1_pred,cal1_ci_low,cal1_ci_high,'
                'dev_se,ci_low,ci_high,reliability_score,reliability_label,rank_eligible,n_races,n_events,'
                'score_b,score_c,level_percentile,level_tier,peer_dev_percentile,latest_quarter,'
                'tier_jumped,tier_change_label,latest_adj_delta_z\n'
                '101,0.55,61.2,80.0,0.6,0.4,0.8,0.1,0.35,0.75,0.9,Yüksek,True,15,4,0.2,0.5,88.0,A,75.0,2026Q1,False,,0.12\n'
                '102,-0.1,48.0,,nan,,,0.2,-0.5,0.3,0.4,Düşük,False,3,1,,,,B,,,,,\n',
                encoding='utf-8',
            )
            (out_dir / 'athlete_quarterly_development.csv').write_text(
                'sporcu_id,quarter,n_races,level_z,best_z,index_50,level_percentile,level_tier,'
                'delta_z,adj_delta_z,cum_delta_z,tier_jumped,tier_change_label\n'
                '101,2026Q1,5,1.2,1.5,72.0,90.0,A,0.2,0.15,0.3,True,B->A\n',
                encoding='utf-8',
            )

            class _FakeHashRedis(_FakeRedisClient):
                def hset(self, key, mapping=None):
                    h = self._store.setdefault(key, {})
                    for fk, fv in (mapping or {}).items():
                        h[fk] = fv
                    return len(mapping or {})

                def hget(self, key, field):
                    h = self._store.get(key)
                    return h.get(field) if isinstance(h, dict) else None

                def hlen(self, key):
                    h = self._store.get(key)
                    return len(h) if isinstance(h, dict) else 0

                def delete(self, *keys):
                    for k in keys:
                        self._store.pop(k, None)
                    return len(keys)

            fake_redis = _FakeHashRedis(self.store, decode_responses=True)
            api_bridge._load_athlete_map.cache_clear()
            api_bridge._load_quarterly_map.cache_clear()

            with patch.object(api_bridge, '_get_redis_client', return_value=fake_redis):
                counts = api_bridge.warm_perf_engine_redis(out_dir)
                self.assertEqual(counts, {'athlete_dev': 2, 'athlete_quarterly': 1})

                with patch.object(api_bridge, '_load_athlete_map', side_effect=AssertionError('CSV tekrar okunmamalı!')), \
                     patch.object(api_bridge, '_load_quarterly_map', side_effect=AssertionError('CSV tekrar okunmamalı!')):
                    a101 = api_bridge.get_athlete_development(101, out_dir=out_dir)
                    a102 = api_bridge.get_athlete_development(102, out_dir=out_dir)
                    q101 = api_bridge.get_athlete_quarterly_trend(101, out_dir=out_dir)
                    missing = api_bridge.get_athlete_development(999999, out_dir=out_dir)

                self.assertTrue(a101['reliability']['rank_eligible'])
                self.assertFalse(a101['coach_summary']['tier_jumped'])
                self.assertFalse(a102['reliability']['rank_eligible'])
                self.assertIsNone(a102['prediction_cal1']['cal1_pred'])
                self.assertEqual(len(q101), 1)
                self.assertTrue(q101[0]['tier_jumped'])
                self.assertIsNone(missing)

    def test_build_live_meet_snapshot_assigns_fallback_event_no_when_empty(self):
        r1 = SimpleNamespace(
            id=11, event_id=20, yaris_no='', gun=1, tahmini_saat='14:30',
            mesafe=50, stil='Serbest', cinsiyet='Kadın', seri='1', kulvar=1,
            sira='', derece='Bekleniyor', derece_saniye=None, giris_derecesi='36.39',
            puan=0, baraj=None, uyari_notu=None, hesaplanan_yas=10, sporcu_yas=10,
            yas_grubu='', sporcu_id=301, sporcu=SimpleNamespace(id=301, sporcu_adi='İrem K', dogum_yili=2016),
            kulup_id=7, kulup=SimpleNamespace(id=7, kulup_adi='Hacettepeliler SK'),
            ara_dereceler=None,
        )
        r2 = SimpleNamespace(
            id=12, event_id=20, yaris_no=None, gun=1, tahmini_saat='14:45',
            mesafe=100, stil='Serbest', cinsiyet='Kadın', seri='1', kulvar=2,
            sira='', derece='Bekleniyor', derece_saniye=None, giris_derecesi='1:18.00',
            puan=0, baraj=None, uyari_notu=None, hesaplanan_yas=10, sporcu_yas=10,
            yas_grubu='', sporcu_id=302, sporcu=SimpleNamespace(id=302, sporcu_adi='Güneş B', dogum_yili=2016),
            kulup_id=8, kulup=SimpleNamespace(id=8, kulup_adi='Vamos SK'),
            ara_dereceler=None,
        )

        class _FakeQS:
            def select_related(self, *args):
                return self

            def only(self, *args):
                return [r1, r2]

        fake_event = SimpleNamespace(
            id=20,
            musabaka_adi='Ankara 10 Yaş 50m',
            havuz='50m',
            yaris_tarihi_baslangic='2026-12-18',
            yaris_tarihi_bitis='2026-12-20',
            yaris_sonuclari=_FakeQS(),
        )
        fake_live = SimpleNamespace(
            id=204,
            event_id=20,
            event=fake_event,
            musabaka_adi='Ankara 10 Yaş',
            gosterilen_tarih='18.12.2026 - 20.12.2026',
            tarih='18.12.2026 - 20.12.2026',
            durum='ISLENIYOR',
            barajlar={},
        )

        with patch('mobile_api.views_live._build_baraj_rule_index', return_value={}), \
             patch('mobile_api.views_live.build_athlete_pb_map', return_value={}):
            snap = build_live_meet_snapshot(fake_live, version=2)

        self.assertEqual([e['event_no'] for e in snap['events']], ['1', '2'])
        self.assertEqual([d['event_no'] for d in snap['data']], ['1', '2'])

    def test_heal_live_meet_records_bumps_redis_version_on_update(self):
        from unittest.mock import MagicMock
        from sonuclar.views import heal_live_meet_records

        fake_event = MagicMock()
        fake_event.yaris_sonuclari.filter.return_value.exists.return_value = True
        fake_event.yaris_sonuclari.filter.return_value.filter.return_value.update.return_value = 0
        fake_event.yaris_sonuclari.filter.return_value.exclude.return_value.exclude.return_value.update.return_value = 0
        fake_event.yaris_sonuclari.filter.return_value.exclude.return_value.update.return_value = 0
        fake_event.yaris_sonuclari.filter.return_value.values.return_value.distinct.return_value = [
            {'mesafe': 50, 'stil': 'Serbest', 'cinsiyet': 'Kadın'}
        ]
        fake_event.yaris_sonuclari.exclude.return_value.exclude.return_value.values_list.return_value.distinct.return_value = []
        fake_event.yaris_sonuclari.filter.return_value.filter.return_value.update.return_value = 25

        with patch('sonuclar.models.CanliYarisDosya.objects') as mock_dosya_qs, \
             patch('sonuclar.models.CanliYaris.objects') as mock_live_qs, \
             patch('sonuclar.live_redis.bump_live_version') as mock_bump:
            mock_dosya_qs.filter.return_value.exclude.return_value.exclude.return_value = []
            mock_dosya_qs.filter.return_value.values_list.return_value = []
            mock_live_qs.filter.return_value.values_list.return_value = [204]

            heal_live_meet_records(fake_event)

            mock_bump.assert_called_once_with(204)


if __name__ == '__main__':
    unittest.main()
