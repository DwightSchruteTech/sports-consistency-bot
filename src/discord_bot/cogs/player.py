"""Player-focused slash commands: /player, /ladder, /splits, /compare."""

from __future__ import annotations

import asyncio
import io
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from consistency_engine.analytics import (
    CompareEvaluator,
    LadderEvaluator,
    PlayerEvaluator,
    SplitsEvaluator,
)
from consistency_engine.domain.enums import League, LocationFilter, Operator
from consistency_engine.domain.models import (
    CompareQuery,
    LadderQuery,
    PlayerQuery,
)
from consistency_engine.graphics import (
    render_compare_chart,
    render_ladder_card,
    render_player_chart,
)
from discord_bot.formatters import (
    build_compare_embed,
    build_ladder_embed,
    build_player_embed,
    build_splits_embed,
)
from discord_bot.views import LadderView, PlayerView

if TYPE_CHECKING:
    from discord_bot.main import ConsistencyBot


def _league_from_ns(interaction: discord.Interaction) -> League:
    val = getattr(interaction.namespace, "league", None)
    if isinstance(val, app_commands.Choice):
        return League(val.value)
    if isinstance(val, str) and val.upper() in {"NBA", "NFL"}:
        return League(val.upper())
    return League.NBA


async def _ac_player(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    bot: ConsistencyBot = interaction.client  # type: ignore[assignment]
    return bot.autocomplete_index.search_players(_league_from_ns(interaction), current)


async def _ac_stat(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    bot: ConsistencyBot = interaction.client  # type: ignore[assignment]
    return bot.autocomplete_index.search_stats(_league_from_ns(interaction), current)


async def _ac_team(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    bot: ConsistencyBot = interaction.client  # type: ignore[assignment]
    return bot.autocomplete_index.search_teams(_league_from_ns(interaction), current)


LEAGUE_CHOICES = [
    app_commands.Choice(name="NBA", value="NBA"),
    app_commands.Choice(name="NFL", value="NFL"),
]

OPERATOR_CHOICES = [
    app_commands.Choice(name="At Least (>=)", value="at_least"),
    app_commands.Choice(name="Over (>; whole # tie = hit)", value="over"),
    app_commands.Choice(name="Under (<; whole # tie = hit)", value="under"),
]

LOCATION_CHOICES = [
    app_commands.Choice(name="All Games", value="all"),
    app_commands.Choice(name="Home Only", value="home"),
    app_commands.Choice(name="Away Only", value="away"),
]


class PlayerCog(commands.Cog):
    def __init__(self, bot: ConsistencyBot) -> None:
        self.bot = bot

    @app_commands.command(name="player", description="Deep consistency check and bar chart for one player.")
    @app_commands.choices(league=LEAGUE_CHOICES, operator=OPERATOR_CHOICES, location=LOCATION_CHOICES)
    @app_commands.autocomplete(player=_ac_player, stat=_ac_stat, opponent=_ac_team)
    @app_commands.checks.cooldown(1, 3.0)
    async def player_cmd(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        player: str,
        stat: str,
        threshold: float,
        operator: app_commands.Choice[str] | None = None,
        last_n: app_commands.Range[int, 1, 82] | None = None,
        location: app_commands.Choice[str] | None = None,
        opponent: str | None = None,
        min_hit_rate: app_commands.Range[float, 0.0, 100.0] | None = None,
    ) -> None:
        await interaction.response.defer()
        query = PlayerQuery(
            league=League(league.value),
            player_name=player,
            stat_code=stat,
            threshold=threshold,
            operator=Operator(operator.value) if operator else Operator.AT_LEAST,
            last_n=last_n,
            location=LocationFilter(location.value) if location else LocationFilter.ALL,
            opponent_abbr=opponent,
            min_hit_rate=min_hit_rate,
        )
        evaluator = PlayerEvaluator()
        async with self.bot.db.session() as session:
            result = await evaluator.evaluate(session, query)

        cache_key = self.bot.render_cache.build_key("player", query, result.data_updated_at)
        png = self.bot.render_cache.get(cache_key)
        if png is None:
            png = await asyncio.to_thread(
                render_player_chart, result, self.bot.settings.assets_dir
            )
            self.bot.render_cache.set(cache_key, png)

        embed = build_player_embed(result)
        file = discord.File(io.BytesIO(png), filename="player_chart.png")
        view = PlayerView(self.bot, query, result)
        await interaction.followup.send(embed=embed, file=file, view=view)

    @app_commands.command(name="ladder", description="Multi-threshold hit rate staircase for one player & stat.")
    @app_commands.choices(league=LEAGUE_CHOICES, operator=OPERATOR_CHOICES)
    @app_commands.autocomplete(player=_ac_player, stat=_ac_stat)
    @app_commands.checks.cooldown(1, 3.0)
    async def ladder_cmd(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        player: str,
        stat: str,
        last_n: app_commands.Range[int, 1, 82] | None = None,
        operator: app_commands.Choice[str] | None = None,
        thresholds: str | None = None,
    ) -> None:
        await interaction.response.defer()
        parsed_thresholds: list[float] | None = None
        if thresholds:
            parsed_thresholds = [
                float(x.strip()) for x in thresholds.split(",") if x.strip()
            ]
        query = LadderQuery(
            league=League(league.value),
            player_name=player,
            stat_code=stat,
            last_n=last_n,
            operator=Operator(operator.value) if operator else Operator.AT_LEAST,
            thresholds=parsed_thresholds,
        )
        evaluator = LadderEvaluator()
        async with self.bot.db.session() as session:
            result = await evaluator.evaluate(session, query)

        cache_key = self.bot.render_cache.build_key("ladder", query, result.data_updated_at)
        png = self.bot.render_cache.get(cache_key)
        if png is None:
            png = await asyncio.to_thread(
                render_ladder_card, result, self.bot.settings.assets_dir
            )
            self.bot.render_cache.set(cache_key, png)

        embed = build_ladder_embed(result)
        file = discord.File(io.BytesIO(png), filename="ladder_card.png")
        view = LadderView(self.bot, query, result)
        await interaction.followup.send(embed=embed, file=file, view=view)

    @app_commands.command(name="splits", description="View L5/L10/L15/L20, Season, Home/Away, and Win/Loss splits.")
    @app_commands.choices(league=LEAGUE_CHOICES, operator=OPERATOR_CHOICES)
    @app_commands.autocomplete(player=_ac_player, stat=_ac_stat)
    async def splits_cmd(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        player: str,
        stat: str,
        threshold: float,
        operator: app_commands.Choice[str] | None = None,
    ) -> None:
        await interaction.response.defer()
        evaluator = SplitsEvaluator()
        async with self.bot.db.session() as session:
            result = await evaluator.evaluate(
                session,
                league=League(league.value),
                player_name=player,
                stat_code=stat,
                threshold=threshold,
                operator=Operator(operator.value) if operator else Operator.AT_LEAST,
            )
        await interaction.followup.send(embed=build_splits_embed(result))

    @app_commands.command(name="compare", description="Compare 2 or 3 players side-by-side on the same stat & line.")
    @app_commands.choices(league=LEAGUE_CHOICES, operator=OPERATOR_CHOICES)
    @app_commands.autocomplete(player1=_ac_player, player2=_ac_player, player3=_ac_player, stat=_ac_stat)
    @app_commands.checks.cooldown(1, 4.0)
    async def compare_cmd(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        player1: str,
        player2: str,
        stat: str,
        threshold: float,
        player3: str | None = None,
        operator: app_commands.Choice[str] | None = None,
        last_n: app_commands.Range[int, 1, 82] | None = None,
    ) -> None:
        await interaction.response.defer()
        names = [player1, player2] + ([player3] if player3 else [])
        query = CompareQuery(
            league=League(league.value),
            player_names=names,
            stat_code=stat,
            threshold=threshold,
            operator=Operator(operator.value) if operator else Operator.AT_LEAST,
            last_n=last_n,
        )
        evaluator = CompareEvaluator()
        async with self.bot.db.session() as session:
            result = await evaluator.compare(session, query)

        png = await asyncio.to_thread(
            render_compare_chart, result, self.bot.settings.assets_dir
        )
        embed = build_compare_embed(result)
        file = discord.File(io.BytesIO(png), filename="compare_chart.png")
        await interaction.followup.send(embed=embed, file=file)


async def setup(bot: ConsistencyBot) -> None:
    await bot.add_cog(PlayerCog(bot))
