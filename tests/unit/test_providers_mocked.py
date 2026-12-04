"""Mocked provider tests for ESPN (NBA + NFL) and nflreadpy."""

from __future__ import annotations

from datetime import date

import httpx
import pytest
import respx

from consistency_engine.domain.enums import GameStatus, InjuryStatus, League
from consistency_engine.providers.base import CachedHttpClient, TokenBucketRateLimiter
from consistency_engine.providers.espn_unofficial import EspnUnofficialProvider
from consistency_engine.providers.nflreadpy_provider import NflreadpyProvider
from consistency_engine.storage.db import Database


class _FakeDF:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def to_dicts(self) -> list[dict]:
        return self._rows


class _FakeNflreadpy:
    def load_teams(self):
        return _FakeDF([
            {"team_abbr": "KC", "team_name": "Kansas City Chiefs", "team_conf": "AFC", "team_division": "AFC West"},
            {"team_abbr": "BUF", "team_name": "Buffalo Bills", "team_conf": "AFC", "team_division": "AFC East"},
        ])

    def load_rosters(self, seasons):
        return _FakeDF([
            {"gsis_id": "00-0033873", "full_name": "Patrick Mahomes", "first_name": "Patrick", "last_name": "Mahomes", "team": "KC", "position": "QB", "status": "ACT"},
            {"gsis_id": "00-0039999", "full_name": "Zero Catch WR", "first_name": "Zero", "last_name": "WR", "team": "KC", "position": "WR", "status": "ACT"},
        ])

    def load_schedules(self, seasons):
        return _FakeDF([
            {"game_id": "2026_01_BUF_KC", "gameday": "2026-09-10", "week": 1, "game_type": "REG", "home_team": "KC", "away_team": "BUF", "home_score": 27, "away_score": 24},
        ])

    def load_player_stats(self, seasons):
        return _FakeDF([
            {"player_id": "00-0033873", "player_display_name": "Patrick Mahomes", "recent_team": "KC", "week": 1, "completions": 24, "attempts": 34, "passing_yards": 295, "passing_tds": 3, "passing_interceptions": 0, "rushing_yards": 22, "def_sacks": 0.0},
            {"player_id": "00-0039999", "player_display_name": "Zero Catch WR", "recent_team": "KC", "week": 1, "receptions": 0, "targets": 2, "receiving_yards": 0, "receiving_tds": 0},
        ])

    def load_snap_counts(self, seasons):
        return _FakeDF([
            {"week": 1, "team": "KC", "player": "Patrick Mahomes", "offense_snaps": 64, "offense_pct": 1.0},
            {"week": 1, "team": "KC", "player": "Zero Catch WR", "offense_snaps": 42, "offense_pct": 0.65},
        ])

    def load_injuries(self, seasons):
        return _FakeDF([
            {"gsis_id": "00-0039999", "full_name": "Zero Catch WR", "team": "KC", "report_status": "Questionable", "report_primary_injury": "Hamstring"},
        ])


@pytest.mark.asyncio
async def test_espn_nba_provider_and_http_cache() -> None:
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_tables()
    try:
        with respx.mock(assert_all_mocked=True) as mock_router:
            mock_router.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "sports": [{"leagues": [{"teams": [
                            {"team": {"id": "7", "abbreviation": "DEN", "displayName": "Denver Nuggets", "location": "Denver", "name": "Nuggets", "color": "0e2240"}},
                            {"team": {"id": "2", "abbreviation": "BOS", "displayName": "Boston Celtics", "location": "Boston", "name": "Celtics", "color": "007a33"}},
                        ]}]}]
                    },
                )
            )
            mock_router.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "season": {"year": 2026, "type": 2},
                        "events": [
                            {
                                "id": "401700001",
                                "date": "2026-01-16T01:00Z",  # 8:00 PM ET on 2026-01-15!
                                "season": {"year": 2026, "type": 2},
                                "status": {"type": {"state": "post", "completed": True, "name": "STATUS_FINAL"}},
                                "competitions": [
                                    {
                                        "competitors": [
                                            {"homeAway": "home", "score": "118", "team": {"id": "7", "abbreviation": "DEN"}},
                                            {"homeAway": "away", "score": "110", "team": {"id": "2", "abbreviation": "BOS"}},
                                        ]
                                    }
                                ],
                            }
                        ],
                    },
                )
            )
            mock_router.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "boxscore": {
                            "players": [
                                {
                                    "team": {"id": "7"},
                                    "statistics": [
                                        {
                                            "names": ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO", "STL", "BLK", "OREB", "DREB", "PF", "+/-"],
                                            "athletes": [
                                                {
                                                    "athlete": {"id": "3112335", "displayName": "Nikola Jokic"},
                                                    "didNotPlay": False,
                                                    "stats": ["35:30", "32", "12-18", "2-4", "6-6", "14", "11", "3", "2", "1", "3", "11", "2", "+12"],
                                                },
                                                {
                                                    "athlete": {"id": "999", "displayName": "DNP Guy"},
                                                    "didNotPlay": True,
                                                    "reason": "COACH'S DECISION",
                                                    "stats": [],
                                                },
                                            ],
                                        }
                                    ],
                                }
                            ]
                        }
                    },
                )
            )
            mock_router.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "injuries": [
                            {
                                "id": "7",
                                "displayName": "Denver Nuggets",
                                "injuries": [
                                    {
                                        "status": "Questionable",
                                        "shortComment": "Right wrist soreness",
                                        "athlete": {
                                            "displayName": "Nikola Jokic",
                                            "links": [{"href": "https://www.espn.com/nba/player/_/id/3112335/nikola-jokic"}],
                                        },
                                    }
                                ],
                            }
                        ]
                    },
                )
            )

            client = CachedHttpClient(db=db, rate_limiter=TokenBucketRateLimiter(100.0, 10.0), cache_ttl_seconds=900)
            provider = EspnUnofficialProvider(League.NBA, client)

            teams = await provider.fetch_teams()
            assert len(teams) == 2

            # Calling fetch_teams a second time hits SQLite http_cache (still 1 HTTP call!)
            teams_cached = await provider.fetch_teams()
            assert len(teams_cached) == 2
            assert mock_router.calls.call_count == 1

            logs = await provider.fetch_game_logs(date(2026, 1, 15), date(2026, 1, 15), 2025)
            assert len(logs) == 2
            jokic = next(log for log in logs if log.player_external_id == "3112335")
            assert jokic.game_date == "2026-01-15"  # ET date converted from 01:00Z
            assert jokic.played is True
            assert jokic.seconds_played == 35 * 60 + 30
            assert jokic.pts == 32 and jokic.reb == 14 and jokic.ast == 11

            dnp = next(log for log in logs if log.player_external_id == "999")
            assert dnp.played is False
            assert dnp.seconds_played == 0

            inj = await provider.fetch_injuries()
            assert len(inj) == 1
            assert inj[0].player_external_id == "3112335"
            assert inj[0].status == InjuryStatus.QUESTIONABLE
            await client.close()
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_espn_nfl_multi_group_boxscore_merging() -> None:
    with respx.mock(assert_all_mocked=True) as mock_router:
        mock_router.get("https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard").mock(
            return_value=httpx.Response(
                200,
                json={
                    "events": [
                        {
                            "id": "401671881",
                            "date": "2026-09-10T20:20Z",
                            "season": {"year": 2026, "type": 2},
                            "week": {"number": 1},
                            "status": {"type": {"state": "post", "completed": True, "name": "STATUS_FINAL"}},
                            "competitions": [
                                {
                                    "competitors": [
                                        {"homeAway": "home", "score": "27", "team": {"id": "12", "abbreviation": "KC"}},
                                        {"homeAway": "away", "score": "24", "team": {"id": "2", "abbreviation": "BUF"}},
                                    ]
                                }
                            ],
                        }
                    ]
                },
            )
        )
        mock_router.get("https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary").mock(
            return_value=httpx.Response(
                200,
                json={
                    "boxscore": {
                        "players": [
                            {
                                "team": {"id": "12"},
                                "statistics": [
                                    {
                                        "name": "passing",
                                        "keys": ["completions/passingAttempts", "passingYards", "passingTouchdowns", "interceptions"],
                                        "athletes": [{"athlete": {"id": "3139477", "displayName": "Patrick Mahomes"}, "stats": ["25/35", "310", "3", "1"]}],
                                    },
                                    {
                                        "name": "rushing",
                                        "keys": ["rushingAttempts", "rushingYards", "rushingTouchdowns"],
                                        "athletes": [{"athlete": {"id": "3139477", "displayName": "Patrick Mahomes"}, "stats": ["5", "38", "1"]}],
                                    },
                                    {
                                        "name": "defensive",
                                        "keys": ["totalTackles", "soloTackles", "sacks", "passesDefended", "defensiveTouchdowns"],
                                        "athletes": [{"athlete": {"id": "4000", "displayName": "Chris Jones"}, "stats": ["4", "3", "1.5", "1", "0"]}],
                                    },
                                ],
                            }
                        ]
                    }
                },
            )
        )
        client = CachedHttpClient(rate_limiter=TokenBucketRateLimiter(100.0, 10.0), cache_ttl_seconds=0)
        provider = EspnUnofficialProvider(League.NFL, client)
        logs = await provider.fetch_game_logs(date(2026, 9, 10), date(2026, 9, 10), 2026)
        await client.close()

        assert len(logs) == 2
        mahomes = next(log for log in logs if log.player_external_id == "3139477")
        assert mahomes.pass_comp == 25 and mahomes.pass_yds == 310 and mahomes.pass_td == 3
        assert mahomes.rush_att == 5 and mahomes.rush_yds == 38 and mahomes.rush_td == 1
        cj = next(log for log in logs if log.player_external_id == "4000")
        assert cj.tackles_total == 4 and cj.sacks == 1.5


@pytest.mark.asyncio
async def test_nflreadpy_provider_mocked_with_snaps() -> None:
    provider = NflreadpyProvider(nflreadpy_module=_FakeNflreadpy())
    teams = await provider.fetch_teams()
    assert len(teams) == 2
    players = await provider.fetch_active_players(2026)
    assert len(players) == 2
    games = await provider.fetch_schedule(date(2026, 9, 1), date(2026, 9, 30), season=2026)
    assert len(games) == 1 and games[0].status == GameStatus.FINAL
    logs = await provider.fetch_game_logs(date(2026, 9, 1), date(2026, 9, 30), 2026)
    assert len(logs) == 2
    wr = next(log for log in logs if log.player_external_id == "00-0039999")
    assert wr.played is True  # 42 offense snaps even with 0 catches!
    assert wr.receptions == 0
    assert wr.snap_pct == 0.65
    inj = await provider.fetch_injuries()
    assert len(inj) == 1 and inj[0].status == InjuryStatus.QUESTIONABLE
