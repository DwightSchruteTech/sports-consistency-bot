"""Interactive paginated View for /scanner."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from consistency_engine.analytics import SlateScanner
from consistency_engine.domain.enums import SortBy
from consistency_engine.domain.models import ScannerQuery, ScannerResult
from discord_bot.formatters import build_scanner_embed, scanner_result_to_csv
from discord_bot.views.common import SaveSearchModal

if TYPE_CHECKING:
    from discord_bot.main import ConsistencyBot


class ScannerPaginationView(discord.ui.View):
    def __init__(
        self,
        bot: ConsistencyBot,
        query: ScannerQuery,
        result: ScannerResult,
        page_size: int = 10,
        timeout: float = 900.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.bot = bot
        self.query = query
        self.result = result
        self.page = 0
        self.page_size = page_size
        self._sync_buttons()

    def _total_pages(self) -> int:
        return max(1, (len(self.result.rows) + self.page_size - 1) // self.page_size)

    def _sync_buttons(self) -> None:
        total = self._total_pages()
        self.prev_btn.disabled = self.page <= 0
        self.next_btn.disabled = self.page >= total - 1
        self.toggle_q_btn.label = (
            "Show Questionable" if self.query.hide_questionable else "Hide Questionable"
        )

    async def _rescan(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        scanner = SlateScanner()
        async with self.bot.db.session() as session:
            self.result = await scanner.scan(session, self.query)
        self.page = 0
        self._sync_buttons()
        await interaction.edit_original_response(
            embed=build_scanner_embed(self.result, page=self.page, page_size=self.page_size),
            view=self,
        )

    @discord.ui.select(
        placeholder="Sort Results By...",
        options=[
            discord.SelectOption(label="Sort: Hit Rate (%)", value=SortBy.HIT_RATE.value),
            discord.SelectOption(label="Sort: Active Streak", value=SortBy.STREAK.value),
            discord.SelectOption(label="Sort: Average", value=SortBy.AVERAGE.value),
            discord.SelectOption(label="Sort: Threshold Margin", value=SortBy.MARGIN.value),
        ],
        row=0,
    )
    async def sort_select(
        self, interaction: discord.Interaction, select: discord.ui.Select
    ) -> None:
        self.query = self.query.model_copy(update={"sort_by": SortBy(select.values[0])})
        await self._rescan(interaction)

    @discord.ui.button(label="Prev", style=discord.ButtonStyle.secondary, row=1)
    async def prev_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        self.page = max(0, self.page - 1)
        self._sync_buttons()
        await interaction.response.edit_message(
            embed=build_scanner_embed(self.result, page=self.page, page_size=self.page_size),
            view=self,
        )

    @discord.ui.button(label="Next", style=discord.ButtonStyle.secondary, row=1)
    async def next_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        self.page = min(self._total_pages() - 1, self.page + 1)
        self._sync_buttons()
        await interaction.response.edit_message(
            embed=build_scanner_embed(self.result, page=self.page, page_size=self.page_size),
            view=self,
        )

    @discord.ui.button(label="Hide Questionable", style=discord.ButtonStyle.secondary, row=1)
    async def toggle_q_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        self.query = self.query.model_copy(
            update={"hide_questionable": not self.query.hide_questionable}
        )
        await self._rescan(interaction)

    @discord.ui.button(label="Export CSV", style=discord.ButtonStyle.secondary, row=1)
    async def csv_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        buf = scanner_result_to_csv(self.result)
        fname = f"scanner_{self.result.league.value.lower()}_{self.result.stat_code.lower()}.csv"
        await interaction.response.send_message(
            file=discord.File(buf, filename=fname), ephemeral=True
        )

    @discord.ui.button(label="Save Search", style=discord.ButtonStyle.secondary, row=2)
    async def save_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(
            SaveSearchModal(self.bot.db, "scanner", self.query.model_dump_json())
        )

    @discord.ui.button(label="Refresh", style=discord.ButtonStyle.primary, row=2)
    async def refresh_btn(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        await self._rescan(interaction)
