"""Unit tests for hit evaluation, equality-as-hit push rules, series metrics, and stat catalogs."""

from __future__ import annotations

import pytest

from consistency_engine.analytics.evaluator import (
    compute_series_metrics,
    evaluate_value,
    format_condition,
    is_whole_number,
)
from consistency_engine.catalogs import get_catalog
from consistency_engine.domain.enums import League, Operator


class TestPushAndEqualityRules:
    """Noah's explicit rule: equality counts as a hit for >= and whole-number Over/Under."""

    def test_is_whole_number(self) -> None:
        assert is_whole_number(7)
        assert is_whole_number(7.0)
        assert is_whole_number(0.0)
        assert not is_whole_number(7.5)
        assert not is_whole_number(0.5)

    def test_at_least_equality_is_hit(self) -> None:
        assert evaluate_value(7.0, Operator.AT_LEAST, 7.0) == (True, True)
        assert evaluate_value(8.0, Operator.AT_LEAST, 7.0) == (True, False)
        assert evaluate_value(6.0, Operator.AT_LEAST, 7.0) == (False, False)
        assert evaluate_value(7.0, Operator.AT_LEAST, 7.5) == (False, False)
        assert evaluate_value(8.0, Operator.AT_LEAST, 7.5) == (True, False)

    def test_over_whole_number_equality_is_hit(self) -> None:
        # Whole number line 7 -> recording 7 is a HIT
        hit, on_line = evaluate_value(7.0, Operator.OVER, 7.0)
        assert hit is True
        assert on_line is True
        assert evaluate_value(8.0, Operator.OVER, 7.0) == (True, False)
        assert evaluate_value(6.0, Operator.OVER, 7.0) == (False, False)

    def test_over_half_point_is_strict(self) -> None:
        # Half-point line 7.5 -> strict > 7.5
        assert evaluate_value(7.0, Operator.OVER, 7.5) == (False, False)
        assert evaluate_value(7.5, Operator.OVER, 7.5) == (False, False)
        assert evaluate_value(8.0, Operator.OVER, 7.5) == (True, False)

    def test_under_whole_number_equality_is_hit(self) -> None:
        # Whole number line 7 -> recording 7 is a HIT
        hit, on_line = evaluate_value(7.0, Operator.UNDER, 7.0)
        assert hit is True
        assert on_line is True
        assert evaluate_value(6.0, Operator.UNDER, 7.0) == (True, False)
        assert evaluate_value(8.0, Operator.UNDER, 7.0) == (False, False)

    def test_under_half_point_is_strict(self) -> None:
        # Half-point line 7.5 -> strict < 7.5
        assert evaluate_value(8.0, Operator.UNDER, 7.5) == (False, False)
        assert evaluate_value(7.5, Operator.UNDER, 7.5) == (False, False)
        assert evaluate_value(7.0, Operator.UNDER, 7.5) == (True, False)

    def test_condition_formatting(self) -> None:
        assert format_condition(20.0, Operator.AT_LEAST, "PTS") == "20+ PTS"
        assert format_condition(7.5, Operator.OVER, "REB") == "Over 7.5 REB"
        assert format_condition(0.5, Operator.AT_LEAST, "SACKS") == "0.5+ SACKS"


class TestSeriesMetrics:
    def test_empty_series(self) -> None:
        m = compute_series_metrics([], Operator.AT_LEAST, 10.0)
        assert m.eligible_games == 0
        assert m.hits == 0
        assert m.hit_rate == 0.0
        assert m.std_dev is None

    def test_single_game_std_dev_none(self) -> None:
        m = compute_series_metrics([22.0], Operator.AT_LEAST, 20.0)
        assert m.eligible_games == 1
        assert m.hits == 1
        assert m.hit_rate == 100.0
        assert m.std_dev is None
        assert m.current_streak == 1
        assert m.longest_streak == 1

    def test_streaks_and_exact_line_tracking(self) -> None:
        # Newest-first: [7, 9, 8, 5, 10, 11, 12] with Over 7 (whole number -> 7 counts!)
        vals = [7.0, 9.0, 8.0, 5.0, 10.0, 11.0, 12.0]
        m = compute_series_metrics(vals, Operator.OVER, 7.0)
        assert m.eligible_games == 7
        assert m.hits == 6
        assert m.misses == 1
        assert m.exact_line_hits == 1
        assert m.hit_rate == 85.7
        assert m.current_streak == 3  # 7, 9, 8 before 5
        assert m.current_miss_streak == 0
        assert m.longest_streak == 3  # both first 3 and last 3
        assert m.min_val == 5.0
        assert m.max_val == 12.0
        assert m.median == 9.0
        assert m.std_dev is not None

    def test_cold_miss_streak(self) -> None:
        vals = [10.0, 12.0, 25.0, 22.0]
        m = compute_series_metrics(vals, Operator.AT_LEAST, 20.0)
        assert m.current_streak == 0
        assert m.current_miss_streak == 2


class TestStatCatalogs:
    def test_nba_derived_stats(self) -> None:
        cat = get_catalog(League.NBA)
        row = {
            "seconds_played": 1950,
            "pts": 28,
            "reb": 12,
            "ast": 10,
            "stl": 2,
            "blk": 1,
            "tov": 3,
            "fgm": 10,
            "fga": 18,
            "fg3m": 3,
            "fg3a": 7,
            "ftm": 5,
            "fta": 6,
            "oreb": 3,
            "dreb": 9,
        }
        assert cat.get("PRA").extractor(row) == 50.0
        assert cat.get("PR").extractor(row) == 40.0
        assert cat.get("PA").extractor(row) == 38.0
        assert cat.get("RA").extractor(row) == 22.0
        assert cat.get("SB").extractor(row) == 3.0
        assert cat.get("DD").extractor(row) == 1.0
        assert cat.get("TD").extractor(row) == 1.0
        assert cat.get("MIN").extractor(row) == 32.5
        # Aliases
        assert cat.get("threes").code == "3PM"
        assert cat.get("points").code == "PTS"

    def test_nfl_derived_stats(self) -> None:
        cat = get_catalog(League.NFL)
        row = {
            "pass_comp": 22,
            "pass_att": 30,
            "pass_yds": 280,
            "pass_td": 3,
            "pass_int": 1,
            "rush_att": 6,
            "rush_yds": 45,
            "rush_td": 1,
            "receptions": 0,
            "targets": 0,
            "rec_yds": 0,
            "rec_td": 0,
            "other_td": 0,
            "tackles_total": 0,
            "tackles_solo": 0,
            "sacks": 0.5,
            "def_int": 0,
        }
        assert cat.get("PASS_RUSH_YDS").extractor(row) == 325.0
        assert cat.get("PASS_RUSH_TD").extractor(row) == 4.0
        assert cat.get("TOTAL_TD").extractor(row) == 1.0  # Excludes passing TDs
        assert cat.get("SACKS").extractor(row) == 0.5
        assert cat.get("anytime_td").code == "TOTAL_TD"

    def test_unknown_stat_raises(self) -> None:
        cat = get_catalog(League.NBA)
        with pytest.raises(ValueError, match="Unknown NBA stat"):
            cat.get("HOME_RUNS")
