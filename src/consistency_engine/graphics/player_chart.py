"""Template B: Dark-theme Matplotlib + Pillow Composite Game-Log Bar Chart (/player)."""

from __future__ import annotations

import io
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from matplotlib import font_manager
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch
from PIL import Image, ImageDraw

from consistency_engine.analytics.evaluator import format_threshold
from consistency_engine.domain.models import PlayerEvaluationResult
from consistency_engine.graphics.theme import (
    ACCENT_HIT,
    ACCENT_HIT_BG,
    ACCENT_MISS,
    ACCENT_MISS_BG,
    ACCENT_STRONG,
    ACCENT_WARN,
    BG_CANVAS,
    BG_CARD,
    BG_PILL,
    BORDER_SUBTLE,
    DISCLAIMER_TEXT,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    default_assets_dir,
    draw_rounded_pill,
    format_sync_timestamp_ct,
    load_font,
    load_team_logo,
)


def _register_mpl_fonts(assets_dir: Path | None = None) -> None:
    root = assets_dir or default_assets_dir()
    fonts_dir = root / "fonts"
    if fonts_dir.exists():
        for ttf in fonts_dir.glob("*.ttf"):
            try:
                font_manager.fontManager.addfont(str(ttf))
            except Exception:
                pass


def _short_date(game_date: str) -> str:
    parts = game_date.split("-")
    if len(parts) == 3:
        return f"{int(parts[1])}/{int(parts[2])}"
    return game_date


def render_player_chart(
    result: PlayerEvaluationResult,
    assets_dir: Path | None = None,
) -> bytes:
    """Render a 1200x680 dark-theme bar chart card for /player."""
    assets_path = assets_dir or default_assets_dir()
    assets_str = str(assets_path)
    _register_mpl_fonts(assets_path)

    width, height = 1200, 680
    canvas = Image.new("RGB", (width, height), BG_CANVAS)
    draw = ImageDraw.Draw(canvas)

    f_title = load_font("Inter-Bold.ttf", 28, assets_str)
    f_sub = load_font("Inter-SemiBold.ttf", 15, assets_str)
    f_kpi_lbl = load_font("Inter-SemiBold.ttf", 12, assets_str)
    f_kpi_val = load_font("JetBrainsMono-Bold.ttf", 20, assets_str)
    f_footer = load_font("Inter-Regular.ttf", 13, assets_str)

    pad_x = 36

    # Top header: Team Logo + Player Name + Condition Pill
    logo = load_team_logo(result.league, result.team_abbr, size=56, assets_dir=assets_str)
    draw.ellipse((pad_x - 2, 22, pad_x + 58, 82), fill=BG_CARD, outline=BORDER_SUBTLE)
    canvas.paste(logo, (pad_x + 1, 25), logo)

    pos_str = f" • {result.position}" if result.position else ""
    draw.text((pad_x + 74, 22), result.player_name, fill=TEXT_PRIMARY, font=f_title)
    draw.text(
        (pad_x + 74, 58),
        f"{result.league.value} • {result.team_name}{pos_str} • {result.window_label}",
        fill=TEXT_SECONDARY,
        font=f_sub,
    )

    # Condition pill on top right
    cond_txt = f"{result.condition_text}  ({result.window_label})"
    cw = int(draw.textlength(cond_txt, font=f_sub)) + 32
    cx1 = width - pad_x - cw
    draw_rounded_pill(draw, (cx1, 30, width - pad_x, 68), fill=BG_PILL, outline=ACCENT_STRONG, radius=11)
    draw.text((cx1 + 16, 40), cond_txt, fill=ACCENT_STRONG, font=f_sub)

    # 5 KPI Cards Row (y = 98..168)
    kpis = [
        (
            "HIT RATE",
            f"{result.hit_rate:.1f}% ({result.hits}/{result.eligible_games})",
            ACCENT_HIT if result.hit_rate >= 70 else (ACCENT_WARN if result.hit_rate >= 50 else ACCENT_MISS),
            ACCENT_HIT_BG if result.hit_rate >= 70 else (BG_CARD if result.hit_rate >= 50 else ACCENT_MISS_BG),
        ),
        ("MEAN", f"{result.mean:g}", TEXT_PRIMARY, BG_CARD),
        ("MEDIAN", f"{result.median:g}", TEXT_PRIMARY, BG_CARD),
        ("MIN / MAX", f"{result.min_val:g} / {result.max_val:g}", TEXT_PRIMARY, BG_CARD),
        (
            "STREAK",
            f"{result.current_streak}W (Best {result.longest_streak})",
            ACCENT_STRONG if result.current_streak > 0 else TEXT_SECONDARY,
            BG_CARD,
        ),
    ]
    kpi_gap = 12
    kpi_w = (width - 2 * pad_x - kpi_gap * (len(kpis) - 1)) // len(kpis)
    for i, (lbl, val, fg, bg) in enumerate(kpis):
        kx0 = pad_x + i * (kpi_w + kpi_gap)
        draw_rounded_pill(draw, (kx0, 98, kx0 + kpi_w, 166), fill=bg, outline=BORDER_SUBTLE, radius=10)
        draw.text((kx0 + 14, 108), lbl, fill=TEXT_SECONDARY, font=f_kpi_lbl)
        draw.text((kx0 + 14, 130), val, fill=fg, font=f_kpi_val)

    # Matplotlib Chart Area (y = 182..624) -> 1128 x 442 px
    chart_w_px = width - 2 * pad_x
    chart_h_px = 442
    dpi = 150
    fig = Figure(figsize=(chart_w_px / dpi, chart_h_px / dpi), dpi=dpi, facecolor=BG_CARD)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    ax.set_facecolor(BG_CARD)

    # Display chronologically oldest -> newest left-to-right (up to 25 bars for legibility)
    chron_games = list(reversed(result.games[:25]))
    if not chron_games:
        ax.text(
            0.5,
            0.5,
            "No eligible played games in this window",
            ha="center",
            va="center",
            color=TEXT_SECONDARY,
            fontsize=14,
            transform=ax.transAxes,
        )
        ax.set_xticks([])
        ax.set_yticks([])
    else:
        vals = [g.value for g in chron_games]
        xs = list(range(len(chron_games)))
        max_y = max(max(vals), result.threshold) * 1.18
        if max_y <= 0:
            max_y = 5.0

        ax.set_xlim(-0.6, len(chron_games) - 0.4)
        ax.set_ylim(0, max_y)
        ax.grid(axis="y", color=BORDER_SUBTLE, linestyle="-", linewidth=0.8, alpha=0.85, zorder=0)
        ax.set_axisbelow(True)

        bar_width = min(0.62, max(0.38, 6.5 / max(len(chron_games), 1)))
        for idx, g in enumerate(chron_games):
            color = ACCENT_HIT if g.hit else ACCENT_MISS
            edge = "#FDE047" if g.exact_line_hit else color
            lw = 1.6 if g.exact_line_hit else 0.0
            bar_h = max(g.value, max_y * 0.015) if g.value == 0 else g.value
            patch = FancyBboxPatch(
                (idx - bar_width / 2, 0),
                bar_width,
                bar_h,
                boxstyle="round,pad=0,rounding_size=0.18",
                facecolor=color,
                edgecolor=edge,
                linewidth=lw,
                zorder=3,
            )
            ax.add_patch(patch)
            val_label = f"{int(g.value)}" if g.value == int(g.value) else f"{g.value:g}"
            ax.text(
                idx,
                bar_h + max_y * 0.02,
                val_label,
                ha="center",
                va="bottom",
                color=TEXT_PRIMARY,
                fontsize=9.5 if len(chron_games) <= 15 else 8.0,
                fontweight="bold",
                zorder=4,
            )

        # Threshold dashed line
        ax.axhline(
            result.threshold,
            color=ACCENT_STRONG,
            linestyle="--",
            linewidth=1.8,
            zorder=5,
        )
        ax.text(
            len(chron_games) - 0.45,
            result.threshold + max_y * 0.022,
            f"Line: {format_threshold(result.threshold)}",
            ha="right",
            va="bottom",
            color=ACCENT_STRONG,
            fontsize=9,
            fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.25", facecolor=BG_PILL, edgecolor=ACCENT_STRONG, lw=0.9),
            zorder=6,
        )

        # Two-line X-axis labels
        tick_labels = []
        for g in chron_games:
            prefix = "vs" if g.is_home else "@"
            tick_labels.append(f"{prefix} {g.opponent_abbr}\n{_short_date(g.game_date)}")
        ax.set_xticks(xs)
        ax.set_xticklabels(
            tick_labels,
            color=TEXT_SECONDARY,
            fontsize=8.2 if len(chron_games) <= 14 else 6.8,
        )
        ax.tick_params(axis="y", colors=TEXT_SECONDARY, labelsize=9)
        ax.tick_params(axis="x", length=0, pad=6)

    for spine_name in ("top", "right"):
        ax.spines[spine_name].set_visible(False)
    ax.spines["left"].set_color(BORDER_SUBTLE)
    ax.spines["bottom"].set_color(BORDER_SUBTLE)
    fig.subplots_adjust(left=0.06, right=0.98, top=0.93, bottom=0.17)

    mpl_buf = io.BytesIO()
    fig.savefig(mpl_buf, format="png", facecolor=BG_CARD)
    mpl_buf.seek(0)
    chart_img = Image.open(mpl_buf).convert("RGB").resize((chart_w_px, chart_h_px), Image.Resampling.LANCZOS)

    # Border around chart panel
    draw_rounded_pill(draw, (pad_x - 1, 181, width - pad_x + 1, 181 + chart_h_px + 2), fill=BG_CARD, outline=BORDER_SUBTLE, radius=12)
    canvas.paste(chart_img, (pad_x, 182))

    # Footer
    fy = height - 38
    dnp_note = f"  •  {result.dnp_games_excluded} DNP excluded" if result.dnp_games_excluded > 0 else ""
    sync_label = format_sync_timestamp_ct(result.data_updated_at)
    left_footer = f"Source: {result.data_source}  •  Synced: {sync_label}{dnp_note}"
    draw.text((pad_x, fy), left_footer, fill=TEXT_MUTED, font=f_footer)
    rw = draw.textlength(DISCLAIMER_TEXT, font=f_footer)
    draw.text((width - pad_x - rw, fy), DISCLAIMER_TEXT, fill=TEXT_MUTED, font=f_footer)

    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()
