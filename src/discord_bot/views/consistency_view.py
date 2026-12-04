"""Interactive View for /consistency: Mode switcher, stat category filter, CSV, Save, Refresh."""

from __future__ import annotations

import asyncio
import io
from typing import TYPE_CHECKING

import discord

from consistency_engine.analytics import ConsistencyFinder
from consistency_engine.domain.enums import DiscoveryMode, StatCategoryFilter
from consistency_engine.domain.models import ConsistencyQuery, ConsistencyResult
from consistency_engine.graphics import render_hit_sheet
from discord_bot.formatters import build_consistency_embed, consistency_result_to_csv
from discord_bot.views.common import SaveSearchModal

if TYPE_CHECKING:
    from discord_bot.main import ConsistencyBot


class ConsistencyView(discord.ui.View):
    def __init__(
        self,
        bot: ConsistencyBot,
        query: ConsistencyQuery,
        result: ConsistencyResult,
        timeout: float = 900.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.bot = bot
        self.query = query
        self.result = result
        self._sync_label()

    def _sync_label(self) -> None:
        if self.query.mode == DiscoveryMode.FIXED_WINDOW:
            self.switch_mode_btn.label = "Switch to Consecutive Streak"
        else:
            self.switch_mode_btn.label = "Switch to Fixed Window"

    async def _rerun(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        finder = ConsistencyFinder()
        async with self.bot.db.session() as session:
            self.result = await finder.discover(session, self.query)
        self._sync_label()

        cache_key = self.bot.render_cache.build_key(
            "consistency", self.query, self.result.data_updated_at
        )
        png = self.bot.render_cache.get(cache_key)
        if png is None:
            png = await asyncio.to_thread(
                render_hit_sheet, self.result, self.bot.settings.assets_dir
            )
            self.bot.render_cache.set(cache_key, png)

        embed = build_consistency_embed(self.result)
        file = discord.File(io.BytesIO(png), filename="consistency_sheet.png")
        await interaction.edit_original_response(embed=embed, attachments=[file], view=self)

    @discord.ui.select(
        placeholder="Filter Stat Category...",
        options=[
            discord.SelectOption(label="All Core Stats", value=StatCategoryFilter.ALL_CORE.value),
            discord.SelectOption(label="Scoring / Yards / Rec", value=StatCategoryFilter.SCORING_YARDS.value),
            discord.SelectOption(label="Combo / PRA / Scrimmage", value=StatCategoryFilter.COMBO_PRA.value),
            discord.SelectOption(label="3-Pointers (NBA)", value=StatCategoryFilter.THREE_PM.value),
            discord.SelectOption(label="Defense (STL/BLK/Tackles/Sacks)", value=StatCategoryFilter.DEFENSE.value),
        ],
        row=0,
    )
    async def category_select(
        self, interaction: discord.Interaction, select: discord.ui.Select
    ) -> None:
        self.query = self.query.model_copy(
            update={"stat_category": StatCategoryFilter(select.values[0])}
        )
        await self._rerun(interaction)

    @discord.ui.button(label="Switch to Consecutive Streak", style=discord.ButtonStyle.primary, row=1)
    async def switch_mode_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        next_mode = (
            DiscoveryMode.CONSECUTIVE_STREAK
            if self.query.mode == DiscoveryMode.FIXED_WINDOW
            else DiscoveryMode.FIXED_WINDOW
        )
        self.query = self.query.model_copy(update={"mode": next_mode})
        await self._rerun(interaction)

    @discord.ui.button(label="Export CSV", style=discord.ButtonStyle.secondary, row=1)
    async def csv_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        buf = consistency_result_to_csv(self.result)
        fname = f"consistency_{self.result.league.value.lower()}_{self.result.target_date}.csv"
        await interaction.response.send_message(
            file=discord.File(buf, filename=fname), ephemeral=True
        )

    @discord.ui.button(label="Save Search", style=discord.ButtonStyle.secondary, row=1)
    async def save_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(
            SaveSearchModal(self.bot.db, "consistency", self.query.model_dump_json())
        )

    @discord.ui.button(label="Refresh", style=discord.ButtonStyle.secondary, row=1)
    async def refresh_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        await self._rerun(interaction)
