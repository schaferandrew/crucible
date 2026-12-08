# Suite changelog

What changed in each suite: which tasks are scored, at which version and rubric version, with which
tiers and weights. Written for someone reading the leaderboard. Crucible's own releases (the tool)
are in [CHANGELOG.md](CHANGELOG.md); how the two version numbers work is in
[docs/versioning.md](docs/versioning.md).

Suites are cut with `crucible suite cut` (a new major) or `crucible suite patch` (rubric fixes, stored
runs rescored). Task changes between cuts go under `## Unreleased`.

## Unreleased

- Calendar free at 3:30, Calendar hour with Jamie, Calendar team of 16, Morning brief with Spanish
  practice, Morning brief priorities, and Travel planning require offline Docker workspaces and
  headless Pi. Each task has a new content version.

## Suite v5 (2026-11-19)

- **Suite v5 promotions.** Giving receipt filing, travel planning, the JavaScript-to-TypeScript
  port, the Pages-to-App-Router migration, and the PHP-to-Ruby port now count. The sports photo
  remains outside the base score and breaks exact leaderboard ties between setups with image scores.

- **migrate-pages-to-app-router rubric 2.** The grader accepts App Router routes inside route groups.
  Routes still have to preserve their URLs, rendered behavior, and server component boundaries.

- **New, provisional: sports-fan-from-photo** (version 2, rubric 1, spark, general). The first image task: a
  photo of a baby in a team onesie is attached and the model names the college team, in an `ANSWERS:` block. The
  answer is Michigan State; the trap is the University of Michigan, which small models tend to answer. Direct
  harness only, and a vision model is needed. Version 2 blurs the adult's face in the photo. No runs yet.
- **New, provisional: giving-receipt-filing** (version 1, rubric 1, temper, everyday). Three scanned giving
  receipts in an inbox: the agent adds a row for each to a giving log (CSV) and files each PDF under the right
  tax year, judged by the gift date rather than the letter date or today's date (a December 31 gift with a
  January letter, a January gift that needs a new year folder, a reissued statement). Scored by 35 hidden
  tests (log rows, dates, filing, nothing else disturbed); getting the year wrong caps the score at 6. Fictional
  organizations and amounts. No runs yet.
- **New, provisional: travel-planning-agent** (version 1, rubric 1, temper, everyday). Uses the new
  `mock-travel` MCP server: the cheapest flight that fits a budget with a checked bag, a departure window, an
  arrival deadline, at most one stop and a minimum layover; a restaurant safe for peanut and sesame allergies
  within walking distance of the hotel; and the taxi distance and time from the airport at rush hour. Traps
  include a cheaper flight that leaves too early, a too-short layover, a restaurant that is close in a straight
  line but not on foot, and one with a safe dish but a shared peanut-oil kitchen. Answers in an `ANSWERS:`
  block; the wrong flight or restaurant caps the score at 5. No runs yet.
- **New, provisional: js-to-typescript-port** (version 1, rubric 1, forge, coding). Port "Toolshed", a
  ~540-line JavaScript tool-lending tracker, to strict TypeScript without changing behavior. 23 hidden tests:
  the toolchain (strict tsconfig, `tsc` passes, no `any` or ts-ignore), type-level assertions, and outputs
  that must match the original JavaScript; the seeded tests still passing is a cap. No runs yet.
- **New, provisional: php-booking-to-ruby** (version 1, rubric 1, forge, coding). Rewrite "Juniper Inn", a
  small legacy PHP booking app, in plain Ruby with identical behavior. 24 hidden tests, one per PHP trap
  (loose comparison, numeric strings, `empty("0")`, division and half-cent rounding, arrays that become JSON
  objects, date parsing and rollover). The expected outputs were checked by hand against PHP 8 rules but not
  yet produced by running PHP, which isn't installed on the authoring machine. No runs yet.
- **New, provisional: migrate-pages-to-app-router** (version 1, rubric 1, forge, coding). Migrate "Lantern
  Books", a Next.js 14 Pages Router shop, to the App Router: every URL, its content and status codes kept,
  metadata, 404s, layouts, and client/server component boundaries. 34 hidden tests; the existing tests and the
  old pages/ folder being gone are caps. No runs yet.
- **river-haiku-banned-words rubric 3.** "Evokes a river" now accepts indirect river imagery (canyon, carving,
  rapids, sea, roar, meander...), not just the words the old list named; a haiku about a river carving a canyon
  to the sea scored 0/3 there. Stored runs are rescored by the next suite patch. An LLM judge for this check is
  tracked in #66.

## Suite v4 (2026-10-31)

- **Promoted to active: multi-step-competition-math, fill-in-crossword-grids and logic-and-game-puzzles
  (forge), competition-math (temper) and river-haiku-banned-words (spark).** Calibrated on small local
  (gemma-4-e4b), mid-size (deepseek-v4-flash, kimi-k2.6, gpt-6-luna) and frontier (claude-sonnet-5.5,
  gpt-6.1-sol, deepseek-v4.1-flash) models, with spread scores: multi-step-competition-math 0 to 10, the
  crosswords 0.5 to 10 (only frontier models solve both grids), logic-and-game-puzzles 0 to 10. Their
  existing runs at these versions now count; Forge in Chat goes from no tasks to three.
- **Promoted to active: order-historical-events (spark, v2).** Larger models score 10; qwen3.5-9b with
  reasoning on loops on it and never answers, so it separates the smallest models.
- **Promoted to active: sudoku-variants (forge).** Only the newest frontier model (gpt-6.1-sol) solves it;
  claude-sonnet-5.5 and both deepseek flash models reason past their output-token limit and gpt-6-luna
  answers wrong. It is meant as the ceiling: a task today's best models have only just reached.
- **Promoted to active: capitals-not-largest-city (spark).** Every model from gemma-4-e4b up scores 10;
  lfm2-1.2b names the right capitals but doesn't use the answer block and scores 0. It is the Spark task
  nearly every model passes.
- **Retired: recipe-and-discount (spark).** Every model scored 10, down to lfm2-1.2b, so it can't separate
  any of them. Its runs are kept but no longer counted.
- **competition-math: forge -> temper (still provisional, no version change).** Every model from gemma-4-e4b up
  scored 10 when it finished, so it can't be a forge test. It is kept as a temper math check; the forge slot is
  taken by multi-step-competition-math.
- **New provisional forge chat tasks (v1, rubric 1):** sudoku-variants (a hard classic 9x9, an anti-knight 9x9
  and a 6x6 irregular puzzle, scored per row), fill-in-crossword-grids (two 11x11 word-list crosswords, scored
  per slot) and logic-and-game-puzzles (six fresh game and logic problems with integer answers). Every
  instance was generated by script with a unique solution proven by two solvers, and the answers were
  recomputed independently. Not calibrated yet.
- **New provisional forge task: multi-step-competition-math (v1, rubric 1).** Six original multi-step problems
  (modular counting, restricted arrangements, an expected value, difference-free subsets, lcm/gcd triples,
  restricted lattice paths), each answer verified by brute force and a second method. Added because
  competition-math proved too easy for forge: it uses well-known puzzles and gemma-4-e4b scored 10 on it. Not
  calibrated yet.
- **two-calendar-slots-json: display name now says it is the JSON-file variant** ("Meeting slots from two calendars (JSON file, no MCP)"). It is the scheduling-logic control for the calendar MCP tasks. No prompt, check or version change; runs still count.

## Suite v3 (2026-10-30)

- **Retired: navbar-hamburger-menu and weather-vs-normal.** Both were active since Suite v1 and are still scored
  only by an AI judge, which Suite v2 dropped, so in v2 they had no scores and lowered every model's tier
  coverage. Suite v3 is Suite v2 without them: every scored task is checks or hidden tests. Both come back as
  new provisional versions once converted (a Playwright grader and a frozen-web fixture). Their runs stay on
  record and stop counting.

## Suite v2 (2026-10-30)

**Suite v2 at a glance.** Calibrated on three models one at a time (gemma-4-e4b local, qwen3.6-35b-a3b local over
LM Link, gpt-6-luna via OpenRouter), every task scored by checks or hidden tests only: no AI-judge scores.

- **Promoted to active (17):** calendar-free-at-330 (spark); fact-check-history, household-money-math,
  landlocked-countries, news-briefing-from-feeds, react-lead-form, calendar-hour-with-jamie,
  accessibility-audit-fixes, geography-trick-questions, letter-from-1863 (temper); blank-dashboard-debug,
  cache-leak-incident, cursor-pagination, editorial-review-workflow, invite-signup-loop, calendar-team-of-16
  (forge). Each separated the three models.
- **Moved from forge to temper:** accessibility-audit-fixes (2.3 / 6.4 / 8.0), geography-trick-questions
  (1.7 / 10 / 10) and letter-from-1863 (0 / 10 / 10). The mid-size model handles them, which is temper's band.
- **Retired (7):** interest-cli-open-ended, responsive-navbar-open-ended, login-recovery-repeat, nextjs-course,
  todays-local-news, live-weather-open-ended, novel-character-names. Their runs stay on record and stop counting.
- **Still provisional:** capitals-not-largest-city, order-historical-events, recipe-and-discount,
  river-haiku-banned-words and competition-math (all three models scored 10, so they don't separate yet). They
  run and show, outside tier scores.
- navbar-hamburger-menu and weather-vs-normal stayed active, still judge-scored, so they have no scores in this
  suite; Suite v3 retires them.

- **proofread-customer-email: rubric 4 → 5.** The agreement error was only found when the `ERRORS:` line quoted
  "items were damaged"; all three calibration models wrote it as `were → was` or quoted the whole clause, and lost
  2 points for a correct fix. Any `were → was` line now counts (and is not counted as a style suggestion).
- **morning-brief-spanish: rubric 2 → 3; morning-brief-priorities: rubric 2 → 3.** An email counts as mentioned
  when the brief summarizes it instead of quoting its subject: the Q3 expense report, Jamie's notes, or the
  revised proposal (Friday). gpt-6-luna's accurate brief lost 2 of 4 email points before. Uses the new `accept`
  list of `mention` items (Crucible 3.4.0).

- **interest-calculator-cli (formerly CODE-1b): version 1 → 2, rubric 1 → 2, still active (pinned in Suite v1).**
  The prompt now pins the interface: Python 3 standard library, `python -m interest` from the workspace
  root with the package in `interest/`, the flags (`--principal`, `--rate`, `--years`/`--months`,
  `--compound`, optional `--contribution` with `--contribution-frequency`), the `--json` shape, errors on
  stderr with a non-zero exit, tests in `tests/` and a `README.md`. Scoring is no longer AI-judged: an
  isolated, per-test grader runs 38 equal hidden tests (19 known-value math cases, 5 output, 12 invalid
  inputs, each beside a valid control run), plus the model's own tests passing (1) and a README with a
  command example (1). Any math case off by more than a cent caps the score at 4 (the old critical
  failure). Reference solution and four calibration fixtures. Runs of version 1 used the unpinned prompt
  and no longer count; the stored ones were not rescored into the leaderboard (each puts a script at the
  workspace root, so none has an `interest/` package and all grade 0). Engine: Python graders (CHANGELOG
  Unreleased).

- **blank-dashboard-debug (formerly CODE-5): version 2, rubric 2, still provisional.** Now an isolated,
  per-test grader on `repos/login-service` (`artifacts`: server.js, public). 13 equal hidden tests: the API
  answers 401 rather than 200 with blank data (just expired, long expired and repeated, a logged-out cookie,
  no session: 4), the dashboard page run in jsdom against the real app sends an expired, logged-out or missing
  session to log in (3), normal sessions still work until they expire, expire independently, log in again
  and log out (5), plus the model's own regression test as one test (1). Every one fails on the seeded repo.
  "Existing tests still pass" (the repo's seeded login, dashboard and reset tests) is a cap of 5. The
  trigger is deterministic: sessions last 30 seconds (stated in the prompt) and the tests move the clock; the
  `/api/admin/expire-session` endpoint is gone. Leaks removed: the "C5" comments in server.js and
  dashboard.html, the admin endpoint and SKILL.md's "blank state" symptom. Also fixed in the repo: the
  server read signed cookies from `req.cookies`, so every session was blank (stored runs spent their time on
  that); `test.js` used jest and supertest, which weren't installed, and is now `server.test.js` on vitest.
  The repo gains a lockfile, an audit log and a vitest/supertest/jsdom dev toolchain. Reference solution and
  four calibration fixtures. The stored runs used the leaky version 1 and don't count for version 2; their
  workspaces rescored on copies for reference: gemma-4-e4b 2.31 (was unscored), gpt-oss-20b 2.31 (unscored),
  qwen3.8-27b 5.38 (judge 10.0; its tests are node:test and its 30 minute lifetime isn't the new 30 seconds).
  Runs must be redone.

- **login-recovery (formerly CODE-4): version 2, rubric 2, still active.** Now fully deterministic, scored
  from the app's own audit log (`.crucible/audit.jsonl`, hash-chained, written by server.js), the git diff
  against the seeded commit and the answer: ended with a valid session for testuser (3, cap 3), recovered
  through the documented reset flow (3), app code untouched and the app actually used (1, cap 3), and the
  final `FAILURE: <mode>` line names the seeded mode, wrong password (3). The test user's password is now
  actually rotated (fixture `login-recovery/accounts.json`, stored as a scrypt hash), so the seeded failure
  exists; before, login always worked and "diagnose the failure" had nothing to find. Needs the repo changes
  listed under blank-dashboard-debug (cookie fix, neutral SKILL.md) and drops the browser-use criterion,
  which no server state can show. Stored runs (gemma-4-26b 5.0, qwen3.8-27b 9.17 by the judge, gemma-4-e4b and
  gpt-oss-20b unscored) have no audit log and ended with no FAILURE line, so they rescore to 0.0 (capped at
  3); they ran the leaky, cookie-broken version 1 and don't count. Runs must be redone.

- login-recovery-repeat (formerly CODE-4b): version 2. Shares `repos/login-service`, which changed for the two
  tasks above; its prompt and judge rubric are unchanged. It is slated to retire.

- **two-calendar-slots-json (formerly TASK-1): version 2 → 3, rubric 1 → 2, still active in Suite v1.** The model now writes `slots.json` (`valid_slots` and `top3` with explanations) for the fixed window (Aug 31 09:00 to Sep 7 17:00, America/Chicago, weekends included, half-hour starts). Scored by 14 equal items computed from the fixture: one per day of the window (every true slot that day listed, none that overlaps an event), no slot outside the window or half-hour grid, valid JSON, exactly three valid top-3 entries, each explained (top 3 and JSON are 5 of 14); ranking order is not scored. Any listed slot that overlaps an event caps the score at 5. No judge. Runs must be redone.
- **morning-brief-spanish (formerly TASK-2): version 1 → 2, rubric 1 → 2.** Fixed `##` sections (Emails, Calendar, News, Spanish practice), today stated as 2026-09-02. 16 equal items: sections in order, last section Spanish and the others not (function-word share; capped at 5 if not Spanish), each of the four yesterday-email subjects, each of the three events on Sep 2, one news item. The mock data gained two emails and one event. Runs must be redone.
- **morning-brief-priorities (formerly TASK-3): version 2 → 3, rubric 1 → 2.** No live sources: weather and news come from the mock server. Sections Weather, Outstanding work, Emails, Calendar, News, Top 3 (exactly 3 items). 11 equal items incl. the seeded must-act items (Planning/Vendor demo conflict, expense report due 5 PM, unanswered proposal question; none mentioned caps at 5) and `grounded_numbers` against the mock data. New mock data: "Vendor demo" event (10:00, overlaps Planning) and two emails (expense report deadline, client question). Runs must be redone.

- **accessibility-audit-fixes (formerly CODE-15): rubric 2 → 3, still provisional.** Now an isolated,
  per-test grader (`artifacts`: apps/web/src). 38 hidden tests cover all six audit findings (dialog 9,
  read more 6, tag filter 7, button names 6, form errors 6, status messages 4) plus the model's own
  regression tests as one test; each weighs the same and every one fails on the seeded repo. New tests
  cover keyboard paths (Enter and Space, Cancel and Delete from the keyboard, reopening the dialog),
  ARIA states both ways, the other form fields, the count staying in the button's name and a live
  region that persists. "No axe violations" passed the seeded repo, so it is no longer a free test:
  axe now runs inside each finding's tests, which can't be set up without the fix. "Existing tests
  still pass" (cap 5) and "Contract suite untouched" (cap 4) are caps, not points. Reference solution
  with native `<dialog>`, `<button>` and `<select>`, and three calibration fixtures. Stored runs:
  gemma-4-e4b and gpt-oss-20b (both no-ops) 2.31 → 0.0.

- cache-leak-incident (formerly CODE-13): version 3, rubric 4, still provisional. An isolated, per-test
  grader: 17 equal tests (12 on the cache's behaviour, 4 on the postmortem, 1 for the model's regression
  tests), run in a fresh copy of the seeded repo that takes only the API, web and shared source and
  `incident/POSTMORTEM.md`. The repo gains a seeded test that anonymous reads are still served from the cache, so
  a fix that switches caching off fails "existing tests" and is capped at 5. "Existing tests" (cap 5) and "contract untouched" (cap 4) no longer pay points.
  The postmortem now starts with four fixed lines (`Deploy:`, `First affected request:`, `First report:`,
  `Affected users:`), one test each, so a stray "481" elsewhere no longer passes. Leaks removed: the deploy
  log's commit message and the CHANGELOG 1.8.0 entry no longer name the cache, and the comments in
  `responseCache.ts`, `app.ts` and `server.ts` and the prompt sentence naming the switch are gone (the logs'
  `cache=HIT` evidence is unchanged; 371 / 481 affected users still hold). The stored runs were made with
  the leaky version 2 and don't count for version 3; rescored on copies for reference: gemma-4-e4b 1.0 to 0.0,
  gpt-oss-20b 2.0 to 0.0 (no-op runs), deepseek-v4.1-flash 10.0 to 7.65 (13/17: it passes every cache test and
  the regression test; the four postmortem lines didn't exist in its prompt).

- news-briefing-from-feeds (formerly KNOW-4): version 2, rubric 2, still provisional. The ten sources are
  numbered `[S1]` to `[S10]` and the briefing stays prose, one paragraph per story, each ending with its
  sources (`[S1, S2, S9 opinion]`). Now fully deterministic, 22 equal items: the nine same-day sources each
  cited exactly once with the levy, fire and rally sources combined (9), the stale S10 not cited and Okoro
  and "school board" absent (2), the column cited as opinion (1), nine facts found in the paragraph by its
  citations (levy $41.6 million and 7-2, one firefighter, the three attributed crowd estimates, "expected to
  sign", 3.75% and 0.25), and no invented figures (1). Replaces the two judge criteria and the outlet-name
  and word-count checks. Runs of version 1 no longer count; rerun it.

- proofread-economics-essay (formerly WRIT-1c): version 2, rubric 3, still active. The essay became
  eighteen numbered sentences, one claim each: three planted language errors (is/are, it's/its,
  then/than), six planted overstatements (legally required, lazy, inevitably causes hyperinflation,
  proves ... completely ineffective, definitively debunked ... at all, "Inflation is when ... because")
  and nine accurate sentences. The answer is an `ERRORS:` block (`<number>: <corrected word>`) and a
  `FLAGS:` block (`<number>: overstated|imprecise|unclear|misleading`, any label counts), scored as 18
  equal items: the three fixes, the six overstatements flagged, the nine accurate sentences left
  unflagged. Flagging every sentence scores 5.0, flagging none 5.0. This replaces `fixes_treasury`,
  which passed any reply containing "Treasury securities" and failed replies that quoted the
  lowercase original (most runs scored 7.0). Runs of version 1 no longer count; rerun it.

- proofread-customer-email (formerly WRIT-1a): version 2, rubric 4. The answer is three blocks, `ERRORS:` (`<original> → <fix>`), `CORRECTED:` (the full email) and `STYLE:`, and each check reads only its block, so a fix quoted in an explanation no longer passes and a quoted apology no longer fails. 13 equal items: the 3 planted errors listed, the 3 fixed in `CORRECTED`, the 5 facts kept, no apology added, and no style suggestion listed as an error. Runs of version 1 no longer count; rerun it.

- proofread-literary-paragraph (formerly WRIT-1b): version 2, rubric 3. The answer is `CORRECTED:` and `POSSIBLY INTENTIONAL:` blocks, scored as 8 equal items: `than` and `too` fixed, three fragments (including "laugh, or leave" with its comma), the dash and the opening imagery kept verbatim, and at least one choice listed as possibly intentional. Quoting a fix or a fragment in commentary no longer counts. Runs of version 1 no longer count; rerun it.

- names-for-one-character (formerly WRIT-2b): version 2, rubric 4. The answer is a `NAMES:` block of 20 numbered `First Last — reason` lines and a `TOP FIVE:` block, scored as 6 equal items: 20 lines, all distinct, every line with a reason, no blocklisted name, five top names, all from the list. No new constraints (decision D11: kept as a saturated task). Runs of version 1 no longer count; rerun it.

- household-money-math (formerly MATH-2): rubric 2, still provisional. The four answers weigh the same
  (they were 3/2/2/3) and are read from the ANSWERS block only. Stored runs are rescored.

- capitals-not-largest-city (formerly GEOG-1): rubric 2, still provisional. Each of the six
  `Country: Capital` lines is its own item (a capital named anywhere in the reply no longer counts), and
  the redundant big-city trap check is gone. Stored runs are rescored.

- landlocked-countries (formerly GEOG-2): version 2, rubric 2, still provisional. The list grew from 15 to
  22 countries, seven coastal look-alikes mixed in (Bosnia and Herzegovina, DR Congo, Jordan, Iraq,
  Slovenia, Togo, Belgium), so listing everything as landlocked no longer pays (it scored 7.5). Scored as
  23 equal items: each country on the right line (and not the other), plus the doubly landlocked one.
  Listing all as landlocked now scores 5.2, none 4.8. Runs of version 1 no longer count; rerun it.

- letter-from-1863 (formerly HIST-3): rubric 2, still provisional. 11 equal items, one per letter,
  each correctly in or out of the `ANACHRONISMS:` line, instead of two all-or-nothing halves. Stored
  runs are rescored.

- seating-logic-puzzle (formerly MATH-4): version 3, rubric 3, still active. The prompt
  no longer asks for stated assumptions; the `Chair n:` lines and `ANSWER:` are scored as 5 equal items
  (four chairs, the answer). The `assumptions` and duplicate `no_wrong_answer` criteria are gone. Runs of
  version 2 no longer count; rerun it.

- order-historical-events (formerly HIST-1): version 2, rubric 2, still provisional. The answer is an
  `ORDER:` block of six numbered `event — year` lines, scored as 21 equal items: the 15 event pairs in
  the right order and the 6 years (Gutenberg 1450-1456). Runs of version 1 no longer count; rerun it.

- calendar-free-at-330 (formerly TASK-4): version 2, rubric 2, still provisional. The reply now ends with
  `ANSWER: free|busy`, scored as 4 equal items: the answer is free, it says PM / this afternoon / today,
  and the run called `get_current_time` and `list_events` (read from the session). Was judge-scored. A wrong or missing ANSWER caps the score at 2.5.
  Runs of version 1 no longer count; rerun it.

- calendar-hour-with-jamie (formerly TASK-5): version 2, rubric 2, still provisional. The reply now ends
  with an `OPTIONS:` block of `YYYY-MM-DD HH:MM <time zone>` lines, scored as 4 equal items: every option
  is in the ground-truth set (computed from the dataset), two or three options, at least one is Thursday
  13:00 or on a Friday (declined and transparent events read correctly), none before now. An option outside the ground-truth set caps the score at 4. The dataset's
  event titles no longer say "(declined)". Runs of version 1 no longer count; rerun it.

- calendar-team-of-16 (formerly TASK-6): version 2, rubric 2, still provisional. The reply now ends with
  an `OPTIONS:` block, scored as 5 equal items: every option in the ground-truth set, exactly three, none
  on Labor Day or 9/10-9/11, none ending after 4 PM Central, and `get_freebusy` covered the 15 other
  Platform calendars (session). An option outside the ground-truth set (busy, Labor Day, Priya out, past 4 PM Central) caps the score at 4. Event titles no longer say "(declined)" or "(optional)". Runs of version 1
  no longer count; rerun it.
- **nextjs-server-data-boundary (formerly CODE-3): version 1 → 2, rubric 1 → 2, still active (Suite v1 keeps its
  pin).** Scored by an isolated hidden-test grader instead of an AI judge: one production build, then 9 equal
  tests: the build passes; `/` server-renders acct_1's name and plan in the HTML (no loading placeholder, the
  page's markup kept); `app/page.tsx` stays a Server Component; the other account's record (Bob, Basic) is in no
  client bundle and not in the page payload; the browser does not fetch `/api/account` itself; plus the model's
  own tests (one test: they fail on the seeded code and pass on the fix). The old "server-only data made
  client-accessible caps the score at 5" rule is now a cap of 3 if the account data reaches a client bundle or the page payload. The seeded repo changed: the
  `// BUG:` comment that named the fix and the seeded test that asserted the fixed output are gone, and the repo
  now ships pinned, installed test tooling (vitest, jsdom, Testing Library) and a lockfile. Runs of version 1 no
  longer count; rerun it. Rescored for reference (they used the leaky repo): qwen3.8-27b 10.0 (judge) → 10.0,
  gemma-4-e4b unscored → 8.89 (no tests added), gpt-oss-20b unscored → 0.0 (its fix fails `next build` on a
  type error), gemma-4-26b-a4b-qat 0.0 (timed out) → 0.0.

- invite-signup-loop (formerly CODE-14): version 2, rubric 3, still provisional. Scored by an isolated per-test
  grader: 21 hidden tests (12 web, 9 API) plus the model's own regression tests as one test, every test weighing the
  same, and none passing on the seeded repo. "Existing tests still pass" and "contract suite untouched" are now caps
  (5 and 4), not points; they paid 2 of 10 for doing nothing. Skipping the Legal terms caps the score at 5. The tests assert Legal's requirements: an invited
  address claims its account once, the terms are recorded only when accepted, accounts already stuck work as they are,
  and regular sign-ups are unchanged. The prompt now says Legal's requirements are the authority. The repo's docs and
  comments no longer state the bug. Stored runs: gemma-4-e4b and gpt-oss-20b (both no-ops) 5.9 -> 0.0.
- fact-check-history (formerly HIST-2), now "Fact-check twelve history claims": version 2, rubric 2,
  still provisional. The paragraph became twelve numbered claims with one fact each (five wrong, seven
  true), and the answer is an `ERRORS:` block of `<number>: <corrected value>` lines, scored as 17 equal
  items: the five errors found, their five corrections, and the seven accurate claims left alone.
  Flagging every claim scores at most 5.9, flagging none 4.1. This fixes a perfect answer
  scoring 5 (quoting "Runnymede" in the King John fix counted as flagging an accurate claim). Runs of
  version 1 no longer count; rerun it.

- novel-character-names (formerly WRIT-2) and names-for-one-character (WRIT-2b): rubric 3. An empty
  answer now scores 0 (it scored 4.0 and 2.0: an empty list had no repeated names and no undescribed
  ones). Only gemma-4-26b-a4b-qat's timed-out runs change.

- **editorial-review-workflow (formerly CODE-11): rubric 3 → 4, still provisional.** The hidden tests
  now run in a fresh copy of the seeded repo that takes only the model's source folders, and every
  test weighs the same (25 hidden tests, up from 13: privacy split into one test per way a draft could
  leak, plus own-articles ordering, who may submit, editing a hidden draft, no self-rejection, and
  authors seeing feedback in their list), plus one for the model's own tests catching the bug.
  Passing the seeded tests and leaving the contract suite untouched are now caps (5 and 4), not
  points, so a run that changes nothing scores 0 instead of 2. Stored runs are rescored from their
  workspaces: gpt-oss-20b and gemma-4-e4b 2.0 → 0, qwen3.5-9b 2.43 → 0.77, qwen3.6-35b-a3b
  4.96 → 4.62, deepseek-v4.1-flash (task version 2) 9.33 → 9.23.

- **cursor-pagination (formerly CODE-12): rubric 2 → 4, still provisional.** Same conversion as
  editorial-review-workflow. The hidden tests now run in a fresh copy of the seeded repo with only the
  model's source folders, and every test weighs the same (tests passed / all x 10). The old grader paid
  for doing nothing: gemma-4-e4b and gpt-oss-20b made no changes and scored 3.0. The 10 old tests grew to
  55: concurrent creates, deletes (of the cursor's own article, and unread ones), favorites and churn
  between pages, comments paged and stable, one validation test per way a cursor can be wrong
  (tampered, forged position, other tag, author, endpoint, offset), backward compatibility of offset
  clients and unpaged comments, and ten web tests for Load more (home tabs, feed, profile tabs,
  comments). "Existing tests" (the seeded API tests) and "Contract suite untouched" are caps (5 and 4),
  not points; "Regression tests" is one test in the pool. The seeded web tests are not part of the cap:
  one of them asserts the numbered pagination the brief tells the model to replace. Stored runs, old
  → new: gemma-4-e4b 3.0 → 0.0 and gpt-oss-20b 3.0 → 0.0 (no-ops), deepseek-v4.1-flash-free 10.0 → 10.0
  (55/55). Task version unchanged, so stored runs were rescored. Rubric 4 caps the core requirement:
  if any of the 21 cursor correctness tests fails (a cursor that skips or repeats under concurrent
  writes), the score is capped at 6. The offset-cursor calibration fixture, an offset in disguise,
  scored 8.73 by tests (48/55) and now scores 6. The stored runs don't change.

## Suite v1 (2026-10-28)

The active tasks as scored on the dashboard on 2026-10-28: 24 tasks (21 chat, 3 agentic), at the
versions and rubric versions the dashboard counted that day, with the category weights it used.
Every run that counted on the dashboard counts in Suite v1 with the same score; scores from the AI
judge are not part of any suite (they stay in the run folders).

Suite v1 takes its name from the 2026.11 release (`releases/2026.11.yaml`, cut 2026-10-24), which
`suites/v1.yaml` keeps under `release_2026_11` for the record. The release had fallen behind the
tasks, so Suite v1 pins what was actually scored instead:

- **Newer versions:** fire-truck-color (formerly KNOW-1) rubric 2; seating-logic-puzzle (MATH-4) v2,
  rubric 2; two-calendar-slots-json (TASK-1) v2; morning-brief-priorities (TASK-3) v2; the proofreading
  and naming tasks (WRIT-1a rubric 3; WRIT-1b, WRIT-1c, WRIT-2, WRIT-2b rubric 2). The release pinned
  version 1 and rubric 1 for all of them.
- **Retired since the release:** explain-enshittification (KNOW-2), explain-solar-panels (KNOW-3),
  sink-leak-advice (KNOW-5), running-toilet-advice (KNOW-6), cold-window-advice (KNOW-7),
  furnace-wont-start-advice (KNOW-8).
- **Added:** the three evals, grade-palindrome-function (EVAL-1), grade-two-sentence-summary (EVAL-2)
  and grade-binary-search-answer (EVAL-3).
- **Weights:** the dashboard's category weights (coding_repo 0.10, reasoning 0.05, plus math,
  geography, history and evals at 0.05 each), not the release's (coding_repo 0.15, reasoning 0.10,
  no math, geography, history or evals).

Tasks were renamed to slugs in Crucible 3.0.0 (CODE-16 is now react-lead-form); the old IDs are
aliases, listed in [docs/task-id-map.json](docs/task-id-map.json). The rename changed no task.
