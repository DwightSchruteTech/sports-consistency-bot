"""Normalized Data Transfer Objects (DTOs) produced by SportsDataProvider adapters."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from consistency_engine.domain.enums import GameStatus, InjuryStatus, League, SeasonType


class TeamDTO(BaseModel):
    league: League
    provider: str
    external_id: str
    abbreviation: str
    full_name: str
    city: str
    nickname: str
    conference: str | None = None
    division: str | None = None
    primary_color: str | None = None
    secondary_color: str | None = None
    logo_url: str | None = None


class PlayerDTO(BaseModel):
    league: League
    provider: str
    external_id: str
    team_external_id: str | None = None
    team_abbreviation: str | None = None
    full_name: str
    first_name: str
    last_name: str
    position: str | None = None
    position_group: str | None = None
    jersey_number: str | None = None
    is_active: bool = True
    headshot_url: str | None = None


class GameDTO(BaseModel):
    league: League
    provider: str
    provider_game_id: str
    season: int
    season_type: SeasonType = SeasonType.REG
    week: int | None = None
    game_date: str  # YYYY-MM-DD (league schedule date ET)
    tipoff_utc: str | None = None
    home_team_external_id: str
    away_team_external_id: str
    home_team_abbr: str | None = None
    away_team_abbr: str | None = None
    home_score: int | None = None
    away_score: int | None = None
    status: GameStatus = GameStatus.SCHEDULED


class PlayerGameLogDTO(BaseModel):
    league: League
    provider: str
    provider_game_id: str
    player_external_id: str
    player_full_name: str | None = None
    player_position: str | None = None
    team_external_id: str
    opponent_external_id: str
    game_date: str
    season: int
    season_type: SeasonType = SeasonType.REG
    week: int | None = None
    is_home: bool
    played: bool
    dnp_reason: str | None = None

    # NBA fields
    seconds_played: int = 0
    pts: int = 0
    reb: int = 0
    oreb: int = 0
    dreb: int = 0
    ast: int = 0
    stl: int = 0
    blk: int = 0
    tov: int = 0
    fgm: int = 0
    fga: int = 0
    fg3m: int = 0
    fg3a: int = 0
    ftm: int = 0
    fta: int = 0
    pf: int = 0
    plus_minus: int | None = None

    # NFL fields
    offense_snaps: int | None = None
    defense_snaps: int | None = None
    st_snaps: int | None = None
    snap_pct: float | None = None
    pass_comp: int = 0
    pass_att: int = 0
    pass_yds: int = 0
    pass_td: int = 0
    pass_int: int = 0
    rush_att: int = 0
    rush_yds: int = 0
    rush_td: int = 0
    receptions: int = 0
    targets: int = 0
    rec_yds: int = 0
    rec_td: int = 0
    other_td: int = 0
    tackles_solo: int = 0
    tackles_assist: int = 0
    tackles_total: int = 0
    sacks: float = 0.0
    def_int: int = 0
    passes_defended: int = 0


class InjuryDTO(BaseModel):
    league: League
    provider: str
    player_external_id: str | None = None
    player_name: str
    team_abbreviation: str | None = None
    status: InjuryStatus
    detail: str | None = None
    reported_at: datetime = Field(default_factory=datetime.utcnow)
    is_reliable: bool = True
