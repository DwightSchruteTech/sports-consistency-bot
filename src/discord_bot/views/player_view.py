"""Interactive View for /player: Window switcher, Ladder jump, CSV, Watchlist, Save, Refresh."""

from __future__ import annotations

import asyncio
import io
from typing import TYPE_CHECKING

import discord

from consistency_engine.analytics import LadderEvaluator, PlayerEvaluator
from consistency_engine.domain.enums import LocationFilter
from consistency_engine.domain.models import LadderQuery, PlayerEvaluationResult, PlayerQuery
from consistency_engine.graphics import render_ladder_card, render_player_chart
from consistency_engine.storage.repositories import ConsistencyRepository
from discord_bot.formatters import (
    build_ladder_embed,
    build_player_embed,
    player_result_to_csv,
)
from discord_bot.views.common import SaveSearchModal

if TYPE_CHECKING:
    from discord_bot.main import ConsistencyBot


class PlayerView(discord.ui.View):
    def __init__(
        self,
        bot: ConsistencyBot,
        query: PlayerQuery,
        result: PlayerEvaluationResult,
        timeout: float = 900.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.bot = bot
        self.query = query
        self.result = result

    async def _rerun(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        evaluator = PlayerEvaluator()
        async with self.bot.db.session() as session:
            res = await evaluator.evaluate(session, self.query)
        self.result = res

        cache_key = self.bot.render_cache.build_key("player", self.query, res.data_updated_at)
        png = self.bot.render_cache.get(cache_key)
        if png is None:
            png = await asyncio.to_thread(
                render_player_chart, res, self.bot.settings.assets_dir
            )
            self.bot.render_cache.set(cache_key, png)

        embed = build_player_embed(res)
        file = discord.File(io.BytesIO(png), filename="player_chart.png")
        await interaction.edit_original_response(embed=embed, attachments=[file], view=self)

    @discord.ui.select(
        placeholder="Switch Window / Split...",
        options=[
            discord.SelectOption(label="Last 5 Games (L5)", value="L5"),
            discord.SelectOption(label="Last 10 Games (L10)", value="L10"),
            discord.SelectOption(label="Last 15 Games (L15)", value="L15"),
            discord.SelectOption(label="Last 20 Games (L20)", value="L20"),
            discord.SelectOption(label="Full Season", value="SEASON"),
            discord.SelectOption(label="Home Games Only", value="HOME"),
            discord.SelectOption(label="Away Games Only", value="AWAY"),
        ],
        row=0,
    )
    async def switch_window(
        self, interaction: discord.Interaction, select: discord.ui.Select
    ) -> None:
        choice = select.values[0]
        if choice == "L5":
            self.query = self.query.model_copy(update={"last_n": 5, "location": LocationFilter.ALL})
        elif choice == "L10":
            self.query = self.query.model_copy(update={"last_n": 10, "location": LocationFilter.ALL})
        elif choice == "L15":
            self.query = self.query.model_copy(update={"last_n": 15, "location": LocationFilter.ALL})
        elif choice == "L20":
            self.query = self.query.model_copy(update={"last_n": 20, "location": LocationFilter.ALL})
        elif choice == "SEASON":
            self.query = self.query.model_copy(update={"last_n": 0, "location": LocationFilter.ALL})
        elif choice == "HOME":
            self.query = self.query.model_copy(update={"last_n": 0, "location": LocationFilter.HOME})
        elif choice == "AWAY":
            self.query = self.query.model_copy(update={"last_n": 0, "location": LocationFilter.AWAY})
        await self._rerun(interaction)

    @discord.ui.button(label="Ladder View", style=discord.ButtonStyle.primary, row=1)
    async def ladder_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        await interaction.response.defer()
        l_query = LadderQuery(
            league=self.query.league,
            player_id=self.result.player_id,
            player_name=self.result.player_name,
            stat_code=self.query.stat_code,
            last_n=self.query.last_n,
            operator=self.query.operator,
            location=self.query.location,
        )
        evaluator = LadderEvaluator()
        async with self.bot.db.session() as session:
            l_res = await evaluator.evaluate(session, l_query)
        png = await asyncio.to_thread(
            render_ladder_card, l_res, self.bot.settings.assets_dir
        )
        from discord_bot.views.ladder_view import LadderView

        embed = build_ladder_embed(l_res)
        file = discord.File(io.BytesIO(png), filename="ladder_card.png")
        view = LadderView(self.bot, l_query, l_res)
        await interaction.followup.send(embed=embed, file=file, view=view, ephemeral=False)

    @discord.ui.button(label="Export CSV", style=discord.ButtonStyle.secondary, row=1)
    async def csv_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        buf = player_result_to_csv(self.result)
        fname = f"{self.result.player_name.lower().replace(' ', '_')}_{self.result.stat_code.lower()}.csv"
        await interaction.response.send_message(
            file=discord.File(buf, filename=fname), ephemeral=True
        )

    @discord.ui.button(label="Save Search", style=discord.ButtonStyle.secondary, row=1)
    async def save_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        modal = SaveSearchModal(
            db=self.bot.db,
            command_type="player",
            params_json=self.query.model_dump_json(),
        )
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="Watchlist", style=discord.ButtonStyle.success, row=1)
    async def watchlist_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        repo = ConsistencyRepository()
        async with self.bot.db.session() as session:
            await repo.add_watchlist_item(
                session=session,
                discord_user_id=interaction.user.id,
                player_id=self.result.player_id,
                stat_code=self.result.stat_code,
                operator=self.query.operator.value,
                threshold=self.query.threshold,
            )
        await interaction.response.send_message(
            f"Added **{self.result.player_name} — {self.result.condition_text}** to your watchlist.",
            ephemeral=True,
        )

    @discord.ui.button(label="Refresh", style=discord.ButtonStyle.secondary, row=1)
    async def refresh_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        await self._rerun(interaction)
