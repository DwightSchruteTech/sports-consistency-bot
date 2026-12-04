"""FastAPI application entrypoint for CourtSense macOS reuse."""

from __future__ import annotations

from fastapi import FastAPI

from api.routes import router
from consistency_engine.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(
        title="Sports Consistency Engine API",
        version="0.1.0",
        description="JSON & PNG analytics bridge for CourtSense macOS and external clients.",
    )
    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: settings
    app.include_router(router)
    return app


app = create_app()
