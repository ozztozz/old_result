# -*- coding: utf-8 -*-
"""
mobile_api/views_club_cards.py
==============================
Adil Kulüp Başarı Kartı Motoru JSON API ve dinamik PNG görsel uç noktaları.

Endpoints:
- GET /api/v1/meets/<meet_id>/club-cards/
- GET /api/v1/meets/<meet_id>/club-cards/<club_id>/image/?format=post|story&category=...
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.http import require_GET

from analytics.club_cards import ClubAchievementEngine, LEAGUE_SPECS
from cards.renderer import CARD_DIMENSIONS, ClubCardRenderer, FontConfigurationError
from sonuclar.sqlite_tr import normalize_il_adi
from .utils import api_error, api_response, cache_api_response


def _resolve_club_logo_path(club_id: int) -> Optional[Path]:
    # ASSUMPTION: `Kulup` modelinde logo alanı bulunmadığından logolar opsiyonel dosya sisteminden çözümlenir.
    candidate_dirs = [
        Path(settings.MEDIA_ROOT) / "club_logos",
        Path(settings.BASE_DIR) / "static" / "club_logos",
    ]
    for base in candidate_dirs:
        if not base.is_dir():
            continue
        for stem in (str(club_id), f"club_{club_id}"):
            for ext in (".png", ".webp", ".jpg", ".jpeg"):
                p = base / f"{stem}{ext}"
                if p.is_file():
                    return p
    return None


def _attach_image_urls(request, meet_id: int, report: Dict[str, Any]) -> Dict[str, Any]:
    for club in report.get("clubs", []):
        cid = club["club_id"]
        for card in club.get("achievement_cards", []):
            cat = card["category"]
            post_rel = f"/api/v1/meets/{meet_id}/club-cards/{cid}/image/?format=post&category={cat}"
            story_rel = f"/api/v1/meets/{meet_id}/club-cards/{cid}/image/?format=story&category={cat}"
            try:
                card["image_urls"] = {
                    "post": request.build_absolute_uri(post_rel),
                    "story": request.build_absolute_uri(story_rel),
                }
            except Exception:
                card["image_urls"] = {"post": post_rel, "story": story_rel}
    return report


@require_GET
@cache_api_response(300)
def get_meet_club_cards(request, meet_id: int):
    """
    Müsabaka için Adil Kulüp Başarı Kartları JSON API uç noktası.

    Query parametreleri:
    - league: gelisim | yukselen | elit
    - province: İl adı (ör. İstanbul, Ankara)
    - club_id: Tekil kulüp filtresi
    - include_summary: 1 (varsayılan) | 0
    """
    league_filter = (request.GET.get("league") or "").strip().lower()
    valid_leagues = {spec.code for spec in LEAGUE_SPECS.values()} | {"genel"}
    if league_filter and league_filter not in valid_leagues:
        return api_error(
            "INVALID_PARAMETER",
            f"league değeri şu seçeneklerden biri olmalıdır: {', '.join(sorted(valid_leagues))}",
            status=400,
        )

    engine = ClubAchievementEngine()
    try:
        report = engine.analyze_meet(meet_id)
    except ValueError as exc:
        return api_error("MEET_NOT_FOUND", str(exc), status=404)

    clubs = report["clubs"]

    club_id_raw = (request.GET.get("club_id") or "").strip()
    if club_id_raw:
        if not club_id_raw.isdigit():
            return api_error("INVALID_PARAMETER", "club_id sayısal olmalıdır.", status=400)
        target_cid = int(club_id_raw)
        clubs = [c for c in clubs if c["club_id"] == target_cid]

    if league_filter:
        clubs = [c for c in clubs if c["league"]["code"] == league_filter]

    province_raw = (request.GET.get("province") or "").strip()
    if province_raw:
        norm_prov = normalize_il_adi(province_raw) or province_raw
        clubs = [c for c in clubs if (c.get("province") or "").lower() == norm_prov.lower()]

    include_summary = (request.GET.get("include_summary") or "1").strip().lower() not in (
        "0",
        "false",
        "no",
    )
    if not include_summary:
        clubs = [c for c in clubs if c["eligible_for_ranking"]]

    report["clubs"] = clubs
    report = _attach_image_urls(request, meet_id, report)
    return api_response(report, request=request, cache_seconds=300)


@require_GET
def get_meet_club_card_image(request, meet_id: int, club_id: int):
    """Belirtilen müsabaka ve kulüp için 1080x1080 (post) veya 1080x1920 (story) PNG üretir."""
    card_format = (request.GET.get("format") or "post").strip().lower()
    if card_format not in CARD_DIMENSIONS:
        return api_error("INVALID_PARAMETER", "format 'post' veya 'story' olmalıdır.", status=400)

    engine = ClubAchievementEngine()
    try:
        report = engine.analyze_meet(meet_id)
    except ValueError as exc:
        return api_error("MEET_NOT_FOUND", str(exc), status=404)

    club = next((c for c in report["clubs"] if c["club_id"] == club_id), None)
    if club is None:
        return api_error("CLUB_NOT_FOUND", f"Müsabakada club_id={club_id} kaydı bulunamadı.", status=404)

    requested_cat = (request.GET.get("category") or "").strip().lower()
    selected_card = club["primary_card"]
    if requested_cat:
        matched = next(
            (card for card in club.get("achievement_cards", []) if card["category"] == requested_cat),
            None,
        )
        if matched is not None:
            selected_card = matched

    try:
        renderer = ClubCardRenderer()
    except FontConfigurationError as exc:
        return api_error("FONT_CONFIG_ERROR", str(exc), status=500)

    logo_path = _resolve_club_logo_path(club_id)
    png_bytes = renderer.render_png_bytes(
        selected_card,
        card_format=card_format,  # type: ignore[arg-type]
        logo_path=logo_path,
    )

    resp = HttpResponse(png_bytes, content_type="image/png")
    resp["Content-Disposition"] = (
        f'inline; filename="meet_{meet_id}_club_{club_id}_{selected_card["category"]}_{card_format}.png"'
    )
    resp["Cache-Control"] = "public, max-age=3600"
    resp["Access-Control-Allow-Origin"] = "*"
    return resp
