"""Application settings loaded from environment variables or .env."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_assets_dir() -> Path:
    # Works whether running from repo root or installed editable
    repo_candidate = Path(__file__).resolve().parents[2] / "assets"
    if repo_candidate.exists():
        return repo_candidate
    return Path.cwd() / "assets"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    # Discord
    discord_token: str = ""
    discord_guild_id: int | None = None

    # Database (SQLite WAL by default; Postgres supported via asyncpg URL)
    database_url: str = "sqlite+aiosqlite:///./data/consistency.db"

    # Providers (100% free defaults)
    nba_provider: str = "espn"
    nfl_provider: str = "espn"

    # ESPN HTTP client settings (polite rate limit + SQLite HTTP cache)
    espn_requests_per_second: float = Field(default=1.2, gt=0.1, le=10.0)
    espn_http_cache_ttl_seconds: int = Field(default=900, ge=0)
    espn_timeout_seconds: float = Field(default=20.0, gt=1.0)

    # Optional explicit seasons (None = auto-detect active season)
    nba_season: int | None = None
    nfl_season: int | None = None

    # Scheduler & ops
    enable_scheduler: bool = True
    log_level: str = "INFO"

    # Assets
    assets_dir: Path = Field(default_factory=_default_assets_dir)

    # Optional CourtSense API
    api_host: str = "127.0.0.1"
    api_port: int = 8080
    api_auth_token: str = ""

    @field_validator("discord_guild_id", "nba_season", "nfl_season", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        """Treat blank/whitespace .env values (e.g. `NBA_SEASON=`) as unset."""
        if isinstance(value, str) and not value.strip():
            return None
        return value


def get_settings() -> Settings:
    return Settings()
