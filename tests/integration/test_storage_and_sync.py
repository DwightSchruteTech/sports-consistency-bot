"""Integration tests for storage normalization, crosswalk, idempotent sync, and user features."""

from __future__ import annotations

from datetime import date

import pytest

from consistency_engine.config import Settings
from consistency_engine.domain.dtos import GameDTO, InjuryDTO, PlayerDTO, PlayerGameLogDTO, TeamDTO
from consistency_engine.domain.enums import GameStatus, InjuryStatus, League
from consistency_engine.ingestion import SyncService
from consistency_engine.storage import ConsistencyRepository, Database, normalize_name


class _StubProvider:
    provider_name = "espn"
    league = League.NBA

    async def detect_current_season(self) -> int:
        return 2026

    async def fetch_teams(self):
        return [
            TeamDTO(league=League.NBA, provider="espn", external_id="7", abbreviation="DEN", full_name="Denver Nuggets", city="Denver", nickname="Nuggets"),
            TeamDTO(league=League.NBA, provider="espn", external_id="2", abbreviation="BOS", full_name="Boston Celtics", city="Boston", nickname="Celtics"),
        ]

    async def fetch_active_players(self, season: int):
        return [
            PlayerDTO(league=League.NBA, provider="espn", external_id="3112335", team_external_id="7", team_abbreviation="DEN", full_name="Nikola Jokić", first_name="Nikola", last_name="Jokić", position="C"),
        ]

    async def fetch_schedule(self, start_date: date, end_date: date, season: int | None = None):
        return [
            GameDTO(league=League.NBA, provider="espn", provider_game_id="g100", season=2026, game_date="2026-12-01", home_team_external_id="7", away_team_external_id="2", home_score=120, away_score=110, status=GameStatus.FINAL)
        ]

    async def fetch_game_logs(self, start_date: date, end_date: date, season: int):
        # Includes an un-rostered boxscore player ("stub_99") to test stub auto-creation
        return [
            PlayerGameLogDTO(league=League.NBA, provider="espn", provider_game_id="g100", player_external_id="3112335", player_full_name="Nikola Jokić", team_external_id="7", opponent_external_id="2", game_date="2026-12-01", season=2026, is_home=True, played=True, seconds_played=2100, pts=30, reb=12, ast=10),
            PlayerGameLogDTO(league=League.NBA, provider="espn", provider_game_id="g100", player_external_id="stub_99", player_full_name="Two Way Guard", player_position="PG", team_external_id="2", opponent_external_id="7", game_date="2026-12-01", season=2026, is_home=False, played=True, seconds_played=600, pts=4, reb=1, ast=2),
        ]

    async def fetch_injuries(self):
        return [
            InjuryDTO(league=League.NBA, provider="espn", player_external_id="3112335", player_name="Nikola Jokic", status=InjuryStatus.PROBABLE, detail="Rest")
        ]


class _StubRegistry:
    def get_provider(self, league: League):
        return _StubProvider()

    async def close(self):
        pass


def test_normalize_name_strips_accents_and_punctuation() -> None:
    assert normalize_name("Nikola Jokić") == "nikola jokic"
    assert normalize_name("P.J. Washington Jr.") == "pj washington jr"
    assert normalize_name("  Luka   Dončić  ") == "luka doncic"


@pytest.mark.asyncio
async def test_idempotent_sync_and_fuzzy_lookup() -> None:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_tables()
    repo = ConsistencyRepository()
    settings = Settings(database_url="sqlite+aiosqlite:///:memory:")
    svc = SyncService(db, _StubRegistry(), settings=settings)  # type: ignore[arg-type]

    try:
        # Run sync twice to verify idempotency (zero duplicate rows)
        await svc.sync_reference(League.NBA, season=2026)
        r1 = await svc.sync_date_range(League.NBA, date(2026, 12, 1), date(2026, 12, 1), season=2026)
        r2 = await svc.sync_date_range(League.NBA, date(2026, 12, 1), date(2026, 12, 1), season=2026)
        assert r1 == {"games": 1, "logs": 2}
        assert r2 == {"games": 1, "logs": 2}

        async with db.session() as session:
            st = await repo.get_sync_status(session, League.NBA, "espn")
            assert st.teams_count == 2
            assert st.players_count == 2  # Jokic + auto-created stub_99
            assert st.games_count == 1
            assert st.stat_rows_count == 2
            assert st.injuries_count == 1

            # Fuzzy lookup handles typo "jokc"
            p_row, team_row, inj_row = await repo.find_player(session, League.NBA, player_name="jokc")
            assert p_row.full_name == "Nikola Jokić"
            assert team_row is not None and team_row.abbreviation == "DEN"
            assert inj_row is not None and inj_row.status == "PROBABLE"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_nba_and_nfl_overlapping_external_ids_coexist() -> None:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_tables()
    repo = ConsistencyRepository()
    try:
        async with db.session() as session:
            nba_map = await repo.upsert_teams(
                session,
                [TeamDTO(league=League.NBA, provider="espn", external_id="7", abbreviation="DEN", full_name="Denver Nuggets", city="Denver", nickname="Nuggets")],
            )
            nfl_map = await repo.upsert_teams(
                session,
                [TeamDTO(league=League.NFL, provider="espn", external_id="7", abbreviation="DEN", full_name="Denver Broncos", city="Denver", nickname="Broncos")],
            )
            assert nba_map["7"] != nfl_map["7"]

            nba_pmap = await repo.upsert_players(
                session,
                [PlayerDTO(league=League.NBA, provider="espn", external_id="100", team_external_id="7", full_name="NBA Player", first_name="NBA", last_name="Player", position="PG")],
            )
            nfl_pmap = await repo.upsert_players(
                session,
                [PlayerDTO(league=League.NFL, provider="espn", external_id="100", team_external_id="7", full_name="NFL Player", first_name="NFL", last_name="Player", position="QB")],
            )
            assert nba_pmap["100"] != nfl_pmap["100"]

            nba_ext = await repo.get_team_external_map(session, League.NBA, "espn")
            nfl_ext = await repo.get_team_external_map(session, League.NFL, "espn")
            assert nba_ext["7"] == nba_map["7"]
            assert nfl_ext["7"] == nfl_map["7"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_saved_searches_watchlist_and_daily_schedules() -> None:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_tables()
    repo = ConsistencyRepository()
    try:
        async with db.session() as session:
            await repo.upsert_teams(
                session,
                [TeamDTO(league=League.NBA, provider="espn", external_id="7", abbreviation="DEN", full_name="Denver Nuggets", city="Denver", nickname="Nuggets")],
            )
            pmap = await repo.upsert_players(
                session,
                [PlayerDTO(league=League.NBA, provider="espn", external_id="p1", team_external_id="7", full_name="Nikola Jokic", first_name="Nikola", last_name="Jokic", position="C")],
            )
            pid = pmap["p1"]

            await repo.save_search(session, 12345, 999, "Jokic PRA", "player", '{"threshold": 40}')
            searches = await repo.list_saved_searches(session, 12345)
            assert len(searches) == 1 and searches[0].name == "Jokic PRA"
            assert await repo.delete_saved_search(session, 12345, "Jokic PRA") is True

            item = await repo.add_watchlist_item(session, 12345, pid, "PTS", "at_least", 25.0)
            wl = await repo.get_watchlist_items(session, 12345)
            assert len(wl) == 1 and wl[0][1].full_name == "Nikola Jokic"
            assert await repo.remove_watchlist_item(session, 12345, item.id) is True

            await repo.upsert_daily_schedule(session, 999, 888, League.NBA, "12:00", "{}")
            scheds = await repo.list_daily_schedules(session)
            assert len(scheds) == 1
            disabled = await repo.disable_daily_schedule(session, 999, League.NBA)
            assert disabled == 1
            assert await repo.list_daily_schedules(session, enabled_only=True) == []
    finally:
        await db.close()
