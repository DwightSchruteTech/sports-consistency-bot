"""Optional free NFL data provider backed by `nflreadpy` (nflverse, MIT / CC-BY 4.0).

Install optional extra `sports-consistency-bot[nflreadpy]` and set `NFL_PROVIDER=nflreadpy`
to use nflverse weekly Parquet datasets with snap-count eligibility merging.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from typing import Any

from consistency_engine.domain.dtos import (
    GameDTO,
    InjuryDTO,
    PlayerDTO,
    PlayerGameLogDTO,
    TeamDTO,
)
from consistency_engine.domain.enums import GameStatus, InjuryStatus, League, SeasonType


def _import_nflreadpy() -> Any:
    try:
        import nflreadpy
        return nflreadpy
    except ImportError as exc:
        raise RuntimeError(
            "nflreadpy is not installed. Install with: uv sync --extra nflreadpy "
            "(or pip install 'sports-consistency-bot[nflreadpy]')."
        ) from exc


def _to_dicts(df: Any) -> list[dict[str, Any]]:
    if hasattr(df, "to_dicts"):
        return list(df.to_dicts())
    if hasattr(df, "to_dict"):
        return list(df.to_dict(orient="records"))
    return list(df)


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or val != val:  # NaN check
        return default
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or val != val:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


class NflreadpyProvider:
    """Optional free NFL provider using nflverse datasets via `nflreadpy`."""

    provider_name = "nflreadpy"
    league = League.NFL

    def __init__(self, nflreadpy_module: Any | None = None) -> None:
        self._mod = nflreadpy_module

    def _nfl(self) -> Any:
        if self._mod is None:
            self._mod = _import_nflreadpy()
        return self._mod

    async def detect_current_season(self) -> int:
        now = datetime.now()
        return now.year if now.month >= 8 else now.year - 1

    async def fetch_teams(self) -> list[TeamDTO]:
        nfl = self._nfl()
        rows = await asyncio.to_thread(lambda: _to_dicts(nfl.load_teams()))
        out: list[TeamDTO] = []
        seen: set[str] = set()
        for r in rows:
            abbr = str(r.get("team_abbr") or "").upper()
            if not abbr or abbr in seen or abbr in {"LA", "LAR"} and "LAR" in seen:
                continue
            seen.add(abbr)
            full_name = str(r.get("team_name") or abbr)
            parts = full_name.rsplit(" ", maxsplit=1)
            city = parts[0] if len(parts) > 1 else ""
            nick = parts[-1]
            out.append(
                TeamDTO(
                    league=League.NFL,
                    provider=self.provider_name,
                    external_id=abbr,
                    abbreviation=abbr,
                    full_name=full_name,
                    city=city,
                    nickname=nick,
                    conference=r.get("team_conf"),
                    division=r.get("team_division"),
                    primary_color=r.get("team_color"),
                    secondary_color=r.get("team_color2"),
                    logo_url=r.get("team_logo_espn"),
                )
            )
        return out

    async def fetch_active_players(self, season: int) -> list[PlayerDTO]:
        nfl = self._nfl()
        rows = await asyncio.to_thread(lambda: _to_dicts(nfl.load_rosters(seasons=[season])))
        out: list[PlayerDTO] = []
        seen: set[str] = set()
        for r in rows:
            pid = str(r.get("gsis_id") or r.get("player_id") or "")
            if not pid or pid in seen:
                continue
            seen.add(pid)
            full_name = str(r.get("full_name") or r.get("player_name") or "").strip()
            if not full_name:
                continue
            team_abbr = str(r.get("team") or "").upper() or None
            out.append(
                PlayerDTO(
                    league=League.NFL,
                    provider=self.provider_name,
                    external_id=pid,
                    team_external_id=team_abbr,
                    team_abbreviation=team_abbr,
                    full_name=full_name,
                    first_name=str(r.get("first_name") or full_name.split(" ")[0]),
                    last_name=str(r.get("last_name") or full_name.split(" ")[-1]),
                    position=r.get("position"),
                    jersey_number=str(r["jersey_number"]) if r.get("jersey_number") else None,
                    is_active=str(r.get("status") or "ACT").upper() in {"ACT", "ACTIVE", "RES"},
                    headshot_url=r.get("headshot_url"),
                )
            )
        return out

    async def fetch_schedule(
        self, start_date: date, end_date: date, season: int | None = None
    ) -> list[GameDTO]:
        nfl = self._nfl()
        target_season = season or await self.detect_current_season()
        rows = await asyncio.to_thread(
            lambda: _to_dicts(nfl.load_schedules(seasons=[target_season]))
        )
        out: list[GameDTO] = []
        for r in rows:
            gdate_str = str(r.get("gameday") or "")[:10]
            if not gdate_str:
                continue
            gdate = date.fromisoformat(gdate_str)
            if gdate < start_date or gdate > end_date:
                continue
            home_score = r.get("home_score")
            away_score = r.get("away_score")
            is_final = home_score is not None and away_score is not None and home_score == home_score
            stype = (
                SeasonType.REG
                if str(r.get("game_type") or "REG").upper() == "REG"
                else SeasonType.POST
            )
            home_abbr = str(r.get("home_team") or "").upper()
            away_abbr = str(r.get("away_team") or "").upper()
            out.append(
                GameDTO(
                    league=League.NFL,
                    provider=self.provider_name,
                    provider_game_id=str(r.get("game_id")),
                    season=target_season,
                    season_type=stype,
                    week=_safe_int(r.get("week"), 1),
                    game_date=gdate_str,
                    home_team_external_id=home_abbr,
                    away_team_external_id=away_abbr,
                    home_team_abbr=home_abbr,
                    away_team_abbr=away_abbr,
                    home_score=_safe_int(home_score) if is_final else None,
                    away_score=_safe_int(away_score) if is_final else None,
                    status=GameStatus.FINAL if is_final else GameStatus.SCHEDULED,
                )
            )
        return out

    async def fetch_game_logs(
        self, start_date: date, end_date: date, season: int
    ) -> list[PlayerGameLogDTO]:
        nfl = self._nfl()
        games = await self.fetch_schedule(start_date, end_date, season=season)
        game_by_week_team: dict[tuple[int, str], GameDTO] = {}
        for g in games:
            if g.status != GameStatus.FINAL or g.week is None:
                continue
            if g.home_team_abbr:
                game_by_week_team[(g.week, g.home_team_abbr)] = g
            if g.away_team_abbr:
                game_by_week_team[(g.week, g.away_team_abbr)] = g

        stats_rows, snap_rows = await asyncio.to_thread(
            lambda: (
                _to_dicts(nfl.load_player_stats(seasons=[season])),
                _to_dicts(nfl.load_snap_counts(seasons=[season])),
            )
        )

        # Index snap counts by (week, team, normalized_player_name)
        snaps_by_key: dict[tuple[int, str, str], dict[str, Any]] = {}
        for s in snap_rows:
            wk = _safe_int(s.get("week"))
            tm = str(s.get("team") or "").upper()
            pname = str(s.get("player") or "").strip().lower()
            if wk and tm and pname:
                snaps_by_key[(wk, tm, pname)] = s

        out: list[PlayerGameLogDTO] = []
        for r in stats_rows:
            wk = _safe_int(r.get("week"))
            team_abbr = str(r.get("recent_team") or r.get("team") or "").upper()
            game = game_by_week_team.get((wk, team_abbr))
            if game is None:
                continue
            pid = str(r.get("player_id") or r.get("gsis_id") or "")
            if not pid:
                continue
            pname_key = str(r.get("player_display_name") or r.get("player_name") or "").strip().lower()
            snap = snaps_by_key.get((wk, team_abbr, pname_key), {})
            off_snaps = _safe_int(snap.get("offense_snaps")) if snap else None
            def_snaps = _safe_int(snap.get("defense_snaps")) if snap else None
            st_snaps = _safe_int(snap.get("st_snaps")) if snap else None
            total_snaps = (off_snaps or 0) + (def_snaps or 0) + (st_snaps or 0)
            snap_pct = _safe_float(snap.get("offense_pct")) if snap else None
            if snap and (snap_pct or 0.0) == 0.0:
                snap_pct = _safe_float(snap.get("defense_pct")) or _safe_float(snap.get("st_pct"))

            played = total_snaps > 0 if snap else True
            is_home = team_abbr == game.home_team_abbr
            opp_abbr = game.away_team_abbr if is_home else game.home_team_abbr

            tackles_solo = _safe_int(r.get("def_tackles_solo"))
            tackles_assist = _safe_int(r.get("def_tackles_with_assist"))
            tackles_total = tackles_solo + tackles_assist

            out.append(
                PlayerGameLogDTO(
                    league=League.NFL,
                    provider=self.provider_name,
                    provider_game_id=game.provider_game_id,
                    player_external_id=pid,
                    team_external_id=team_abbr,
                    opponent_external_id=opp_abbr or "",
                    game_date=game.game_date,
                    season=season,
                    season_type=game.season_type,
                    week=wk,
                    is_home=is_home,
                    played=played,
                    offense_snaps=off_snaps,
                    defense_snaps=def_snaps,
                    st_snaps=st_snaps,
                    snap_pct=snap_pct,
                    pass_comp=_safe_int(r.get("completions")),
                    pass_att=_safe_int(r.get("attempts")),
                    pass_yds=_safe_int(r.get("passing_yards")),
                    pass_td=_safe_int(r.get("passing_tds")),
                    pass_int=_safe_int(r.get("passing_interceptions")),
                    rush_att=_safe_int(r.get("carries")),
                    rush_yds=_safe_int(r.get("rushing_yards")),
                    rush_td=_safe_int(r.get("rushing_tds")),
                    receptions=_safe_int(r.get("receptions")),
                    targets=_safe_int(r.get("targets")),
                    rec_yds=_safe_int(r.get("receiving_yards")),
                    rec_td=_safe_int(r.get("receiving_tds")),
                    other_td=_safe_int(r.get("special_teams_tds")),
                    tackles_solo=tackles_solo,
                    tackles_assist=tackles_assist,
                    tackles_total=tackles_total,
                    sacks=_safe_float(r.get("def_sacks")),
                    def_int=_safe_int(r.get("def_interceptions")),
                    passes_defended=_safe_int(r.get("def_pass_defended")),
                )
            )
        return out

    async def fetch_injuries(self) -> list[InjuryDTO]:
        nfl = self._nfl()
        season = await self.detect_current_season()
        try:
            rows = await asyncio.to_thread(lambda: _to_dicts(nfl.load_injuries(seasons=[season])))
        except Exception:
            return []
        out: list[InjuryDTO] = []
        latest_by_player: dict[str, dict[str, Any]] = {}
        for r in rows:
            pid = str(r.get("gsis_id") or "")
            if pid:
                latest_by_player[pid] = r
        for pid, r in latest_by_player.items():
            raw_status = str(r.get("report_status") or "").upper()
            if not raw_status:
                continue
            status = InjuryStatus.QUESTIONABLE
            if "OUT" in raw_status:
                status = InjuryStatus.OUT
            elif "DOUBT" in raw_status:
                status = InjuryStatus.DOUBTFUL
            elif "PROB" in raw_status:
                status = InjuryStatus.PROBABLE
            out.append(
                InjuryDTO(
                    league=League.NFL,
                    provider=self.provider_name,
                    player_external_id=pid,
                    player_name=str(r.get("full_name") or ""),
                    team_abbreviation=str(r.get("team") or "").upper() or None,
                    status=status,
                    detail=r.get("report_primary_injury"),
                    is_reliable=True,
                )
            )
        return out
