# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.6.3] - 2026-12-29

### Added - AI summary gateway retry
- **A transient gateway error now gets one retry.** HTTP 502, 503 or 504 from
  the provider spends the summary's one retry — the same budget a contract
  failure spends, never a second one — so a run makes at most two attempts in
  all three reports and re-sends the identical request. Added after run
  52555432619 failed the AI section with HTTP 504 while an immediate manual
  re-run succeeded. Every other HTTP status (including 500 and 410),
  transport errors, timeouts and truncation still make exactly one call, and
  a second gateway failure is the ordinary notice naming its status.

## [3.6.2] - 2026-12-29

### Changed - AI timeout default
- **The default socket-read timeout is longer.** `AI_SUMMARY_TIMEOUT` now
  defaults to `300` (was `120`), because the 2026-12-29 weekly run completed
  but the AI summary failed with `timed out after 120s` under the old bound,
  while manual runs after the reply-token bump had taken roughly 40 seconds
  and just under two minutes. The token budgets, model, `reasoning_effort`
  handling and retry behaviour are unchanged; a repository variable still
  overrides the default.

## [3.6.1] - 2026-12-22

### Changed - AI reply-token defaults
- **The default reply budgets are larger.** `AI_SUMMARY_MAX_TOKENS` now
  defaults to `16000` (was `8000`) and `AI_RECAP_MAX_TOKENS` to `32000` (was
  `16000`), because the report occasionally showed `AI summary unavailable:
  finish_reason=length. The report is unaffected.` when the configured reply
  budget was exhausted before the provider finished. `AI_SUMMARY_MAX_PROMPT_CHARS`
  (default `8000`) is unchanged, as are the model, timeout and retry behaviour;
  a repository variable still overrides either default.

## [3.6.0] - 2026-10-28 (Season Memory)

### Added - Season context in the take
- **The AI section now sees the season, not just the week.** Each league's block
  carries every team's rank week by week, head-to-head record, current streak,
  scoring trend, best and worst week, a signed average margin, and largest win
  and loss — all derived from games the report already loads, so there is no
  extra API call and no new setting. The newest week's ranks are taken verbatim
  from the standings the report prints, so the prose cannot quote a position
  that contradicts the table beside it.
- **A league-wide view for the shared headline.** Every team across divisions in
  one ranking, plus the week's highest and lowest score, biggest winning margin
  and closest game measured across all divisions. The ranking uses the same
  comparator the console's overall table prints, so the two cannot disagree, and
  a division's first place is never described as the best record in the setup.
  `provenance.history_weeks` records how many weeks the prompt carried.

### Added - AI memory (optional)
- **The weekly report can remember what it published.** With `AI_MEMORY_ENABLED`
  true and a secret gist configured, each run reads one `memory.json` before the
  narrative is generated and appends that week's published summary to it
  afterwards — one entry per week, verbatim, under a week tag. The whole archive
  goes into the prompt, so a running joke can escalate or retire instead of being
  repeated, and the take can cite an earlier week it already wrote about.
  Append-only with same-week replacement as the only mutation, so a hand edit in
  an earlier entry survives by construction; a file that does not parse is
  treated as no memory and never overwritten; a failed read suppresses the write
  rather than replacing the season with one entry. Off is the default and changes
  nothing. `provenance.memory_read`, `memory_write` and `memory_weeks` record
  what the store said and what the model was shown; no memory outcome changes an
  exit code, and a write failure warns once under Actions. See the README for the
  memory settings and the season-boundary retirement.
- **Test runs can read memory without advancing it.** `AI_MEMORY_WRITE` (default
  true), or the `update_memory` input on a manual workflow run, keeps the archive
  read-only for that run: the take is still written from what the season said,
  `memory_write` records `skipped`, and nothing is emitted as a failure. Made for
  dispatching the production workflow with the recipient pointed at a test
  address.

## [3.5.1] - 2026-10-21 (Lint Cleanup + AI Report Polish)

### Added - Email team-name highlighting
- **Team names inside the email's AI section are wrapped in a highlighted span**,
  so each manager can find their own team in the prose. Matching is
  case-insensitive and keeps the model's casing, longest name first so a prefix
  cannot win, whole names only, with every segment HTML-escaped so apostrophes
  and markup characters still render as text. The span carries only
  `class="ai-team"`; its weight and colour live in the email's stylesheet rule,
  so the colour comes from the new `email.ai_team_color` format
  argument (default `#0b57d0`); the other four formats and the failure notice are
  unchanged.

### Added - One-run AI prompt input
- **The weekly workflow's manual run accepts an `ai_summary_prompt` input** for
  that run's narrative instructions, with precedence
  `inputs.ai_summary_prompt` → `vars.AI_SUMMARY_USER_PROMPT` →
  `secrets.AI_SUMMARY_USER_PROMPT` → empty. An empty input falls through to the
  standing prompt rather than clearing it; dispatch inputs are single-line and
  visible in the run's inputs, so a multi-line or confidential prompt belongs in
  the variable or the secret.

### Changed - AI Summary settings come from repository variables
- **The optional AI settings are read from GitHub repository variables**
  (`AI_SUMMARY_BASE_URL`, `MODEL`, `TIMEOUT`, `MAX_TOKENS`,
  `REASONING_EFFORT`, `MAX_PROMPT_CHARS`, `USER_PROMPT`), so they are changed in
  repository settings instead of the workflow YAML; an unset variable renders
  empty and means "use the default". The prompt may live in a variable or a
  secret (`vars` wins), and a prompt that must not be published belongs in the
  secret because variables are not masked in logs. The committed
  `AI_SUMMARY_USER_PROMPT` block scalar is gone — the consequence is that the
  prompt is no longer in git, so an archived report's narration can be
  reproduced only from the variable or secret value together with `prompt_sha`.

### Changed - Lint cleanup and test type coverage
- **`ruff format` runs clean across the repository, and `mypy .` now checks all
  73 files with zero errors** — `tests/` is fully annotated with real narrowing
  and the `types-PyYAML` stubs instead of suppressions, and no runtime behavior
  changed.

## [3.5.0] - 2026-10-21 (AI Summary)

### Added - AI Summary (optional, `ff-tracker` only)
- **A labelled, AI-written "commissioner's take" between the weekly highlights
  and the season-long challenges**, in console, markdown, email and sheets (JSON
  keeps a top-level `ai_summary` key). Off by default, generated once per run and
  shared by every format the run produces. It never alters a deterministic value.
- **Fail-open by design:** an HTTP error, timeout, truncation or malformed
  response ships the full report with a one-line notice in the section's position
  and a `::warning::` under GitHub Actions. Configuration errors (enabled without
  a key, a bad timeout, an oversized prompt) still fail fast with exit 1.
- **New settings:** `AI_SUMMARY_ENABLED`, `AI_SUMMARY_API_KEY`,
  `AI_SUMMARY_BASE_URL`, `AI_SUMMARY_MODEL`, `AI_SUMMARY_TIMEOUT`,
  `AI_SUMMARY_MAX_TOKENS`, `AI_SUMMARY_REASONING_EFFORT`,
  `AI_SUMMARY_MAX_PROMPT_CHARS`, `AI_SUMMARY_USER_PROMPT` - see `.env.example`
  and the README. The weekly workflow enables the feature only when the key
  secret is present.
- **JSON gains a top-level `ai_summary`** object with the narrative and its
  provenance (`model`, `prompt_sha`, `generated_at`, `truncated`), or
  `{"error": <notice>}` when generation failed. Absent when the feature is off.

### Changed - AI Summary defaults and budget knobs
- **Default model is now `deepseek-v4.1-flash`.** `glm-5.3-flash` spends the
  whole 8000-token budget on reasoning for a real three-league digest
  (8000/8000 tokens, `content: null`, `finish_reason: length`); the new default
  completes the same digest in about 2,057 reasoning tokens and ~9 seconds.
  `glm-5.3-flash` remains selectable through `AI_SUMMARY_MODEL`.
- **`AI_SUMMARY_MAX_TOKENS`** (default `8000`) is sent as the request's
  `max_tokens` instead of a hard-coded value; a non-positive or non-integer value
  is a `ConfigurationError` naming the variable.
- **`AI_SUMMARY_REASONING_EFFORT`** (`low|medium|high`, case-insensitive, unset by
  default) sends `reasoning_effort` with the request; when unset or empty the key
  is omitted entirely. A non-standard extension: an endpoint that ignores it is
  not treated as a failure.

### Changed (breaking for JSON consumers)
- **JSON `playoff_status` names the current position, not an outcome.** The
  field now publishes `in_playoff_position` or `outside_playoff_position`.
  `qualified`/`eliminated` claimed a season outcome the field never computed -
  a 3-3 team ranked 5th in week 6 read as "eliminated". Consumers matching on
  the old strings must update.

### Fixed - `--env-file` is honoured
- **`--env-file` actually selects the file now.** The flag was advertised and
  ignored: the loaders always read `.env` from the working directory. It is
  plumbed through `load_environment`, `create_config` and the AI settings loader,
  so one file supplies `LEAGUE_IDS`, the ESPN cookies and `AI_SUMMARY_*` alike,
  and a path that was given but does not exist is a `ConfigurationError` naming
  it instead of a silent fallback. `ff-championship` and `ff-season-recap` accept
  the same flag.

### Fixed - Weekly challenge facts
- **Closest Game This Week names the game's winner.** The challenge took the
  first row of the closest matchup, so a team could win it by *losing* and the
  score read from the loser's side (`125.06 - 126.14 (Δ1.08)` for In JJ We
  Trust). It now reports the winning side (`126.14 - 125.06 (Δ1.08)`), and a
  genuine tie is labelled `Tie: A and B` with its description reading as a tie
  instead of naming one team.
- **Player highlights report a real league.** Top Scorer and Best-by-Position
  set `division: "N/A"` and hid the league in `additional_info["league_division"]`;
  `division` is now the winning player's league, like the six team challenges.
- **JSON weekly highlights separate team and player fields.** Team entries now
  publish `team_name` instead of putting a team name in `player_name`;
  `player_name` and `position` are absent for team entries, and the always-empty
  `fantasy_team` key is gone. The console and markdown playoff player tables read
  the same `additional_info["team"]` key, so their Team column shows the fantasy
  team instead of a blank or the league name.
- **JSON `points` is always typed.** It was a float in some entries and a
  formatted string in others; it is now a float for unsigned scores and `null`
  for formatted strings and signed projection deltas (`+9.82`). The formatted
  text stays in the new `value` field.

## [3.4.0] - 2026-09-29 (Email Standings Completeness)

### Changed - Email standings default to all teams
- **Email overall standings now list every team by default.** The hardcoded
  Top 20 cap in the cross-division standings table is gone; `email.max_teams`
  remains available to reintroduce a cap (`email.max_teams=10`). A value of `0`
  (the new default) means "no limit", as do `None` and negative values.
- **Adaptive section heading.** The email now says "Overall All Teams" when the
  table is complete and "Overall Top Teams" when it is truncated, so the label
  always matches the content.
- **`BaseFormatter._get_overall_top_teams()` accepts an unlimited limit.** The
  `limit` parameter is now `int | None`, where `None` (or `<= 0`) returns every
  team. Console, sheets, and markdown output still pass an explicit limit and
  are unchanged.

### Fixed - Weekly report schedule drift
- **Moved the weekly report cron from 10:00 UTC to 05:00 UTC** (Tuesday, ~1am
  EDT). The old slot was drifting 4-6 hours late under peak platform load
  once the NFL season ramped up, delivering reports in the early afternoon
  instead of early morning.

## [3.3.0] - 2025-12-29 (Season Recap Feature)

### Added - Season Recap 📊
- **New Command**: `ff-season-recap` - Generate comprehensive end-of-season summaries
  - Combines regular season results, playoffs, and championship into one cohesive report
  - Available in all 5 output formats (console, sheets, email, json, markdown)
  - Multi-output mode support (`--output-dir`) for generating all formats at once
  - Format arguments support (`--format-arg`) for customization

- **Complete Season Coverage**:
  - **Regular Season**: Division champions, final standings, and all 5 season challenge winners
  - **Playoff Brackets**: Semifinals (Week 15) and Finals (Week 16) with all matchups and winners
  - **Championship**: Week 17 leaderboard ranking all division winners, crowns overall champion

- **New Data Models** (`ff_tracker/models/season_summary.py`):
  - `SeasonSummary`: Top-level container for entire season
  - `RegularSeasonSummary`: Regular season standings and challenges
  - `PlayoffSummary`: Complete playoff bracket data
  - `PlayoffRound`: Individual round (Semifinals or Finals) with matchups
  - `DivisionChampion`: Week 17 championship participant data
  - `SeasonStructure`: Season configuration (weeks, playoff detection)

- **New Service Layer** (`ff_tracker/services/season_recap_service.py`):
  - `SeasonRecapService`: Orchestrates data collection across all ESPN leagues
  - Dynamic season structure detection from ESPN API (no hardcoded weeks)
  - Intelligent season status detection (regular_season, semifinals, finals, championship, complete)
  - `--force` flag support for generating partial recaps during playoffs (testing/progress tracking)

- **New Display Formatters**:
  - `SeasonRecapConsoleFormatter`: Human-readable tables with emojis and visual hierarchy
  - `SeasonRecapSheetsFormatter`: TSV format optimized for Google Sheets import
  - `SeasonRecapEmailFormatter`: Mobile-friendly HTML with responsive design
  - `SeasonRecapJsonFormatter`: Structured JSON for archival and analysis
  - `SeasonRecapMarkdownFormatter`: GitHub/Slack/Discord-compatible with optional TOC

- **CLI Features**:
  - Same league input options as `ff-tracker` (CLI args, `--env`, single/multiple leagues)
  - `--year` support for historical season recaps
  - `--private` flag for private league authentication
  - `--force` flag to generate partial recaps (with clear warnings)
  - `--format` to choose output format
  - `--output-dir` to generate all formats at once
  - `--format-arg` for customization (notes, colors, TOC, etc.)
  - `-v`/`--verbose` and `--debug` for logging control

- **GitHub Actions Integration**:
  - New workflow: `season-recap.yml` for automated season recap generation
  - Manual trigger only (`workflow_dispatch`) - run after season completes
  - Workflow inputs: `season_year`, `email_recipients`, `email_from`, `skip_email`, `recap_note`, `force_generation`
  - Generates all 5 output formats in single execution
  - Optional email delivery with mobile-friendly HTML
  - Artifacts uploaded with 365-day retention for historical records

### Changed
- **Display Order**: Season recap now shows results in reverse chronological order for better narrative flow
  - Order: Championship → Finals → Semifinals → Regular Season
  - Tells the story from climax backwards, showing the journey that led to the final result
  - Applied consistently across all 5 output formats (console, sheets, email, json, markdown)

### Fixed
- **Championship Data Fetching**: Fixed season recap not showing Week 17 championship results during Finals week
  - ESPN reports `current_week=16` during Finals, but Week 17 roster data is available via `team.roster` API
  - Changed championship fetch logic to attempt extraction whenever playoffs have started (not just when current_week >= 17)
  - Matches behavior of `ff-championship` script which successfully pulls Week 17 data
  - Championship leaderboard now displays correctly in all 5 output formats during Finals week
- **Logging Configuration**: Fixed `season_recap.py` passing logging level constants instead of verbosity integers
  - Changed from `setup_logging(logging.DEBUG)` to `setup_logging(2)` 
  - Aligns with `main.py` and `championship.py` implementations
  - Clean output without DEBUG logs unless `--debug` flag used
  - Added `urllib3` logger suppression to `cli_utils.py`

### Documentation
- **README.md**: Added comprehensive Season Recap section with usage examples
- **MANUAL_TESTING_GUIDE.md**: Step-by-step testing procedures for all scenarios
- **PHASE6_TESTING.md**: Complete integration test results documentation
- **Spec 008**: Full specification, planning, and implementation documentation

### Technical Details
- **Zero Breaking Changes**: Existing `ff-tracker` functionality unchanged
- **Shared Infrastructure**: Reuses ESPNService, models, and display factory
- **Type Safety**: 100% type coverage with modern Python 3.9+ syntax
- **Modular Architecture**: Clean separation of concerns (models → service → CLI → formatters)
- **Performance**: Efficient multi-league data collection with single ESPN API session
- **Error Handling**: Clear error messages with actionable guidance

## [3.1.0] - 2024-12-23 (Week 16 - Finals Fix)

### Fixed
- **Playoff Week Detection**: Fixed bug where tool showed Week 15 data on Tuesday after Week 16 Monday Night Football finished
  - Changed `_determine_max_week()` to check current week first in playoffs, then fall back to previous week if incomplete
  - Previously checked `current_week - 1` which missed completed playoff weeks
  - Now correctly shows Week 16 Finals data on Tuesday Dec 23 instead of Week 15 Semifinals
  - Handles both scenarios: Tuesday after MNF (shows just-completed week) and Tuesday before TNF (falls back)
  - Updated tests to properly validate week-specific behavior

### Changed
- **GitHub Actions Workflow**: Disabled scheduled cron runs for end of 2024-2025 season
  - Automatic Tuesday morning emails paused (can be re-enabled by uncommenting schedule)
  - Manual `workflow_dispatch` trigger still available for testing and historical reports
  - Updated hardcoded note for final week messaging

## [3.0.0] - 2025-12-09 (Week 15 - Playoffs Begin)

### Added - Playoff Mode 🏆
- **Automatic Playoff Detection**: Tool now automatically detects and displays playoff brackets when `current_week > reg_season_count`
  - No manual flags required - seamless transition from regular season to playoffs
  - Validates all divisions are in sync (same week and playoff state)
  - Raises clear `DivisionSyncError` if divisions are out of sync

- **Playoff Bracket Display** (Weeks 15-16):
  - **Semifinals (Week 15)**: Shows 2 matchups per division (#1 vs #4, #2 vs #3)
  - **Finals (Week 16)**: Shows 1 matchup per division (winners of semifinals)
  - Displays seeds, team names, owners, scores, and winner indicators
  - Handles in-progress games (shows scores as-is, "TBD" before games start)
  - Winners bracket only (consolation games excluded per spec)

- **Championship Week Display** (Week 17):
  - Championship leaderboard ranking all division winners by score
  - Trophy banner and medal emojis (🥇🥈🥉) for top 3 finishers
  - Overall champion prominently highlighted
  - Player highlights include ALL teams (not just division winners)

- **Playoff-Adapted Weekly Highlights**:
  - **Regular Season**: Shows all 13 challenges (6 team + 7 player)
  - **Semifinals/Finals**: Shows only 7 player highlights (team challenges excluded - playoff brackets provide context)
  - **Championship Week**: Shows all 7 player highlights across entire league

- **Historical Context Labels**:
  - Season challenges marked as "REGULAR SEASON FINAL RESULTS (Historical)" during playoffs
  - Standings shown as "FINAL REGULAR SEASON STANDINGS" to clarify data is frozen
  - Regular season stats preserved for end-of-season awards

- **New Data Models**:
  - `PlayoffMatchup`: Immutable playoff game data with validation
  - `PlayoffBracket`: Container for round matchups (Semifinals/Finals)
  - `ChampionshipEntry`: Division winner with championship week score
  - `ChampionshipLeaderboard`: Ranked list of all division winners
  - `DivisionData.is_playoff_mode`: Property to check playoff state

- **All 5 Output Formats Support Playoffs**:
  - **Console**: Beautiful Unicode tables with playoff brackets
  - **Sheets (TSV)**: Structured playoff data for Google Sheets import
  - **Email (HTML)**: Responsive mobile-friendly playoff brackets with styling
  - **JSON**: Structured playoff data with `report_type` field
  - **Markdown**: GitHub/Slack/Discord-ready playoff tables

### Changed
- **Display Order During Playoffs**:
  - **Semifinals/Finals**: Brackets → Player Highlights → Season Challenges (Historical) → Final Standings
  - **Championship Week**: Championship Leaderboard → Player Highlights → Season Challenges (Historical)
  - Regular season standings moved to end and marked as "final"

- **Weekly Challenge Filtering**:
  - Team challenges (Highest/Lowest Score, Biggest Win, Closest Game, Overachiever, Below Expectations) hidden during playoffs
  - Reasoning: Playoff brackets provide comprehensive team performance context
  - Player highlights remain visible to celebrate individual performances

- **DivisionData Model**: Added optional `playoff_bracket` field (defaults to None for regular season)

### Technical Details
- **Playoff Detection Logic**: `league.current_week > league.settings.reg_season_count`
- **Playoff Rounds**:
  - Week 15 (playoff_week=1): Semifinals
  - Week 16 (playoff_week=2): Finals
  - Week 17 (playoff_week=3): Championship Week
- **Division Sync Validation**: Ensures all leagues are in same week and playoff state
- **ESPN API Filtering**: Uses `is_playoff=True` and `matchup_type=="WINNERS_BRACKET"` to identify playoff games
- **Seeding**: Extracted from `team.standing` (1-4 for playoff teams)
- **Architectural Design**: All playoff features are additive - zero modifications to existing regular season code paths
- **Code Quality**: 100% type coverage, all linting rules passing, zero suppressions

### Testing
- ✅ **Week 15 (Semifinals)**: Fully tested with real ESPN data (December 9, 2025)
  - All 5 formatters working perfectly
  - 3 divisions × 2 semifinals = 6 matchups displayed correctly
  - Playoff brackets, filtered challenges, and historical labels all verified
- ⏳ **Week 16 (Finals)**: Scheduled for testing on December 17, 2025
- ⏳ **Week 17 (Championship)**: Scheduled for testing on December 24, 2025
- ✅ **Regular Season Regression**: Code review confirms zero impact on regular season functionality
  - All playoff code gated behind `is_playoff_mode` checks
  - Challenge services unchanged (git diff shows zero modifications)
  - DivisionData changes are purely additive (optional field + property)

### Performance
- Execution time: ~25-27 seconds for 3 leagues (playoff mode)
- Playoff overhead minimal: just additional box_scores queries for matchups
- No performance degradation compared to regular season operation

### Breaking Changes
- None - playoff mode activates automatically based on league week
- Regular season functionality completely preserved
- All existing CLI arguments and output formats unchanged

## [2.3.0] - 2025-11-13

### Added
- **Format Arguments System**: Generic `--format-arg` CLI option for passing formatter-specific parameters
  - Supports both global arguments (e.g., `--format-arg note="Important message"`)
  - Supports formatter-specific arguments (e.g., `--format-arg email.accent_color="#007bff"`)
  - Can be specified multiple times to pass multiple arguments
  - Each formatter declares supported arguments via `get_supported_args()` classmethod

- **Note Feature Across All Formats**:
  - **Console**: Displays note in fancy Unicode table at the top of output
  - **Email**: Shows note in styled alert box with warning icon
  - **Markdown**: Renders note as blockquote with warning emoji
  - **JSON**: Includes note in metadata section of JSON output
  - **Sheets**: Includes note as first row in TSV output

- **Formatter-Specific Arguments**:
  - **Email Formatter**: `note`, `accent_color` (customize border colors), `max_teams` (limit top teams display)
  - **Markdown Formatter**: `note`, `include_toc` (generate table of contents)
  - **Console Formatter**: `note` (displayed with tabulate fancy_grid)
  - **JSON Formatter**: `note`, `pretty` (enable indented JSON output)
  - **Sheets Formatter**: `note` (included as first row)

- **GitHub Actions Integration**: Added `weekly_note` input to workflow_dispatch for manual report customization

### Changed
- **Base Formatter Architecture**: All formatters now inherit format arguments support
  - Added `format_args` parameter to `BaseFormatter.__init__()`
  - Added helper methods: `_get_arg()`, `_get_arg_bool()`, `_get_arg_int()`
  - Formatters automatically receive merged global and formatter-specific arguments

- **CLI Interface**: Enhanced argument parsing for format-arg syntax
  - Added `parse_format_args()` function to parse key=value pairs
  - Added `get_formatter_args()` function to merge global and formatter-specific args
  - Updated `create_formatter()` to accept and pass format_args_dict

### Technical Details
- Format arguments use nested dictionary structure: `{"_global": {...}, "formatter_name": {...}}`
- Argument merging prioritizes formatter-specific values over global values
- Unicode width handling in console formatter uses tabulate library for proper emoji/character display
- All formatters maintain backward compatibility when no format args are provided

## [2.2.1] - 2025-11-10

### Fixed
- **Email Formatter**: Added spacing between Team Challenges and Player Highlights tables in weekly highlights section
  - Tables now have 15px margin separation for improved readability
  - Last table in section no longer has bottom margin to maintain consistent container padding

## [2.2.0] - 2025-11-03

### Added
- **True Projection Tracking**: New starter-based projection system that calculates pre-game projections by summing individual player projections
  - Added `starter_projected_score` field to `WeeklyGameResult` model
  - Added `true_projection_diff` field for accurate boom/bust analysis
  - Implemented `_calculate_starter_projections()` method in `ESPNService`
  - Projections are calculated from starters only (excludes bench players)

- **Two New Weekly Challenges**:
  - **Overachiever**: Team that most exceeded their pre-game starter projections
  - **Below Expectations**: Team that most underperformed their pre-game starter projections
  - Both challenges use `true_projection_diff` for accurate pre-game vs actual comparison

- **Enhanced JSON Output**:
  - Added `weekly_games` array to JSON export containing all weekly game data
  - Includes both ESPN's real-time projections and true starter projections
  - Fields: `score`, `projected_score`, `starter_projected_score`, `projection_diff`, `true_projection_diff`

### Changed
- Updated weekly challenge count from 11 to 13 (4→6 team challenges, 7 player challenges unchanged)
- Weekly challenge calculator now conditionally calculates projection-based challenges only when data is available

### Technical Details
- ESPN updates team projections in real-time during games, making post-game comparisons unreliable
- New system sums pre-game player projections for more accurate boom/bust tracking
- Example: Team scored 108.24 with ESPN showing 121.34 projected, but true starter projection was 142.57
  - ESPN diff: -13.10 (misleading - projection was adjusted down 21 points during games)
  - True diff: -34.33 (accurate - actual underperformance vs pre-game expectations)

## [2.1.0] - 2025-11-02

### Added
- **11 Weekly Highlights Feature**: Real-time weekly performance tracking
  - 4 team challenges: Highest/Lowest Score, Biggest Win, Closest Game
  - 7 player highlights: Top scorer overall and by position (QB/RB/WR/TE/K/D/ST)
  - Separated display tables for team and player challenges
  - Only includes starting lineup players (bench excluded)

- **Multi-Output Mode**: Generate all formats in single execution
  - New `--output-dir` flag generates all 5 formats with one API call
  - 66% reduction in API calls for automated workflows
  - Output files: `standings.txt`, `standings.tsv`, `standings.html`, `standings.json`, `standings.md`

### Changed
- Removed 4 projection-based challenges due to ESPN's real-time projection updates
- Updated documentation to reflect new challenge counts
- Improved GitHub Actions workflow efficiency

### Fixed
- Enhanced weekly data extraction with proper BoxScore API usage
- Improved margin calculations for wins/losses

## [2.0.0] - 2025-10-XX

### Added
- Complete refactor from 1000+ line script to modular architecture
- Type-safe data models with comprehensive validation
- Multiple output formatters: Console, Sheets, Email, JSON, Markdown
- Playoff positioning indicators
- Multi-league support via CLI or environment variables
- Extensive error handling with custom exception hierarchy

### Changed
- Migrated to modern Python package structure
- Implemented Protocol-based formatter pattern
- Enhanced configuration management with dataclasses

### Technical
- 100% type coverage with Python 3.9+ syntax
- Zero `Any` types or `# type: ignore` suppressions
- Comprehensive docstrings throughout
- Modular service/model/display architecture

## [1.0.0] - Initial Release

### Added
- Basic ESPN league analysis
- 5 season challenges tracking
- Single league support
- Console output only
