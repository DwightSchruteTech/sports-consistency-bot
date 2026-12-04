"""Idempotent sync & backfill service for teams, rosters, schedules, game logs, and injuries."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import structlog

from consistency_engine.config import Settings
from consistency_engine.domain.dtos import PlayerDTO, PlayerGameLogDTO
from consistency_engine.domain.enums import League
from consistency_engine.providers.base import SportsDataProvider
from consistency_engine.providers.registry import ProviderRegistry
from consistency_engine.storage.db import Database
from consistency_engine.storage.repositories import ConsistencyRepository

logger = structlog.get_logger(__name__)
_ET_TZ = ZoneInfo("America/New_York")


class SyncService:
    """Orchestrates provider-to-database synchronization with full audit logging."""

    def __init__(
        self,
        db: Database,
        registry: ProviderRegistry,
        settings: Settings | None = None,
    ) -> None:
        self.db = db
        self.registry = registry
        self.settings = settings
        self.repo = ConsistencyRepository()

    def _get_provider(self, league: League) -> SportsDataProvider:
        return self.registry.get_provider(league)

    async def resolve_season(self, league: League) -> int:
        if self.settings is not None:
            if league == League.NBA and self.settings.nba_season:
                return self.settings.nba_season
            if league == League.NFL and self.settings.nfl_season:
                return self.settings.nfl_season
        provider = self._get_provider(league)
        return await provider.detect_current_season()

    async def sync_reference(
        self,
        league: League,
        season: int | None = None,
        include_injuries: bool = True,
    ) -> int:
        provider = self._get_provider(league)
        target_season = season or await self.resolve_season(league)

        async with self.db.session() as session:
            run = await self.repo.start_sync_run(
                session, league, provider.provider_name, "rosters"
            )
            run_id = run.id

        total_rows = 0
        try:
            teams = list(await provider.fetch_teams())
            players = list(await provider.fetch_active_players(target_season))
            injuries = list(await provider.fetch_injuries()) if include_injuries else []

            async with self.db.session() as session:
                await self.repo.upsert_teams(session, teams)
                await self.repo.upsert_players(session, players)
                inj_count = (
                    await self.repo.replace_injuries(
                        session, league, provider.provider_name, injuries
                    )
                    if include_injuries
                    else 0
                )
                total_rows = len(teams) + len(players) + inj_count
                await self.repo.finish_sync_run(session, run_id, "SUCCESS", total_rows)
            logger.info(
                "sync_reference_complete",
                league=league.value,
                teams=len(teams),
                players=len(players),
                injuries=len(injuries),
            )
            return total_rows
        except Exception as exc:
            async with self.db.session() as session:
                await self.repo.finish_sync_run(
                    session, run_id, "FAILED", total_rows, str(exc)
                )
            logger.error("sync_reference_failed", league=league.value, error=str(exc))
            raise

    async def sync_injuries(self, league: League) -> int:
        provider = self._get_provider(league)
        async with self.db.session() as session:
            run = await self.repo.start_sync_run(
                session, league, provider.provider_name, "injuries"
            )
            run_id = run.id
        try:
            injuries = list(await provider.fetch_injuries())
            async with self.db.session() as session:
                count = await self.repo.replace_injuries(
                    session, league, provider.provider_name, injuries
                )
                await self.repo.finish_sync_run(session, run_id, "SUCCESS", count)
            return count
        except Exception as exc:
            async with self.db.session() as session:
                await self.repo.finish_sync_run(session, run_id, "FAILED", 0, str(exc))
            raise

    async def sync_date_range(
        self,
        league: League,
        start_date: date,
        end_date: date,
        season: int | None = None,
        include_logs: bool = True,
    ) -> dict[str, int]:
        provider = self._get_provider(league)
        target_season = season or await self.resolve_season(league)

        async with self.db.session() as session:
            run = await self.repo.start_sync_run(
                session,
                league,
                provider.provider_name,
                "game_logs" if include_logs else "schedule",
            )
            run_id = run.id

        games_count = 0
        logs_count = 0
        try:
            # Ensure teams exist before games
            async with self.db.session() as session:
                team_map = await self.repo.get_team_external_map(
                    session, league, provider.provider_name
                )
            if not team_map:
                teams = list(await provider.fetch_teams())
                async with self.db.session() as session:
                    await self.repo.upsert_teams(session, teams)

            games = list(
                await provider.fetch_schedule(start_date, end_date, season=target_season)
            )
            async with self.db.session() as session:
                gmap = await self.repo.upsert_games(session, games)
                games_count = len(gmap)

            if include_logs:
                logs = list(
                    await provider.fetch_game_logs(start_date, end_date, target_season)
                )
                async with self.db.session() as session:
                    await self._ensure_missing_players(session, league, provider.provider_name, logs)
                    logs_count = await self.repo.upsert_game_logs(session, logs)

            async with self.db.session() as session:
                await self.repo.finish_sync_run(
                    session, run_id, "SUCCESS", games_count + logs_count
                )
            logger.info(
                "sync_date_range_complete",
                league=league.value,
                start=start_date.isoformat(),
                end=end_date.isoformat(),
                games=games_count,
                logs=logs_count,
            )
            return {"games": games_count, "logs": logs_count}
        except Exception as exc:
            async with self.db.session() as session:
                await self.repo.finish_sync_run(
                    session, run_id, "FAILED", games_count + logs_count, str(exc)
                )
            logger.error("sync_date_range_failed", league=league.value, error=str(exc))
            raise

    async def _ensure_missing_players(
        self,
        session: object,
        league: League,
        provider_name: str,
        logs: list[PlayerGameLogDTO],
    ) -> None:
        from sqlalchemy.ext.asyncio import AsyncSession

        assert isinstance(session, AsyncSession)
        existing_map = await self.repo.get_player_external_map(session, league, provider_name)
        stubs: dict[str, PlayerDTO] = {}
        for log in logs:
            if log.player_external_id in existing_map or log.player_external_id in stubs:
                continue
            full_name = (log.player_full_name or f"Player {log.player_external_id}").strip()
            parts = full_name.split(" ")
            stubs[log.player_external_id] = PlayerDTO(
                league=league,
                provider=provider_name,
                external_id=log.player_external_id,
                team_external_id=log.team_external_id,
                full_name=full_name,
                first_name=parts[0],
                last_name=parts[-1] if len(parts) > 1 else "",
                position=log.player_position,
                is_active=True,
            )
        if stubs:
            await self.repo.upsert_players(session, list(stubs.values()))

    async def sync_recent(
        self,
        league: League,
        lookback_days: int = 3,
        lookahead_days: int = 2,
        include_reference: bool = True,
    ) -> dict[str, int]:
        today_et = datetime.now(_ET_TZ).date()
        if include_reference:
            await self.sync_reference(league, include_injuries=True)
        return await self.sync_date_range(
            league=league,
            start_date=today_et - timedelta(days=lookback_days),
            end_date=today_et + timedelta(days=lookahead_days),
            include_logs=True,
        )
