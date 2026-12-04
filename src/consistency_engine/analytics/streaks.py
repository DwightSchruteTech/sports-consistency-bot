"""Active hit & miss streak leaderboard evaluator (/streaks)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from consistency_engine.analytics.evaluator import (
    compute_series_metrics,
    format_condition,
)
from consistency_engine.catalogs import get_catalog
from consistency_engine.domain.enums import InjuryStatus, League
from consistency_engine.domain.models import StreakQuery, StreakResult, StreakRow
from consistency_engine.storage.repositories import ConsistencyRepository


class StreakFinder:
    """Finds active hot hit streaks or cold miss streaks across a slate or league."""

    def __init__(self, repo: ConsistencyRepository | None = None) -> None:
        self.repo = repo or ConsistencyRepository()

    async def find(
        self, session: AsyncSession, query: StreakQuery
    ) -> StreakResult:
        catalog = get_catalog(query.league)
        teams_map = await self.repo.get_teams_map(session, query.league)
        slate_date, games = await self.repo.get_slate_games(
            session, query.league, query.target_date
        )

        slate_matchups: dict[int, str] = {}
        for g in games:
            ht = teams_map.get(g.home_team_id)
            at = teams_map.get(g.away_team_id)
            if ht and at:
                slate_matchups[g.home_team_id] = at.abbreviation
                slate_matchups[g.away_team_id] = ht.abbreviation

        if query.slate_only and slate_matchups:
            players, injuries, logs_by_player = await self.repo.get_slate_player_logs(
                session, query.league, list(slate_matchups.keys()), season=query.season
            )
        else:
            players, injuries, logs_by_player = await self.repo.get_all_league_player_logs(
                session, query.league, season=query.season
            )

        if query.stat_code:
            stat_defs = [catalog.get(query.stat_code)]
        else:
            stat_defs = catalog.discovery_stats()

        rows: list[StreakRow] = []
        for player in players:
            injury = injuries.get(player.id)
            inj_status = InjuryStatus(injury.status) if injury else None
            if injury and injury.is_reliable and inj_status == InjuryStatus.OUT:
                continue

            p_logs = logs_by_player.get(player.id, [])
            if len(p_logs) < query.min_streak:
                continue

            if query.league == League.NBA:
                mins = [r["minutes"] for r in p_logs[: query.min_streak] if r.get("minutes") is not None]
                if not mins or (sum(mins) / len(mins)) < query.min_minutes:
                    continue

            team = teams_map.get(player.team_id) if player.team_id else None
            opp_abbr = slate_matchups.get(player.team_id or -1)

            for st in stat_defs:
                if st.position_groups:
                    pg = (player.position_group or player.position or "").upper()
                    if pg and pg not in st.position_groups:
                        continue

                thresholds = (
                    [query.threshold]
                    if query.threshold is not None
                    else list(reversed(st.default_ladder))
                )
                vals = [st.extractor(r) for r in p_logs]
                for thr in thresholds:
                    if thr is None:
                        continue
                    m = compute_series_metrics(vals, query.operator, thr)
                    streak_len = m.current_miss_streak if query.cold else m.current_streak
                    if streak_len >= query.min_streak:
                        rows.append(
                            StreakRow(
                                player_id=player.id,
                                player_name=player.full_name,
                                team_abbr=team.abbreviation if team else "FA",
                                opponent_abbr=opp_abbr,
                                position=player.position,
                                injury_status=inj_status,
                                stat_code=st.code,
                                condition_text=format_condition(thr, query.operator, st.short_label),
                                streak=streak_len,
                                season_hits=m.hits,
                                season_games=m.eligible_games,
                                season_hit_rate=m.hit_rate,
                                mean=m.mean,
                                is_cold=query.cold,
                            )
                        )
                        if query.threshold is None:
                            break  # Highest meaningful threshold already found for this stat

        rows.sort(key=lambda r: (r.streak, r.season_hit_rate, r.mean), reverse=True)
        updated_at = await self.repo.get_latest_sync_timestamp(session, query.league)
        return StreakResult(
            league=query.league,
            target_date=slate_date,
            cold=query.cold,
            rows=rows[: query.max_results],
            data_updated_at=updated_at,
        )
