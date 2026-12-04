"""Template A: Pillow Dark-Theme Consistency "HIT RATES" Sheet Renderer."""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from consistency_engine.domain.enums import DiscoveryMode, InjuryStatus
from consistency_engine.domain.models import ConsistencyHitRow, ConsistencyResult
from consistency_engine.graphics.theme import (
    ACCENT_HIT,
    ACCENT_HIT_BG,
    ACCENT_STRONG,
    ACCENT_STRONG_BG,
    ACCENT_WARN,
    ACCENT_WARN_BG,
    BG_CANVAS,
    BG_CARD,
    BG_CARD_ALT,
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


def _format_date_pill(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt.strftime("%b %-d, %Y").upper()
    except Exception:
        return date_str.upper()


def _truncate_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    max_width: int,
) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    trimmed = text
    while len(trimmed) > 3 and draw.textlength(trimmed + "...", font=font) > max_width:
        trimmed = trimmed[:-1]
    return trimmed + "..."


def render_hit_sheet(
    result: ConsistencyResult,
    assets_dir: Path | None = None,
) -> bytes:
    """Render a dark-theme '100% HIT RATES' / Consistency Sheet PNG."""
    assets_str = str(assets_dir) if assets_dir else None
    rows = result.rows
    two_col = len(rows) > 16
    width = 1600 if two_col else 1200
    header_h = 152
    footer_h = 68
    row_h = 68
    row_gap = 8

    if not rows:
        body_h = 180
    elif two_col:
        rows_per_col = (len(rows) + 1) // 2
        body_h = rows_per_col * (row_h + row_gap) + 12
    else:
        body_h = len(rows) * (row_h + row_gap) + 12

    height = header_h + body_h + footer_h
    img = Image.new("RGB", (width, height), BG_CANVAS)
    draw = ImageDraw.Draw(img)

    f_title = load_font("Inter-Bold.ttf", 34, assets_str)
    f_sub = load_font("Inter-SemiBold.ttf", 16, assets_str)
    f_player = load_font("Inter-Bold.ttf", 19, assets_str)
    f_meta = load_font("Inter-Regular.ttf", 14, assets_str)
    f_cond = load_font("Inter-Bold.ttf", 17, assets_str)
    f_mono = load_font("JetBrainsMono-Bold.ttf", 17, assets_str)
    f_mono_sm = load_font("JetBrainsMono-Regular.ttf", 13, assets_str)
    f_footer = load_font("Inter-Regular.ttf", 13, assets_str)

    pad_x = 40

    # Header league badge
    league_fill = "#1D4ED8" if result.league.value == "NBA" else "#15803D"
    draw_rounded_pill(draw, (pad_x, 34, pad_x + 76, 72), fill=league_fill, radius=10)
    lw = draw.textlength(result.league.value, font=f_cond)
    draw.text((pad_x + (76 - lw) / 2, 42), result.league.value, fill=TEXT_PRIMARY, font=f_cond)

    # Header title
    all_100 = bool(rows) and all(r.hit_rate >= 99.9 for r in rows)
    if result.mode == DiscoveryMode.CONSECUTIVE_STREAK:
        headline = f"{result.league.value} ACTIVE STREAK HIT RATES"
    elif all_100:
        headline = f"{result.league.value} 100% HIT RATES"
    else:
        headline = f"{result.league.value} TOP CONSISTENCY HIT RATES"

    draw.text((pad_x + 94, 32), headline, fill=TEXT_PRIMARY, font=f_title)
    draw.text(
        (pad_x + 94, 76),
        f"{result.slate_games_count} Slate Games • Auto-Discovered Meaningful Thresholds",
        fill=TEXT_SECONDARY,
        font=f_meta,
    )

    # Right-aligned date & mode pill
    mode_text = f"{_format_date_pill(result.target_date)}  •  {result.window_description}"
    pill_w = int(draw.textlength(mode_text, font=f_sub)) + 32
    pill_x1 = width - pad_x - pill_w
    draw_rounded_pill(
        draw,
        (pill_x1, 36, width - pad_x, 74),
        fill=BG_PILL,
        outline=ACCENT_STRONG,
        radius=12,
        width=1,
    )
    draw.text((pill_x1 + 16, 45), mode_text, fill=ACCENT_STRONG, font=f_sub)

    # Accent divider bar
    draw.rectangle((pad_x, 118, width - pad_x, 121), fill=BORDER_SUBTLE)
    draw.rectangle((pad_x, 118, pad_x + 260, 121), fill=ACCENT_HIT)

    if not rows:
        draw_rounded_pill(
            draw,
            (pad_x, header_h + 16, width - pad_x, header_h + 140),
            fill=BG_CARD,
            outline=BORDER_SUBTLE,
            radius=14,
        )
        empty_msg = "No players met the selected consistency criteria on this slate."
        ew = draw.textlength(empty_msg, font=f_player)
        draw.text(((width - ew) / 2, header_h + 64), empty_msg, fill=TEXT_SECONDARY, font=f_player)
    else:
        col_gap = 24
        col_w = (width - 2 * pad_x - col_gap) // 2 if two_col else (width - 2 * pad_x)
        rows_per_col = (len(rows) + 1) // 2 if two_col else len(rows)

        for idx, row in enumerate(rows):
            col_idx = idx // rows_per_col if two_col else 0
            row_in_col = idx % rows_per_col if two_col else idx
            x0 = pad_x + col_idx * (col_w + col_gap)
            y0 = header_h + row_in_col * (row_h + row_gap)
            _draw_hit_row(
                img=img,
                draw=draw,
                row=row,
                x0=x0,
                y0=y0,
                col_w=col_w,
                row_h=row_h,
                alt=(row_in_col % 2 == 1),
                league=result.league,
                assets_str=assets_str,
                f_player=f_player,
                f_meta=f_meta,
                f_cond=f_cond,
                f_mono=f_mono,
                f_mono_sm=f_mono_sm,
            )

    # Footer
    fy = height - 46
    draw.line((pad_x, fy - 12, width - pad_x, fy - 12), fill=BORDER_SUBTLE, width=1)
    sync_label = format_sync_timestamp_ct(result.data_updated_at)
    left_footer = f"Sports Consistency Engine  •  Source: {result.data_source}  •  Synced: {sync_label}"
    draw.text((pad_x, fy), left_footer, fill=TEXT_MUTED, font=f_footer)
    rw = draw.textlength(DISCLAIMER_TEXT, font=f_footer)
    draw.text((width - pad_x - rw, fy), DISCLAIMER_TEXT, fill=TEXT_MUTED, font=f_footer)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _draw_hit_row(
    *,
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    row: ConsistencyHitRow,
    x0: int,
    y0: int,
    col_w: int,
    row_h: int,
    alt: bool,
    league: object,
    assets_str: str | None,
    f_player: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    f_meta: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    f_cond: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    f_mono: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    f_mono_sm: ImageFont.ImageFont | ImageFont.FreeTypeFont,
) -> None:
    bg = BG_CARD_ALT if alt else BG_CARD
    draw_rounded_pill(
        draw,
        (x0, y0, x0 + col_w, y0 + row_h),
        fill=bg,
        outline=BORDER_SUBTLE,
        radius=12,
        width=1,
    )

    # Team Logo inside subtle circle
    logo_cx = x0 + 16
    logo_cy = y0 + (row_h - 42) // 2
    draw.ellipse((logo_cx - 2, logo_cy - 2, logo_cx + 44, logo_cy + 44), fill="#0B0F17", outline=BORDER_SUBTLE)
    logo = load_team_logo(league, row.team_abbr, size=38, assets_dir=assets_str)
    img.paste(logo, (logo_cx + 2, logo_cy + 2), logo)

    # Right-side Hit Badge (fixed width)
    badge_w = 136
    badge_x1 = x0 + col_w - 14 - badge_w
    badge_x2 = x0 + col_w - 14
    is_100 = row.hit_rate >= 99.9
    badge_bg = ACCENT_HIT_BG if is_100 else ACCENT_STRONG_BG
    badge_fg = ACCENT_HIT if is_100 else ACCENT_STRONG
    draw_rounded_pill(
        draw,
        (badge_x1, y0 + 11, badge_x2, y0 + row_h - 11),
        fill=badge_bg,
        outline=badge_fg,
        radius=10,
        width=1,
    )
    ratio_str = f"{row.hits}/{row.games}"
    pct_str = f"{row.hit_rate:.0f}%" if is_100 or row.hit_rate.is_integer() else f"{row.hit_rate:.1f}%"
    rw_txt = draw.textlength(ratio_str, font=f_mono)
    pw_txt = draw.textlength(pct_str, font=f_mono_sm)
    draw.text((badge_x1 + (badge_w - rw_txt) / 2, y0 + 15), ratio_str, fill=badge_fg, font=f_mono)
    draw.text((badge_x1 + (badge_w - pw_txt) / 2, y0 + 38), pct_str, fill=TEXT_PRIMARY, font=f_mono_sm)

    # Avg / Min micro column
    micro_w = 148
    micro_x1 = badge_x1 - 12 - micro_w
    avg_txt = f"Avg {row.mean:g}  |  Min {row.min_val:g}"
    streak_txt = f"Streak: {row.streak}W"
    draw.text((micro_x1, y0 + 16), avg_txt, fill=TEXT_SECONDARY, font=f_mono_sm)
    draw.text((micro_x1, y0 + 36), streak_txt, fill=TEXT_MUTED, font=f_mono_sm)

    # Condition pill
    cond_w = 166
    cond_x1 = micro_x1 - 16 - cond_w
    draw_rounded_pill(
        draw,
        (cond_x1, y0 + 14, cond_x1 + cond_w, y0 + row_h - 14),
        fill=BG_PILL,
        outline=ACCENT_STRONG,
        radius=10,
        width=1,
    )
    cond_txt = _truncate_text(draw, row.condition_text, f_cond, cond_w - 16)
    cw_txt = draw.textlength(cond_txt, font=f_cond)
    draw.text((cond_x1 + (cond_w - cw_txt) / 2, y0 + 23), cond_txt, fill=TEXT_PRIMARY, font=f_cond)

    # Player name & subtext
    text_x = logo_cx + 56
    max_name_w = max(120, cond_x1 - text_x - 16)
    name_txt = _truncate_text(draw, row.player_name, f_player, max_name_w)
    draw.text((text_x, y0 + 13), name_txt, fill=TEXT_PRIMARY, font=f_player)

    # Optional [Q]/[D] injury tag next to name
    if row.injury_status in {InjuryStatus.QUESTIONABLE, InjuryStatus.DOUBTFUL}:
        tag = "Q" if row.injury_status == InjuryStatus.QUESTIONABLE else "D"
        nw = draw.textlength(name_txt, font=f_player)
        tx = int(text_x + nw + 8)
        if tx + 24 < cond_x1:
            draw_rounded_pill(draw, (tx, y0 + 14, tx + 24, y0 + 34), fill=ACCENT_WARN_BG, outline=ACCENT_WARN, radius=6)
            draw.text((tx + 6, y0 + 16), tag, fill=ACCENT_WARN, font=f_mono_sm)

    vs_prefix = "vs" if row.is_home else "@"
    pos_part = f"{row.position} • " if row.position else ""
    extra_role = ""
    if row.avg_minutes is not None:
        extra_role = f" • {row.avg_minutes:.1f} MIN"
    elif row.avg_snap_pct is not None:
        extra_role = f" • {row.avg_snap_pct * 100:.0f}% SNAPS"

    sub_txt = f"{pos_part}{row.team_abbr} {vs_prefix} {row.opponent_abbr}{extra_role}"
    sub_txt = _truncate_text(draw, sub_txt, f_meta, max_name_w)
    draw.text((text_x, y0 + 39), sub_txt, fill=TEXT_SECONDARY, font=f_meta)
