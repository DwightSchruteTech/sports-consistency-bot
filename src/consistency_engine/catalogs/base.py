"""Base Stat Catalog contracts and shared stat-definition types."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from consistency_engine.domain.enums import League, StatCategoryFilter


@dataclass(frozen=True, slots=True)
class StatDefinition:
    code: str
    label: str
    short_label: str
    category: StatCategoryFilter
    extractor: Callable[[Mapping[str, Any]], float]
    default_ladder: tuple[float, ...] = ()
    position_groups: tuple[str, ...] = ()  # Empty = all positions eligible
    is_integer: bool = True
    dominates: tuple[str, ...] = ()  # Component codes; used for redundancy checks
    aliases: tuple[str, ...] = ()
    default_discovery: bool = True  # Include in /consistency auto-discovery


class LeagueStatCatalog:
    """Registry of stats, aliases, and meaningful ladders for one league."""

    def __init__(
        self,
        league: League,
        stats: list[StatDefinition],
        default_last_n: int,
        default_streak: int,
    ) -> None:
        self.league = league
        self.default_last_n = default_last_n
        self.default_streak = default_streak
        self._stats: dict[str, StatDefinition] = {}
        self._aliases: dict[str, str] = {}
        for stat in stats:
            code = stat.code.upper()
            self._stats[code] = stat
            self._aliases[code] = code
            self._aliases[stat.label.upper()] = code
            self._aliases[stat.short_label.upper()] = code
            for alias in stat.aliases:
                self._aliases[alias.upper()] = code

    def get(self, stat_code: str) -> StatDefinition:
        key = stat_code.strip().upper().replace(" ", "_")
        resolved = self._aliases.get(key)
        if resolved is None:
            # Also try without underscores
            resolved = self._aliases.get(key.replace("_", ""))
        if resolved is None:
            supported = ", ".join(self._stats.keys())
            raise ValueError(
                f"Unknown {self.league.value} stat '{stat_code}'. Supported: {supported}"
            )
        return self._stats[resolved]

    def resolve_code(self, stat_code: str) -> str:
        return self.get(stat_code).code

    def all_stats(self) -> list[StatDefinition]:
        return list(self._stats.values())

    def discovery_stats(
        self, category: StatCategoryFilter = StatCategoryFilter.ALL_CORE
    ) -> list[StatDefinition]:
        out: list[StatDefinition] = []
        for stat in self._stats.values():
            if not stat.default_discovery or not stat.default_ladder:
                continue
            if category == StatCategoryFilter.ALL_CORE or stat.category == category:
                out.append(stat)
        return out
