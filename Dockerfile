FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install uv for fast deterministic dependency installation
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock* ./
COPY src ./src
COPY assets ./assets
COPY migrations ./migrations
COPY alembic.ini README.md ./

RUN uv sync --frozen --no-dev || uv sync --no-dev

RUN mkdir -p /app/data

ENV PATH="/app/.venv/bin:$PATH" \
    DATABASE_URL="sqlite+aiosqlite:////app/data/consistency.db"

CMD ["consistency-bot"]
