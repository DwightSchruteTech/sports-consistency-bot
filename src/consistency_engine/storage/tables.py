"""SQLAlchemy 2.0 ORM models compatible with both SQLite 3.38+ and PostgreSQL 16+."""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class LeagueRow(Base):
    __tablename__ = "leagues"

    league_code: Mapped[str] = mapped_column(String(16), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    sport: Mapped[str] = mapped_column(String(32), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class TeamRow(Base):
    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("league_code", "abbreviation", name="uq_teams_league_abbr"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    league_code: Mapped[str] = mapped_column(
        String(16), ForeignKey("leagues.league_code"), nullable=False
    )
    abbreviation: Mapped[str] = mapped_column(String(16), nullable=False)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    nickname: Mapped[str] = mapped_column(String(64), nullable=False)
    conference: Mapped[str | None] = mapped_column(String(32), nullable=True)
    division: Mapped[str | None] = mapped_column(String(32), nullable=True)
    primary_color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    secondary_color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    logo_key: Mapped[str | None] = mapped_column(String(64), nullable=True)


class PlayerRow(Base):
    __tablename__ = "players"
    __table_args__ = (
        Index("idx_players_league_norm_name", "league_code", "normalized_name"),
        Index("idx_players_team_active", "team_id", "is_active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    league_code: Mapped[str] = mapped_column(
        String(16), ForeignKey("leagues.league_code"), nullable=False
    )
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(128), nullable=False)
    first_name: Mapped[str] = mapped_column(String(64), nullable=False)
    last_name: Mapped[str] = mapped_column(String(64), nullable=False)
    team_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("teams.id"), nullable=True)
    position: Mapped[str | None] = mapped_column(String(16), nullable=True)
    position_group: Mapped[str | None] = mapped_column(String(16), nullable=True)
    jersey_number: Mapped[str | None] = mapped_column(String(8), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    headshot_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class PlayerExternalIdRow(Base):
    __tablename__ = "player_external_ids"
    __table_args__ = (UniqueConstraint("player_id", "provider", name="uq_player_ext_provider"),)

    league_code: Mapped[str] = mapped_column(
        String(16), ForeignKey("leagues.league_code"), primary_key=True
    )
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    player_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("players.id", ondelete="CASCADE"), nullable=False
    )


class TeamExternalIdRow(Base):
    __tablename__ = "team_external_ids"
    __table_args__ = (UniqueConstraint("team_id", "provider", name="uq_team_ext_provider"),)

    league_code: Mapped[str] = mapped_column(
        String(16), ForeignKey("leagues.league_code"), primary_key=True
    )
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    team_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("teams.id", ondelete="CASCADE"), nullable=False
    )


class GameRow(Base):
    __tablename__ = "games"
    __table_args__ = (
        UniqueConstraint("league_code", "provider", "provider_game_id", name="uq_games_provider"),
        Index("idx_games_league_date", "league_code", "game_date"),
        Index("idx_games_league_season_status", "league_code", "season", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    league_code: Mapped[str] = mapped_column(
        String(16), ForeignKey("leagues.league_code"), nullable=False
    )
    season: Mapped[int] = mapped_column(Integer, nullable=False)
    season_type: Mapped[str] = mapped_column(String(16), nullable=False)
    week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    game_date: Mapped[str] = mapped_column(String(16), nullable=False)
    tipoff_utc: Mapped[str | None] = mapped_column(String(64), nullable=True)
    home_team_id: Mapped[int] = mapped_column(Integer, ForeignKey("teams.id"), nullable=False)
    away_team_id: Mapped[int] = mapped_column(Integer, ForeignKey("teams.id"), nullable=False)
    home_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_game_id: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class NbaPlayerGameStatRow(Base):
    __tablename__ = "nba_player_game_stats"
    __table_args__ = (
        Index("idx_nba_stats_player_date", "player_id", "played", "game_date"),
        Index("idx_nba_stats_season_date", "season", "season_type", "played", "game_date"),
        Index("idx_nba_stats_player_opp", "player_id", "opponent_id", "played"),
    )

    game_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("games.id", ondelete="CASCADE"), primary_key=True
    )
    player_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("players.id", ondelete="CASCADE"), primary_key=True
    )
    team_id: Mapped[int] = mapped_column(Integer, ForeignKey("teams.id"), nullable=False)
    opponent_id: Mapped[int] = mapped_column(Integer, ForeignKey("teams.id"), nullable=False)
    game_date: Mapped[str] = mapped_column(String(16), nullable=False)
    season: Mapped[int] = mapped_column(Integer, nullable=False)
    season_type: Mapped[str] = mapped_column(String(16), nullable=False)
    is_home: Mapped[bool] = mapped_column(Boolean, nullable=False)
    played: Mapped[bool] = mapped_column(Boolean, nullable=False)
    dnp_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    seconds_played: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    oreb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dreb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ast: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stl: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blk: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tov: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fgm: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fga: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fg3m: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fg3a: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ftm: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fta: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pf: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    plus_minus: Mapped[int | None] = mapped_column(Integer, nullable=True)


class NflPlayerGameStatRow(Base):
    __tablename__ = "nfl_player_game_stats"
    __table_args__ = (
        Index("idx_nfl_stats_player_date", "player_id", "played", "game_date"),
        Index("idx_nfl_stats_season_week", "season", "season_type", "week", "played"),
    )

    game_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("games.id", ondelete="CASCADE"), primary_key=True
    )
    player_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("players.id", ondelete="CASCADE"), primary_key=True
    )
    team_id: Mapped[int] = mapped_column(Integer, ForeignKey("teams.id"), nullable=False)
    opponent_id: Mapped[int] = mapped_column(Integer, ForeignKey("teams.id"), nullable=False)
    game_date: Mapped[str] = mapped_column(String(16), nullable=False)
    season: Mapped[int] = mapped_column(Integer, nullable=False)
    season_type: Mapped[str] = mapped_column(String(16), nullable=False)
    week: Mapped[int] = mapped_column(Integer, nullable=False)
    is_home: Mapped[bool] = mapped_column(Boolean, nullable=False)
    played: Mapped[bool] = mapped_column(Boolean, nullable=False)
    offense_snaps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    defense_snaps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    st_snaps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snap_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    pass_comp: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pass_att: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pass_yds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pass_td: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pass_int: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rush_att: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rush_yds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rush_td: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    receptions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    targets: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rec_yds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rec_td: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    other_td: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tackles_solo: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tackles_assist: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tackles_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sacks: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    def_int: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passes_defended: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class PlayerInjuryRow(Base):
    __tablename__ = "player_injuries"

    player_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("players.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    league_code: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    reported_at: Mapped[str] = mapped_column(String(64), nullable=False)
    is_reliable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SyncRunRow(Base):
    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    league_code: Mapped[str] = mapped_column(String(16), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[str] = mapped_column(String(64), nullable=False)
    finished_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    rows_upserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class HttpCacheRow(Base):
    """Polite SQLite/SQL HTTP response cache to avoid hammering free upstream APIs."""

    __tablename__ = "http_cache"

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    fetched_at_epoch: Mapped[float] = mapped_column(Float, nullable=False)
    expires_at_epoch: Mapped[float] = mapped_column(Float, nullable=False)


class SavedSearchRow(Base):
    __tablename__ = "saved_searches"
    __table_args__ = (UniqueConstraint("discord_user_id", "name", name="uq_saved_user_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discord_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    guild_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    command_type: Mapped[str] = mapped_column(String(32), nullable=False)
    params_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)


class WatchlistRow(Base):
    __tablename__ = "watchlists"
    __table_args__ = (UniqueConstraint("discord_user_id", "name", name="uq_watchlist_user_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discord_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False, default="Default")
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)


class WatchlistItemRow(Base):
    __tablename__ = "watchlist_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    watchlist_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("watchlists.id", ondelete="CASCADE"), nullable=False
    )
    player_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("players.id", ondelete="CASCADE"), nullable=False
    )
    stat_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    operator: Mapped[str | None] = mapped_column(String(16), nullable=True)
    threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)


class DailyPostScheduleRow(Base):
    __tablename__ = "daily_post_schedules"
    __table_args__ = (
        UniqueConstraint("guild_id", "channel_id", "league_code", name="uq_daily_guild_chan_lg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    channel_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    league_code: Mapped[str] = mapped_column(String(16), nullable=False)
    post_time_et: Mapped[str] = mapped_column(String(16), nullable=False)
    config_json: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
