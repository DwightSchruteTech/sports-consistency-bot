"""Query and Result Pydantic models for the core analytics & graphics layers."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from consistency_engine.domain.enums import (
    DiscoveryMode,
    InjuryStatus,
    League,
    LocationFilter,
    Operator,
    SeasonType,
    SortBy,
    StatCategoryFilter,
    StreakPriority,
)


class GameLogEntry(BaseModel):
    game_id: int
    game_date: str
    season: int
    season_type: SeasonType
    week: int | None = None
    opponent_abbr: str
    is_home: bool
    team_score: int | None = None
    opponent_score: int | None = None
    won: bool | None = None
    minutes: float | None = None
    snap_pct: float | None = None
    value: float
    hit: bool
    exact_line_hit: bool = False
    dnp_reason: str | None = None


class SplitSummary(BaseModel):
    label: str
    games: int
    hits: int
    hit_rate: float | None
    mean: float | None
    exact_line_hits: int = 0


class PlayerQuery(BaseModel):
    league: League
    player_id: int | None = None
    player_name: str | None = None
    stat_code: str
    threshold: float
    operator: Operator = Operator.AT_LEAST
    last_n: int | None = None
    location: LocationFilter = LocationFilter.ALL
    opponent_abbr: str | None = None
    season: int | None = None
    include_postseason: bool = False
    min_hit_rate: float | None = None


class PlayerEvaluationResult(BaseModel):
    league: League
    player_id: int
    player_name: str
    team_abbr: str
    team_name: str
    position: str | None = None
    injury_status: InjuryStatus | None = None
    injury_detail: str | None = None
    stat_code: str
    stat_label: str
    threshold: float
    operator: Operator
    condition_text: str
    window_label: str

    eligible_games: int
    dnp_games_excluded: int = 0
    hits: int
    misses: int
    exact_line_hits: int = 0
    hit_rate: float
    passes_min_hit_rate: bool | None = None
    low_sample: bool = False

    mean: float
    median: float
    std_dev: float | None = None
    min_val: float
    max_val: float
    current_streak: int
    current_miss_streak: int = 0
    longest_streak: int
    avg_minutes: float | None = None
    avg_snap_pct: float | None = None

    splits: list[SplitSummary] = Field(default_factory=list)
    games: list[GameLogEntry] = Field(default_factory=list)  # Ordered newest-first
    data_updated_at: str | None = None
    data_source: str = "ESPN Public JSON"
    warnings: list[str] = Field(default_factory=list)


class ScannerQuery(BaseModel):
    league: League
    stat_code: str
    threshold: float
    operator: Operator = Operator.AT_LEAST
    last_n: int = 10
    min_hit_rate: float = 80.0
    target_date: str | None = None  # YYYY-MM-DD or None for today/current slate
    min_minutes: float = 20.0
    min_snap_pct: float = 0.35
    position: str | None = None
    team_abbr: str | None = None
    hide_questionable: bool = False
    hide_out: bool = True
    sort_by: SortBy = SortBy.HIT_RATE
    max_results: int = 20
    season: int | None = None


class ScannerRow(BaseModel):
    player_id: int
    player_name: str
    team_abbr: str
    opponent_abbr: str
    is_home: bool
    position: str | None = None
    injury_status: InjuryStatus | None = None
    injury_detail: str | None = None
    eligible_games: int
    hits: int
    exact_line_hits: int = 0
    hit_rate: float
    mean: float
    min_val: float
    max_val: float
    current_streak: int
    margin: float  # mean - threshold (or threshold - mean for under)
    avg_minutes: float | None = None
    avg_snap_pct: float | None = None


class ScannerResult(BaseModel):
    league: League
    stat_code: str
    stat_label: str
    threshold: float
    operator: Operator
    condition_text: str
    target_date: str
    last_n: int
    min_hit_rate: float
    slate_games_count: int
    total_candidates_scanned: int
    rows: list[ScannerRow] = Field(default_factory=list)
    data_updated_at: str | None = None
    data_source: str = "ESPN Public JSON"
    warnings: list[str] = Field(default_factory=list)


class ConsistencyQuery(BaseModel):
    league: League
    mode: DiscoveryMode = DiscoveryMode.FIXED_WINDOW
    last_n: int | None = None
    min_streak: int | None = None
    min_hit_rate: float = 100.0
    stat_category: StatCategoryFilter = StatCategoryFilter.ALL_CORE
    target_date: str | None = None
    max_rows: int = 15
    max_per_player: int = 2
    min_minutes: float = 20.0
    min_snap_pct: float = 0.35
    streak_priority: StreakPriority = StreakPriority.HIGHEST_THRESHOLD
    hide_questionable: bool = False
    season: int | None = None


class ConsistencyHitRow(BaseModel):
    player_id: int
    player_name: str
    team_abbr: str
    opponent_abbr: str
    is_home: bool
    position: str | None = None
    injury_status: InjuryStatus | None = None
    stat_code: str
    stat_label: str
    threshold: float
    condition_text: str
    hits: int
    games: int
    exact_line_hits: int = 0
    hit_rate: float
    streak: int
    mean: float
    min_val: float
    avg_minutes: float | None = None
    avg_snap_pct: float | None = None
    rarity_score: float = 0.0


class ConsistencyResult(BaseModel):
    league: League
    mode: DiscoveryMode
    target_date: str
    window_description: str
    slate_games_count: int
    rows: list[ConsistencyHitRow] = Field(default_factory=list)
    data_updated_at: str | None = None
    data_source: str = "ESPN Public JSON"
    warnings: list[str] = Field(default_factory=list)


class LadderQuery(BaseModel):
    league: League
    player_id: int | None = None
    player_name: str | None = None
    stat_code: str
    last_n: int | None = None
    operator: Operator = Operator.AT_LEAST
    location: LocationFilter = LocationFilter.ALL
    thresholds: list[float] | None = None
    season: int | None = None


class LadderStep(BaseModel):
    threshold: float
    condition_text: str
    hits: int
    games: int
    exact_line_hits: int = 0
    hit_rate: float
    current_streak: int


class LadderResult(BaseModel):
    league: League
    player_id: int
    player_name: str
    team_abbr: str
    team_name: str
    position: str | None = None
    injury_status: InjuryStatus | None = None
    stat_code: str
    stat_label: str
    operator: Operator
    window_label: str
    eligible_games: int
    mean: float
    median: float
    min_val: float
    max_val: float
    steps: list[LadderStep] = Field(default_factory=list)
    data_updated_at: str | None = None
    data_source: str = "ESPN Public JSON"
    warnings: list[str] = Field(default_factory=list)


class StreakQuery(BaseModel):
    league: League
    stat_code: str | None = None
    threshold: float | None = None
    operator: Operator = Operator.AT_LEAST
    min_streak: int = 5
    cold: bool = False  # If True, tracks active miss streaks instead of hit streaks
    slate_only: bool = True
    target_date: str | None = None
    min_minutes: float = 20.0
    max_results: int = 20
    season: int | None = None


class StreakRow(BaseModel):
    player_id: int
    player_name: str
    team_abbr: str
    opponent_abbr: str | None = None
    position: str | None = None
    injury_status: InjuryStatus | None = None
    stat_code: str
    condition_text: str
    streak: int
    season_hits: int
    season_games: int
    season_hit_rate: float
    mean: float
    is_cold: bool = False


class StreakResult(BaseModel):
    league: League
    target_date: str
    cold: bool
    rows: list[StreakRow] = Field(default_factory=list)
    data_updated_at: str | None = None
    warnings: list[str] = Field(default_factory=list)


class CompareQuery(BaseModel):
    league: League
    player_names: list[str]
    stat_code: str
    threshold: float
    operator: Operator = Operator.AT_LEAST
    last_n: int | None = None
    season: int | None = None


class ComparePlayerSummary(BaseModel):
    evaluation: PlayerEvaluationResult


class CompareResult(BaseModel):
    league: League
    stat_code: str
    stat_label: str
    threshold: float
    operator: Operator
    condition_text: str
    window_label: str
    players: list[PlayerEvaluationResult]
    data_updated_at: str | None = None
    warnings: list[str] = Field(default_factory=list)


class SplitsResult(BaseModel):
    league: League
    player_id: int
    player_name: str
    team_abbr: str
    position: str | None = None
    stat_code: str
    stat_label: str
    threshold: float
    operator: Operator
    condition_text: str
    splits: list[SplitSummary]
    data_updated_at: str | None = None
    warnings: list[str] = Field(default_factory=list)


class MatchupQuery(BaseModel):
    league: League
    player_name: str
    opponent_abbr: str | None = None  # Defaults to next scheduled opponent if available
    stat_code: str
    threshold: float
    operator: Operator = Operator.AT_LEAST
    season: int | None = None


class MatchupResult(BaseModel):
    league: League
    player_id: int
    player_name: str
    team_abbr: str
    opponent_abbr: str
    opponent_name: str
    stat_code: str
    stat_label: str
    threshold: float
    operator: Operator
    condition_text: str
    h2h_evaluation: PlayerEvaluationResult | None = None
    opponent_avg_allowed_to_pos: float | None = None
    opponent_games_sample: int = 0
    league_avg_allowed_to_pos: float | None = None
    data_updated_at: str | None = None
    warnings: list[str] = Field(default_factory=list)


class SyncStatusSummary(BaseModel):
    league: League
    provider: str
    last_sync_at: str | None = None
    last_status: str | None = None
    teams_count: int = 0
    players_count: int = 0
    games_count: int = 0
    final_games_count: int = 0
    stat_rows_count: int = 0
    injuries_count: int = 0
    generated_at: datetime = Field(default_factory=datetime.utcnow)
