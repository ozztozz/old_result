# -*- coding: utf-8 -*-
import os
import sys
import unittest

# Django setup for standalone unittest execution
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'yuzme_projesi.settings')

import django
django.setup()

from django.test import Client, override_settings
from mobile_api.federasyon_karmasi import (
    KARMA_EVENTS,
    THRESHOLDS_CS,
    calculate_athlete_karma_score,
    calculate_event_points,
    get_region_for_city,
)


class FederasyonKarmasiTests(unittest.TestCase):
    def test_all_tables_monotonically_faster(self):
        self.assertEqual(len(THRESHOLDS_CS), 8)
        for cat, ev_map in THRESHOLDS_CS.items():
            self.assertEqual(len(ev_map), 17, f'{cat} should have 17 events')
            for ev, thresholds in ev_map.items():
                self.assertEqual(len(thresholds), 9, f'{cat} {ev} should have 9 thresholds')
                for i in range(8):
                    self.assertGreater(
                        thresholds[i],
                        thresholds[i + 1],
                        f'{cat} {ev} threshold {i+1}p should be slower than {i+2}p',
                    )

    def test_event_point_calculation(self):
        # 2014 Kadın 50m Serbest: 1p=00:29.72 (2972), 2p=00:29.54 (2954), 9p=00:28.27 (2827)
        res_0 = calculate_event_points(2014, 'Kadın', 50, 'free', 2973)
        self.assertEqual(res_0['points'], 0)
        self.assertEqual(res_0['next_points'], 1)
        self.assertEqual(res_0['diff_to_next_cs'], 1)

        res_1 = calculate_event_points(2014, 'Kadın', 50, 'free', 2972)
        self.assertEqual(res_1['points'], 1)
        self.assertEqual(res_1['next_points'], 2)
        self.assertEqual(res_1['diff_to_next_cs'], 18)

        res_9 = calculate_event_points(2014, 'Kadın', 50, 'free', 2820)
        self.assertEqual(res_9['points'], 9)
        self.assertIsNone(res_9['next_points'])

    def test_max_one_50m_and_one_distance_free_constraint(self):
        # Sporcu 50m Serbest (9p), 50m Kelebek (9p), 800m Serbest (9p), 1500m Serbest (9p), 100m Serbest (6p)
        # Kısıtlar gereği en iyi 3: 1x 50m (9p) + 1x 800/1500m (9p) + 100m Serbest (6p) = 24 puan!
        # Eşitlik bozmada kalan puanlar: [9, 9]
        best_times = {
            (50, 'free'): {'time_cs': 2827},    # 9p (50m)
            (50, 'fly'): {'time_cs': 3008},     # 9p (50m)
            (800, 'free'): {'time_cs': 57514},  # 9p (800/1500)
            (1500, 'free'): {'time_cs': 110733},# 9p (800/1500)
            (100, 'free'): {'time_cs': 6261},   # 6p
        }
        res = calculate_athlete_karma_score(2014, 'Kadın', best_times)
        self.assertTrue(res['eligible'])
        self.assertEqual(res['total_points'], 24)
        self.assertTrue(res['meets_region_min_7'])
        self.assertEqual(len(res['selected_events']), 3)
        self.assertEqual(sum(1 for e in res['selected_events'] if e['distance'] == 50), 1)
        self.assertEqual(
            sum(1 for e in res['selected_events'] if e['stroke'] == 'free' and e['distance'] in (800, 1500)),
            1,
        )
        self.assertEqual(res['tiebreaker_points'], [9, 9])

    def test_region_mapping(self):
        self.assertEqual(get_region_for_city('İstanbul'), 1)
        self.assertEqual(get_region_for_city('BURSA'), 2)
        self.assertEqual(get_region_for_city('İzmir'), 3)
        self.assertEqual(get_region_for_city('Afyon'), 3)
        self.assertEqual(get_region_for_city('Ankara'), 4)
        self.assertEqual(get_region_for_city('Antalya'), 5)
        self.assertEqual(get_region_for_city('Kıbrıs (KKTC)'), 5)
        self.assertEqual(get_region_for_city('Trabzon'), 6)
        self.assertEqual(get_region_for_city('Kastamonu'), 6)

    def test_api_endpoints(self):
        client = Client()
        with override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}):
            resp = client.get('/api/v1/federasyon-karmasi/rankings/?birth_year=2014&gender=Kad%C4%B1n&mode=simulation&limit=5')
            self.assertEqual(resp.status_code, 200)
            data = resp.json()['data']
            self.assertEqual(data['birth_year'], 2014)
            self.assertEqual(data['turkey_quota'], 16)
            self.assertEqual(len(data['thresholds']), 17)
            if data['entries']:
                aid = data['entries'][0]['athlete_id']
                resp2 = client.get(f'/api/v1/federasyon-karmasi/athlete/{aid}/?mode=simulation')
                self.assertEqual(resp2.status_code, 200)
                d2 = resp2.json()['data']
                self.assertTrue(d2['eligible'])
                self.assertGreaterEqual(d2['total_points'], 1)
                self.assertLessEqual(len(d2['selected_events']), 3)


if __name__ == '__main__':
    unittest.main()
