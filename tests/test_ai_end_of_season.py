"""Tests for the two end-of-season narratives (FR-015, FR-016)."""

from __future__ import annotations

import json
from typing import TypedDict

import pytest
from ai_fakes import (
    LEAGUE_A,
    FakeAIClient,
    FakeMemoryStore,
    SequenceAIClient,
    make_championship,
    make_championship_take,
    make_memory_archive,
    make_season_summary,
)

from ff_tracker.championship import build_ai_take
from ff_tracker.config import AIMemoryConfig, AISummaryConfig
from ff_tracker.display import ConsoleFormatter, JsonFormatter
from ff_tracker.display.season_recap_console import SeasonRecapConsoleFormatter
from ff_tracker.display.season_recap_email import SeasonRecapEmailFormatter
from ff_tracker.display.season_recap_json import SeasonRecapJsonFormatter
from ff_tracker.display.season_recap_sheets import SeasonRecapSheetsFormatter
from ff_tracker.exceptions import AIHTTPError, ConfigurationError
from ff_tracker.models import (
    AIChampionshipTake,
    AIRecapTake,
    AISummaryUnavailable,
    SeasonSummary,
)
from ff_tracker.services.ai_memory import MemorySession
from ff_tracker.services.ai_summary_service import (
    CHAMPIONSHIP_SYSTEM_PROMPT,
    RECAP_INSTRUCTIONS_HEADING,
    RECAP_SYSTEM_PROMPT,
    AISummaryService,
)


def _config(
    *,
    user_prompt: str = "",
    recap_user_prompt: str = "",
    recap_max_tokens: int = 12345,
) -> AISummaryConfig:
    """Enabled settings whose recap budget is deliberately not the default."""
    return AISummaryConfig(
        enabled=True,
        api_key="test-key",
        user_prompt=user_prompt,
        recap_user_prompt=recap_user_prompt,
        recap_max_tokens=recap_max_tokens,
    )


def _flat_response() -> str:
    """A valid championship reply."""
    return json.dumps(
        {
            "headline": "One scoreline settled the whole thing",
            "paragraphs": ["Butt Fumble's 155.20 was the high-water mark of the week."],
            "bullets": ["Second place finished 15.15 back"],
            "season_note": "See you in August.",
        }
    )


class RecapTeamPayload(TypedDict):
    """One team entry in the recap reply this module builds."""

    league: str
    team: str
    line: str


class RecapPayload(TypedDict):
    """A recap reply, shaped as the contract requires."""

    headline: str
    overview: list[str]
    leagues: list[dict[str, object]]
    teams: list[RecapTeamPayload]
    season_note: str


def _standings_order(summary: SeasonSummary) -> list[tuple[str, str]]:
    """Every team in the order the recap renders it: division, then standings."""
    ordered: list[tuple[str, str]] = []
    for division in summary.regular_season.final_standings:
        ranked = sorted(division.teams, key=lambda team: (team.wins, team.points_for), reverse=True)
        ordered.extend((division.name, team.name) for team in ranked)
    return ordered


def _recap_payload(
    summary: SeasonSummary,
    *,
    reverse: bool = False,
    drop: tuple[str, str] | None = None,
) -> RecapPayload:
    """A valid recap reply covering every team unless told to drop one."""
    leagues: list[dict[str, object]] = [
        {"league": division.name, "paragraphs": [f"{division.name} had a season."], "bullets": []}
        for division in summary.regular_season.final_standings
    ]
    teams = [
        RecapTeamPayload(league=league, team=team, line=f"{team} did a thing in the {league}.")
        for league, team in _standings_order(summary)
        if (league, team) != drop
    ]
    if reverse:
        teams = list(reversed(teams))

    return RecapPayload(
        headline="A long autumn, one champion",
        overview=["Three divisions, fourteen weeks, and one scoreline at the end."],
        leagues=leagues,
        teams=teams,
        season_note="Same time next year.",
    )


class TestChampionshipTake:
    def test_the_switch_off_makes_no_take_and_no_call(self) -> None:
        assert build_ai_take(AISummaryConfig(), make_championship()) is None

    def test_digest_carries_the_leaderboard_and_nothing_else(self) -> None:
        client = FakeAIClient(_flat_response())
        take = AISummaryService(_config(), client).generate_championship(make_championship())

        assert isinstance(take, AIChampionshipTake)
        request = client.requests[0]
        digest = json.loads(request.user_message)
        assert digest["mode"] == "championship"
        assert digest["week"] == 17
        assert [entry["team"] for entry in digest["leaderboard"]] == [
            "Butt Fumble",
            "Caserta Chumps",
        ]
        assert digest["champion"]["margin_over_runner_up"] == pytest.approx(15.15)
        assert "finals" not in digest
        assert "standings" not in digest
        assert request.max_tokens == 16000
        assert CHAMPIONSHIP_SYSTEM_PROMPT.splitlines()[0] in request.system_prompt
        assert take.provenance.memory_read is None
        assert take.provenance.team_lines is None

    def test_the_end_of_season_prompt_reaches_the_championship_take(self) -> None:
        client = FakeAIClient(_flat_response())

        AISummaryService(
            _config(recap_user_prompt="Be kind to Dave."), client
        ).generate_championship(make_championship())

        prompt = client.requests[0].system_prompt
        assert f"{RECAP_INSTRUCTIONS_HEADING}\nBe kind to Dave." in prompt

    def test_renderers_show_one_flat_body(self) -> None:
        take = make_championship_take()
        leaderboard = make_championship()

        console = ConsoleFormatter(2026).format_output(
            divisions=[], challenges=[], current_week=17, championship=leaderboard, ai_summary=take
        )
        assert "COMMISSIONER'S TAKE" in console
        assert take.paragraphs[0] in console
        assert f"── {LEAGUE_A} ──" not in console

        document = json.loads(
            JsonFormatter(2026).format_output(
                divisions=[],
                challenges=[],
                current_week=17,
                championship=leaderboard,
                ai_summary=take,
            )
        )["ai_summary"]
        assert document["paragraphs"] == take.paragraphs
        assert "leagues" not in document

    def test_a_failed_take_is_the_notice_not_the_report(self) -> None:
        client = FakeAIClient(error=AIHTTPError(status=500, host="example.test", model="m"))
        take = AISummaryService(_config(), client).generate_championship(make_championship())

        assert isinstance(take, AISummaryUnavailable)
        assert take.reason.startswith("HTTP 500")

    def test_a_gateway_failure_then_success_retries_once(self) -> None:
        """AC-041: the championship path spends the same shared retry."""
        client = SequenceAIClient(
            AIHTTPError(status=504, host="example.test", model="m"), _flat_response()
        )

        take = AISummaryService(_config(), client).generate_championship(make_championship())

        assert isinstance(take, AIChampionshipTake)
        assert len(client.requests) == 2
        assert client.requests[0] is client.requests[1]
        assert take.provenance.attempts == 2


class TestRecapTake:
    def test_digest_carries_the_whole_season(self) -> None:
        summary = make_season_summary()
        client = FakeAIClient(json.dumps(_recap_payload(summary)))

        take = AISummaryService(_config(), client).generate_recap(summary)

        assert isinstance(take, AIRecapTake)
        request = client.requests[0]
        digest = json.loads(request.user_message)
        assert digest["mode"] == "season_recap"
        assert digest["structure"]["championship_week"] == 17
        assert len(digest["leagues"]) == summary.total_divisions
        assert digest["leagues"][0]["history"]["weeks_included"] == list(range(1, 7))
        assert digest["playoffs"][0]["round"] == "Semifinals"
        assert digest["championship"]["entries"][0]["team"] == "Butt Fumble"
        assert len(digest["season_challenges"]) == 5
        assert "player" not in json.dumps(digest).lower()
        assert request.max_tokens == 12345
        assert RECAP_SYSTEM_PROMPT.splitlines()[0] in request.system_prompt
        assert take.provenance.team_lines == "rendered"

    def test_team_lines_render_in_our_order_whatever_the_reply_said(self) -> None:
        summary = make_season_summary()
        client = FakeAIClient(json.dumps(_recap_payload(summary, reverse=True)))

        take = AISummaryService(_config(), client).generate_recap(summary)

        assert isinstance(take, AIRecapTake)
        assert [(line.league, line.team) for line in take.teams] == _standings_order(summary)
        by_key = {(line.league, line.team): line.line for line in take.teams}
        assert by_key[("MM Driveway Surfers", "Butt Fumble")] == (
            "Butt Fumble did a thing in the MM Driveway Surfers."
        )

    def test_a_missing_team_is_retried_then_dropped(self) -> None:
        summary = make_season_summary()
        missing = _standings_order(summary)[0]
        client = FakeAIClient(json.dumps(_recap_payload(summary, drop=missing)))

        take = AISummaryService(_config(), client).generate_recap(summary)

        assert isinstance(take, AIRecapTake)
        assert len(client.requests) == 2
        assert take.teams == []
        assert take.provenance.team_lines == "dropped"
        assert take.provenance.attempts == 2
        assert take.overview

    def test_a_gateway_then_incomplete_teams_drops_the_block(self) -> None:
        """AC-042: the gateway error spends the retry, so incompleteness drops."""
        summary = make_season_summary()
        missing = _standings_order(summary)[0]
        client = SequenceAIClient(
            AIHTTPError(status=504, host="example.test", model="m"),
            json.dumps(_recap_payload(summary, drop=missing)),
        )

        take = AISummaryService(_config(), client).generate_recap(summary)

        assert isinstance(take, AIRecapTake)
        assert len(client.requests) == 2
        assert take.teams == []
        assert take.provenance.team_lines == "dropped"
        assert take.provenance.attempts == 2

    def test_incomplete_teams_then_a_gateway_failure_is_the_notice(self) -> None:
        """AC-042: no narrative renders on the second failure, so nothing drops."""
        summary = make_season_summary()
        missing = _standings_order(summary)[0]
        client = SequenceAIClient(
            json.dumps(_recap_payload(summary, drop=missing)),
            AIHTTPError(status=504, host="example.test", model="m"),
        )

        take = AISummaryService(_config(), client).generate_recap(summary)

        assert isinstance(take, AISummaryUnavailable)
        assert take.reason == "HTTP 504 (model m at example.test)"
        assert len(client.requests) == 2

    def test_an_unknown_team_is_ignored_and_does_not_break_the_block(self) -> None:
        summary = make_season_summary()
        payload = _recap_payload(summary)
        payload["teams"].append({"league": LEAGUE_A, "team": "Ghost Team", "line": "It was not."})

        take = AISummaryService(_config(), FakeAIClient(json.dumps(payload))).generate_recap(
            summary
        )

        assert isinstance(take, AIRecapTake)
        assert take.provenance.team_lines == "rendered"
        assert len(take.teams) == len(_standings_order(summary))
        assert all(line.team != "Ghost Team" for line in take.teams)

    def test_a_long_line_is_cut_and_recorded(self) -> None:
        summary = make_season_summary()
        payload = _recap_payload(summary)
        payload["teams"][0]["line"] = " ".join(["word"] * 60)

        take = AISummaryService(_config(), FakeAIClient(json.dumps(payload))).generate_recap(
            summary
        )

        assert isinstance(take, AIRecapTake)
        assert take.teams[0].line.endswith("…")
        assert len(take.teams[0].line.split()) == 40
        assert take.provenance.truncated is True

    def test_recap_reads_memory_and_never_writes_it(self) -> None:
        summary = make_season_summary()
        memory = AIMemoryConfig(gist_id="gist-id", gist_token="gist-token")
        store = FakeMemoryStore(make_memory_archive())
        session = MemorySession(memory, 2026, None, store)
        client = FakeAIClient(json.dumps(_recap_payload(summary)))

        take = AISummaryService(_config(), client, session).generate_recap(summary)

        assert isinstance(take, AIRecapTake)
        assert store.read_calls == 1
        assert store.write_calls == 0
        assert take.provenance.memory_read == "ok"
        assert take.provenance.memory_weeks == [1, 2, 3, 4, 5, 6]
        assert take.provenance.memory_write is None
        assert "### MEMORY" in client.requests[0].system_prompt

    def test_recap_renders_its_section_at_the_top(self) -> None:
        summary = make_season_summary()
        take = AISummaryService(
            _config(), FakeAIClient(json.dumps(_recap_payload(summary)))
        ).generate_recap(summary)
        assert isinstance(take, AIRecapTake)

        console = SeasonRecapConsoleFormatter(2026).format(summary, take)
        assert "COMMISSIONER'S TAKE" in console
        assert console.index("COMMISSIONER'S TAKE") < console.index("REGULAR SEASON DIVISION")
        for line in take.teams:
            assert f"{line.team}: {line.line}" in console

        sheets = SeasonRecapSheetsFormatter(2026).format(summary, take)
        assert "AI SUMMARY (AI-GENERATED)" in sheets
        assert "TEAM:\t" in sheets

        document = json.loads(SeasonRecapJsonFormatter(2026).format(summary, take))
        assert document["ai_summary"]["provenance"]["team_lines"] == "rendered"
        assert "memory_write" not in document["ai_summary"]["provenance"]

    def test_the_recap_email_wraps_team_names_only_when_a_take_exists(self) -> None:
        summary = make_season_summary()
        take = AISummaryService(
            _config(), FakeAIClient(json.dumps(_recap_payload(summary)))
        ).generate_recap(summary)
        assert isinstance(take, AIRecapTake)

        html = SeasonRecapEmailFormatter(2026).format(summary, take)
        assert f'<span class="ai-team">{take.teams[0].team}</span>' in html
        assert ".ai-team {" in html

        without = SeasonRecapEmailFormatter(2026).format(summary)
        assert ".ai-team {" not in without

    def test_feature_off_leaves_the_recap_unchanged(self) -> None:
        summary = make_season_summary()
        formatter = SeasonRecapConsoleFormatter(2026)
        assert formatter.format(summary, None) == formatter.format(summary)


class TestRecapPrompt:
    def test_recap_prompt_is_a_second_block_after_the_standing_one(self) -> None:
        summary = make_season_summary()
        client = FakeAIClient(json.dumps(_recap_payload(summary)))
        config = _config(user_prompt="Be dry.", recap_user_prompt="Say something kind about Dave.")

        AISummaryService(config, client).generate_recap(summary)

        prompt = client.requests[0].system_prompt
        assert "### COMMISSIONER'S INSTRUCTIONS\nBe dry." in prompt
        assert f"{RECAP_INSTRUCTIONS_HEADING}\nSay something kind about Dave." in prompt
        assert prompt.index("### COMMISSIONER'S INSTRUCTIONS") < prompt.index(
            RECAP_INSTRUCTIONS_HEADING
        )

    def test_an_oversized_recap_prompt_names_itself(self) -> None:
        with pytest.raises(ConfigurationError, match="AI_RECAP_USER_PROMPT"):
            AISummaryConfig(
                enabled=True,
                api_key="k",
                recap_user_prompt="x" * 51,
                max_prompt_chars=50,
            )

    def test_a_bad_recap_budget_is_a_configuration_error(self) -> None:
        with pytest.raises(ConfigurationError, match="AI_RECAP_MAX_TOKENS"):
            AISummaryConfig(enabled=True, api_key="k", recap_max_tokens=0)
