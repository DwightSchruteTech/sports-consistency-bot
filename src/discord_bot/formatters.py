"""Discord embed & CSV formatters for consistency_engine results."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import discord

from consistency_engine.domain.enums import InjuryStatus
from consistency_engine.domain.models import (
    CompareResult,
    ConsistencyResult,
    LadderResult,
    MatchupResult,
    PlayerEvaluationResult,
    ScannerResult,
    ScannerRow,
    SplitsResult,
    StreakResult,
    SyncStatusSummary,
)
from consistency_engine.graphics.theme import DISCLAIMER_TEXT, format_sync_timestamp_ct

_ET_TZ = ZoneInfo("America/New_York")

COLOR_HIT = discord.Color.from_rgb(34, 197, 94)
COLOR_STRONG = discord.Color.from_rgb(56, 189, 248)
COLOR_WARN = discord.Color.from_rgb(245, 158, 11)
COLOR_MISS = discord.Color.from_rgb(239, 68, 68)


def parse_date_input(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().lower()
    today_et = datetime.now(_ET_TZ).date()
    if s == "today":
        return today_et.strftime("%Y-%m-%d")
    if s == "tomorrow":
        return (today_et + timedelta(days=1)).strftime("%Y-%m-%d")
    if s == "yesterday":
        return (today_et - timedelta(days=1)).strftime("%Y-%m-%d")
    datetime.strptime(raw.strip(), "%Y-%m-%d")
    return raw.strip()


def _injury_badge(status: InjuryStatus | None) -> str:
    if status is None or status == InjuryStatus.ACTIVE:
        return ""
    return f" `[{status.value[:1]}]`"


def build_player_embed(result: PlayerEvaluationResult) -> discord.Embed:
    color = COLOR_HIT if result.hit_rate >= 70 else (COLOR_WARN if result.hit_rate >= 50 else COLOR_MISS)
    pos = f" • {result.position}" if result.position else ""
    inj = _injury_badge(result.injury_status)
    title = f"{result.player_name} ({result.team_abbr}{pos}){inj} — {result.condition_text}"

    embed = discord.Embed(title=title, color=color)

    badge_str = ""
    if result.passes_min_hit_rate is True:
        badge_str = " | **PASSES TARGET**"
    elif result.passes_min_hit_rate is False:
        badge_str = " | **BELOW TARGET**"

    exact_note = (
        f" *(includes {result.exact_line_hits} exact-line hit(s))*"
        if result.exact_line_hits > 0
        else ""
    )
    embed.add_field(
        name=f"Hit Rate ({result.window_label})",
        value=f"**{result.hits}/{result.eligible_games}** ({result.hit_rate:.1f}%){badge_str}{exact_note}",
        inline=False,
    )

    std_str = f"{result.std_dev:g}" if result.std_dev is not None else "N/A"
    embed.add_field(
        name="Summary Stats",
        value=(
            f"Mean: **{result.mean:g}** | Median: **{result.median:g}** | "
            f"StdDev: **{std_str}** | Min/Max: **{result.min_val:g} / {result.max_val:g}**"
        ),
        inline=False,
    )

    streak_str = f"**{result.current_streak}W** (Best: {result.longest_streak}W)"
    if result.current_miss_streak > 0:
        streak_str += f" | Cold: {result.current_miss_streak}L"
    dnp_str = f" | DNPs Excluded: **{result.dnp_games_excluded}**" if result.dnp_games_excluded else ""
    embed.add_field(name="Streaks & Eligibility", value=f"{streak_str}{dnp_str}", inline=False)

    # Compact splits strip
    split_parts = []
    for sp in result.splits:
        if sp.games > 0 and sp.hit_rate is not None:
            split_parts.append(f"**{sp.label}:** {sp.hits}/{sp.games} ({sp.hit_rate:.0f}%)")
    if split_parts:
        embed.add_field(name="Quick Splits", value=" • ".join(split_parts), inline=False)

    # Recent game log (up to 10 rows)
    if result.games:
        lines = []
        for g in result.games[:10]:
            mark = "✅" if g.hit else "❌"
            loc = "vs" if g.is_home else "@"
            val_s = f"{int(g.value)}" if g.value == int(g.value) else f"{g.value:g}"
            extra = f" ({g.minutes:.0f}m)" if g.minutes is not None else ""
            lines.append(f"{mark} `{g.game_date[5:]}` {loc} `{g.opponent_abbr:<3}` — **{val_s}**{extra}")
        embed.add_field(name="Recent Played Games", value="\n".join(lines), inline=False)

    if result.warnings:
        embed.add_field(name="Notes", value="\n".join(f"• {w}" for w in result.warnings), inline=False)

    sync_ct = format_sync_timestamp_ct(result.data_updated_at)
    embed.set_footer(text=f"Synced: {sync_ct} • Equality counts as hit on >= & integer lines • {DISCLAIMER_TEXT}")
    return embed


def build_scanner_embed(
    result: ScannerResult,
    page: int = 0,
    page_size: int = 10,
) -> discord.Embed:
    total_pages = max(1, (len(result.rows) + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))
    start = page * page_size
    chunk: list[ScannerRow] = result.rows[start : start + page_size]

    embed = discord.Embed(
        title=f"{result.league.value} Slate Scanner — {result.condition_text}",
        description=(
            f"Slate: **{result.target_date}** ({result.slate_games_count} games) • "
            f"Window: **L{result.last_n}** • Min Hit Rate: **{result.min_hit_rate:g}%** • "
            f"Matches: **{len(result.rows)}** (of {result.total_candidates_scanned} scanned)"
        ),
        color=COLOR_STRONG,
    )

    if not chunk:
        embed.add_field(
            name="No Matches",
            value="No players on this slate met the selected condition and filters.",
            inline=False,
        )
    else:
        lines = []
        for idx, row in enumerate(chunk, start=start + 1):
            loc = "vs" if row.is_home else "@"
            inj = _injury_badge(row.injury_status)
            lines.append(
                f"`{idx:>2}.` **{row.player_name}** ({row.team_abbr} {loc} {row.opponent_abbr}){inj} — "
                f"**{row.hits}/{row.eligible_games}** (`{row.hit_rate:.0f}%`) • "
                f"Avg `{row.mean:g}` • Streak `{row.current_streak}W`"
            )
        embed.add_field(name=f"Results (Page {page + 1}/{total_pages})", value="\n".join(lines), inline=False)

    if result.warnings:
        embed.add_field(name="Notes", value="\n".join(f"• {w}" for w in result.warnings), inline=False)

    sync_ct = format_sync_timestamp_ct(result.data_updated_at)
    embed.set_footer(text=f"Synced: {sync_ct} • {DISCLAIMER_TEXT}")
    return embed


def build_consistency_embed(result: ConsistencyResult) -> discord.Embed:
    embed = discord.Embed(
        title=f"{result.league.value} Consistency Sheet — {result.window_description}",
        description=(
            f"Slate Date: **{result.target_date}** ({result.slate_games_count} games) • "
            f"Entries: **{len(result.rows)}**"
        ),
        color=COLOR_HIT,
    )
    q_players = [
        f"{r.player_name} ({r.injury_status.value})"
        for r in result.rows
        if r.injury_status in {InjuryStatus.QUESTIONABLE, InjuryStatus.DOUBTFUL}
    ]
    if q_players:
        embed.add_field(
            name="Injury Caveats (Not Hidden)",
            value=", ".join(q_players[:10]),
            inline=False,
        )
    if result.warnings:
        embed.add_field(name="Notes", value="\n".join(f"• {w}" for w in result.warnings), inline=False)

    sync_ct = format_sync_timestamp_ct(result.data_updated_at)
    embed.set_footer(text=f"Synced: {sync_ct} • Source: {result.data_source} • {DISCLAIMER_TEXT}")
    return embed


def build_ladder_embed(result: LadderResult) -> discord.Embed:
    embed = discord.Embed(
        title=f"{result.player_name} ({result.team_abbr}) — {result.stat_label} Ladder ({result.window_label})",
        description=f"Eligible Games: **{result.eligible_games}** | Mean: **{result.mean:g}** | Median: **{result.median:g}** | Range: **{result.min_val:g}–{result.max_val:g}**",
        color=COLOR_STRONG,
    )
    if result.steps:
        lines = [
            f"`{s.condition_text:<14}` **{s.hits}/{s.games}** (`{s.hit_rate:.1f}%`) • Streak `{s.current_streak}W`"
            for s in result.steps
        ]
        embed.add_field(name="Threshold Staircase", value="\n".join(lines), inline=False)
    if result.warnings:
        embed.add_field(name="Notes", value="\n".join(f"• {w}" for w in result.warnings), inline=False)
    sync_ct = format_sync_timestamp_ct(result.data_updated_at)
    embed.set_footer(text=f"Synced: {sync_ct} • {DISCLAIMER_TEXT}")
    return embed


def build_streaks_embed(result: StreakResult) -> discord.Embed:
    kind = "Cold Miss Streaks" if result.cold else "Hot Hit Streaks"
    embed = discord.Embed(
        title=f"{result.league.value} Active {kind}",
        description=f"Slate Date: **{result.target_date}** • Showing top {len(result.rows)}",
        color=COLOR_MISS if result.cold else COLOR_HIT,
    )
    if not result.rows:
        embed.add_field(name="No Active Streaks", value="No players met the minimum streak length.", inline=False)
    else:
        lines = []
        for idx, r in enumerate(result.rows[:15], start=1):
            opp = f" vs {r.opponent_abbr}" if r.opponent_abbr else ""
            tag = "L" if r.is_cold else "W"
            lines.append(
                f"`{idx:>2}.` **{r.player_name}** ({r.team_abbr}{opp}) — `{r.condition_text}` • "
                f"**{r.streak}{tag}** (Season {r.season_hits}/{r.season_games} = {r.season_hit_rate:.0f}%)"
            )
        embed.add_field(name="Leaderboard", value="\n".join(lines), inline=False)
    sync_ct = format_sync_timestamp_ct(result.data_updated_at)
    embed.set_footer(text=f"Synced: {sync_ct} • {DISCLAIMER_TEXT}")
    return embed


def build_compare_embed(result: CompareResult) -> discord.Embed:
    embed = discord.Embed(
        title=f"{result.league.value} Compare — {result.condition_text} ({result.window_label})",
        color=COLOR_STRONG,
    )
    for p in result.players:
        embed.add_field(
            name=f"{p.player_name} ({p.team_abbr})",
            value=(
                f"Hit Rate: **{p.hits}/{p.eligible_games}** (`{p.hit_rate:.1f}%`)\n"
                f"Mean: **{p.mean:g}** | Median: **{p.median:g}** | Min/Max: **{p.min_val:g}/{p.max_val:g}**\n"
                f"Streak: **{p.current_streak}W** (Best {p.longest_streak}W)"
            ),
            inline=True,
        )
    sync_ct = format_sync_timestamp_ct(result.data_updated_at)
    embed.set_footer(text=f"Synced: {sync_ct} • {DISCLAIMER_TEXT}")
    return embed


def build_splits_embed(result: SplitsResult) -> discord.Embed:
    embed = discord.Embed(
        title=f"{result.player_name} ({result.team_abbr}) — Splits for {result.condition_text}",
        color=COLOR_STRONG,
    )
    lines = []
    for sp in result.splits:
        if sp.games == 0 or sp.hit_rate is None:
            lines.append(f"`{sp.label:<10}` No games")
        else:
            lines.append(
                f"`{sp.label:<10}` **{sp.hits}/{sp.games}** (`{sp.hit_rate:.1f}%`) • Mean `{sp.mean:g}`"
            )
    embed.add_field(name="Split Breakdown", value="\n".join(lines), inline=False)
    sync_ct = format_sync_timestamp_ct(result.data_updated_at)
    embed.set_footer(text=f"Synced: {sync_ct} • {DISCLAIMER_TEXT}")
    return embed


def build_matchup_embed(result: MatchupResult) -> discord.Embed:
    embed = discord.Embed(
        title=f"{result.player_name} ({result.team_abbr}) vs {result.opponent_abbr} — {result.condition_text}",
        description=f"Opponent: **{result.opponent_name}**",
        color=COLOR_STRONG,
    )
    if result.opponent_avg_allowed_to_pos is not None:
        lg_str = f" (League Avg: `{result.league_avg_allowed_to_pos:g}`)" if result.league_avg_allowed_to_pos is not None else ""
        embed.add_field(
            name=f"Opponent Defensive Context ({result.opponent_games_sample} games)",
            value=f"Avg {result.stat_code} allowed to position: **{result.opponent_avg_allowed_to_pos:g}**{lg_str}",
            inline=False,
        )
    h2h = result.h2h_evaluation
    if h2h and h2h.eligible_games > 0:
        lines = [
            f"{'✅' if g.hit else '❌'} `{g.game_date}` {'vs' if g.is_home else '@'} {g.opponent_abbr} — **{g.value:g}**"
            for g in h2h.games[:8]
        ]
        embed.add_field(
            name=f"H2H History ({h2h.hits}/{h2h.eligible_games} = {h2h.hit_rate:.1f}%)",
            value="\n".join(lines),
            inline=False,
        )
    else:
        embed.add_field(name="H2H History", value="No indexed H2H games found.", inline=False)
    if result.warnings:
        embed.add_field(name="Notes", value="\n".join(f"• {w}" for w in result.warnings), inline=False)
    sync_ct = format_sync_timestamp_ct(result.data_updated_at)
    embed.set_footer(text=f"Synced: {sync_ct} • {DISCLAIMER_TEXT}")
    return embed


def build_status_embed(statuses: list[SyncStatusSummary]) -> discord.Embed:
    embed = discord.Embed(
        title="Sports Consistency Engine — Data & Sync Status",
        description="100% Free Local SQLite Cache + ESPN Public JSON Feed",
        color=COLOR_STRONG,
    )
    for st in statuses:
        sync_ct = format_sync_timestamp_ct(st.last_sync_at)
        embed.add_field(
            name=f"{st.league.value} ({st.provider})",
            value=(
                f"Last Sync: **{sync_ct}** (`{st.last_status or 'never'}`)\n"
                f"Teams: **{st.teams_count}** | Players: **{st.players_count}**\n"
                f"Games: **{st.games_count}** (Final: **{st.final_games_count}**)\n"
                f"Stat Rows: **{st.stat_rows_count}** | Injuries: **{st.injuries_count}**"
            ),
            inline=True,
        )
    embed.set_footer(text=f"Note: ESPN JSON endpoints are unofficial and subject to upstream changes. • {DISCLAIMER_TEXT}")
    return embed


# ------------------------------------------------------------------
# CSV Builders
# ------------------------------------------------------------------


def player_result_to_csv(result: PlayerEvaluationResult) -> io.BytesIO:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["player", "team", "league", "stat", "threshold", "operator", "game_date", "location", "opponent", "value", "hit", "exact_line_hit", "minutes"])
    for g in result.games:
        writer.writerow([
            result.player_name,
            result.team_abbr,
            result.league.value,
            result.stat_code,
            result.threshold,
            result.operator.value,
            g.game_date,
            "HOME" if g.is_home else "AWAY",
            g.opponent_abbr,
            g.value,
            g.hit,
            g.exact_line_hit,
            g.minutes if g.minutes is not None else "",
        ])
    return io.BytesIO(buf.getvalue().encode("utf-8"))


def scanner_result_to_csv(result: ScannerResult) -> io.BytesIO:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["player", "team", "opponent", "home", "position", "injury", "stat", "condition", "hits", "games", "hit_rate", "mean", "min", "max", "streak", "margin"])
    for r in result.rows:
        writer.writerow([
            r.player_name, r.team_abbr, r.opponent_abbr, r.is_home, r.position or "",
            r.injury_status.value if r.injury_status else "", result.stat_code, result.condition_text,
            r.hits, r.eligible_games, r.hit_rate, r.mean, r.min_val, r.max_val, r.current_streak, r.margin,
        ])
    return io.BytesIO(buf.getvalue().encode("utf-8"))


def consistency_result_to_csv(result: ConsistencyResult) -> io.BytesIO:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["player", "team", "opponent", "home", "position", "injury", "stat", "condition", "hits", "games", "hit_rate", "streak", "mean", "min"])
    for r in result.rows:
        writer.writerow([
            r.player_name, r.team_abbr, r.opponent_abbr, r.is_home, r.position or "",
            r.injury_status.value if r.injury_status else "", r.stat_code, r.condition_text,
            r.hits, r.games, r.hit_rate, r.streak, r.mean, r.min_val,
        ])
    return io.BytesIO(buf.getvalue().encode("utf-8"))


def ladder_result_to_csv(result: LadderResult) -> io.BytesIO:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["player", "team", "stat", "window", "condition", "threshold", "hits", "games", "hit_rate", "streak"])
    for s in result.steps:
        writer.writerow([
            result.player_name, result.team_abbr, result.stat_code, result.window_label,
            s.condition_text, s.threshold, s.hits, s.games, s.hit_rate, s.current_streak,
        ])
    return io.BytesIO(buf.getvalue().encode("utf-8"))
