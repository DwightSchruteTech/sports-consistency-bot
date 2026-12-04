"""Unit tests for DNP vs 0-stat eligibility, ladders, scanner, and auto-discovery consistency."""

from __future__ import annotations

import pytest

from consistency_engine.analytics import (
    CompareEvaluator,
    ConsistencyFinder,
    LadderEvaluator,
    MatchupEvaluator,
    PlayerEvaluator,
    SlateScanner,
    SplitsEvaluator,
    StreakFinder,
)
from consistency_engine.domain.dtos import GameDTO, InjuryDTO, PlayerDTO, PlayerGameLogDTO, TeamDTO
from consistency_engine.domain.enums import (
    DiscoveryMode,
    GameStatus,
    InjuryStatus,
    League,
    LocationFilter,
    Operator,
    SeasonType,
    SortBy,
    StreakPriority,
)
from consistency_engine.domain.models import (
    CompareQuery,
    ConsistencyQuery,
    LadderQuery,
    MatchupQuery,
    PlayerQuery,
    ScannerQuery,
    StreakQuery,
)
from consistency_engine.storage import ConsistencyRepository, Database


async def _seed_nba_fixture_db() -> Database:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_tables()
    repo = ConsistencyRepository()

    teams = [
        TeamDTO(league=League.NBA, provider="espn", external_id="7", abbreviation="DEN", full_name="Denver Nuggets", city="Denver", nickname="Nuggets"),
        TeamDTO(league=League.NBA, provider="espn", external_id="2", abbreviation="BOS", full_name="Boston Celtics", city="Boston", nickname="Celtics"),
        TeamDTO(league=League.NBA, provider="espn", external_id="13", abbreviation="LAL", full_name="Los Angeles Lakers", city="Los Angeles", nickname="Lakers"),
    ]
    players = [
        PlayerDTO(league=League.NBA, provider="espn", external_id="p1", team_external_id="7", team_abbreviation="DEN", full_name="Nikola Jokić", first_name="Nikola", last_name="Jokić", position="C"),
        PlayerDTO(league=League.NBA, provider="espn", external_id="p2", team_external_id="2", team_abbreviation="BOS", full_name="Jayson Tatum", first_name="Jayson", last_name="Tatum", position="PF"),
        PlayerDTO(league=League.NBA, provider="espn", external_id="p3", team_external_id="2", team_abbreviation="BOS", full_name="Bench Player", first_name="Bench", last_name="Player", position="G"),
        PlayerDTO(league=League.NBA, provider="espn", external_id="p4", team_external_id="7", team_abbreviation="DEN", full_name="Injured Star", first_name="Injured", last_name="Star", position="PG"),
    ]

    games: list[GameDTO] = []
    logs: list[PlayerGameLogDTO] = []

    # 10 completed games + 1 scheduled game on 2026-12-03 (DEN vs BOS)
    for i in range(1, 11):
        gdate = f"2026-11-{i:02d}"
        gid = f"g{i}"
        is_home = i % 2 == 0
        games.append(
            GameDTO(
                league=League.NBA,
                provider="espn",
                provider_game_id=gid,
                season=2026,
                season_type=SeasonType.REG,
                game_date=gdate,
                home_team_external_id="7" if is_home else "13",
                away_team_external_id="13" if is_home else "7",
                home_score=115,
                away_score=108,
                status=GameStatus.FINAL,
            )
        )
        # Jokic plays 9 games, DNP in game 5 (Coach/Rest), and game 1 has 0 STL (real played 0-stat)
        jokic_played = i != 5
        logs.append(
            PlayerGameLogDTO(
                league=League.NBA,
                provider="espn",
                provider_game_id=gid,
                player_external_id="p1",
                team_external_id="7",
                opponent_external_id="13",
                game_date=gdate,
                season=2026,
                is_home=is_home,
                played=jokic_played,
                dnp_reason="Rest" if not jokic_played else None,
                seconds_played=2100 if jokic_played else 0,
                pts=24 + (i % 4) if jokic_played else 0,  # >=24 every played game!
                reb=11 if jokic_played else 0,
                ast=9 if jokic_played else 0,
                stl=0 if i == 1 else (1 if jokic_played else 0),
                fg3m=2 if jokic_played else 0,
            )
        )

        # BOS games
        bgid = f"bg{i}"
        games.append(
            GameDTO(
                league=League.NBA,
                provider="espn",
                provider_game_id=bgid,
                season=2026,
                season_type=SeasonType.REG,
                game_date=gdate,
                home_team_external_id="2" if is_home else "13",
                away_team_external_id="13" if is_home else "2",
                home_score=112,
                away_score=104,
                status=GameStatus.FINAL,
            )
        )
        # Tatum hits 20+ PTS in 8 of 10 games (misses on i=1, 2)
        tatum_pts = 18 if i <= 2 else 26
        logs.append(
            PlayerGameLogDTO(
                league=League.NBA,
                provider="espn",
                provider_game_id=bgid,
                player_external_id="p2",
                team_external_id="2",
                opponent_external_id="13",
                game_date=gdate,
                season=2026,
                is_home=is_home,
                played=True,
                seconds_played=2160,
                pts=tatum_pts,
                reb=7,
                ast=5,
                fg3m=3,
            )
        )
        # Bench player averages 8 minutes -> should be filtered out by min_minutes=20
        logs.append(
            PlayerGameLogDTO(
                league=League.NBA,
                provider="espn",
                provider_game_id=bgid,
                player_external_id="p3",
                team_external_id="2",
                opponent_external_id="13",
                game_date=gdate,
                season=2026,
                is_home=is_home,
                played=True,
                seconds_played=480,
                pts=12,
                reb=4,
                ast=2,
            )
        )
        # Injured Star has good stats but is OUT
        logs.append(
            PlayerGameLogDTO(
                league=League.NBA,
                provider="espn",
                provider_game_id=gid,
                player_external_id="p4",
                team_external_id="7",
                opponent_external_id="13",
                game_date=gdate,
                season=2026,
                is_home=is_home,
                played=True,
                seconds_played=1900,
                pts=25,
                reb=4,
                ast=7,
            )
        )

    # Today's scheduled slate: 2026-12-03 DEN vs BOS
    games.append(
        GameDTO(
            league=League.NBA,
            provider="espn",
            provider_game_id="today_g1",
            season=2026,
            season_type=SeasonType.REG,
            game_date="2026-12-03",
            home_team_external_id="7",
            away_team_external_id="2",
            status=GameStatus.SCHEDULED,
        )
    )

    injuries = [
        InjuryDTO(
            league=League.NBA,
            provider="espn",
            player_external_id="p4",
            player_name="Injured Star",
            team_abbreviation="DEN",
            status=InjuryStatus.OUT,
            detail="Knee",
        ),
        InjuryDTO(
            league=League.NBA,
            provider="espn",
            player_external_id="p2",
            player_name="Jayson Tatum",
            team_abbreviation="BOS",
            status=InjuryStatus.QUESTIONABLE,
            detail="Ankle",
        ),
    ]

    async with db.session() as session:
        await repo.upsert_teams(session, teams)
        await repo.upsert_players(session, players)
        await repo.upsert_games(session, games)
        await repo.upsert_game_logs(session, logs)
        await repo.replace_injuries(session, League.NBA, "espn", injuries)

    return db


@pytest.mark.asyncio
async def test_dnp_excluded_vs_zero_stat_included() -> None:
    db = await _seed_nba_fixture_db()
    try:
        ev = PlayerEvaluator()
        async with db.session() as session:
            # Jokic had 1 DNP (game 5) out of 10 -> 9 eligible games, not 10!
            res = await ev.evaluate(
                session,
                PlayerQuery(
                    league=League.NBA,
                    player_name="nikola jokic",
                    stat_code="STL",
                    threshold=1,
                    operator=Operator.AT_LEAST,
                    last_n=10,
                ),
            )
            assert res.eligible_games == 9
            assert res.dnp_games_excluded == 1
            # Game 1 was a real played 0-steal game -> 8/9 hits, NOT 8/10
            assert res.hits == 8
            assert res.misses == 1
            assert res.current_streak == 8  # games 2..4 and 6..10 consecutive played hits
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_player_location_and_ladder() -> None:
    db = await _seed_nba_fixture_db()
    try:
        ev = PlayerEvaluator()
        lev = LadderEvaluator()
        async with db.session() as session:
            home_res = await ev.evaluate(
                session,
                PlayerQuery(
                    league=League.NBA,
                    player_name="Jayson Tatum",
                    stat_code="PTS",
                    threshold=20,
                    location=LocationFilter.HOME,
                ),
            )
            assert home_res.eligible_games == 5
            assert home_res.hits == 4  # i=2 missed, i=4,6,8,10 hit

            ladder = await lev.evaluate(
                session,
                LadderQuery(
                    league=League.NBA,
                    player_name="Jayson Tatum",
                    stat_code="PTS",
                    last_n=10,
                ),
            )
            assert len(ladder.steps) == 7
            # 18+ PTS should be 10/10 (100%), 20+ should be 8/10 (80%)
            step_18 = next(s for s in ladder.steps if s.threshold == 18)
            step_20 = next(s for s in ladder.steps if s.threshold == 20)
            assert step_18.hit_rate == 100.0
            assert step_20.hit_rate == 80.0
            assert step_20.current_streak == 8
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_scanner_filters_minutes_and_injuries() -> None:
    db = await _seed_nba_fixture_db()
    try:
        scanner = SlateScanner()
        async with db.session() as session:
            # With hide_questionable=False, Tatum appears; Injured Star (OUT) & Bench Player (<20 min) excluded
            res = await scanner.scan(
                session,
                ScannerQuery(
                    league=League.NBA,
                    stat_code="PTS",
                    threshold=20,
                    min_hit_rate=80.0,
                    target_date="2026-12-03",
                    sort_by=SortBy.STREAK,
                ),
            )
            names = [r.player_name for r in res.rows]
            assert "Nikola Jokić" in names
            assert "Jayson Tatum" in names
            assert "Bench Player" not in names
            assert "Injured Star" not in names

            # With hide_questionable=True, Tatum is hidden
            res_hq = await scanner.scan(
                session,
                ScannerQuery(
                    league=League.NBA,
                    stat_code="PTS",
                    threshold=20,
                    min_hit_rate=80.0,
                    target_date="2026-12-03",
                    hide_questionable=True,
                ),
            )
            names_hq = [r.player_name for r in res_hq.rows]
            assert "Nikola Jokić" in names_hq
            assert "Jayson Tatum" not in names_hq
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_consistency_auto_discovery_fixed_and_streak_modes() -> None:
    db = await _seed_nba_fixture_db()
    try:
        finder = ConsistencyFinder()
        async with db.session() as session:
            # Fixed window (L9 for Jokic, L10 for Tatum) with 100% hit rate
            res_fw = await finder.discover(
                session,
                ConsistencyQuery(
                    league=League.NBA,
                    mode=DiscoveryMode.FIXED_WINDOW,
                    last_n=9,
                    min_hit_rate=100.0,
                    target_date="2026-12-03",
                    max_per_player=2,
                ),
            )
            assert len(res_fw.rows) >= 2
            jokic_rows = [r for r in res_fw.rows if r.player_name == "Nikola Jokić"]
            assert jokic_rows
            # Should discover meaningful ladder thresholds (e.g. 22+ PTS, 40+ PRA, 10+ REB, or 1+ DD), never trivial 0+ PTS
            assert all(r.threshold >= 2 or r.stat_code in ("DD", "TD") for r in jokic_rows)
            # No player exceeds max_per_player=2
            assert len(jokic_rows) <= 2

            # Consecutive Streak mode (min_streak=8): Tatum has 8 straight 25+ PTS (games 3..10)!
            res_st = await finder.discover(
                session,
                ConsistencyQuery(
                    league=League.NBA,
                    mode=DiscoveryMode.CONSECUTIVE_STREAK,
                    min_streak=8,
                    target_date="2026-12-03",
                    streak_priority=StreakPriority.HIGHEST_THRESHOLD,
                    max_per_player=6,
                ),
            )
            tatum_pts = [
                r for r in res_st.rows
                if r.player_name == "Jayson Tatum" and r.stat_code == "PTS"
            ]
            assert tatum_pts
            assert tatum_pts[0].threshold == 25
            assert tatum_pts[0].streak == 8
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_phase2_analytics_streaks_splits_compare_matchup() -> None:
    db = await _seed_nba_fixture_db()
    try:
        async with db.session() as session:
            streaks = await StreakFinder().find(
                session,
                StreakQuery(league=League.NBA, stat_code="PTS", threshold=20, min_streak=8, target_date="2026-12-03"),
            )
            assert len(streaks.rows) == 2

            splits = await SplitsEvaluator().evaluate(
                session, League.NBA, "Jayson Tatum", "PTS", 20
            )
            assert any(s.label == "Home" and s.hits == 4 for s in splits.splits)

            comp = await CompareEvaluator().compare(
                session,
                CompareQuery(
                    league=League.NBA,
                    player_names=["Nikola Jokić", "Jayson Tatum"],
                    stat_code="PTS",
                    threshold=20,
                    last_n=10,
                ),
            )
            assert len(comp.players) == 2

            matchup = await MatchupEvaluator().evaluate(
                session,
                MatchupQuery(
                    league=League.NBA,
                    player_name="Nikola Jokić",
                    opponent_abbr="LAL",
                    stat_code="PTS",
                    threshold=20,
                ),
            )
            assert matchup.h2h_evaluation is not None
            assert matchup.h2h_evaluation.eligible_games == 9
    finally:
        await db.close()
