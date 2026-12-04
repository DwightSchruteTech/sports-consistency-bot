"""Command-line interface for syncing data, checking DB status, and running queries."""

from __future__ import annotations

import argparse
import asyncio
from datetime import date, timedelta
from pathlib import Path

from consistency_engine.analytics import (
    ConsistencyFinder,
    LadderEvaluator,
    PlayerEvaluator,
    SlateScanner,
)
from consistency_engine.config import get_settings
from consistency_engine.domain.enums import DiscoveryMode, League, Operator
from consistency_engine.domain.models import (
    ConsistencyQuery,
    LadderQuery,
    PlayerQuery,
    ScannerQuery,
)
from consistency_engine.graphics import (
    render_hit_sheet,
    render_ladder_card,
    render_player_chart,
)
from consistency_engine.ingestion import SyncService
from consistency_engine.providers import ProviderRegistry
from consistency_engine.storage import ConsistencyRepository, Database


async def _cmd_sync(args: argparse.Namespace) -> None:
    settings = get_settings()
    db = Database(settings.database_url)
    await db.create_tables()
    registry = ProviderRegistry(settings, db=db)
    svc = SyncService(db, registry, settings=settings)
    try:
        leagues = [League.NBA, League.NFL] if args.league == "ALL" else [League(args.league)]
        for lg in leagues:
            if args.start_date and args.end_date:
                await svc.sync_reference(lg, season=args.season)
                res = await svc.sync_date_range(
                    lg,
                    date.fromisoformat(args.start_date),
                    date.fromisoformat(args.end_date),
                    season=args.season,
                    include_logs=True,
                )
            else:
                await svc.sync_reference(lg, season=args.season)
                today = date.today()
                res = await svc.sync_date_range(
                    lg,
                    today - timedelta(days=args.lookback_days),
                    today + timedelta(days=args.lookahead_days),
                    season=args.season,
                    include_logs=True,
                )
            print(f"[{lg.value}] Synced games={res['games']}, stat_logs={res['logs']}")
    finally:
        await registry.close()
        await db.close()


async def _cmd_status(_args: argparse.Namespace) -> None:
    settings = get_settings()
    db = Database(settings.database_url)
    await db.create_tables()
    repo = ConsistencyRepository()
    try:
        async with db.session() as session:
            for lg, pname in ((League.NBA, settings.nba_provider), (League.NFL, settings.nfl_provider)):
                st = await repo.get_sync_status(session, lg, pname)
                print(
                    f"{lg.value} ({st.provider}): teams={st.teams_count}, players={st.players_count}, "
                    f"games={st.games_count} (final={st.final_games_count}), stat_rows={st.stat_rows_count}, "
                    f"injuries={st.injuries_count}, last_sync={st.last_sync_at or 'never'}"
                )
    finally:
        await db.close()


async def _cmd_render_samples(args: argparse.Namespace) -> None:
    settings = get_settings()
    db = Database(settings.database_url)
    await db.create_tables()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        async with db.session() as session:
            lg = League(args.league)
            pe = PlayerEvaluator()
            le = LadderEvaluator()
            cf = ConsistencyFinder()
            sc = SlateScanner()

            cons = await cf.discover(
                session,
                ConsistencyQuery(league=lg, mode=DiscoveryMode.FIXED_WINDOW, min_hit_rate=80.0),
            )
            (out_dir / f"{lg.value.lower()}_consistency_sheet.png").write_bytes(
                render_hit_sheet(cons, assets_dir=settings.assets_dir)
            )
            print(f"Consistency sheet rows: {len(cons.rows)}")

            if args.player:
                p_res = await pe.evaluate(
                    session,
                    PlayerQuery(
                        league=lg,
                        player_name=args.player,
                        stat_code=args.stat,
                        threshold=args.threshold,
                        operator=Operator.AT_LEAST,
                        last_n=10,
                    ),
                )
                (out_dir / f"{lg.value.lower()}_player_chart.png").write_bytes(
                    render_player_chart(p_res, assets_dir=settings.assets_dir)
                )
                l_res = await le.evaluate(
                    session,
                    LadderQuery(league=lg, player_name=args.player, stat_code=args.stat, last_n=10),
                )
                (out_dir / f"{lg.value.lower()}_ladder_card.png").write_bytes(
                    render_ladder_card(l_res, assets_dir=settings.assets_dir)
                )
                print(f"Player {p_res.player_name}: {p_res.hits}/{p_res.eligible_games} ({p_res.hit_rate}%)")

            scan = await sc.scan(
                session,
                ScannerQuery(
                    league=lg,
                    stat_code=args.stat,
                    threshold=args.threshold,
                    min_hit_rate=50.0,
                    min_minutes=15.0,
                ),
            )
            print(f"Scanner matches: {len(scan.rows)}")
    finally:
        await db.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="consistency-cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Sync teams, rosters, schedules, game logs, and injuries")
    p_sync.add_argument("--league", choices=["NBA", "NFL", "ALL"], default="ALL")
    p_sync.add_argument("--season", type=int, default=None)
    p_sync.add_argument("--lookback-days", type=int, default=14)
    p_sync.add_argument("--lookahead-days", type=int, default=3)
    p_sync.add_argument("--start-date", type=str, default=None)
    p_sync.add_argument("--end-date", type=str, default=None)

    sub.add_parser("status", help="Show database sync status")

    p_samp = sub.add_parser("render-samples", help="Render sample PNG graphics from local DB")
    p_samp.add_argument("--league", choices=["NBA", "NFL"], default="NBA")
    p_samp.add_argument("--player", type=str, default=None)
    p_samp.add_argument("--stat", type=str, default="PTS")
    p_samp.add_argument("--threshold", type=float, default=15.0)
    p_samp.add_argument("--out-dir", type=str, default="samples")

    args = parser.parse_args()
    if args.command == "sync":
        asyncio.run(_cmd_sync(args))
    elif args.command == "status":
        asyncio.run(_cmd_status(args))
    elif args.command == "render-samples":
        asyncio.run(_cmd_render_samples(args))


if __name__ == "__main__":
    main()
