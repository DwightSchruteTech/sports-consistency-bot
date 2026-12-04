"""Integration smoke tests for the CourtSense FastAPI bridge & Discord bot cog registration."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from consistency_engine.config import Settings
from consistency_engine.domain.dtos import GameDTO, PlayerDTO, PlayerGameLogDTO, TeamDTO
from consistency_engine.domain.enums import GameStatus, League, SeasonType
from consistency_engine.storage import ConsistencyRepository, Database
from discord_bot.main import ConsistencyBot


@pytest.mark.asyncio
async def test_discord_bot_registers_all_slash_commands() -> None:
    bot = ConsistencyBot(Settings(database_url="sqlite+aiosqlite:///:memory:"))
    await bot.setup_hook()
    try:
        names = {cmd.name for cmd in bot.tree.get_commands()}
        expected = {
            "player",
            "ladder",
            "splits",
            "compare",
            "scanner",
            "consistency",
            "streaks",
            "matchup",
            "watchlist",
            "saved",
            "daily",
            "status",
            "sync",
            "help",
        }
        assert expected.issubset(names), f"Missing commands: {expected - names}"
    finally:
        await bot.close()


def test_fastapi_bridge_routes_smoke(tmp_path) -> None:
    import asyncio

    db_path = tmp_path / "api_test.db"
    db_url = f"sqlite+aiosqlite:///{db_path}"

    async def _seed() -> None:
        db = Database(db_url)
        await db.create_tables()
        repo = ConsistencyRepository()
        async with db.session() as s:
            await repo.upsert_teams(s, [TeamDTO(league=League.NBA, provider="espn", external_id="7", abbreviation="DEN", full_name="Denver Nuggets", city="Denver", nickname="Nuggets")])
            await repo.upsert_players(s, [PlayerDTO(league=League.NBA, provider="espn", external_id="p1", team_external_id="7", full_name="Nikola Jokic", first_name="Nikola", last_name="Jokic", position="C")])
            await repo.upsert_games(s, [GameDTO(league=League.NBA, provider="espn", provider_game_id="g1", season=2026, season_type=SeasonType.REG, game_date="2026-11-20", home_team_external_id="7", away_team_external_id="7", status=GameStatus.FINAL)])
            await repo.upsert_game_logs(s, [PlayerGameLogDTO(league=League.NBA, provider="espn", provider_game_id="g1", player_external_id="p1", team_external_id="7", opponent_external_id="7", game_date="2026-11-20", season=2026, is_home=True, played=True, seconds_played=2000, pts=30, reb=12, ast=10)])
        await db.close()

    asyncio.run(_seed())
    app = create_app(Settings(database_url=db_url))
    with TestClient(app) as client:
        r_health = client.get("/v1/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_player = client.post(
            "/v1/player",
            json={"league": "NBA", "player_name": "Nikola Jokic", "stat_code": "PTS", "threshold": 25, "last_n": 10},
        )
        assert r_player.status_code == 200
        assert r_player.json()["hits"] == 1

        r_png = client.post(
            "/v1/player/render",
            json={"league": "NBA", "player_name": "Nikola Jokic", "stat_code": "PTS", "threshold": 25, "last_n": 10},
        )
        assert r_png.status_code == 200
        assert r_png.headers["content-type"] == "image/png"
