"""APScheduler job configuration for automated NBA/NFL sync and Discord daily posts."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from consistency_engine.domain.enums import League
from consistency_engine.ingestion.sync_service import SyncService

logger = structlog.get_logger(__name__)

_ET = "America/New_York"


def build_scheduler(
    sync_service: SyncService,
    daily_post_callback: Callable[[], Awaitable[None]] | None = None,
) -> AsyncIOScheduler:
    """Create and configure AsyncIOScheduler with league sync jobs."""
    scheduler = AsyncIOScheduler(timezone=_ET)

    async def _nba_postgame() -> None:
        logger.info("scheduled_job_start", job="nba_postgame")
        await sync_service.sync_recent(League.NBA, lookback_days=2, lookahead_days=2, include_reference=False)

    async def _nba_morning() -> None:
        logger.info("scheduled_job_start", job="nba_morning")
        await sync_service.sync_recent(League.NBA, lookback_days=2, lookahead_days=3, include_reference=True)

    async def _nba_injuries() -> None:
        logger.info("scheduled_job_start", job="nba_injuries")
        await sync_service.sync_injuries(League.NBA)

    async def _nfl_postgame() -> None:
        logger.info("scheduled_job_start", job="nfl_postgame")
        await sync_service.sync_recent(League.NFL, lookback_days=5, lookahead_days=7, include_reference=True)

    async def _nfl_injuries() -> None:
        logger.info("scheduled_job_start", job="nfl_injuries")
        await sync_service.sync_injuries(League.NFL)

    # NBA Post-Game Log Sync (04:30 AM & 08:00 AM ET)
    scheduler.add_job(_nba_postgame, CronTrigger(hour="4", minute="30", timezone=_ET), id="nba_postgame_early", replace_existing=True)
    scheduler.add_job(_nba_postgame, CronTrigger(hour="8", minute="0", timezone=_ET), id="nba_postgame_late", replace_existing=True)
    # NBA Morning Slate & Roster Sync (09:00 AM ET)
    scheduler.add_job(_nba_morning, CronTrigger(hour="9", minute="0", timezone=_ET), id="nba_morning", replace_existing=True)
    # NBA Injury Refresh (every 2 hours 10 AM - 10 PM ET)
    scheduler.add_job(_nba_injuries, CronTrigger(hour="10,12,14,16,18,20,22", minute="0", timezone=_ET), id="nba_injuries", replace_existing=True)

    # NFL Post-Game & Stat-Correction Sync (Mon, Tue, Thu, Fri 05:30 AM ET)
    scheduler.add_job(_nfl_postgame, CronTrigger(day_of_week="mon,tue,thu,fri", hour="5", minute="30", timezone=_ET), id="nfl_postgame", replace_existing=True)
    # NFL Injury & Roster Sync (Wed/Thu/Fri 18:00 ET + Sun 11:45 ET)
    scheduler.add_job(_nfl_injuries, CronTrigger(day_of_week="wed,thu,fri", hour="18", minute="0", timezone=_ET), id="nfl_injuries_weekday", replace_existing=True)
    scheduler.add_job(_nfl_injuries, CronTrigger(day_of_week="sun", hour="11", minute="45", timezone=_ET), id="nfl_injuries_sunday", replace_existing=True)

    if daily_post_callback is not None:
        scheduler.add_job(
            daily_post_callback,
            CronTrigger(minute="*/5", timezone=_ET),
            id="daily_post_dispatcher",
            replace_existing=True,
        )

    return scheduler
