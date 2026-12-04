"""Discord Bot Bootstrap & Lifecycle Manager."""

from __future__ import annotations

import asyncio
import io
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import discord
import structlog
from discord import app_commands
from discord.ext import commands

from consistency_engine.analytics import ConsistencyFinder
from consistency_engine.config import Settings, get_settings
from consistency_engine.domain.models import ConsistencyQuery
from consistency_engine.graphics import RenderCache, render_hit_sheet
from consistency_engine.ingestion import SyncService, build_scheduler
from consistency_engine.providers import ProviderRegistry
from consistency_engine.storage import ConsistencyRepository, Database
from discord_bot.autocomplete import AutocompleteIndex
from discord_bot.formatters import build_consistency_embed

logger = structlog.get_logger(__name__)
_ET_TZ = ZoneInfo("America/New_York")

COGS = [
    "discord_bot.cogs.player",
    "discord_bot.cogs.scanner",
    "discord_bot.cogs.personal",
    "discord_bot.cogs.admin",
]


class ConsistencyBot(commands.Bot):
    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)
        self.settings = settings
        self.db = Database(settings.database_url)
        self.registry = ProviderRegistry(settings, db=self.db)
        self.sync_service = SyncService(self.db, self.registry, settings=settings)
        self.autocomplete_index = AutocompleteIndex()
        self.render_cache = RenderCache(max_items=256)
        self.scheduler = None
        self._posted_today: set[tuple[int, str]] = set()

    async def setup_hook(self) -> None:
        await self.db.create_tables()
        await self.autocomplete_index.refresh(self.db)

        for ext in COGS:
            await self.load_extension(ext)

        if self.application_id is not None:
            if self.settings.discord_guild_id:
                guild = discord.Object(id=self.settings.discord_guild_id)
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
                logger.info("commands_synced_guild", guild_id=self.settings.discord_guild_id)
            else:
                await self.tree.sync()
                logger.info("commands_synced_global")

        @self.tree.error
        async def on_app_command_error(
            interaction: discord.Interaction, error: app_commands.AppCommandError
        ) -> None:
            orig = getattr(error, "original", error)
            if isinstance(error, app_commands.CommandOnCooldown):
                msg = f"Slow down a bit — try again in {error.retry_after:.1f}s."
            elif isinstance(orig, (LookupError, ValueError)):
                msg = str(orig)
            else:
                logger.exception("app_command_error", error=str(orig))
                msg = "Something went wrong running that command. Check `/status` or logs."

            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)

        if self.settings.enable_scheduler:
            scheduler = build_scheduler(
                self.sync_service, daily_post_callback=self._dispatch_daily_posts
            )
            scheduler.start()
            self.scheduler = scheduler
            logger.info("scheduler_started")

    async def _dispatch_daily_posts(self) -> None:
        now_et = datetime.now(_ET_TZ)
        today_str = now_et.strftime("%Y-%m-%d")

        repo = ConsistencyRepository()
        async with self.db.session() as session:
            schedules = await repo.list_daily_schedules(session, enabled_only=True)

        for sched in schedules:
            key = (sched.id, today_str)
            if key in self._posted_today:
                continue
            # Match when current ET time is within 0..4 minutes after scheduled HH:MM
            sh, sm = map(int, sched.post_time_et.split(":"))
            sched_mins = sh * 60 + sm
            cur_mins = now_et.hour * 60 + now_et.minute
            if not (0 <= cur_mins - sched_mins < 5):
                continue
            channel = self.get_channel(sched.channel_id)
            if channel is None or not isinstance(channel, discord.abc.Messageable):
                continue
            try:
                query = ConsistencyQuery.model_validate(json.loads(sched.config_json))
                async with self.db.session() as session:
                    result = await ConsistencyFinder().discover(session, query)
                if not result.rows:
                    continue
                png = await asyncio.to_thread(
                    render_hit_sheet, result, self.settings.assets_dir
                )
                await channel.send(
                    embed=build_consistency_embed(result),
                    file=discord.File(io.BytesIO(png), filename="daily_consistency.png"),
                )
                self._posted_today.add(key)
            except Exception as exc:
                logger.error("daily_post_failed", schedule_id=sched.id, error=str(exc))

    async def on_ready(self) -> None:
        logger.info("bot_ready", user=str(self.user), guilds=len(self.guilds))

    async def close(self) -> None:
        if self.scheduler is not None:
            self.scheduler.shutdown(wait=False)
        await self.registry.close()
        await self.db.close()
        await super().close()


def main() -> None:
    settings = get_settings()
    if not settings.discord_token:
        raise SystemExit(
            "DISCORD_TOKEN is not set. Copy .env.example to .env and add your Discord bot token. "
            "See README.md for step-by-step Discord Developer Portal setup."
        )
    if settings.discord_token == "your_discord_bot_token_here":
        raise SystemExit(
            "DISCORD_TOKEN in your .env file is still the placeholder. Open .env, replace "
            "your_discord_bot_token_here with the token from the Discord Developer Portal "
            "(Bot -> Reset Token), save, and run again."
        )
    bot = ConsistencyBot(settings)
    bot.run(settings.discord_token)


if __name__ == "__main__":
    main()
