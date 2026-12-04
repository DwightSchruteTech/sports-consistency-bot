"""Core domain enumerations (independent of Discord or specific providers)."""

from __future__ import annotations

from enum import StrEnum


class League(StrEnum):
    NBA = "NBA"
    NFL = "NFL"


class Operator(StrEnum):
    AT_LEAST = "at_least"
    OVER = "over"
    UNDER = "under"

    @property
    def symbol(self) -> str:
        if self == Operator.AT_LEAST:
            return ">="
        if self == Operator.OVER:
            return ">"
        return "<"

    @property
    def display_suffix(self) -> str:
        if self == Operator.AT_LEAST:
            return "+"
        if self == Operator.OVER:
            return " Over"
        return " Under"


class DiscoveryMode(StrEnum):
    FIXED_WINDOW = "fixed_window"
    CONSECUTIVE_STREAK = "consecutive_streak"


class StreakPriority(StrEnum):
    HIGHEST_THRESHOLD = "highest_threshold"
    LONGEST_STREAK = "longest_streak"


class InjuryStatus(StrEnum):
    ACTIVE = "ACTIVE"
    PROBABLE = "PROBABLE"
    QUESTIONABLE = "QUESTIONABLE"
    DOUBTFUL = "DOUBTFUL"
    DAY_TO_DAY = "DAY_TO_DAY"
    OUT = "OUT"


class GameStatus(StrEnum):
    SCHEDULED = "SCHEDULED"
    IN_PROGRESS = "IN_PROGRESS"
    FINAL = "FINAL"
    POSTPONED = "POSTPONED"


class LocationFilter(StrEnum):
    ALL = "all"
    HOME = "home"
    AWAY = "away"


class SeasonType(StrEnum):
    REG = "REG"
    POST = "POST"
    PLAYIN = "PLAYIN"


class SortBy(StrEnum):
    HIT_RATE = "hit_rate"
    STREAK = "streak"
    AVERAGE = "average"
    MARGIN = "margin"


class StatCategoryFilter(StrEnum):
    ALL_CORE = "all_core"
    SCORING_YARDS = "scoring_yards"
    COMBO_PRA = "combo_pra"
    THREE_PM = "three_pm"
    DEFENSE = "defense"
