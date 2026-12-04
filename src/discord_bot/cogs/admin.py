"""Admin & Utility commands: /daily, /status, /sync, /help."""

from __future__ import annotations

import asyncio
import io
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from consistency_engine.analytics import ConsistencyFinder
from consistency_engine.domain.enums import DiscoveryMode, League
from consistency_engine.domain.models import ConsistencyQuery
from consistency_engine.graphics import render_hit_sheet
from consistency_engine.storage.repositories import ConsistencyRepository
from discord_bot.cogs.player import LEAGUE_CHOICES
from discord_bot.formatters import build_consistency_embed, build_status_embed

if TYPE_CHECKING:
    from discord_bot.main import ConsistencyBot


class AdminCog(commands.Cog):
    def __init__(self, bot: ConsistencyBot) -> None:
        self.bot = bot

    daily_group = app_commands.Group(
        name="daily",
        description="Admin: Configure automated daily consistency sheet posting.",
        default_permissions=discord.Permissions(manage_guild=True),
    )

    @daily_group.command(name="configure", description="Schedule daily consistency sheet auto-posting in a channel.")
    @app_commands.choices(league=LEAGUE_CHOICES)
    async def daily_configure(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        channel: discord.TextChannel,
        post_time_et: str = "12:00",
        min_hit_rate: app_commands.Range[float, 70.0, 100.0] = 100.0,
    ) -> None:
        if interaction.guild_id is None:
            await interaction.response.send_message("This command must be used in a server.", ephemeral=True)
            return
        # Validate HH:MM
        parts = post_time_et.strip().split(":")
        if len(parts) != 2 or not (0 <= int(parts[0]) <= 23 and 0 <= int(parts[1]) <= 59):
            await interaction.response.send_message("Invalid time format. Use `HH:MM` (24h ET), e.g. `12:00`.", ephemeral=True)
            return

        lg = League(league.value)
        cfg = ConsistencyQuery(
            league=lg,
            mode=DiscoveryMode.FIXED_WINDOW,
            min_hit_rate=min_hit_rate,
        ).model_dump_json()

        repo = ConsistencyRepository()
        async with self.bot.db.session() as session:
            await repo.upsert_daily_schedule(
                session=session,
                guild_id=interaction.guild_id,
                channel_id=channel.id,
                league=lg,
                post_time_et=f"{int(parts[0]):02d}:{int(parts[1]):02d}",
                config_json=cfg,
            )
        await interaction.response.send_message(
            f"Scheduled daily **{lg.value}** consistency sheet in {channel.mention} at **{post_time_et} ET**.",
            ephemeral=True,
        )

    @daily_group.command(name="test", description="Post a test daily consistency sheet to the target channel right now.")
    @app_commands.choices(league=LEAGUE_CHOICES)
    async def daily_test(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        channel: discord.TextChannel | None = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        target_ch = channel or interaction.channel
        if not isinstance(target_ch, discord.abc.Messageable):
            await interaction.followup.send("Cannot send messages to this channel.", ephemeral=True)
            return
        lg = League(league.value)
        query = ConsistencyQuery(league=lg, mode=DiscoveryMode.FIXED_WINDOW, min_hit_rate=100.0)
        async with self.bot.db.session() as session:
            result = await ConsistencyFinder().discover(session, query)
        png = await asyncio.to_thread(render_hit_sheet, result, self.bot.settings.assets_dir)
        await target_ch.send(
            embed=build_consistency_embed(result),
            file=discord.File(io.BytesIO(png), filename="daily_consistency.png"),
        )
        await interaction.followup.send("Posted daily consistency sheet.", ephemeral=True)

    @daily_group.command(name="disable", description="Disable automated daily posting for a league in this server.")
    @app_commands.choices(league=LEAGUE_CHOICES)
    async def daily_disable(
        self, interaction: discord.Interaction, league: app_commands.Choice[str]
    ) -> None:
        if interaction.guild_id is None:
            return
        repo = ConsistencyRepository()
        async with self.bot.db.session() as session:
            count = await repo.disable_daily_schedule(
                session, interaction.guild_id, League(league.value)
            )
        await interaction.response.send_message(
            f"Disabled {count} daily schedule(s) for **{league.value}**.",
            ephemeral=True,
        )

    @app_commands.command(name="status", description="Show database sync freshness and indexed stats counts.")
    async def status_cmd(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        repo = ConsistencyRepository()
        async with self.bot.db.session() as session:
            nba_st = await repo.get_sync_status(session, League.NBA, self.bot.settings.nba_provider)
            nfl_st = await repo.get_sync_status(session, League.NFL, self.bot.settings.nfl_provider)
        await interaction.followup.send(embed=build_status_embed([nba_st, nfl_st]))

    @app_commands.command(name="sync", description="Admin: Trigger a polite ESPN data sync for NBA or NFL.")
    @app_commands.choices(league=LEAGUE_CHOICES)
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.cooldown(1, 30.0)
    async def sync_cmd(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        lookback_days: app_commands.Range[int, 1, 30] = 3,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        lg = League(league.value)
        res = await self.bot.sync_service.sync_recent(
            lg, lookback_days=lookback_days, lookahead_days=2, include_reference=True
        )
        await self.bot.autocomplete_index.refresh(self.bot.db)
        self.bot.render_cache.clear()
        await interaction.followup.send(
            f"Synced **{lg.value}**: `{res['games']}` games and `{res['logs']}` player stat logs updated.",
            ephemeral=True,
        )

    @app_commands.command(name="help", description="How commands, DNP exclusions, and equality-as-hit push rules work.")
    async def help_cmd(self, interaction: discord.Interaction) -> None:
        embed = discord.Embed(
            title="Sports Consistency Engine — Quick Guide",
            description="Evaluate historical player consistency over eligible played games (100% free ESPN local SQLite feed).",
            color=discord.Color.from_rgb(56, 189, 248),
        )
        embed.add_field(
            name="Core Commands",
            value=(
                "• `/player` — Single-player hit rate, stats, splits, and green/red bar chart\n"
                "• `/scanner` — Scan today's slate for players hitting a custom stat + threshold\n"
                "• `/consistency` — Auto-discover highest meaningful thresholds (Fixed Window or Streak mode)\n"
                "• `/ladder` — Multi-threshold staircase showing drop-off cliffs"
            ),
            inline=False,
        )
        embed.add_field(
            name="Extra Commands",
            value="`/streaks`, `/compare`, `/splits`, `/matchup`, `/watchlist`, `/saved`, `/daily`, `/status`",
            inline=False,
        )
        embed.add_field(
            name="Push & Equality Rule",
            value=(
                "• **Equality counts as a hit!** If you enter `7` and the player records `7`, it counts as a **HIT** for `At Least (>=)` AND for whole-number `Over` / `Under` lines.\n"
                "• **Half-point lines (like `7.5`) are strict** (`> 7.5` or `< 7.5`).\n"
                "• **DNPs are excluded:** Games where a player logged `0` seconds (or was inactive) are never counted as `0`-stat games."
            ),
            inline=False,
        )
        embed.set_footer(text="Historical frequencies only — not predictive probabilities or betting guarantees.")
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: ConsistencyBot) -> None:
    await bot.add_cog(AdminCog(bot))
