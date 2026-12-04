"""Versioned /v1 FastAPI endpoints exposing consistency_engine to CourtSense macOS."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response

from consistency_engine.analytics import (
    ConsistencyFinder,
    LadderEvaluator,
    PlayerEvaluator,
    SlateScanner,
)
from consistency_engine.config import Settings, get_settings
from consistency_engine.domain.enums import League
from consistency_engine.domain.models import (
    ConsistencyQuery,
    ConsistencyResult,
    LadderQuery,
    LadderResult,
    PlayerEvaluationResult,
    PlayerQuery,
    ScannerQuery,
    ScannerResult,
    SyncStatusSummary,
)
from consistency_engine.graphics import (
    render_hit_sheet,
    render_ladder_card,
    render_player_chart,
)
from consistency_engine.storage import ConsistencyRepository, Database

router = APIRouter(prefix="/v1", tags=["consistency-engine"])

SettingsDep = Annotated[Settings, Depends(get_settings)]


async def get_db_instance(settings: SettingsDep) -> Database:
    db = Database(settings.database_url)
    await db.create_tables()
    return db


DbDep = Annotated[Database, Depends(get_db_instance)]


def verify_token(
    settings: SettingsDep,
    authorization: str | None = Header(default=None),
) -> None:
    if settings.api_auth_token:
        expected = f"Bearer {settings.api_auth_token}"
        if authorization != expected:
            raise HTTPException(status_code=401, detail="Unauthorized")


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/status/{league}", response_model=SyncStatusSummary, dependencies=[Depends(verify_token)])
async def league_status(
    league: League,
    settings: SettingsDep,
    db: DbDep,
) -> SyncStatusSummary:
    repo = ConsistencyRepository()
    provider_name = settings.nba_provider if league == League.NBA else settings.nfl_provider
    try:
        async with db.session() as session:
            return await repo.get_sync_status(session, league, provider_name)
    finally:
        await db.close()


@router.post("/player", response_model=PlayerEvaluationResult, dependencies=[Depends(verify_token)])
async def evaluate_player(
    query: PlayerQuery,
    db: DbDep,
) -> PlayerEvaluationResult:
    evaluator = PlayerEvaluator()
    try:
        async with db.session() as session:
            return await evaluator.evaluate(session, query)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        await db.close()


@router.post("/player/render", dependencies=[Depends(verify_token)])
async def render_player(
    query: PlayerQuery,
    settings: SettingsDep,
    db: DbDep,
) -> Response:
    evaluator = PlayerEvaluator()
    try:
        async with db.session() as session:
            res = await evaluator.evaluate(session, query)
        png = render_player_chart(res, assets_dir=settings.assets_dir)
        return Response(content=png, media_type="image/png")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    finally:
        await db.close()


@router.post("/scanner", response_model=ScannerResult, dependencies=[Depends(verify_token)])
async def scan_slate(
    query: ScannerQuery,
    db: DbDep,
) -> ScannerResult:
    scanner = SlateScanner()
    try:
        async with db.session() as session:
            return await scanner.scan(session, query)
    except (LookupError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        await db.close()


@router.post("/consistency", response_model=ConsistencyResult, dependencies=[Depends(verify_token)])
async def discover_consistency(
    query: ConsistencyQuery,
    db: DbDep,
) -> ConsistencyResult:
    finder = ConsistencyFinder()
    try:
        async with db.session() as session:
            return await finder.discover(session, query)
    finally:
        await db.close()


@router.post("/consistency/render", dependencies=[Depends(verify_token)])
async def render_consistency(
    query: ConsistencyQuery,
    settings: SettingsDep,
    db: DbDep,
) -> Response:
    finder = ConsistencyFinder()
    try:
        async with db.session() as session:
            res = await finder.discover(session, query)
        png = render_hit_sheet(res, assets_dir=settings.assets_dir)
        return Response(content=png, media_type="image/png")
    finally:
        await db.close()


@router.post("/ladder", response_model=LadderResult, dependencies=[Depends(verify_token)])
async def evaluate_ladder(
    query: LadderQuery,
    db: DbDep,
) -> LadderResult:
    evaluator = LadderEvaluator()
    try:
        async with db.session() as session:
            return await evaluator.evaluate(session, query)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    finally:
        await db.close()


@router.post("/ladder/render", dependencies=[Depends(verify_token)])
async def render_ladder(
    query: LadderQuery,
    settings: SettingsDep,
    db: DbDep,
) -> Response:
    evaluator = LadderEvaluator()
    try:
        async with db.session() as session:
            res = await evaluator.evaluate(session, query)
        png = render_ladder_card(res, assets_dir=settings.assets_dir)
        return Response(content=png, media_type="image/png")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    finally:
        await db.close()
