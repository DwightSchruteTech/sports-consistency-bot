"""Indexed database repositories for ingestion, analytics, caching, and user features."""

from __future__ import annotations

import hashlib
import re
import time
import unicodedata
from datetime import UTC, datetime
from typing import Any, cast

from rapidfuzz import fuzz, process
from sqlalchemy import CursorResult, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from consistency_engine.domain.dtos import (
    GameDTO,
    InjuryDTO,
    PlayerDTO,
    PlayerGameLogDTO,
    TeamDTO,
)
from consistency_engine.domain.enums import (
    GameStatus,
    League,
    LocationFilter,
    SeasonType,
)
from consistency_engine.domain.models import SyncStatusSummary
from consistency_engine.storage.tables import (
    DailyPostScheduleRow,
    GameRow,
    HttpCacheRow,
    LeagueRow,
    NbaPlayerGameStatRow,
    NflPlayerGameStatRow,
    PlayerExternalIdRow,
    PlayerInjuryRow,
    PlayerRow,
    SavedSearchRow,
    SyncRunRow,
    TeamExternalIdRow,
    TeamRow,
    WatchlistItemRow,
    WatchlistRow,
)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_name(name: str) -> str:
    """Normalize player name: strip accents, punctuation, and extra whitespace."""
    decomposed = unicodedata.normalize("NFKD", name)
    ascii_str = decomposed.encode("ascii", "ignore").decode("ascii")
    cleaned = _NON_ALNUM_RE.sub("", ascii_str.lower())
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


def normalize_position_group(league: League, position: str | None) -> str | None:
    if not position:
        return None
    pos = position.strip().upper()
    if league == League.NBA:
        if pos in {"PG", "SG", "G", "G-F", "PG-SG"}:
            return "G"
        if pos in {"SF", "PF", "F", "F-G", "F-C"}:
            return "F"
        if pos in {"C", "C-F"}:
            return "C"
        return pos[:1] if pos else None

    if league == League.NFL:
        if pos == "QB":
            return "QB"
        if pos in {"RB", "HB", "FB"}:
            return "RB"
        if pos == "WR":
            return "WR"
        if pos == "TE":
            return "TE"
        if pos in {"DE", "DT", "NT", "DL", "EDGE"}:
            return "DL"
        if pos in {"LB", "ILB", "OLB", "MLB"}:
            return "LB"
        if pos in {"CB", "S", "FS", "SS", "DB", "SAF"}:
            return "DB"
        return pos
    return pos


class ConsistencyRepository:
    """Unified repository over async SQLAlchemy session."""

    # ------------------------------------------------------------------
    # Seeding & Reference Upserts
    # ------------------------------------------------------------------

    async def ensure_leagues_seeded(self, session: AsyncSession) -> None:
        defaults = [
            LeagueRow(league_code="NBA", display_name="NBA", sport="basketball", active=True),
            LeagueRow(league_code="NFL", display_name="NFL", sport="football", active=True),
        ]
        existing = {
            row.league_code
            for row in (await session.execute(select(LeagueRow))).scalars().all()
        }
        for row in defaults:
            if row.league_code not in existing:
                session.add(row)
        await session.flush()

    async def upsert_teams(
        self, session: AsyncSession, teams: list[TeamDTO]
    ) -> dict[str, int]:
        """Upsert teams and return mapping external_id -> internal team.id."""
        await self.ensure_leagues_seeded(session)
        ext_to_id: dict[str, int] = {}
        for dto in teams:
            stmt = select(TeamRow).where(
                TeamRow.league_code == dto.league.value,
                TeamRow.abbreviation == dto.abbreviation.upper(),
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is None:
                row = TeamRow(
                    league_code=dto.league.value,
                    abbreviation=dto.abbreviation.upper(),
                    full_name=dto.full_name,
                    city=dto.city,
                    nickname=dto.nickname,
                    conference=dto.conference,
                    division=dto.division,
                    primary_color=dto.primary_color,
                    secondary_color=dto.secondary_color,
                    logo_key=f"{dto.league.value.lower()}/{dto.abbreviation.lower()}.png",
                )
                session.add(row)
                await session.flush()
            else:
                row.full_name = dto.full_name
                row.city = dto.city
                row.nickname = dto.nickname
                if dto.conference:
                    row.conference = dto.conference
                if dto.division:
                    row.division = dto.division
                if dto.primary_color:
                    row.primary_color = dto.primary_color
                if dto.secondary_color:
                    row.secondary_color = dto.secondary_color
                if not row.logo_key:
                    row.logo_key = f"{dto.league.value.lower()}/{dto.abbreviation.lower()}.png"

            ext_stmt = select(TeamExternalIdRow).where(
                TeamExternalIdRow.league_code == dto.league.value,
                TeamExternalIdRow.provider == dto.provider,
                TeamExternalIdRow.external_id == dto.external_id,
            )
            ext_row = (await session.execute(ext_stmt)).scalar_one_or_none()
            if ext_row is None:
                # Remove stale mapping for same team+provider if external_id changed
                await session.execute(
                    delete(TeamExternalIdRow).where(
                        TeamExternalIdRow.team_id == row.id,
                        TeamExternalIdRow.provider == dto.provider,
                    )
                )
                session.add(
                    TeamExternalIdRow(
                        league_code=dto.league.value,
                        provider=dto.provider,
                        external_id=dto.external_id,
                        team_id=row.id,
                    )
                )
            ext_to_id[dto.external_id] = row.id
        await session.flush()
        return ext_to_id

    async def get_team_external_map(
        self, session: AsyncSession, league: League, provider: str
    ) -> dict[str, int]:
        stmt = (
            select(TeamExternalIdRow.external_id, TeamExternalIdRow.team_id)
            .join(TeamRow, TeamRow.id == TeamExternalIdRow.team_id)
            .where(
                TeamRow.league_code == league.value,
                TeamExternalIdRow.provider == provider,
            )
        )
        rows = (await session.execute(stmt)).all()
        mapping = {ext_id: team_id for ext_id, team_id in rows}
        # Also allow matching by team abbreviation
        abbr_stmt = select(TeamRow.abbreviation, TeamRow.id).where(
            TeamRow.league_code == league.value
        )
        for abbr, tid in (await session.execute(abbr_stmt)).all():
            mapping.setdefault(abbr.upper(), tid)
        return mapping

    async def upsert_players(
        self, session: AsyncSession, players: list[PlayerDTO]
    ) -> dict[str, int]:
        """Upsert players with external-id crosswalk; returns external_id -> internal player.id."""
        if not players:
            return {}
        league = players[0].league
        provider = players[0].provider
        team_map = await self.get_team_external_map(session, league, provider)

        existing_ext_rows = (
            await session.execute(
                select(PlayerExternalIdRow).where(
                    PlayerExternalIdRow.league_code == league.value,
                    PlayerExternalIdRow.provider == provider,
                )
            )
        ).scalars().all()
        ext_to_pid = {r.external_id: r.player_id for r in existing_ext_rows}

        existing_players = {
            p.id: p
            for p in (
                await session.execute(
                    select(PlayerRow).where(PlayerRow.league_code == league.value)
                )
            )
            .scalars()
            .all()
        }
        norm_name_index: dict[str, PlayerRow] = {
            p.normalized_name: p for p in existing_players.values()
        }

        now = utc_now_iso()
        result_map: dict[str, int] = {}

        for dto in players:
            norm = normalize_name(dto.full_name)
            team_id = None
            if dto.team_external_id and dto.team_external_id in team_map:
                team_id = team_map[dto.team_external_id]
            elif dto.team_abbreviation and dto.team_abbreviation.upper() in team_map:
                team_id = team_map[dto.team_abbreviation.upper()]

            pos_group = dto.position_group or normalize_position_group(league, dto.position)
            pid = ext_to_pid.get(dto.external_id)
            row = existing_players.get(pid) if pid is not None else None

            if row is None:
                # Crosswalk match by normalized name + team if same player exists from another provider
                candidate = norm_name_index.get(norm)
                if candidate is not None and (
                    team_id is None or candidate.team_id is None or candidate.team_id == team_id
                ):
                    row = candidate

            if row is None:
                row = PlayerRow(
                    league_code=league.value,
                    full_name=dto.full_name,
                    normalized_name=norm,
                    first_name=dto.first_name or dto.full_name.split(" ")[0],
                    last_name=dto.last_name or dto.full_name.split(" ")[-1],
                    team_id=team_id,
                    position=dto.position,
                    position_group=pos_group,
                    jersey_number=dto.jersey_number,
                    is_active=dto.is_active,
                    headshot_url=dto.headshot_url,
                    updated_at=now,
                )
                session.add(row)
                await session.flush()
                existing_players[row.id] = row
                norm_name_index[norm] = row
            else:
                row.full_name = dto.full_name
                row.normalized_name = norm
                if team_id is not None:
                    row.team_id = team_id
                if dto.position:
                    row.position = dto.position
                if pos_group:
                    row.position_group = pos_group
                if dto.jersey_number is not None:
                    row.jersey_number = dto.jersey_number
                row.is_active = dto.is_active
                if dto.headshot_url:
                    row.headshot_url = dto.headshot_url
                row.updated_at = now

            if dto.external_id not in ext_to_pid:
                # Remove any prior mapping for same player+provider before inserting
                await session.execute(
                    delete(PlayerExternalIdRow).where(
                        PlayerExternalIdRow.player_id == row.id,
                        PlayerExternalIdRow.provider == provider,
                    )
                )
                session.add(
                    PlayerExternalIdRow(
                        league_code=league.value,
                        provider=provider,
                        external_id=dto.external_id,
                        player_id=row.id,
                    )
                )
                ext_to_pid[dto.external_id] = row.id

            result_map[dto.external_id] = row.id

        await session.flush()
        return result_map

    async def get_player_external_map(
        self, session: AsyncSession, league: League, provider: str
    ) -> dict[str, int]:
        stmt = (
            select(PlayerExternalIdRow.external_id, PlayerExternalIdRow.player_id)
            .join(PlayerRow, PlayerRow.id == PlayerExternalIdRow.player_id)
            .where(
                PlayerRow.league_code == league.value,
                PlayerExternalIdRow.provider == provider,
            )
        )
        rows = (await session.execute(stmt)).all()
        return {ext_id: pid for ext_id, pid in rows}

    async def upsert_games(
        self, session: AsyncSession, games: list[GameDTO]
    ) -> dict[str, int]:
        """Upsert games and return provider_game_id -> internal game.id."""
        if not games:
            return {}
        league = games[0].league
        provider = games[0].provider
        team_map = await self.get_team_external_map(session, league, provider)

        existing = {
            r.provider_game_id: r
            for r in (
                await session.execute(
                    select(GameRow).where(
                        GameRow.league_code == league.value,
                        GameRow.provider == provider,
                    )
                )
            )
            .scalars()
            .all()
        }

        now = utc_now_iso()
        game_map: dict[str, int] = {}
        for dto in games:
            home_id = team_map.get(dto.home_team_external_id) or (
                team_map.get(dto.home_team_abbr.upper()) if dto.home_team_abbr else None
            )
            away_id = team_map.get(dto.away_team_external_id) or (
                team_map.get(dto.away_team_abbr.upper()) if dto.away_team_abbr else None
            )
            if home_id is None or away_id is None:
                continue

            row = existing.get(dto.provider_game_id)
            if row is None:
                row = GameRow(
                    league_code=league.value,
                    season=dto.season,
                    season_type=dto.season_type.value,
                    week=dto.week,
                    game_date=dto.game_date,
                    tipoff_utc=dto.tipoff_utc,
                    home_team_id=home_id,
                    away_team_id=away_id,
                    home_score=dto.home_score,
                    away_score=dto.away_score,
                    status=dto.status.value,
                    provider=provider,
                    provider_game_id=dto.provider_game_id,
                    updated_at=now,
                )
                session.add(row)
                await session.flush()
                existing[dto.provider_game_id] = row
            else:
                row.season = dto.season
                row.season_type = dto.season_type.value
                row.week = dto.week
                row.game_date = dto.game_date
                row.tipoff_utc = dto.tipoff_utc
                row.home_team_id = home_id
                row.away_team_id = away_id
                row.home_score = dto.home_score
                row.away_score = dto.away_score
                row.status = dto.status.value
                row.updated_at = now
            game_map[dto.provider_game_id] = row.id

        await session.flush()
        return game_map

    async def upsert_game_logs(
        self, session: AsyncSession, logs: list[PlayerGameLogDTO]
    ) -> int:
        """Upsert NBA or NFL player game stat rows idempotently."""
        if not logs:
            return 0
        league = logs[0].league
        provider = logs[0].provider

        team_map = await self.get_team_external_map(session, league, provider)
        player_map = await self.get_player_external_map(session, league, provider)
        game_rows = (
            await session.execute(
                select(GameRow).where(
                    GameRow.league_code == league.value,
                    GameRow.provider == provider,
                )
            )
        ).scalars().all()
        game_map = {g.provider_game_id: g.id for g in game_rows}

        count = 0
        if league == League.NBA:
            for dto in logs:
                gid = game_map.get(dto.provider_game_id)
                pid = player_map.get(dto.player_external_id)
                tid = team_map.get(dto.team_external_id)
                oid = team_map.get(dto.opponent_external_id)
                if gid is None or pid is None or tid is None or oid is None:
                    continue

                row = (
                    await session.execute(
                        select(NbaPlayerGameStatRow).where(
                            NbaPlayerGameStatRow.game_id == gid,
                            NbaPlayerGameStatRow.player_id == pid,
                        )
                    )
                ).scalar_one_or_none()
                if row is None:
                    row = NbaPlayerGameStatRow(
                        game_id=gid,
                        player_id=pid,
                        team_id=tid,
                        opponent_id=oid,
                        game_date=dto.game_date,
                        season=dto.season,
                        season_type=dto.season_type.value,
                        is_home=dto.is_home,
                        played=dto.played,
                        dnp_reason=dto.dnp_reason,
                        seconds_played=dto.seconds_played,
                        pts=dto.pts,
                        reb=dto.reb,
                        oreb=dto.oreb,
                        dreb=dto.dreb,
                        ast=dto.ast,
                        stl=dto.stl,
                        blk=dto.blk,
                        tov=dto.tov,
                        fgm=dto.fgm,
                        fga=dto.fga,
                        fg3m=dto.fg3m,
                        fg3a=dto.fg3a,
                        ftm=dto.ftm,
                        fta=dto.fta,
                        pf=dto.pf,
                        plus_minus=dto.plus_minus,
                    )
                    session.add(row)
                else:
                    row.team_id = tid
                    row.opponent_id = oid
                    row.game_date = dto.game_date
                    row.season = dto.season
                    row.season_type = dto.season_type.value
                    row.is_home = dto.is_home
                    row.played = dto.played
                    row.dnp_reason = dto.dnp_reason
                    row.seconds_played = dto.seconds_played
                    row.pts = dto.pts
                    row.reb = dto.reb
                    row.oreb = dto.oreb
                    row.dreb = dto.dreb
                    row.ast = dto.ast
                    row.stl = dto.stl
                    row.blk = dto.blk
                    row.tov = dto.tov
                    row.fgm = dto.fgm
                    row.fga = dto.fga
                    row.fg3m = dto.fg3m
                    row.fg3a = dto.fg3a
                    row.ftm = dto.ftm
                    row.fta = dto.fta
                    row.pf = dto.pf
                    row.plus_minus = dto.plus_minus
                count += 1
        elif league == League.NFL:
            for dto in logs:
                gid = game_map.get(dto.provider_game_id)
                pid = player_map.get(dto.player_external_id)
                tid = team_map.get(dto.team_external_id)
                oid = team_map.get(dto.opponent_external_id)
                if gid is None or pid is None or tid is None or oid is None:
                    continue

                nfl_row = (
                    await session.execute(
                        select(NflPlayerGameStatRow).where(
                            NflPlayerGameStatRow.game_id == gid,
                            NflPlayerGameStatRow.player_id == pid,
                        )
                    )
                ).scalar_one_or_none()
                if nfl_row is None:
                    nfl_row = NflPlayerGameStatRow(
                        game_id=gid,
                        player_id=pid,
                        team_id=tid,
                        opponent_id=oid,
                        game_date=dto.game_date,
                        season=dto.season,
                        season_type=dto.season_type.value,
                        week=dto.week or 1,
                        is_home=dto.is_home,
                        played=dto.played,
                        offense_snaps=dto.offense_snaps,
                        defense_snaps=dto.defense_snaps,
                        st_snaps=dto.st_snaps,
                        snap_pct=dto.snap_pct,
                        pass_comp=dto.pass_comp,
                        pass_att=dto.pass_att,
                        pass_yds=dto.pass_yds,
                        pass_td=dto.pass_td,
                        pass_int=dto.pass_int,
                        rush_att=dto.rush_att,
                        rush_yds=dto.rush_yds,
                        rush_td=dto.rush_td,
                        receptions=dto.receptions,
                        targets=dto.targets,
                        rec_yds=dto.rec_yds,
                        rec_td=dto.rec_td,
                        other_td=dto.other_td,
                        tackles_solo=dto.tackles_solo,
                        tackles_assist=dto.tackles_assist,
                        tackles_total=dto.tackles_total,
                        sacks=dto.sacks,
                        def_int=dto.def_int,
                        passes_defended=dto.passes_defended,
                    )
                    session.add(nfl_row)
                else:
                    nfl_row.team_id = tid
                    nfl_row.opponent_id = oid
                    nfl_row.game_date = dto.game_date
                    nfl_row.season = dto.season
                    nfl_row.season_type = dto.season_type.value
                    nfl_row.week = dto.week or 1
                    nfl_row.is_home = dto.is_home
                    nfl_row.played = dto.played
                    nfl_row.offense_snaps = dto.offense_snaps
                    nfl_row.defense_snaps = dto.defense_snaps
                    nfl_row.st_snaps = dto.st_snaps
                    nfl_row.snap_pct = dto.snap_pct
                    nfl_row.pass_comp = dto.pass_comp
                    nfl_row.pass_att = dto.pass_att
                    nfl_row.pass_yds = dto.pass_yds
                    nfl_row.pass_td = dto.pass_td
                    nfl_row.pass_int = dto.pass_int
                    nfl_row.rush_att = dto.rush_att
                    nfl_row.rush_yds = dto.rush_yds
                    nfl_row.rush_td = dto.rush_td
                    nfl_row.receptions = dto.receptions
                    nfl_row.targets = dto.targets
                    nfl_row.rec_yds = dto.rec_yds
                    nfl_row.rec_td = dto.rec_td
                    nfl_row.other_td = dto.other_td
                    nfl_row.tackles_solo = dto.tackles_solo
                    nfl_row.tackles_assist = dto.tackles_assist
                    nfl_row.tackles_total = dto.tackles_total
                    nfl_row.sacks = dto.sacks
                    nfl_row.def_int = dto.def_int
                    nfl_row.passes_defended = dto.passes_defended
                count += 1

        await session.flush()
        return count

    async def replace_injuries(
        self, session: AsyncSession, league: League, source: str, injuries: list[InjuryDTO]
    ) -> int:
        await session.execute(
            delete(PlayerInjuryRow).where(
                PlayerInjuryRow.league_code == league.value,
                PlayerInjuryRow.source == source,
            )
        )
        ext_map = await self.get_player_external_map(session, league, source)
        all_players = (
            await session.execute(
                select(PlayerRow).where(PlayerRow.league_code == league.value)
            )
        ).scalars().all()
        name_map = {p.normalized_name: p.id for p in all_players}

        seen_pids: set[int] = set()
        inserted = 0
        for dto in injuries:
            pid = None
            if dto.player_external_id:
                pid = ext_map.get(dto.player_external_id)
            if pid is None:
                pid = name_map.get(normalize_name(dto.player_name))
            if pid is None or pid in seen_pids:
                continue
            seen_pids.add(pid)
            session.add(
                PlayerInjuryRow(
                    player_id=pid,
                    source=source,
                    league_code=league.value,
                    status=dto.status.value,
                    detail=dto.detail,
                    reported_at=dto.reported_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    is_reliable=dto.is_reliable,
                )
            )
            inserted += 1
        await session.flush()
        return inserted

    async def start_sync_run(
        self, session: AsyncSession, league: League, provider: str, job_type: str
    ) -> SyncRunRow:
        row = SyncRunRow(
            league_code=league.value,
            provider=provider,
            job_type=job_type,
            started_at=utc_now_iso(),
            status="RUNNING",
            rows_upserted=0,
        )
        session.add(row)
        await session.flush()
        return row

    async def finish_sync_run(
        self,
        session: AsyncSession,
        run_id: int,
        status: str,
        rows_upserted: int,
        error_message: str | None = None,
    ) -> None:
        row = (
            await session.execute(select(SyncRunRow).where(SyncRunRow.id == run_id))
        ).scalar_one_or_none()
        if row is not None:
            row.finished_at = utc_now_iso()
            row.status = status
            row.rows_upserted = rows_upserted
            row.error_message = error_message
            await session.flush()

    # ------------------------------------------------------------------
    # Analytical Read Queries
    # ------------------------------------------------------------------

    async def get_teams_map(
        self, session: AsyncSession, league: League
    ) -> dict[int, TeamRow]:
        rows = (
            await session.execute(select(TeamRow).where(TeamRow.league_code == league.value))
        ).scalars().all()
        return {t.id: t for t in rows}

    async def get_team_by_abbr(
        self, session: AsyncSession, league: League, abbr: str
    ) -> TeamRow | None:
        stmt = select(TeamRow).where(
            TeamRow.league_code == league.value,
            TeamRow.abbreviation == abbr.strip().upper(),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_players(
        self, session: AsyncSession, league: League, active_only: bool = False
    ) -> list[tuple[PlayerRow, str]]:
        stmt = (
            select(PlayerRow, TeamRow.abbreviation)
            .outerjoin(TeamRow, TeamRow.id == PlayerRow.team_id)
            .where(PlayerRow.league_code == league.value)
        )
        if active_only:
            stmt = stmt.where(PlayerRow.is_active.is_(True))
        rows = (await session.execute(stmt)).all()
        return [(p, abbr or "FA") for p, abbr in rows]

    async def find_player(
        self,
        session: AsyncSession,
        league: League,
        player_id: int | None = None,
        player_name: str | None = None,
    ) -> tuple[PlayerRow, TeamRow | None, PlayerInjuryRow | None]:
        teams = await self.get_teams_map(session, league)
        row: PlayerRow | None = None

        if player_id is not None:
            row = (
                await session.execute(
                    select(PlayerRow).where(
                        PlayerRow.id == player_id, PlayerRow.league_code == league.value
                    )
                )
            ).scalar_one_or_none()
        elif player_name:
            norm = normalize_name(player_name)
            candidates = (
                await session.execute(
                    select(PlayerRow).where(PlayerRow.league_code == league.value)
                )
            ).scalars().all()
            # 1. Exact normalized match
            for p in candidates:
                if p.normalized_name == norm:
                    row = p
                    break
            # 2. Substring / prefix match
            if row is None and norm:
                substr = [p for p in candidates if norm in p.normalized_name]
                if len(substr) == 1:
                    row = substr[0]
            # 3. Fuzzy match via rapidfuzz
            if row is None and candidates and norm:
                choices = {p.id: p.normalized_name for p in candidates}
                best = process.extractOne(norm, choices, scorer=fuzz.WRatio)
                if best and best[1] >= 65:
                    best_id = best[2]
                    row = next((p for p in candidates if p.id == best_id), None)

        if row is None:
            raise LookupError(f"Player not found in {league.value}: {player_name or player_id}")

        team = teams.get(row.team_id) if row.team_id else None
        injury = (
            await session.execute(
                select(PlayerInjuryRow).where(PlayerInjuryRow.player_id == row.id)
            )
        ).scalars().first()
        return row, team, injury

    async def get_player_game_logs(
        self,
        session: AsyncSession,
        league: League,
        player_id: int,
        season: int | None = None,
        include_postseason: bool = False,
        location: LocationFilter = LocationFilter.ALL,
        opponent_id: int | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Return (played_logs_newest_first, dnp_count)."""
        teams = await self.get_teams_map(session, league)

        if league == League.NBA:
            stmt = (
                select(NbaPlayerGameStatRow, GameRow)
                .join(GameRow, GameRow.id == NbaPlayerGameStatRow.game_id)
                .where(NbaPlayerGameStatRow.player_id == player_id)
            )
            if season is not None:
                stmt = stmt.where(NbaPlayerGameStatRow.season == season)
            if not include_postseason:
                stmt = stmt.where(NbaPlayerGameStatRow.season_type == SeasonType.REG.value)
            if location == LocationFilter.HOME:
                stmt = stmt.where(NbaPlayerGameStatRow.is_home.is_(True))
            elif location == LocationFilter.AWAY:
                stmt = stmt.where(NbaPlayerGameStatRow.is_home.is_(False))
            if opponent_id is not None:
                stmt = stmt.where(NbaPlayerGameStatRow.opponent_id == opponent_id)
            stmt = stmt.order_by(NbaPlayerGameStatRow.game_date.desc(), NbaPlayerGameStatRow.game_id.desc())

            rows = (await session.execute(stmt)).all()
            played_logs: list[dict[str, Any]] = []
            dnp_count = 0
            for stat, game in rows:
                if not stat.played or stat.seconds_played <= 0:
                    dnp_count += 1
                    continue
                opp = teams.get(stat.opponent_id)
                team_score = game.home_score if stat.is_home else game.away_score
                opp_score = game.away_score if stat.is_home else game.home_score
                won = (
                    team_score > opp_score
                    if team_score is not None and opp_score is not None
                    else None
                )
                played_logs.append(
                    {
                        "game_id": stat.game_id,
                        "game_date": stat.game_date,
                        "season": stat.season,
                        "season_type": stat.season_type,
                        "week": None,
                        "team_id": stat.team_id,
                        "opponent_id": stat.opponent_id,
                        "opponent_abbr": opp.abbreviation if opp else "UNK",
                        "is_home": stat.is_home,
                        "team_score": team_score,
                        "opponent_score": opp_score,
                        "won": won,
                        "minutes": round(stat.seconds_played / 60.0, 1),
                        "snap_pct": None,
                        "seconds_played": stat.seconds_played,
                        "pts": stat.pts,
                        "reb": stat.reb,
                        "oreb": stat.oreb,
                        "dreb": stat.dreb,
                        "ast": stat.ast,
                        "stl": stat.stl,
                        "blk": stat.blk,
                        "tov": stat.tov,
                        "fgm": stat.fgm,
                        "fga": stat.fga,
                        "fg3m": stat.fg3m,
                        "fg3a": stat.fg3a,
                        "ftm": stat.ftm,
                        "fta": stat.fta,
                        "pf": stat.pf,
                        "plus_minus": stat.plus_minus,
                    }
                )
            return played_logs, dnp_count

        # NFL
        stmt_nfl = (
            select(NflPlayerGameStatRow, GameRow)
            .join(GameRow, GameRow.id == NflPlayerGameStatRow.game_id)
            .where(NflPlayerGameStatRow.player_id == player_id)
        )
        if season is not None:
            stmt_nfl = stmt_nfl.where(NflPlayerGameStatRow.season == season)
        if not include_postseason:
            stmt_nfl = stmt_nfl.where(NflPlayerGameStatRow.season_type == SeasonType.REG.value)
        if location == LocationFilter.HOME:
            stmt_nfl = stmt_nfl.where(NflPlayerGameStatRow.is_home.is_(True))
        elif location == LocationFilter.AWAY:
            stmt_nfl = stmt_nfl.where(NflPlayerGameStatRow.is_home.is_(False))
        if opponent_id is not None:
            stmt_nfl = stmt_nfl.where(NflPlayerGameStatRow.opponent_id == opponent_id)
        stmt_nfl = stmt_nfl.order_by(
            NflPlayerGameStatRow.game_date.desc(), NflPlayerGameStatRow.game_id.desc()
        )
        rows_nfl = (await session.execute(stmt_nfl)).all()
        played_nfl: list[dict[str, Any]] = []
        dnp_nfl = 0
        for nfl_stat, game in rows_nfl:
            if not nfl_stat.played:
                dnp_nfl += 1
                continue
            opp = teams.get(nfl_stat.opponent_id)
            team_score = game.home_score if nfl_stat.is_home else game.away_score
            opp_score = game.away_score if nfl_stat.is_home else game.home_score
            won = (
                team_score > opp_score
                if team_score is not None and opp_score is not None
                else None
            )
            played_nfl.append(
                {
                    "game_id": nfl_stat.game_id,
                    "game_date": nfl_stat.game_date,
                    "season": nfl_stat.season,
                    "season_type": nfl_stat.season_type,
                    "week": nfl_stat.week,
                    "team_id": nfl_stat.team_id,
                    "opponent_id": nfl_stat.opponent_id,
                    "opponent_abbr": opp.abbreviation if opp else "UNK",
                    "is_home": nfl_stat.is_home,
                    "team_score": team_score,
                    "opponent_score": opp_score,
                    "won": won,
                    "minutes": None,
                    "snap_pct": nfl_stat.snap_pct,
                    "offense_snaps": nfl_stat.offense_snaps,
                    "defense_snaps": nfl_stat.defense_snaps,
                    "st_snaps": nfl_stat.st_snaps,
                    "pass_comp": nfl_stat.pass_comp,
                    "pass_att": nfl_stat.pass_att,
                    "pass_yds": nfl_stat.pass_yds,
                    "pass_td": nfl_stat.pass_td,
                    "pass_int": nfl_stat.pass_int,
                    "rush_att": nfl_stat.rush_att,
                    "rush_yds": nfl_stat.rush_yds,
                    "rush_td": nfl_stat.rush_td,
                    "receptions": nfl_stat.receptions,
                    "targets": nfl_stat.targets,
                    "rec_yds": nfl_stat.rec_yds,
                    "rec_td": nfl_stat.rec_td,
                    "other_td": nfl_stat.other_td,
                    "tackles_solo": nfl_stat.tackles_solo,
                    "tackles_assist": nfl_stat.tackles_assist,
                    "tackles_total": nfl_stat.tackles_total,
                    "sacks": nfl_stat.sacks,
                    "def_int": nfl_stat.def_int,
                    "passes_defended": nfl_stat.passes_defended,
                }
            )
        return played_nfl, dnp_nfl

    async def get_slate_games(
        self,
        session: AsyncSession,
        league: League,
        target_date: str | None = None,
    ) -> tuple[str, list[GameRow]]:
        """Get games for target_date (or nearest upcoming/latest slate if none on today)."""
        if target_date:
            games = (
                await session.execute(
                    select(GameRow)
                    .where(
                        GameRow.league_code == league.value,
                        GameRow.game_date == target_date,
                    )
                    .order_by(GameRow.tipoff_utc.asc())
                )
            ).scalars().all()
            return target_date, list(games)

        # Prefer today's ET date, else next scheduled date, else most recent date in DB
        from zoneinfo import ZoneInfo

        today_et = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
        today_games = (
            await session.execute(
                select(GameRow)
                .where(GameRow.league_code == league.value, GameRow.game_date == today_et)
                .order_by(GameRow.tipoff_utc.asc())
            )
        ).scalars().all()
        if today_games:
            return today_et, list(today_games)

        next_date = (
            await session.execute(
                select(func.min(GameRow.game_date)).where(
                    GameRow.league_code == league.value,
                    GameRow.game_date >= today_et,
                )
            )
        ).scalar_one_or_none()
        if next_date:
            next_games = (
                await session.execute(
                    select(GameRow)
                    .where(GameRow.league_code == league.value, GameRow.game_date == next_date)
                )
            ).scalars().all()
            return next_date, list(next_games)

        latest_date = (
            await session.execute(
                select(func.max(GameRow.game_date)).where(GameRow.league_code == league.value)
            )
        ).scalar_one_or_none()
        if latest_date:
            latest_games = (
                await session.execute(
                    select(GameRow)
                    .where(GameRow.league_code == league.value, GameRow.game_date == latest_date)
                )
            ).scalars().all()
            return latest_date, list(latest_games)
        return today_et, []

    async def get_slate_player_logs(
        self,
        session: AsyncSession,
        league: League,
        team_ids: list[int],
        season: int | None = None,
        include_postseason: bool = False,
    ) -> tuple[list[PlayerRow], dict[int, PlayerInjuryRow], dict[int, list[dict[str, Any]]]]:
        """Bulk load active players on `team_ids`, injuries, and played logs newest-first."""
        if not team_ids:
            return [], {}, {}

        teams = await self.get_teams_map(session, league)
        players = list(
            (
                await session.execute(
                    select(PlayerRow).where(
                        PlayerRow.league_code == league.value,
                        PlayerRow.team_id.in_(team_ids),
                        PlayerRow.is_active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        if not players:
            return [], {}, {}

        pids = [p.id for p in players]
        injuries_rows = (
            await session.execute(
                select(PlayerInjuryRow).where(PlayerInjuryRow.player_id.in_(pids))
            )
        ).scalars().all()
        injuries = {inj.player_id: inj for inj in injuries_rows}

        logs_by_player: dict[int, list[dict[str, Any]]] = {pid: [] for pid in pids}

        if league == League.NBA:
            stmt = select(NbaPlayerGameStatRow).where(
                NbaPlayerGameStatRow.player_id.in_(pids),
                NbaPlayerGameStatRow.played.is_(True),
                NbaPlayerGameStatRow.seconds_played > 0,
            )
            if season is not None:
                stmt = stmt.where(NbaPlayerGameStatRow.season == season)
            if not include_postseason:
                stmt = stmt.where(NbaPlayerGameStatRow.season_type == SeasonType.REG.value)
            stmt = stmt.order_by(
                NbaPlayerGameStatRow.player_id.asc(),
                NbaPlayerGameStatRow.game_date.desc(),
                NbaPlayerGameStatRow.game_id.desc(),
            )
            for stat in (await session.execute(stmt)).scalars().all():
                opp = teams.get(stat.opponent_id)
                logs_by_player[stat.player_id].append(
                    {
                        "game_id": stat.game_id,
                        "game_date": stat.game_date,
                        "season": stat.season,
                        "season_type": stat.season_type,
                        "week": None,
                        "opponent_abbr": opp.abbreviation if opp else "UNK",
                        "is_home": stat.is_home,
                        "minutes": round(stat.seconds_played / 60.0, 1),
                        "snap_pct": None,
                        "seconds_played": stat.seconds_played,
                        "pts": stat.pts,
                        "reb": stat.reb,
                        "oreb": stat.oreb,
                        "dreb": stat.dreb,
                        "ast": stat.ast,
                        "stl": stat.stl,
                        "blk": stat.blk,
                        "tov": stat.tov,
                        "fgm": stat.fgm,
                        "fga": stat.fga,
                        "fg3m": stat.fg3m,
                        "fg3a": stat.fg3a,
                        "ftm": stat.ftm,
                        "fta": stat.fta,
                        "pf": stat.pf,
                        "plus_minus": stat.plus_minus,
                    }
                )
        else:
            stmt_nfl = select(NflPlayerGameStatRow).where(
                NflPlayerGameStatRow.player_id.in_(pids),
                NflPlayerGameStatRow.played.is_(True),
            )
            if season is not None:
                stmt_nfl = stmt_nfl.where(NflPlayerGameStatRow.season == season)
            if not include_postseason:
                stmt_nfl = stmt_nfl.where(
                    NflPlayerGameStatRow.season_type == SeasonType.REG.value
                )
            stmt_nfl = stmt_nfl.order_by(
                NflPlayerGameStatRow.player_id.asc(),
                NflPlayerGameStatRow.game_date.desc(),
                NflPlayerGameStatRow.game_id.desc(),
            )
            for nfl_stat in (await session.execute(stmt_nfl)).scalars().all():
                opp = teams.get(nfl_stat.opponent_id)
                logs_by_player[nfl_stat.player_id].append(
                    {
                        "game_id": nfl_stat.game_id,
                        "game_date": nfl_stat.game_date,
                        "season": nfl_stat.season,
                        "season_type": nfl_stat.season_type,
                        "week": nfl_stat.week,
                        "opponent_abbr": opp.abbreviation if opp else "UNK",
                        "is_home": nfl_stat.is_home,
                        "minutes": None,
                        "snap_pct": nfl_stat.snap_pct,
                        "offense_snaps": nfl_stat.offense_snaps,
                        "defense_snaps": nfl_stat.defense_snaps,
                        "st_snaps": nfl_stat.st_snaps,
                        "pass_comp": nfl_stat.pass_comp,
                        "pass_att": nfl_stat.pass_att,
                        "pass_yds": nfl_stat.pass_yds,
                        "pass_td": nfl_stat.pass_td,
                        "pass_int": nfl_stat.pass_int,
                        "rush_att": nfl_stat.rush_att,
                        "rush_yds": nfl_stat.rush_yds,
                        "rush_td": nfl_stat.rush_td,
                        "receptions": nfl_stat.receptions,
                        "targets": nfl_stat.targets,
                        "rec_yds": nfl_stat.rec_yds,
                        "rec_td": nfl_stat.rec_td,
                        "other_td": nfl_stat.other_td,
                        "tackles_solo": nfl_stat.tackles_solo,
                        "tackles_assist": nfl_stat.tackles_assist,
                        "tackles_total": nfl_stat.tackles_total,
                        "sacks": nfl_stat.sacks,
                        "def_int": nfl_stat.def_int,
                        "passes_defended": nfl_stat.passes_defended,
                    }
                )

        return players, injuries, logs_by_player

    async def get_all_league_player_logs(
        self,
        session: AsyncSession,
        league: League,
        season: int | None = None,
    ) -> tuple[list[PlayerRow], dict[int, PlayerInjuryRow], dict[int, list[dict[str, Any]]]]:
        teams = await self.get_teams_map(session, league)
        return await self.get_slate_player_logs(
            session, league, list(teams.keys()), season=season
        )

    async def get_opponent_stat_rows(
        self,
        session: AsyncSession,
        league: League,
        opponent_id: int | None,
        position_group: str | None,
        season: int | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch played stat rows allowed by `opponent_id` (or league-wide if None) for pos group."""
        if league == League.NBA:
            stmt = (
                select(NbaPlayerGameStatRow)
                .join(PlayerRow, PlayerRow.id == NbaPlayerGameStatRow.player_id)
                .where(
                    NbaPlayerGameStatRow.played.is_(True),
                    NbaPlayerGameStatRow.seconds_played >= 900,  # >=15 min meaningful sample
                )
            )
            if opponent_id is not None:
                stmt = stmt.where(NbaPlayerGameStatRow.opponent_id == opponent_id)
            if position_group:
                stmt = stmt.where(PlayerRow.position_group == position_group)
            if season is not None:
                stmt = stmt.where(NbaPlayerGameStatRow.season == season)
            rows = (await session.execute(stmt)).scalars().all()
            return [
                {
                    "game_id": r.game_id,
                    "seconds_played": r.seconds_played,
                    "pts": r.pts,
                    "reb": r.reb,
                    "oreb": r.oreb,
                    "dreb": r.dreb,
                    "ast": r.ast,
                    "stl": r.stl,
                    "blk": r.blk,
                    "tov": r.tov,
                    "fgm": r.fgm,
                    "fga": r.fga,
                    "fg3m": r.fg3m,
                    "fg3a": r.fg3a,
                    "ftm": r.ftm,
                    "fta": r.fta,
                }
                for r in rows
            ]

        stmt_nfl = (
            select(NflPlayerGameStatRow)
            .join(PlayerRow, PlayerRow.id == NflPlayerGameStatRow.player_id)
            .where(NflPlayerGameStatRow.played.is_(True))
        )
        if opponent_id is not None:
            stmt_nfl = stmt_nfl.where(NflPlayerGameStatRow.opponent_id == opponent_id)
        if position_group:
            stmt_nfl = stmt_nfl.where(PlayerRow.position_group == position_group)
        if season is not None:
            stmt_nfl = stmt_nfl.where(NflPlayerGameStatRow.season == season)
        rows_nfl = (await session.execute(stmt_nfl)).scalars().all()
        return [
            {
                "game_id": r.game_id,
                "pass_comp": r.pass_comp,
                "pass_att": r.pass_att,
                "pass_yds": r.pass_yds,
                "pass_td": r.pass_td,
                "pass_int": r.pass_int,
                "rush_att": r.rush_att,
                "rush_yds": r.rush_yds,
                "rush_td": r.rush_td,
                "receptions": r.receptions,
                "targets": r.targets,
                "rec_yds": r.rec_yds,
                "rec_td": r.rec_td,
                "other_td": r.other_td,
                "tackles_solo": r.tackles_solo,
                "tackles_assist": r.tackles_assist,
                "tackles_total": r.tackles_total,
                "sacks": r.sacks,
                "def_int": r.def_int,
                "passes_defended": r.passes_defended,
            }
            for r in rows_nfl
        ]

    async def get_sync_status(
        self, session: AsyncSession, league: League, provider_name: str
    ) -> SyncStatusSummary:
        last_run = (
            await session.execute(
                select(SyncRunRow)
                .where(SyncRunRow.league_code == league.value)
                .order_by(SyncRunRow.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

        teams_count = (
            await session.execute(
                select(func.count(TeamRow.id)).where(TeamRow.league_code == league.value)
            )
        ).scalar_one()
        players_count = (
            await session.execute(
                select(func.count(PlayerRow.id)).where(PlayerRow.league_code == league.value)
            )
        ).scalar_one()
        games_count = (
            await session.execute(
                select(func.count(GameRow.id)).where(GameRow.league_code == league.value)
            )
        ).scalar_one()
        final_games_count = (
            await session.execute(
                select(func.count(GameRow.id)).where(
                    GameRow.league_code == league.value,
                    GameRow.status == GameStatus.FINAL.value,
                )
            )
        ).scalar_one()
        stat_table = NbaPlayerGameStatRow if league == League.NBA else NflPlayerGameStatRow
        stat_rows_count = (await session.execute(select(func.count(stat_table.game_id)))).scalar_one()
        injuries_count = (
            await session.execute(
                select(func.count(PlayerInjuryRow.player_id)).where(
                    PlayerInjuryRow.league_code == league.value
                )
            )
        ).scalar_one()

        return SyncStatusSummary(
            league=league,
            provider=last_run.provider if last_run else provider_name,
            last_sync_at=last_run.finished_at or last_run.started_at if last_run else None,
            last_status=last_run.status if last_run else None,
            teams_count=teams_count,
            players_count=players_count,
            games_count=games_count,
            final_games_count=final_games_count,
            stat_rows_count=stat_rows_count,
            injuries_count=injuries_count,
        )

    async def get_latest_sync_timestamp(
        self, session: AsyncSession, league: League
    ) -> str | None:
        row = (
            await session.execute(
                select(SyncRunRow)
                .where(
                    SyncRunRow.league_code == league.value,
                    SyncRunRow.status.in_(["SUCCESS", "PARTIAL"]),
                )
                .order_by(SyncRunRow.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return (row.finished_at or row.started_at) if row else None

    # ------------------------------------------------------------------
    # Polite SQLite/SQL HTTP Cache
    # ------------------------------------------------------------------

    @staticmethod
    def make_cache_key(url: str) -> str:
        return hashlib.sha256(url.encode("utf-8")).hexdigest()

    async def get_http_cache(
        self, session: AsyncSession, url: str
    ) -> str | None:
        key = self.make_cache_key(url)
        row = (
            await session.execute(select(HttpCacheRow).where(HttpCacheRow.cache_key == key))
        ).scalar_one_or_none()
        if row is None:
            return None
        if row.expires_at_epoch < time.time():
            return None
        return row.payload_json

    async def set_http_cache(
        self, session: AsyncSession, url: str, payload_json: str, ttl_seconds: int
    ) -> None:
        if ttl_seconds <= 0:
            return
        key = self.make_cache_key(url)
        now = time.time()
        row = (
            await session.execute(select(HttpCacheRow).where(HttpCacheRow.cache_key == key))
        ).scalar_one_or_none()
        if row is None:
            session.add(
                HttpCacheRow(
                    cache_key=key,
                    url=url,
                    payload_json=payload_json,
                    fetched_at_epoch=now,
                    expires_at_epoch=now + ttl_seconds,
                )
            )
        else:
            row.payload_json = payload_json
            row.fetched_at_epoch = now
            row.expires_at_epoch = now + ttl_seconds
        await session.flush()

    # ------------------------------------------------------------------
    # Saved Searches, Watchlists, & Daily Post Schedules
    # ------------------------------------------------------------------

    async def save_search(
        self,
        session: AsyncSession,
        discord_user_id: int,
        guild_id: int | None,
        name: str,
        command_type: str,
        params_json: str,
    ) -> SavedSearchRow:
        row = (
            await session.execute(
                select(SavedSearchRow).where(
                    SavedSearchRow.discord_user_id == discord_user_id,
                    SavedSearchRow.name == name,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = SavedSearchRow(
                discord_user_id=discord_user_id,
                guild_id=guild_id,
                name=name,
                command_type=command_type,
                params_json=params_json,
                created_at=utc_now_iso(),
            )
            session.add(row)
        else:
            row.command_type = command_type
            row.params_json = params_json
            row.guild_id = guild_id
        await session.flush()
        return row

    async def list_saved_searches(
        self, session: AsyncSession, discord_user_id: int
    ) -> list[SavedSearchRow]:
        rows = (
            await session.execute(
                select(SavedSearchRow)
                .where(SavedSearchRow.discord_user_id == discord_user_id)
                .order_by(SavedSearchRow.id.desc())
            )
        ).scalars().all()
        return list(rows)

    async def delete_saved_search(
        self, session: AsyncSession, discord_user_id: int, name: str
    ) -> bool:
        res = await session.execute(
            delete(SavedSearchRow).where(
                SavedSearchRow.discord_user_id == discord_user_id,
                SavedSearchRow.name == name,
            )
        )
        return (cast(CursorResult[Any], res).rowcount or 0) > 0

    async def get_or_create_watchlist(
        self, session: AsyncSession, discord_user_id: int, name: str = "Default"
    ) -> WatchlistRow:
        row = (
            await session.execute(
                select(WatchlistRow).where(
                    WatchlistRow.discord_user_id == discord_user_id,
                    WatchlistRow.name == name,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = WatchlistRow(
                discord_user_id=discord_user_id,
                name=name,
                created_at=utc_now_iso(),
            )
            session.add(row)
            await session.flush()
        return row

    async def add_watchlist_item(
        self,
        session: AsyncSession,
        discord_user_id: int,
        player_id: int,
        stat_code: str | None = None,
        operator: str | None = None,
        threshold: float | None = None,
    ) -> WatchlistItemRow:
        wl = await self.get_or_create_watchlist(session, discord_user_id)
        item = WatchlistItemRow(
            watchlist_id=wl.id,
            player_id=player_id,
            stat_code=stat_code,
            operator=operator,
            threshold=threshold,
            created_at=utc_now_iso(),
        )
        session.add(item)
        await session.flush()
        return item

    async def get_watchlist_items(
        self, session: AsyncSession, discord_user_id: int
    ) -> list[tuple[WatchlistItemRow, PlayerRow, str]]:
        wl = await self.get_or_create_watchlist(session, discord_user_id)
        stmt = (
            select(WatchlistItemRow, PlayerRow, TeamRow.abbreviation)
            .join(PlayerRow, PlayerRow.id == WatchlistItemRow.player_id)
            .outerjoin(TeamRow, TeamRow.id == PlayerRow.team_id)
            .where(WatchlistItemRow.watchlist_id == wl.id)
            .order_by(WatchlistItemRow.id.asc())
        )
        return [(item, player, abbr or "FA") for item, player, abbr in (await session.execute(stmt)).all()]

    async def remove_watchlist_item(
        self, session: AsyncSession, discord_user_id: int, item_id: int
    ) -> bool:
        wl = await self.get_or_create_watchlist(session, discord_user_id)
        res = await session.execute(
            delete(WatchlistItemRow).where(
                WatchlistItemRow.watchlist_id == wl.id,
                WatchlistItemRow.id == item_id,
            )
        )
        return (cast(CursorResult[Any], res).rowcount or 0) > 0

    async def upsert_daily_schedule(
        self,
        session: AsyncSession,
        guild_id: int,
        channel_id: int,
        league: League,
        post_time_et: str,
        config_json: str,
    ) -> DailyPostScheduleRow:
        row = (
            await session.execute(
                select(DailyPostScheduleRow).where(
                    DailyPostScheduleRow.guild_id == guild_id,
                    DailyPostScheduleRow.channel_id == channel_id,
                    DailyPostScheduleRow.league_code == league.value,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = DailyPostScheduleRow(
                guild_id=guild_id,
                channel_id=channel_id,
                league_code=league.value,
                post_time_et=post_time_et,
                config_json=config_json,
                enabled=True,
            )
            session.add(row)
        else:
            row.post_time_et = post_time_et
            row.config_json = config_json
            row.enabled = True
        await session.flush()
        return row

    async def list_daily_schedules(
        self, session: AsyncSession, enabled_only: bool = True
    ) -> list[DailyPostScheduleRow]:
        stmt = select(DailyPostScheduleRow)
        if enabled_only:
            stmt = stmt.where(DailyPostScheduleRow.enabled.is_(True))
        return list((await session.execute(stmt)).scalars().all())

    async def disable_daily_schedule(
        self, session: AsyncSession, guild_id: int, league: League
    ) -> int:
        rows = (
            await session.execute(
                select(DailyPostScheduleRow).where(
                    DailyPostScheduleRow.guild_id == guild_id,
                    DailyPostScheduleRow.league_code == league.value,
                )
            )
        ).scalars().all()
        for r in rows:
            r.enabled = False
        await session.flush()
        return len(rows)
