"""Side-by-side comparison dark-theme PNG chart for /compare."""

from __future__ import annotations

import io
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from PIL import Image, ImageDraw

from consistency_engine.domain.models import CompareResult
from consistency_engine.graphics.theme import (
    ACCENT_HIT,
    ACCENT_STRONG,
    ACCENT_WARN,
    BG_CANVAS,
    BG_CARD,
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

_PLAYER_COLORS = [ACCENT_STRONG, ACCENT_HIT, ACCENT_WARN]


def render_compare_chart(
    result: CompareResult,
    assets_dir: Path | None = None,
) -> bytes:
    assets_str = str(assets_dir or default_assets_dir())
    width, height = 1100, 620
    canvas = Image.new("RGB", (width, height), BG_CANVAS)
    draw = ImageDraw.Draw(canvas)

    f_title = load_font("Inter-Bold.ttf", 26, assets_str)
    f_sub = load_font("Inter-SemiBold.ttf", 14, assets_str)
    f_mono = load_font("JetBrainsMono-Bold.ttf", 18, assets_str)
    f_footer = load_font("Inter-Regular.ttf", 13, assets_str)

    pad_x = 36
    draw.text(
        (pad_x, 24),
        f"{result.league.value} Player Comparison — {result.condition_text} ({result.window_label})",
        fill=TEXT_PRIMARY,
        font=f_title,
    )

    # Player summary cards across top
    n = max(1, len(result.players))
    gap = 14
    card_w = (width - 2 * pad_x - gap * (n - 1)) // n
    for idx, p in enumerate(result.players):
        cx0 = pad_x + idx * (card_w + gap)
        color = _PLAYER_COLORS[idx % len(_PLAYER_COLORS)]
        draw_rounded_pill(draw, (cx0, 74, cx0 + card_w, 162), fill=BG_CARD, outline=color, radius=12, width=2)
        logo = load_team_logo(result.league, p.team_abbr, size=42, assets_dir=assets_str)
        canvas.paste(logo, (cx0 + 14, 88), logo)
        draw.text((cx0 + 66, 86), p.player_name, fill=TEXT_PRIMARY, font=f_sub)
        draw.text((cx0 + 66, 108), f"{p.team_abbr} • Mean {p.mean:g} • Streak {p.current_streak}W", fill=TEXT_SECONDARY, font=f_footer)
        draw.text((cx0 + 66, 130), f"{p.hit_rate:.1f}% ({p.hits}/{p.eligible_games})", fill=color, font=f_mono)

    # Matplotlib hit-rate & mean comparison bar chart
    chart_w, chart_h = width - 2 * pad_x, 382
    dpi = 150
    fig = Figure(figsize=(chart_w / dpi, chart_h / dpi), dpi=dpi, facecolor=BG_CARD)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    ax.set_facecolor(BG_CARD)

    names = [p.player_name.split(" ")[-1] for p in result.players]
    rates = [p.hit_rate for p in result.players]
    xs = list(range(len(names)))
    bars = ax.bar(xs, rates, width=0.45, color=_PLAYER_COLORS[: len(names)], zorder=3)
    ax.set_ylim(0, 115)
    ax.grid(axis="y", color=BORDER_SUBTLE, linewidth=0.8, zorder=0)
    ax.set_xticks(xs)
    ax.set_xticklabels(names, color=TEXT_PRIMARY, fontsize=11, fontweight="bold")
    ax.tick_params(axis="y", colors=TEXT_SECONDARY, labelsize=9)
    ax.set_ylabel("Hit Rate (%)", color=TEXT_SECONDARY, fontsize=10)
    for bar, p in zip(bars, result.players, strict=False):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 2.5,
            f"{p.hit_rate:.1f}%\n({p.hits}/{p.eligible_games})",
            ha="center",
            va="bottom",
            color=TEXT_PRIMARY,
            fontsize=9.5,
            fontweight="bold",
        )
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.spines["left"].set_color(BORDER_SUBTLE)
    ax.spines["bottom"].set_color(BORDER_SUBTLE)
    fig.subplots_adjust(left=0.08, right=0.97, top=0.92, bottom=0.14)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=BG_CARD)
    buf.seek(0)
    chart_img = Image.open(buf).convert("RGB").resize((chart_w, chart_h), Image.Resampling.LANCZOS)
    draw_rounded_pill(draw, (pad_x - 1, 179, width - pad_x + 1, 179 + chart_h + 2), fill=BG_CARD, outline=BORDER_SUBTLE, radius=12)
    canvas.paste(chart_img, (pad_x, 180))

    fy = height - 38
    sync_label = format_sync_timestamp_ct(result.data_updated_at)
    draw.text((pad_x, fy), f"Source: ESPN Public JSON  •  Synced: {sync_label}", fill=TEXT_MUTED, font=f_footer)
    rw = draw.textlength(DISCLAIMER_TEXT, font=f_footer)
    draw.text((width - pad_x - rw, fy), DISCLAIMER_TEXT, fill=TEXT_MUTED, font=f_footer)

    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()
