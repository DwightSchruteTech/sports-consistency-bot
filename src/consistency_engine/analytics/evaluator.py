"""Single-player evaluation engine, push/equality rules, streaks, and splits.

Push / Equality Policy (Noah Khan spec):
    Equality ALWAYS counts as a hit for `at_least` (`>=`), AND for whole-number
    `over` and `under` thresholds (e.g., recording 7 on `Over 7` or `Under 7`
    is a hit). Fractional / half-point lines (e.g., `7.5`) are strict (`>` / `<`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession

from consistency_engine.catalogs import StatDefinition, get_catalog
from consistency_engine.domain.enums import (
    InjuryStatus,
    LocationFilter,
    Operator,
    SeasonType,
)
from consistency_engine.domain.models import (
    GameLogEntry,
    PlayerEvaluationResult,
    PlayerQuery,
    SplitSummary,
)
from consistency_engine.storage.repositories import ConsistencyRepository

_EPS = 1e-9


def is_whole_number(value: float) -> bool:
    """Return True if value represents an integer threshold (e.g. 7 or 7.0)."""
    return math.isclose(value, round(value), abs_tol=_EPS)


def format_threshold(value: float) -> str:
    if is_whole_number(value):
        return str(int(round(value)))
    return f"{value:g}"


def format_condition(threshold: float, operator: Operator, stat_short: str) -> str:
    t_str = format_threshold(threshold)
    if operator == Operator.AT_LEAST:
        return f"{t_str}+ {stat_short}"
    if operator == Operator.OVER:
        return f"Over {t_str} {stat_short}"
    return f"Under {t_str} {stat_short}"


def evaluate_value(value: float, operator: Operator, threshold: float) -> tuple[bool, bool]:
    """Evaluate a single stat value against (operator, threshold).

    Returns:
        (is_hit, is_exact_line_hit)

    Rule:
        - `at_least`: value >= threshold (equality is a hit)
        - `over`: if whole-number threshold -> value >= threshold (equality is a hit);
                  if fractional (e.g. 7.5) -> value > threshold (strict)
        - `under`: if whole-number threshold -> value <= threshold (equality is a hit);
                   if fractional (e.g. 7.5) -> value < threshold (strict)
    """
    on_line = math.isclose(value, threshold, abs_tol=_EPS)
    if operator == Operator.AT_LEAST:
        return (value >= threshold - _EPS), on_line
    whole = is_whole_number(threshold)
    if operator == Operator.OVER:
        if whole:
            return (value >= threshold - _EPS), on_line
        return (value > threshold + _EPS), False
    # Operator.UNDER
    if whole:
        return (value <= threshold + _EPS), on_line
    return (value < threshold - _EPS), False


@dataclass(slots=True)
class SeriesMetrics:
    eligible_games: int
    hits: int
    misses: int
    exact_line_hits: int
    hit_rate: float
    mean: float
    median: float
    std_dev: float | None
    min_val: float
    max_val: float
    current_streak: int
    current_miss_streak: int
    longest_streak: int
    hit_flags: list[bool]
    exact_flags: list[bool]


def compute_series_metrics(
    values_newest_first: list[float],
    operator: Operator,
    threshold: float,
) -> SeriesMetrics:
    """Compute hit rate, summary stats, and streaks over newest-first values."""
    n = len(values_newest_first)
    if n == 0:
        return SeriesMetrics(
            eligible_games=0,
            hits=0,
            misses=0,
            exact_line_hits=0,
            hit_rate=0.0,
            mean=0.0,
            median=0.0,
            std_dev=None,
            min_val=0.0,
            max_val=0.0,
            current_streak=0,
            current_miss_streak=0,
            longest_streak=0,
            hit_flags=[],
            exact_flags=[],
        )

    hit_flags: list[bool] = []
    exact_flags: list[bool] = []
    for val in values_newest_first:
        h, ex = evaluate_value(val, operator, threshold)
        hit_flags.append(h)
        exact_flags.append(ex)

    arr = np.asarray(values_newest_first, dtype=np.float64)
    hits = sum(1 for h in hit_flags if h)
    misses = n - hits
    exact_line_hits = sum(1 for ex in exact_flags if ex)
    hit_rate = round((hits / n) * 100.0, 1)

    mean = round(float(np.mean(arr)), 2)
    median = round(float(np.median(arr)), 2)
    std_dev = round(float(np.std(arr, ddof=1)), 2) if n >= 2 else None
    min_val = round(float(np.min(arr)), 2)
    max_val = round(float(np.max(arr)), 2)

    # Current active hit streak from index 0 (most recent game)
    cur_hit = 0
    for h in hit_flags:
        if h:
            cur_hit += 1
        else:
            break

    cur_miss = 0
    for h in hit_flags:
        if not h:
            cur_miss += 1
        else:
            break

    longest = 0
    run = 0
    for h in hit_flags:
        if h:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0

    return SeriesMetrics(
        eligible_games=n,
        hits=hits,
        misses=misses,
        exact_line_hits=exact_line_hits,
        hit_rate=hit_rate,
        mean=mean,
        median=median,
        std_dev=std_dev,
        min_val=min_val,
        max_val=max_val,
        current_streak=cur_hit,
        current_miss_streak=cur_miss,
        longest_streak=longest,
        hit_flags=hit_flags,
        exact_flags=exact_flags,
    )


def summarize_split(
    label: str,
    logs: list[dict[str, Any]],
    stat_def: StatDefinition,
    operator: Operator,
    threshold: float,
) -> SplitSummary:
    if not logs:
        return SplitSummary(label=label, games=0, hits=0, hit_rate=None, mean=None, exact_line_hits=0)
    vals = [stat_def.extractor(r) for r in logs]
    m = compute_series_metrics(vals, operator, threshold)
    return SplitSummary(
        label=label,
        games=m.eligible_games,
        hits=m.hits,
        hit_rate=m.hit_rate,
        mean=m.mean,
        exact_line_hits=m.exact_line_hits,
    )


class PlayerEvaluator:
    """Evaluates single-player consistency queries against stored game logs."""

    def __init__(self, repo: ConsistencyRepository | None = None) -> None:
        self.repo = repo or ConsistencyRepository()

    async def evaluate(
        self, session: AsyncSession, query: PlayerQuery
    ) -> PlayerEvaluationResult:
        catalog = get_catalog(query.league)
        stat_def = catalog.get(query.stat_code)

        player, team, injury = await self.repo.find_player(
            session,
            query.league,
            player_id=query.player_id,
            player_name=query.player_name,
        )

        opp_id: int | None = None
        if query.opponent_abbr:
            opp_row = await self.repo.get_team_by_abbr(
                session, query.league, query.opponent_abbr
            )
            if opp_row is None:
                raise LookupError(
                    f"Team '{query.opponent_abbr}' not found in {query.league.value}"
                )
            opp_id = opp_row.id

        # Full season eligible logs (newest-first) for splits
        all_season_logs, dnp_count = await self.repo.get_player_game_logs(
            session,
            query.league,
            player.id,
            season=query.season,
            include_postseason=query.include_postseason,
            location=LocationFilter.ALL,
            opponent_id=None,
        )

        # Apply query filters (location, opponent, last_n)
        filtered = all_season_logs
        if query.location == LocationFilter.HOME:
            filtered = [r for r in filtered if r["is_home"]]
        elif query.location == LocationFilter.AWAY:
            filtered = [r for r in filtered if not r["is_home"]]
        if opp_id is not None:
            filtered = [r for r in filtered if r["opponent_id"] == opp_id]

        default_n = catalog.default_last_n
        effective_n = query.last_n
        if effective_n is not None and effective_n > 0:
            window_logs = filtered[:effective_n]
            window_label = f"L{effective_n}"
        elif query.last_n is None and opp_id is None and query.location == LocationFilter.ALL:
            window_logs = filtered[:default_n]
            window_label = f"L{default_n}"
        else:
            window_logs = filtered
            window_label = "Season"

        if query.location != LocationFilter.ALL:
            loc_tag = "Home" if query.location == LocationFilter.HOME else "Away"
            window_label = f"{window_label} ({loc_tag})"
        if query.opponent_abbr:
            window_label = f"{window_label} vs {query.opponent_abbr.upper()}"

        values = [stat_def.extractor(r) for r in window_logs]
        metrics = compute_series_metrics(values, query.operator, query.threshold)

        entries: list[GameLogEntry] = []
        for idx, row in enumerate(window_logs):
            entries.append(
                GameLogEntry(
                    game_id=row["game_id"],
                    game_date=row["game_date"],
                    season=row["season"],
                    season_type=SeasonType(row["season_type"]),
                    week=row.get("week"),
                    opponent_abbr=row["opponent_abbr"],
                    is_home=row["is_home"],
                    team_score=row.get("team_score"),
                    opponent_score=row.get("opponent_score"),
                    won=row.get("won"),
                    minutes=row.get("minutes"),
                    snap_pct=row.get("snap_pct"),
                    value=values[idx],
                    hit=metrics.hit_flags[idx],
                    exact_line_hit=metrics.exact_flags[idx],
                )
            )

        mins_list = [r["minutes"] for r in window_logs if r.get("minutes") is not None]
        snaps_list = [r["snap_pct"] for r in window_logs if r.get("snap_pct") is not None]

        # Standard splits over all_season_logs
        splits = [
            summarize_split("L5", all_season_logs[:5], stat_def, query.operator, query.threshold),
            summarize_split("L10", all_season_logs[:10], stat_def, query.operator, query.threshold),
            summarize_split("L15", all_season_logs[:15], stat_def, query.operator, query.threshold),
            summarize_split("L20", all_season_logs[:20], stat_def, query.operator, query.threshold),
            summarize_split("Season", all_season_logs, stat_def, query.operator, query.threshold),
            summarize_split(
                "Home",
                [r for r in all_season_logs if r["is_home"]],
                stat_def,
                query.operator,
                query.threshold,
            ),
            summarize_split(
                "Away",
                [r for r in all_season_logs if not r["is_home"]],
                stat_def,
                query.operator,
                query.threshold,
            ),
        ]

        warnings: list[str] = []
        low_sample = metrics.eligible_games < 5
        if metrics.eligible_games == 0:
            warnings.append("No eligible played games found matching these filters.")
        elif low_sample:
            warnings.append(f"Low sample size (n={metrics.eligible_games}). Interpret cautiously.")
        if injury and injury.is_reliable and injury.status != InjuryStatus.ACTIVE.value:
            detail = f": {injury.detail}" if injury.detail else ""
            warnings.append(f"Injury report: {injury.status}{detail}")
        if metrics.exact_line_hits > 0:
            warnings.append(
                f"{metrics.exact_line_hits} game(s) landed exactly on {format_threshold(query.threshold)} (counted as hit per equality rule)."
            )

        updated_at = await self.repo.get_latest_sync_timestamp(session, query.league)
        passes_min = (
            metrics.hit_rate >= query.min_hit_rate
            if query.min_hit_rate is not None and metrics.eligible_games > 0
            else None
        )

        return PlayerEvaluationResult(
            league=query.league,
            player_id=player.id,
            player_name=player.full_name,
            team_abbr=team.abbreviation if team else "FA",
            team_name=team.full_name if team else "Free Agent",
            position=player.position,
            injury_status=InjuryStatus(injury.status) if injury else None,
            injury_detail=injury.detail if injury else None,
            stat_code=stat_def.code,
            stat_label=stat_def.label,
            threshold=query.threshold,
            operator=query.operator,
            condition_text=format_condition(query.threshold, query.operator, stat_def.short_label),
            window_label=window_label,
            eligible_games=metrics.eligible_games,
            dnp_games_excluded=dnp_count,
            hits=metrics.hits,
            misses=metrics.misses,
            exact_line_hits=metrics.exact_line_hits,
            hit_rate=metrics.hit_rate,
            passes_min_hit_rate=passes_min,
            low_sample=low_sample,
            mean=metrics.mean,
            median=metrics.median,
            std_dev=metrics.std_dev,
            min_val=metrics.min_val,
            max_val=metrics.max_val,
            current_streak=metrics.current_streak,
            current_miss_streak=metrics.current_miss_streak,
            longest_streak=metrics.longest_streak,
            avg_minutes=round(sum(mins_list) / len(mins_list), 1) if mins_list else None,
            avg_snap_pct=round(sum(snaps_list) / len(snaps_list), 3) if snaps_list else None,
            splits=splits,
            games=entries,
            data_updated_at=updated_at,
            warnings=warnings,
        )
