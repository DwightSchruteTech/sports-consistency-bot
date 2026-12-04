"""Settings must load from the unmodified .env.example (first-run experience)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from consistency_engine.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_settings_load_from_unmodified_env_example(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shutil.copy(REPO_ROOT / ".env.example", tmp_path / ".env")
    for key in (
        "DISCORD_GUILD_ID",
        "NBA_SEASON",
        "NFL_SEASON",
        "DISCORD_TOKEN",
        "DATABASE_URL",
        "API_AUTH_TOKEN",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)

    s = Settings()
    assert s.discord_guild_id is None
    assert s.nba_season is None
    assert s.nfl_season is None
    assert s.nba_provider == "espn"
    assert s.nfl_provider == "espn"
    assert s.enable_scheduler is True
    assert s.espn_requests_per_second == 1.2
    assert s.api_auth_token == ""
    assert s.database_url.startswith("sqlite+aiosqlite:///")


def test_blank_and_filled_optional_ints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISCORD_GUILD_ID", "  ")
    monkeypatch.setenv("NBA_SEASON", "2025")
    monkeypatch.setenv("NFL_SEASON", "")
    s = Settings()
    assert s.discord_guild_id is None
    assert s.nba_season == 2025
    assert s.nfl_season is None
