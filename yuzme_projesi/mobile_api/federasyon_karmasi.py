# -*- coding: utf-8 -*-
"""
2027 TYF Federasyon Karması (13-16 Yaş) Puanlama ve Takım Seçilme Motoru.

Kaynak: 2027-FEDERASYON-KARMASI-13-16-YAS-TAKIM-SECILME-KRITERLERI-Revize-07-12-2026.pdf
"""
from itertools import combinations
from typing import Any, Dict, List, Optional, Tuple

from django.db.models import Q

from sonuclar.models import Event, Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu
from sonuclar.sqlite_tr import normalize_il_adi, tr_fold

from .utils import map_stroke, seconds_to_cs


# Seçme müsabaka tarih pencereleri (17-20 Aralık 2026 ve 14-17 Nisan 2027)
SELECTION_MEET_WINDOWS = (
    ('2026-12-17', '2026-12-20'),
    ('2027-04-14', '2027-04-17'),
)

# 17 Standart Uzun Kulvar (50m) Branşı
KARMA_EVENTS: List[Tuple[int, str, str]] = [
    (50, 'free', '50 m Serbest'),
    (100, 'free', '100 m Serbest'),
    (200, 'free', '200 m Serbest'),
    (400, 'free', '400 m Serbest'),
    (800, 'free', '800 m Serbest'),
    (1500, 'free', '1500 m Serbest'),
    (50, 'back', '50 m Sırtüstü'),
    (100, 'back', '100 m Sırtüstü'),
    (200, 'back', '200 m Sırtüstü'),
    (50, 'breast', '50 m Kurbağalama'),
    (100, 'breast', '100 m Kurbağalama'),
    (200, 'breast', '200 m Kurbağalama'),
    (50, 'fly', '50 m Kelebek'),
    (100, 'fly', '100 m Kelebek'),
    (200, 'fly', '200 m Kelebek'),
    (200, 'medley', '200 m Karışık'),
    (400, 'medley', '400 m Karışık'),
]

EVENT_KEY_TO_LABEL: Dict[Tuple[int, str], str] = {
    (d, s): lbl for d, s, lbl in KARMA_EVENTS
}

# Yaş grupları ve kontenjanlar: birth_year -> config
AGE_GROUP_CONFIG: Dict[int, Dict[str, Any]] = {
    2014: {
        'age_label': '13 Yaş',
        'turkey_quota': {'Kadın': 16, 'Erkek': 16},
        'region_quota': {
            1: {'Kadın': 6, 'Erkek': 6},
            2: {'Kadın': 3, 'Erkek': 3},
            3: {'Kadın': 3, 'Erkek': 3},
            4: {'Kadın': 3, 'Erkek': 3},
            5: {'Kadın': 3, 'Erkek': 3},
            6: {'Kadın': 3, 'Erkek': 3},
        },
    },
    2013: {
        'age_label': '14 Yaş',
        'turkey_quota': {'Kadın': 8, 'Erkek': 8},
        'region_quota': {
            1: {'Kadın': 4, 'Erkek': 4},
            2: {'Kadın': 2, 'Erkek': 2},
            3: {'Kadın': 2, 'Erkek': 2},
            4: {'Kadın': 2, 'Erkek': 2},
            5: {'Kadın': 2, 'Erkek': 2},
            6: {'Kadın': 2, 'Erkek': 2},
        },
    },
    2012: {
        'age_label': '15 Yaş',
        'turkey_quota': {'Kadın': 4, 'Erkek': 4},
        'region_quota': {
            1: {'Kadın': 2, 'Erkek': 2},
            2: {'Kadın': 1, 'Erkek': 1},
            3: {'Kadın': 1, 'Erkek': 1},
            4: {'Kadın': 1, 'Erkek': 1},
            5: {'Kadın': 1, 'Erkek': 1},
            6: {'Kadın': 1, 'Erkek': 1},
        },
    },
    2011: {
        'age_label': '16 Yaş',
        'turkey_quota': {'Kadın': 4, 'Erkek': 4},
        'region_quota': {
            1: {'Kadın': 2, 'Erkek': 2},
            2: {'Kadın': 1, 'Erkek': 1},
            3: {'Kadın': 1, 'Erkek': 1},
            4: {'Kadın': 1, 'Erkek': 1},
            5: {'Kadın': 1, 'Erkek': 1},
            6: {'Kadın': 1, 'Erkek': 1},
        },
    },
}

# 6 Bölge İlleri (Sayfa 3, 7, 11)
REGION_CITIES: Dict[int, Tuple[str, ...]] = {
    1: ('İstanbul',),
    2: (
        'Balıkesir', 'Bilecik', 'Bursa', 'Çanakkale', 'Edirne',
        'Kırklareli', 'Kocaeli', 'Sakarya', 'Tekirdağ', 'Yalova',
    ),
    3: (
        'Afyonkarahisar', 'Afyon', 'Aydın', 'Denizli', 'İzmir',
        'Kütahya', 'Manisa', 'Muğla', 'Uşak',
    ),
    4: (
        'Aksaray', 'Ankara', 'Bingöl', 'Çankırı', 'Elazığ', 'Eskişehir',
        'Karaman', 'Kayseri', 'Kırıkkale', 'Kırşehir', 'Konya', 'Malatya',
        'Muş', 'Nevşehir', 'Niğde', 'Sivas', 'Tunceli', 'Yozgat',
    ),
    5: (
        'Adana', 'Adıyaman', 'Antalya', 'Batman', 'Bitlis', 'Burdur',
        'Diyarbakır', 'Gaziantep', 'Hakkari', 'Hatay', 'Isparta',
        'Kahramanmaraş', 'Kilis', 'Mardin', 'Mersin', 'Osmaniye',
        'Siirt', 'Şanlıurfa', 'Şırnak', 'Van', 'Kıbrıs (KKTC)', 'Kıbrıs', 'KKTC',
    ),
    6: (
        'Ağrı', 'Amasya', 'Ardahan', 'Artvin', 'Bartın', 'Bayburt', 'Bolu',
        'Çorum', 'Düzce', 'Erzincan', 'Erzurum', 'Giresun', 'Gümüşhane',
        'Iğdır', 'Karabük', 'Kars', 'Kastamonu', 'Ordu', 'Rize', 'Samsun',
        'Sinop', 'Tokat', 'Trabzon', 'Zonguldak',
    ),
}

_FOLDED_CITY_TO_REGION: Dict[str, int] = {}
for _reg_id, _cities in REGION_CITIES.items():
    for _c in _cities:
        _FOLDED_CITY_TO_REGION[tr_fold(_c)] = _reg_id


def get_region_for_city(raw_city: Optional[str]) -> Optional[int]:
    """İl adından 1..6. Bölge numarasını döner."""
    if not raw_city:
        return None
    norm = normalize_il_adi(raw_city)
    folded = tr_fold(norm or raw_city)
    if folded in _FOLDED_CITY_TO_REGION:
        return _FOLDED_CITY_TO_REGION[folded]
    if 'kibris' in folded or 'kktc' in folded:
        return 5
    if 'afyon' in folded:
        return 3
    return None


def normalize_gender_label(raw_gender: Optional[str]) -> Optional[str]:
    gl = tr_fold(raw_gender or '').strip()
    if gl in ('kadin', 'k', 'bayan', 'kiz', 'f', 'female', 'women', 'girl'):
        return 'Kadın'
    if gl in ('erkek', 'e', 'm', 'male', 'men', 'boy'):
        return 'Erkek'
    return None


def _t(s: str) -> int:
    cs = seconds_to_cs(s)
    if cs is None:
        raise ValueError(f'Geçersiz baraj süresi: {s}')
    return cs


# (birth_year, gender) -> {(dist, stroke_key): [1p, 2p, 3p, 4p, 5p, 6p, 7p, 8p, 9p]}
RAW_THRESHOLDS: Dict[Tuple[int, str], Dict[Tuple[int, str], Tuple[str, ...]]] = {
    (2014, 'Kadın'): {
        (50, 'free'):    ('00:29.72', '00:29.54', '00:29.36', '00:29.18', '00:29.00', '00:28.81', '00:28.63', '00:28.45', '00:28.27'),
        (100, 'free'):   ('01:04.86', '01:04.41', '01:03.96', '01:03.51', '01:03.06', '01:02.61', '01:02.16', '01:01.71', '01:01.26'),
        (200, 'free'):   ('02:20.88', '02:19.89', '02:18.89', '02:17.90', '02:16.91', '02:15.91', '02:14.92', '02:13.92', '02:12.93'),
        (400, 'free'):   ('04:53.06', '04:51.07', '04:49.08', '04:47.08', '04:45.09', '04:43.10', '04:41.11', '04:39.11', '04:37.12'),
        (800, 'free'):   ('10:13.12', '10:08.37', '10:03.63', '09:58.88', '09:54.13', '09:49.38', '09:44.64', '09:39.89', '09:35.14'),
        (1500, 'free'):  ('19:32.07', '19:23.98', '19:15.89', '19:07.79', '18:59.70', '18:51.61', '18:43.52', '18:35.42', '18:27.33'),
        (50, 'back'):    ('00:34.30', '00:34.03', '00:33.76', '00:33.49', '00:33.22', '00:32.95', '00:32.68', '00:32.41', '00:32.14'),
        (100, 'back'):   ('01:14.36', '01:13.67', '01:12.98', '01:12.29', '01:11.60', '01:10.90', '01:10.21', '01:09.52', '01:08.83'),
        (200, 'back'):   ('02:37.32', '02:36.28', '02:35.24', '02:34.19', '02:33.15', '02:32.11', '02:31.07', '02:30.02', '02:28.98'),
        (50, 'breast'):  ('00:38.17', '00:37.91', '00:37.66', '00:37.40', '00:37.15', '00:36.89', '00:36.63', '00:36.38', '00:36.12'),
        (100, 'breast'): ('01:23.29', '01:22.71', '01:22.12', '01:21.54', '01:20.95', '01:20.37', '01:19.78', '01:19.20', '01:18.61'),
        (200, 'breast'): ('02:59.36', '02:58.12', '02:56.87', '02:55.63', '02:54.38', '02:53.14', '02:51.89', '02:50.65', '02:49.40'),
        (50, 'fly'):     ('00:32.01', '00:31.77', '00:31.53', '00:31.29', '00:31.05', '00:30.80', '00:30.56', '00:30.32', '00:30.08'),
        (100, 'fly'):    ('01:11.73', '01:11.11', '01:10.50', '01:09.88', '01:09.26', '01:08.64', '01:08.03', '01:07.41', '01:06.79'),
        (200, 'fly'):    ('02:42.75', '02:40.88', '02:39.02', '02:37.15', '02:35.28', '02:33.41', '02:31.55', '02:29.68', '02:27.81'),
        (200, 'medley'): ('02:39.78', '02:38.85', '02:37.91', '02:36.98', '02:36.05', '02:35.11', '02:34.18', '02:33.24', '02:32.31'),
        (400, 'medley'): ('05:41.12', '05:39.05', '05:36.98', '05:34.91', '05:32.84', '05:30.76', '05:28.69', '05:26.62', '05:24.55'),
    },
    (2014, 'Erkek'): {
        (50, 'free'):    ('00:28.63', '00:28.41', '00:28.20', '00:27.98', '00:27.76', '00:27.54', '00:27.33', '00:27.11', '00:26.89'),
        (100, 'free'):   ('01:02.70', '01:02.13', '01:01.56', '01:00.99', '01:00.42', '00:59.85', '00:59.28', '00:58.71', '00:58.14'),
        (200, 'free'):   ('02:16.52', '02:15.35', '02:14.18', '02:13.01', '02:11.85', '02:10.68', '02:09.51', '02:08.34', '02:07.17'),
        (400, 'free'):   ('04:44.08', '04:41.97', '04:39.86', '04:37.75', '04:35.64', '04:33.52', '04:31.41', '04:29.30', '04:27.19'),
        (800, 'free'):   ('09:48.47', '09:43.42', '09:38.37', '09:33.32', '09:28.27', '09:23.21', '09:18.16', '09:13.11', '09:08.06'),
        (1500, 'free'):  ('18:43.44', '18:34.00', '18:24.57', '18:15.13', '18:05.69', '17:56.25', '17:46.82', '17:37.38', '17:27.94'),
        (50, 'back'):    ('00:33.69', '00:33.38', '00:33.06', '00:32.75', '00:32.44', '00:32.12', '00:31.81', '00:31.49', '00:31.18'),
        (100, 'back'):   ('01:12.61', '01:11.90', '01:11.20', '01:10.49', '01:09.79', '01:09.08', '01:08.37', '01:07.67', '01:06.96'),
        (200, 'back'):   ('02:36.67', '02:34.93', '02:33.19', '02:31.45', '02:29.72', '02:27.98', '02:26.24', '02:24.50', '02:22.76'),
        (50, 'breast'):  ('00:36.92', '00:36.53', '00:36.15', '00:35.76', '00:35.38', '00:34.99', '00:34.60', '00:34.22', '00:33.83'),
        (100, 'breast'): ('01:21.79', '01:20.91', '01:20.03', '01:19.14', '01:18.26', '01:17.38', '01:16.50', '01:15.61', '01:14.73'),
        (200, 'breast'): ('02:57.21', '02:55.05', '02:52.88', '02:50.72', '02:48.55', '02:46.39', '02:44.22', '02:42.06', '02:39.89'),
        (50, 'fly'):     ('00:31.06', '00:30.77', '00:30.48', '00:30.19', '00:29.91', '00:29.62', '00:29.33', '00:29.04', '00:28.75'),
        (100, 'fly'):    ('01:09.95', '01:09.20', '01:08.46', '01:07.71', '01:06.97', '01:06.22', '01:05.47', '01:04.73', '01:03.98'),
        (200, 'fly'):    ('02:37.13', '02:35.14', '02:33.15', '02:31.16', '02:29.17', '02:27.18', '02:25.19', '02:23.20', '02:21.21'),
        (200, 'medley'): ('02:35.15', '02:33.81', '02:32.47', '02:31.13', '02:29.79', '02:28.45', '02:27.11', '02:25.77', '02:24.43'),
        (400, 'medley'): ('05:29.49', '05:26.88', '05:24.27', '05:21.66', '05:19.06', '05:16.45', '05:13.84', '05:11.23', '05:08.62'),
    },
    (2013, 'Kadın'): {
        (50, 'free'):    ('00:29.23', '00:29.08', '00:28.94', '00:28.79', '00:28.65', '00:28.50', '00:28.35', '00:28.21', '00:28.06'),
        (100, 'free'):   ('01:03.25', '01:02.91', '01:02.56', '01:02.22', '01:01.88', '01:01.53', '01:01.19', '01:00.84', '01:00.50'),
        (200, 'free'):   ('02:16.22', '02:15.45', '02:14.68', '02:13.91', '02:13.15', '02:12.38', '02:11.61', '02:10.84', '02:10.07'),
        (400, 'free'):   ('04:45.67', '04:44.21', '04:42.76', '04:41.30', '04:39.85', '04:38.39', '04:36.93', '04:35.48', '04:34.02'),
        (800, 'free'):   ('09:52.85', '09:48.72', '09:44.59', '09:40.46', '09:36.34', '09:32.21', '09:28.08', '09:23.95', '09:19.82'),
        (1500, 'free'):  ('19:03.01', '18:55.21', '18:47.41', '18:39.61', '18:31.81', '18:24.01', '18:16.21', '18:08.41', '18:00.61'),
        (50, 'back'):    ('00:33.48', '00:33.23', '00:32.97', '00:32.72', '00:32.46', '00:32.21', '00:31.95', '00:31.70', '00:31.44'),
        (100, 'back'):   ('01:12.58', '01:11.94', '01:11.31', '01:10.67', '01:10.04', '01:09.40', '01:08.76', '01:08.13', '01:07.49'),
        (200, 'back'):   ('02:32.16', '02:31.46', '02:30.76', '02:30.05', '02:29.35', '02:28.65', '02:27.95', '02:27.24', '02:26.54'),
        (50, 'breast'):  ('00:36.95', '00:36.74', '00:36.52', '00:36.31', '00:36.10', '00:35.88', '00:35.67', '00:35.45', '00:35.24'),
        (100, 'breast'): ('01:20.64', '01:20.17', '01:19.70', '01:19.23', '01:18.77', '01:18.30', '01:17.83', '01:17.36', '01:16.89'),
        (200, 'breast'): ('02:52.19', '02:51.47', '02:50.76', '02:50.04', '02:49.33', '02:48.61', '02:47.89', '02:47.18', '02:46.46'),
        (50, 'fly'):     ('00:31.24', '00:31.06', '00:30.87', '00:30.69', '00:30.51', '00:30.32', '00:30.14', '00:29.95', '00:29.77'),
        (100, 'fly'):    ('01:08.86', '01:08.46', '01:08.06', '01:07.66', '01:07.26', '01:06.85', '01:06.45', '01:06.05', '01:05.65'),
        (200, 'fly'):    ('02:33.78', '02:32.78', '02:31.78', '02:30.77', '02:29.77', '02:28.77', '02:27.77', '02:26.76', '02:25.76'),
        (200, 'medley'): ('02:35.88', '02:35.15', '02:34.43', '02:33.70', '02:32.97', '02:32.24', '02:31.52', '02:30.79', '02:30.06'),
        (400, 'medley'): ('05:30.02', '05:28.54', '05:27.05', '05:25.57', '05:24.08', '05:22.60', '05:21.11', '05:19.63', '05:18.14'),
    },
    (2013, 'Erkek'): {
        (50, 'free'):    ('00:27.55', '00:27.34', '00:27.14', '00:26.93', '00:26.72', '00:26.51', '00:26.31', '00:26.10', '00:25.89'),
        (100, 'free'):   ('01:00.30', '00:59.78', '00:59.26', '00:58.74', '00:58.22', '00:57.70', '00:57.18', '00:56.66', '00:56.14'),
        (200, 'free'):   ('02:11.23', '02:10.12', '02:09.02', '02:07.91', '02:06.80', '02:05.69', '02:04.59', '02:03.48', '02:02.37'),
        (400, 'free'):   ('04:35.06', '04:33.06', '04:31.06', '04:29.05', '04:27.05', '04:25.05', '04:23.05', '04:21.04', '04:19.04'),
        (800, 'free'):   ('09:25.12', '09:20.65', '09:16.17', '09:11.70', '09:07.22', '09:02.75', '08:58.27', '08:53.80', '08:49.32'),
        (1500, 'free'):  ('18:07.78', '17:58.62', '17:49.45', '17:40.29', '17:31.12', '17:21.96', '17:12.79', '17:03.63', '16:54.46'),
        (50, 'back'):    ('00:31.72', '00:31.51', '00:31.29', '00:31.08', '00:30.87', '00:30.65', '00:30.44', '00:30.22', '00:30.01'),
        (100, 'back'):   ('01:08.37', '01:07.88', '01:07.39', '01:06.90', '01:06.41', '01:05.92', '01:05.43', '01:04.94', '01:04.45'),
        (200, 'back'):   ('02:27.38', '02:26.28', '02:25.18', '02:24.08', '02:22.98', '02:21.87', '02:20.77', '02:19.67', '02:18.57'),
        (50, 'breast'):  ('00:34.78', '00:34.45', '00:34.12', '00:33.78', '00:33.45', '00:33.12', '00:32.79', '00:32.45', '00:32.12'),
        (100, 'breast'): ('01:16.46', '01:15.78', '01:15.11', '01:14.43', '01:13.76', '01:13.08', '01:12.40', '01:11.73', '01:11.05'),
        (200, 'breast'): ('02:44.27', '02:42.93', '02:41.60', '02:40.26', '02:38.92', '02:37.58', '02:36.25', '02:34.91', '02:33.57'),
        (50, 'fly'):     ('00:29.69', '00:29.43', '00:29.17', '00:28.91', '00:28.66', '00:28.40', '00:28.14', '00:27.88', '00:27.62'),
        (100, 'fly'):    ('01:06.38', '01:05.75', '01:05.13', '01:04.50', '01:03.88', '01:03.25', '01:02.62', '01:02.00', '01:01.37'),
        (200, 'fly'):    ('02:25.66', '02:24.33', '02:23.00', '02:21.66', '02:20.33', '02:19.00', '02:17.67', '02:16.33', '02:15.00'),
        (200, 'medley'): ('02:28.10', '02:26.96', '02:25.82', '02:24.68', '02:23.54', '02:22.39', '02:21.25', '02:20.11', '02:18.97'),
        (400, 'medley'): ('05:14.40', '05:12.18', '05:09.97', '05:07.75', '05:05.54', '05:03.32', '05:01.10', '04:58.89', '04:56.67'),
    },
    (2012, 'Kadın'): {
        (50, 'free'):    ('00:28.74', '00:28.59', '00:28.43', '00:28.28', '00:28.13', '00:27.97', '00:27.82', '00:27.66', '00:27.51'),
        (100, 'free'):   ('01:01.64', '01:01.35', '01:01.07', '01:00.78', '01:00.49', '01:00.20', '00:59.92', '00:59.63', '00:59.34'),
        (200, 'free'):   ('02:13.89', '02:13.09', '02:12.29', '02:11.49', '02:10.69', '02:09.88', '02:09.08', '02:08.28', '02:07.48'),
        (400, 'free'):   ('04:38.29', '04:37.22', '04:36.16', '04:35.09', '04:34.03', '04:32.96', '04:31.89', '04:30.83', '04:29.76'),
        (800, 'free'):   ('09:37.65', '09:34.76', '09:31.86', '09:28.97', '09:26.08', '09:23.18', '09:20.29', '09:17.39', '09:14.50'),
        (1500, 'free'):  ('18:33.95', '18:28.39', '18:22.83', '18:17.27', '18:11.72', '18:06.16', '18:00.60', '17:55.04', '17:49.48'),
        (50, 'back'):    ('00:32.93', '00:32.67', '00:32.41', '00:32.15', '00:31.89', '00:31.63', '00:31.37', '00:31.11', '00:30.85'),
        (100, 'back'):   ('01:10.79', '01:10.23', '01:09.67', '01:09.10', '01:08.54', '01:07.98', '01:07.42', '01:06.85', '01:06.29'),
        (200, 'back'):   ('02:30.87', '02:29.91', '02:28.95', '02:27.98', '02:27.02', '02:26.06', '02:25.10', '02:24.13', '02:23.17'),
        (50, 'breast'):  ('00:36.05', '00:35.83', '00:35.61', '00:35.39', '00:35.17', '00:34.95', '00:34.73', '00:34.51', '00:34.29'),
        (100, 'breast'): ('01:18.66', '01:18.17', '01:17.68', '01:17.19', '01:16.71', '01:16.22', '01:15.73', '01:15.24', '01:14.75'),
        (200, 'breast'): ('02:49.32', '02:48.44', '02:47.56', '02:46.68', '02:45.81', '02:44.93', '02:44.05', '02:43.17', '02:42.29'),
        (50, 'fly'):     ('00:30.73', '00:30.55', '00:30.37', '00:30.19', '00:30.01', '00:29.82', '00:29.64', '00:29.46', '00:29.28'),
        (100, 'fly'):    ('01:07.71', '01:07.29', '01:06.87', '01:06.45', '01:06.04', '01:05.62', '01:05.20', '01:04.78', '01:04.36'),
        (200, 'fly'):    ('02:31.22', '02:30.18', '02:29.13', '02:28.09', '02:27.04', '02:26.00', '02:24.95', '02:23.91', '02:22.86'),
        (200, 'medley'): ('02:31.98', '02:31.35', '02:30.71', '02:30.08', '02:29.44', '02:28.81', '02:28.17', '02:27.54', '02:26.90'),
        (400, 'medley'): ('05:21.70', '05:20.40', '05:19.10', '05:17.80', '05:16.50', '05:15.20', '05:13.90', '05:12.60', '05:11.30'),
    },
    (2012, 'Erkek'): {
        (50, 'free'):    ('00:26.24', '00:26.05', '00:25.86', '00:25.67', '00:25.49', '00:25.30', '00:25.11', '00:24.92', '00:24.73'),
        (100, 'free'):   ('00:56.95', '00:56.58', '00:56.22', '00:55.85', '00:55.48', '00:55.11', '00:54.75', '00:54.38', '00:54.01'),
        (200, 'free'):   ('02:04.88', '02:04.05', '02:03.23', '02:02.40', '02:01.58', '02:00.75', '01:59.92', '01:59.10', '01:58.27'),
        (400, 'free'):   ('04:19.28', '04:18.07', '04:16.85', '04:15.64', '04:14.42', '04:13.21', '04:11.99', '04:10.78', '04:09.56'),
        (800, 'free'):   ('09:06.44', '09:02.20', '08:57.96', '08:53.71', '08:49.47', '08:45.23', '08:40.99', '08:36.74', '08:32.50'),
        (1500, 'free'):  ('17:14.28', '17:07.04', '16:59.81', '16:52.57', '16:45.33', '16:38.09', '16:30.86', '16:23.62', '16:16.38'),
        (50, 'back'):    ('00:30.49', '00:30.24', '00:29.99', '00:29.74', '00:29.50', '00:29.25', '00:29.00', '00:28.75', '00:28.50'),
        (100, 'back'):   ('01:05.72', '01:05.18', '01:04.65', '01:04.11', '01:03.57', '01:03.03', '01:02.50', '01:01.96', '01:01.42'),
        (200, 'back'):   ('02:20.42', '02:19.43', '02:18.45', '02:17.46', '02:16.47', '02:15.48', '02:14.50', '02:13.51', '02:12.52'),
        (50, 'breast'):  ('00:32.90', '00:32.64', '00:32.38', '00:32.12', '00:31.86', '00:31.59', '00:31.33', '00:31.07', '00:30.81'),
        (100, 'breast'): ('01:12.90', '01:12.26', '01:11.61', '01:10.97', '01:10.32', '01:09.68', '01:09.03', '01:08.39', '01:07.74'),
        (200, 'breast'): ('02:35.22', '02:34.13', '02:33.04', '02:31.95', '02:30.86', '02:29.77', '02:28.68', '02:27.59', '02:26.50'),
        (50, 'fly'):     ('00:28.09', '00:27.88', '00:27.68', '00:27.47', '00:27.27', '00:27.06', '00:26.85', '00:26.65', '00:26.44'),
        (100, 'fly'):    ('01:01.78', '01:01.36', '01:00.94', '01:00.52', '01:00.11', '00:59.69', '00:59.27', '00:58.85', '00:58.43'),
        (200, 'fly'):    ('02:17.63', '02:16.59', '02:15.55', '02:14.50', '02:13.46', '02:12.42', '02:11.38', '02:10.33', '02:09.29'),
        (200, 'medley'): ('02:21.05', '02:19.97', '02:18.88', '02:17.80', '02:16.71', '02:15.63', '02:14.54', '02:13.46', '02:12.37'),
        (400, 'medley'): ('04:59.31', '04:57.31', '04:55.31', '04:53.31', '04:51.31', '04:49.31', '04:47.31', '04:45.31', '04:43.31'),
    },
    (2011, 'Kadın'): {
        (50, 'free'):    ('00:28.24', '00:28.02', '00:27.80', '00:27.58', '00:27.36', '00:27.14', '00:26.91', '00:26.69', '00:26.47'),
        (100, 'free'):   ('01:01.10', '01:00.64', '01:00.18', '00:59.71', '00:59.25', '00:58.79', '00:58.33', '00:57.87', '00:57.41'),
        (200, 'free'):   ('02:12.73', '02:11.75', '02:10.77', '02:09.79', '02:08.81', '02:07.83', '02:06.85', '02:05.87', '02:04.89'),
        (400, 'free'):   ('04:35.82', '04:34.13', '04:32.43', '04:30.74', '04:29.05', '04:27.36', '04:25.66', '04:23.97', '04:22.28'),
        (800, 'free'):   ('09:22.45', '09:19.13', '09:15.82', '09:12.50', '09:09.18', '09:05.86', '09:02.55', '08:59.23', '08:55.91'),
        (1500, 'free'):  ('17:55.20', '17:48.64', '17:42.07', '17:35.51', '17:28.95', '17:22.39', '17:15.82', '17:09.26', '17:02.70'),
        (50, 'back'):    ('00:32.65', '00:32.35', '00:32.04', '00:31.74', '00:31.44', '00:31.13', '00:30.83', '00:30.52', '00:30.22'),
        (100, 'back'):   ('01:09.60', '01:08.97', '01:08.34', '01:07.72', '01:07.09', '01:06.46', '01:05.83', '01:05.20', '01:04.57'),
        (200, 'back'):   ('02:29.58', '02:28.37', '02:27.16', '02:25.95', '02:24.74', '02:23.53', '02:22.31', '02:21.10', '02:19.89'),
        (50, 'breast'):  ('00:35.74', '00:35.42', '00:35.09', '00:34.77', '00:34.45', '00:34.12', '00:33.80', '00:33.47', '00:33.15'),
        (100, 'breast'): ('01:17.34', '01:16.68', '01:16.03', '01:15.37', '01:14.72', '01:14.06', '01:13.41', '01:12.75', '01:12.10'),
        (200, 'breast'): ('02:46.45', '02:45.06', '02:43.66', '02:42.27', '02:40.87', '02:39.48', '02:38.08', '02:36.69', '02:35.29'),
        (50, 'fly'):     ('00:30.48', '00:30.19', '00:29.90', '00:29.61', '00:29.32', '00:29.03', '00:28.74', '00:28.45', '00:28.16'),
        (100, 'fly'):    ('01:07.13', '01:06.53', '01:05.93', '01:05.33', '01:04.73', '01:04.13', '01:03.53', '01:02.93', '01:02.33'),
        (200, 'fly'):    ('02:28.65', '02:27.34', '02:26.02', '02:24.71', '02:23.40', '02:22.09', '02:20.77', '02:19.46', '02:18.15'),
        (200, 'medley'): ('02:30.68', '02:29.47', '02:28.26', '02:27.06', '02:25.85', '02:24.64', '02:23.43', '02:22.22', '02:21.01'),
        (400, 'medley'): ('05:18.93', '05:16.40', '05:13.86', '05:11.33', '05:08.80', '05:06.26', '05:03.73', '05:01.19', '04:58.66'),
    },
    (2011, 'Erkek'): {
        (50, 'free'):    ('00:25.38', '00:25.15', '00:24.92', '00:24.69', '00:24.46', '00:24.23', '00:23.99', '00:23.76', '00:23.53'),
        (100, 'free'):   ('00:56.00', '00:55.48', '00:54.96', '00:54.44', '00:53.92', '00:53.40', '00:52.87', '00:52.35', '00:51.83'),
        (200, 'free'):   ('02:03.82', '02:02.61', '02:01.40', '02:00.19', '01:58.98', '01:57.77', '01:56.56', '01:55.35', '01:54.14'),
        (400, 'free'):   ('04:10.26', '04:08.80', '04:07.33', '04:05.87', '04:04.40', '04:02.94', '04:01.47', '04:00.01', '03:58.54'),
        (800, 'free'):   ('08:38.41', '08:35.57', '08:32.74', '08:29.90', '08:27.06', '08:24.23', '08:21.39', '08:18.56', '08:15.72'),
        (1500, 'free'):  ('16:29.70', '16:24.09', '16:18.49', '16:12.88', '16:07.27', '16:01.66', '15:56.06', '15:50.45', '15:44.84'),
        (50, 'back'):    ('00:29.51', '00:29.20', '00:28.89', '00:28.58', '00:28.27', '00:27.96', '00:27.65', '00:27.34', '00:27.03'),
        (100, 'back'):   ('01:03.60', '01:02.90', '01:02.20', '01:01.50', '01:00.80', '01:00.10', '00:59.39', '00:58.69', '00:57.99'),
        (200, 'back'):   ('02:18.10', '02:16.65', '02:15.21', '02:13.76', '02:12.32', '02:10.87', '02:09.43', '02:07.98', '02:06.54'),
        (50, 'breast'):  ('00:32.10', '00:31.76', '00:31.42', '00:31.09', '00:30.75', '00:30.41', '00:30.07', '00:29.73', '00:29.39'),
        (100, 'breast'): ('01:10.53', '01:09.78', '01:09.04', '01:08.29', '01:07.54', '01:06.80', '01:06.05', '01:05.31', '01:04.56'),
        (200, 'breast'): ('02:32.63', '02:31.10', '02:29.58', '02:28.05', '02:26.52', '02:25.00', '02:23.47', '02:21.95', '02:20.42'),
        (50, 'fly'):     ('00:27.41', '00:27.12', '00:26.84', '00:26.55', '00:26.26', '00:25.97', '00:25.69', '00:25.40', '00:25.11'),
        (100, 'fly'):    ('01:00.76', '01:00.12', '00:59.48', '00:58.85', '00:58.21', '00:57.57', '00:56.93', '00:56.29', '00:55.65'),
        (200, 'fly'):    ('02:16.48', '02:15.02', '02:13.56', '02:12.10', '02:10.64', '02:09.18', '02:07.71', '02:06.25', '02:04.79'),
        (200, 'medley'): ('02:18.70', '02:17.24', '02:15.78', '02:14.33', '02:12.87', '02:11.41', '02:09.95', '02:08.49', '02:07.03'),
        (400, 'medley'): ('04:56.79', '04:53.68', '04:50.57', '04:47.47', '04:44.36', '04:41.25', '04:38.14', '04:35.03', '04:31.92'),
    },
}

THRESHOLDS_CS: Dict[Tuple[int, str], Dict[Tuple[int, str], Tuple[int, ...]]] = {
    cat: {
        ev: tuple(_t(s) for s in times)
        for ev, times in ev_map.items()
    }
    for cat, ev_map in RAW_THRESHOLDS.items()
}


def format_cs(cs: Optional[int]) -> str:
    if cs is None or cs <= 0:
        return '-'
    mins = cs // 6000
    rem = cs % 6000
    secs = rem // 100
    hund = rem % 100
    return f'{mins:02d}:{secs:02d}.{hund:02d}' if mins > 0 else f'00:{secs:02d}.{hund:02d}'


def calculate_event_points(
    birth_year: int,
    gender: str,
    distance: int,
    stroke: str,
    time_cs: int,
) -> Dict[str, Any]:
    """Tek bir branş derecesi için 0-9 puanı ve bir üst puan barajı farkını hesaplar."""
    cat_map = THRESHOLDS_CS.get((birth_year, gender), {})
    thresholds = cat_map.get((distance, stroke))
    if not thresholds or time_cs <= 0:
        return {'points': 0, 'next_points': None, 'next_target_cs': None, 'diff_to_next_cs': None}

    pts = 0
    for idx, t_cs in enumerate(thresholds, start=1):
        if time_cs <= t_cs:
            pts = idx

    if pts < 9:
        next_pts = pts + 1
        next_cs = thresholds[pts]  # index pts is (pts+1) puan threshold
        diff_cs = time_cs - next_cs
    else:
        next_pts = None
        next_cs = None
        diff_cs = None

    return {
        'points': pts,
        'next_points': next_pts,
        'next_target_cs': next_cs,
        'diff_to_next_cs': diff_cs,
    }


def _is_valid_karma_combo(combo: Tuple[Dict[str, Any], ...]) -> bool:
    """
    Madde 4 & 5:
    - En fazla 1 adet 50 metrelik mesafe
    - 800m Serbest ve 1500m Serbest mesafelerinden en fazla 1 adet
    """
    cnt_50 = sum(1 for item in combo if item['distance'] == 50)
    if cnt_50 > 1:
        return False
    cnt_long_free = sum(
        1 for item in combo if item['stroke'] == 'free' and item['distance'] in (800, 1500)
    )
    if cnt_long_free > 1:
        return False
    return True


def calculate_athlete_karma_score(
    birth_year: int,
    gender: str,
    best_times_by_event: Dict[Tuple[int, str], Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Sporcunun branş bazlı en iyi 50m derecelerinden:
    - Her branş puanını (0-9)
    - Kısıtlara uygun en yüksek 3 yarış toplamını (maks 27)
    - Eşitlik bozma (4.-5.-6... yarış puanları) dizisini hesaplar.
    """
    cat_map = THRESHOLDS_CS.get((birth_year, gender))
    if not cat_map:
        return {
            'eligible': False,
            'total_points': 0,
            'selected_events': [],
            'tiebreaker_points': [],
            'all_events': [],
            'meets_region_min_7': False,
        }

    scored_events: List[Dict[str, Any]] = []
    scoring_candidates: List[Dict[str, Any]] = []

    for dist, stroke, label in KARMA_EVENTS:
        ev_data = best_times_by_event.get((dist, stroke))
        time_cs = ev_data['time_cs'] if ev_data else None
        thresholds = cat_map[(dist, stroke)]
        if time_cs and time_cs > 0:
            res = calculate_event_points(birth_year, gender, dist, stroke, time_cs)
            pts = res['points']
            item = {
                'distance': dist,
                'stroke': stroke,
                'label': label,
                'time_cs': time_cs,
                'time_formatted': format_cs(time_cs),
                'points': pts,
                'next_points': res['next_points'],
                'next_target_cs': res['next_target_cs'],
                'next_target_formatted': format_cs(res['next_target_cs']) if res['next_target_cs'] else None,
                'diff_to_next_cs': res['diff_to_next_cs'],
                'meet_name': ev_data.get('meet_name'),
                'meet_date': ev_data.get('meet_date'),
                'one_point_cs': thresholds[0],
                'one_point_formatted': format_cs(thresholds[0]),
                'nine_point_cs': thresholds[8],
                'nine_point_formatted': format_cs(thresholds[8]),
                'selected': False,
            }
            if pts > 0:
                scoring_candidates.append(item)
        else:
            item = {
                'distance': dist,
                'stroke': stroke,
                'label': label,
                'time_cs': None,
                'time_formatted': '-',
                'points': 0,
                'next_points': 1,
                'next_target_cs': thresholds[0],
                'next_target_formatted': format_cs(thresholds[0]),
                'diff_to_next_cs': None,
                'meet_name': None,
                'meet_date': None,
                'one_point_cs': thresholds[0],
                'one_point_formatted': format_cs(thresholds[0]),
                'nine_point_cs': thresholds[8],
                'nine_point_formatted': format_cs(thresholds[8]),
                'selected': False,
            }
        scored_events.append(item)

    # En iyi <= 3 kombinasyonu bul (Madde 3, 4, 5 + Madde 7/8 tie-breaker)
    best_combo: Tuple[Dict[str, Any], ...] = ()
    best_rank_key: Tuple[int, Tuple[int, ...], int] = (0, (), 0)

    max_k = min(3, len(scoring_candidates))
    for k in range(max_k, 0, -1):
        for combo in combinations(scoring_candidates, k):
            if not _is_valid_karma_combo(combo):
                continue
            total_pts = sum(c['points'] for c in combo)
            chosen_keys = {(c['distance'], c['stroke']) for c in combo}
            remaining_pts = tuple(
                sorted(
                    (c['points'] for c in scoring_candidates if (c['distance'], c['stroke']) not in chosen_keys),
                    reverse=True,
                )
            )
            neg_cs_sum = -sum(c['time_cs'] for c in combo)
            rank_key = (total_pts, remaining_pts, neg_cs_sum)
            if rank_key > best_rank_key:
                best_rank_key = rank_key
                best_combo = combo

    chosen_keys = {(c['distance'], c['stroke']) for c in best_combo}
    for item in scored_events:
        if (item['distance'], item['stroke']) in chosen_keys:
            item['selected'] = True

    selected_events = sorted(best_combo, key=lambda x: (-x['points'], x['time_cs']))
    tiebreaker_points = list(best_rank_key[1])
    total_points = best_rank_key[0]

    return {
        'eligible': True,
        'total_points': total_points,
        'max_points': 27,
        'selected_events': selected_events,
        'tiebreaker_points': tiebreaker_points,
        'all_events': scored_events,
        'meets_region_min_7': total_points >= 7,
    }


def _official_meet_q() -> Q:
    """17-20 Aralık 2026 ve 14-17 Nisan 2027 seçme müsabakaları filtresi."""
    date_q = Q()
    for start_d, end_d in SELECTION_MEET_WINDOWS:
        date_q |= Q(event__yaris_tarihi_baslangic__gte=start_d, event__yaris_tarihi_baslangic__lte=end_d)
    return date_q


def _long_course_filter(qs):
    """50m (Uzun Kulvar) sonuçlarını seçer (25m kısa kulvarları hariç tutar)."""
    return qs.exclude(event__havuz='25m').exclude(
        (Q(event__havuz__isnull=True) | Q(event__havuz='')) & (
            Q(event__musabaka_adi__icontains='25M')
            | Q(event__musabaka_adi__icontains='25 M')
            | Q(event__musabaka_adi__icontains='KISA KULVAR')
        )
    )


def get_official_meets_status() -> Dict[str, Any]:
    """Veritabanında 17-20 Aralık 2026 / 14-17 Nisan 2027 seçme yarışı var mı kontrol eder."""
    date_q = Q()
    for start_d, end_d in SELECTION_MEET_WINDOWS:
        date_q |= Q(yaris_tarihi_baslangic__gte=start_d, yaris_tarihi_baslangic__lte=end_d)
    meets = list(
        Event.objects.filter(date_q)
        .exclude(havuz='25m')
        .values('id', 'musabaka_adi', 'sehir', 'yaris_tarihi_baslangic', 'yaris_tarihi_bitis')
    )
    return {
        'has_official_results': len(meets) > 0,
        'official_meets_count': len(meets),
        'official_meets': meets,
    }


def _resolve_athlete_club(sporcu: Sporcu) -> Optional[Kulup]:
    """kulupler tablosundaki opsiyonel iletişim sütunlarını okumadan aktif kulübü döner."""
    th = (
        SporcuKulupTarihce.objects.filter(sporcu=sporcu, kulup__okul_mu=0, aktif_kulup_mu=1)
        .select_related('kulup')
        .only('id', 'kulup_id', 'kulup__id', 'kulup__kulup_adi', 'kulup__il')
        .first()
    )
    if not th:
        th = (
            SporcuKulupTarihce.objects.filter(sporcu=sporcu, kulup__okul_mu=0)
            .select_related('kulup')
            .only('id', 'kulup_id', 'kulup__id', 'kulup__kulup_adi', 'kulup__il')
            .order_by('-son_yaris_tarihi', '-id')
            .first()
        )
    if th and th.kulup:
        return th.kulup
    return sporcu.birincil_kulup


def score_athlete_from_db(sporcu: Sporcu, mode: str = 'simulation') -> Dict[str, Any]:
    """Veritabanındaki bir sporcunun 2027 Federasyon Karması puanını hesaplar."""
    birth_year = sporcu.dogum_yili
    gender = normalize_gender_label(sporcu.cinsiyet)
    club = _resolve_athlete_club(sporcu)
    club_name = club.kulup_adi if club else None
    city = normalize_il_adi(club.il) if (club and club.il) else (club.il if club else None)
    bolge = get_region_for_city(city)

    base_info = {
        'athlete_id': sporcu.id,
        'athlete_name': sporcu.sporcu_adi,
        'birth_year': birth_year,
        'age_label': AGE_GROUP_CONFIG.get(birth_year, {}).get('age_label') if birth_year else None,
        'gender': gender,
        'club_id': club.id if club else None,
        'club_name': club_name,
        'city': city,
        'bolge': bolge,
        'mode': mode,
    }

    if birth_year not in AGE_GROUP_CONFIG or gender not in ('Kadın', 'Erkek'):
        return {
            **base_info,
            'eligible': False,
            'ineligible_reason': '2027 Federasyon Karması yalnızca 2011–2014 doğumlu Kadın/Erkek sporcular içindir.',
            'total_points': 0,
            'max_points': 27,
            'selected_events': [],
            'tiebreaker_points': [],
            'all_events': [],
            'meets_region_min_7': False,
        }

    qs = (
        YarisSonucu.objects.filter(
            sporcu=sporcu,
            derece_saniye__isnull=False,
            derece_saniye__gt=0,
        )
        .exclude(uyari_notu__iregex=r'DSQ|DNS|DNF|EXH')
        .select_related('event')
        .only(
            'mesafe', 'stil', 'derece_saniye',
            'event__musabaka_adi', 'event__havuz', 'event__yaris_tarihi_baslangic',
        )
    )
    qs = _long_course_filter(qs)
    if mode == 'official':
        qs = qs.filter(_official_meet_q())

    best_by_event: Dict[Tuple[int, str], Dict[str, Any]] = {}
    for row in qs:
        if not row.mesafe or not row.stil:
            continue
        stroke_key = map_stroke(row.stil)
        ev_key = (int(row.mesafe), stroke_key)
        if ev_key not in EVENT_KEY_TO_LABEL:
            continue
        cs = int(round(float(row.derece_saniye) * 100))
        if cs <= 0:
            continue
        prev = best_by_event.get(ev_key)
        if prev is None or cs < prev['time_cs']:
            best_by_event[ev_key] = {
                'time_cs': cs,
                'meet_name': row.event.musabaka_adi if row.event else None,
                'meet_date': row.event.yaris_tarihi_baslangic if row.event else None,
            }

    score_res = calculate_athlete_karma_score(birth_year, gender, best_by_event)
    return {
        **base_info,
        **score_res,
        'turkey_quota': AGE_GROUP_CONFIG[birth_year]['turkey_quota'][gender],
        'region_quota': (
            AGE_GROUP_CONFIG[birth_year]['region_quota'][bolge][gender]
            if bolge
            else None
        ),
    }


def compute_karma_rankings(
    birth_year: int,
    gender: str,
    mode: str = 'simulation',
    bolge: Optional[int] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """
    Belirli yaş grubu (2011-2014) ve cinsiyet için:
    - Türkiye geneli sıralama & kontenjan seçimi
    - Bölge sıralamaları (Türkiye kotasındakiler hariç, >=7 taban puan şartıyla)
    hesaplar.
    """
    norm_gender = normalize_gender_label(gender)
    if birth_year not in AGE_GROUP_CONFIG or norm_gender not in ('Kadın', 'Erkek'):
        return {
            'birth_year': birth_year,
            'gender': norm_gender or gender,
            'mode': mode,
            'entries': [],
            'total_scored_athletes': 0,
        }

    g_vals = (
        ['Kadın', 'KADIN', 'Kadınlar', 'Kadin', 'Kızlar']
        if norm_gender == 'Kadın'
        else ['Erkek', 'ERKEK', 'Erkekler']
    )

    qs = (
        YarisSonucu.objects.filter(
            sporcu__dogum_yili=birth_year,
            sporcu__cinsiyet__in=g_vals,
            derece_saniye__isnull=False,
            derece_saniye__gt=0,
        )
        .exclude(sporcu__sporcu_adi__startswith='Maskeli sporcu')
        .exclude(uyari_notu__iregex=r'DSQ|DNS|DNF|EXH')
        .select_related('sporcu', 'sporcu__birincil_kulup', 'kulup', 'event')
        .only(
            'sporcu_id', 'mesafe', 'stil', 'derece_saniye',
            'sporcu__sporcu_adi', 'sporcu__dogum_yili',
            'sporcu__birincil_kulup_id', 'sporcu__birincil_kulup__kulup_adi', 'sporcu__birincil_kulup__il',
            'kulup_id', 'kulup__kulup_adi', 'kulup__il', 'kulup__okul_mu',
            'event__musabaka_adi', 'event__havuz', 'event__yaris_tarihi_baslangic',
        )
    )
    qs = _long_course_filter(qs)
    if mode == 'official':
        qs = qs.filter(_official_meet_q())

    athlete_events: Dict[int, Dict[Tuple[int, str], Dict[str, Any]]] = {}
    athlete_meta: Dict[int, Dict[str, Any]] = {}

    for row in qs.iterator(chunk_size=5000):
        if not row.mesafe or not row.stil:
            continue
        stroke_key = map_stroke(row.stil)
        ev_key = (int(row.mesafe), stroke_key)
        if ev_key not in EVENT_KEY_TO_LABEL:
            continue
        cs = int(round(float(row.derece_saniye) * 100))
        if cs <= 0:
            continue

        aid = row.sporcu_id
        if aid not in athlete_meta:
            sp = row.sporcu
            club = sp.birincil_kulup or row.kulup
            city = normalize_il_adi(club.il) if (club and club.il) else (club.il if club else None)
            athlete_meta[aid] = {
                'athlete_id': aid,
                'athlete_name': sp.sporcu_adi,
                'club_id': club.id if club else None,
                'club_name': club.kulup_adi if club else None,
                'city': city,
                'bolge': get_region_for_city(city),
            }
        # Resmi kulübü son yarıştan güncelle (okul olmayan)
        if row.kulup and row.kulup.okul_mu == 0 and row.kulup.il:
            city = normalize_il_adi(row.kulup.il) or row.kulup.il
            athlete_meta[aid]['club_id'] = row.kulup_id
            athlete_meta[aid]['club_name'] = row.kulup.kulup_adi
            athlete_meta[aid]['city'] = city
            athlete_meta[aid]['bolge'] = get_region_for_city(city)

        ev_map = athlete_events.setdefault(aid, {})
        prev = ev_map.get(ev_key)
        if prev is None or cs < prev['time_cs']:
            ev_map[ev_key] = {
                'time_cs': cs,
                'meet_name': row.event.musabaka_adi if row.event else None,
                'meet_date': row.event.yaris_tarihi_baslangic if row.event else None,
            }

    scored_rows: List[Dict[str, Any]] = []
    for aid, ev_map in athlete_events.items():
        score_res = calculate_athlete_karma_score(birth_year, norm_gender, ev_map)
        if score_res['total_points'] <= 0:
            continue
        meta = athlete_meta[aid]
        scored_rows.append({
            **meta,
            'total_points': score_res['total_points'],
            'tiebreaker_points': score_res['tiebreaker_points'],
            'meets_region_min_7': score_res['meets_region_min_7'],
            'selected_events': [
                {
                    'label': e['label'],
                    'points': e['points'],
                    'time_formatted': e['time_formatted'],
                }
                for e in score_res['selected_events']
            ],
            'sort_key': (
                score_res['total_points'],
                tuple(score_res['tiebreaker_points']),
                -sum(e['time_cs'] for e in score_res['selected_events']),
            ),
        })

    scored_rows.sort(key=lambda r: r['sort_key'], reverse=True)

    cfg = AGE_GROUP_CONFIG[birth_year]
    tr_quota = cfg['turkey_quota'][norm_gender]
    reg_quotas = {r_id: q_map[norm_gender] for r_id, q_map in cfg['region_quota'].items()}
    reg_counts = {r_id: 0 for r_id in range(1, 7)}

    for idx, row in enumerate(scored_rows, start=1):
        row['turkey_rank'] = idx
        row['qualification_status'] = None
        if idx <= tr_quota:
            row['qualification_status'] = 'TURKEY_QUOTA'
        else:
            b_id = row['bolge']
            if b_id in reg_quotas and row['meets_region_min_7'] and reg_counts[b_id] < reg_quotas[b_id]:
                reg_counts[b_id] += 1
                row['qualification_status'] = 'REGION_QUOTA'
        row.pop('sort_key', None)

    if bolge in (1, 2, 3, 4, 5, 6):
        filtered = [r for r in scored_rows if r['bolge'] == bolge]
    else:
        filtered = scored_rows

    for r_idx, row in enumerate(filtered, start=1):
        row['display_rank'] = r_idx

    return {
        'birth_year': birth_year,
        'age_label': cfg['age_label'],
        'gender': norm_gender,
        'mode': mode,
        'bolge': bolge,
        'turkey_quota': tr_quota,
        'region_quotas': reg_quotas,
        'total_scored_athletes': len(filtered),
        'entries': filtered[:limit],
    }


def get_thresholds_payload(birth_year: int, gender: str) -> List[Dict[str, Any]]:
    """PDF'teki 1-9 puan baraj tablosunu JSON formatında döner."""
    norm_gender = normalize_gender_label(gender) or 'Kadın'
    cat_map = RAW_THRESHOLDS.get((birth_year, norm_gender), {})
    rows = []
    for dist, stroke, label in KARMA_EVENTS:
        times = cat_map.get((dist, stroke), ())
        rows.append({
            'distance': dist,
            'stroke': stroke,
            'label': label,
            'thresholds': list(times),
        })
    return rows
