"""
Digests for the two end-of-season reports (FR-015, FR-016).

The championship take sees one ranked leaderboard; the recap sees the whole
season. Both are built from models the report already holds, and neither
carries a player name, a lineup or a projection.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

from ..models import (
    ChampionshipLeaderboard,
    DivisionChampion,
    DivisionData,
    PlayoffMatchup,
    SeasonSummary,
)
from .ai_digest import (
    AIChampionshipEntry,
    AIOverallStandingRow,
    AISeasonChallenge,
    AIStandingsRow,
    overall_standings_rows,
    season_challenge_rows,
    standings_rows,
)
from .ai_history import AILeagueHistory, build_history

MODE_CHAMPIONSHIP = "championship"
MODE_SEASON_RECAP = "season_recap"


class AIChampionSummary(TypedDict):
    """The championship winner, with the gap to second."""

    team: str
    owner: str
    division: str
    score: float
    # Null with a single division winner: there is no runner-up to measure.
    margin_over_runner_up: float | None


class AIChampionshipDigest(TypedDict):
    """The championship report's whole payload (FR-015)."""

    mode: str
    week: int
    leaderboard: list[AIChampionshipEntry]
    champion: AIChampionSummary | None


class AIRecapStructure(TypedDict):
    """The season's three phases, as week ranges."""

    regular_season: list[int]
    playoffs: list[int]
    championship_week: int


class AIRecapChampion(TypedDict):
    """A division's regular-season winner."""

    team: str
    owner: str
    record: str
    points_for: float
    final_rank: int


class AIRecapStanding(TypedDict):
    """One team's final regular-season standing, without the weekly status."""

    rank: int
    team: str
    owner: str
    record: str
    points_for: float
    points_against: float


class AIRecapLeague(TypedDict):
    """One division in the recap: its champion, table and season history."""

    league: str
    teams: int
    champion: AIRecapChampion | None
    standings: list[AIRecapStanding]
    history: AILeagueHistory | None


class AIRecapMatchup(TypedDict):
    """One playoff game, with both sides and the winner."""

    round_name: str
    team1: str
    owner1: str
    seed1: int
    score1: float | None
    team2: str
    owner2: str
    seed2: int
    score2: float | None
    winner: str | None
    division: str


class AIRecapRound(TypedDict):
    """One playoff round across every division."""

    round: str
    week: int
    matchups: list[AIRecapMatchup]


class AIRecapChampionship(TypedDict):
    """The Week 17 leaderboard, as the recap prints it."""

    week: int
    entries: list[AIChampionshipEntry]


class AIRecapDigest(TypedDict):
    """The season recap's whole payload (FR-016)."""

    mode: str
    year: int
    structure: AIRecapStructure
    leagues: list[AIRecapLeague]
    overall_standings: list[AIOverallStandingRow] | None
    season_challenges: list[AISeasonChallenge]
    playoffs: list[AIRecapRound] | None
    championship: AIRecapChampionship | None


def build_championship_digest(leaderboard: ChampionshipLeaderboard) -> AIChampionshipDigest:
    """
    Build FR-015's payload: the free-for-all, and nothing the report does not show.

    Args:
        leaderboard: The ranked division winners the report prints.

    Returns:
        The digest, whose champion is null only for an empty leaderboard.
    """
    entries = [
        AIChampionshipEntry(
            rank=entry.rank,
            team=entry.team_name,
            owner=entry.owner_name,
            division=entry.division_name,
            score=entry.score,
            is_champion=entry.is_champion,
        )
        for entry in leaderboard.entries
    ]

    return AIChampionshipDigest(
        mode=MODE_CHAMPIONSHIP,
        week=leaderboard.week,
        leaderboard=entries,
        champion=_champion(entries),
    )


def _champion(entries: Sequence[AIChampionshipEntry]) -> AIChampionSummary | None:
    """The top row, with the margin to the second when one exists."""
    if not entries:
        return None

    top = entries[0]
    runner_up = entries[1] if len(entries) > 1 else None
    return AIChampionSummary(
        team=top["team"],
        owner=top["owner"],
        division=top["division"],
        score=top["score"],
        margin_over_runner_up=(
            top["score"] - runner_up["score"] if runner_up is not None else None
        ),
    )


def build_recap_digest(summary: SeasonSummary) -> AIRecapDigest:
    """
    Build FR-016's payload from the season summary the report already renders.

    Args:
        summary: Complete season data, partial in a ``--force`` recap.

    Returns:
        The digest, with ``playoffs`` and ``championship`` null when the season
        does not have them yet.
    """
    divisions = list(summary.regular_season.final_standings)

    return AIRecapDigest(
        mode=MODE_SEASON_RECAP,
        year=summary.year,
        structure=AIRecapStructure(
            regular_season=[
                summary.structure.regular_season_start,
                summary.structure.regular_season_end,
            ],
            playoffs=[summary.structure.playoff_start, summary.structure.playoff_end],
            championship_week=summary.structure.championship_week,
        ),
        leagues=_recap_leagues(divisions, summary.regular_season.division_champions),
        overall_standings=overall_standings_rows(divisions),
        season_challenges=season_challenge_rows(summary.season_challenges, historical=False),
        playoffs=_recap_playoffs(summary),
        championship=_recap_championship(summary),
    )


def _recap_leagues(
    divisions: Sequence[DivisionData], champions: Sequence[DivisionChampion]
) -> list[AIRecapLeague]:
    """One entry per division, in the order the report prints them."""
    by_division = {champion.division_name: champion for champion in champions}

    return [_recap_league(division, by_division.get(division.name)) for division in divisions]


def _recap_league(division: DivisionData, champion: DivisionChampion | None) -> AIRecapLeague:
    """One division's champion, table and season history, ranked once."""
    rows = standings_rows(division)
    return AIRecapLeague(
        league=division.name,
        teams=division.team_count,
        champion=_recap_champion(champion),
        standings=_recap_standings(rows),
        history=build_history(division.games, division.teams, rows),
    )


def _recap_champion(champion: DivisionChampion | None) -> AIRecapChampion | None:
    """A division champion as the recap digest carries it."""
    if champion is None:
        return None

    return AIRecapChampion(
        team=champion.team_name,
        owner=champion.owner_name,
        record=champion.record,
        points_for=champion.points_for,
        final_rank=champion.final_rank,
    )


def _recap_standings(rows: Sequence[AIStandingsRow]) -> list[AIRecapStanding]:
    """Drop the weekly playoff status: the recap is about the finished table."""
    return [
        AIRecapStanding(
            rank=row["rank"],
            team=row["team"],
            owner=row["owner"],
            record=row["record"],
            points_for=row["points_for"],
            points_against=row["points_against"],
        )
        for row in rows
    ]


def _recap_playoffs(summary: SeasonSummary) -> list[AIRecapRound] | None:
    """Every playoff round, or null for a recap built before the playoffs."""
    if summary.playoffs is None:
        return None

    return [
        AIRecapRound(
            round=round_data.round_name,
            week=round_data.week,
            matchups=[
                _recap_matchup(matchup, bracket.division_name)
                for bracket in round_data.division_brackets
                for matchup in bracket.matchups
            ],
        )
        for round_data in summary.playoffs.rounds
    ]


def _recap_matchup(matchup: PlayoffMatchup, division: str) -> AIRecapMatchup:
    """One playoff game, flattened out of its division bracket."""
    return AIRecapMatchup(
        round_name=matchup.round_name,
        team1=matchup.team1_name,
        owner1=matchup.owner1_name,
        seed1=matchup.seed1,
        score1=matchup.score1,
        team2=matchup.team2_name,
        owner2=matchup.owner2_name,
        seed2=matchup.seed2,
        score2=matchup.score2,
        winner=matchup.winner_name,
        division=division,
    )


def _recap_championship(summary: SeasonSummary) -> AIRecapChampionship | None:
    """The Week 17 leaderboard, or null when the season has no champion yet."""
    if summary.championship is None:
        return None

    return AIRecapChampionship(
        week=summary.championship.week,
        entries=[
            AIChampionshipEntry(
                rank=entry.rank,
                team=entry.team_name,
                owner=entry.owner_name,
                division=entry.division_name,
                score=entry.score,
                is_champion=entry.is_champion,
            )
            for entry in summary.championship.entries
        ],
    )
