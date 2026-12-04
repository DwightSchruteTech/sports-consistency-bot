"""NBA Stat Catalog: 22 individual & combined stats plus curated meaningful ladders."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from consistency_engine.catalogs.base import LeagueStatCatalog, StatDefinition
from consistency_engine.domain.enums import League, StatCategoryFilter


def _double_double(row: Mapping[str, Any]) -> float:
    cats = (row["pts"], row["reb"], row["ast"], row["stl"], row["blk"])
    return 1.0 if sum(1 for v in cats if v >= 10) >= 2 else 0.0


def _triple_double(row: Mapping[str, Any]) -> float:
    cats = (row["pts"], row["reb"], row["ast"], row["stl"], row["blk"])
    return 1.0 if sum(1 for v in cats if v >= 10) >= 3 else 0.0


NBA_STATS: list[StatDefinition] = [
    StatDefinition(
        code="PTS",
        label="Points",
        short_label="PTS",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: float(r["pts"]),
        default_ladder=(10, 12, 15, 18, 20, 22, 25, 28, 30, 35),
        aliases=("POINTS", "P"),
    ),
    StatDefinition(
        code="REB",
        label="Rebounds",
        short_label="REB",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: float(r["reb"]),
        default_ladder=(4, 5, 6, 8, 10, 12, 14),
        aliases=("REBOUNDS", "TRB", "R"),
    ),
    StatDefinition(
        code="AST",
        label="Assists",
        short_label="AST",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: float(r["ast"]),
        default_ladder=(4, 5, 6, 7, 8, 10, 12),
        aliases=("ASSISTS", "A"),
    ),
    StatDefinition(
        code="3PM",
        label="3-Pointers Made",
        short_label="3PM",
        category=StatCategoryFilter.THREE_PM,
        extractor=lambda r: float(r["fg3m"]),
        default_ladder=(1, 2, 3, 4, 5),
        aliases=("FG3M", "THREES", "3PT", "3P", "3PTM"),
    ),
    StatDefinition(
        code="3PA",
        label="3-Pointers Attempted",
        short_label="3PA",
        category=StatCategoryFilter.THREE_PM,
        extractor=lambda r: float(r["fg3a"]),
        default_ladder=(3, 5, 7, 9, 11),
        aliases=("FG3A",),
        default_discovery=False,
    ),
    StatDefinition(
        code="STL",
        label="Steals",
        short_label="STL",
        category=StatCategoryFilter.DEFENSE,
        extractor=lambda r: float(r["stl"]),
        default_ladder=(1, 2, 3),
        aliases=("STEALS",),
    ),
    StatDefinition(
        code="BLK",
        label="Blocks",
        short_label="BLK",
        category=StatCategoryFilter.DEFENSE,
        extractor=lambda r: float(r["blk"]),
        default_ladder=(1, 2, 3),
        aliases=("BLOCKS",),
    ),
    StatDefinition(
        code="TOV",
        label="Turnovers",
        short_label="TOV",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: float(r["tov"]),
        default_ladder=(1, 2, 3, 4, 5),
        aliases=("TURNOVERS", "TO"),
        default_discovery=False,
    ),
    StatDefinition(
        code="FGM",
        label="Field Goals Made",
        short_label="FGM",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: float(r["fgm"]),
        default_ladder=(4, 6, 8, 10, 12),
        default_discovery=False,
    ),
    StatDefinition(
        code="FGA",
        label="Field Goals Attempted",
        short_label="FGA",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: float(r["fga"]),
        default_ladder=(8, 10, 12, 15, 18, 20),
        default_discovery=False,
    ),
    StatDefinition(
        code="FTM",
        label="Free Throws Made",
        short_label="FTM",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: float(r["ftm"]),
        default_ladder=(2, 4, 6, 8),
        default_discovery=False,
    ),
    StatDefinition(
        code="FTA",
        label="Free Throws Attempted",
        short_label="FTA",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: float(r["fta"]),
        default_ladder=(2, 4, 6, 8, 10),
        default_discovery=False,
    ),
    StatDefinition(
        code="MIN",
        label="Minutes Played",
        short_label="MIN",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: round(float(r["seconds_played"]) / 60.0, 1),
        default_ladder=(20, 25, 30, 34, 36),
        is_integer=False,
        aliases=("MINUTES",),
        default_discovery=False,
    ),
    StatDefinition(
        code="OREB",
        label="Offensive Rebounds",
        short_label="OREB",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: float(r["oreb"]),
        default_ladder=(1, 2, 3, 4),
        default_discovery=False,
    ),
    StatDefinition(
        code="DREB",
        label="Defensive Rebounds",
        short_label="DREB",
        category=StatCategoryFilter.SCORING_YARDS,
        extractor=lambda r: float(r["dreb"]),
        default_ladder=(3, 5, 7, 9),
        default_discovery=False,
    ),
    StatDefinition(
        code="PRA",
        label="Points + Rebounds + Assists",
        short_label="PRA",
        category=StatCategoryFilter.COMBO_PRA,
        extractor=lambda r: float(r["pts"] + r["reb"] + r["ast"]),
        default_ladder=(15, 20, 25, 30, 35, 40, 45),
        dominates=("PTS", "REB", "AST", "PR", "PA", "RA"),
        aliases=("PTS+REB+AST",),
    ),
    StatDefinition(
        code="PR",
        label="Points + Rebounds",
        short_label="PR",
        category=StatCategoryFilter.COMBO_PRA,
        extractor=lambda r: float(r["pts"] + r["reb"]),
        default_ladder=(15, 20, 25, 30, 35),
        dominates=("PTS", "REB"),
        aliases=("PTS+REB",),
    ),
    StatDefinition(
        code="PA",
        label="Points + Assists",
        short_label="PA",
        category=StatCategoryFilter.COMBO_PRA,
        extractor=lambda r: float(r["pts"] + r["ast"]),
        default_ladder=(15, 20, 25, 30, 35),
        dominates=("PTS", "AST"),
        aliases=("PTS+AST",),
    ),
    StatDefinition(
        code="RA",
        label="Rebounds + Assists",
        short_label="RA",
        category=StatCategoryFilter.COMBO_PRA,
        extractor=lambda r: float(r["reb"] + r["ast"]),
        default_ladder=(8, 10, 12, 15, 18),
        dominates=("REB", "AST"),
        aliases=("REB+AST",),
    ),
    StatDefinition(
        code="SB",
        label="Steals + Blocks (Stocks)",
        short_label="STL+BLK",
        category=StatCategoryFilter.DEFENSE,
        extractor=lambda r: float(r["stl"] + r["blk"]),
        default_ladder=(2, 3, 4),
        dominates=("STL", "BLK"),
        aliases=("STOCKS", "STL+BLK"),
    ),
    StatDefinition(
        code="DD",
        label="Double-Double",
        short_label="DD",
        category=StatCategoryFilter.COMBO_PRA,
        extractor=_double_double,
        default_ladder=(1,),
        aliases=("DOUBLE_DOUBLE", "DBL_DBL"),
    ),
    StatDefinition(
        code="TD",
        label="Triple-Double",
        short_label="TD",
        category=StatCategoryFilter.COMBO_PRA,
        extractor=_triple_double,
        default_ladder=(1,),
        aliases=("TRIPLE_DOUBLE", "TRP_DBL"),
        default_discovery=False,
    ),
]

NBA_CATALOG = LeagueStatCatalog(
    league=League.NBA,
    stats=NBA_STATS,
    default_last_n=10,
    default_streak=8,
)
