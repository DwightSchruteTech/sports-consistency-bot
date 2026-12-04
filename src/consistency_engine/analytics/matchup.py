"""Matchup context evaluator (/matchup): H2H logs + opponent defensive allowance."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from consistency_engine.analytics.evaluator import PlayerEvaluator, format_condition
from consistency_engine.catalogs import get_catalog
from consistency_engine.domain.models import MatchupQuery, MatchupResult, PlayerQuery
from consistency_engine.storage.repositories import ConsistencyRepository


class MatchupEvaluator:
    """Evaluates player H2H history and opponent allowance to player's position group."""

    def __init__(self, repo: ConsistencyRepository | None = None) -> None:
        self.repo = repo or ConsistencyRepository()
        self.player_eval = PlayerEvaluator(self.repo)

    async def evaluate(
        self, session: AsyncSession, query: MatchupQuery
    ) -> MatchupResult:
        catalog = get_catalog(query.league)
        stat_def = catalog.get(query.stat_code)

        player, team, _ = await self.repo.find_player(
            session, query.league, player_name=query.player_name
        )

        opp_abbr = query.opponent_abbr
        if not opp_abbr and team is not None:
            _, slate_games = await self.repo.get_slate_games(session, query.league)
            teams_map = await self.repo.get_teams_map(session, query.league)
            for g in slate_games:
                if g.home_team_id == team.id and g.away_team_id in teams_map:
                    opp_abbr = teams_map[g.away_team_id].abbreviation
                    break
                if g.away_team_id == team.id and g.home_team_id in teams_map:
                    opp_abbr = teams_map[g.home_team_id].abbreviation
                    break

        if not opp_abbr:
            raise LookupError(
                "No upcoming opponent found on today's slate; please specify an opponent team."
            )

        opp_team = await self.repo.get_team_by_abbr(session, query.league, opp_abbr)
        if opp_team is None:
            raise LookupError(f"Opponent team '{opp_abbr}' not found in {query.league.value}")

        h2h = await self.player_eval.evaluate(
            session,
            PlayerQuery(
                league=query.league,
                player_id=player.id,
                stat_code=stat_def.code,
                threshold=query.threshold,
                operator=query.operator,
                last_n=0,
                opponent_abbr=opp_team.abbreviation,
                season=query.season,
            ),
        )

        opp_rows = await self.repo.get_opponent_stat_rows(
            session,
            query.league,
            opp_team.id,
            player.position_group,
            season=query.season,
        )
        league_rows = await self.repo.get_opponent_stat_rows(
            session,
            query.league,
            None,
            player.position_group,
            season=query.season,
        )

        opp_vals = [stat_def.extractor(r) for r in opp_rows]
        lg_vals = [stat_def.extractor(r) for r in league_rows]
        opp_avg = round(sum(opp_vals) / len(opp_vals), 2) if opp_vals else None
        lg_avg = round(sum(lg_vals) / len(lg_vals), 2) if lg_vals else None
        opp_games = len({r["game_id"] for r in opp_rows})

        warnings: list[str] = []
        if h2h.eligible_games == 0:
            warnings.append(f"No prior H2H games vs {opp_team.abbreviation} indexed yet.")
        if opp_games < 3:
            warnings.append(f"Small defensive sample vs {player.position_group or 'position'} ({opp_games} games).")

        updated_at = await self.repo.get_latest_sync_timestamp(session, query.league)

        return MatchupResult(
            league=query.league,
            player_id=player.id,
            player_name=player.full_name,
            team_abbr=team.abbreviation if team else "FA",
            opponent_abbr=opp_team.abbreviation,
            opponent_name=opp_team.full_name,
            stat_code=stat_def.code,
            stat_label=stat_def.label,
            threshold=query.threshold,
            operator=query.operator,
            condition_text=format_condition(query.threshold, query.operator, stat_def.short_label),
            h2h_evaluation=h2h,
            opponent_avg_allowed_to_pos=opp_avg,
            opponent_games_sample=opp_games,
            league_avg_allowed_to_pos=lg_avg,
            data_updated_at=updated_at,
            warnings=warnings,
        )
