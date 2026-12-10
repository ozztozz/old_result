# -*- coding: utf-8 -*-
"""
analytics/schema_adapter.py
===========================
Veritabanı / Django model şemasına yapılan TÜM erişimleri tek noktada toplayan adaptör.

Amaç:
- `analytics/club_cards.py` içinde hiçbir tablo veya sütun adı doğrudan yer almaz.
- Mevcut `sonuclar/models.py` tabloları (`events`, `kulupler`, `sporcular`, `yaris_sonuclari`)
  üzerindeki tüm alan adları `SchemaFieldMapping` üzerinden tek yerden eşlenir.
- N+1 sorgu üretmeden tekil/toplu sorgularla doğrudan `pandas.DataFrame` yükler.
- Eksik isteğe bağlı sütunları (ör. yerel SQLite'ta henüz bulunmayan `kulupler.il`, `events.havuz`
  veya lisans geçerlilik sütunu) çalışma zamanında `PRAGMA table_info` ile denetler.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import pandas as pd

from mobile_api.utils import detect_course
from sonuclar.sqlite_tr import normalize_il_adi


SQLITE_CHUNK_SIZE: int = 800


@dataclass(frozen=True)
class SchemaFieldMapping:
    """
    `sonuclar/models.py` tablo ve kolon eşleme haritası.
    Farklı bir şema veya migration sonrası kolon değişiminde yalnızca bu sınıf güncellenir.
    """

    # Tablo adları
    events_table: str = "events"
    clubs_table: str = "kulupler"
    athletes_table: str = "sporcular"
    results_table: str = "yaris_sonuclari"

    # events alanları
    event_id: str = "id"
    event_name: str = "musabaka_adi"
    event_city: str = "sehir"
    event_raw_date: str = "yaris_tarihi_ham"
    event_start_date: str = "yaris_tarihi_baslangic"
    event_end_date: str = "yaris_tarihi_bitis"
    event_source_type: str = "kaynak_turu"
    event_course_optional: str = "havuz"  # models.py'de var; yerel SQLite'ta opsiyonel

    # kulupler alanları
    club_id: str = "id"
    club_name: str = "kulup_adi"
    club_province_optional: str = "il"  # models.py'de var; yerel SQLite'ta opsiyonel
    club_is_school_optional: str = "okul_mu"

    # sporcular alanları
    athlete_id: str = "id"
    athlete_name: str = "sporcu_adi"
    athlete_birth_year: str = "dogum_yili"
    athlete_gender: str = "cinsiyet"
    # ASSUMPTION: Şemada sporcu lisans geçerlilik/bitiş alanı bulunmuyor; ileride eklenirse buraya eşlenir.
    athlete_license_valid_optional: str = "lisans_gecerli_mi"
    athlete_license_expiry_optional: str = "lisans_bitis_tarihi"

    # yaris_sonuclari alanları
    result_id: str = "id"
    result_event_fk: str = "event_id"
    result_athlete_fk: str = "sporcu_id"
    result_club_fk: str = "kulup_id"
    result_gender: str = "cinsiyet"
    result_distance: str = "mesafe"
    result_stroke: str = "stil"
    result_age_group: str = "yas_grubu"
    result_computed_age: str = "hesaplanan_yas"
    result_rank: str = "sira"
    result_heat: str = "seri"
    result_time_str: str = "derece"
    result_entry_time: str = "giris_derecesi"
    result_time_sec: str = "derece_saniye"
    result_points: str = "puan"
    result_qualifying_baraj: str = "baraj"
    result_time_check: str = "zaman_kontrolu"
    result_source_file: str = "dosya_adi"


@dataclass(frozen=True)
class MeetInfo:
    meet_id: int
    name: str
    city: str
    raw_date: str
    start_date: str
    end_date: str
    source_type: str
    course: str  # "LC" (50m) veya "SC" (25m)
    course_label: str


def _chunks(items: Sequence[int], size: int = SQLITE_CHUNK_SIZE) -> Iterable[Sequence[int]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


class SwimmingSchemaAdapter:
    """
    TYF sonuç veritabanı için şema-izole, tek-sorgu / toplu yüklemeli veri adaptörü.
    Django ORM bağlantısı (`django.db.connection`) veya doğrudan `sqlite3` bağlantısı/dosyası kabul eder.
    """

    def __init__(
        self,
        *,
        db_connection: Any = None,
        db_path: Optional[str] = None,
        mapping: Optional[SchemaFieldMapping] = None,
    ) -> None:
        self._external_conn = db_connection
        self._db_path = db_path
        self.m = mapping or SchemaFieldMapping()
        self._col_cache: Dict[str, Set[str]] = {}

    def open_cursor(self) -> Tuple[Any, bool]:
        """(cursor, should_close_connection) ikilisini döner."""
        if self._external_conn is not None:
            return self._external_conn.cursor(), False
        if self._db_path is not None:
            conn = sqlite3.connect(self._db_path, timeout=60)
            return conn.cursor(), True
        from django.db import connection

        return connection.cursor(), False

    def table_columns(self, cur: Any, table_name: str) -> Set[str]:
        if table_name not in self._col_cache:
            cur.execute(f"PRAGMA table_info({table_name})")
            self._col_cache[table_name] = {str(row[1]) for row in cur.fetchall()}
        return self._col_cache[table_name]

    def get_schema_capabilities(self, cur: Any) -> Dict[str, bool]:
        """Hangi opsiyonel şema sütunlarının aktif DB'de mevcut olduğunu raporlar."""
        ev_cols = self.table_columns(cur, self.m.events_table)
        cl_cols = self.table_columns(cur, self.m.clubs_table)
        at_cols = self.table_columns(cur, self.m.athletes_table)
        rs_cols = self.table_columns(cur, self.m.results_table)
        return {
            "has_event_course_column": self.m.event_course_optional in ev_cols,
            "has_club_province_column": self.m.club_province_optional in cl_cols,
            "has_athlete_license_column": (
                self.m.athlete_license_valid_optional in at_cols
                or self.m.athlete_license_expiry_optional in at_cols
            ),
            "has_result_baraj_column": self.m.result_qualifying_baraj in rs_cols,
            "has_result_heat_column": self.m.result_heat in rs_cols,
        }

    def load_meet(self, cur: Any, meet_id: int) -> MeetInfo:
        m = self.m
        ev_cols = self.table_columns(cur, m.events_table)
        course_expr = (
            m.event_course_optional if m.event_course_optional in ev_cols else "NULL"
        )
        cur.execute(
            f"""
            SELECT {m.event_id}, {m.event_name}, {m.event_city}, {m.event_raw_date},
                   {m.event_start_date}, {m.event_end_date}, {m.event_source_type}, {course_expr}
            FROM {m.events_table}
            WHERE {m.event_id} = ?
            """,
            [meet_id],
        )
        row = cur.fetchone()
        if not row:
            raise ValueError(f"Müsabaka bulunamadı: meet_id={meet_id}")

        ev_id, name, raw_city, raw_date, start_date, end_date, src_type, raw_course = row
        norm_city = normalize_il_adi(raw_city or "")
        # ASSUMPTION: `events.havuz` sütunu boş veya DB'de yoksa havuz tipi (25m/50m) müsabaka adı/kaynak metninden çıkarılır.
        course = detect_course(raw_course or name or src_type or "")
        return MeetInfo(
            meet_id=int(ev_id),
            name=(name or "").strip(),
            city=norm_city or (raw_city or "").strip(),
            raw_date=(raw_date or "").strip(),
            start_date=(start_date or "").strip(),
            end_date=(end_date or "").strip(),
            source_type=(src_type or "").strip(),
            course=course,
            course_label="25m Kısa Kulvar" if course == "SC" else "50m Uzun Kulvar",
        )

    def load_meet_results_df(self, cur: Any, meet_id: int) -> pd.DataFrame:
        """Müsabakanın tüm sonuçlarını kulüp ve sporcu bilgileriyle tek sorguda DataFrame'e yükler (N+1 yok)."""
        m = self.m
        cl_cols = self.table_columns(cur, m.clubs_table)
        rs_cols = self.table_columns(cur, m.results_table)

        il_expr = f"k.{m.club_province_optional}" if m.club_province_optional in cl_cols else "NULL"
        okul_expr = (
            f"COALESCE(k.{m.club_is_school_optional}, 0)"
            if m.club_is_school_optional in cl_cols
            else "0"
        )
        baraj_expr = (
            f"y.{m.result_qualifying_baraj}" if m.result_qualifying_baraj in rs_cols else "NULL"
        )
        heat_expr = f"y.{m.result_heat}" if m.result_heat in rs_cols else "NULL"
        file_expr = f"y.{m.result_source_file}" if m.result_source_file in rs_cols else "NULL"
        entry_expr = f"y.{m.result_entry_time}" if m.result_entry_time in rs_cols else "NULL"

        cur.execute(
            f"""
            SELECT
                y.{m.result_id} AS result_id,
                y.{m.result_athlete_fk} AS athlete_id,
                y.{m.result_club_fk} AS club_id,
                k.{m.club_name} AS club_name,
                {il_expr} AS club_province,
                {okul_expr} AS is_school_flag,
                s.{m.athlete_name} AS athlete_name,
                s.{m.athlete_birth_year} AS birth_year,
                COALESCE(NULLIF(TRIM(s.{m.athlete_gender}), ''), y.{m.result_gender}) AS gender,
                y.{m.result_distance} AS distance,
                y.{m.result_stroke} AS stroke_raw,
                y.{m.result_computed_age} AS computed_age,
                y.{m.result_rank} AS rank_raw,
                {heat_expr} AS heat_raw,
                y.{m.result_time_str} AS time_raw,
                {entry_expr} AS entry_time,
                y.{m.result_time_sec} AS time_sec,
                y.{m.result_points} AS fina_points,
                {baraj_expr} AS baraj_raw,
                y.{m.result_time_check} AS time_check,
                {file_expr} AS source_file
            FROM {m.results_table} y
            LEFT JOIN {m.clubs_table} k ON k.{m.club_id} = y.{m.result_club_fk}
            LEFT JOIN {m.athletes_table} s ON s.{m.athlete_id} = y.{m.result_athlete_fk}
            WHERE y.{m.result_event_fk} = ?
            ORDER BY y.{m.result_id} ASC
            """,
            [meet_id],
        )
        columns = [
            "result_id",
            "athlete_id",
            "club_id",
            "club_name",
            "club_province",
            "is_school_flag",
            "athlete_name",
            "birth_year",
            "gender",
            "distance",
            "stroke_raw",
            "computed_age",
            "rank_raw",
            "heat_raw",
            "time_raw",
            "entry_time",
            "time_sec",
            "fina_points",
            "baraj_raw",
            "time_check",
            "source_file",
        ]
        return pd.DataFrame(cur.fetchall(), columns=columns)

    def load_club_active_athletes_180d(
        self,
        cur: Any,
        club_ids: Sequence[int],
        meet_date: Optional[date],
        window_days: int = 180,
    ) -> Dict[int, int]:
        """
        Lig segmentasyonu için tekil tanım:
        Müsabaka tarihinden geriye 180 gün içinde en az 1 resmi startı olan,
        lisansı o tarihte geçerli sporcu sayısını kulüp bazında tek/toplu sorguda hesaplar.
        """
        if not club_ids or meet_date is None:
            return {}
        m = self.m
        at_cols = self.table_columns(cur, m.athletes_table)

        # ASSUMPTION: Şemada ayrı bir sporcu lisans geçerlilik/bitiş alanı yoksa,
        # son 180 gün içinde resmi TYF müsabakasında start almış olmak o tarihte geçerli lisans göstergesi sayılır.
        license_filter_sql = ""
        license_join_sql = ""
        license_params: List[Any] = []
        if m.athlete_license_valid_optional in at_cols:
            license_join_sql = f"JOIN {m.athletes_table} s ON s.{m.athlete_id} = y.{m.result_athlete_fk}"
            license_filter_sql += f" AND COALESCE(s.{m.athlete_license_valid_optional}, 1) = 1"
        if m.athlete_license_expiry_optional in at_cols:
            if not license_join_sql:
                license_join_sql = f"JOIN {m.athletes_table} s ON s.{m.athlete_id} = y.{m.result_athlete_fk}"
            license_filter_sql += (
                f" AND (s.{m.athlete_license_expiry_optional} IS NULL "
                f"OR s.{m.athlete_license_expiry_optional} >= ?)"
            )
            license_params.append(meet_date.strftime("%Y-%m-%d"))

        start_str = (meet_date - timedelta(days=window_days)).strftime("%Y-%m-%d")
        end_str = meet_date.strftime("%Y-%m-%d")

        counts: Dict[int, int] = {}
        for chunk in _chunks(list(club_ids)):
            ph = ",".join("?" * len(chunk))
            cur.execute(
                f"""
                SELECT y.{m.result_club_fk}, COUNT(DISTINCT y.{m.result_athlete_fk})
                FROM {m.results_table} y
                JOIN {m.events_table} e ON e.{m.event_id} = y.{m.result_event_fk}
                {license_join_sql}
                WHERE y.{m.result_club_fk} IN ({ph})
                  AND e.{m.event_start_date} >= ?
                  AND e.{m.event_start_date} <= ?
                  {license_filter_sql}
                GROUP BY y.{m.result_club_fk}
                """,
                [*chunk, start_str, end_str, *license_params],
            )
            for cid, cnt in cur.fetchall():
                if cid is not None:
                    counts[int(cid)] = int(cnt)
        return counts

    def load_club_eligible_active_athletes_180d(
        self,
        cur: Any,
        club_ids: Sequence[int],
        meet_date: Optional[date],
        *,
        window_days: int = 180,
        min_age: Optional[int] = None,
        max_age: Optional[int] = None,
    ) -> Dict[int, Set[int]]:
        """
        Son 180 gün içinde resmi startı olan sporculardan YALNIZCA bu müsabakanın
        yaş sınırına (`[min_age, max_age]`) uyan sporcuların kulüp bazlı kümesini döner.
        Yaş sınırı yoksa (`min_age is None and max_age is None`) tüm aktif sporcuları döner.
        """
        if not club_ids or meet_date is None:
            return {}
        m = self.m
        at_cols = self.table_columns(cur, m.athletes_table)

        license_filter_sql = ""
        license_params: List[Any] = []
        if m.athlete_license_valid_optional in at_cols:
            license_filter_sql += f" AND COALESCE(s.{m.athlete_license_valid_optional}, 1) = 1"
        if m.athlete_license_expiry_optional in at_cols:
            license_filter_sql += (
                f" AND (s.{m.athlete_license_expiry_optional} IS NULL "
                f"OR s.{m.athlete_license_expiry_optional} >= ?)"
            )
            license_params.append(meet_date.strftime("%Y-%m-%d"))

        age_filter_sql = ""
        age_params: List[Any] = []
        if min_age is not None or max_age is not None:
            age_filter_sql += (
                f" AND s.{m.athlete_birth_year} IS NOT NULL AND s.{m.athlete_birth_year} > 1900"
            )
            if min_age is not None:
                age_filter_sql += f" AND (? - s.{m.athlete_birth_year}) >= ?"
                age_params.extend([meet_date.year, int(min_age)])
            if max_age is not None:
                age_filter_sql += f" AND (? - s.{m.athlete_birth_year}) <= ?"
                age_params.extend([meet_date.year, int(max_age)])

        start_str = (meet_date - timedelta(days=window_days)).strftime("%Y-%m-%d")
        end_str = meet_date.strftime("%Y-%m-%d")

        eligible_sets: Dict[int, Set[int]] = defaultdict(set)
        for chunk in _chunks(list(club_ids)):
            ph = ",".join("?" * len(chunk))
            cur.execute(
                f"""
                SELECT DISTINCT y.{m.result_club_fk}, y.{m.result_athlete_fk}
                FROM {m.results_table} y
                JOIN {m.events_table} e ON e.{m.event_id} = y.{m.result_event_fk}
                JOIN {m.athletes_table} s ON s.{m.athlete_id} = y.{m.result_athlete_fk}
                WHERE y.{m.result_club_fk} IN ({ph})
                  AND e.{m.event_start_date} >= ?
                  AND e.{m.event_start_date} <= ?
                  {age_filter_sql}
                  {license_filter_sql}
                """,
                [*chunk, start_str, end_str, *age_params, *license_params],
            )
            for cid, aid in cur.fetchall():
                if cid is not None and aid is not None:
                    eligible_sets[int(cid)].add(int(aid))
        return dict(eligible_sets)

    def load_club_provinces(
        self,
        cur: Any,
        meet_df: pd.DataFrame,
        fallback_city: str = "",
    ) -> Dict[int, str]:
        """
        Kulüp il bilgisini önce `kulupler.il` alanından okur;
        eksik/boş olanlar için tek toplu sorguda tarihsel en sık yarışılan ili çıkarır.
        """
        m = self.m
        province_map: Dict[int, str] = {}
        missing_ids: List[int] = []

        for cid, grp in meet_df.groupby("club_id"):
            cid_int = int(cid)
            raw_il = (
                grp["club_province"].dropna().iloc[0]
                if grp["club_province"].notna().any()
                else ""
            )
            norm_il = normalize_il_adi(str(raw_il or ""))
            if norm_il:
                province_map[cid_int] = norm_il
            else:
                missing_ids.append(cid_int)

        if not missing_ids:
            return province_map

        # ASSUMPTION: Yerel SQLite'ta `kulupler.il` sütunu boş/eksik olduğunda
        # kulübün il bilgisi tüm geçmiş sonuçlarında en çok yarıştığı ilden (mod) çıkarılır.
        city_stats: Dict[int, Dict[str, List[Any]]] = defaultdict(dict)
        for chunk in _chunks(missing_ids):
            ph = ",".join("?" * len(chunk))
            cur.execute(
                f"""
                SELECT
                    y.{m.result_club_fk},
                    e.{m.event_city},
                    COUNT(*) AS cnt,
                    MAX(COALESCE(e.{m.event_start_date}, '')) AS last_dt
                FROM {m.results_table} y
                JOIN {m.events_table} e ON e.{m.event_id} = y.{m.result_event_fk}
                WHERE y.{m.result_club_fk} IN ({ph})
                  AND e.{m.event_city} IS NOT NULL
                  AND TRIM(e.{m.event_city}) != ''
                GROUP BY y.{m.result_club_fk}, e.{m.event_city}
                """,
                list(chunk),
            )
            for cid, raw_city, cnt, last_dt in cur.fetchall():
                norm_il = normalize_il_adi(raw_city or "")
                if not norm_il:
                    continue
                bucket = city_stats[int(cid)].get(norm_il)
                if bucket is None:
                    city_stats[int(cid)][norm_il] = [int(cnt), str(last_dt or "")]
                else:
                    bucket[0] += int(cnt)
                    if str(last_dt or "") > bucket[1]:
                        bucket[1] = str(last_dt or "")

        for cid_int in missing_ids:
            cmap = city_stats.get(cid_int)
            if cmap:
                best_il, _ = max(cmap.items(), key=lambda kv: (kv[1][0], kv[1][1], kv[0]))
                province_map[cid_int] = best_il
            elif fallback_city:
                province_map[cid_int] = fallback_city
        return province_map

    def load_athletes_history_df(
        self,
        cur: Any,
        athlete_ids: Sequence[int],
        meet_id: int,
        meet_date: Optional[date],
    ) -> pd.DataFrame:
        """
        Müsabakadaki sporcuların bu müsabakadan ÖNCEKİ tüm resmi derecelerini
        toplu olarak tek DataFrame'e yükler (PB, 180g TR-Rudolph bazalı, Z-skoru).
        """
        columns = [
            "athlete_id",
            "distance",
            "stroke_raw",
            "time_sec",
            "time_raw",
            "rank_raw",
            "time_check",
            "computed_age",
            "gender",
            "event_id",
            "event_name",
            "source_type",
            "event_course",
            "event_date",
        ]
        if not athlete_ids:
            return pd.DataFrame(columns=columns)

        m = self.m
        ev_cols = self.table_columns(cur, m.events_table)
        course_expr = (
            f"e.{m.event_course_optional}" if m.event_course_optional in ev_cols else "NULL"
        )
        date_sql = ""
        date_params: List[Any] = []
        if meet_date is not None:
            # Kesinlikle müsabaka tarihinden önce (veya aynı gün farklı event ise < meet_date ile sızıntı engellenir)
            date_sql = f" AND e.{m.event_start_date} IS NOT NULL AND e.{m.event_start_date} < ?"
            date_params = [meet_date.strftime("%Y-%m-%d")]

        rows: List[Tuple[Any, ...]] = []
        for chunk in _chunks(list(athlete_ids)):
            ph = ",".join("?" * len(chunk))
            cur.execute(
                f"""
                SELECT
                    y.{m.result_athlete_fk},
                    y.{m.result_distance},
                    y.{m.result_stroke},
                    y.{m.result_time_sec},
                    y.{m.result_time_str},
                    y.{m.result_rank},
                    y.{m.result_time_check},
                    y.{m.result_computed_age},
                    y.{m.result_gender},
                    e.{m.event_id},
                    e.{m.event_name},
                    e.{m.event_source_type},
                    {course_expr},
                    e.{m.event_start_date}
                FROM {m.results_table} y
                JOIN {m.events_table} e ON e.{m.event_id} = y.{m.result_event_fk}
                WHERE y.{m.result_athlete_fk} IN ({ph})
                  AND y.{m.result_event_fk} != ?
                  AND y.{m.result_time_sec} IS NOT NULL
                  AND y.{m.result_time_sec} > 0
                  AND y.{m.result_distance} IS NOT NULL
                  AND y.{m.result_stroke} IS NOT NULL
                  {date_sql}
                """,
                [*chunk, meet_id, *date_params],
            )
            rows.extend(cur.fetchall())

        return pd.DataFrame(rows, columns=columns)

    def load_club_previous_meet_athletes(
        self,
        cur: Any,
        club_ids: Sequence[int],
        meet_id: int,
        meet_date: Optional[date],
        window_days: int = 180,
        min_prev_athletes: int = 5,
        min_age: Optional[int] = None,
        max_age: Optional[int] = None,
    ) -> Dict[int, Tuple[int, Set[int]]]:
        """
        Kategori I (Sezonluk Sürdürülebilirlik) için her kulübün son 180 gün içinde
        bu müsabakanın yaş sınırına (`[min_age, max_age]`) uyan en az `min_prev_athletes`
        sporcuyla katıldığı bir önceki müsabakadaki yaş-uygun sporcu kümesini döner.
        Dönüş: {club_id: (prev_event_id, {athlete_ids})}
        """
        if not club_ids or meet_date is None:
            return {}
        m = self.m
        start_str = (meet_date - timedelta(days=window_days)).strftime("%Y-%m-%d")
        end_str = meet_date.strftime("%Y-%m-%d")

        age_join_sql = ""
        age_filter_sql = ""
        age_params: List[Any] = []
        if min_age is not None or max_age is not None:
            age_join_sql = f"JOIN {m.athletes_table} s ON s.{m.athlete_id} = y.{m.result_athlete_fk}"
            age_filter_sql = (
                f" AND s.{m.athlete_birth_year} IS NOT NULL AND s.{m.athlete_birth_year} > 1900"
            )
            if min_age is not None:
                age_filter_sql += f" AND (? - s.{m.athlete_birth_year}) >= ?"
                age_params.extend([meet_date.year, int(min_age)])
            if max_age is not None:
                age_filter_sql += f" AND (? - s.{m.athlete_birth_year}) <= ?"
                age_params.extend([meet_date.year, int(max_age)])

        # Her (kulüp, önceki_event) için yaş-uygun sporcu kümesini tek toplu sorguda çek
        club_events: Dict[int, Dict[Tuple[str, int], Set[int]]] = defaultdict(
            lambda: defaultdict(set)
        )
        for chunk in _chunks(list(club_ids)):
            ph = ",".join("?" * len(chunk))
            cur.execute(
                f"""
                SELECT DISTINCT
                    y.{m.result_club_fk},
                    e.{m.event_id},
                    e.{m.event_start_date},
                    y.{m.result_athlete_fk}
                FROM {m.results_table} y
                JOIN {m.events_table} e ON e.{m.event_id} = y.{m.result_event_fk}
                {age_join_sql}
                WHERE y.{m.result_club_fk} IN ({ph})
                  AND e.{m.event_id} != ?
                  AND e.{m.event_start_date} >= ?
                  AND e.{m.event_start_date} < ?
                  {age_filter_sql}
                """,
                [*chunk, meet_id, start_str, end_str, *age_params],
            )
            for cid, eid, edate, aid in cur.fetchall():
                if cid is not None and aid is not None:
                    club_events[int(cid)][(str(edate or ""), int(eid))].add(int(aid))

        result: Dict[int, Tuple[int, Set[int]]] = {}
        for cid, ev_map in club_events.items():
            # En güncel (tarih, event_id) ve en az `min_prev_athletes` yaş-uygun sporcusu olan önceki müsabaka
            eligible_prev = [
                (key, aths) for key, aths in ev_map.items() if len(aths) >= min_prev_athletes
            ]
            if not eligible_prev:
                continue
            (_best_dt, best_eid), best_aths = max(eligible_prev, key=lambda kv: kv[0])
            result[cid] = (best_eid, best_aths)
        return result
