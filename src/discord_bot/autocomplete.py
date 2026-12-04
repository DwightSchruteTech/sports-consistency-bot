"""In-memory rapidfuzz autocomplete index (<10 ms) for players, teams, stats, and positions."""

from __future__ import annotations

from dataclasses import dataclass

import discord
from discord import app_commands
from rapidfuzz import fuzz, process

from consistency_engine.catalogs import get_catalog
from consistency_engine.domain.enums import League
from consistency_engine.storage.db import Database
from consistency_engine.storage.repositories import ConsistencyRepository, normalize_name


@dataclass(frozen=True, slots=True)
class IndexedPlayer:
    player_id: int
    full_name: str
    normalized_name: str
    team_abbr: str
    position: str | None


@dataclass(frozen=True, slots=True)
class IndexedTeam:
    abbreviation: str
    full_name: str


class AutocompleteIndex:
    """In-memory per-league search index rebuilt on startup and roster sync."""

    def __init__(self) -> None:
        self._players: dict[League, list[IndexedPlayer]] = {League.NBA: [], League.NFL: []}
        self._teams: dict[League, list[IndexedTeam]] = {League.NBA: [], League.NFL: []}

    async def refresh(self, db: Database) -> None:
        repo = ConsistencyRepository()
        async with db.session() as session:
            for league in (League.NBA, League.NFL):
                p_rows = await repo.list_players(session, league, active_only=False)
                self._players[league] = [
                    IndexedPlayer(
                        player_id=p.id,
                        full_name=p.full_name,
                        normalized_name=p.normalized_name,
                        team_abbr=abbr,
                        position=p.position,
                    )
                    for p, abbr in p_rows
                ]
                t_map = await repo.get_teams_map(session, league)
                self._teams[league] = sorted(
                    [IndexedTeam(abbreviation=t.abbreviation, full_name=t.full_name) for t in t_map.values()],
                    key=lambda t: t.abbreviation,
                )

    def search_players(self, league: League, current: str, limit: int = 25) -> list[app_commands.Choice[str]]:
        items = self._players.get(league, [])
        if not items:
            return []
        q = normalize_name(current)
        if not q:
            return [
                app_commands.Choice(
                    name=f"{p.full_name} ({p.team_abbr}{' - ' + p.position if p.position else ''})"[:100],
                    value=p.full_name,
                )
                for p in items[:limit]
            ]

        # Fast prefix/substring matches first, then rapidfuzz
        choices_map = {idx: p.normalized_name for idx, p in enumerate(items)}
        matches = process.extract(q, choices_map, scorer=fuzz.WRatio, limit=limit)
        out: list[app_commands.Choice[str]] = []
        for _match_str, score, idx in matches:
            if score < 40 and q not in items[idx].normalized_name:
                continue
            p = items[idx]
            label = f"{p.full_name} ({p.team_abbr}{' - ' + p.position if p.position else ''})"[:100]
            out.append(app_commands.Choice(name=label, value=p.full_name))
        return out[:limit]

    def search_teams(self, league: League, current: str, limit: int = 25) -> list[app_commands.Choice[str]]:
        teams = self._teams.get(league, [])
        q = current.strip().lower()
        filtered = [
            t for t in teams
            if not q or q in t.abbreviation.lower() or q in t.full_name.lower()
        ]
        return [
            app_commands.Choice(name=f"{t.abbreviation} — {t.full_name}"[:100], value=t.abbreviation)
            for t in filtered[:limit]
        ]

    @staticmethod
    def search_stats(league: League, current: str, limit: int = 25) -> list[app_commands.Choice[str]]:
        catalog = get_catalog(league)
        q = current.strip().lower()
        out: list[app_commands.Choice[str]] = []
        for st in catalog.all_stats():
            if not q or q in st.code.lower() or q in st.label.lower() or any(q in a.lower() for a in st.aliases):
                out.append(app_commands.Choice(name=f"{st.code} — {st.label}"[:100], value=st.code))
        return out[:limit]

    @staticmethod
    def search_positions(league: League, current: str) -> list[app_commands.Choice[str]]:
        positions = (
            ["PG", "SG", "SF", "PF", "C", "G", "F"]
            if league == League.NBA
            else ["QB", "RB", "WR", "TE", "DL", "LB", "DB"]
        )
        q = current.strip().upper()
        return [
            app_commands.Choice(name=p, value=p)
            for p in positions
            if not q or q in p
        ]


def _extract_league_from_namespace(interaction: discord.Interaction) -> League:
    val = getattr(interaction.namespace, "league", None)
    if isinstance(val, app_commands.Choice):
        return League(val.value)
    if isinstance(val, str) and val.upper() in {"NBA", "NFL"}:
        return League(val.upper())
    return League.NBA


def make_player_autocomplete(index: AutocompleteIndex):
    async def _ac(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        league = _extract_league_from_namespace(interaction)
        return index.search_players(league, current)
    return _ac


def make_team_autocomplete(index: AutocompleteIndex):
    async def _ac(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        league = _extract_league_from_namespace(interaction)
        return index.search_teams(league, current)
    return _ac


def make_stat_autocomplete(index: AutocompleteIndex):
    async def _ac(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        league = _extract_league_from_namespace(interaction)
        return index.search_stats(league, current)
    return _ac


def make_position_autocomplete(index: AutocompleteIndex):
    async def _ac(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        league = _extract_league_from_namespace(interaction)
        return index.search_positions(league, current)
    return _ac
