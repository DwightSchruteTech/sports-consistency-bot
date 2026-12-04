"""Provider registry factory selecting free providers per league."""

from __future__ import annotations

from consistency_engine.config import Settings
from consistency_engine.domain.enums import League
from consistency_engine.providers.base import (
    CachedHttpClient,
    SportsDataProvider,
    TokenBucketRateLimiter,
)
from consistency_engine.providers.espn_unofficial import EspnUnofficialProvider
from consistency_engine.providers.nflreadpy_provider import NflreadpyProvider
from consistency_engine.storage.db import Database


class ProviderRegistry:
    """Builds and manages configured SportsDataProvider instances."""

    def __init__(self, settings: Settings, db: Database | None = None) -> None:
        self.settings = settings
        self.http_client = CachedHttpClient(
            db=db,
            rate_limiter=TokenBucketRateLimiter(rate_per_second=settings.espn_requests_per_second),
            timeout_seconds=settings.espn_timeout_seconds,
            cache_ttl_seconds=settings.espn_http_cache_ttl_seconds,
        )

    def get_provider(self, league: League) -> SportsDataProvider:
        if league == League.NBA:
            choice = self.settings.nba_provider.lower()
            if choice == "espn":
                return EspnUnofficialProvider(League.NBA, self.http_client)
            raise ValueError(f"Unsupported NBA provider '{choice}'. Free supported: espn")

        if league == League.NFL:
            choice = self.settings.nfl_provider.lower()
            if choice == "espn":
                return EspnUnofficialProvider(League.NFL, self.http_client)
            if choice == "nflreadpy":
                return NflreadpyProvider()
            raise ValueError(
                f"Unsupported NFL provider '{choice}'. Free supported: espn, nflreadpy"
            )

        raise ValueError(f"Unsupported league: {league}")

    async def close(self) -> None:
        await self.http_client.close()
