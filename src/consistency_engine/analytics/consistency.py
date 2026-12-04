"""Auto-discovery Consistency Engine (/consistency) — Fixed Window & Consecutive Streak modes."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from consistency_engine.analytics.evaluator import (
    compute_series_metrics,
    format_condition,
)
from consistency_engine.catalogs import StatDefinition, get_catalog
from consistency_engine.domain.enums import (
    DiscoveryMode,
    InjuryStatus,
    League,
    Operator,
    StreakPriority,
)
from consistency_engine.domain.models import (
    ConsistencyHitRow,
    ConsistencyQuery,
    ConsistencyResult,
)
from consistency_engine.storage.repositories import ConsistencyRepository


class ConsistencyFinder:
    """Discovers the highest meaningful threshold per player/stat on a slate."""

    def __init__(self, repo: ConsistencyRepository | None = None) -> None:
        self.repo = repo or ConsistencyRepository()

    async def discover(
        self, session: AsyncSession, query: ConsistencyQuery
    ) -> ConsistencyResult:
        catalog = get_catalog(query.league)
        stats_to_scan = catalog.discovery_stats(query.stat_category)

        slate_date, games = await self.repo.get_slate_games(
            session, query.league, query.target_date
        )
        teams_map = await self.repo.get_teams_map(session, query.league)

        slate_matchups: dict[int, tuple[str, bool]] = {}
        for g in games:
            home_team = teams_map.get(g.home_team_id)
            away_team = teams_map.get(g.away_team_id)
            if home_team and away_team:
                slate_matchups[g.home_team_id] = (away_team.abbreviation, True)
                slate_matchups[g.away_team_id] = (home_team.abbreviation, False)

        team_ids = list(slate_matchups.keys())
        players, injuries, logs_by_player = await self.repo.get_slate_player_logs(
            session, query.league, team_ids, season=query.season
        )

        default_last_n = query.last_n or catalog.default_last_n
        default_min_streak = query.min_streak or catalog.default_streak
        min_sample_floor = (
            min(default_last_n, 5)
            if query.mode == DiscoveryMode.FIXED_WINDOW
            else default_min_streak
        )

        # Build season distribution per stat for rarity scoring
        stat_player_means: dict[str, list[float]] = defaultdict(list)
        eligible_players: list[tuple[Any, list[dict[str, Any]], float | None, float | None]] = []

        for player in players:
            injury = injuries.get(player.id)
            inj_status = InjuryStatus(injury.status) if injury else None
            if injury and injury.is_reliable:
                if inj_status == InjuryStatus.OUT:
                    continue
                if query.hide_questionable and inj_status in {
                    InjuryStatus.QUESTIONABLE,
                    InjuryStatus.DOUBTFUL,
                }:
                    continue

            p_logs = logs_by_player.get(player.id, [])
            if len(p_logs) < min_sample_floor:
                continue

            avg_min: float | None = None
            avg_snap: float | None = None
            window_for_role = (
                p_logs[:default_last_n]
                if query.mode == DiscoveryMode.FIXED_WINDOW
                else p_logs[:default_min_streak]
            )
            if query.league == League.NBA:
                mins = [r["minutes"] for r in window_for_role if r.get("minutes") is not None]
                avg_min = round(sum(mins) / len(mins), 1) if mins else 0.0
                if avg_min < query.min_minutes:
                    continue
            else:
                snaps = [r["snap_pct"] for r in window_for_role if r.get("snap_pct") is not None]
                if snaps:
                    avg_snap = round(sum(snaps) / len(snaps), 3)
                    if avg_snap < query.min_snap_pct:
                        continue

            eligible_players.append((player, p_logs, avg_min, avg_snap))
            for st in stats_to_scan:
                vals = [st.extractor(r) for r in p_logs]
                if vals:
                    stat_player_means[st.code].append(sum(vals) / len(vals))

        # Discover best threshold per (player, stat)
        candidates: list[ConsistencyHitRow] = []
        stat_map: dict[str, StatDefinition] = {s.code: s for s in stats_to_scan}

        for player, p_logs, avg_min, avg_snap in eligible_players:
            team = teams_map.get(player.team_id) if player.team_id else None
            opp_abbr, is_home = slate_matchups.get(player.team_id or -1, ("TBD", True))
            injury = injuries.get(player.id)
            inj_status = InjuryStatus(injury.status) if injury else None

            for st in stats_to_scan:
                # Respect position scope (especially for NFL QB vs WR/RB vs DEF)
                if st.position_groups:
                    pg = (player.position_group or player.position or "").upper()
                    if pg and pg not in st.position_groups:
                        continue

                if query.mode == DiscoveryMode.FIXED_WINDOW:
                    row = self._eval_fixed_window(
                        player=player,
                        team_abbr=team.abbreviation if team else "FA",
                        opp_abbr=opp_abbr,
                        is_home=is_home,
                        inj_status=inj_status,
                        stat_def=st,
                        p_logs=p_logs,
                        last_n=default_last_n,
                        min_hit_rate=query.min_hit_rate,
                        avg_min=avg_min,
                        avg_snap=avg_snap,
                        dist_means=stat_player_means[st.code],
                    )
                else:
                    row = self._eval_consecutive_streak(
                        player=player,
                        team_abbr=team.abbreviation if team else "FA",
                        opp_abbr=opp_abbr,
                        is_home=is_home,
                        inj_status=inj_status,
                        stat_def=st,
                        p_logs=p_logs,
                        min_streak=default_min_streak,
                        priority=query.streak_priority,
                        avg_min=avg_min,
                        avg_snap=avg_snap,
                        dist_means=stat_player_means[st.code],
                    )
                if row is not None:
                    candidates.append(row)

        # Rank candidates by hit_rate, sample/streak length, and rarity score
        candidates.sort(
            key=lambda r: (
                r.hit_rate,
                r.streak if query.mode == DiscoveryMode.CONSECUTIVE_STREAK else r.games,
                r.rarity_score,
                r.mean,
            ),
            reverse=True,
        )

        # Dominance suppression & per-player cap
        selected: list[ConsistencyHitRow] = []
        player_counts: dict[int, int] = defaultdict(int)
        player_selected_rows: dict[int, list[ConsistencyHitRow]] = defaultdict(list)

        for cand in candidates:
            if player_counts[cand.player_id] >= query.max_per_player:
                continue
            st_def = stat_map[cand.stat_code]
            if st_def.dominates:
                # Check if an already-selected component stat already dominates this combo
                existing_for_player = player_selected_rows[cand.player_id]
                suppressed = False
                for prev in existing_for_player:
                    if prev.stat_code in st_def.dominates:
                        # Suppress combo unless threshold exceeds component by a meaningful margin (+5 or +1 for TDs)
                        margin_req = 1.0 if st_def.code in {"TOTAL_TD", "PASS_RUSH_TD", "DD", "SB"} else 5.0
                        if cand.threshold < prev.threshold + margin_req:
                            suppressed = True
                            break
                if suppressed:
                    continue

            selected.append(cand)
            player_counts[cand.player_id] += 1
            player_selected_rows[cand.player_id].append(cand)
            if len(selected) >= query.max_rows:
                break

        window_desc = (
            f"LAST {default_last_n} GAMES ({query.min_hit_rate:g}%+)"
            if query.mode == DiscoveryMode.FIXED_WINDOW
            else f"CONSECUTIVE STREAK ({default_min_streak}+ GAMES)"
        )
        warnings: list[str] = []
        if not games:
            warnings.append(f"No {query.league.value} games found for slate date {slate_date}.")
        elif not selected:
            warnings.append("No players met the configured consistency thresholds on this slate.")

        updated_at = await self.repo.get_latest_sync_timestamp(session, query.league)

        return ConsistencyResult(
            league=query.league,
            mode=query.mode,
            target_date=slate_date,
            window_description=window_desc,
            slate_games_count=len(games),
            rows=selected,
            data_updated_at=updated_at,
            warnings=warnings,
        )

    @staticmethod
    def _rarity_percentile(threshold: float, dist_means: list[float]) -> float:
        if not dist_means:
            return 0.5
        below_or_eq = sum(1 for m in dist_means if m <= threshold)
        return round(below_or_eq / len(dist_means), 4)

    def _eval_fixed_window(
        self,
        *,
        player: Any,
        team_abbr: str,
        opp_abbr: str,
        is_home: bool,
        inj_status: InjuryStatus | None,
        stat_def: StatDefinition,
        p_logs: list[dict[str, Any]],
        last_n: int,
        min_hit_rate: float,
        avg_min: float | None,
        avg_snap: float | None,
        dist_means: list[float],
    ) -> ConsistencyHitRow | None:
        window = p_logs[:last_n]
        if len(window) < min(last_n, 5):
            return None
        values = [stat_def.extractor(r) for r in window]

        # Test highest threshold down to lowest
        for thr in reversed(stat_def.default_ladder):
            m = compute_series_metrics(values, Operator.AT_LEAST, thr)
            if m.hit_rate >= min_hit_rate:
                # Compute active streak across full season logs at this threshold
                all_vals = [stat_def.extractor(r) for r in p_logs]
                full_m = compute_series_metrics(all_vals, Operator.AT_LEAST, thr)
                return ConsistencyHitRow(
                    player_id=player.id,
                    player_name=player.full_name,
                    team_abbr=team_abbr,
                    opponent_abbr=opp_abbr,
                    is_home=is_home,
                    position=player.position,
                    injury_status=inj_status,
                    stat_code=stat_def.code,
                    stat_label=stat_def.label,
                    threshold=thr,
                    condition_text=format_condition(thr, Operator.AT_LEAST, stat_def.short_label),
                    hits=m.hits,
                    games=m.eligible_games,
                    exact_line_hits=m.exact_line_hits,
                    hit_rate=m.hit_rate,
                    streak=full_m.current_streak,
                    mean=m.mean,
                    min_val=m.min_val,
                    avg_minutes=avg_min,
                    avg_snap_pct=avg_snap,
                    rarity_score=self._rarity_percentile(thr, dist_means),
                )
        return None

    def _eval_consecutive_streak(
        self,
        *,
        player: Any,
        team_abbr: str,
        opp_abbr: str,
        is_home: bool,
        inj_status: InjuryStatus | None,
        stat_def: StatDefinition,
        p_logs: list[dict[str, Any]],
        min_streak: int,
        priority: StreakPriority,
        avg_min: float | None,
        avg_snap: float | None,
        dist_means: list[float],
    ) -> ConsistencyHitRow | None:
        all_vals = [stat_def.extractor(r) for r in p_logs]
        if len(all_vals) < min_streak:
            return None

        matches: list[tuple[float, int, float, float, int]] = []
        for thr in reversed(stat_def.default_ladder):
            m = compute_series_metrics(all_vals, Operator.AT_LEAST, thr)
            if m.current_streak >= min_streak:
                streak_vals = all_vals[: m.current_streak]
                s_mean = round(sum(streak_vals) / len(streak_vals), 2)
                s_min = round(min(streak_vals), 2)
                s_exact = sum(1 for v in streak_vals if abs(v - thr) < 1e-9)
                matches.append((thr, m.current_streak, s_mean, s_min, s_exact))

        if not matches:
            return None

        if priority == StreakPriority.HIGHEST_THRESHOLD:
            best_thr, best_k, s_mean, s_min, s_exact = max(matches, key=lambda x: (x[0], x[1]))
        else:
            best_thr, best_k, s_mean, s_min, s_exact = max(matches, key=lambda x: (x[1], x[0]))

        return ConsistencyHitRow(
            player_id=player.id,
            player_name=player.full_name,
            team_abbr=team_abbr,
            opponent_abbr=opp_abbr,
            is_home=is_home,
            position=player.position,
            injury_status=inj_status,
            stat_code=stat_def.code,
            stat_label=stat_def.label,
            threshold=best_thr,
            condition_text=format_condition(best_thr, Operator.AT_LEAST, stat_def.short_label),
            hits=best_k,
            games=best_k,
            exact_line_hits=s_exact,
            hit_rate=100.0,
            streak=best_k,
            mean=s_mean,
            min_val=s_min,
            avg_minutes=avg_min,
            avg_snap_pct=avg_snap,
            rarity_score=self._rarity_percentile(best_thr, dist_means),
        )
