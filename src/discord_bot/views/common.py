"""Shared Discord UI helpers & modals."""

from __future__ import annotations

import discord

from consistency_engine.storage.db import Database
from consistency_engine.storage.repositories import ConsistencyRepository


class SaveSearchModal(discord.ui.Modal, title="Save Search"):
    name_input: discord.ui.TextInput = discord.ui.TextInput(
        label="Name for this saved search",
        placeholder="e.g., Jokic 10+ REB L10",
        max_length=60,
        required=True,
    )

    def __init__(
        self,
        db: Database,
        command_type: str,
        params_json: str,
    ) -> None:
        super().__init__()
        self.db = db
        self.command_type = command_type
        self.params_json = params_json

    async def on_submit(self, interaction: discord.Interaction) -> None:
        repo = ConsistencyRepository()
        async with self.db.session() as session:
            await repo.save_search(
                session=session,
                discord_user_id=interaction.user.id,
                guild_id=interaction.guild_id,
                name=self.name_input.value.strip(),
                command_type=self.command_type,
                params_json=self.params_json,
            )
        await interaction.response.send_message(
            f"Saved search **{self.name_input.value.strip()}** (`/{self.command_type}`). Use `/saved list` or `/saved run` anytime.",
            ephemeral=True,
        )
