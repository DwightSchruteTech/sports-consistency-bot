"""Side-by-side player comparison evaluator (/compare)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from consistency_engine.analytics.evaluator import PlayerEvaluator, format_condition
from consistency_engine.catalogs import get_catalog
from consistency_engine.domain.models import (
    CompareQuery,
    CompareResult,
    PlayerEvaluationResult,
    PlayerQuery,
)
from consistency_engine.storage.repositories import ConsistencyRepository


class CompareEvaluator:
    """Compares 2-3 players on the same stat, operator, and threshold."""

    def __init__(self, repo: ConsistencyRepository | None = None) -> None:
        self.repo = repo or ConsistencyRepository()
        self.player_eval = PlayerEvaluator(self.repo)

    async def compare(
        self, session: AsyncSession, query: CompareQuery
    ) -> CompareResult:
        catalog = get_catalog(query.league)
        stat_def = catalog.get(query.stat_code)
        effective_n = query.last_n or catalog.default_last_n

        results: list[PlayerEvaluationResult] = []
        for pname in query.player_names[:3]:
            res = await self.player_eval.evaluate(
                session,
                PlayerQuery(
                    league=query.league,
                    player_name=pname,
                    stat_code=stat_def.code,
                    threshold=query.threshold,
                    operator=query.operator,
                    last_n=effective_n,
                    season=query.season,
                ),
            )
            results.append(res)

        updated_at = await self.repo.get_latest_sync_timestamp(session, query.league)
        return CompareResult(
            league=query.league,
            stat_code=stat_def.code,
            stat_label=stat_def.label,
            threshold=query.threshold,
            operator=query.operator,
            condition_text=format_condition(query.threshold, query.operator, stat_def.short_label),
            window_label=f"L{effective_n}" if effective_n > 0 else "Season",
            players=results,
            data_updated_at=updated_at,
        )
