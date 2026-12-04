"""Template C: Pillow Dark-Theme Multi-Threshold Staircase Graphic (/ladder)."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw

from consistency_engine.domain.models import LadderResult
from consistency_engine.graphics.theme import (
    ACCENT_HIT,
    ACCENT_HIT_BG,
    ACCENT_MISS,
    ACCENT_MISS_BG,
    ACCENT_STRONG,
    ACCENT_STRONG_BG,
    ACCENT_WARN,
    ACCENT_WARN_BG,
    BG_CANVAS,
    BG_CARD,
    BG_PILL,
    BORDER_SUBTLE,
    DISCLAIMER_TEXT,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    draw_rounded_pill,
    format_sync_timestamp_ct,
    load_font,
    load_team_logo,
)


def _bar_colors(hit_rate: float) -> tuple[str, str]:
    if hit_rate >= 90.0:
        return ACCENT_HIT, ACCENT_HIT_BG
    if hit_rate >= 70.0:
        return ACCENT_STRONG, ACCENT_STRONG_BG
    if hit_rate >= 50.0:
        return ACCENT_WARN, ACCENT_WARN_BG
    return ACCENT_MISS, ACCENT_MISS_BG


def render_ladder_card(
    result: LadderResult,
    assets_dir: Path | None = None,
) -> bytes:
    """Render dark-theme multi-threshold staircase PNG for /ladder."""
    assets_str = str(assets_dir) if assets_dir else None
    steps = result.steps
    width = 1000
    header_h = 154
    row_h = 56
    row_gap = 10
    footer_h = 64
    body_h = max(120, len(steps) * (row_h + row_gap) + 12)
    height = header_h + body_h + footer_h

    img = Image.new("RGB", (width, height), BG_CANVAS)
    draw = ImageDraw.Draw(img)

    f_title = load_font("Inter-Bold.ttf", 28, assets_str)
    f_sub = load_font("Inter-SemiBold.ttf", 15, assets_str)
    f_cond = load_font("Inter-Bold.ttf", 16, assets_str)
    f_mono = load_font("JetBrainsMono-Bold.ttf", 16, assets_str)
    f_mono_sm = load_font("JetBrainsMono-Regular.ttf", 13, assets_str)
    f_footer = load_font("Inter-Regular.ttf", 13, assets_str)

    pad_x = 36

    # Logo + Header
    logo = load_team_logo(result.league, result.team_abbr, size=52, assets_dir=assets_str)
    draw.ellipse((pad_x - 2, 26, pad_x + 54, 82), fill=BG_CARD, outline=BORDER_SUBTLE)
    img.paste(logo, (pad_x + 1, 29), logo)

    draw.text((pad_x + 70, 24), f"{result.player_name} — {result.stat_label} Ladder", fill=TEXT_PRIMARY, font=f_title)
    pos_str = f" • {result.position}" if result.position else ""
    draw.text(
        (pad_x + 70, 60),
        f"{result.league.value} • {result.team_name}{pos_str} • {result.window_label} ({result.eligible_games} GP)",
        fill=TEXT_SECONDARY,
        font=f_sub,
    )

    # Summary strip
    summary_text = f"Mean {result.mean:g}  |  Median {result.median:g}  |  Range {result.min_val:g}–{result.max_val:g}"
    sw = int(draw.textlength(summary_text, font=f_mono_sm)) + 28
    draw_rounded_pill(draw, (pad_x, 96, pad_x + sw, 128), fill=BG_PILL, outline=BORDER_SUBTLE, radius=9)
    draw.text((pad_x + 14, 104), summary_text, fill=TEXT_SECONDARY, font=f_mono_sm)

    draw.rectangle((pad_x, 138, width - pad_x, 140), fill=BORDER_SUBTLE)

    # Staircase rows
    if not steps:
        draw_rounded_pill(draw, (pad_x, header_h, width - pad_x, header_h + 90), fill=BG_CARD, outline=BORDER_SUBTLE, radius=12)
        draw.text((pad_x + 24, header_h + 34), "No eligible games available for ladder evaluation.", fill=TEXT_SECONDARY, font=f_sub)
    else:
        cond_w = 172
        right_w = 196
        track_x0 = pad_x + cond_w + 18
        track_x1 = width - pad_x - right_w - 18
        track_w = track_x1 - track_x0

        for idx, step in enumerate(steps):
            y0 = header_h + idx * (row_h + row_gap)
            draw_rounded_pill(draw, (pad_x, y0, width - pad_x, y0 + row_h), fill=BG_CARD, outline=BORDER_SUBTLE, radius=11)

            fg, bg_tint = _bar_colors(step.hit_rate)
            # Condition pill
            draw_rounded_pill(draw, (pad_x + 10, y0 + 10, pad_x + cond_w, y0 + row_h - 10), fill=BG_PILL, outline=BORDER_SUBTLE, radius=8)
            cw = draw.textlength(step.condition_text, font=f_cond)
            draw.text((pad_x + 10 + (cond_w - 10 - cw) / 2, y0 + 18), step.condition_text, fill=TEXT_PRIMARY, font=f_cond)

            # Progress bar track
            ty0 = y0 + 16
            ty1 = y0 + row_h - 16
            draw_rounded_pill(draw, (track_x0, ty0, track_x1, ty1), fill="#0B0F17", outline=BORDER_SUBTLE, radius=8)
            fill_w = max(14, int(track_w * (step.hit_rate / 100.0))) if step.hit_rate > 0 else 0
            if fill_w > 0:
                draw_rounded_pill(draw, (track_x0, ty0, track_x0 + fill_w, ty1), fill=fg, radius=8)

            # Right metrics: 8/10 (80.0%) + streak pill
            ratio_txt = f"{step.hits}/{step.games} ({step.hit_rate:.0f}%)" if step.hit_rate.is_integer() else f"{step.hits}/{step.games} ({step.hit_rate:.1f}%)"
            draw.text((track_x1 + 16, y0 + 18), ratio_txt, fill=fg, font=f_mono)

            streak_txt = f"{step.current_streak}W"
            sx1 = width - pad_x - 62
            draw_rounded_pill(draw, (sx1, y0 + 13, width - pad_x - 12, y0 + row_h - 13), fill=bg_tint if step.current_streak > 0 else BG_PILL, outline=fg if step.current_streak > 0 else BORDER_SUBTLE, radius=7)
            stw = draw.textlength(streak_txt, font=f_mono_sm)
            draw.text((sx1 + (50 - stw) / 2, y0 + 20), streak_txt, fill=fg if step.current_streak > 0 else TEXT_MUTED, font=f_mono_sm)

    # Footer
    fy = height - 38
    draw.line((pad_x, fy - 12, width - pad_x, fy - 12), fill=BORDER_SUBTLE, width=1)
    sync_label = format_sync_timestamp_ct(result.data_updated_at)
    draw.text((pad_x, fy), f"Source: {result.data_source}  •  Synced: {sync_label}", fill=TEXT_MUTED, font=f_footer)
    rw = draw.textlength(DISCLAIMER_TEXT, font=f_footer)
    draw.text((width - pad_x - rw, fy), DISCLAIMER_TEXT, fill=TEXT_MUTED, font=f_footer)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
