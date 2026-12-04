"""Comprehensive splits evaluator (/splits): L5..Season, Home/Away, Win/Loss."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from consistency_engine.analytics.evaluator import format_condition, summarize_split
from consistency_engine.catalogs import get_catalog
from consistency_engine.domain.enums import League, LocationFilter, Operator
from consistency_engine.domain.models import SplitsResult
from consistency_engine.storage.repositories import ConsistencyRepository


class SplitsEvaluator:
    """Computes full split breakdown for one player, stat, and threshold."""

    def __init__(self, repo: ConsistencyRepository | None = None) -> None:
        self.repo = repo or ConsistencyRepository()

    async def evaluate(
        self,
        session: AsyncSession,
        league: League,
        player_name: str,
        stat_code: str,
        threshold: float,
        operator: Operator = Operator.AT_LEAST,
        season: int | None = None,
    ) -> SplitsResult:
        catalog = get_catalog(league)
        stat_def = catalog.get(stat_code)
        player, team, _ = await self.repo.find_player(
            session, league, player_name=player_name
        )
        logs, _ = await self.repo.get_player_game_logs(
            session,
            league,
            player.id,
            season=season,
            location=LocationFilter.ALL,
        )

        splits = [
            summarize_split("Last 5", logs[:5], stat_def, operator, threshold),
            summarize_split("Last 10", logs[:10], stat_def, operator, threshold),
            summarize_split("Last 15", logs[:15], stat_def, operator, threshold),
            summarize_split("Last 20", logs[:20], stat_def, operator, threshold),
            summarize_split("Season", logs, stat_def, operator, threshold),
            summarize_split(
                "Home", [r for r in logs if r["is_home"]], stat_def, operator, threshold
            ),
            summarize_split(
                "Away", [r for r in logs if not r["is_home"]], stat_def, operator, threshold
            ),
            summarize_split(
                "In Wins",
                [r for r in logs if r.get("won") is True],
                stat_def,
                operator,
                threshold,
            ),
            summarize_split(
                "In Losses",
                [r for r in logs if r.get("won") is False],
                stat_def,
                operator,
                threshold,
            ),
        ]
        updated_at = await self.repo.get_latest_sync_timestamp(session, league)
        warnings = ["No eligible games found."] if not logs else []
        return SplitsResult(
            league=league,
            player_id=player.id,
            player_name=player.full_name,
            team_abbr=team.abbreviation if team else "FA",
            position=player.position,
            stat_code=stat_def.code,
            stat_label=stat_def.label,
            threshold=threshold,
            operator=operator,
            condition_text=format_condition(threshold, operator, stat_def.short_label),
            splits=splits,
            data_updated_at=updated_at,
            warnings=warnings,
        )
