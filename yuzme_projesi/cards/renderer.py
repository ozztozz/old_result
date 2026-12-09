# -*- coding: utf-8 -*-
"""
cards/renderer.py
=================
Adil Kulüp Başarı Kartı Motoru için tek şablon sınıflı, boyut parametreli
(`post`: 1080×1080 ve `story`: 1080×1920) Pillow + NumPy PNG görsel üreticisi.

Kurallar:
- Türkçe karakter destekli fontlar (Inter / Roboto / Noto Sans / PlusJakartaSans / JetBrainsMono)
  Django `settings.CLUB_CARDS_FONTS` veya `settings.CLUB_CARDS_FONT_DIR` üzerinden okunur.
  Font dosyası bulunamazsa sessizce `load_default()` kullanılmaz; açık `FontConfigurationError` fırlatılır.
- Logo sağlanmadığında kulüp adının baş harflerinden kurumsal monogram üretilir.
- Uzun kulüp adlarında otomatik satır kırma ve punto küçültme uygulanır.
- Başarı kartlarında: kulüp adı, lig rozeti, kart başlığı, ana metrik (ham + güven alt sınırı/EB),
  yüzdelik dilim, `n`, 3 kırılım (Türkiye/İl/Lig; `rank_available=False` desteği) ve 2 satırlı dipnot.
- "Kulüp İçi Takım Özeti" kartı hiçbir sıralama/yüzdelik bilgisi içermez; yalnızca ham verileri gösterir.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
from PIL import Image, ImageDraw, ImageFont


CardFormat = Literal["post", "story"]

CARD_DIMENSIONS: Dict[str, Tuple[int, int]] = {
    "post": (1080, 1080),
    "story": (1080, 1920),
}


class FontConfigurationError(FileNotFoundError):
    """Türkçe karakter destekli zorunlu TTF font dosyası bulunamadığında fırlatılır."""


@dataclass(frozen=True)
class CategoryTheme:
    accent: Tuple[int, int, int]
    accent_light: Tuple[int, int, int]
    accent_soft_bg: Tuple[int, int, int, int]
    bg_top: Tuple[int, int, int]
    bg_bottom: Tuple[int, int, int]
    glow_rgb: Tuple[int, int, int]


CATEGORY_THEMES: Dict[str, CategoryTheme] = {
    "category_a": CategoryTheme(
        accent=(6, 182, 212),
        accent_light=(103, 232, 249),
        accent_soft_bg=(6, 182, 212, 42),
        bg_top=(7, 22, 42),
        bg_bottom=(11, 35, 62),
        glow_rgb=(14, 165, 233),
    ),
    "category_b": CategoryTheme(
        accent=(16, 185, 129),
        accent_light=(110, 231, 183),
        accent_soft_bg=(16, 185, 129, 42),
        bg_top=(7, 24, 38),
        bg_bottom=(10, 38, 52),
        glow_rgb=(16, 185, 129),
    ),
    "category_c": CategoryTheme(
        accent=(245, 158, 11),
        accent_light=(253, 224, 71),
        accent_soft_bg=(245, 158, 11, 42),
        bg_top=(15, 22, 42),
        bg_bottom=(24, 32, 56),
        glow_rgb=(245, 158, 11),
    ),
    "category_d": CategoryTheme(
        accent=(129, 140, 248),
        accent_light=(196, 181, 253),
        accent_soft_bg=(129, 140, 248, 42),
        bg_top=(12, 18, 44),
        bg_bottom=(22, 28, 64),
        glow_rgb=(99, 102, 241),
    ),
    "category_e": CategoryTheme(
        accent=(56, 189, 248),
        accent_light=(186, 230, 253),
        accent_soft_bg=(56, 189, 248, 42),
        bg_top=(8, 22, 44),
        bg_bottom=(12, 34, 62),
        glow_rgb=(2, 132, 199),
    ),
    "category_f": CategoryTheme(
        accent=(20, 184, 166),
        accent_light=(153, 246, 228),
        accent_soft_bg=(20, 184, 166, 42),
        bg_top=(7, 24, 40),
        bg_bottom=(11, 38, 56),
        glow_rgb=(13, 148, 136),
    ),
    "category_g": CategoryTheme(
        accent=(168, 85, 247),
        accent_light=(233, 213, 255),
        accent_soft_bg=(168, 85, 247, 42),
        bg_top=(16, 18, 44),
        bg_bottom=(28, 26, 62),
        glow_rgb=(147, 51, 234),
    ),
    "category_h": CategoryTheme(
        accent=(244, 114, 182),
        accent_light=(251, 207, 232),
        accent_soft_bg=(244, 114, 182, 42),
        bg_top=(18, 18, 42),
        bg_bottom=(30, 26, 58),
        glow_rgb=(219, 39, 119),
    ),
    "category_i": CategoryTheme(
        accent=(52, 211, 153),
        accent_light=(167, 243, 208),
        accent_soft_bg=(52, 211, 153, 42),
        bg_top=(8, 24, 40),
        bg_bottom=(14, 38, 54),
        glow_rgb=(5, 150, 105),
    ),
    "club_summary": CategoryTheme(
        accent=(96, 165, 250),
        accent_light=(191, 219, 254),
        accent_soft_bg=(96, 165, 250, 38),
        bg_top=(10, 20, 38),
        bg_bottom=(16, 30, 52),
        glow_rgb=(59, 130, 246),
    ),
}

_TEXT_PRIMARY = (248, 250, 252, 255)
_TEXT_SECONDARY = (186, 204, 226, 255)
_TEXT_MUTED = (138, 160, 188, 255)
_PANEL_FILL = (15, 31, 56, 226)
_PANEL_SUB_FILL = (20, 40, 70, 218)
_PANEL_BORDER = (56, 86, 128, 145)
_DIVIDER_COLOR = (71, 102, 145, 125)

_ROLE_FALLBACK_FILENAMES: Dict[str, Tuple[str, ...]] = {
    "display_extrabold": (
        "PlusJakartaSans-800.ttf",
        "Inter-Bold.ttf",
        "Roboto-Bold.ttf",
        "NotoSans-Bold.ttf",
    ),
    "display_bold": (
        "PlusJakartaSans-700.ttf",
        "Inter-Bold.ttf",
        "Roboto-Bold.ttf",
        "NotoSans-Bold.ttf",
    ),
    "body_bold": (
        "Inter-Bold.ttf",
        "Roboto-Bold.ttf",
        "NotoSans-Bold.ttf",
    ),
    "body_semibold": (
        "Inter-SemiBold.ttf",
        "Inter-Bold.ttf",
        "Roboto-Medium.ttf",
        "NotoSans-SemiBold.ttf",
    ),
    "body_medium": (
        "Inter-Medium.ttf",
        "Inter-Regular.ttf",
        "Roboto-Regular.ttf",
        "NotoSans-Regular.ttf",
    ),
    "body_regular": (
        "Inter-Regular.ttf",
        "Roboto-Regular.ttf",
        "NotoSans-Regular.ttf",
    ),
    "mono_bold": (
        "JetBrainsMono-700.ttf",
        "Inter-Bold.ttf",
        "Roboto-Bold.ttf",
        "NotoSans-Bold.ttf",
    ),
    "mono_medium": (
        "JetBrainsMono-500.ttf",
        "Inter-Medium.ttf",
        "Roboto-Regular.ttf",
        "NotoSans-Regular.ttf",
    ),
}


class _StrictFontRegistry:
    """
    Türkçe karakter destekli fontları Django `settings.CLUB_CARDS_FONTS` /
    `settings.CLUB_CARDS_FONT_DIR` (veya açık `font_dir`/`font_paths`) üzerinden yükler.
    Hiçbir rol için sessiz fallback yapmaz; eksik fontta `FontConfigurationError` fırlatır.
    """

    def __init__(
        self,
        *,
        font_dir: Optional[Union[str, Path]] = None,
        font_paths: Optional[Mapping[str, Union[str, Path]]] = None,
    ) -> None:
        settings_fonts: Dict[str, Path] = {}
        settings_font_dir: Optional[Path] = None

        try:
            from django.conf import settings as dj_settings

            if dj_settings.configured:
                raw_map = getattr(dj_settings, "CLUB_CARDS_FONTS", None)
                if isinstance(raw_map, Mapping):
                    settings_fonts = {str(k): Path(v) for k, v in raw_map.items()}
                raw_dir = getattr(dj_settings, "CLUB_CARDS_FONT_DIR", None)
                if raw_dir:
                    settings_font_dir = Path(raw_dir)
        except Exception:
            pass

        explicit_paths = {str(k): Path(v) for k, v in (font_paths or {}).items()}
        active_dir = Path(font_dir) if font_dir is not None else settings_font_dir

        # Django settings yapısız standalone çalışmada proje içi varsayılan font dizinini dene
        if active_dir is None and not explicit_paths and not settings_fonts:
            repo_root = Path(__file__).resolve().parent.parent.parent
            candidate_default = repo_root / "swim_mobile_app" / "assets" / "fonts"
            if candidate_default.is_dir():
                active_dir = candidate_default

        self._resolved: Dict[str, Path] = {}
        self._cache: Dict[Tuple[str, int], ImageFont.FreeTypeFont] = {}

        missing_details: List[str] = []
        for role, filenames in _ROLE_FALLBACK_FILENAMES.items():
            resolved_path: Optional[Path] = None

            # 1. Açık constructor font_paths
            if role in explicit_paths:
                cand = explicit_paths[role]
                if cand.is_file():
                    resolved_path = cand
                else:
                    missing_details.append(f"{role} -> {cand}")
                    continue

            # 2. Açık constructor font_dir (settings'i override eder)
            if resolved_path is None and font_dir is not None:
                d_path = Path(font_dir)
                for fn in filenames:
                    cand = d_path / fn
                    if cand.is_file():
                        resolved_path = cand
                        break

            # 3. Django settings.CLUB_CARDS_FONTS
            if resolved_path is None and font_dir is None and role in settings_fonts:
                cand = settings_fonts[role]
                if cand.is_file():
                    resolved_path = cand

            # 4. active_dir içinde Inter / Roboto / Noto Sans / PlusJakartaSans arama
            if resolved_path is None and active_dir is not None and active_dir.is_dir():
                for fn in filenames:
                    cand = active_dir / fn
                    if cand.is_file():
                        resolved_path = cand
                        break

            if resolved_path is None:
                missing_details.append(
                    f"{role} (arananlar: {', '.join(filenames)} | dizin: {active_dir})"
                )
            else:
                self._resolved[role] = resolved_path

        if missing_details:
            raise FontConfigurationError(
                "Türkçe karakter destekli kart fontları bulunamadı. "
                "Lütfen settings.CLUB_CARDS_FONT_DIR veya settings.CLUB_CARDS_FONTS ayarlarını "
                "Inter / Roboto / Noto Sans TTF dosyalarına yönlendirin. Eksikler:\n  - "
                + "\n  - ".join(missing_details)
            )

    def get(self, role: str, size: int) -> ImageFont.FreeTypeFont:
        key = (role, int(size))
        if key in self._cache:
            return self._cache[key]
        path = self._resolved[role]
        try:
            font = ImageFont.truetype(str(path), size=int(size))
        except Exception as exc:
            raise FontConfigurationError(f"Font dosyası yüklenemedi: {path} ({exc})") from exc
        self._cache[key] = font
        return font


def _tr_upper(text: str) -> str:
    trans = str.maketrans({"i": "İ", "ı": "I", "ş": "Ş", "ğ": "Ğ", "ü": "Ü", "ö": "Ö", "ç": "Ç"})
    return (text or "").translate(trans).upper()


def _club_initials(club_name: str) -> str:
    stop_words = {"VE", "SPOR", "KULÜBÜ", "KULUBU", "SK", "GSK", "GENÇLİK", "GENCLIK", "DERNEĞİ"}
    tokens = [t for t in re.split(r"[\s\-/.,()]+", _tr_upper(club_name)) if t]
    meaningful = [t for t in tokens if t not in stop_words]
    chosen = meaningful if meaningful else tokens
    if not chosen:
        return "SK"
    if len(chosen) == 1:
        return chosen[0][:3]
    return "".join(t[0] for t in chosen[:3])[:3]


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> Tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return (int(bbox[2] - bbox[0]), int(bbox[3] - bbox[1]))


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    max_lines: int = 3,
) -> List[str]:
    words = (text or "").strip().split()
    if not words:
        return []

    lines: List[str] = []
    current = words[0]
    consumed_words = 1
    for w in words[1:]:
        candidate = f"{current} {w}"
        if _text_size(draw, candidate, font)[0] <= max_width:
            current = candidate
            consumed_words += 1
        else:
            lines.append(current)
            if len(lines) >= max_lines:
                break
            current = w
            consumed_words += 1

    if len(lines) < max_lines:
        lines.append(current)

    if consumed_words < len(words) and lines:
        last = lines[-1]
        while last and _text_size(draw, f"{last}…", font)[0] > max_width:
            last = last[:-1].rstrip()
        lines[-1] = f"{last}…" if last else "…"

    fixed: List[str] = []
    for ln in lines[:max_lines]:
        if _text_size(draw, ln, font)[0] <= max_width:
            fixed.append(ln)
        else:
            trimmed = ln
            while trimmed and _text_size(draw, f"{trimmed}…", font)[0] > max_width:
                trimmed = trimmed[:-1]
            fixed.append(f"{trimmed}…" if trimmed else ln[:1])
    return fixed


class ClubCardRenderer:
    """
    Tek şablon sınıflı, boyut parametreli (`post`: 1080×1080, `story`: 1080×1920)
    kurumsal kulüp başarı kartı PNG üreticisi.
    """

    def __init__(
        self,
        *,
        brand_label: str = "TYF VERİ ANALİTİĞİ",
        brand_sublabel: str = "ADİL KULÜP BAŞARI MOTORU",
        font_dir: Optional[Union[str, Path]] = None,
        font_paths: Optional[Mapping[str, Union[str, Path]]] = None,
    ) -> None:
        self.brand_label = brand_label
        self.brand_sublabel = brand_sublabel
        self.fonts = _StrictFontRegistry(font_dir=font_dir, font_paths=font_paths)

    # ------------------------------------------------------------------
    # Arka Plan ve Ortak Grafik Bileşenleri
    # ------------------------------------------------------------------
    def _create_background(self, width: int, height: int, theme: CategoryTheme) -> Image.Image:
        y_ratio = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
        top = np.asarray(theme.bg_top, dtype=np.float32)
        bot = np.asarray(theme.bg_bottom, dtype=np.float32)
        grad = top * (1.0 - y_ratio) + bot * y_ratio
        img_arr = np.broadcast_to(grad[:, None, :], (height, width, 3)).copy()

        yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
        cx1, cy1, r1 = width * 0.86, height * 0.14, width * 0.65
        dist1 = np.sqrt(((xx - cx1) / r1) ** 2 + ((yy - cy1) / r1) ** 2)
        glow1 = np.clip(1.0 - dist1, 0.0, 1.0) ** 2.2 * 0.28

        cx2, cy2, r2 = width * 0.12, height * 0.88, width * 0.58
        dist2 = np.sqrt(((xx - cx2) / r2) ** 2 + ((yy - cy2) / r2) ** 2)
        glow2 = np.clip(1.0 - dist2, 0.0, 1.0) ** 2.4 * 0.16

        glow_rgb = np.asarray(theme.glow_rgb, dtype=np.float32)
        img_arr += (glow1 + glow2)[:, :, None] * glow_rgb[None, None, :]
        img_arr = np.clip(img_arr, 0, 255).astype(np.uint8)

        base_rgba = Image.fromarray(img_arr, mode="RGB").convert("RGBA")
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        lane_color = (*theme.accent, 14)
        for lx in range(90, width, 150):
            odraw.line([(lx, 0), (lx, height)], fill=lane_color, width=1)
        odraw.rectangle([0, 0, width, 8], fill=(*theme.accent, 255))

        # RGB'ye çevir ki ImageDraw.Draw(canvas, "RGBA") gerçek alfa harmanlama yapsın
        return Image.alpha_composite(base_rgba, overlay).convert("RGB")

    def _draw_pill(
        self,
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        text: str,
        font: ImageFont.FreeTypeFont,
        *,
        bg_color: Tuple[int, int, int, int],
        text_color: Tuple[int, int, int, int],
        border_color: Optional[Tuple[int, int, int, int]] = None,
        pad_x: int = 18,
        pad_y: int = 9,
    ) -> Tuple[int, int]:
        tw, th = _text_size(draw, text, font)
        w = tw + 2 * pad_x
        h = th + 2 * pad_y
        draw.rounded_rectangle(
            [x, y, x + w, y + h],
            radius=h // 2,
            fill=bg_color,
            outline=border_color,
            width=2 if border_color else 0,
        )
        bbox = draw.textbbox((0, 0), text, font=font)
        tx = x + pad_x - bbox[0]
        ty = y + (h - (bbox[3] - bbox[1])) // 2 - bbox[1]
        draw.text((tx, ty), text, font=font, fill=text_color)
        return (w, h)

    def _paste_club_badge(
        self,
        canvas: Image.Image,
        x: int,
        y: int,
        size: int,
        club_name: str,
        theme: CategoryTheme,
        logo_path: Optional[Union[str, Path]] = None,
        logo_image: Optional[Image.Image] = None,
    ) -> None:
        badge = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(badge)

        loaded_logo: Optional[Image.Image] = None
        if logo_image is not None:
            loaded_logo = logo_image.convert("RGBA")
        elif logo_path:
            p = Path(logo_path)
            if p.is_file():
                try:
                    loaded_logo = Image.open(p).convert("RGBA")
                except Exception:
                    loaded_logo = None

        if loaded_logo is not None:
            bdraw.ellipse(
                [0, 0, size - 1, size - 1],
                fill=(248, 250, 252, 255),
                outline=(*theme.accent, 230),
                width=4,
            )
            inner = int(size * 0.72)
            lw, lh = loaded_logo.size
            scale = min(inner / max(1, lw), inner / max(1, lh))
            nw = max(1, int(round(lw * scale)))
            nh = max(1, int(round(lh * scale)))
            resized = loaded_logo.resize((nw, nh), Image.Resampling.LANCZOS)
            badge.alpha_composite(resized, ((size - nw) // 2, (size - nh) // 2))
        else:
            bdraw.rounded_rectangle(
                [0, 0, size - 1, size - 1],
                radius=int(size * 0.24),
                fill=(18, 38, 68, 245),
                outline=(*theme.accent, 230),
                width=3,
            )
            bdraw.rounded_rectangle(
                [7, 7, size - 8, size - 8],
                radius=int(size * 0.18),
                fill=(*theme.accent, 34),
            )
            initials = _club_initials(club_name)
            fsize = int(size * (0.36 if len(initials) <= 2 else 0.30))
            mfont = self.fonts.get("display_extrabold", fsize)
            bbox = bdraw.textbbox((0, 0), initials, font=mfont)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            bdraw.text(
                ((size - tw) // 2 - bbox[0], (size - th) // 2 - bbox[1]),
                initials,
                font=mfont,
                fill=(*theme.accent_light, 255),
            )

        canvas.paste(badge, (x, y), badge)

    def _draw_progress_bar(
        self,
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        width: int,
        height: int,
        percentile: float,
        theme: CategoryTheme,
    ) -> None:
        pct = max(3.0, min(100.0, float(percentile)))
        radius = height // 2
        draw.rounded_rectangle([x, y, x + width, y + height], radius=radius, fill=(30, 52, 86, 230))
        fill_w = max(height, int(round(width * (pct / 100.0))))
        draw.rounded_rectangle([x, y, x + fill_w, y + height], radius=radius, fill=(*theme.accent, 255))
        dot_r = max(3, height // 2 - 1)
        dot_cx = min(x + width - dot_r, x + fill_w - dot_r)
        dot_cy = y + height // 2
        draw.ellipse(
            [dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r],
            fill=(*theme.accent_light, 255),
        )

    @staticmethod
    def _format_scope_rank(scope_info: Optional[Dict[str, Any]]) -> Tuple[str, str]:
        """(sıra_metni, yüzdelik_metni) döner; `rank_available=False` ise açıkça belirtir."""
        if not scope_info:
            return ("—", "")
        if not scope_info.get("rank_available"):
            tot = scope_info.get("total_clubs", 0)
            return (f"n={tot} (<5)", "Sıralama Yok")
        rk = scope_info["rank"]
        tot = scope_info["total_clubs"]
        pct = scope_info["percentile"]
        return (f"#{rk} / {tot}", f"%{pct:.1f}")

    @staticmethod
    def _format_highlight_banner(highlight_rank: Dict[str, Any], sample_n: int) -> str:
        rk = int(highlight_rank["rank"])
        tot = int(highlight_rank["total_clubs"])
        pct = float(highlight_rank["percentile"])
        scope_label = highlight_rank.get("scope_label") or "Lig"
        top_p = max(1, int(math.ceil(100.0 - pct)))
        if pct >= 50.0:
            return f"{scope_label}: {rk}. Sıra / {tot} Kulüp  ·  En İyi %{top_p}  ·  n={sample_n}"
        return f"{scope_label}: {rk}. Sıra / {tot} Kulüp  ·  %{pct:.1f} Dilim  ·  n={sample_n}"

    def _fit_club_title_font(
        self,
        draw: ImageDraw.ImageDraw,
        club_name: str,
        max_width: int,
        base_size: int,
        min_size: int = 24,
    ) -> Tuple[ImageFont.FreeTypeFont, List[str], int]:
        """Uzun kulüp adlarını otomatik küçülterek en fazla 2 satıra temiz sığdırır."""
        size = base_size
        while size >= min_size:
            font = self.fonts.get("display_extrabold", size)
            lines = _wrap_text(draw, club_name, font, max_width, max_lines=2)
            # Kırpma ("…") oluşmadıysa bu punto ideal
            if lines and not lines[-1].endswith("…"):
                return (font, lines, size)
            size -= 3
        font = self.fonts.get("display_extrabold", min_size)
        return (font, _wrap_text(draw, club_name, font, max_width, max_lines=2), min_size)

    def _draw_two_line_footnote(
        self,
        draw: ImageDraw.ImageDraw,
        card_data: Dict[str, Any],
        x: int,
        y: int,
        width: int,
        font_size: int = 16,
    ) -> None:
        draw.line([(x, y), (x + width, y)], fill=_DIVIDER_COLOR, width=1)
        fn_lines_obj = card_data.get("methodology_footnote_lines") or {}
        line1 = str(fn_lines_obj.get("line1") or card_data.get("methodology_footnote") or "")
        line2 = str(fn_lines_obj.get("line2") or "")
        league_basis = str(fn_lines_obj.get("league_basis") or card_data.get("league_basis") or "")

        f_foot = self.fonts.get("body_regular", font_size)
        f_foot_m = self.fonts.get("body_medium", font_size)
        fy = y + 14

        for ln in _wrap_text(draw, line1, f_foot, width, max_lines=2):
            draw.text((x, fy), ln, font=f_foot, fill=_TEXT_MUTED)
            fy += font_size + 6

        if line2:
            second_full = f"{line2}  Lig: {league_basis}." if league_basis else line2
            for ln in _wrap_text(draw, second_full, f_foot_m, width, max_lines=2):
                draw.text((x, fy), ln, font=f_foot_m, fill=_TEXT_SECONDARY)
                fy += font_size + 6

    # ------------------------------------------------------------------
    # 1080 × 1080 (Instagram Post)
    # ------------------------------------------------------------------
    def _render_post(
        self,
        card_data: Dict[str, Any],
        theme: CategoryTheme,
        logo_path: Optional[Union[str, Path]] = None,
        logo_image: Optional[Image.Image] = None,
    ) -> Image.Image:
        W, H = CARD_DIMENSIONS["post"]
        M = 56
        canvas = self._create_background(W, H, theme)
        draw = ImageDraw.Draw(canvas, "RGBA")

        is_summary = card_data.get("card_type") == "club_summary"
        league = card_data.get("league") or {}
        league_name = league.get("name") or "Gelişim Ligi"
        league_range = league.get("range_label") or ""
        province = (card_data.get("province") or "").strip()
        club_name = (card_data.get("club_name") or "Kulüp").strip()
        meet = card_data.get("meet") or {}

        # 1. ÜST ŞERİT
        y = 42
        f_pill = self.fonts.get("body_semibold", 19)
        pill_text = _tr_upper(f"{league_name}  ·  {league_range}" if league_range else league_name)
        pw, _ = self._draw_pill(
            draw,
            M,
            y,
            pill_text,
            f_pill,
            bg_color=theme.accent_soft_bg,
            text_color=(*theme.accent_light, 255),
            border_color=(*theme.accent, 200),
            pad_x=16,
            pad_y=8,
        )
        if province and (M + pw + 170) < (W - M - 210):
            self._draw_pill(
                draw,
                M + pw + 10,
                y,
                _tr_upper(province),
                f_pill,
                bg_color=(30, 48, 78, 220),
                text_color=_TEXT_PRIMARY,
                border_color=_PANEL_BORDER,
                pad_x=14,
                pad_y=8,
            )

        f_brand = self.fonts.get("display_bold", 18)
        bw, _ = _text_size(draw, self.brand_label, f_brand)
        draw.text((W - M - bw, y + 8), self.brand_label, font=f_brand, fill=_TEXT_MUTED)

        # 2. KULÜP KİMLİK BÖLÜMÜ
        y = 106
        badge_size = 108
        self._paste_club_badge(
            canvas, M, y, badge_size, club_name, theme, logo_path=logo_path, logo_image=logo_image
        )
        text_x = M + badge_size + 24
        text_max_w = W - M - text_x

        f_club, club_lines, c_size = self._fit_club_title_font(draw, club_name, text_max_w, base_size=36)
        cy = y + (4 if len(club_lines) == 2 else 14)
        for line in club_lines:
            draw.text((text_x, cy), line, font=f_club, fill=_TEXT_PRIMARY)
            cy += c_size + 6

        meet_meta = "  ·  ".join(p for p in [meet.get("name"), meet.get("start_date")] if p)
        f_meet = self.fonts.get("body_medium", 19)
        m_lines = _wrap_text(draw, meet_meta, f_meet, text_max_w, max_lines=1)
        if m_lines:
            draw.text((text_x, cy + 4), m_lines[0], font=f_meet, fill=_TEXT_SECONDARY)

        # 3. HERO KARTI
        hero_y = 240
        hero_h = 372 if not is_summary else 330
        draw.rounded_rectangle(
            [M, hero_y, W - M, hero_y + hero_h],
            radius=28,
            fill=_PANEL_FILL,
            outline=(*theme.accent, 150),
            width=2,
        )
        draw.rounded_rectangle(
            [M + 2, hero_y + 26, M + 10, hero_y + hero_h - 26],
            radius=4,
            fill=(*theme.accent, 255),
        )

        inner_x = M + 38
        inner_w = W - 2 * M - 76

        # Kategori başlığı + sağda güven/EB rozeti
        self._draw_pill(
            draw,
            inner_x,
            hero_y + 26,
            card_data.get("badge") or "BAŞARI KARTI",
            self.fonts.get("body_semibold", 19),
            bg_color=theme.accent_soft_bg,
            text_color=(*theme.accent_light, 255),
            pad_x=16,
            pad_y=7,
        )

        hero_metric = card_data.get("hero_metric") or {}
        hero_val = str(hero_metric.get("value") or "—")
        hero_lbl = str(hero_metric.get("label") or "")
        hero_ci = str(hero_metric.get("ci_display") or "")
        hero_sub = str(hero_metric.get("subtitle") or "")

        f_hero = self.fonts.get("mono_bold", 94 if len(hero_val) <= 6 else 78)
        val_y = hero_y + 78
        val_bbox = draw.textbbox((inner_x, val_y), hero_val, font=f_hero)
        hv_w = int(val_bbox[2] - val_bbox[0])
        val_bottom = int(val_bbox[3])
        draw.text((inner_x, val_y), hero_val, font=f_hero, fill=_TEXT_PRIMARY)

        # KPI Etiketi + Güven Alt Sınırı (sağ yanında)
        lbl_x = inner_x + hv_w + 26
        if lbl_x + 210 < W - M - 30:
            f_hlbl = self.fonts.get("body_bold", 25)
            lbl_lines = _wrap_text(draw, hero_lbl, f_hlbl, (W - M - 36) - lbl_x, max_lines=2)
            ly = int(val_bbox[1]) + 4
            for ln in lbl_lines:
                draw.text((lbl_x, ly), ln, font=f_hlbl, fill=(*theme.accent_light, 255))
                ly += 31
            if hero_ci:
                f_ci = self.fonts.get("mono_medium", 19)
                ci_lines = _wrap_text(draw, hero_ci, f_ci, (W - M - 36) - lbl_x, max_lines=1)
                if ci_lines:
                    draw.text((lbl_x, ly + 4), ci_lines[0], font=f_ci, fill=_TEXT_SECONDARY)

        f_hsub = self.fonts.get("body_medium", 21)
        sub_lines = _wrap_text(draw, hero_sub, f_hsub, inner_w, max_lines=2)
        sy = val_bottom + 18
        for ln in sub_lines:
            draw.text((inner_x, sy), ln, font=f_hsub, fill=_TEXT_SECONDARY)
            sy += 28

        # Sıralama + Yüzdelik çubuğu (yalnızca başarı kartlarında; Takım Özeti'nde ASLA yok)
        highlight_rank = card_data.get("highlight_rank")
        transparency = card_data.get("transparency") or {}
        if not is_summary and highlight_rank and highlight_rank.get("rank_available"):
            bar_label_y = hero_y + hero_h - 82
            sample_n = int(transparency.get("n") or 0)
            banner = self._format_highlight_banner(highlight_rank, sample_n)
            draw.text(
                (inner_x, bar_label_y),
                banner,
                font=self.fonts.get("body_semibold", 20),
                fill=(*theme.accent_light, 255),
            )
            pct_str = f"%{highlight_rank['percentile']:.1f}"
            pw_t, _ = _text_size(draw, pct_str, self.fonts.get("mono_bold", 21))
            draw.text(
                (inner_x + inner_w - pw_t, bar_label_y),
                pct_str,
                font=self.fonts.get("mono_bold", 21),
                fill=_TEXT_PRIMARY,
            )
            self._draw_progress_bar(
                draw,
                inner_x,
                bar_label_y + 36,
                inner_w,
                16,
                float(highlight_rank["percentile"]),
                theme,
            )
        elif is_summary:
            draw.text(
                (inner_x, hero_y + hero_h - 54),
                "Sıralama ve yüzdelik üretilmemiştir — yalnızca ham tanımlayıcı takım verileri",
                font=self.fonts.get("body_semibold", 19),
                fill=(*theme.accent_light, 255),
            )

        # 4. İKİNCİL METRİK KUTULARI
        sec_stats: List[Dict[str, str]] = list(card_data.get("secondary_stats") or [])
        grid_y = hero_y + hero_h + 20
        n_cols = min(4, max(1, len(sec_stats)))
        gap = 16
        tile_w = (W - 2 * M - gap * (n_cols - 1)) // n_cols
        tile_h = 122 if not is_summary else 160

        for idx, st in enumerate(sec_stats[:n_cols]):
            tx = M + idx * (tile_w + gap)
            draw.rounded_rectangle(
                [tx, grid_y, tx + tile_w, grid_y + tile_h],
                radius=20,
                fill=_PANEL_SUB_FILL,
                outline=_PANEL_BORDER,
                width=1,
            )
            f_st_lbl = self.fonts.get("body_medium", 18)
            val_str = str(st["value"])
            f_st_val = self.fonts.get("mono_bold", 32 if len(val_str) <= 9 else 23)
            ly = grid_y + 18
            for ln in _wrap_text(draw, str(st["label"]), f_st_lbl, tile_w - 28, max_lines=2):
                draw.text((tx + 18, ly), ln, font=f_st_lbl, fill=_TEXT_MUTED)
                ly += 22
            draw.text((tx + 18, grid_y + tile_h - 54), val_str, font=f_st_val, fill=_TEXT_PRIMARY)

        # 5. 3 KIRILIMLI SIRALAMA BANDI (yalnızca başarı kartlarında)
        if not is_summary:
            rankings = card_data.get("rankings") or {}
            strip_y = grid_y + tile_h + 18
            strip_h = 108
            draw.rounded_rectangle(
                [M, strip_y, W - M, strip_y + strip_h],
                radius=20,
                fill=_PANEL_FILL,
                outline=_PANEL_BORDER,
                width=1,
            )
            scopes = [
                ("TÜRKİYE GENEL", rankings.get("turkiye_genel")),
                (_tr_upper(league_name), rankings.get("lig_bazli")),
                (_tr_upper(f"{province} İL") if province else "İL BAZLI", rankings.get("il_bazli")),
            ]
            col_w = (W - 2 * M) // 3
            for i, (sc_lbl, sc_info) in enumerate(scopes):
                sx = M + i * col_w
                if i > 0:
                    draw.line([(sx, strip_y + 20), (sx, strip_y + strip_h - 20)], fill=_DIVIDER_COLOR, width=2)
                f_sl = self.fonts.get("body_semibold", 16)
                sl_lines = _wrap_text(draw, sc_lbl, f_sl, col_w - 30, max_lines=1)
                draw.text((sx + 20, strip_y + 16), sl_lines[0] if sl_lines else sc_lbl, font=f_sl, fill=_TEXT_MUTED)

                rk_str, pct_str = self._format_scope_rank(sc_info)
                is_avail = bool(sc_info and sc_info.get("rank_available"))
                draw.text(
                    (sx + 20, strip_y + 46),
                    rk_str,
                    font=self.fonts.get("mono_bold", 26 if is_avail else 20),
                    fill=_TEXT_PRIMARY if is_avail else _TEXT_MUTED,
                )
                if pct_str:
                    f_sp = self.fonts.get("body_medium", 16 if not is_avail else 18)
                    pw_s, _ = _text_size(draw, pct_str, f_sp)
                    draw.text(
                        (sx + col_w - 20 - pw_s, strip_y + 52),
                        pct_str,
                        font=f_sp,
                        fill=(*theme.accent_light, 255) if is_avail else _TEXT_MUTED,
                    )
            foot_y = strip_y + strip_h + 22
        else:
            foot_y = grid_y + tile_h + 36

        # 6. ZORUNLU 2 SATIRLI METODOLOJİ DİPNOTU + LİG TANIMI
        self._draw_two_line_footnote(draw, card_data, M, foot_y, W - 2 * M, font_size=16)
        return canvas

    # ------------------------------------------------------------------
    # 1080 × 1920 (Instagram Story — Üst/Alt Güvenli Alan Korumalı)
    # ------------------------------------------------------------------
    def _render_story(
        self,
        card_data: Dict[str, Any],
        theme: CategoryTheme,
        logo_path: Optional[Union[str, Path]] = None,
        logo_image: Optional[Image.Image] = None,
    ) -> Image.Image:
        W, H = CARD_DIMENSIONS["story"]
        M = 64
        canvas = self._create_background(W, H, theme)
        draw = ImageDraw.Draw(canvas, "RGBA")

        is_summary = card_data.get("card_type") == "club_summary"
        league = card_data.get("league") or {}
        league_name = league.get("name") or "Gelişim Ligi"
        league_range = league.get("range_label") or ""
        province = (card_data.get("province") or "").strip()
        club_name = (card_data.get("club_name") or "Kulüp").strip()
        meet = card_data.get("meet") or {}

        # Üst güvenli alan başlangıcı (y=155)
        y = 155
        header_txt = f"{self.brand_label}  ·  {self.brand_sublabel}"
        f_brand = self.fonts.get("display_bold", 21)
        bw, _ = _text_size(draw, header_txt, f_brand)
        draw.text(((W - bw) // 2, y), header_txt, font=f_brand, fill=_TEXT_MUTED)

        y = 202
        f_pill = self.fonts.get("body_semibold", 21)
        pill_text = _tr_upper(
            f"{league_name}  ·  {province}" if province else f"{league_name}  ·  {league_range}"
        )
        ptw, _ = _text_size(draw, pill_text, f_pill)
        self._draw_pill(
            draw,
            max(M, (W - (ptw + 44)) // 2),
            y,
            pill_text,
            f_pill,
            bg_color=theme.accent_soft_bg,
            text_color=(*theme.accent_light, 255),
            border_color=(*theme.accent, 200),
            pad_x=22,
            pad_y=10,
        )

        # Logo / Monogram
        y = 280
        badge_size = 148
        self._paste_club_badge(
            canvas,
            (W - badge_size) // 2,
            y,
            badge_size,
            club_name,
            theme,
            logo_path=logo_path,
            logo_image=logo_image,
        )

        # Kulüp Adı (otomatik küçültme + ortalanmış satır kırma)
        y = y + badge_size + 26
        f_club, club_lines, c_size = self._fit_club_title_font(draw, club_name, W - 2 * M, base_size=42)
        for ln in club_lines:
            lw, _ = _text_size(draw, ln, f_club)
            draw.text(((W - lw) // 2, y), ln, font=f_club, fill=_TEXT_PRIMARY)
            y += c_size + 10

        meet_line = "  ·  ".join(p for p in [meet.get("name"), meet.get("start_date")] if p)
        f_meet = self.fonts.get("body_medium", 21)
        y += 4
        for ln in _wrap_text(draw, meet_line, f_meet, W - 2 * M, max_lines=2):
            lw, _ = _text_size(draw, ln, f_meet)
            draw.text(((W - lw) // 2, y), ln, font=f_meet, fill=_TEXT_SECONDARY)
            y += 28

        # HERO KARTI
        hero_y = max(610, y + 24)
        hero_h = 430 if not is_summary else 340
        draw.rounded_rectangle(
            [M, hero_y, W - M, hero_y + hero_h],
            radius=32,
            fill=_PANEL_FILL,
            outline=(*theme.accent, 165),
            width=2,
        )

        inner_x = M + 40
        inner_w = W - 2 * M - 80
        self._draw_pill(
            draw,
            inner_x,
            hero_y + 30,
            card_data.get("badge") or "BAŞARI KARTI",
            self.fonts.get("body_semibold", 21),
            bg_color=theme.accent_soft_bg,
            text_color=(*theme.accent_light, 255),
            pad_x=18,
            pad_y=9,
        )

        hero_metric = card_data.get("hero_metric") or {}
        hero_val = str(hero_metric.get("value") or "—")
        hero_lbl = str(hero_metric.get("label") or "")
        hero_ci = str(hero_metric.get("ci_display") or "")
        hero_sub = str(hero_metric.get("subtitle") or "")

        f_hero = self.fonts.get("mono_bold", 104 if len(hero_val) <= 6 else 86)
        val_y = hero_y + 92
        val_bbox = draw.textbbox((inner_x, val_y), hero_val, font=f_hero)
        val_bottom = int(val_bbox[3])
        draw.text((inner_x, val_y), hero_val, font=f_hero, fill=_TEXT_PRIMARY)

        lbl_y = val_bottom + 16
        draw.text((inner_x, lbl_y), hero_lbl, font=self.fonts.get("body_bold", 27), fill=(*theme.accent_light, 255))
        if hero_ci:
            ci_w, _ = _text_size(draw, hero_ci, self.fonts.get("mono_medium", 20))
            if (inner_x + inner_w - ci_w) > (inner_x + 320):
                draw.text(
                    (inner_x + inner_w - ci_w, lbl_y + 5),
                    hero_ci,
                    font=self.fonts.get("mono_medium", 20),
                    fill=_TEXT_SECONDARY,
                )

        sy = lbl_y + 38
        for ln in _wrap_text(draw, hero_sub, self.fonts.get("body_medium", 22), inner_w, max_lines=2):
            draw.text((inner_x, sy), ln, font=self.fonts.get("body_medium", 22), fill=_TEXT_SECONDARY)
            sy += 29

        highlight_rank = card_data.get("highlight_rank")
        transparency = card_data.get("transparency") or {}
        if not is_summary and highlight_rank and highlight_rank.get("rank_available"):
            bar_y = hero_y + hero_h - 62
            sample_n = int(transparency.get("n") or 0)
            draw.text(
                (inner_x, bar_y - 34),
                self._format_highlight_banner(highlight_rank, sample_n),
                font=self.fonts.get("body_semibold", 21),
                fill=_TEXT_PRIMARY,
            )
            self._draw_progress_bar(
                draw, inner_x, bar_y + 6, inner_w, 18, float(highlight_rank["percentile"]), theme
            )

        # 3 KIRILIMLI SIRALAMA KARTI (yalnızca başarı kartlarında)
        cur_y = hero_y + hero_h + 24
        if not is_summary:
            rankings = card_data.get("rankings") or {}
            rk_h = 282
            draw.rounded_rectangle(
                [M, cur_y, W - M, cur_y + rk_h],
                radius=28,
                fill=_PANEL_FILL,
                outline=_PANEL_BORDER,
                width=1,
            )
            draw.text(
                (M + 36, cur_y + 22),
                "KIRILIM BAZLI OBJEKTİF SIRALAMA",
                font=self.fonts.get("body_semibold", 18),
                fill=_TEXT_MUTED,
            )
            scopes = [
                ("Türkiye Genel", rankings.get("turkiye_genel")),
                (league_name, rankings.get("lig_bazli")),
                (f"{province} İl Sıralaması" if province else "İl Sıralaması", rankings.get("il_bazli")),
            ]
            row_y = cur_y + 64
            bar_w = W - 2 * M - 72
            for sc_lbl, sc_info in scopes:
                draw.text((M + 36, row_y), sc_lbl, font=self.fonts.get("body_semibold", 21), fill=_TEXT_PRIMARY)
                rk_str, pct_str = self._format_scope_rank(sc_info)
                is_avail = bool(sc_info and sc_info.get("rank_available"))
                right_txt = f"{rk_str}  ·  {pct_str}" if pct_str else rk_str
                rw, _ = _text_size(draw, right_txt, self.fonts.get("mono_medium", 20))
                draw.text(
                    (W - M - 36 - rw, row_y + 2),
                    right_txt,
                    font=self.fonts.get("mono_medium", 20),
                    fill=(*theme.accent_light, 255) if is_avail else _TEXT_MUTED,
                )
                pct_val = float(sc_info["percentile"]) if is_avail else 0.0
                if is_avail:
                    self._draw_progress_bar(draw, M + 36, row_y + 34, bar_w, 12, pct_val, theme)
                else:
                    draw.rounded_rectangle(
                        [M + 36, row_y + 34, M + 36 + bar_w, row_y + 46],
                        radius=6,
                        fill=(30, 52, 86, 160),
                    )
                row_y += 68
            cur_y += rk_h + 24

        # 2×2 İKİNCİL METRİK IZGARASI
        sec_stats: List[Dict[str, str]] = list(card_data.get("secondary_stats") or [])
        if len(sec_stats) < 4 and not is_summary and transparency:
            existing_labels = {str(s.get("label", "")).lower() for s in sec_stats}
            if not any("geçerli start" in lbl for lbl in existing_labels):
                sec_stats.append(
                    {
                        "label": "Geçerli Start",
                        "value": str(transparency.get("valid_starts") or "—"),
                    }
                )
            else:
                sec_stats.append(
                    {
                        "label": "Yüzdelik Dilim",
                        "value": f"%{transparency['percentile']:.1f}"
                        if transparency.get("percentile") is not None
                        else "—",
                    }
                )
        gap = 18
        tile_w = (W - 2 * M - gap) // 2
        tile_h = 122
        for idx, st in enumerate(sec_stats[:4]):
            col, row = idx % 2, idx // 2
            tx = M + col * (tile_w + gap)
            ty = cur_y + row * (tile_h + gap)
            draw.rounded_rectangle(
                [tx, ty, tx + tile_w, ty + tile_h],
                radius=22,
                fill=_PANEL_SUB_FILL,
                outline=_PANEL_BORDER,
                width=1,
            )
            draw.text((tx + 24, ty + 20), str(st["label"]), font=self.fonts.get("body_medium", 19), fill=_TEXT_MUTED)
            val_str = str(st["value"])
            draw.text(
                (tx + 24, ty + 54),
                val_str,
                font=self.fonts.get("mono_bold", 34 if len(val_str) <= 9 else 25),
                fill=_TEXT_PRIMARY,
            )

        # 2 SATIRLI METODOLOJİ DİPNOTU (IG Story alt güvenli alanının üstünde)
        foot_y = min(H - 220, cur_y + 2 * (tile_h + gap) + 22)
        self._draw_two_line_footnote(draw, card_data, M, foot_y, W - 2 * M, font_size=17)
        return canvas

    # ------------------------------------------------------------------
    # Genel Arayüz
    # ------------------------------------------------------------------
    def render_image(
        self,
        card_data: Dict[str, Any],
        *,
        card_format: CardFormat = "post",
        logo_path: Optional[Union[str, Path]] = None,
        logo_image: Optional[Image.Image] = None,
    ) -> Image.Image:
        if card_format not in CARD_DIMENSIONS:
            raise ValueError(
                f"Desteklenmeyen kart formatı: {card_format!r}. 'post' (1080x1080) veya 'story' (1080x1920) seçin."
            )
        cat_key = str(card_data.get("category") or "club_summary")
        theme = CATEGORY_THEMES.get(cat_key, CATEGORY_THEMES["club_summary"])
        if card_format == "story":
            return self._render_story(card_data, theme, logo_path=logo_path, logo_image=logo_image)
        return self._render_post(card_data, theme, logo_path=logo_path, logo_image=logo_image)

    def render_png_bytes(
        self,
        card_data: Dict[str, Any],
        *,
        card_format: CardFormat = "post",
        logo_path: Optional[Union[str, Path]] = None,
        logo_image: Optional[Image.Image] = None,
    ) -> bytes:
        img = self.render_image(
            card_data,
            card_format=card_format,
            logo_path=logo_path,
            logo_image=logo_image,
        )
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return buf.getvalue()

    def render_to_file(
        self,
        card_data: Dict[str, Any],
        output_path: Union[str, Path],
        *,
        card_format: CardFormat = "post",
        logo_path: Optional[Union[str, Path]] = None,
        logo_image: Optional[Image.Image] = None,
    ) -> Path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        img = self.render_image(
            card_data,
            card_format=card_format,
            logo_path=logo_path,
            logo_image=logo_image,
        )
        img.save(out, format="PNG", optimize=True)
        return out


def render_club_card(
    card_data: Dict[str, Any],
    output_path: Optional[Union[str, Path]] = None,
    *,
    card_format: CardFormat = "post",
    logo_path: Optional[Union[str, Path]] = None,
    font_dir: Optional[Union[str, Path]] = None,
) -> Union[Path, bytes]:
    renderer = ClubCardRenderer(font_dir=font_dir)
    if output_path is not None:
        return renderer.render_to_file(
            card_data, output_path, card_format=card_format, logo_path=logo_path
        )
    return renderer.render_png_bytes(
        card_data, card_format=card_format, logo_path=logo_path
    )
