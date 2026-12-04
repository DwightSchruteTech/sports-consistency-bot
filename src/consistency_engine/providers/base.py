"""Provider base contracts: SportsDataProvider protocol, token-bucket rate limiter, and cached HTTP client."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Sequence
from datetime import date
from typing import Any, Protocol

import httpx
import structlog
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from consistency_engine.domain.dtos import (
    GameDTO,
    InjuryDTO,
    PlayerDTO,
    PlayerGameLogDTO,
    TeamDTO,
)
from consistency_engine.domain.enums import League
from consistency_engine.storage.db import Database
from consistency_engine.storage.repositories import ConsistencyRepository

logger = structlog.get_logger(__name__)


class SportsDataProvider(Protocol):
    provider_name: str
    league: League

    async def detect_current_season(self) -> int: ...
    async def fetch_teams(self) -> Sequence[TeamDTO]: ...
    async def fetch_active_players(self, season: int) -> Sequence[PlayerDTO]: ...
    async def fetch_schedule(
        self, start_date: date, end_date: date, season: int | None = None
    ) -> Sequence[GameDTO]: ...
    async def fetch_game_logs(
        self, start_date: date, end_date: date, season: int
    ) -> Sequence[PlayerGameLogDTO]: ...
    async def fetch_injuries(self) -> Sequence[InjuryDTO]: ...


class TokenBucketRateLimiter:
    """Async token-bucket limiter to stay polite to free/unofficial endpoints."""

    def __init__(self, rate_per_second: float = 1.2, capacity: float = 2.0) -> None:
        self.rate = max(0.1, rate_per_second)
        self.capacity = max(1.0, capacity)
        self._tokens = self.capacity
        self._last = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                elapsed = now - self._last
                self._last = now
                self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
                wait_for = (1.0 - self._tokens) / self.rate
            await asyncio.sleep(wait_for)


class RetryableHttpError(RuntimeError):
    """Raised on HTTP 429 or 5xx responses to trigger tenacity exponential backoff."""


class CachedHttpClient:
    """Polite async HTTP JSON client with rate limiting, retries, and SQLite response caching."""

    def __init__(
        self,
        db: Database | None = None,
        rate_limiter: TokenBucketRateLimiter | None = None,
        timeout_seconds: float = 20.0,
        cache_ttl_seconds: int = 900,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.db = db
        self.repo = ConsistencyRepository()
        self.rate_limiter = rate_limiter or TokenBucketRateLimiter()
        self.cache_ttl_seconds = cache_ttl_seconds
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            headers={
                "User-Agent": "SportsConsistencyBot/0.1 (+https://github.com/DwightSchruteTech/sports-consistency-bot)",
                "Accept": "application/json",
            },
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        ttl_seconds: int | None = None,
    ) -> dict[str, Any]:
        req = self._client.build_request("GET", url, params=params)
        full_url = str(req.url)
        ttl = self.cache_ttl_seconds if ttl_seconds is None else ttl_seconds

        if self.db is not None and ttl > 0:
            async with self.db.session() as session:
                cached = await self.repo.get_http_cache(session, full_url)
                if cached is not None:
                    cached_parsed: dict[str, Any] = json.loads(cached)
                    return cached_parsed

        data_text = await self._fetch_with_retry(full_url)
        parsed: dict[str, Any] = json.loads(data_text)

        if self.db is not None and ttl > 0:
            async with self.db.session() as session:
                await self.repo.set_http_cache(session, full_url, data_text, ttl)

        return parsed

    @retry(
        retry=retry_if_exception_type((RetryableHttpError, httpx.TransportError, httpx.TimeoutException)),
        wait=wait_exponential(multiplier=1.5, min=1.5, max=20.0),
        stop=stop_after_attempt(4),
        reraise=True,
    )
    async def _fetch_with_retry(self, full_url: str) -> str:
        await self.rate_limiter.acquire()
        resp = await self._client.get(full_url)
        if resp.status_code == 429 or resp.status_code >= 500:
            logger.warning("http_retryable_status", url=full_url, status=resp.status_code)
            raise RetryableHttpError(f"HTTP {resp.status_code} for {full_url}")
        resp.raise_for_status()
        return resp.text
