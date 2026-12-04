"""Slate-wide commands: /scanner, /consistency, /streaks, /matchup."""

from __future__ import annotations

import asyncio
import io
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from consistency_engine.analytics import (
    ConsistencyFinder,
    MatchupEvaluator,
    SlateScanner,
    StreakFinder,
)
from consistency_engine.domain.enums import (
    DiscoveryMode,
    League,
    Operator,
    StatCategoryFilter,
)
from consistency_engine.domain.models import (
    ConsistencyQuery,
    MatchupQuery,
    ScannerQuery,
    StreakQuery,
)
from consistency_engine.graphics import render_hit_sheet
from discord_bot.cogs.player import (
    LEAGUE_CHOICES,
    OPERATOR_CHOICES,
    _ac_player,
    _ac_stat,
    _ac_team,
    _league_from_ns,
)
from discord_bot.formatters import (
    build_consistency_embed,
    build_matchup_embed,
    build_scanner_embed,
    build_streaks_embed,
    parse_date_input,
)
from discord_bot.views import ConsistencyView, ScannerPaginationView

if TYPE_CHECKING:
    from discord_bot.main import ConsistencyBot


async def _ac_position(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    bot: ConsistencyBot = interaction.client  # type: ignore[assignment]
    return bot.autocomplete_index.search_positions(_league_from_ns(interaction), current)


MODE_CHOICES = [
    app_commands.Choice(name="Fixed Window (e.g. L10)", value="fixed_window"),
    app_commands.Choice(name="Consecutive Streak", value="consecutive_streak"),
]

CATEGORY_CHOICES = [
    app_commands.Choice(name="All Core Stats", value="all_core"),
    app_commands.Choice(name="Scoring / Yards / Receptions", value="scoring_yards"),
    app_commands.Choice(name="Combo / PRA / Scrimmage", value="combo_pra"),
    app_commands.Choice(name="3-Pointers (NBA)", value="three_pm"),
    app_commands.Choice(name="Defense (STL/BLK/Tackles/Sacks)", value="defense"),
]


class ScannerCog(commands.Cog):
    def __init__(self, bot: ConsistencyBot) -> None:
        self.bot = bot

    @app_commands.command(name="scanner", description="Scan today's slate for players hitting a custom condition.")
    @app_commands.choices(league=LEAGUE_CHOICES, operator=OPERATOR_CHOICES)
    @app_commands.autocomplete(stat=_ac_stat, position=_ac_position, team=_ac_team)
    @app_commands.checks.cooldown(1, 3.0)
    async def scanner_cmd(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        stat: str,
        threshold: float,
        operator: app_commands.Choice[str] | None = None,
        last_n: app_commands.Range[int, 1, 82] | None = None,
        min_hit_rate: app_commands.Range[float, 0.0, 100.0] = 80.0,
        date: str | None = None,
        min_minutes: float | None = None,
        position: str | None = None,
        team: str | None = None,
        max_results: app_commands.Range[int, 5, 50] = 20,
    ) -> None:
        await interaction.response.defer()
        lg = League(league.value)
        default_n = 10 if lg == League.NBA else 6
        query = ScannerQuery(
            league=lg,
            stat_code=stat,
            threshold=threshold,
            operator=Operator(operator.value) if operator else Operator.AT_LEAST,
            last_n=last_n if last_n is not None else default_n,
            min_hit_rate=min_hit_rate,
            target_date=parse_date_input(date),
            min_minutes=min_minutes if min_minutes is not None else 20.0,
            position=position,
            team_abbr=team,
            max_results=max_results,
        )
        scanner = SlateScanner()
        async with self.bot.db.session() as session:
            result = await scanner.scan(session, query)

        embed = build_scanner_embed(result, page=0)
        view = ScannerPaginationView(self.bot, query, result)
        await interaction.followup.send(embed=embed, view=view)

    @app_commands.command(name="consistency", description="Auto-discover highest meaningful hit-rate thresholds on the slate.")
    @app_commands.choices(league=LEAGUE_CHOICES, mode=MODE_CHOICES, stats=CATEGORY_CHOICES)
    @app_commands.checks.cooldown(1, 5.0)
    async def consistency_cmd(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        mode: app_commands.Choice[str] | None = None,
        last_n: app_commands.Range[int, 3, 40] | None = None,
        min_streak: app_commands.Range[int, 3, 40] | None = None,
        min_hit_rate: app_commands.Range[float, 50.0, 100.0] = 100.0,
        stats: app_commands.Choice[str] | None = None,
        date: str | None = None,
        max_rows: app_commands.Range[int, 5, 25] = 15,
        max_per_player: app_commands.Range[int, 1, 3] = 2,
    ) -> None:
        await interaction.response.defer()
        lg = League(league.value)
        query = ConsistencyQuery(
            league=lg,
            mode=DiscoveryMode(mode.value) if mode else DiscoveryMode.FIXED_WINDOW,
            last_n=last_n,
            min_streak=min_streak,
            min_hit_rate=min_hit_rate,
            stat_category=StatCategoryFilter(stats.value) if stats else StatCategoryFilter.ALL_CORE,
            target_date=parse_date_input(date),
            max_rows=max_rows,
            max_per_player=max_per_player,
        )
        finder = ConsistencyFinder()
        async with self.bot.db.session() as session:
            result = await finder.discover(session, query)

        cache_key = self.bot.render_cache.build_key(
            "consistency", query, result.data_updated_at
        )
        png = self.bot.render_cache.get(cache_key)
        if png is None:
            png = await asyncio.to_thread(
                render_hit_sheet, result, self.bot.settings.assets_dir
            )
            self.bot.render_cache.set(cache_key, png)

        embed = build_consistency_embed(result)
        file = discord.File(io.BytesIO(png), filename="consistency_sheet.png")
        view = ConsistencyView(self.bot, query, result)
        await interaction.followup.send(embed=embed, file=file, view=view)

    @app_commands.command(name="streaks", description="Leaderboard of active hot hit streaks or cold miss streaks.")
    @app_commands.choices(league=LEAGUE_CHOICES)
    @app_commands.autocomplete(stat=_ac_stat)
    async def streaks_cmd(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        stat: str | None = None,
        threshold: float | None = None,
        min_streak: app_commands.Range[int, 3, 40] = 5,
        cold: bool = False,
        slate_only: bool = True,
        date: str | None = None,
    ) -> None:
        await interaction.response.defer()
        query = StreakQuery(
            league=League(league.value),
            stat_code=stat,
            threshold=threshold,
            min_streak=min_streak,
            cold=cold,
            slate_only=slate_only,
            target_date=parse_date_input(date),
        )
        finder = StreakFinder()
        async with self.bot.db.session() as session:
            result = await finder.find(session, query)
        await interaction.followup.send(embed=build_streaks_embed(result))

    @app_commands.command(name="matchup", description="Player H2H history & opponent defensive context vs position.")
    @app_commands.choices(league=LEAGUE_CHOICES, operator=OPERATOR_CHOICES)
    @app_commands.autocomplete(player=_ac_player, stat=_ac_stat, opponent=_ac_team)
    async def matchup_cmd(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        player: str,
        stat: str,
        threshold: float,
        opponent: str | None = None,
        operator: app_commands.Choice[str] | None = None,
    ) -> None:
        await interaction.response.defer()
        query = MatchupQuery(
            league=League(league.value),
            player_name=player,
            opponent_abbr=opponent,
            stat_code=stat,
            threshold=threshold,
            operator=Operator(operator.value) if operator else Operator.AT_LEAST,
        )
        evaluator = MatchupEvaluator()
        async with self.bot.db.session() as session:
            result = await evaluator.evaluate(session, query)
        await interaction.followup.send(embed=build_matchup_embed(result))


async def setup(bot: ConsistencyBot) -> None:
    await bot.add_cog(ScannerCog(bot))
