"""
AI-written narrative models for the weekly report.

The narrative is generated text: it is labelled AI-generated everywhere it is
rendered, carries no authority over the deterministic sections, and is
represented here as data only (Article II).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union

from ..exceptions import DataValidationError

# FR-014's two status vocabularies. They live beside the model that validates
# them because the memory module imports this one, not the other way round.
MEMORY_READ_OK = "ok"
MEMORY_READ_NONE = "none"
MEMORY_READ_FAILED = "failed"
MEMORY_WRITE_OK = "ok"
MEMORY_WRITE_FAILED = "failed"
MEMORY_WRITE_SKIPPED = "skipped"

MEMORY_READ_STATUSES = (MEMORY_READ_OK, MEMORY_READ_NONE, MEMORY_READ_FAILED)
MEMORY_WRITE_STATUSES = (MEMORY_WRITE_OK, MEMORY_WRITE_FAILED, MEMORY_WRITE_SKIPPED)

# FR-016's per-team block: rendered, or dropped after its one retry.
TEAM_LINES_RENDERED = "rendered"
TEAM_LINES_DROPPED = "dropped"
TEAM_LINES_STATUSES = (TEAM_LINES_RENDERED, TEAM_LINES_DROPPED)


@dataclass(frozen=True)
class AISummaryLeague:
    """
    One league's subsection of the narrative.

    Headings always come from our league names, never from the provider, so
    ``league`` is always a name this project already holds.
    """

    league: str
    paragraphs: list[str]
    bullets: list[str]

    def __post_init__(self) -> None:
        """Validate the league section after construction."""
        self.validate()

    def validate(self) -> None:
        """Validate the league section."""
        if not self.league.strip():
            raise DataValidationError("League name cannot be empty")

        if not self.paragraphs:
            raise DataValidationError("League section must contain at least one paragraph")

        for paragraph in self.paragraphs:
            if not paragraph.split():
                raise DataValidationError("Paragraph must contain at least one word")

        for bullet in self.bullets:
            if not bullet.strip():
                raise DataValidationError("Bullet cannot be empty")


@dataclass(frozen=True)
class AIProvenance:
    """Where a narrative came from, for the JSON archive."""

    model: str
    prompt_sha: str
    generated_at: str  # ISO 8601 UTC
    truncated: bool = False
    # 1, or 2 when one contract-failure retry was spent on sampling noise.
    attempts: int = 1
    # Distinct weeks every league's history block carried, unioned (FR-011).
    history_weeks: int = 0
    # FR-014's three memory fields: all set when memory is on, all absent when
    # it is off, and never on the notice path. The season recap reads without
    # writing, so it sets read and weeks and leaves write None (FR-016).
    memory_read: str | None = None
    memory_write: str | None = None
    memory_weeks: list[int] | None = None
    # "rendered" | "dropped" in the season recap only: whether the per-team
    # block survived its one retry (FR-016).
    team_lines: str | None = None

    def __post_init__(self) -> None:
        """Validate provenance after construction."""
        self.validate()

    def validate(self) -> None:
        """Validate provenance."""
        if not self.model.strip():
            raise DataValidationError("Provenance model cannot be empty")

        if not self.prompt_sha.strip():
            raise DataValidationError("Provenance prompt hash cannot be empty")

        if not self.generated_at.strip():
            raise DataValidationError("Provenance timestamp cannot be empty")

        if self.attempts not in (1, 2):
            raise DataValidationError(f"Provenance attempts must be 1 or 2: {self.attempts}")

        if self.history_weeks < 0:
            raise DataValidationError(
                f"Provenance history weeks cannot be negative: {self.history_weeks}"
            )

        if self.team_lines is not None and self.team_lines not in TEAM_LINES_STATUSES:
            raise DataValidationError(
                f"Provenance team_lines must be one of "
                f"{'|'.join(TEAM_LINES_STATUSES)} or absent: {self.team_lines}"
            )

        self._validate_memory()

    def _validate_memory(self) -> None:
        """Validate the memory fields against FR-014's vocabularies."""
        read, write, weeks = self.memory_read, self.memory_write, self.memory_weeks
        if read is None and write is None and weeks is None:
            return

        # A read alone is the season recap's shape (FR-016); a write without a
        # read never happens, because a failed read suppresses it.
        if read is None or weeks is None:
            raise DataValidationError(
                "Provenance memory_read and memory_weeks must be set together: "
                f"read={read!r}, write={write!r}, weeks={weeks!r}"
            )

        if read not in MEMORY_READ_STATUSES:
            raise DataValidationError(
                f"Provenance memory_read must be one of {'|'.join(MEMORY_READ_STATUSES)}: {read}"
            )

        if write is not None and write not in MEMORY_WRITE_STATUSES:
            raise DataValidationError(
                f"Provenance memory_write must be one of {'|'.join(MEMORY_WRITE_STATUSES)}: {write}"
            )

        for week in weeks:
            if not 1 <= week <= 18:
                raise DataValidationError(f"Provenance memory week must be 1-18: {week}")


@dataclass(frozen=True)
class AISummary:
    """
    A complete AI-written narrative, validated against the response contract.

    Length caps are enforced before construction, so an ``AISummary`` that
    exists is already normalised.
    """

    headline: str
    leagues: list[AISummaryLeague]
    season_note: str
    provenance: AIProvenance

    def __post_init__(self) -> None:
        """Validate the narrative after construction."""
        self.validate()

    def validate(self) -> None:
        """Validate the narrative."""
        if not self.headline.strip():
            raise DataValidationError("Headline cannot be empty")

        if not self.leagues:
            raise DataValidationError("Narrative must contain at least one league")

        if not self.season_note.strip():
            raise DataValidationError("Season note cannot be empty")


@dataclass(frozen=True)
class AIChampionshipTake:
    """
    The championship report's narrative: one flat take, no league sections.

    The report is a free-for-all between the division winners, so there is
    nothing to split per division and nothing to match (FR-015).
    """

    headline: str
    paragraphs: list[str]
    bullets: list[str]
    season_note: str
    provenance: AIProvenance

    def __post_init__(self) -> None:
        """Validate the take after construction."""
        if not self.headline.strip():
            raise DataValidationError("Headline cannot be empty")

        if not self.paragraphs:
            raise DataValidationError("Championship take must contain at least one paragraph")

        for paragraph in self.paragraphs:
            if not paragraph.split():
                raise DataValidationError("Paragraph must contain at least one word")

        for bullet in self.bullets:
            if not bullet.strip():
                raise DataValidationError("Bullet cannot be empty")

        if not self.season_note.strip():
            raise DataValidationError("Season note cannot be empty")


@dataclass(frozen=True)
class AITeamLine:
    """One team's season, in a sentence or two (FR-016)."""

    league: str
    team: str
    line: str

    def __post_init__(self) -> None:
        """Validate the line after construction."""
        if not self.league.strip():
            raise DataValidationError("Team line league cannot be empty")

        if not self.team.strip():
            raise DataValidationError("Team line team cannot be empty")

        if not self.line.strip():
            raise DataValidationError("Team line cannot be empty")


@dataclass(frozen=True)
class AIRecapTake:
    """
    The season recap's narrative: overview, divisions, and a line per team.

    ``teams`` may be empty, and only then does provenance say the block was
    dropped: the recap still ships (FR-016).
    """

    headline: str
    overview: list[str]
    leagues: list[AISummaryLeague]
    teams: list[AITeamLine]
    season_note: str
    provenance: AIProvenance

    def __post_init__(self) -> None:
        """Validate the recap after construction."""
        if not self.headline.strip():
            raise DataValidationError("Headline cannot be empty")

        if not self.overview:
            raise DataValidationError("Recap must contain at least one overview paragraph")

        for paragraph in self.overview:
            if not paragraph.split():
                raise DataValidationError("Overview paragraph must contain at least one word")

        if not self.leagues:
            raise DataValidationError("Recap must contain at least one league")

        if not self.season_note.strip():
            raise DataValidationError("Season note cannot be empty")


@dataclass(frozen=True)
class AISummaryUnavailable:
    """
    The narrative could not be produced; the report ships without it.

    ``reason`` names what failed and never contains the API key, the response
    body or an endpoint path.
    """

    reason: str

    def __post_init__(self) -> None:
        """Validate the reason after construction."""
        if not self.reason.strip():
            raise DataValidationError("Unavailable reason cannot be empty")

    @property
    def notice(self) -> str:
        """Return the one-line notice every format renders in place of the section."""
        return f"AI summary unavailable: {self.reason}. The report is unaffected."


# Runtime alias, so typing.Union rather than ``X | Y`` (Python 3.9 target).
AISummaryResult = Union[AISummary, AISummaryUnavailable]
# The weekly and championship formatters render whichever take their report has.
AIReportNarrative = Union[AISummary, AIChampionshipTake, AISummaryUnavailable]
# The season recap's formatters render its own extended take.
AIRecapResult = Union[AIRecapTake, AISummaryUnavailable]
