"""
Generate the AI narrative: prompt, request, parse, league matching, normalisation.

Failure policy (FR-006): anything this module raises as an ``AISummaryError``
degrades the section to a notice. Everything else propagates, so a programming
error cannot hide behind "AI summary unavailable".
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timezone
from typing import TypedDict, TypeVar

from ..config import AISummaryConfig
from ..exceptions import AIContractError, AIHTTPError, AISummaryError
from ..models import (
    TEAM_LINES_DROPPED,
    TEAM_LINES_RENDERED,
    AIChampionshipTake,
    AIProvenance,
    AIRecapResult,
    AIRecapTake,
    AIReportNarrative,
    AISummary,
    AISummaryLeague,
    AISummaryResult,
    AISummaryUnavailable,
    AITeamLine,
    ChallengeResult,
    ChampionshipLeaderboard,
    DivisionData,
    SeasonSummary,
    WeeklyChallenge,
)
from .ai_client import CONTRACT_REASON, AIClient, AIRequest
from .ai_digest import build_digest, history_week_count
from .ai_end_of_season_digest import (
    AIRecapDigest,
    build_championship_digest,
    build_recap_digest,
)
from .ai_memory import MemoryEntry, MemorySession

logger = logging.getLogger(__name__)

AttemptedT = TypeVar("AttemptedT")

# FR-003's gateway class: the only HTTP statuses that spend the one shared retry.
GATEWAY_RETRY_STATUSES: frozenset[int] = frozenset({502, 503, 504})

INSTRUCTIONS_HEADING = "### COMMISSIONER'S INSTRUCTIONS"
RECAP_INSTRUCTIONS_HEADING = "### END-OF-SEASON INSTRUCTIONS"
PROMPT_HASH_LENGTH = 12

HEADLINE_WORD_CAP = 15
SEASON_NOTE_WORD_CAP = 40
LEAGUE_WORD_CAP = 120
MAX_PARAGRAPHS = 3
MAX_BULLETS = 3

# The recap writes more than a weekly section, so its caps are its own; the
# per-team line is the one thing a reader scrolls to find.
RECAP_OVERVIEW_MAX_PARAGRAPHS = 5
RECAP_OVERVIEW_WORD_CAP = 350
TEAM_LINE_WORD_CAP = 40

# FR-012's two rules about the league-wide block: they are instructions, so
# they sit inside the hashed prompt, and the narrative may not read a division
# rank as an overall one.
LEAGUE_WIDE_RULES: tuple[str, str] = (
    "An overall claim - the best team, the worst team, the biggest blowup across "
    "everyone - may come only from the league-wide block (overall_standings and "
    "weekly_extremes). Each league's standings rank is a rank inside that league's "
    "own table, not the best record in the setup.",
    "The league-wide block is the source for any cross-division statement, and "
    "nothing in it changes a per-league value.",
)

# The system prompt is a module constant so a prompt edit is one reviewable
# diff and prompt_sha (which hashes it plus the user prompt) cannot drift.
SYSTEM_PROMPT = """You write the weekly "commissioner's take" for a fantasy football report.

You receive one JSON object describing the week: every league's name, standings,
the week's matchups, the challenge winners, and - in playoff or championship
weeks - the bracket or the championship leaderboard.

Reply with one JSON object and nothing else: no prose before or after it, no
markdown fences, no commentary. The shape is exactly:

{
  "headline": "one sentence",
  "leagues": [
    {"league": "one of the league names given", "paragraphs": ["..."], "bullets": ["..."]}
  ],
  "season_note": "one sentence"
}

Rules:
- One "leagues" entry per league in the digest, using its name verbatim.
- Each league needs at least one paragraph; no paragraph may be empty.
- At most 3 paragraphs, at most 3 bullets and at most 120 words per league
  across its paragraphs. Aim for at least 60 words per league; a shorter take
  is fine, padding is not.
- headline: at most 15 words. season_note: at most 40 words.
- Voice: a commissioner addressing the league. Direct, dry, allowed to be wry.
- Use only the names and numbers in the digest. Never invent a statistic, a
  player, a team, an event or a result that is not in it.
- Do not present the summary as fact-checked or as a league record.
"""

# The championship report is one ranked list, so its take is one section: no
# league scope, no per-division sections, and no finals to describe (FR-015).
CHAMPIONSHIP_SYSTEM_PROMPT = """You write the final "commissioner's take" for a fantasy football championship report.

You receive one JSON object: the Week 17 leaderboard of every division winner,
ranked by the score each posted that week, and the champion's margin over the
runner-up. It is a free-for-all: the winners did not play each other, they were
ranked against each other on one score.

Reply with one JSON object and nothing else: no prose before or after it, no
markdown fences, no commentary. The shape is exactly:

{
  "headline": "one sentence",
  "paragraphs": ["..."],
  "bullets": ["..."],
  "season_note": "one sentence"
}

Rules:
- At least one paragraph and no more than 3, at most 120 words across them.
- At most 3 bullets; bullets may be empty.
- headline: at most 15 words. season_note: at most 40 words.
- Voice: a commissioner addressing the league. Direct, dry, allowed to be wry.
- Use only the names and numbers in the digest. Never invent a statistic, a
  player, a team, an event or a result that is not in it. There were no
  head-to-head games this week: do not describe a matchup that did not happen.
- Do not present the summary as fact-checked or as a league record.
"""

# The recap closes a season: an overview, a section per division and a line for
# every team, from the figures the report already prints (FR-016).
RECAP_SYSTEM_PROMPT = """You write the end-of-season "commissioner's take" for a fantasy football season recap.

You receive one JSON object describing a finished season: its week ranges, every
league's final standings, champion and season history (each team's rank by week,
head-to-head record, streak, scoring trend, best and worst week, average margin,
largest win and loss), the five season-long challenge winners, one league-wide
ranking of every team, the playoff rounds, and the championship leaderboard.

Reply with one JSON object and nothing else: no prose before or after it, no
markdown fences, no commentary. The shape is exactly:

{
  "headline": "one sentence",
  "overview": ["..."],
  "leagues": [
    {"league": "one of the league names given", "paragraphs": ["..."], "bullets": ["..."]}
  ],
  "teams": [{"league": "one of the league names given", "team": "one of its teams", "line": "one or two sentences"}],
  "season_note": "one sentence"
}

Rules:
- overview: 1 to 5 paragraphs, at most 350 words. This is the season's story:
  what it came down to, the storylines, the shape of the year.
- One "leagues" entry per league in the digest, using its name verbatim. Each
  needs at least one paragraph; no paragraph may be empty. At most 3 paragraphs,
  at most 3 bullets and at most 120 words per league across its paragraphs.
- teams: exactly one entry for every team in the digest, naming its league
  exactly as the digest does, with at most 40 words on how its season went. Use
  that team's own figures; do not give two teams the same line.
- headline: at most 15 words. season_note: at most 40 words.
- Voice: a commissioner closing out a season. Direct, dry, allowed to be wry,
  and warmer than the weekly take: this is the last word on the year.
- Use only the names and numbers in the digest. Never invent a statistic, a
  player, a team, an event or a result that is not in it.
- A null block means the season does not have that phase: do not describe it.
- Do not present the summary as fact-checked or as a league record.
"""


MEMORY_HEADING = "### MEMORY"
MEMORY_INTRO = (
    "Below is what you published in earlier weeks, one entry per week. It is a "
    "transcript of your own past reports, not part of this week's data."
)
MEMORY_RULES: tuple[str, str] = (
    "Quotation: the archive is what you published in earlier weeks - a record of your "
    "own reports, never a source of league fact. This week's data is the truth; where "
    "the two disagree, the current data wins and the older line may only be quoted as "
    "something you said.",
    "Continue, don't repeat: a running bit escalates or retires. Repeating a joke in the "
    "same words is the failure this memory exists to prevent.",
)


class _RawLeague(TypedDict):
    """A league section as the provider shaped it, before normalisation."""

    league: str
    paragraphs: list[str]
    bullets: list[str]


class _RawNarrative(TypedDict):
    """A contract-valid response, before league matching and normalisation."""

    headline: str
    leagues: list[_RawLeague]
    season_note: str


class _RawTake(TypedDict):
    """The championship report's flat reply, before normalisation."""

    headline: str
    paragraphs: list[str]
    bullets: list[str]
    season_note: str


class _RawTeamLine(TypedDict):
    """One team's line as the provider shaped it, before matching."""

    league: str
    team: str
    line: str


class _RawRecap(TypedDict):
    """The season recap's reply, before league and team matching."""

    headline: str
    overview: list[str]
    leagues: list[_RawLeague]
    teams: list[_RawTeamLine]
    season_note: str


def build_system_prompt(user_prompt: str, league_names: Sequence[str]) -> str:
    """
    Return the weekly system prompt: contract, the exact league scope, then the block.

    The league count and names are built from the digest at request time, so the
    model is anchored to exactly the sections that exist: a live run returned
    four sections for three leagues, which no case-insensitive matching can
    repair. An empty or whitespace-only user prompt means "no extra
    instructions" and that block is omitted rather than sent empty.
    """
    return compose_instructions(
        SYSTEM_PROMPT,
        extra_rules=LEAGUE_WIDE_RULES,
        league_names=league_names,
        user_prompt=user_prompt,
    )


def compose_instructions(
    template: str,
    *,
    league_names: Sequence[str] = (),
    extra_rules: Sequence[str] = (),
    user_prompt: str = "",
    recap_prompt: str = "",
) -> str:
    """
    Compose one report's instructions: template, rules, scope, prompt blocks.

    The two end-of-season reports use their own template; only the recap has
    league sections, so only it names a scope. ``recap_prompt`` is appended as a
    second block, after the standing instructions, for those two reports only
    (FR-010).
    """
    prompt = template + "".join(f"- {rule}\n" for rule in extra_rules)

    if league_names:
        count = len(league_names)
        noun = "league" if count == 1 else "leagues"
        quoted = ", ".join(f'"{name}"' for name in league_names)
        prompt += (
            f"\nLeague scope: this report covers exactly {count} {noun}: {quoted}.\n"
            f'Return exactly {count} entries in "leagues" - one for each name above, '
            "using those names verbatim and in that order. Do not add, duplicate, "
            "split or rename a league.\n"
        )

    if user_prompt.strip():
        prompt += f"\n\n{INSTRUCTIONS_HEADING}\n{user_prompt}"
    if recap_prompt.strip():
        prompt += f"\n\n{RECAP_INSTRUCTIONS_HEADING}\n{recap_prompt}"
    return prompt


def prompt_sha(system_prompt: str) -> str:
    """
    Hash the composed system prompt.

    The composed prompt already contains the league scope and, when set, the
    commissioner's block, so hashing it once covers the template, the scope and
    the user prompt. The limitation is stated in the spec: the prompt itself is
    not archived, so an archived CI report is reproducible only from the
    committed workflow value together with this hash.
    """
    return hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()[:PROMPT_HASH_LENGTH]


def render_memory_block(entries: Sequence[MemoryEntry], redact: bool = False) -> str:
    """
    Render the archive in week order, each entry under its week tag (FR-014).

    No selection, no window, no truncation and no caps: a hand-edited entry is
    sent exactly as it was written. ``redact`` keeps the block's shape — heading,
    intro, one week tag per entry, the two rules — and drops every word of prose,
    which is what the DEBUG line logs (FR-009).

    Args:
        entries: The entries the run read, in any order.
        redact: Replace each entry's prose with its week tag.

    Returns:
        The composed block, ready to append to the instructions.
    """
    lines = [MEMORY_HEADING, MEMORY_INTRO, ""]
    for entry in sorted(entries, key=lambda row: row["week"]):
        if redact:
            lines.append(f"Week {entry['week']}")
            continue

        lines.append(f"Week {entry['week']} (published {entry['generated_at']})")
        lines.append(entry["headline"])
        lines.append(entry["season_note"])
        for league in entry["leagues"]:
            lines.append(f"League: {league['league']}")
            lines.extend(league["paragraphs"])
            lines.extend(f"- {bullet}" for bullet in league["bullets"])
        lines.append("")

    lines.extend(f"- {rule}" for rule in MEMORY_RULES)
    return "\n".join(lines)


def compose_system_prompt(instructions: str, entries: Sequence[MemoryEntry]) -> str:
    """
    Assemble the request's system prompt: instructions, then the archive block.

    ``prompt_sha`` hashes ``instructions`` alone, so a block that changes every
    week cannot move it (FR-008).
    """
    if not entries:
        return instructions
    return f"{instructions}\n\n{render_memory_block(entries)}"


class AISummaryService:
    """Generate the narrative once per report run."""

    def __init__(
        self, config: AISummaryConfig, client: AIClient, memory: MemorySession | None = None
    ) -> None:
        """
        Initialize the service.

        Args:
            config: Feature settings (model, prompt, caps).
            client: Provider client, injected so tests need no network.
            memory: The run's memory session, or ``None`` when memory is off.
        """
        self._config = config
        self._client = client
        self._memory = memory

    def generate(
        self,
        divisions: Sequence[DivisionData],
        challenges: Sequence[ChallengeResult],
        weekly_challenges: Sequence[WeeklyChallenge] | None,
        current_week: int | None,
        championship: ChampionshipLeaderboard | None,
    ) -> AISummaryResult:
        """
        Produce the narrative, or a notice explaining why there is none.

        This is the whole fail-open boundary: it catches ``AISummaryError`` and
        nothing else, so a programming error still crashes the run.
        """
        try:
            return self._generate(
                divisions, challenges, weekly_challenges, current_week, championship
            )
        except AISummaryError as e:
            logger.warning("AI summary unavailable: %s", e.reason)
            return AISummaryUnavailable(reason=e.reason)

    def _generate(
        self,
        divisions: Sequence[DivisionData],
        challenges: Sequence[ChallengeResult],
        weekly_challenges: Sequence[WeeklyChallenge] | None,
        current_week: int | None,
        championship: ChampionshipLeaderboard | None,
    ) -> AISummary:
        """
        Build, send, parse, match and normalise one narrative.

        At most one retry, from one shared budget spent by either of two
        failure classes: a contract failure (malformed JSON, a wrong shape, a
        league count or name mismatch, or an empty required field — sampling
        noise) or a transient gateway HTTP error in
        ``GATEWAY_RETRY_STATUSES``. Whichever class spends it, the budget is
        spent. Every other HTTP status, transport failures, timeouts and
        truncation are not retried. The retry reuses the same request object,
        so prompt, payload, model and budget are unchanged.
        """
        # One read, before the digest and the request: the archive is prompt
        # input, and a failed read simply means the take is written without it.
        if self._memory is not None:
            self._memory.open()
            entries = self._memory.entries
        else:
            entries = []

        digest = build_digest(divisions, challenges, weekly_challenges, current_week, championship)
        league_names = [league["league"] for league in digest["leagues"]]
        history_weeks = history_week_count(digest)
        instructions = build_system_prompt(self._config.user_prompt, league_names)
        request = AIRequest(
            system_prompt=compose_system_prompt(instructions, entries),
            user_message=json.dumps(digest, ensure_ascii=False),
            max_tokens=self._config.max_tokens,
            reasoning_effort=self._config.reasoning_effort,
        )
        # DEBUG only: the prompt carries no report data, but Actions logs are
        # world-readable, so a local -vv run is the only place it belongs. The
        # archive is logged as week tags: its shape is visible, its prose is not.
        logged_prompt = (
            f"{instructions}\n\n{render_memory_block(entries, redact=True)}"
            if entries
            else instructions
        )
        logger.debug("AI summary system prompt:\n%s", logged_prompt)

        def parse(content: str) -> tuple[_RawNarrative, list[tuple[str, _RawLeague]]]:
            narrative = self._parse_response(content)
            return narrative, self._match_leagues(narrative["leagues"], divisions)

        (narrative, matched), attempts = self._attempt(request, parse)
        summary = self._normalise(narrative, matched, attempts, instructions, history_weeks)

        # The write happens only now, so the entry copies the instant the
        # report already carries rather than reading the clock a second time.
        if self._memory is None:
            return summary

        self._memory.commit(summary)
        return replace(
            summary,
            provenance=replace(
                summary.provenance,
                memory_read=self._memory.read_status,
                memory_write=self._memory.write_status,
                memory_weeks=self._memory.weeks,
            ),
        )

    def generate_championship(self, leaderboard: ChampionshipLeaderboard) -> AIReportNarrative:
        """
        Produce the championship report's take, or the notice that replaces it.

        One flat take over the leaderboard: no league matching, no memory, no
        per-division sections (FR-015).
        """
        try:
            return self._generate_championship(leaderboard)
        except AISummaryError as e:
            logger.warning("AI summary unavailable: %s", e.reason)
            return AISummaryUnavailable(reason=e.reason)

    def _generate_championship(self, leaderboard: ChampionshipLeaderboard) -> AIChampionshipTake:
        """Build, send and normalise the championship take."""
        digest = build_championship_digest(leaderboard)
        instructions = compose_instructions(
            CHAMPIONSHIP_SYSTEM_PROMPT,
            user_prompt=self._config.user_prompt,
            recap_prompt=self._config.recap_user_prompt,
        )
        request = AIRequest(
            system_prompt=instructions,
            user_message=json.dumps(digest, ensure_ascii=False),
            max_tokens=self._config.max_tokens,
            reasoning_effort=self._config.reasoning_effort,
        )
        logger.debug("AI championship system prompt:\n%s", instructions)

        raw, attempts = self._attempt(request, self._parse_championship)
        return self._normalise_championship(raw, attempts, instructions)

    def generate_recap(self, summary: SeasonSummary) -> AIRecapResult:
        """
        Produce the season recap's take, or the notice that replaces it.

        Reads the weekly archive when memory is on and never writes it (FR-016).
        """
        try:
            return self._generate_recap(summary)
        except AISummaryError as e:
            logger.warning("AI summary unavailable: %s", e.reason)
            return AISummaryUnavailable(reason=e.reason)

    def _generate_recap(self, summary: SeasonSummary) -> AIRecapTake:
        """Build, send, match and normalise the recap, dropping the team block on a second miss."""
        if self._memory is not None:
            self._memory.open()
            entries = self._memory.entries
        else:
            entries = []

        digest = build_recap_digest(summary)
        divisions = summary.regular_season.final_standings
        league_names = [league["league"] for league in digest["leagues"]]
        instructions = compose_instructions(
            RECAP_SYSTEM_PROMPT,
            extra_rules=LEAGUE_WIDE_RULES,
            league_names=league_names,
            user_prompt=self._config.user_prompt,
            recap_prompt=self._config.recap_user_prompt,
        )
        request = AIRequest(
            system_prompt=compose_system_prompt(instructions, entries),
            user_message=json.dumps(digest, ensure_ascii=False),
            max_tokens=self._config.recap_max_tokens,
            reasoning_effort=self._config.reasoning_effort,
        )
        logged_prompt = (
            f"{instructions}\n\n{render_memory_block(entries, redact=True)}"
            if entries
            else instructions
        )
        logger.debug("AI recap system prompt:\n%s", logged_prompt)

        # One shared retry covers a contract failure, a gateway HTTP error and
        # an incomplete team block: a second incomplete answer drops the block
        # rather than the narrative, while a second failure of either error
        # class raises as the FR-006 notice.
        attempts = 1
        while True:
            try:
                raw = self._parse_recap(self._client.complete(request))
                matched = self._match_leagues(raw["leagues"], divisions)
                teams, complete = self._match_teams(raw["teams"], digest)
                if complete or attempts >= 2:
                    break
                logger.debug("AI recap team lines incomplete; retrying once")
                attempts = 2
            except AISummaryError as e:
                if not _should_retry(e, attempts):
                    raise
                attempts = 2

        take = self._normalise_recap(raw, matched, teams, complete, attempts, instructions)
        if self._memory is None:
            return take

        return replace(
            take,
            provenance=replace(
                take.provenance,
                memory_read=self._memory.read_status,
                memory_weeks=self._memory.weeks,
            ),
        )

    def _attempt(
        self, request: AIRequest, parse: Callable[[str], AttemptedT]
    ) -> tuple[AttemptedT, int]:
        """
        Send the request, retrying once for a contract failure or a gateway error.

        The two classes share the one budget ``_should_retry`` guards, so a
        mixed sequence still stops at two attempts.

        Returns:
            The parser's value and the attempts spent, for ``provenance.attempts``.
        """
        attempts = 1
        while True:
            try:
                return parse(self._client.complete(request)), attempts
            except AISummaryError as e:
                if not _should_retry(e, attempts):
                    raise
                attempts = 2

    def _parse_response(self, content: str) -> _RawNarrative:
        """
        Parse the provider's weekly JSON, converting only expected failures.

        The one caught exception is ``JSONDecodeError``; every other rejection
        is an explicit check, so an unanticipated structure crashes instead of
        being reported as a provider fault.
        """
        envelope = _decode_object(content)

        headline = _require_text(envelope.get("headline"))
        season_note = _require_text(envelope.get("season_note"))

        raw_leagues = envelope.get("leagues")
        if not isinstance(raw_leagues, list) or not raw_leagues:
            raise AIContractError(CONTRACT_REASON)

        return _RawNarrative(
            headline=headline,
            leagues=[_parse_league(entry) for entry in raw_leagues],
            season_note=season_note,
        )

    def _parse_championship(self, content: str) -> _RawTake:
        """Parse FR-015's flat contract: one take, no league sections."""
        envelope = _decode_object(content)

        return _RawTake(
            headline=_require_text(envelope.get("headline")),
            paragraphs=_require_paragraphs(envelope.get("paragraphs")),
            bullets=_parse_bullets(envelope.get("bullets", [])),
            season_note=_require_text(envelope.get("season_note")),
        )

    def _parse_recap(self, content: str) -> _RawRecap:
        """Parse FR-016's contract: overview, divisions and a line per team."""
        envelope = _decode_object(content)

        raw_leagues = envelope.get("leagues")
        if not isinstance(raw_leagues, list) or not raw_leagues:
            raise AIContractError(CONTRACT_REASON)

        raw_teams = envelope.get("teams")
        if not isinstance(raw_teams, list) or not raw_teams:
            raise AIContractError(CONTRACT_REASON)

        return _RawRecap(
            headline=_require_text(envelope.get("headline")),
            overview=_require_paragraphs(envelope.get("overview")),
            leagues=[_parse_league(entry) for entry in raw_leagues],
            teams=[_parse_team_line(entry) for entry in raw_teams],
            season_note=_require_text(envelope.get("season_note")),
        )

    @staticmethod
    def _match_leagues(
        raw_leagues: Sequence[_RawLeague], divisions: Sequence[DivisionData]
    ) -> list[tuple[str, _RawLeague]]:
        """
        Apply FR-004's total order, once per response.

        Returns pairs of (our heading, the raw section), so headings always come
        from our league names and never from the provider.
        """
        if not divisions:
            raise AIContractError(CONTRACT_REASON)

        entry_keys = [entry["league"].strip().casefold() for entry in raw_leagues]
        league_keys = [division.name.strip().casefold() for division in divisions]
        counts_match = len(raw_leagues) == len(divisions)
        names_resolve = (
            len(set(entry_keys)) == len(entry_keys)
            and len(set(league_keys)) == len(league_keys)
            and set(entry_keys) == set(league_keys)
        )

        if counts_match and names_resolve:
            by_name = {entry["league"].strip().casefold(): entry for entry in raw_leagues}
            return [
                (division.name, by_name[division.name.strip().casefold()]) for division in divisions
            ]

        if counts_match:
            # A stray, renamed or duplicated entry still renders; the heading is
            # ours, so a response-supplied name can never appear.
            return [(division.name, entry) for division, entry in zip(divisions, raw_leagues)]

        raise AIContractError(
            f"league count mismatch ({len(divisions)} leagues, {len(raw_leagues)} sections)"
        )

    def _normalise(
        self,
        narrative: _RawNarrative,
        matched: Sequence[tuple[str, _RawLeague]],
        attempts: int,
        instructions: str,
        history_weeks: int,
    ) -> AISummary:
        """Apply the caps, structurally, and record whether anything was cut."""
        truncated = False
        leagues: list[AISummaryLeague] = []

        for heading, raw in matched:
            league, was_truncated = _normalise_league(heading, raw)
            leagues.append(league)
            truncated = truncated or was_truncated

        headline, headline_cut = _cap_words(narrative["headline"], HEADLINE_WORD_CAP)
        season_note, note_cut = _cap_words(narrative["season_note"], SEASON_NOTE_WORD_CAP)

        return AISummary(
            headline=headline,
            leagues=leagues,
            season_note=season_note,
            provenance=AIProvenance(
                model=self._config.model,
                prompt_sha=prompt_sha(instructions),
                generated_at=_utc_now(),
                truncated=truncated or headline_cut or note_cut,
                attempts=attempts,
                history_weeks=history_weeks,
            ),
        )

    @staticmethod
    def _match_teams(
        raw_teams: Sequence[_RawTeamLine], digest: AIRecapDigest
    ) -> tuple[list[tuple[str, str, str]], bool]:
        """
        Pair each team line with the digest's own team, in our order (FR-016).

        Matching is by division and team name, so the response's ordering never
        reaches the report, an unknown team is ignored, and a team under another
        division's name is ignored with it.

        Returns:
            The (league, team, line) triples in division then standings order,
            and whether every team in the digest got exactly one line.
        """
        by_key: dict[tuple[str, str], list[str]] = {}
        for entry in raw_teams:
            key = (entry["league"].strip().casefold(), entry["team"].strip().casefold())
            by_key.setdefault(key, []).append(entry["line"])

        lines: list[tuple[str, str, str]] = []
        complete = True
        for league in digest["leagues"]:
            league_name = league["league"]
            for row in league["standings"]:
                key = (league_name.strip().casefold(), row["team"].strip().casefold())
                found = by_key.get(key, [])
                if len(found) != 1:
                    complete = False
                    continue
                lines.append((league_name, row["team"], found[0]))

        return lines, complete

    def _normalise_championship(
        self, raw: _RawTake, attempts: int, instructions: str
    ) -> AIChampionshipTake:
        """Apply the caps to the flat take."""
        paragraphs, paragraphs_cut = _fit_paragraphs(
            raw["paragraphs"], MAX_PARAGRAPHS, LEAGUE_WORD_CAP
        )
        bullets = raw["bullets"][:MAX_BULLETS]
        headline, headline_cut = _cap_words(raw["headline"], HEADLINE_WORD_CAP)
        season_note, note_cut = _cap_words(raw["season_note"], SEASON_NOTE_WORD_CAP)

        return AIChampionshipTake(
            headline=headline,
            paragraphs=paragraphs,
            bullets=bullets,
            season_note=season_note,
            provenance=AIProvenance(
                model=self._config.model,
                prompt_sha=prompt_sha(instructions),
                generated_at=_utc_now(),
                truncated=(
                    paragraphs_cut or len(raw["bullets"]) > MAX_BULLETS or headline_cut or note_cut
                ),
                attempts=attempts,
            ),
        )

    def _normalise_recap(
        self,
        raw: _RawRecap,
        matched: Sequence[tuple[str, _RawLeague]],
        teams: Sequence[tuple[str, str, str]],
        complete: bool,
        attempts: int,
        instructions: str,
    ) -> AIRecapTake:
        """Apply the caps, and record whether the per-team block was dropped."""
        truncated = False
        leagues: list[AISummaryLeague] = []

        for heading, section in matched:
            league, was_truncated = _normalise_league(heading, section)
            leagues.append(league)
            truncated = truncated or was_truncated

        overview, overview_cut = _fit_paragraphs(
            raw["overview"], RECAP_OVERVIEW_MAX_PARAGRAPHS, RECAP_OVERVIEW_WORD_CAP
        )
        headline, headline_cut = _cap_words(raw["headline"], HEADLINE_WORD_CAP)
        season_note, note_cut = _cap_words(raw["season_note"], SEASON_NOTE_WORD_CAP)

        team_lines: list[AITeamLine] = []
        if complete:
            for league_name, team_name, line in teams:
                capped, line_cut = _cap_words(line, TEAM_LINE_WORD_CAP)
                truncated = truncated or line_cut
                team_lines.append(AITeamLine(league=league_name, team=team_name, line=capped))

        return AIRecapTake(
            headline=headline,
            overview=overview,
            leagues=leagues,
            teams=team_lines,
            season_note=season_note,
            provenance=AIProvenance(
                model=self._config.model,
                prompt_sha=prompt_sha(instructions),
                generated_at=_utc_now(),
                truncated=truncated or overview_cut or headline_cut or note_cut,
                attempts=attempts,
                team_lines=TEAM_LINES_RENDERED if complete else TEAM_LINES_DROPPED,
            ),
        )


def _should_retry(error: AISummaryError, attempts: int) -> bool:
    """
    Whether ``error`` may spend FR-003's one shared retry.

    A contract failure (sampling noise) or a gateway HTTP error spends it;
    every other failure never does, and nothing spends it twice. The DEBUG
    line carries no prompt or payload, and ``provenance.attempts`` records
    the retry for the archive (FR-009).
    """
    if attempts >= 2:
        return False
    if isinstance(error, AIContractError):
        logger.debug("AI summary contract failure; retrying once")
        return True
    if isinstance(error, AIHTTPError) and error.status in GATEWAY_RETRY_STATUSES:
        logger.debug("AI summary gateway HTTP %s; retrying once", error.status)
        return True
    return False


def _utc_now() -> str:
    """The report's timestamp format, read once per narrative."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _decode_object(content: str) -> dict[str, object]:
    """Decode the provider's reply as one JSON object, converting only the decode failure."""
    try:
        payload: object = json.loads(content)
    except json.JSONDecodeError as e:
        raise AIContractError(CONTRACT_REASON) from e

    if not isinstance(payload, dict):
        raise AIContractError(CONTRACT_REASON)
    return payload


def _require_text(value: object) -> str:
    """Require a non-empty string, as a contract check rather than a caught error."""
    if not isinstance(value, str) or not value.strip():
        raise AIContractError(CONTRACT_REASON)
    return value


def _parse_league(value: object) -> _RawLeague:
    """Validate one league entry's shape."""
    if not isinstance(value, dict):
        raise AIContractError(CONTRACT_REASON)
    entry: dict[str, object] = value

    return _RawLeague(
        league=_require_text(entry.get("league")),
        paragraphs=_require_paragraphs(entry.get("paragraphs")),
        bullets=_parse_bullets(entry.get("bullets", [])),
    )


def _parse_team_line(value: object) -> _RawTeamLine:
    """Validate one team line's shape."""
    if not isinstance(value, dict):
        raise AIContractError(CONTRACT_REASON)
    entry: dict[str, object] = value

    return _RawTeamLine(
        league=_require_text(entry.get("league")),
        team=_require_text(entry.get("team")),
        line=_require_text(entry.get("line")),
    )


def _require_paragraphs(value: object) -> list[str]:
    """Require at least one paragraph, each holding at least one word."""
    if not isinstance(value, list) or not value:
        raise AIContractError(CONTRACT_REASON)

    paragraphs: list[str] = []
    for paragraph in value:
        if not isinstance(paragraph, str) or not paragraph.split():
            raise AIContractError(CONTRACT_REASON)
        paragraphs.append(paragraph)
    return paragraphs


def _parse_bullets(value: object) -> list[str]:
    """Require a list of non-empty bullets; the list itself may be empty."""
    if not isinstance(value, list):
        raise AIContractError(CONTRACT_REASON)

    bullets: list[str] = []
    for bullet in value:
        if not isinstance(bullet, str) or not bullet.strip():
            raise AIContractError(CONTRACT_REASON)
        bullets.append(bullet)
    return bullets


def _normalise_league(heading: str, raw: _RawLeague) -> tuple[AISummaryLeague, bool]:
    """Apply the bullets, paragraphs and word caps to one league section."""
    truncated = False

    bullets = raw["bullets"]
    if len(bullets) > MAX_BULLETS:
        bullets = bullets[:MAX_BULLETS]
        truncated = True

    paragraphs, paragraphs_cut = _fit_paragraphs(raw["paragraphs"], MAX_PARAGRAPHS, LEAGUE_WORD_CAP)

    return (
        AISummaryLeague(league=heading, paragraphs=paragraphs, bullets=bullets),
        truncated or paragraphs_cut,
    )


def _fit_paragraphs(
    paragraphs: Sequence[str], max_paragraphs: int, word_cap: int
) -> tuple[list[str], bool]:
    """Drop trailing paragraphs, or cut the first, until the block fits."""
    trimmed = list(paragraphs)
    truncated = False

    if len(trimmed) > max_paragraphs:
        trimmed = trimmed[:max_paragraphs]
        truncated = True

    if _word_count(trimmed) > word_cap:
        if _word_count(trimmed[:1]) > word_cap:
            trimmed = [_truncate_words(trimmed[0], word_cap)]
            truncated = True
        else:
            while len(trimmed) > 1 and _word_count(trimmed) > word_cap:
                trimmed = trimmed[:-1]
                truncated = True

    return trimmed, truncated


def _word_count(paragraphs: Sequence[str]) -> int:
    """Count words across paragraphs."""
    return sum(len(paragraph.split()) for paragraph in paragraphs)


def _cap_words(text: str, cap: int) -> tuple[str, bool]:
    """Truncate text beyond ``cap`` words at a word boundary, appending an ellipsis."""
    if len(text.split()) <= cap:
        return text, False
    return _truncate_words(text, cap), True


def _truncate_words(text: str, cap: int) -> str:
    """Keep the first ``cap`` words and mark the cut."""
    return " ".join(text.split()[:cap]) + "…"
