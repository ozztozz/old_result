# -*- coding: utf-8 -*-
"""
Django management komutu:
    python manage.py generate_meet_cards --meet_id=10
    python manage.py generate_meet_cards --meet_id=5 --format=both
    python manage.py generate_meet_cards --meet_id=5 --format=story --dry-run
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from analytics.club_cards import ClubAchievementEngine, MIN_VALID_STARTS
from cards.renderer import ClubCardRenderer, FontConfigurationError


def _safe_slug(text: str, max_len: int = 48) -> str:
    tr_map = str.maketrans(
        {
            "ç": "c",
            "Ç": "c",
            "ğ": "g",
            "Ğ": "g",
            "ı": "i",
            "İ": "i",
            "ö": "o",
            "Ö": "o",
            "ş": "s",
            "Ş": "s",
            "ü": "u",
            "Ü": "u",
        }
    )
    cleaned = (text or "").translate(tr_map).lower()
    slug = re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")
    return (slug or "club")[:max_len]


def _find_club_logo(logos_dir: Optional[Path], club_id: int, club_name: str) -> Optional[Path]:
    if not logos_dir or not logos_dir.is_dir():
        return None
    slug = _safe_slug(club_name, max_len=64)
    for stem in (str(club_id), f"club_{club_id}", slug):
        for ext in (".png", ".webp", ".jpg", ".jpeg"):
            cand = logos_dir / f"{stem}{ext}"
            if cand.is_file():
                return cand
    return None


class Command(BaseCommand):
    help = (
        "Verilen müsabaka (meet_id) için Adil Kulüp Başarı Kartı Motorunu çalıştırır; "
        "JSON raporu ile Instagram Post (1080x1080) ve/veya Story (1080x1920) PNG kartlarını üretir."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--meet_id",
            type=int,
            required=True,
            help="Analiz edilecek müsabaka (Event) ID değeri.",
        )
        parser.add_argument(
            "--format",
            dest="card_format",
            type=str,
            choices=["post", "story", "both"],
            default="post",
            help="Üretilecek PNG boyutu: post (1080x1080), story (1080x1920) veya both.",
        )
        parser.add_argument(
            "--dry-run",
            dest="dry_run",
            action="store_true",
            help="Analizi ve planı çalıştırır, diske hiçbir JSON veya PNG dosyası yazmaz.",
        )
        parser.add_argument(
            "--output_dir",
            type=str,
            default="",
            help="Çıktı klasörü (varsayılan: MEDIA_ROOT/club_cards/meet_<meet_id>).",
        )
        parser.add_argument(
            "--club_id",
            type=int,
            default=None,
            help="Yalnızca belirli bir kulübün PNG kartını üret (sıralama tüm müsabaka üzerinden hesaplanır).",
        )
        parser.add_argument(
            "--logos_dir",
            type=str,
            default="",
            help="Kulüp logolarının bulunduğu klasör (<club_id>.png veya <slug>.png).",
        )
        parser.add_argument(
            "--min_starts",
            type=int,
            default=MIN_VALID_STARTS,
            help=f"Minimum geçerli start eşiği (varsayılan: {MIN_VALID_STARTS}).",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Üretilecek maksimum kulüp PNG sayısı (JSON tüm kulüpleri içerir).",
        )
        parser.add_argument(
            "--all_cards",
            action="store_true",
            help="Her kulüp için seçilen tüm kartları (en fazla 2) üret.",
        )
        parser.add_argument(
            "--json_only",
            action="store_true",
            help="PNG görseli üretmeden yalnızca JSON raporu kaydet.",
        )
        parser.add_argument(
            "--include_schools",
            action="store_true",
            help="Okul takımlarını da kulüp sıralamasına dahil et.",
        )

    def handle(self, *args, **options) -> None:
        meet_id: int = options["meet_id"]
        fmt_arg: str = options["card_format"]
        dry_run: bool = bool(options["dry_run"])
        club_filter: Optional[int] = options["club_id"]
        limit: Optional[int] = options["limit"]
        json_only: bool = bool(options["json_only"])
        render_all: bool = bool(options["all_cards"])

        out_dir = (
            Path(options["output_dir"])
            if options["output_dir"]
            else Path(settings.MEDIA_ROOT) / "club_cards" / f"meet_{meet_id}"
        )
        logos_dir = Path(options["logos_dir"]) if options["logos_dir"] else None

        prefix = "[DRY-RUN] " if dry_run else ""
        self.stdout.write(
            self.style.NOTICE(f"{prefix}[meet_id={meet_id}] Adil Kulüp Başarı Motoru başlatılıyor...")
        )

        engine = ClubAchievementEngine(
            min_valid_starts=options["min_starts"],
            include_schools=bool(options["include_schools"]),
        )
        try:
            report = engine.analyze_meet(meet_id)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        meet_meta = report["meet"]
        self.stdout.write(
            self.style.SUCCESS(
                f"{prefix}Analiz tamamlandı: {meet_meta['name']} | "
                f"Toplam Kulüp: {meet_meta['total_clubs']} "
                f"(Sıralamaya Giren: {meet_meta['eligible_clubs']}, "
                f"Takım Özeti: {meet_meta['summary_only_clubs']}, "
                f"MAD Dışlanan: {meet_meta['mad_outlier_excluded_count']})"
            )
        )
        self.stdout.write(f"  Lig tanımı: {meet_meta['league_basis']}")
        for lg_info in report["league_summary"].values():
            self.stdout.write(
                f"  - {lg_info['name']} ({lg_info['range_label']}): "
                f"{lg_info['eligible_clubs']} sıralamalı, {lg_info['summary_only_clubs']} özet"
            )

        clubs = report["clubs"]
        if club_filter is not None:
            clubs = [c for c in clubs if c["club_id"] == club_filter]
            if not clubs:
                raise CommandError(f"Müsabakada club_id={club_filter} bulunamadı.")
        if limit is not None and limit > 0:
            clubs = clubs[:limit]

        target_formats: List[str] = ["post", "story"] if fmt_arg == "both" else [fmt_arg]
        planned_cards = sum(
            len(c["achievement_cards"] if render_all else [c["primary_card"]]) for c in clubs
        )
        planned_pngs = 0 if json_only else planned_cards * len(target_formats)

        if dry_run:
            # Font yapılandırmasını da dry-run sırasında doğrula (gizli hata kalmasın)
            if not json_only:
                try:
                    ClubCardRenderer()
                except FontConfigurationError as exc:
                    raise CommandError(str(exc)) from exc
            self.stdout.write(
                self.style.WARNING(
                    f"[DRY-RUN] Diske yazım yapılmadı. Planlanan: 1 JSON + {planned_pngs} PNG "
                    f"({', '.join(target_formats)}) -> {out_dir}"
                )
            )
            return

        out_dir.mkdir(parents=True, exist_ok=True)
        json_path = out_dir / f"meet_{meet_id}_club_cards.json"
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        self.stdout.write(f"JSON raporu kaydedildi: {json_path}")

        if json_only:
            return

        try:
            renderer = ClubCardRenderer()
        except FontConfigurationError as exc:
            raise CommandError(str(exc)) from exc

        generated_count = 0
        for club in clubs:
            cards_to_render = club["achievement_cards"] if render_all else [club["primary_card"]]
            logo_path = _find_club_logo(logos_dir, club["club_id"], club["club_name"])
            slug = _safe_slug(club["club_name"])

            for card in cards_to_render:
                if not card:
                    continue
                cat = card["category"]
                for fmt in target_formats:
                    sub_dir = out_dir / fmt
                    fname = f"{club['club_id']}_{slug}_{cat}_{fmt}.png"
                    renderer.render_to_file(
                        card,
                        sub_dir / fname,
                        card_format=fmt,  # type: ignore[arg-type]
                        logo_path=logo_path,
                    )
                    generated_count += 1

        self.stdout.write(
            self.style.SUCCESS(f"Toplam {generated_count} PNG kart üretildi -> {out_dir}")
        )
