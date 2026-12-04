"""Multi-threshold staircase (/ladder) evaluator."""

from __future__ import annotations

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession

from consistency_engine.analytics.evaluator import (
    compute_series_metrics,
    format_condition,
)
from consistency_engine.catalogs import StatDefinition, get_catalog
from consistency_engine.domain.enums import InjuryStatus, LocationFilter
from consistency_engine.domain.models import LadderQuery, LadderResult, LadderStep
from consistency_engine.storage.repositories import ConsistencyRepository


def select_ladder_thresholds(
    stat_def: StatDefinition, values: list[float], max_steps: int = 7
) -> list[float]:
    """Auto-center 6-7 ascending meaningful thresholds around the player's median."""
    ladder = list(stat_def.default_ladder)
    if not values:
        return ladder[:max_steps]
    med = float(np.median(np.asarray(values, dtype=np.float64)))
    if not ladder:
        step = 1.0 if med < 10 else 5.0
        base = max(1.0, round(med / step) * step - 2 * step)
        return [base + i * step for i in range(max_steps)]

    if len(ladder) <= max_steps:
        return ladder

    # Pick slice of length max_steps centered around nearest threshold to median
    nearest_idx = min(range(len(ladder)), key=lambda i: abs(ladder[i] - med))
    half = max_steps // 2
    start = max(0, nearest_idx - half)
    if start + max_steps > len(ladder):
        start = max(0, len(ladder) - max_steps)
    return ladder[start : start + max_steps]


class LadderEvaluator:
    """Evaluates a player across a staircase of ascending thresholds."""

    def __init__(self, repo: ConsistencyRepository | None = None) -> None:
        self.repo = repo or ConsistencyRepository()

    async def evaluate(
        self, session: AsyncSession, query: LadderQuery
    ) -> LadderResult:
        catalog = get_catalog(query.league)
        stat_def = catalog.get(query.stat_code)

        player, team, injury = await self.repo.find_player(
            session,
            query.league,
            player_id=query.player_id,
            player_name=query.player_name,
        )
        logs, _ = await self.repo.get_player_game_logs(
            session,
            query.league,
            player.id,
            season=query.season,
            location=query.location,
        )

        effective_n = query.last_n if query.last_n is not None else catalog.default_last_n
        if effective_n > 0:
            window_logs = logs[:effective_n]
            window_label = f"L{effective_n}"
        else:
            window_logs = logs
            window_label = "Season"

        if query.location != LocationFilter.ALL:
            loc = "Home" if query.location == LocationFilter.HOME else "Away"
            window_label = f"{window_label} ({loc})"

        values = [stat_def.extractor(r) for r in window_logs]
        thresholds = (
            sorted(set(query.thresholds))
            if query.thresholds
            else select_ladder_thresholds(stat_def, values)
        )

        steps: list[LadderStep] = []
        exact_total = 0
        for thr in thresholds:
            m = compute_series_metrics(values, query.operator, thr)
            exact_total += m.exact_line_hits
            steps.append(
                LadderStep(
                    threshold=thr,
                    condition_text=format_condition(thr, query.operator, stat_def.short_label),
                    hits=m.hits,
                    games=m.eligible_games,
                    exact_line_hits=m.exact_line_hits,
                    hit_rate=m.hit_rate,
                    current_streak=m.current_streak,
                )
            )

        base_metrics = compute_series_metrics(values, query.operator, thresholds[0] if thresholds else 0.0)
        warnings: list[str] = []
        if base_metrics.eligible_games == 0:
            warnings.append("No eligible played games found.")
        elif base_metrics.eligible_games < 5:
            warnings.append(f"Low sample size (n={base_metrics.eligible_games}).")
        if exact_total > 0:
            warnings.append("Whole-number equality counts as a hit per engine push rule.")

        updated_at = await self.repo.get_latest_sync_timestamp(session, query.league)

        return LadderResult(
            league=query.league,
            player_id=player.id,
            player_name=player.full_name,
            team_abbr=team.abbreviation if team else "FA",
            team_name=team.full_name if team else "Free Agent",
            position=player.position,
            injury_status=InjuryStatus(injury.status) if injury else None,
            stat_code=stat_def.code,
            stat_label=stat_def.label,
            operator=query.operator,
            window_label=window_label,
            eligible_games=base_metrics.eligible_games,
            mean=base_metrics.mean,
            median=base_metrics.median,
            min_val=base_metrics.min_val,
            max_val=base_metrics.max_val,
            steps=steps,
            data_updated_at=updated_at,
            warnings=warnings,
        )
