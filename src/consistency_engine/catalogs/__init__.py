"""League stat catalog registry."""

from __future__ import annotations

from consistency_engine.catalogs.base import LeagueStatCatalog, StatDefinition
from consistency_engine.catalogs.nba import NBA_CATALOG
from consistency_engine.catalogs.nfl import NFL_CATALOG
from consistency_engine.domain.enums import League

_CATALOGS: dict[League, LeagueStatCatalog] = {
    League.NBA: NBA_CATALOG,
    League.NFL: NFL_CATALOG,
}


def get_catalog(league: League | str) -> LeagueStatCatalog:
    lg = League(league) if isinstance(league, str) else league
    return _CATALOGS[lg]


__all__ = ["LeagueStatCatalog", "NBA_CATALOG", "NFL_CATALOG", "StatDefinition", "get_catalog"]
