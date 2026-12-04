"""Daily slate custom condition scanner (/scanner)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from consistency_engine.analytics.evaluator import (
    compute_series_metrics,
    format_condition,
)
from consistency_engine.catalogs import get_catalog
from consistency_engine.domain.enums import InjuryStatus, League, Operator, SortBy
from consistency_engine.domain.models import ScannerQuery, ScannerResult, ScannerRow
from consistency_engine.storage.repositories import ConsistencyRepository


class SlateScanner:
    """Scans all active players on a daily slate against a custom stat condition."""

    def __init__(self, repo: ConsistencyRepository | None = None) -> None:
        self.repo = repo or ConsistencyRepository()

    async def scan(
        self, session: AsyncSession, query: ScannerQuery
    ) -> ScannerResult:
        catalog = get_catalog(query.league)
        stat_def = catalog.get(query.stat_code)

        slate_date, games = await self.repo.get_slate_games(
            session, query.league, query.target_date
        )
        teams_map = await self.repo.get_teams_map(session, query.league)

        # Build team_id -> (opponent_abbr, is_home)
        slate_matchups: dict[int, tuple[str, bool]] = {}
        for g in games:
            home_team = teams_map.get(g.home_team_id)
            away_team = teams_map.get(g.away_team_id)
            if home_team and away_team:
                slate_matchups[g.home_team_id] = (away_team.abbreviation, True)
                slate_matchups[g.away_team_id] = (home_team.abbreviation, False)

        if query.team_abbr:
            team_row = await self.repo.get_team_by_abbr(
                session, query.league, query.team_abbr
            )
            if team_row is None:
                raise LookupError(f"Team '{query.team_abbr}' not found in {query.league.value}")
            team_ids = [team_row.id]
            if team_row.id not in slate_matchups:
                slate_matchups[team_row.id] = ("TBD", True)
        else:
            team_ids = list(slate_matchups.keys())

        players, injuries, logs_by_player = await self.repo.get_slate_player_logs(
            session, query.league, team_ids, season=query.season
        )

        pos_filter = query.position.strip().upper() if query.position else None
        rows: list[ScannerRow] = []
        candidates_scanned = 0

        for player in players:
            if pos_filter and (
                (player.position or "").upper() != pos_filter
                and (player.position_group or "").upper() != pos_filter
            ):
                continue

            injury = injuries.get(player.id)
            inj_status = InjuryStatus(injury.status) if injury else None
            if injury and injury.is_reliable:
                if query.hide_out and inj_status == InjuryStatus.OUT:
                    continue
                if query.hide_questionable and inj_status in {
                    InjuryStatus.QUESTIONABLE,
                    InjuryStatus.DOUBTFUL,
                }:
                    continue

            p_logs = logs_by_player.get(player.id, [])
            if not p_logs:
                continue

            window_logs = p_logs[: query.last_n] if query.last_n > 0 else p_logs
            if len(window_logs) == 0:
                continue

            # Role floor check
            avg_min: float | None = None
            avg_snap: float | None = None
            if query.league == League.NBA:
                mins = [r["minutes"] for r in window_logs if r.get("minutes") is not None]
                avg_min = round(sum(mins) / len(mins), 1) if mins else 0.0
                if avg_min < query.min_minutes:
                    continue
            else:
                snaps = [r["snap_pct"] for r in window_logs if r.get("snap_pct") is not None]
                if snaps:
                    avg_snap = round(sum(snaps) / len(snaps), 3)
                    if avg_snap < query.min_snap_pct:
                        continue

            candidates_scanned += 1
            values = [stat_def.extractor(r) for r in window_logs]
            metrics = compute_series_metrics(values, query.operator, query.threshold)

            if metrics.hit_rate < query.min_hit_rate:
                continue

            team = teams_map.get(player.team_id) if player.team_id else None
            opp_abbr, is_home = slate_matchups.get(player.team_id or -1, ("TBD", True))
            margin = (
                round(query.threshold - metrics.mean, 2)
                if query.operator == Operator.UNDER
                else round(metrics.mean - query.threshold, 2)
            )

            rows.append(
                ScannerRow(
                    player_id=player.id,
                    player_name=player.full_name,
                    team_abbr=team.abbreviation if team else "FA",
                    opponent_abbr=opp_abbr,
                    is_home=is_home,
                    position=player.position,
                    injury_status=inj_status,
                    injury_detail=injury.detail if injury else None,
                    eligible_games=metrics.eligible_games,
                    hits=metrics.hits,
                    exact_line_hits=metrics.exact_line_hits,
                    hit_rate=metrics.hit_rate,
                    mean=metrics.mean,
                    min_val=metrics.min_val,
                    max_val=metrics.max_val,
                    current_streak=metrics.current_streak,
                    margin=margin,
                    avg_minutes=avg_min,
                    avg_snap_pct=avg_snap,
                )
            )

        # Sorting
        if query.sort_by == SortBy.HIT_RATE:
            rows.sort(
                key=lambda r: (r.hit_rate, r.eligible_games, r.current_streak, r.margin),
                reverse=True,
            )
        elif query.sort_by == SortBy.STREAK:
            rows.sort(
                key=lambda r: (r.current_streak, r.hit_rate, r.margin),
                reverse=True,
            )
        elif query.sort_by == SortBy.AVERAGE:
            rows.sort(
                key=lambda r: (r.mean, r.hit_rate),
                reverse=(query.operator != Operator.UNDER),
            )
        elif query.sort_by == SortBy.MARGIN:
            rows.sort(
                key=lambda r: (r.margin, r.hit_rate),
                reverse=True,
            )

        warnings: list[str] = []
        if not games and not query.team_abbr:
            warnings.append(f"No {query.league.value} games found for slate date {slate_date}.")
        updated_at = await self.repo.get_latest_sync_timestamp(session, query.league)

        return ScannerResult(
            league=query.league,
            stat_code=stat_def.code,
            stat_label=stat_def.label,
            threshold=query.threshold,
            operator=query.operator,
            condition_text=format_condition(query.threshold, query.operator, stat_def.short_label),
            target_date=slate_date,
            last_n=query.last_n,
            min_hit_rate=query.min_hit_rate,
            slate_games_count=len(games),
            total_candidates_scanned=candidates_scanned,
            rows=rows[: query.max_results],
            data_updated_at=updated_at,
            warnings=warnings,
        )
