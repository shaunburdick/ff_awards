from __future__ import annotations

import json
from collections.abc import Sequence

from ..models import (
    AIChampionshipTake,
    AIReportNarrative,
    AISummaryUnavailable,
    ChallengeResult,
    ChampionshipLeaderboard,
    DivisionData,
    Owner,
    WeeklyChallenge,
)
from ..models.championship import ChampionshipRoster
from .base import BaseFormatter


class JsonFormatter(BaseFormatter):
    """Export fantasy football data as JSON."""

    def __init__(self, year: int, format_args: dict[str, str] | None = None) -> None:
        """
        Initialize JSON formatter.

        Args:
            year: Fantasy season year for display
            format_args: Optional dict of formatter-specific arguments
        """
        super().__init__(year, format_args)

    @classmethod
    def get_supported_args(cls) -> dict[str, str]:
        """Return supported format arguments for JSON formatter."""
        return {
            "note": "Optional note included in metadata section",
            "pretty": "Pretty-print with indentation (default: true)",
        }

    def _serialize_owner(self, owner: Owner) -> dict[str, object]:
        """Convert Owner object to dictionary for JSON serialization."""
        return {
            "display_name": owner.display_name,
            "first_name": owner.first_name,
            "last_name": owner.last_name,
            "full_name": owner.full_name,
            "id": owner.id,
            "is_likely_username": owner.is_likely_username,
        }

    def format_output(
        self,
        divisions: Sequence[DivisionData],
        challenges: Sequence[ChallengeResult],
        weekly_challenges: Sequence[WeeklyChallenge] | None = None,
        current_week: int | None = None,
        championship: ChampionshipLeaderboard | None = None,
        championship_rosters: Sequence[ChampionshipRoster] | None = None,
        ai_summary: AIReportNarrative | None = None,
    ) -> str:
        """Format results as JSON string."""
        # Get format arguments
        note = self._get_arg("note")
        pretty = self._get_arg_bool("pretty", True)

        # Detect playoff mode
        is_playoff_mode = any(d.is_playoff_mode for d in divisions)
        is_championship_week = championship is not None

        # Base data structure
        data: dict[str, object] = {
            "current_week": current_week if current_week is not None else -1,
            "week": current_week if current_week is not None else -1,
        }

        # Add report type
        if is_championship_week:
            data["report_type"] = "championship_week"
        elif is_playoff_mode:
            playoff_round = (
                divisions[0].playoff_bracket.round if divisions[0].playoff_bracket else "playoffs"
            )
            data["report_type"] = f"playoff_{playoff_round.lower().replace(' ', '_')}"
        else:
            data["report_type"] = "regular_season"

        # Add optional note to metadata
        if note:
            data["note"] = note

        # Add playoff bracket data if in playoff mode (not championship)
        if is_playoff_mode and not is_championship_week:
            playoff_bracket = self._serialize_playoff_bracket(divisions)
            data["playoff_bracket"] = playoff_bracket

        # Add championship data if championship week
        if is_championship_week and championship:
            championship_data = self._serialize_championship(championship, championship_rosters)
            data["championship"] = championship_data

        # Add weekly player highlights (filtered for playoffs)
        if weekly_challenges:
            # Filter to player challenges only in playoff mode
            filtered_challenges = weekly_challenges
            if is_playoff_mode or is_championship_week:
                filtered_challenges = [
                    c for c in weekly_challenges if "position" in c.additional_info
                ]

            data["weekly_player_highlights"] = [
                self._serialize_weekly_highlight(challenge) for challenge in filtered_challenges
            ]

        # Add season challenges with historical note
        if challenges:
            season_challenges: dict[str, object] = {
                "challenges": [
                    {
                        "challenge_name": challenge.challenge_name,
                        "team_name": challenge.winner,
                        "owner_name": challenge.owner.full_name,
                        "division": challenge.division,
                        "value": challenge.description,
                        "details": challenge.description,
                    }
                    for challenge in challenges
                ]
            }
            if is_playoff_mode:
                season_challenges["note"] = (
                    "Regular season challenges - finalized at end of week 14"
                )
            data["season_challenges"] = season_challenges

        # Add standings (optional in championship week)
        if not is_championship_week:
            standings: dict[str, object] = {
                "divisions": [
                    {
                        "division_name": div.name,
                        "teams": [
                            {
                                "rank": i,
                                "team_name": team.name,
                                "owner_name": team.owner.full_name,
                                "record": f"{team.wins}-{team.losses}",
                                "points_for": team.points_for,
                                "points_against": team.points_against,
                                "playoff_status": "in_playoff_position"
                                if team.in_playoff_position
                                else "outside_playoff_position",
                            }
                            for i, team in enumerate(self._get_sorted_teams_by_division(div), 1)
                        ],
                    }
                    for div in divisions
                ]
            }
            if is_playoff_mode:
                standings["note"] = "Final regular season standings - week 14"
            data["standings"] = standings

        # AI narrative last: absent when the feature is off, a notice when it failed
        if ai_summary is not None:
            data["ai_summary"] = self._serialize_ai_summary(ai_summary)

        # Python's json module with optional pretty printing
        indent = 2 if pretty else None
        return json.dumps(data, indent=indent, ensure_ascii=False)

    def _serialize_ai_summary(self, ai_summary: AIReportNarrative) -> dict[str, object]:
        """Serialize the narrative or its notice; the notice text is the error value."""
        if isinstance(ai_summary, AISummaryUnavailable):
            return {"error": ai_summary.notice}

        provenance: dict[str, object] = {
            "model": ai_summary.provenance.model,
            "prompt_sha": ai_summary.provenance.prompt_sha,
            "generated_at": ai_summary.provenance.generated_at,
            "truncated": ai_summary.provenance.truncated,
            "attempts": ai_summary.provenance.attempts,
            "history_weeks": ai_summary.provenance.history_weeks,
        }
        # Validated all-or-none, so one guard keeps all three out of the
        # document when memory is off.
        if ai_summary.provenance.memory_read is not None:
            provenance["memory_read"] = ai_summary.provenance.memory_read
            provenance["memory_write"] = ai_summary.provenance.memory_write
            provenance["memory_weeks"] = ai_summary.provenance.memory_weeks

        if isinstance(ai_summary, AIChampionshipTake):
            return {
                "headline": ai_summary.headline,
                "paragraphs": list(ai_summary.paragraphs),
                "bullets": list(ai_summary.bullets),
                "season_note": ai_summary.season_note,
                "provenance": provenance,
            }

        return {
            "headline": ai_summary.headline,
            "season_note": ai_summary.season_note,
            "leagues": [
                {
                    "league": league.league,
                    "paragraphs": list(league.paragraphs),
                    "bullets": list(league.bullets),
                }
                for league in ai_summary.leagues
            ],
            "provenance": provenance,
        }

    def _serialize_weekly_highlight(self, challenge: WeeklyChallenge) -> dict[str, object]:
        """Serialize one weekly challenge, keeping team and player fields apart."""
        is_player = "position" in challenge.additional_info
        entry: dict[str, object] = {
            "challenge_name": challenge.challenge_name,
            "challenge_type": "player" if is_player else "team",
        }

        if is_player:
            entry["player_name"] = challenge.winner
            entry["position"] = challenge.additional_info["position"]
            team_name = challenge.additional_info.get("team")
            if team_name:
                entry["team_name"] = team_name
        else:
            entry["team_name"] = challenge.winner

        entry["division"] = challenge.division
        entry["value"] = challenge.value
        entry["points"] = self._parse_points(challenge.value)
        return entry

    @staticmethod
    def _parse_points(value: str) -> float | None:
        """Return a score as a number; deltas and formatted strings yield None."""
        if value.startswith(("+", "-")):
            return None
        try:
            return float(value)
        except ValueError:
            return None

    def _serialize_playoff_bracket(self, divisions: Sequence[DivisionData]) -> dict[str, object]:
        """Serialize playoff bracket data to dictionary."""
        playoff_divisions = [d for d in divisions if d.playoff_bracket]
        if not playoff_divisions:
            return {}

        bracket_round = (
            playoff_divisions[0].playoff_bracket.round
            if playoff_divisions[0].playoff_bracket
            else "Unknown"
        )

        return {
            "round": bracket_round,
            "divisions": [
                {
                    "division_name": div.name,
                    "matchups": [
                        {
                            "matchup_id": f"div{i + 1}_{'sf' if bracket_round == 'Semifinals' else 'f'}{j + 1}",
                            "round": f"Semifinal {j + 1}"
                            if bracket_round == "Semifinals"
                            else "Finals",
                            "seed1": matchup.seed1,
                            "team1": matchup.team1_name,
                            "owner1": matchup.owner1_name,
                            "score1": matchup.score1,
                            "seed2": matchup.seed2,
                            "team2": matchup.team2_name,
                            "owner2": matchup.owner2_name,
                            "score2": matchup.score2,
                            "winner": matchup.winner_name,
                            "winner_seed": matchup.winner_seed,
                            "division": div.name,
                        }
                        for j, matchup in enumerate(div.playoff_bracket.matchups)
                    ]
                    if div.playoff_bracket
                    else [],
                }
                for i, div in enumerate(playoff_divisions)
            ],
        }

    def _serialize_championship(
        self, championship: ChampionshipLeaderboard, rosters: Sequence | None = None
    ) -> dict[str, object]:
        """Serialize championship data to dictionary."""
        champion = championship.champion

        # Check if all games are complete
        all_games_final = self._check_all_games_final(rosters) if rosters else False
        status = "final" if all_games_final else "in_progress"

        result: dict[str, object] = {
            "round": "Championship Week",
            "description": "Highest score wins overall championship",
            "status": status,
            "leaderboard": [
                {
                    "rank": entry.rank,
                    "medal": "🥇"
                    if entry.rank == 1
                    else "🥈"
                    if entry.rank == 2
                    else "🥉"
                    if entry.rank == 3
                    else "",
                    "team_name": entry.team_name,
                    "owner_name": entry.owner_name,
                    "division": entry.division_name,
                    "division_title": f"{entry.division_name} Champion",
                    "score": entry.score,
                    "is_champion": entry.is_champion,
                }
                for entry in championship.entries
            ],
            "overall_champion": {
                "team_name": champion.team_name,
                "owner_name": champion.owner_name,
                "division": champion.division_name,
                "score": champion.score,
            },
        }

        # Add detailed rosters if provided
        if rosters:
            result["rosters"] = [
                {
                    "team_name": roster.team.team_name,
                    "owner_name": roster.team.owner_name,
                    "division": roster.team.division_name,
                    "total_score": roster.total_score,
                    "projected_score": roster.projected_score,
                    "is_complete": roster.is_complete,
                    "empty_slots": roster.empty_slots,
                    "warnings": roster.warnings,
                    "starters": [
                        {
                            "position": slot.position,
                            "player_name": slot.player_name or "EMPTY",
                            "player_team": slot.player_team,
                            "actual_points": slot.actual_points,
                            "projected_points": slot.projected_points,
                            "game_status": slot.game_status,
                            "injury_status": slot.injury_status,
                            "is_bye": slot.is_bye,
                        }
                        for slot in roster.starters
                    ],
                }
                for roster in rosters
            ]

        return result
