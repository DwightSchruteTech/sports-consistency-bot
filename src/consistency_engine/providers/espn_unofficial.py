"""ESPN Unofficial Public JSON Provider (100% Free, No API Key Required).

Uses the same public endpoints powering the ESPN app (`site.api.espn.com` and
`site.web.api.espn.com`) with polite token-bucket rate limiting, retries/backoff,
and SQLite HTTP response caching.

Note: ESPN endpoints are unofficial, undocumented, and may change without notice.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import structlog

from consistency_engine.domain.dtos import (
    GameDTO,
    InjuryDTO,
    PlayerDTO,
    PlayerGameLogDTO,
    TeamDTO,
)
from consistency_engine.domain.enums import GameStatus, InjuryStatus, League, SeasonType
from consistency_engine.providers.base import CachedHttpClient

logger = structlog.get_logger(__name__)

_ET_TZ = ZoneInfo("America/New_York")
_PLAYER_ID_RE = re.compile(r"/id/(\d+)")

_LEAGUE_PATHS: dict[League, tuple[str, str]] = {
    League.NBA: ("basketball", "nba"),
    League.NFL: ("football", "nfl"),
}


def _to_et_date(iso_ts: str | None) -> str:
    if not iso_ts:
        return datetime.now(_ET_TZ).strftime("%Y-%m-%d")
    clean = iso_ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(clean)
    if dt.tzinfo is None:
        return dt.strftime("%Y-%m-%d")
    return dt.astimezone(_ET_TZ).strftime("%Y-%m-%d")


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or val in ("", "--", "-"):
        return default
    try:
        return int(float(str(val).strip()))
    except (ValueError, TypeError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or val in ("", "--", "-"):
        return default
    try:
        return float(str(val).strip())
    except (ValueError, TypeError):
        return default


def _parse_pair(val: Any, sep: str = "-") -> tuple[int, int]:
    if not val or not isinstance(val, str) or sep not in val:
        return 0, 0
    parts = val.split(sep, maxsplit=1)
    return _safe_int(parts[0]), _safe_int(parts[1])


def _parse_minutes_to_seconds(val: Any, did_not_play: bool) -> int:
    if did_not_play or val is None:
        return 0
    s = str(val).strip()
    if not s or s in ("--", "-", "0", "0:00", "00:00"):
        return 0
    if ":" in s:
        parts = s.split(":", maxsplit=1)
        return _safe_int(parts[0]) * 60 + _safe_int(parts[1])
    return _safe_int(s) * 60


def _map_season_type(espn_type: int | None) -> SeasonType:
    if espn_type == 3:
        return SeasonType.POST
    if espn_type == 5:
        return SeasonType.PLAYIN
    return SeasonType.REG


def _map_game_status(status_obj: dict[str, Any] | None) -> GameStatus:
    stype = (status_obj or {}).get("type", {})
    state = stype.get("state", "")
    name = stype.get("name", "")
    if stype.get("completed") or state == "post" or "FINAL" in name:
        return GameStatus.FINAL
    if state == "in":
        return GameStatus.IN_PROGRESS
    if "POSTPONED" in name or "CANCELED" in name:
        return GameStatus.POSTPONED
    return GameStatus.SCHEDULED


def _map_injury_status(raw: str | None) -> InjuryStatus:
    s = (raw or "").strip().upper()
    if "OUT" in s or "INJURED RESERVE" in s or s == "IR":
        return InjuryStatus.OUT
    if "DOUBT" in s:
        return InjuryStatus.DOUBTFUL
    if "QUEST" in s:
        return InjuryStatus.QUESTIONABLE
    if "PROB" in s:
        return InjuryStatus.PROBABLE
    if "DAY" in s:
        return InjuryStatus.DAY_TO_DAY
    return InjuryStatus.QUESTIONABLE


def _extract_athlete_id(athlete_obj: dict[str, Any]) -> str | None:
    if athlete_obj.get("id"):
        return str(athlete_obj["id"])
    for link in athlete_obj.get("links") or []:
        href = link.get("href", "")
        m = _PLAYER_ID_RE.search(href)
        if m:
            return m.group(1)
    return None


class EspnUnofficialProvider:
    """ESPN public JSON provider implementing SportsDataProvider for NBA and NFL."""

    provider_name = "espn"

    def __init__(self, league: League, http_client: CachedHttpClient) -> None:
        self.league = league
        self.http = http_client
        self.sport_slug, self.league_slug = _LEAGUE_PATHS[league]
        self.base_site = (
            f"https://site.api.espn.com/apis/site/v2/sports/{self.sport_slug}/{self.league_slug}"
        )
        self.base_web = (
            f"https://site.web.api.espn.com/apis/common/v3/sports/{self.sport_slug}/{self.league_slug}"
        )

    async def detect_current_season(self) -> int:
        data = await self.http.get_json(f"{self.base_site}/scoreboard", ttl_seconds=1800)
        season_year = (data.get("season") or {}).get("year")
        if season_year:
            # ESPN uses the ending calendar year for NBA (e.g. 2025-26 -> 2026);
            # normalize NBA to season start year convention (2025) if NBA
            year = int(season_year)
            return year - 1 if self.league == League.NBA else year
        now = datetime.now(_ET_TZ)
        if self.league == League.NBA:
            return now.year if now.month >= 10 else now.year - 1
        return now.year if now.month >= 8 else now.year - 1

    async def fetch_teams(self) -> list[TeamDTO]:
        data = await self.http.get_json(
            f"{self.base_site}/teams", params={"limit": 100}, ttl_seconds=86400
        )
        teams_raw = (
            data.get("sports", [{}])[0]
            .get("leagues", [{}])[0]
            .get("teams", [])
        )
        out: list[TeamDTO] = []
        for entry in teams_raw:
            t = entry.get("team", {})
            logos = t.get("logos") or []
            out.append(
                TeamDTO(
                    league=self.league,
                    provider=self.provider_name,
                    external_id=str(t["id"]),
                    abbreviation=str(t["abbreviation"]).upper(),
                    full_name=str(t.get("displayName") or t.get("name") or t["abbreviation"]),
                    city=str(t.get("location") or ""),
                    nickname=str(t.get("name") or t.get("shortDisplayName") or ""),
                    primary_color=f"#{t['color']}" if t.get("color") else None,
                    secondary_color=f"#{t['alternateColor']}" if t.get("alternateColor") else None,
                    logo_url=logos[0].get("href") if logos else None,
                )
            )
        return out

    async def fetch_active_players(self, season: int) -> list[PlayerDTO]:
        teams = await self.fetch_teams()
        players: list[PlayerDTO] = []
        seen_ids: set[str] = set()

        for team in teams:
            try:
                data = await self.http.get_json(
                    f"{self.base_site}/teams/{team.external_id}/roster",
                    ttl_seconds=21600,
                )
            except Exception as exc:
                logger.warning(
                    "espn_roster_fetch_failed",
                    league=self.league.value,
                    team=team.abbreviation,
                    error=str(exc),
                )
                continue

            raw_athletes = data.get("athletes") or []
            flat_athletes: list[dict[str, Any]] = []
            for item in raw_athletes:
                # NBA returns flat list of athletes; NFL returns grouped {position, items: [...]}
                if "items" in item and isinstance(item["items"], list):
                    flat_athletes.extend(item["items"])
                else:
                    flat_athletes.append(item)

            for ath in flat_athletes:
                aid = str(ath.get("id") or "")
                if not aid or aid in seen_ids:
                    continue
                seen_ids.add(aid)
                pos_obj = ath.get("position") or {}
                pos_abbr = pos_obj.get("abbreviation") if isinstance(pos_obj, dict) else None
                status_obj = ath.get("status") or {}
                is_active = (
                    status_obj.get("type", "active").lower() == "active"
                    if isinstance(status_obj, dict)
                    else True
                )
                headshot = (ath.get("headshot") or {}).get("href")
                full_name = str(ath.get("fullName") or ath.get("displayName") or "")
                if not full_name:
                    continue
                players.append(
                    PlayerDTO(
                        league=self.league,
                        provider=self.provider_name,
                        external_id=aid,
                        team_external_id=team.external_id,
                        team_abbreviation=team.abbreviation,
                        full_name=full_name,
                        first_name=str(ath.get("firstName") or full_name.split(" ")[0]),
                        last_name=str(ath.get("lastName") or full_name.split(" ")[-1]),
                        position=pos_abbr,
                        jersey_number=str(ath["jersey"]) if ath.get("jersey") else None,
                        is_active=is_active,
                        headshot_url=headshot,
                    )
                )
        return players

    async def fetch_schedule(
        self, start_date: date, end_date: date, season: int | None = None
    ) -> list[GameDTO]:
        games: list[GameDTO] = []
        seen_ids: set[str] = set()
        today_et = datetime.now(_ET_TZ).date()

        cur = start_date
        while cur <= end_date:
            date_param = cur.strftime("%Y%m%d")
            # Cache completed past dates longer than today/future dates
            ttl = 86400 if cur < today_et - timedelta(days=2) else 300
            data = await self.http.get_json(
                f"{self.base_site}/scoreboard",
                params={"dates": date_param, "limit": 100},
                ttl_seconds=ttl,
            )
            for ev in data.get("events") or []:
                gid = str(ev.get("id") or "")
                if not gid or gid in seen_ids:
                    continue
                comps = ev.get("competitions") or []
                if not comps:
                    continue
                comp = comps[0]
                competitors = comp.get("competitors") or []
                home = next((c for c in competitors if c.get("homeAway") == "home"), None)
                away = next((c for c in competitors if c.get("homeAway") == "away"), None)
                if not home or not away:
                    continue

                seen_ids.add(gid)
                ev_season_year = int((ev.get("season") or {}).get("year") or cur.year)
                # Normalize NBA season start year
                norm_season = (
                    ev_season_year - 1 if self.league == League.NBA else ev_season_year
                )
                if season is not None and norm_season != season:
                    # Keep requested season only when specified and mismatched by >1
                    pass

                ev_season_type = _map_season_type((ev.get("season") or {}).get("type"))
                week_num = (ev.get("week") or {}).get("number")
                status = _map_game_status(ev.get("status") or comp.get("status"))
                game_date = _to_et_date(ev.get("date"))

                home_team = home.get("team") or {}
                away_team = away.get("team") or {}
                games.append(
                    GameDTO(
                        league=self.league,
                        provider=self.provider_name,
                        provider_game_id=gid,
                        season=norm_season,
                        season_type=ev_season_type,
                        week=int(week_num) if week_num is not None else None,
                        game_date=game_date,
                        tipoff_utc=ev.get("date"),
                        home_team_external_id=str(home_team.get("id") or ""),
                        away_team_external_id=str(away_team.get("id") or ""),
                        home_team_abbr=str(home_team.get("abbreviation") or "").upper(),
                        away_team_abbr=str(away_team.get("abbreviation") or "").upper(),
                        home_score=_safe_int(home.get("score")) if status == GameStatus.FINAL else None,
                        away_score=_safe_int(away.get("score")) if status == GameStatus.FINAL else None,
                        status=status,
                    )
                )
            cur += timedelta(days=1)

        return games

    async def fetch_game_logs(
        self, start_date: date, end_date: date, season: int
    ) -> list[PlayerGameLogDTO]:
        games = await self.fetch_schedule(start_date, end_date, season=season)
        final_games = [g for g in games if g.status == GameStatus.FINAL]
        logs: list[PlayerGameLogDTO] = []

        for game in final_games:
            try:
                summary = await self.http.get_json(
                    f"{self.base_site}/summary",
                    params={"event": game.provider_game_id},
                    ttl_seconds=604800,  # Final game box scores are immutable for 7 days
                )
            except Exception as exc:
                logger.warning(
                    "espn_summary_fetch_failed",
                    league=self.league.value,
                    game_id=game.provider_game_id,
                    error=str(exc),
                )
                continue

            if self.league == League.NBA:
                logs.extend(self._parse_nba_boxscore(game, summary))
            else:
                logs.extend(self._parse_nfl_boxscore(game, summary))

        return logs

    def _parse_nba_boxscore(
        self, game: GameDTO, summary: dict[str, Any]
    ) -> list[PlayerGameLogDTO]:
        out: list[PlayerGameLogDTO] = []
        bs_players = (summary.get("boxscore") or {}).get("players") or []
        for team_block in bs_players:
            team_info = team_block.get("team") or {}
            team_ext_id = str(team_info.get("id") or "")
            is_home = team_ext_id == game.home_team_external_id
            opp_ext_id = (
                game.away_team_external_id if is_home else game.home_team_external_id
            )
            stats_groups = team_block.get("statistics") or []
            if not stats_groups:
                continue
            grp = stats_groups[0]
            names = [str(n).upper() for n in (grp.get("names") or grp.get("labels") or [])]
            idx = {name: i for i, name in enumerate(names)}

            for ath_entry in grp.get("athletes") or []:
                ath = ath_entry.get("athlete") or {}
                pid = str(ath.get("id") or "")
                if not pid:
                    continue
                did_not_play = bool(ath_entry.get("didNotPlay"))
                reason = ath_entry.get("reason")
                vals = ath_entry.get("stats") or []

                def _col(
                    key: str,
                    _idx: dict[str, int] = idx,
                    _vals: list[Any] = vals,
                ) -> str | None:
                    pos = _idx.get(key)
                    if pos is None or pos >= len(_vals):
                        return None
                    return str(_vals[pos])

                seconds = _parse_minutes_to_seconds(_col("MIN"), did_not_play)
                played = (not did_not_play) and seconds > 0
                fgm, fga = _parse_pair(_col("FG"))
                fg3m, fg3a = _parse_pair(_col("3PT"))
                ftm, fta = _parse_pair(_col("FT"))
                plus_minus_raw = _col("+/-")

                out.append(
                    PlayerGameLogDTO(
                        league=League.NBA,
                        provider=self.provider_name,
                        provider_game_id=game.provider_game_id,
                        player_external_id=pid,
                        player_full_name=ath.get("displayName") or ath.get("shortName"),
                        player_position=(ath.get("position") or {}).get("abbreviation") if isinstance(ath.get("position"), dict) else None,
                        team_external_id=team_ext_id,
                        opponent_external_id=opp_ext_id,
                        game_date=game.game_date,
                        season=game.season,
                        season_type=game.season_type,
                        is_home=is_home,
                        played=played,
                        dnp_reason=str(reason) if (not played and reason) else None,
                        seconds_played=seconds,
                        pts=_safe_int(_col("PTS")) if played else 0,
                        reb=_safe_int(_col("REB")) if played else 0,
                        oreb=_safe_int(_col("OREB")) if played else 0,
                        dreb=_safe_int(_col("DREB")) if played else 0,
                        ast=_safe_int(_col("AST")) if played else 0,
                        stl=_safe_int(_col("STL")) if played else 0,
                        blk=_safe_int(_col("BLK")) if played else 0,
                        tov=_safe_int(_col("TO")) if played else 0,
                        fgm=fgm if played else 0,
                        fga=fga if played else 0,
                        fg3m=fg3m if played else 0,
                        fg3a=fg3a if played else 0,
                        ftm=ftm if played else 0,
                        fta=fta if played else 0,
                        pf=_safe_int(_col("PF")) if played else 0,
                        plus_minus=_safe_int(plus_minus_raw) if (played and plus_minus_raw) else None,
                    )
                )
        return out

    def _parse_nfl_boxscore(
        self, game: GameDTO, summary: dict[str, Any]
    ) -> list[PlayerGameLogDTO]:
        merged: dict[str, PlayerGameLogDTO] = {}
        bs_players = (summary.get("boxscore") or {}).get("players") or []

        for team_block in bs_players:
            team_info = team_block.get("team") or {}
            team_ext_id = str(team_info.get("id") or "")
            is_home = team_ext_id == game.home_team_external_id
            opp_ext_id = (
                game.away_team_external_id if is_home else game.home_team_external_id
            )

            for grp in team_block.get("statistics") or []:
                grp_name = str(grp.get("name") or "").lower()
                keys = [str(k) for k in (grp.get("keys") or grp.get("labels") or [])]
                idx = {k: i for i, k in enumerate(keys)}

                for ath_entry in grp.get("athletes") or []:
                    ath = ath_entry.get("athlete") or {}
                    pid = str(ath.get("id") or "")
                    if not pid:
                        continue
                    vals = ath_entry.get("stats") or []

                    def _val(
                        key: str,
                        _idx: dict[str, int] = idx,
                        _vals: list[Any] = vals,
                    ) -> str | None:
                        pos = _idx.get(key)
                        if pos is None or pos >= len(_vals):
                            return None
                        return str(_vals[pos])

                    dto = merged.get(pid)
                    if dto is None:
                        dto = PlayerGameLogDTO(
                            league=League.NFL,
                            provider=self.provider_name,
                            provider_game_id=game.provider_game_id,
                            player_external_id=pid,
                            player_full_name=ath.get("displayName") or ath.get("shortName"),
                            player_position=(ath.get("position") or {}).get("abbreviation") if isinstance(ath.get("position"), dict) else None,
                            team_external_id=team_ext_id,
                            opponent_external_id=opp_ext_id,
                            game_date=game.game_date,
                            season=game.season,
                            season_type=game.season_type,
                            week=game.week or 1,
                            is_home=is_home,
                            played=True,
                        )
                        merged[pid] = dto

                    if grp_name == "passing":
                        comp, att = _parse_pair(_val("completions/passingAttempts"), sep="/")
                        dto.pass_comp = comp
                        dto.pass_att = att
                        dto.pass_yds = _safe_int(_val("passingYards"))
                        dto.pass_td = _safe_int(_val("passingTouchdowns"))
                        dto.pass_int = _safe_int(_val("interceptions"))
                    elif grp_name == "rushing":
                        dto.rush_att = _safe_int(_val("rushingAttempts"))
                        dto.rush_yds = _safe_int(_val("rushingYards"))
                        dto.rush_td = _safe_int(_val("rushingTouchdowns"))
                    elif grp_name == "receiving":
                        dto.receptions = _safe_int(_val("receptions"))
                        dto.rec_yds = _safe_int(_val("receivingYards"))
                        dto.rec_td = _safe_int(_val("receivingTouchdowns"))
                        dto.targets = _safe_int(_val("receivingTargets"))
                    elif grp_name == "defensive":
                        tot = _safe_int(_val("totalTackles"))
                        solo = _safe_int(_val("soloTackles"))
                        dto.tackles_total = tot
                        dto.tackles_solo = solo
                        dto.tackles_assist = max(0, tot - solo)
                        dto.sacks = _safe_float(_val("sacks"))
                        dto.passes_defended = _safe_int(_val("passesDefended"))
                        dto.other_td += _safe_int(_val("defensiveTouchdowns"))
                    elif grp_name == "interceptions":
                        dto.def_int = _safe_int(_val("interceptions"))
                        dto.other_td += _safe_int(_val("interceptionTouchdowns"))
                    elif grp_name == "kickreturns":
                        dto.other_td += _safe_int(_val("kickReturnTouchdowns"))
                    elif grp_name == "puntreturns":
                        dto.other_td += _safe_int(_val("puntReturnTouchdowns"))

        return list(merged.values())

    async def fetch_injuries(self) -> list[InjuryDTO]:
        data = await self.http.get_json(f"{self.base_site}/injuries", ttl_seconds=900)
        teams = await self.fetch_teams()
        team_name_to_abbr = {t.full_name.lower(): t.abbreviation for t in teams}
        team_id_to_abbr = {t.external_id: t.abbreviation for t in teams}

        out: list[InjuryDTO] = []
        for team_block in data.get("injuries") or []:
            tid = str(team_block.get("id") or "")
            tname = str(team_block.get("displayName") or "").lower()
            team_abbr = team_id_to_abbr.get(tid) or team_name_to_abbr.get(tname)

            for item in team_block.get("injuries") or []:
                ath = item.get("athlete") or {}
                pname = str(ath.get("displayName") or "").strip()
                if not pname:
                    continue
                ext_id = _extract_athlete_id(ath)
                status = _map_injury_status(item.get("status"))
                detail = item.get("shortComment") or item.get("longComment")
                if detail and len(detail) > 140:
                    detail = detail[:137] + "..."
                out.append(
                    InjuryDTO(
                        league=self.league,
                        provider=self.provider_name,
                        player_external_id=ext_id,
                        player_name=pname,
                        team_abbreviation=team_abbr,
                        status=status,
                        detail=detail,
                        is_reliable=True,
                    )
                )
        return out

    async def search_players_live(self, query: str, limit: int = 10) -> list[dict[str, str]]:
        """Optional live ESPN player search endpoint (site.web.api.espn.com)."""
        data = await self.http.get_json(
            "https://site.web.api.espn.com/apis/common/v3/search",
            params={"query": query, "limit": limit, "type": "player"},
            ttl_seconds=3600,
        )
        out: list[dict[str, str]] = []
        for item in data.get("items") or []:
            if str(item.get("league") or "").lower() != self.league_slug:
                continue
            out.append(
                {
                    "id": str(item.get("id") or ""),
                    "name": str(item.get("displayName") or ""),
                }
            )
        return out
