"""
Team-name highlighting inside an AI section, for the email format.

The weekly, championship and season-recap emails all mark a team name in the
narrative, and FR-005 requires them to do it the same way: case-insensitive,
longest name first, whole names only, and escaped segment by segment so markup
in the prose stays text. One implementation, so the three cannot drift.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from ..models import ChampionshipLeaderboard, DivisionData


def escape_html(text: str) -> str:
    """Escape HTML special characters."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#x27;")
    )


def ai_team_names(
    divisions: Sequence[DivisionData],
    championship: ChampionshipLeaderboard | None = None,
) -> list[str]:
    """Team names from the report, trimmed and deduplicated, longest first."""
    unique: dict[str, str] = {}
    for division in divisions:
        for team in division.teams:
            name = team.name.strip()
            if name:
                unique.setdefault(name.casefold(), name)
    for entry in championship.entries if championship is not None else ():
        name = entry.team_name.strip()
        if name:
            unique.setdefault(name.casefold(), name)
    return sorted(unique.values(), key=len, reverse=True)


def ai_team_matcher(names: Sequence[str]) -> re.Pattern[str] | None:
    """Compile the whole-name matcher once per section, longest name first."""
    if not names:
        return None
    pattern = "|".join(r"\s+".join(re.escape(word) for word in name.split()) for name in names)
    return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE)


def highlight_teams(text: str, matcher: re.Pattern[str] | None) -> str:
    """
    Escape the text, wrapping whole team names in a class-only span.

    Each segment is escaped separately, so an apostrophe or markup character
    inside a name or the prose renders as text. A name that prefixes another
    loses because the names are tried longest first, and neither matches as a
    fragment of a longer word. Text with no name is escaped exactly as before.
    """
    if matcher is None:
        return escape_html(text)

    parts: list[str] = []
    cursor = 0
    for match in matcher.finditer(text):
        parts.append(escape_html(text[cursor : match.start()]))
        parts.append(f'<span class="ai-team">{escape_html(match.group(0))}</span>')
        cursor = match.end()
    parts.append(escape_html(text[cursor:]))
    return "".join(parts)
