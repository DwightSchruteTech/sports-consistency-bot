"""Personal user features: /watchlist and /saved commands."""

from __future__ import annotations

import asyncio
import io
import json
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from consistency_engine.analytics import (
    ConsistencyFinder,
    PlayerEvaluator,
    SlateScanner,
)
from consistency_engine.domain.enums import League, Operator
from consistency_engine.domain.models import (
    ConsistencyQuery,
    PlayerQuery,
    ScannerQuery,
)
from consistency_engine.graphics import render_hit_sheet, render_player_chart
from consistency_engine.storage.repositories import ConsistencyRepository
from discord_bot.cogs.player import (
    LEAGUE_CHOICES,
    OPERATOR_CHOICES,
    _ac_player,
    _ac_stat,
)
from discord_bot.formatters import (
    build_consistency_embed,
    build_player_embed,
    build_scanner_embed,
)
from discord_bot.views import ConsistencyView, PlayerView, ScannerPaginationView

if TYPE_CHECKING:
    from discord_bot.main import ConsistencyBot


class PersonalCog(commands.Cog):
    def __init__(self, bot: ConsistencyBot) -> None:
        self.bot = bot

    watchlist_group = app_commands.Group(
        name="watchlist", description="Manage and scan your personal player watchlist."
    )
    saved_group = app_commands.Group(
        name="saved", description="Manage and re-run your saved searches."
    )

    @watchlist_group.command(name="add", description="Add a player (and optional stat line) to your watchlist.")
    @app_commands.choices(league=LEAGUE_CHOICES, operator=OPERATOR_CHOICES)
    @app_commands.autocomplete(player=_ac_player, stat=_ac_stat)
    async def watchlist_add(
        self,
        interaction: discord.Interaction,
        league: app_commands.Choice[str],
        player: str,
        stat: str | None = None,
        threshold: float | None = None,
        operator: app_commands.Choice[str] | None = None,
    ) -> None:
        repo = ConsistencyRepository()
        lg = League(league.value)
        async with self.bot.db.session() as session:
            p_row, team, _ = await repo.find_player(session, lg, player_name=player)
            await repo.add_watchlist_item(
                session=session,
                discord_user_id=interaction.user.id,
                player_id=p_row.id,
                stat_code=stat.upper() if stat else None,
                operator=operator.value if operator else Operator.AT_LEAST.value,
                threshold=threshold,
            )
        t_str = f" ({team.abbreviation})" if team else ""
        prop_str = f" — {stat.upper()} {threshold:g}" if stat and threshold is not None else ""
        await interaction.response.send_message(
            f"Added **{p_row.full_name}{t_str}{prop_str}** to your watchlist.",
            ephemeral=True,
        )

    @watchlist_group.command(name="view", description="View your watchlist items.")
    async def watchlist_view(self, interaction: discord.Interaction) -> None:
        repo = ConsistencyRepository()
        async with self.bot.db.session() as session:
            items = await repo.get_watchlist_items(session, interaction.user.id)
        if not items:
            await interaction.response.send_message(
                "Your watchlist is empty. Use `/watchlist add` or the Watchlist button on `/player`.",
                ephemeral=True,
            )
            return
        lines = []
        for item, p, abbr in items:
            prop = (
                f" — `{item.stat_code} {item.operator or '>='} {item.threshold:g}`"
                if item.stat_code and item.threshold is not None
                else ""
            )
            lines.append(f"ID `{item.id}` • **{p.full_name}** ({p.league_code} • {abbr}){prop}")
        embed = discord.Embed(
            title="Your Watchlist",
            description="\n".join(lines[:25]),
            color=discord.Color.from_rgb(56, 189, 248),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @watchlist_group.command(name="remove", description="Remove an item from your watchlist by ID.")
    async def watchlist_remove(
        self, interaction: discord.Interaction, item_id: int
    ) -> None:
        repo = ConsistencyRepository()
        async with self.bot.db.session() as session:
            removed = await repo.remove_watchlist_item(session, interaction.user.id, item_id)
        msg = f"Removed watchlist item `{item_id}`." if removed else f"Watchlist item `{item_id}` not found."
        await interaction.response.send_message(msg, ephemeral=True)

    @watchlist_group.command(name="scan", description="Evaluate all your tracked watchlist props.")
    async def watchlist_scan(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        repo = ConsistencyRepository()
        evaluator = PlayerEvaluator(repo)
        async with self.bot.db.session() as session:
            items = await repo.get_watchlist_items(session, interaction.user.id)
            if not items:
                await interaction.followup.send("Your watchlist is empty.", ephemeral=True)
                return
            lines = []
            for item, p, abbr in items:
                stat = item.stat_code or ("PTS" if p.league_code == "NBA" else "PASS_YDS")
                thr = item.threshold if item.threshold is not None else (15.0 if p.league_code == "NBA" else 200.0)
                op = Operator(item.operator) if item.operator else Operator.AT_LEAST
                res = await evaluator.evaluate(
                    session,
                    PlayerQuery(
                        league=League(p.league_code),
                        player_id=p.id,
                        stat_code=stat,
                        threshold=thr,
                        operator=op,
                    ),
                )
                lines.append(
                    f"**{p.full_name}** ({abbr}) — `{res.condition_text}`: **{res.hits}/{res.eligible_games}** (`{res.hit_rate:.1f}%`) • Streak `{res.current_streak}W`"
                )
        embed = discord.Embed(
            title="Watchlist Scan",
            description="\n".join(lines[:20]),
            color=discord.Color.from_rgb(34, 197, 94),
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @saved_group.command(name="list", description="List your saved searches.")
    async def saved_list(self, interaction: discord.Interaction) -> None:
        repo = ConsistencyRepository()
        async with self.bot.db.session() as session:
            rows = await repo.list_saved_searches(session, interaction.user.id)
        if not rows:
            await interaction.response.send_message(
                "You have no saved searches yet. Click `Save Search` on `/player`, `/scanner`, or `/consistency`.",
                ephemeral=True,
            )
            return
        lines = [f"• **{r.name}** (`/{r.command_type}`)" for r in rows[:25]]
        embed = discord.Embed(
            title="Saved Searches",
            description="\n".join(lines),
            color=discord.Color.from_rgb(56, 189, 248),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @saved_group.command(name="run", description="Re-run one of your saved searches by name.")
    async def saved_run(self, interaction: discord.Interaction, name: str) -> None:
        await interaction.response.defer()
        repo = ConsistencyRepository()
        async with self.bot.db.session() as session:
            rows = await repo.list_saved_searches(session, interaction.user.id)
        target = next((r for r in rows if r.name.lower() == name.strip().lower()), None)
        if target is None:
            await interaction.followup.send(f"Saved search '{name}' not found.", ephemeral=True)
            return

        payload = json.loads(target.params_json)
        if target.command_type == "player":
            q = PlayerQuery.model_validate(payload)
            async with self.bot.db.session() as session:
                res = await PlayerEvaluator().evaluate(session, q)
            png = await asyncio.to_thread(render_player_chart, res, self.bot.settings.assets_dir)
            await interaction.followup.send(
                embed=build_player_embed(res),
                file=discord.File(io.BytesIO(png), filename="player_chart.png"),
                view=PlayerView(self.bot, q, res),
            )
        elif target.command_type == "scanner":
            q_s = ScannerQuery.model_validate(payload)
            async with self.bot.db.session() as session:
                res_s = await SlateScanner().scan(session, q_s)
            await interaction.followup.send(
                embed=build_scanner_embed(res_s),
                view=ScannerPaginationView(self.bot, q_s, res_s),
            )
        elif target.command_type == "consistency":
            q_c = ConsistencyQuery.model_validate(payload)
            async with self.bot.db.session() as session:
                res_c = await ConsistencyFinder().discover(session, q_c)
            png_c = await asyncio.to_thread(render_hit_sheet, res_c, self.bot.settings.assets_dir)
            await interaction.followup.send(
                embed=build_consistency_embed(res_c),
                file=discord.File(io.BytesIO(png_c), filename="consistency_sheet.png"),
                view=ConsistencyView(self.bot, q_c, res_c),
            )

    @saved_group.command(name="delete", description="Delete a saved search by name.")
    async def saved_delete(self, interaction: discord.Interaction, name: str) -> None:
        repo = ConsistencyRepository()
        async with self.bot.db.session() as session:
            ok = await repo.delete_saved_search(session, interaction.user.id, name.strip())
        msg = f"Deleted saved search **{name}**." if ok else f"Saved search **{name}** not found."
        await interaction.response.send_message(msg, ephemeral=True)


async def setup(bot: ConsistencyBot) -> None:
    await bot.add_cog(PersonalCog(bot))
