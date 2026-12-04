"""Visual / smoke tests for programmatic PNG graphics & LRU RenderCache."""

from __future__ import annotations

import io
import time

from PIL import Image

from consistency_engine.domain.enums import (
    DiscoveryMode,
    InjuryStatus,
    League,
    Operator,
    SeasonType,
)
from consistency_engine.domain.models import (
    CompareResult,
    ConsistencyHitRow,
    ConsistencyResult,
    GameLogEntry,
    LadderResult,
    LadderStep,
    PlayerEvaluationResult,
)
from consistency_engine.graphics import (
    RenderCache,
    render_compare_chart,
    render_hit_sheet,
    render_ladder_card,
    render_player_chart,
)


def _sample_player_result() -> PlayerEvaluationResult:
    games = [
        GameLogEntry(
            game_id=i,
            game_date=f"2026-11-{10 + i:02d}",
            season=2026,
            season_type=SeasonType.REG,
            opponent_abbr="MIA" if i % 2 == 0 else "NYK",
            is_home=(i % 2 == 0),
            minutes=35.5,
            value=val,
            hit=(val >= 25),
            exact_line_hit=(val == 25),
        )
        for i, val in enumerate([29, 31, 25, 19, 28, 34, 22, 27, 30, 26], start=1)
    ]
    return PlayerEvaluationResult(
        league=League.NBA,
        player_id=1,
        player_name="Jayson Tatum",
        team_abbr="BOS",
        team_name="Boston Celtics",
        position="PF",
        stat_code="PTS",
        stat_label="Points",
        threshold=25,
        operator=Operator.AT_LEAST,
        condition_text="25+ PTS",
        window_label="L10",
        eligible_games=10,
        dnp_games_excluded=1,
        hits=8,
        misses=2,
        exact_line_hits=1,
        hit_rate=80.0,
        mean=27.1,
        median=27.5,
        std_dev=4.3,
        min_val=19.0,
        max_val=34.0,
        current_streak=3,
        longest_streak=5,
        games=list(reversed(games)),
        data_updated_at="2026-12-03T18:00:00Z",
    )


def test_render_player_chart_png() -> None:
    res = _sample_player_result()
    t0 = time.perf_counter()
    png = render_player_chart(res)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    img = Image.open(io.BytesIO(png))
    assert img.size == (1200, 680)
    assert elapsed_ms < 2500


def test_render_hit_sheet_single_and_two_column_and_empty() -> None:
    rows = [
        ConsistencyHitRow(
            player_id=i,
            player_name=f"Player {i}",
            team_abbr="DEN" if i % 2 == 0 else "BOS",
            opponent_abbr="LAL",
            is_home=(i % 2 == 0),
            position="G",
            injury_status=InjuryStatus.QUESTIONABLE if i == 1 else None,
            stat_code="PTS",
            stat_label="Points",
            threshold=20,
            condition_text="20+ PTS",
            hits=10,
            games=10,
            hit_rate=100.0,
            streak=12,
            mean=25.4,
            min_val=20.0,
            avg_minutes=34.2,
        )
        for i in range(1, 12)
    ]
    res_1col = ConsistencyResult(
        league=League.NBA,
        mode=DiscoveryMode.FIXED_WINDOW,
        target_date="2026-12-03",
        window_description="LAST 10 GAMES (100%+)",
        slate_games_count=8,
        rows=rows,
        data_updated_at="2026-12-03T18:00:00Z",
    )
    png1 = render_hit_sheet(res_1col)
    img1 = Image.open(io.BytesIO(png1))
    assert img1.width == 1200

    # >16 rows switches to 2-column 1600px layout
    res_2col = res_1col.model_copy(update={"rows": rows + rows[:8]})
    png2 = render_hit_sheet(res_2col)
    img2 = Image.open(io.BytesIO(png2))
    assert img2.width == 1600

    # Empty state never crashes
    res_empty = res_1col.model_copy(update={"rows": []})
    png_empty = render_hit_sheet(res_empty)
    assert png_empty[:8] == b"\x89PNG\r\n\x1a\n"


def test_render_ladder_and_compare_cards() -> None:
    ladder = LadderResult(
        league=League.NBA,
        player_id=1,
        player_name="Jayson Tatum",
        team_abbr="BOS",
        team_name="Boston Celtics",
        position="PF",
        stat_code="PTS",
        stat_label="Points",
        operator=Operator.AT_LEAST,
        window_label="L10",
        eligible_games=10,
        mean=27.1,
        median=27.5,
        min_val=19,
        max_val=34,
        steps=[
            LadderStep(threshold=15, condition_text="15+ PTS", hits=10, games=10, hit_rate=100.0, current_streak=10),
            LadderStep(threshold=20, condition_text="20+ PTS", hits=9, games=10, hit_rate=90.0, current_streak=5),
            LadderStep(threshold=25, condition_text="25+ PTS", hits=8, games=10, hit_rate=80.0, current_streak=3),
            LadderStep(threshold=30, condition_text="30+ PTS", hits=3, games=10, hit_rate=30.0, current_streak=0),
        ],
    )
    l_png = render_ladder_card(ladder)
    assert Image.open(io.BytesIO(l_png)).width == 1000

    p1 = _sample_player_result()
    p2 = p1.model_copy(update={"player_name": "Jaylen Brown", "hit_rate": 60.0, "hits": 6})
    comp = CompareResult(
        league=League.NBA,
        stat_code="PTS",
        stat_label="Points",
        threshold=25,
        operator=Operator.AT_LEAST,
        condition_text="25+ PTS",
        window_label="L10",
        players=[p1, p2],
    )
    c_png = render_compare_chart(comp)
    assert Image.open(io.BytesIO(c_png)).size == (1100, 620)


def test_render_cache_lru_eviction() -> None:
    cache = RenderCache(max_items=2)
    cache.set("k1", b"a")
    cache.set("k2", b"b")
    assert cache.get("k1") == b"a"  # k1 now MRU
    cache.set("k3", b"c")          # evicts k2
    assert cache.get("k2") is None
    assert cache.get("k1") == b"a"
    assert cache.get("k3") == b"c"
