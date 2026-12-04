"""Interactive View for /ladder: Window selector, Home/Away toggle, View Game Log, CSV."""

from __future__ import annotations

import asyncio
import io
from typing import TYPE_CHECKING

import discord

from consistency_engine.analytics import LadderEvaluator, PlayerEvaluator
from consistency_engine.domain.enums import LocationFilter
from consistency_engine.domain.models import LadderQuery, LadderResult, PlayerQuery
from consistency_engine.graphics import render_ladder_card, render_player_chart
from discord_bot.formatters import (
    build_ladder_embed,
    build_player_embed,
    ladder_result_to_csv,
)

if TYPE_CHECKING:
    from discord_bot.main import ConsistencyBot


class LadderView(discord.ui.View):
    def __init__(
        self,
        bot: ConsistencyBot,
        query: LadderQuery,
        result: LadderResult,
        timeout: float = 900.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.bot = bot
        self.query = query
        self.result = result
        self._sync_loc_label()

    def _sync_loc_label(self) -> None:
        self.loc_btn.label = f"Location: {self.query.location.value.title()}"

    async def _rerun(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        evaluator = LadderEvaluator()
        async with self.bot.db.session() as session:
            self.result = await evaluator.evaluate(session, self.query)
        self._sync_loc_label()

        png = await asyncio.to_thread(
            render_ladder_card, self.result, self.bot.settings.assets_dir
        )
        embed = build_ladder_embed(self.result)
        file = discord.File(io.BytesIO(png), filename="ladder_card.png")
        await interaction.edit_original_response(embed=embed, attachments=[file], view=self)

    @discord.ui.select(
        placeholder="Switch Window...",
        options=[
            discord.SelectOption(label="Last 5 Games (L5)", value="5"),
            discord.SelectOption(label="Last 10 Games (L10)", value="10"),
            discord.SelectOption(label="Last 15 Games (L15)", value="15"),
            discord.SelectOption(label="Last 20 Games (L20)", value="20"),
            discord.SelectOption(label="Full Season", value="0"),
        ],
        row=0,
    )
    async def window_select(
        self, interaction: discord.Interaction, select: discord.ui.Select
    ) -> None:
        self.query = self.query.model_copy(update={"last_n": int(select.values[0])})
        await self._rerun(interaction)

    @discord.ui.button(label="Location: All", style=discord.ButtonStyle.secondary, row=1)
    async def loc_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        order = [LocationFilter.ALL, LocationFilter.HOME, LocationFilter.AWAY]
        nxt = order[(order.index(self.query.location) + 1) % len(order)]
        self.query = self.query.model_copy(update={"location": nxt})
        await self._rerun(interaction)

    @discord.ui.button(label="View Game Log", style=discord.ButtonStyle.primary, row=1)
    async def gamelog_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        await interaction.response.defer()
        mid_step = self.result.steps[len(self.result.steps) // 2] if self.result.steps else None
        thr = mid_step.threshold if mid_step else round(self.result.median)
        p_query = PlayerQuery(
            league=self.query.league,
            player_id=self.result.player_id,
            player_name=self.result.player_name,
            stat_code=self.query.stat_code,
            threshold=thr,
            operator=self.query.operator,
            last_n=self.query.last_n,
            location=self.query.location,
        )
        pe = PlayerEvaluator()
        async with self.bot.db.session() as session:
            p_res = await pe.evaluate(session, p_query)
        png = await asyncio.to_thread(
            render_player_chart, p_res, self.bot.settings.assets_dir
        )
        from discord_bot.views.player_view import PlayerView

        embed = build_player_embed(p_res)
        file = discord.File(io.BytesIO(png), filename="player_chart.png")
        await interaction.followup.send(
            embed=embed, file=file, view=PlayerView(self.bot, p_query, p_res)
        )

    @discord.ui.button(label="Export CSV", style=discord.ButtonStyle.secondary, row=1)
    async def csv_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        buf = ladder_result_to_csv(self.result)
        fname = f"{self.result.player_name.lower().replace(' ', '_')}_{self.result.stat_code.lower()}_ladder.csv"
        await interaction.response.send_message(
            file=discord.File(buf, filename=fname), ephemeral=True
        )
