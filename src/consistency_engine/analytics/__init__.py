"""Core analytical evaluators package."""

from consistency_engine.analytics.compare import CompareEvaluator
from consistency_engine.analytics.consistency import ConsistencyFinder
from consistency_engine.analytics.evaluator import (
    PlayerEvaluator,
    compute_series_metrics,
    evaluate_value,
    format_condition,
    format_threshold,
    is_whole_number,
)
from consistency_engine.analytics.ladder import LadderEvaluator, select_ladder_thresholds
from consistency_engine.analytics.matchup import MatchupEvaluator
from consistency_engine.analytics.scanner import SlateScanner
from consistency_engine.analytics.splits import SplitsEvaluator
from consistency_engine.analytics.streaks import StreakFinder

__all__ = [
    "CompareEvaluator",
    "ConsistencyFinder",
    "LadderEvaluator",
    "MatchupEvaluator",
    "PlayerEvaluator",
    "SlateScanner",
    "SplitsEvaluator",
    "StreakFinder",
    "compute_series_metrics",
    "evaluate_value",
    "format_condition",
    "format_threshold",
    "is_whole_number",
    "select_ladder_thresholds",
]
