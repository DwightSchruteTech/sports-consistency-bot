"""Dark sports-analytics visual design tokens, font loader, and team logo loader."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

from consistency_engine.domain.enums import League

# Color tokens (Section 7.1)
BG_CANVAS = "#0B0F17"
BG_CARD = "#121826"
BG_CARD_ALT = "#161E2E"
BG_PILL = "#1E293B"
BORDER_SUBTLE = "#232D42"
TEXT_PRIMARY = "#F8FAFC"
TEXT_SECONDARY = "#94A3B8"
TEXT_MUTED = "#64748B"

ACCENT_HIT = "#22C55E"
ACCENT_HIT_BG = "#14532D"
ACCENT_STRONG = "#38BDF8"
ACCENT_STRONG_BG = "#0C4A6E"
ACCENT_MISS = "#EF4444"
ACCENT_MISS_BG = "#7F1D1D"
ACCENT_WARN = "#F59E0B"
ACCENT_WARN_BG = "#78350F"

DISCLAIMER_TEXT = "Historical frequencies only — not guaranteed probabilities"


def default_assets_dir() -> Path:
    candidate = Path(__file__).resolve().parents[3] / "assets"
    if candidate.exists():
        return candidate
    return Path.cwd() / "assets"


@lru_cache(maxsize=64)
def load_font(name: str, size: int, assets_dir: str | None = None) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    root = Path(assets_dir) if assets_dir else default_assets_dir()
    font_path = root / "fonts" / name
    if font_path.exists():
        return ImageFont.truetype(str(font_path), size=size)
    # System fallback
    for fallback in (
        f"/usr/share/fonts/truetype/macos/{name}",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(fallback).exists():
            return ImageFont.truetype(fallback, size=size)
    return ImageFont.load_default()


@lru_cache(maxsize=128)
def load_team_logo(
    league: League,
    team_abbr: str,
    size: int = 40,
    assets_dir: str | None = None,
) -> Image.Image:
    """Load pre-rasterized team PNG logo, or generate a crisp monogram fallback."""
    root = Path(assets_dir) if assets_dir else default_assets_dir()
    abbr_clean = (team_abbr or "UNK").strip()
    logo_path = root / "logos" / league.value.lower() / f"{abbr_clean.lower()}.png"
    if logo_path.exists():
        img = Image.open(logo_path).convert("RGBA")
        return img.resize((size, size), Image.Resampling.LANCZOS)

    # Fallback circular monogram badge
    badge = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(badge)
    draw.ellipse((1, 1, size - 2, size - 2), fill="#1E293B", outline="#38BDF8", width=2)
    font = load_font("Inter-Bold.ttf", max(10, int(size * 0.34)), assets_dir)
    text = abbr_clean[:3].upper()
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(((size - tw) / 2, (size - th) / 2 - bbox[1]), text, fill=TEXT_PRIMARY, font=font)
    return badge


def format_sync_timestamp_ct(iso_ts: str | None) -> str:
    if not iso_ts:
        return "Local Cache"
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        ct = dt.astimezone(ZoneInfo("America/Chicago"))
        return ct.strftime("%b %-d, %Y %-I:%M %p CT")
    except Exception:
        return iso_ts


def draw_rounded_pill(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int, int, int],
    fill: str,
    outline: str | None = None,
    radius: int = 10,
    width: int = 1,
) -> None:
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)
