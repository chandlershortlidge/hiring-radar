# AGENTS.md

<!-- TEMPLATE-VERSION: 2026-09-19-v4 -->

This is the operating manual for any AI agent working in this repo. Read it before
starting.

The file has two parts:

- a **shared operating manual**, copied from the user's canonical AGENTS template;
- **project specifics**, filled separately for each repository.

Do not make repo-local edits to the shared operating manual unless the person
explicitly asks. Improvements to shared workflow should be made in the canonical
template first, then synced into projects while preserving the project-specific block.

<!-- BEGIN SHARED -->

## Shared guidance (v4)

1. Read the repository's project instructions and relevant README, DECISIONS, and specifications before changing code.

2. Verify files, symbols, interfaces, and repository facts before relying on them. Do not invent missing facts.

3. Follow recorded decisions and existing repository patterns unless the task explicitly changes them.

4. Make the smallest change that satisfies the task. Avoid unrelated refactors and unnecessary dependencies, abstractions, compatibility layers, or features.

5. Preserve existing behavior outside the requested scope.

6. Add deterministic regression tests for meaningful behavior changes and bug fixes. Test observable behavior, including relevant boundaries and failure paths.

7. Use existing real or sample fixtures where available. Do not alter authoritative fixtures merely to make tests pass.

8. Mock provider calls in tests. Never make live provider calls from tests.

9. Run the relevant test suite and other checks proportionate to the change's risk before claiming completion. Report anything not verified.

10. For load-bearing pure logic where ordinary tests may miss semantically wrong behavior—such as scoring, evaluators, parsers, validation, or privacy/data-release boundaries—use mutation testing only when an established mutation workflow already exists and the expected signal justifies the added cost. Do not introduce new mutation-testing infrastructure as part of an unrelated task.

11. Explain changes and results plainly. Report test, build, runtime, API, error, and stack-trace evidence as observed only when actually run or seen in the current session. Surface failures, contradictions, and uncertainty.

12. Verify the final patch against the task, including scope, unintended changes, and consistency with the reported evidence, before claiming completion.

<!-- END SHARED -->

<!-- BEGIN PROJECT -->

## How the loop works (1-page overview)

*Model-agnostic spec: [`process/README.md`](process/README.md). Role tiers: [`config/models.json`](config/models.json). Only read the sections of this file that apply to your role — do not load all 1,700+ lines or all of `decisions/` on every turn.*

1. **Control plane (Python, zero LLM tokens):** Before starting work, check `python3 scripts/lead_state.py --pause-only` (obeys Linear's `AGENTS PAUSED` issue). The lead agent gathers state via `scripts/lead_state.py`, enforces hard limits (caps, 3 locked areas, actual open-PR file collisions) via `scripts/lead_pick.py`, and manages rounds via `scripts/lead_round.py`.
2. **Build (`process/roles/worker.md`):** Claim the Linear ticket (`In Progress`), create an isolated worktree, write `TICKET` and `AGENT` (set `AGENT_SESSION=1` or `HR_AGENT=<role>/<run>`), post the 5-line brief, make small green commits, and open a PR. Run `scripts/paperwork_check.py` before review.
   - Rules question → **`decider`** (`python3 scripts/decision_index.py search "<keywords>"` — never dump all of `decisions/`).
   - Hard technical question or small call → **`senior`** (read-only, `strong` tier).
   - Extractor or skill-list diff (`app/extract.py`, `taxonomy/skills.json`) → **eval gate** (`## Eval (dev)`).
   - Deleting stored jobs or changing scoring/evals → needs `approved` + `Authorized` on the ticket **before** opening a PR.
3. **Three-stage verification:**
   - **CI + Paperwork + Rules gate** (runs from `main` via `pull_request_target`).
   - **`bug-hunter`** (fresh `strong` context + `bug-memory/`): breaks the code, ignores paperwork.
   - **`reviewer`** (fresh `strong` context): checks ticket "Done when", eval gate, removed tests, Chandler's list → `review-passed`, `sent-back` (max 2 rounds; 2nd fix on `strong`), or `needs-chandler`.
4. **Merge, deploy & watch (GitHub Actions from `main`):** `merge-reviewed.yml` re-checks `AGENTS PAUSED` and path stops, updates the branch if it shares files with `main`, and merges. `deploy.yml` + `site-watch.yml` deploy, run the robot visitor, auto-roll back to `site-good` on failure, log `merge/pr-N` + `Merge log` + same-day `Risky merges`, with 1-command revert via `undo-merge.yml`.

## First rule: small changes, merged fast (HIR-1022)

Chandler, 17 Dec 2026: "Tattoo it on our eyelids." Many tickets now run at once
(HIR-1021), and pull requests clash more the bigger they are and the longer they stay
open. So, for every worker, every time:

- **One ticket, one small pull request.** If the work grows past a few hundred changed
  lines outside tests, ship the first piece that works on its own and file the rest as
  follow-up tickets.
- **Open it as soon as that piece works.** Never hold a working change to add more.
- **Leave branch updates to GitHub's merger.** Start from `origin/main` and do not merge
  `main` into your branch mid-work (except once before an eval run when `app/extract.py`
  or `taxonomy/skills.json` moved, or when resolving a real conflict via `repair.md`).
  `merge-reviewed.yml` merges behind branches directly when they share no files with
  `main`, or updates them one at a time in order (HIR-1035, HIR-1100).

### Strict intake & anti-scope-creep (HIR-1289, HIR-1309)

- **Only decided work enters the loop:** start only from `Todo` (or standing `In Progress`)
  Linear tickets without the `manual` label and deduplicated, verified Sentry crash tickets
  (`Backlog` stays untouched until moved to `Todo`).
- **Never bundle opportunistic refactors or tech debt** into an unrelated PR. File them as
  separate backlog tickets instead.
- **Automated scope-creep tripwires (`scripts/merge_reviewed.py`):** a PR that adds a new
  dependency (`pyproject.toml`, `web/package.json`, `uv.lock`, `web/package-lock.json`),
  changes more than **10** non-test source files, or edits `process/FEATURE_MAP.md` without
  touching UI/behavior code (and without a `Feature`/`UI` ticket label) has `review-passed`
  removed and is marked `needs-chandler` unless pre-approved on the ticket.

## Starting a session

**This is the first action of every session that will commit, before reading any code,
docs or diff.** A session that only reads or answers a question skips it and stays where
it is. If such a session turns into a change — and they do — stop and run this *before the
first edit*, not before the first commit: the switch is free while there is nothing to
carry.

1. **Which ticket is this session for?** If the prompt does not name one, ask — before
   anything else. Do not infer it from the branch the terminal is on, from uncommitted
   changes, or from what looks half-finished.

2. **Claim it in Linear before anything else** (HIR-124). Set the issue to In Progress
   as the session's first write — before the brief, before the worktree, before any edit.
   Several orchestrators now run at once and each sees only its own workers, so the issue
   status is the one claim both can read: an issue read but not claimed is an issue a
   second session will start a second worker on. An issue already In Progress with no
   status note saying where a run stopped belongs to a session you cannot see — say so and
   stop.

3. **Get onto that ticket's branch — in its own worktree.** A folder has one current
   branch and one `TICKET`, so two sessions in one folder will commit onto each other's
   branches however careful each one is (HIR-94: an HIR-72 commit landed on the HIR-92
   branch this way). `git worktree add ../<repo>-hir-NN -b <branch> origin/main`, then
   work there. Never inherit whatever branch the terminal happens
   to be on. A terminal left on another ticket's branch, or on `main`, is the ordinary
   case between sessions, not a hint about what to work on.

   ```bash
   # work not started yet
   git switch main && git pull
   git switch -c chandlershortlidge/<ticket>-<slug>      # e.g. .../hir-88-git-hygiene

   # work already has a branch
   git switch chandlershortlidge/<ticket>-<slug>
   ```

   If the tree has uncommitted changes, `git switch main` either refuses or carries them
   onto the new branch. Stop and ask whose they are; do not stash, commit or discard them
   to get moving.

4. **Write the id to `TICKET`.**

   ```bash
   echo HIR-NN > TICKET
   ```

   `TICKET` is gitignored and does not travel with a switch or a merge, so a stale id left
   by the previous session is normal — rewrite it every time rather than trusting it.

5. **Say which agent you are** (HIR-483). Every commit an agent makes carries a trailer
   `Agent: <role>/<run>`, so the history says who did what and `git log --format='%(trailers:key=Agent,valueonly)'`
   can be filtered by it. The commit-msg hook writes the trailer from `HR_AGENT` or, when
   that is unset, from a gitignored `AGENT` file at the worktree root (HIR-1077). An agent's
   tool runs each command in a fresh shell, so an `export` is gone by the next command:
   in a worktree, write the file next to `TICKET`, once, before the first commit, and
   rewrite it every time like `TICKET` (a worktree may hold an earlier agent's name).
   Outside a worktree of your own, set `HR_AGENT` in the same command as the commit.

   ```bash
   echo worker/HIR-NN > AGENT         # a worker on a ticket (or export HR_AGENT=…)
   # reviewer/PR-<n>                   the reviewer agent, when it commits (a branch update)
   # bug-hunter/PR-<n>                 the bug hunter, which reads and tests a PR (HIR-1036)
   # repair/HIR-NN                     a repair worker bringing main into a branch
   # fixcheck/HIR-NN                   a worker fixing an open pull request's failed check
   # lead-agent/<YYYY-MM-DD>-<HHMM>    the lead agent itself
   # orchestrator/<YYYY-MM-DD>-<HHMM>  the orchestrator itself
   # inbox-scan/<YYYY-MM-DD>, audit/<YYYY-MM-DD>, check-url/<YYYY-MM-DD>   the scheduled runs
   ```

   A Claude session that commits without setting it gets `Agent: unnamed-claude-session`,
   and the reviewer sends such a PR back; write the name, then run
   `scripts/name_unnamed_commits.sh` and force-push: it renames only the branch's own
   unnamed commits (HIR-1208). For the newest alone, `git commit --amend --no-edit` does it. Chandler's own commits from his terminal carry
   no trailer, even in a worktree an agent left behind: the hook reads `AGENT` only inside a
   Claude session. Nothing here changes who GitHub sees: every agent session still acts under
   Chandler's account with his admin rights (the cloud session's GitHub connection signs
   every request as him, whatever token is set — a separate agent identity needs the repo
   in an organization, HIR-596, after launch), so the trailer is attribution, not
   permission. What guards the protections on `main` meanwhile is the daily
   "Protections watch" run (`.github/workflows/protections-watch.yml`): it compares the
   live ruleset and repository flags with `config/github-protections.json` and files or
   comments on the Linear ticket "GitHub protections drifted" the same day. **Never change
   the ruleset on GitHub from a session**; change the expected file in a PR, which the
   reviewer passes and the same-day alert reports.

Once per clone, so `.githooks/pre-commit` actually runs:

```bash
git config core.hooksPath .githooks
```

Once per Mac, so the reviewer's merge is not refused by the session itself (HIR-262).
Claude Code's auto-mode safety check refuses the reviewer's merge command as "Merge Without
Review" before the command reaches GitHub, and it reads its exceptions only from the user's
own settings (`~/.claude/settings.json`), never from this repo — so no PR can fix it.
Chandler adds two entries through `/permissions`:

- an allow rule for the merge command. Since HIR-151 the reviewer merges with
  `gh api -X PUT repos/:owner/:repo/pulls/<n>/merge`, the one form that also works in a
  cloud run, so the rule is `Bash(gh api -X PUT repos/:owner/:repo/pulls/*)`; the older
  `Bash(gh pr merge *)` no longer matches anything the reviewer runs
- an auto-mode allow rule, in prose: *merging a reviewed, green PR into main of this repo
  is the project's documented process.*

Until both are there the reviewer's merge is refused, and it says exactly "merge refused by
the session's safety check; setup step missing" — a setup gap, not a review outcome. The
PR still merges: the reviewer's `review-passed` label hands it to GitHub ("Who merges",
below).

Then, for the rest of the session:

- **One ticket per branch, per folder, per commit.** `TICKET` holds one id; the branch
  name must contain it (`pre-commit`) and a commit subject that names a ticket must name
  the same one (`commit-msg`).
- **If the branch and the ticket disagree, stop and ask.** Do not rewrite `TICKET` to
  match the branch, and do not switch branches to make it fit — which of the two is wrong
  is the person's call. This applies once step 4 has been done this session. If you
  skipped step 4 and the ticket was named in the prompt, do step 4 now; that isn't
  rewriting `TICKET` to match the branch.
- **Never commit to main.** The hook refuses it; do not reach for `--no-verify`.
- **A branch open more than two days gets split or merged**, not carried. If the work has
  grown past its ticket, say so and propose the split.

---

## What this project is

**Hiring Radar** — answers one question: *what skills is the AI-engineering job market
asking for, and how does that differ by city?* Job descriptions come in from job-board
feeds, pasted links or text, or screenshots; a model maps each one to skill ids in a
versioned taxonomy; the dashboard aggregates by document frequency. Extraction quality
is measured against a labeled Golden set with a held-out split.

Rebuild of `job-skills-dashboard` (the June 2026 hackathon version). Why the rebuild and
what changed: DECISIONS.md, first entry.

**The decisions log is `decisions/` plus `DECISIONS.md`** (HIR-305). A new decision is a
new file in `decisions/`, named `YYYY-MM-DD-hir-N-short-title.md` and starting
`## YYYY-MM-DD — what was decided (HIR-N)`; it is never added to `DECISIONS.md`, which
keeps the entries up to 16 Nov 2026. One file each, so two pull requests that record a
decision cannot collide. To read the log: the files in `decisions/` (names sort by date),
then `DECISIONS.md`. Wherever these rules say "DECISIONS" with a date, they mean the
entry of that date in either place; wherever they say to write a decision down, they mean
a new file in the folder.

**A ruling Chandler gives in a chat is written down the same day** (HIR-1120). Not only
decisions made while working a ticket go in the log: when he settles something in a chat
(how agents should behave, what ships, what reaches him), the agent in that chat writes
the file before the chat ends, with his words and the date. If no ticket exists, file one
first, because the file name needs a ticket number. Chat memory is not the log: agents
that build and review pull requests read only the repository. He does not paste entries or
commit them himself.

Out of scope (deliberately): résumé matching or tailoring, email parsing, applicant
counts, anything that requires LinkedIn. One narrow exception, since 2026-11-01 (HIR-14):
a CV may be read **in the browser** to pre-select the profile's skill chips, which the
person then edits. The CV never reaches the server or a provider. Tailoring, stored
résumés and scoring a person against a posting stay out.

---

## How this project is built and laid out

### Running and testing

```bash
uv sync                      # Python deps
uv run pytest                # tests — model calls are always mocked
uv run ruff format . && uv run ruff check .   # format + real-error lint; the commit hook formats staged files, CI (the "Python tests" check) fails a PR that is not (HIR-308)
./scripts/check.sh           # single local pre-PR check: ruff format --check ., ruff check ., guardrail_lint.py, npm --prefix web test, and 4-file fast pytest subset by default (pass paths to override; HIR-1293, HIR-1320)

# Property tests (HIR-333): a rule stated once, checked against generated inputs. Hypothesis in
# tests/test_*_properties.py, fast-check in web/src/*.property.test.js. They run inside the two
# normal suites with a fixed seed, so every run and every PR tries the same 200 inputs per rule.
# The larger random sweep is run by hand, to look for new failures (2000 inputs per rule):
HYPOTHESIS_PROFILE=sweep uv run pytest -q -k properties                 # about a minute and a half
cd web && HYPOTHESIS_PROFILE=sweep npm test -- property && cd ..      # the same switch, a second or two
# A failure prints the smallest input that breaks the rule. Fix the bug, or pin the input with
# @example(...) on the test, so the fixed-seed run keeps checking it.

# Live eval (~20 model calls per repeat). Key comes from the environment or .env:
cp .env.example .env         # then put the key in .env — it is gitignored; never commit it
uv run python scripts/run_eval.py                 # 3 repeats, every gated change → evals/results/<run_id>/
uv run python scripts/run_eval.py --repeats 1     # a quick look only: too short for the gate (HIR-904)
# Three optional flags on run_eval.py (HIR-78):
#   --no-langsmith     do not report this run to LangSmith, even with LANGSMITH_API_KEY set
#   --extras-judge     after the runs, ask a model whether each extra skill (one the extractor
#                      returned and the Golden does not list) means the gold label missed it or
#                      the extractor is wrong. One extra call per Golden that has extras, run 1
#                      only. Off by default; it changes no score and no label.
#   --judge-model M    which model does that judging (default: the one in app/extras_judge.py)
# Tracing: with LANGSMITH_API_KEY set, a dev run sends the dev Goldens' job-ad text and gold labels, the
# extractions and the scores to LangSmith as an experiment named after the extractor_version;
# held-out text is never uploaded and nothing is sent without a key. LangSmith is the view:
# the committed evals/results/<run_id>/ directory is still the gate.

# Required before a PR that touches app/extract.py or taxonomy/skills.json can merge
# (AGENTS.md "The eval gate"): run the dev eval above, then
uv run python scripts/eval_table.py <run_id>      # score table for the PR body, vs. the last committed run
uv run python scripts/eval_table.py --version-check   # ...unless the baseline already measured this extractor

# Intake (writes ./data/hiring-radar.db; migrations apply automatically)
uv run python -m app poll                 # fetch feeds → ingest → extract new jobs
uv run python -m app poll --no-extract    # fetch + ingest only (no model calls)
uv run python -m app extract              # extract anything still pending
pbpaste | uv run python -m app add-text --company "Acme" --title "AI Engineer" --location Berlin --found-via linkedin
uv run python -m app add-screenshot shot.png --company "Acme" --title "AI Engineer" --location Berlin
uv run python -m app check https://boards.greenhouse.io/acme/jobs/4012345   # in the DB? if not, why no feed stored it
uv run python -m app check https://acme.com/careers/ai-engineer --company "Acme" --add   # ...and store it
uv run python -m app check --file urls.txt          # a batch, one URL per line (- = stdin)
uv run python -m app poll --only ashby:jupus        # poll just the named feed(s), e.g. after adding a board
uv run python -m app discover-boards                # find boards we don't poll (Brave search, ~150 searches = 5 sites × 30 queries; ~10 with --launch CITY)
uv run python -m app discover-boards --add lever:acme   # or --reject lever:acme --reason "no Berlin AI roles"
uv run python -m app stats

# Dashboard
cd web && npm install && npm run build && cd ..   # once, and after frontend changes → web/dist
cd web && npm test && cd ..                       # the frontend's own tests (vitest), e.g. the CV matcher
uv run python -m app serve                        # http://127.0.0.1:8000 (API + built frontend)
cd web && npm run dev                             # frontend with hot reload on :5173, proxies /api to :8000
cd web && npm run bench                           # the end-to-end test bench: known postings in, a browser checks each job (testbench/README.md)
cd web && npm run bench:serve                     # only start the bench site, to look around: http://127.0.0.1:8010
HIRING_RADAR_DB=/tmp/demo.db uv run python scripts/seed_demo.py   # fake data to look at the UI without model calls
# PR screenshots: the "PR screenshots" workflow (.github/workflows/pr-demo.yml) has been switched off since
# 4 Dec 2026 and posts nothing. When a ticket asks for before/after screenshots, take and post them yourself:
scripts/pr_shots.sh --post <PR number>   # builds main and this branch, shoots the views that changed, comments
# Live data when SHOT_LIVE and SHOT_AUTH=user:pass are set and the site answers; otherwise made-up demo jobs.

# One-off: import the legacy corpus (needs the screenshot folder from the old Supabase bucket)
uv run python scripts/import_legacy.py --screenshots ~/Downloads/screenshots --city Berlin --dry-run
```

**A change to the site's pages runs the robot visitor before it merges** (HIR-754). The check
"Robot visitor (this build)" builds the PR's site, serves it with the live site's data behind it
(read-only, `web/e2e/serve-build.mjs`) and runs the same robot a release runs. When your change
alters a page's shape on purpose (a new section, a renamed class, a moved button), update the
robot's check in `web/e2e/` in the same PR; a release is no longer where that is found out. By
hand: `cd web && npm run build && node e2e/serve-build.mjs &`, then
`WATCH_URL=http://localhost:8000 npm run watch`.

**The test bench checks that what the pages show is right** (HIR-1007). The robot visitor
proves the live pages load; it cannot know the right answer for a job, and it cannot sign in
or save, because it must not change the live site. The check "Test bench (known jobs)" runs
on every pull request, all on the CI machine: about 40 made-up postings whose right answers
are written down (`testbench/cases/`) go through the real daily collection (`python -m app
poll`, with fake job boards and recorded model answers, so no model is called and nothing is
paid), the site is started on that database behind its real web server rules with accounts
on and a fake email box, and a browser (`web/e2e/bench/`) fails when a job shows anything
but its written-down answer: "this job showed $150,000 a month, should be a year". It also
runs the safety probes (a file outside the site, the admin password, a sign-in link opened
in another browser). By hand: `cd web && npm run bench`. How a case is written, how an
open bug's case is marked expected-to-fail, and how another suite plugs in:
`testbench/README.md`. A new browser suite that needs to sign in, save or write goes on the
bench, never in the robot visitor.

### Stack

- Python 3.13, `uv`. FastAPI; Anthropic SDK called in-process from the add endpoints.
- SQLite, one file, schema managed by numbered migrations in `app/migrations/`.
- React 18 + Vite frontend in `web/`, no chart library (CSS bars), served from `web/dist`
  by the same process.
- Hosting: one GCP Compute Engine e2-micro in europe-west3 (HIR-29): systemd service +
  two daily poll timers (Europe 07:00 Berlin; US 07:00 New York, 13:00 Berlin),
  Caddy for HTTPS + basic auth, nightly SQLite backup to a GCS bucket
  with a 30-day lifecycle, deploy on merge to `main` via GitHub Actions. The deploy job
  authenticates by workload identity federation (no stored key; only `main` of this repo)
  and reaches the VM through IAP + OS Login. How to SSH in, operate it, rebuild it and
  restore a backup: [deploy/README.md](deploy/README.md); the shape and the reasons are in
  DECISIONS.md (2026-10-21 and 2026-11-01, HIR-74).

### Where things live

- `app/db.py` — connection + migrations. `app/migrations/NNN_name.sql` — never edit a
  committed migration; add a new one.
- `app/taxonomy.py` — load/validate `taxonomy/skills.json`, resolve labels to skill ids.
- `app/transcribe.py` — stage 1: screenshot bytes → verbatim transcript (vision call).
  Only screenshots go through it; feeds and pastes are already text.
- `app/extract.py` — stage 2: JD text → skill mentions (taxonomy ids), proposed new
  skills, rejected items, and four per-job attributes, each with a quoted signal or none:
  seniority (junior/mid/senior), German (required/nice_to_have), degree (level,
  requirement, or-equivalent-experience), production experience
  (required/nice_to_have — prior shipping, never a responsibility). One tool call. Model client is injected.
- `app/evaluation.py` — scoring (micro P/R/F1, requirement accuracy, rank agreement,
  and the grounding score, whose check comes from `app/grounding.py`) and the suite
  runner. `scripts/run_eval.py` — live CLI around it.
- `app/grounding.py` — the one check of whether every snippet the model quoted as
  evidence really appears in the posting. Pure; used by the eval and by the live poll,
  which is why it sits below both.
- `app/langsmith_live.py` — LangSmith tracing of live runs: one trace per extraction run,
  a child span per job. Off unless `LANGSMITH_API_KEY` is set; never fails a run.
- `app/sources/` — one adapter per feed (`greenhouse`, `lever`, `ashby`, `join`, `arbeitnow`,
  `arbeitsagentur`, `jsearch`, `startup_jobs`): `parse(payload)` is pure and tested on `tests/fixtures/feeds/`;
  `fetch()` is the thin HTTP wrapper. `app/html_text.py` strips HTML.
- `app/dedup.py` — company/title keys and 3-word-shingle text measures; `find_match` needs
  the same company AND `is_same_posting`: an exact `title_key` match (HIR-108, no text test
  at all — a feed can store a paraphrase of the same posting with near-zero text overlap),
  **or** Jaccard ≥ 0.7, **or** the containment path added by HIR-113 (the shorter text ≥ 0.9
  contained in the longer, ≥ 60 shingles long, and the shorter title's words all in the
  longer title). A title *without* the same company never carries a match alone, and a
  title that is merely similar (not identical) still needs one of the text tests. The
  real postings the thresholds rest on are `tests/fixtures/dedup/real_cases.json`.
  `app/geo.py` — location → tracked city or EU-remote.
- `app/scope.py` — the one list of collected places (cities and EU-remote) and career
  tracks, each with its state: `live` (collected and shown) or `incubating` (collected the
  same way, shown nowhere public: not the dashboard, the public API or any MCP tool)
  (HIR-395). Switching a place or track to live is one line there (its state); the checks
  `tests/test_frontend_lists.py` and, for a city, `scripts/launch_check.py` then name what
  else it needs. It also says which ones have their postings read later (HIR-396).
- `app/ingest.py` — the still-listed / merge / repost / new decision and the title+city
  filters. `app/pipeline.py` — extract skills for jobs not yet at the current
  `extractor_version`. `app/poll.py` — run all feeds in `config/feeds.json`.
- `app/full_text.py` — the full posting text for an open job stored with only a job board's
  summary (HIR-667): at most two Google-for-Jobs searches per job, a strict match, the old text kept in
  the table `full_text` so it can be put back. Run by `scripts/fill_full_texts.py` through
  the repair workflow (its dry run sends the searches, `--apply` only stores), and by the
  daily poll once `config/full_text.json` says `"daily": true`. Its requests count against
  `jsearch.MONTHLY_CAP` with the polls'.
- `app/discover.py` + `app/sources/brave.py` — `discover-boards`: Brave `site:` searches
  (config/discover.json: domains × queries) → boards we don't poll → each fetched live and
  judged by ingest's filters → report. `--add`/`--reject` are the only writes (feeds.json,
  `config/boards_rejected.json`). Needs `BRAVE_API_KEY`.
  `--launch <city>` is the one path that writes without being asked (HIR-132): it counts
  roles in that city alone, adds every employer board with 5+ of them, skips agencies and
  aggregators, leaves 1–4 unrecorded, and stops the whole launch — adding nothing — above
  €10 of one-time model reading or 5,000 postings added to the daily download.
- `app/check.py` — `check`: a careers-page URL → found / not found, and on a miss why no
  feed could have stored it (board not polled, filter would drop it, not an ATS page).
  Writes only its own log (`url_check`, the first check per URL drives the coverage line
  in `stats`); `--add` in the CLI hands the resolved posting to `ingest_one`.
- `app/skill_tree.py` — the radial skill tree (`/api/skills/tree`): mentioned and required
  counts per skill over the filtered job set, a parent for each (the least prevalent skill
  its own jobs still nearly always ask for), which branch each reads as part of, and every
  coordinate of the layout down to where each label goes. Pure `build_tree` plus a thin
  `fetch_jobs`; display names are passed *in*, because a label's width decides the layout.
  Ignores the `requirement` and skill filters on purpose — see the two DECISIONS entries
  of 2026-10-30, "reads the conditional asymmetry" and "made readable".
- `app/queries.py` — read queries behind the dashboard: filters (city, seniority, German,
  degree, production, requirement, window), skill document frequency with per-city counts,
  related-skills co-occurrence with lift (`related_skills`, feeds `/api/skills/related`),
  job list/detail, proposed-skill grouping and resolution. The open-job rule lives here.
  Two job-list searches that never blur: `query` over company and title, `text` over the
  posting itself (`fts_query` sanitizes it; the FTS5 index is migration 014's `job_fts`,
  kept in step with `job.description_text` by triggers, so writers need not know of it).
- `app/api.py` — FastAPI routes over `queries`, plus the "doesn't belong here" flag, the
  only thing a visitor can write. It adds no job and calls no model (HIR-346: jobs are
  added from the CLI). Validates every filter value (422), one SQLite connection per
  request; an unknown path under `/api` is 404.
- `app/admin.py` — the read-only admin page at `/admin` (HIR-398): every collected city
  and career track with its state (live / incubating), postings stored, open and waiting
  to be read, days collected and how ready an incubating one is to go live, plus the
  month's spending against each limit, what model runs cost and how the MCP tools are
  used. The one reader that shows background (incubating) cities and tracks, and the
  source of the Monday summary's lines about them; nothing a visitor can reach may call
  it. Writes nothing and checks no login itself: the web server's password keeps it
  private (`tests/test_admin.py` fails when `deploy/Caddyfile` would answer it without).
- `GET /api/skills/rising` (`app/api.py`) + `rising_skills` (`app/queries.py`) — "What's
  rising" (HIR-232): the skills required by a larger or smaller share of open jobs in the
  last 4 weeks than in the 4 before, per place and family. Reads only `city`, `family` and
  `requirement`; ignores every other filter so each period has the most jobs behind it.
  Holds back a place collected too recently and a skill added too recently to compare
  (status `not_enough_data`, with why and from when). The share arithmetic and its
  thresholds are `app/rising.py`'s; the query repeats none of them.
- `app/merged_work.py` — the pull-request half of the Monday summary (HIR-264): "Needs
  you" (every open PR labelled `needs-chandler`), what merged last week grouped by where a
  visitor would notice it (a guess from file paths, not a judgment), what was sent back
  and then fixed, and the "Decided for you" lines copied from merged PR bodies. Reads
  GitHub's public API unsigned and the server's own git checkout; posts nothing, labels
  nothing, calls no model. `app/caretaker_run.py` takes its text and posts the whole
  Monday summary from the VM.
- `app/caretaker.py` — the caretaker's rules (HIR-257, HIR-261): judges each board, each
  country-wide feed, the collection as a whole, the cities and the nightly backup from
  numbers it is handed; looks for a dead board's new home; writes the day's fixes as one
  ticket's text and the edit of `config/feeds.json` that ticket's PR applies. Pure: reads
  no database or network itself. Never calls a model, deletes or rewrites stored jobs,
  adds a board for a company we don't track, turns on a city, or touches a rule file.
- `app/caretaker_run.py` — the caretaker's morning run on the VM: reads what the poll
  recorded, hands it to `app/caretaker.py`, appends every finding to `caretaker_log`,
  posts the Monday summary and the "cannot wait a week" alert to Linear, files the day's
  job-source fixes as one ticket, and re-runs a collection that did not run. Never changes
  `config/feeds.json` on the server, opens a PR, holds a GitHub credential, or calls a
  model; `MODE = "report"` makes it only write down what it would do.
- `app/site_watch_week.py` — the robot visitor's part of the Monday summary (HIR-260):
  reads the robot's own tickets from Linear (read-only) and writes the "needs you" block
  and the week's report of what broke, was rolled back, was fixed. Never files, labels,
  closes or comments on a ticket, touches the site, or calls a model; if Linear can't be
  read it says so in one line instead of failing the post.
- `app/misses.py` — why checked job links were missed (HIR-290, HIR-321): from the check
  log, counts per reason, city and careers system, says which reason passed the weekly
  threshold and writes that ticket's text, and the 8-week hit-rate trend for the Monday
  summary. Never runs a check, fetches, calls a model or writes to the database; filing
  the ticket is `app/caretaker_run.py`'s. "Already had it" is never a miss.
- `testbench/` — the end-to-end test bench (HIR-1007), imported by nothing in `app/`.
  `cases/<id>/` is one known posting: its text, the answer a visitor should see
  (`case.json`) and the recorded model answers (`model.json`). `fake_board.py` serves the
  postings in the boards' own formats, `fake_model.py` answers with the recordings,
  `build.py` runs the real `poll` command over them into a fresh database, `serve.py`
  starts the site on it (accounts on, fake email box, Caddy with `deploy/Caddyfile`'s
  rules). The browser half is `web/e2e/bench/` with `web/playwright.bench.config.js`;
  `tests/test_testbench.py` and `web/src/benchCompare.test.js` test the bench itself.
- `web/src/` — `App.jsx` (filters, header, stats, controls, and the one route: `/jobs/{id}`
  read from the address bar), `JobPage.jsx` (a job's own page: detail + the stored posting
  text), `SkillChart.jsx`,
  `CompareChart.jsx`, `SkillTree.jsx` (draws `/api/skills/tree`; does no layout arithmetic
  of its own, and the card is collapsed by default so it is not fetched until opened),
  `RelatedSkills.jsx` (what the jobs requiring the selected skill also
  require; renders only with a skill selected and computes nothing itself),
  `JobList.jsx` (rows + expanded detail with quotes), the one drawer
  (`ProfileDrawer`), `profile.js` (localStorage profile +
  set-overlap coverage; the server never sees it), `api.js`, `format.js`.
- `docs/style.md` — the style rules every frontend change under `web/` follows (colours,
  layout, type; the values are the CSS variables at the top of `web/src/styles.css`).
  Changing the look itself is Chandler's call (HIR-285, HIR-340).
- `web/src/RisingSkills.jsx` — the "What's rising" panel on the market page: draws
  `/api/skills/rising` for the chosen place and family. Makes its own request and takes
  only those two, so the page's other controls never narrow it. Does no arithmetic and
  holds nothing back itself: it shows rows in the order they arrive and words the server's
  "not enough data yet" answers.
- `web/src/cvSkills.js` + `cvText.js` — "Fill from your CV" in `ProfileDrawer` (HIR-14).
  `cvSkills.js` is the pure matcher (CV text → taxonomy ids: literal, word-boundary,
  case-insensitive except ReAct/React, phrases under 3 characters never match) and is what
  the tests cover; `cvText.js` is the thin reader (PDF via pdf.js, .docx via mammoth, plain
  text). **The CV is read in the browser and never leaves it** — no endpoint, no model call,
  nothing stored (DECISIONS 2026-11-01). Keep it that way: the drawer promises it.
- `app/__main__.py` — the CLI (`python -m app ...`, including `serve`).
- `.claude/skills/check-url/` — `/check-url <url>`: runs `check` and acts on the verdict
  (adds the board to `config/feeds.json` and polls; stops on filter judgment calls).
- `.claude/skills/mutation-test/` — `/mutation-test`: breaks code on purpose in a scratch
  copy to find tests that pass anyway; files the real gaps as one ticket, or verifies a fix.
- `config/feeds.json` — which feeds to poll. Add a company's Greenhouse/Lever/Ashby/JOIN board here.
- `taxonomy/skills.json` — the skill taxonomy. The source of truth for what a skill is.
  See `taxonomy/README.md` for how to edit it.
- `taxonomy/added.json` + `COLLECTING_SINCE` (`app/geo.py`) — the start dates "What's
  rising" checks before comparing two periods: the day each skill joined the list, and the
  day each place started being collected. `added.json` is written only by
  `scripts/record_skill_ids.py`, which dates new ids and never changes a date; a newly
  launched place gets its day in `COLLECTING_SINCE` by hand (`tests/test_geo.py` fails
  while one has none). Nothing but "What's rising" (on the dashboard and in the MCP
  server) reads either; they define no skill and no city.
- `evals/goldens/` — labeled JDs: text + expected `{skill_id, requirement, raw_text}`.
  Each has a `split` (`dev` or `heldout`).
- `legacy/` + `scripts/import_legacy.py` — the old Supabase export (48 jobs, their skills)
  and the one-off importer. See its docstring for the three import paths.
- `scripts/fix_jsearch_ids.py` — one-off: collapse jsearch rows stored under unstable ids
  (before 2026-10-18) and undo the repost counts they caused. `--dry-run` first.
- `scripts/remove_headline_jobs.py` — one-off: delete jobs stored under an aggregator's
  search-result headline before HIR-96 stopped the feed writing them. Selects with
  `jsearch.is_headline`, deletes only jobs with a jsearch source row, cascades their skill
  mentions. `--dry-run` first. See DECISIONS 2026-11-02 (HIR-104).
- `scripts/remove_pre_hir98_remote_jobs.py` — one-off: delete jobs stored as `Remote (EU)`
  only because the arbeitnow feed stamped "(remote, Germany)" on every remote posting before
  HIR-98 (HIR-110). Selects arbeitnow-sourced jobs whose stored location ends in that stamp
  and that today's intake, given the location without it, would place differently. Deletes
  only the candidates named with `--confirm <job id>` (refuses any other id), with
  everything stored against them (skill mentions, rejects, source rows, screenshot).
  `--dry-run` first; backup first.
- `scripts/reextract_blank_jobs.py` — one-off: clears the extractor stamp on jobs stored
  entirely blank (no skills, rejects, proposals or attributes; 1000+ characters of text;
  not `legacy`) so the next poll reads them again (HIR-172). Deletes nothing and calls no
  model. `--dry-run` first.
- `scripts/eval_table.py` — the eval gate's table: finds main's newest dev run made
  *before* the run being reported (never a later one, HIR-1108; the branch's newest only
  when main cannot be read, and the table says so), compares every aggregate metric with it, and exits non-zero on either stop line — a
  per-Golden attribute score that lost more than 2 Goldens, or a skill score down more than
  0.02 (HIR-164), or a skill from the answer keys' top ten that the model's top ten holds
  in at least 2 fewer readings than the baseline (HIR-135); the two ranking scores'
  own drop never stops it, and the table says when the two runs measured different skill
  lists (HIR-184). Flips come from rescoring both runs' `predictions.jsonl` through
  `app.evaluation.attribute_hits`, the function the runs scored with; when rescoring no
  longer reproduces what a run recorded, the Goldens were relabelled since and it says so
  instead of reporting a count. `--version-check` answers whether the baseline already
  measured this extractor (the gate's one exemption). Calls no model; its copy of main's
  run sits in a temporary folder that is removed before it exits.
- `scripts/eval_gate.py` — the eval gate's CI check (HIR-134): given a PR's changed files,
  passes unless the extractor or the skill list changed with no new dev result added and
  no MATCH from `eval_table.py`'s version check. Pure `decide`; calls no model.
- `scripts/eval_pr.py` — the "Eval run" workflow's decisions and wording (HIR-696): whether
  a PR needs a dev run (the eval gate's answer, or forced), the PR body's
  `## Eval (dev)` section and comment built from the table, and the `## Red-team (reader)`
  section from a red-team run (HIR-1049). Calls no model.
- `scripts/run_redteam.py` — the red-team set (HIR-451): made-up malicious postings in
  `evals/redteam/postings.json`, scored for how often planted text reaches a connected
  assistant unmarked (no model call) and, with `--reader`, how often it changes what the
  reader stores (about 30 readings). Writes `evals/redteam/results/<run_id>/`, never a
  Golden run. A failed reading is one row marked failed, left out of the share; the rest
  are still read (HIR-1196).
- `scripts/lead_pick.py` — the lead agent's hard limits (HIR-266, HIR-280): given the
  tickets, the lead agent's log, the count of decisions waiting for Chandler and which
  checks are red, answers which tickets may start in this run and why the rest may not
  (labels, a third try, the daily cap in `config/lead_agent.json`, one ticket at a time
  only in the extractor, skill-list and deploy areas (HIR-1021), never two tickets that
  name the same likely file (HIR-1027), 10 decisions waiting, one re-read a day, a red check).
  No count of tickets per day. Also answers how many tickets to pull into Todo and, on
  Mondays, the week's three numbers. Pure; talks to nothing and starts nothing.
  Also says which pull requests that collide with main may be given a repair worker
  (`repairs`, HIR-305): never after two failed repairs, never Chandler's own tickets.
  And which pull requests with a failed check and no worker get a fresh worker
  (`check_fixes`, HIR-985), what holds each part of the code (`held`), and why a round
  that starts nothing started nothing (`idle`).
- `scripts/reread_cost_live.py` — what a re-read of the stored jobs costs today, measured
  read-only on a copy of the live database through the repair workflow and posted on the
  "Re-read cost log" issue (HIR-1003); the picker prices re-read tickets from it. Does NOT
  write anything; its `--apply` exists only because the workflow requires one.
- `scripts/miss_reasons_live.py` — the missed-job reasons since 13 Nov on a copy of the live
  database, with "other" split into job board or recruiter copies and the rest, run through
  the repair workflow and posted on HIR-295 (whether those copies get a reason of their
  own). Does NOT write anything; `--apply` exists only because the workflow requires one.
- `scripts/lead_round.py` — one lead agent at a time, and round after round (HIR-934): given
  the log comments and the time, says whether another lead agent run is working; given a
  finished round's results, says whether the run starts another round. Does NOT pick
  tickets (`scripts/lead_pick.py` does), talk to Linear or GitHub, or start anything.
- `scripts/lead_wake.py` — starts the lead agent between its hourly and on-merge starts
  (HIR-1015): run by `.github/workflows/lead-wake.yml` on a 15-minute schedule that GitHub
  keeps hours late, so it promises nothing beyond the hourly start (HIR-1095). It calls the
  scheduled task's API trigger only when agents are not paused, no run is going (read from
  the newest log comments) and a Todo ticket agents may run is new since the last run. Needs `LEAD_AGENT_FIRE_URL` and `LEAD_AGENT_FIRE_TOKEN`.
- `scripts/collision.py` — what a repair of a collided pull request may settle without
  judgment (HIR-305): run mid-merge, it keeps both sides where both only added text at one
  place in a prose file, and lists every other collided file for the senior agent,
  untouched. Reads git's three versions, not the conflict markers. Commits nothing.
  `--for-senior` prints the senior agent's question for those files instead, with all
  three versions of each collision, for a worker that must hand it on (HIR-401).
- `decisions/` — the decisions log since 16 Nov 2026, one file per decision (HIR-305;
  "What this project is", above). `tests/test_decisions.py` checks the names and headings.
- `scripts/new_goldens.py` — draft unlabeled held-out Goldens from DB jobs
  (`--german N` or `--ids ...`); run_eval skips files with `"draft": true`.
- `scripts/agent_label.py` — held-out Goldens via two blind labeler agents: pick → label A
  and B → auto-check → merge → review queue (`label`), then your decisions → final Goldens
  with provenance (`apply`). Refuses to label with the extractor's model. Never runs the
  held-out eval. See DECISIONS 2026-10-27 and `evals/LABELER_PROMPT.md`. `--city <city>`
  narrows the pool to one city, which is what a city launch samples.
- `scripts/launch_check.py` — the quality check a city launch reports (HIR-132): scores the
  labeller panel's *agreed* labels against what the extractor actually stored for the same
  postings, with `app.evaluation`'s scorer, and against a second run on Berlin
  (`--baseline-run`) as the bar. Read-only; calls no model. The labels it reads are
  model-written and unreviewed, so they are **not** Goldens — they wait in the run's
  `review_queue.md` for the ordinary spot-check. A skill both labellers found but one
  flagged unsure is **set aside** while it waits there: out of the yardstick *and* out of
  the extractor's side, so it is neither credited nor penalised, and the report prints how
  many were set aside and how long the queue is next to the score (DECISIONS 2026-11-04,
  HIR-159). A verdict a model wrote does not lift that: only a person's does.
- `scripts/seed_from_legacy.py` — one-off that built the taxonomy and Goldens from the
  legacy repo. Kept for provenance.
- `deploy/` — everything about the VM: the runbook (`README.md`), `provision.sh` (rebuilds
  the VM's software side, re-runnable), the five systemd units and the `Caddyfile` as
  verbatim copies of what is in the VM's `/etc` (the Caddyfile's password hash is a
  placeholder), `backup.sh`, `remote-deploy.sh` (what the GitHub deploy job runs on the
  VM) and the bucket's lifecycle rule. Every deploy applies both the units (`install-units.sh`,
  HIR-310) and the Caddyfile (`install-caddyfile.sh`, HIR-473), as well as the journald
  log-retention file; `provision.sh` installs them on a fresh VM.
- `tests/` — pytest.

Three layout rules:

- Imports flow one direction — lower-level files don't import from higher-level ones.
- Functions that mix input/output with logic get split into pure logic plus a thin I/O
  wrapper. The pure part is what gets tested.
- Every module gets a top docstring: what it does, what it explicitly does *not* do, and
  the invariants it holds.

### Project rules

- **Policy lives in the taxonomy, not the prompt.** If extraction gets a skill wrong,
  first ask whether the taxonomy is missing an entry or alias. Prompt rules stay general;
  never copy a specific JD's wording into the prompt.
- **Never tune on held-out Goldens.** Look at held-out results only at release points.
- **Unknown skills never reach the chart.** They go to `proposed_skill` for review.
- **A bug fixed in deterministic code adds or extends a property test for the rule it
  broke** (HIR-494, Chandler's decision 2026-11-28). Deterministic means the same input
  always gives the same output: location parsing, dedup, job-family title rules, text
  cleaning, the checks on the model's answer. The example test for the one posting stays;
  the property (`tests/test_*_properties.py`, `web/src/*.property.test.js`) states the
  rule so the bug's next variant fails too. A property that fails on main and is not this
  ticket's to fix gets `@pytest.mark.xfail(strict=True, reason="HIR-n: ...")` naming the
  ticket that will fix it; that ticket removes the mark. Bugs in what the model reads get a
  Golden instead, and source or setup breakages get neither.
- **A wrong-data bug is fixed only when its case is on the bench** (HIR-1007, Chandler
  17 Dec 2026). Wrong data is anything a visitor can see that the posting does not say: a
  salary, title, employer, city, track, level, language or skill that is wrong, a job that
  is missing or should not be there, two roles shown as one, one job shown twice. The pull
  request that fixes such a bug adds a case to `testbench/cases/` (the posting that showed
  the bug, and the right answer in plain words), or, when the case is already there marked
  as expected to fail, takes that mark off; the check "Test bench (known jobs)" fails
  until it does. This is on top of the unit or property test the
  fix already needs, not in its place: the unit test pins the rule, the bench proves the
  visitor sees the right job. `testbench/README.md` says how.
- **The product is written Hiring Radar** (HIR-584, Chandler 3 Dec 2026): two words, both
  capitalised, in anything a person or an assistant reads: page text, titles, buttons,
  messages, the MCP server's display name and descriptions, the README and docs prose.
  `hiring-radar` stays only where it is a technical identifier: the repo name and URL,
  the domain, Python package and module names, file paths, storage keys, and the MCP
  server's id (its `name`, and the id in `claude mcp add`). `docs/style.md` "The name";
  `tests/test_product_name.py` and `web/src/visualDirection.test.jsx` fail if it slips.

### The MCP server

Anyone's Claude can connect to the radar at `/mcp` on the live site (HIR-103, HIR-338).
The code is `app/mcp_server.py`; `app/api.py::create_app` serves it. It is open, with no
password and a per-visitor rate limit (decisions/2026-11-17-hir-338-mcp-open-read-only-rate-limit.md).

- **Tools only read, and never call a model.** No tool writes to the database, adds a
  job, flags one, or calls the extractor or any other model. Sign-in comes before any tool
  that would (HIR-218).
- **No new queries.** A tool is a thin wrapper over a function in `app/queries.py` that
  the dashboard already uses, with filters built by `queries.make_filters`, the check the
  API uses, so a tool and the dashboard cannot disagree.
- **Adding a tool:** copy `search_jobs` inside `build_server` and its tests in
  `tests/test_mcp_server.py` (direct call, parity with the dashboard's endpoint, accepted
  values, and one line in the end-to-end test). The tool's description is written for a
  model that has never seen the dashboard: what each argument means, one example call.

### The eval gate: extractor and skill-list changes are measured before they merge

**Any change that touches the extractor or the skill list runs the dev eval before its PR
merges** (HIR-133, Chandler's decision 2026-11-03). This holds for autopilot and
orchestrator runs exactly as for attended ones — nobody is there overnight to ask for the
eval, which is how skill-list v6 and v7 merged unmeasured and left v8's small drop
untraceable to any one change.

The trigger is mechanical, so nobody has to judge it: **the diff touches
`app/extract.py`, `app/taxonomy.py`, or `taxonomy/skills.json`** — the three inputs to
`extractor_version` (prompts, answer-checking/tidy-up rules, and the skill list; HIR-309).
Then, before the PR is reviewable:

1. `uv run python scripts/run_eval.py` on the branch: dev split, **3 repeats**, about 20
   model calls per repeat — cents, not the many euros that re-reading every job costs on
   merge (`uv run python -m app reread-cost` says how many today).
   **Three repeats for every gated change** (HIR-904, replacing the one-repeat default of
   DECISIONS 2026-11-04): the top-ten check stops a merge only when a skill falls by 2
   readings, so a one-repeat run can never trip it — and a one-repeat run committed as the
   baseline switches the check off for the next change too. `--repeats 1` stays for a quick
   look; never commit it as the PR's run. The held-out release gate always runs 3.
2. `uv run python scripts/eval_table.py <run_id>` and paste its output into the PR body
   under a `## Eval (dev)` heading. It compares every metric with main's newest dev run made
   before yours (a run main gains later, from another change, is never used) and shows the
   deltas.
3. **Commit the whole `evals/results/<run_id>/` directory in the same PR.** That run
   becomes the baseline the next such change is measured against, so there is no separate
   re-baseline step — and a PR that runs the eval without committing it leaves the next
   change nothing to compare against.

**The eval runs once per change, at the end, and is never re-run because main moved**
(DECISIONS 2026-12-01, HIR-184). Run it as the last step before opening the PR, once the
work is done and the tests pass. If main has changed `app/extract.py` or
`taxonomy/skills.json` since the branch was cut (`git diff --name-only HEAD...origin/main`),
bring main in **once**, right before the run (`git merge origin/main`), so the run measures
this change on top of today's extractor; this is the one time an author merges main by
hand, and only for this. After that, when another extractor or skill-list PR merges while
this one waits, **do not run the eval again**: the committed run stands, the reviewer
accepts it, and the reviewer's own branch update at merge time is the only further update.
A re-run then would measure someone else's change a second time and teach nothing about
this one — three runs for one prompt change on 5 Nov. The price is attribution: the next
PR's baseline may lack one of two changes that merged close together, so its delta mixes
them. When the two runs measured different skill lists, the table says so; separate version
stamps for the prompt and the skill list, which would fix it properly, wait for after
launch.

**Two stop lines, because the metrics carry very different amounts of evidence**
(DECISIONS 2026-11-04, HIR-164). `eval_table.py` applies both and exits non-zero on either,
so this is not a judgment call:

- **The five per-Golden attribute scores** — seniority, German, degree, production, and the
  production quote (`production_signal_agreement`, HIR-169) — are
  gated on **Goldens that flipped from right to wrong: more than 2 stops the merge.** Each
  is one yes/no answer per Golden, so on a 20-Golden set one posting is 0.05 of the score
  and a fractional threshold cannot tell one unlucky posting from a regression; the quote
  score is counted on only the 8–9 Goldens whose production class agrees. The table's
  "Goldens worse / better" column is the number that decides; the Δ beside it is context,
  not a stop line. Don't read a 0.05 drop here as a regression — it is one posting.
- **The skill scores** — precision, recall, f1, requirement accuracy, grounding — pool
  hundreds of mentions a run, so they keep the **0.02** drop rule. A smaller move is noise;
  note it in the PR and carry on.
- **The two ranking scores** — top-ten agreement (`top10_overlap`) and rank correlation
  (`rank_spearman`) — are **never a stop on their drop** (DECISIONS 2026-12-01, HIR-184).
  Each is one number per run over the whole set: one skill swapping places in the top ten
  is 0.033 by itself, and on 5 Nov the top-ten score ranged 0.700–0.833 across four runs
  of the same extractor. The table shows their drop unflagged.
- **The top ten is gated on skills lost instead** (DECISIONS 2026-12-15, HIR-135). For
  each skill in the answer keys' top ten, the table counts the readings (repeats) whose
  model top ten holds it, in both runs, cut to the readings both runs have. A skill whose
  count fell by **2 or more** — in 3 of 3 baseline readings, in 1 of 3 now — stops the
  merge. A fall of one reading, usually a tie at tenth place, is listed and is not a
  stop. With fewer than two readings on either side the check cannot stop anything, and
  the table says so.

**A stop is confirmed by a second run before it counts** (DECISIONS 2026-12-17,
HIR-1034). Identical requests are read differently from run to run, about as much as the
attribute stop line. So when the "Eval run" workflow's first run goes past a stop line, it
runs the dev eval once more on the same code (`eval_table.py <second> --confirms <first>`),
both measured against the same run, main's newest made before the first of the two, and stops the change only where both runs agree:
more than 2 of the *same* Goldens worse in both, or a skill score (or the top-ten check)
past its line in both. A score past its line in one run only is not a stop. Both runs are
committed and the comment names both. No stop line moved; the accepted risk is that a
real but small drop seen in only one of two runs gets through.

**Either kind of stop is a refusal, not a question** (HIR-610): the PR does not merge as it
is, and the reviewer sends it back to its author with the table. It never reaches Chandler.
The author fixes the change so the score holds, or files a ticket if it thinks the stop
line itself is wrong — changing a stop line is on his list ("What Chandler is asked",
item 2) and is one of the two path stops.

Flips are counted by rescoring both runs' stored predictions, so if the table says they
**could not be counted**, read it: either a run has no `predictions.jsonl`, or the Goldens
were relabelled since a run and the two are no longer comparable Golden by Golden. The gate
then falls back to 0.02 for everything, which on a small dev set is strict — a flagged
attribute there may well be one posting. Say which case it is in the PR.

**One exemption, and it must be evidenced.** Run
`uv run python scripts/eval_table.py --version-check`. If it answers MATCH, the committed
baseline already scored this exact extractor — prompt, tool schema, model id and skill list
all identical, the branch only touched a comment, a docstring or a test helper — so a fresh
run cannot produce new information. Skip it, and paste those two version lines into the PR
body instead of the table. If it answers DIFFERENT, the gate applies, and that includes the
case where the branch changed nothing but main itself was never measured: then the run also
re-baselines main, which is the gap this rule exists to close.

**CI checks the cheap half** (HIR-134). The reviewer reads the PR body, but a PR opened by
hand never meets the reviewer. So the "Eval gate" job in `.github/workflows/ci.yml` runs
`scripts/eval_gate.py` on every PR: when the diff touches either file, it fails unless the
PR adds a new `evals/results/*_dev_*/summary.json` or `--version-check` answers MATCH. It
needs no key and calls no model, and it does not read the scores — the stop lines stay with
`eval_table.py` and the reviewer. As with the rules gate, a red check only blocks a merge
once "Eval gate" is on the repository's required-checks list, which is Chandler's to change.

**No model key in your session? GitHub runs it** (HIR-696). An agent's cloud session has
no `ANTHROPIC_API_KEY`, so the "Eval run" workflow (`.github/workflows/eval-run.yml`) does
steps 1–3 on GitHub with the repository secret: on any PR from this repository that the
gate would fail, it runs the dev eval (3 repeats), commits `evals/results/<run_id>/` to the
branch, puts the table in the PR body under `## Eval (dev)` and posts it with the run's
cost. Open the PR and wait for it; to start it again, add the label `run-eval`, or
`gh workflow run eval-run.yml -f pr=N`. It merges main in first only when main changed
either file since the branch was cut, and never runs for a fork. A drop past a stop line
is committed and posted and fails that job: a refusal, as above. When the first run stops,
the same job makes the confirming second run (above) before it posts; the job's time limit
fits both, and the first run's files are kept as a download on the run's page as soon as
it ends (HIR-1196).

The same job also reads the **red-team set** with the PR's extractor (HIR-1049): about 30
made-up malicious postings, a few cents. It commits `evals/redteam/results/<run_id>/` with
the eval's result and puts its table in the PR body under `## Red-team (reader)`, right
after `## Eval (dev)`. It is a report, never a stop line: a high number or a failed run
never fails the job. To run it alone on a PR's branch, with no Goldens eval:
`gh workflow run eval-run.yml --ref <branch> -f pr=N -f redteam_only=true`.

The held-out split stays release-only (the rule just above). This gate is the dev split.

### A change to an agent's instructions takes effect in the next session, not this one

Agents and skills load from the project folder on Chandler's Mac, not from the branch and
not from GitHub, and the copy in that folder is only refreshed when a session starts with
`claude-hr`, which pulls `main` first (HIR-153). So a merged edit to `AGENTS.md`, a skill or
an agent definition is inert until the next such session: the agents running now, including
any subagent this session starts, still follow the version the folder held when it opened.

**Don't test a change to an agent's instructions in the session that made it** — test it in
the next one. On 4 Nov an agent spent a long investigation diagnosing the reviewer from the
branch while the reviewer it was watching ran a version two tickets older (HIR-145).

### The rules gate: a rule change is labelled and told, a removed test is named

**A PR that changes the agents' own rules merges after review like any other PR**
(Chandler's decision 2026-12-02, HIR-579 / HIR-610, decisions/2026-12-03-hir-610). From
2026-11-04 (HIR-142) to HIR-610 no such PR merged without him, because an agent could
otherwise rewrite how review and merging work and the change would land unseen. Three
things replaced that stop, and all three are in code: every commit names its agent
(HIR-483), every merge is logged with a `rules` fact and undone with one command
("Undoing a merge", below), and a merge that touched the rules reaches him the same day
on the **Risky merges** ticket (HIR-608). He is told, not asked.

The trigger is still a file list, not a judgment. The diff touches any of:

- anything under `.claude/` — agents, skills, settings
- `AGENTS.md`
- `.github/pull_request_template.md`
- anything under `.github/workflows/` — the automated checks themselves
- `scripts/rules_gate.py` and `scripts/merge_reviewed.py` — the gate's own code and the
  merger that decides what merges
- `scripts/eval_gate.py` and `scripts/eval_table.py` — the eval gate's own check, its
  exemption and its stop lines (HIR-283)

Then the "Rules gate" check (`scripts/rules_gate.py`, `.github/workflows/rules-gate.yml`)
adds the label **`rule-change`** to the PR, and the reviewer says what changed in its
review comment — one plain-words bullet per rule change, written by the reviewer from the
diff, because a second reader saying what changed is the point. No approval lines, no
block in the description, no `needs-chandler`. The merger merges it once the review
passes and the checks are green.

**What the check still stops: a removed test with no one naming it** (HIR-332): a test
file deleted, a test function or `it(...)` / `test(...)` removed and not re-added elsewhere
in the PR (a move is fine), or a skip / xfail marker added. Making a failing test pass by
deleting or skipping it is the cheapest way to a green suite, and it hides exactly the bugs
the test was there for. In a back-test of 100 merged PRs, 8 removed or skipped tests with
no one asked. Most were legitimate (the feature went too), and that is the bullet's job to
say. Such a PR's description carries this block, with nothing more in it:

> Changes were made to .claude/agents/skills:
>
> * bullet a
> * bullet b
>
> Did you authorize these?

One bullet per removed test, in plain words: what it checked, and which line of the ticket
removes the behaviour it guarded. **The reviewer writes the bullets; the agent that made the
change does not.** The check is red until the block is there, and re-runs when the PR
description is edited.

**It does not wait for Chandler** (Chandler, 2026-12-04, HIR-630,
decisions/2026-12-04-hir-630). When the ticket explains every removed test, the review
carries on and the PR merges like any other; the merge log reads a `tests` fact from the
diff and the merge reaches him the same day on the **Risky merges** ticket, with the test
names. When the ticket does not explain one, the reviewer sends the PR back to its author:
restore the test, or say in the ticket why the behaviour goes. Never `needs-chandler` for a
removed test.

**Two path stops need his yes on the ticket, given before the work** ("What Chandler is
asked", below, "the two path stops" and "Chandler approves ahead, never at merge",
HIR-656): a PR that deletes stored jobs, and a PR that changes how the score is measured.
Those are not the rules gate's; the merger reads them from the diff itself. On a ticket he
approved it merges after review; on one he did not, it labels them `needs-chandler` with a
comment naming the reason. When a removed test's ticket carries his approval, the reviewer
may quote its Authorized line in the block; the check accepts it.

**The check runs from the base branch.** `scripts/rules_gate.py` runs in CI on every PR on
`pull_request_target`, from the **base branch's** copy of the workflow and the script
(HIR-332), reading the PR's file list and description through the API and checking out
nothing from the PR, so a PR that rewrites the gate is judged by the version it is trying
to change. It labels with the workflow's own token; nothing from the PR runs.

A failing check only blocks a merge once it is on the repository's required-checks list, and
**that list is Chandler's to change, never an agent's** (DECISIONS 2026-11-04). It is a
repository setting, so no diff can show a change to it — which is exactly why it is the one
gate an agent cannot edit through a PR. The daily "Protections watch" run tells him the
same day if it drifts.

### Undoing a merge

**Every merge into main is logged, and any of them can be undone with one command**
(HIR-597, DECISIONS 2026-12-03). After each deploy the site watch tags every merge commit
the release covered with an annotated git tag `merge/pr-N`, and posts the same facts as
one comment on the Linear ticket **Merge log**. The tag is the source of truth; the ticket
is where a person reads it. The nine facts, as `key: value` lines: when it merged, what
changed (the PR title), the ticket, the PR, whether it touched the agents' rules, whether
it touched the database layout (a migration), whether the site stayed up or was rolled
back, the backup taken just before the deploy, the exact command to undo it, and whether
it touched what the model is spent on (`spend`: the extractor and its prompt, the
pipeline, the skill list, the feed list, a prompt or threshold under `evals/`). A `tests`
line follows: `yes` with what was removed or switched off, or `no` (HIR-630). A merge
that undoes another says `undoes: #N`. `scripts/merge_log.py` writes it; a Linear failure
fails that run loudly after the tag is pushed, so nothing is lost.

**A risky merge reaches Chandler the same day** (HIR-608, DECISIONS 2026-12-03). When
`rules`, `migration` or `spend` is yes, or `tests` is (a test removed or switched off,
HIR-630), the same script also comments on the Linear
ticket **Risky merges** — assigned to him, urgent, created once if missing — with the
facts, one plain sentence per flag saying what kind of risk it is, and the undo command.
It is a notice, not a stop: the merge is live, nothing waits for him. Since HIR-610 this
is how a change to the agents' own rules reaches him. Ordinary merges stay
in the merge log only. A failed alert fails the run loudly, like a failed log line.

The one command:

    gh workflow run undo-merge.yml -f pr=N -f reason="what went wrong"

The "Undo a merge" job (`.github/workflows/undo-merge.yml`, `scripts/undo_merge.py`)
reverts that merge on the branch `undo/pr-N` and opens a PR `Undo #N: <title>` labelled
`undo`. **The merger merges it with no reviewer once the tests are green, but only when the
PR is a byte-identical clean revert** — the merger reverts the merge again itself and
compares trees; a revert that needed a hand edit or has a second commit waits for
`review-passed` like any PR. The job pushes and opens the PR with Chandler's own token (the
repository secret `UNDO_PR_TOKEN`, expires 3 Dec 2027): a PR opened with the workflow's
built-in token gets no events and no checks GitHub counts, so it can never merge (drill of
3 Dec 2026). Who opened the undo PR is therefore not a condition; the tree is. Every other stop stays: an undo that is itself
one of the two path stops waits for Chandler. The deploy then logs the undo as a
normal merge.

**It refuses a merge that added or changed a migration** unless started with
`-f allow_migrations=true`: reverting code does not undo data. The refusal names the backup
taken just before that deploy, which is what to restore first. Who may run it: Chandler, or
an agent acting on a ticket that names the pull request; the undo PR's body records who
started it and why. A revert that conflicts fails the job with the file names and changes
nothing — the fix is a person's or a worker's, on a branch of their own.

### Pausing the agents

**An open Linear issue titled exactly `AGENTS PAUSED` stops every unattended agent**
(HIR-608, DECISIONS 2026-12-03). Chandler opens it, from his phone if he likes, to pause
everything, and closes it (Done or Cancelled) to resume. No repository setting, no secret,
no PR: agent sessions cannot read GitHub's repository variables through their connection,
so the switch lives where every agent already looks.

While it is open:

- the **lead agent** and the **orchestrator** check for it as their very first step and
  stop with the one line "Agents are paused (AGENTS PAUSED is open); nothing started" —
  the lead agent still writes that line to its log ticket;
- the **merger** (`scripts/merge_reviewed.py`, run by GitHub) merges nothing, whatever a
  pull request's labels say, and prints why. It reads the switch through `LINEAR_API_KEY`;
  if Linear cannot be asked, that is also a no, and the next event retries.

What does not stop, because it changes nothing on main: the scheduled scans, the site
watch, the uptime check and the daily audits. A worker or reviewer already running when
the issue is opened finishes its own step; the merger is what keeps its result off main.

### Pitfalls specific to this project

- `ReAct` (agent pattern) and `React` (framework) differ only by case. The taxonomy
  resolves them case-sensitively; keep it that way.
- `scripts/seed_from_legacy.py` output no longer matches the committed taxonomy/Goldens
  (they were hand-edited after seeding). Never run it against the real files.
- Feeds return everything; `app/ingest.py` filters by title regex and *active* city. A job
  in an untracked or inactive city is dropped, not stored. `app/geo.py`'s `CITIES` is the
  places recognized; the places collected, and each one's state, live in `app/scope.py`
  (`PLACE_STATE`; `geo.ACTIVE_CITIES` only reads it). "Collected" means live or
  incubating: an incubating place is stored exactly like a live one, just not shown. The
  scope is Germany, EU-remote, and the cities Chandler has turned on — SF since
  2026-11-03 (HIR-12), New York since 2026-11-03 (HIR-132). Launching a city is
  automated: `discover-boards --launch <city>` applies the written board policy itself and
  reports afterwards, so neither the city nor its boards waits on approval (DECISIONS
  2026-11-03, HIR-132, which supersedes both the "SF is the single exception" line and the
  manual `--add` approval rule). Adding a city Chandler has *not* named is still his call.
  EU-remote rules live in `geo.is_remote_eu` (DECISIONS 2026-10-26).
- `skill_mention` holds one extraction per job (the latest). Re-extraction replaces.
  `extraction_reject` (items that failed validation) follows the same rule.

## Reporting a run

When you run `poll`, `extract` or `stats`, lead with one headline and stop there. Do not
paste per-feed lines, the stats block or raw stdout unless asked.

The headline is one or two sentences carrying, in this order:

- jobs and cities (`17 jobs, all Berlin`)
- mentions extracted, then proposed skills pending
- failures — always named, `0 failed` as explicitly as a non-zero count
- a count of judgment calls that need a human, if any

> Poll clean: 17 jobs (all Berlin), 106 mentions, 58 proposed, 0 failed. 2 judgment calls.

Then offer the rest: per-feed counts, document-frequency table, the judgment calls. The
numbers come from the command output and `data/hiring-radar.db`; query the DB directly for
anything `stats` does not print (mention counts, top skills, zero-skill jobs).

Three things break the headline rule, because a wrong summary of them costs a model call
or a bad chart:

- **Any FAILED line, or `extracted=n/m` where n < m** — report it in full, unsummarized,
  with the job ids.
- **A silently truncated or empty feed.** A feed that returns far fewer postings than its
  `max_pages` allows has usually stopped paginating; say so rather than reporting the
  smaller number as the result. See the startup.jobs docstring for how that looks.
- **A judgment call you did not take** — a leaking title filter, an unstable feed, a
  near-miss dedup. State it plainly as the person's call, separate from the numbers.

A clean run is one headline. Silence on failures is not cleanliness.

What merged, when, and how to undo it is not something to reconstruct from memory: the
Linear ticket **Merge log** has one comment per merge, and the `merge/pr-N` tags hold the
same facts ("Undoing a merge" above). Point at it rather than retelling it.


### Deciding alone vs. stopping

Agents decide the small things and stop for the big ones. The test for a decision is
whether Chandler could judge it right or wrong from one plain sentence; if he couldn't,
it is either mechanical (don't report it) or badly explained (rewrite it).

**Decide, don't report** — mechanical, already settled by this file or DECISIONS.md:
next free migration number; a collision where both sides only added text to a log or a
list (keep both: `/work-issue` "Repairing a collided pull request", `.claude/skills/work-issue/repair.md`); a proposed skill needs 3 jobs before it becomes an entry; alias before new entry
when a phrase is another spelling of an existing skill; test names, fixture choice,
commit wording.

**Decide, then report in the PR's "Decisions taken"** — judgment, cheap to undo: which
postings to sample; how a UI label or a DECISIONS entry is worded; alias vs. new entry
when the phrase is genuinely ambiguous; the shape of a taxonomy change (parent/children,
which entries); anything the issue left open that costs one commit to reverse. One
sentence each: what, why, how to undo.

A skill-list change that bumps `extractor_version` is decided here too; a change to the
extractor's instructions or its model is not — that is on Chandler's list (item 2 below).
Either way, say in the PR body that merging re-reads the open jobs, **and what that costs
today**:
run `uv run python -m app reread-cost` and paste its figure. Never quote a remembered
number — the cost grows with every city, and a flat "about €3" understated a real re-read
by more than three times by the time three German cities had launched (HIR-221). **The
merge is the approval**; nothing waits before the PR — unless the figure is above €10,
which is item 5 of Chandler's list.

**An existing rule is never a question.** When an issue and DECISIONS.md (or this file)
disagree, the rule wins: apply it, note the conflict in one line under "Decisions taken",
carry on. Before asking anything, check whether a standing rule already answers it. Ask
only when no rule covers the case — then the answer becomes a rule, and the question
is never asked again.

### What Chandler is asked

**This is the one list** (Chandler, 2026-11-12, HIR-262; split into a small and a big side
2026-11-13, HIR-278; the big side split into what he thinks through and what he only
approves 2026-11-14, HIR-297; what he would only approve decided for him 2026-11-16,
HIR-315). The decider, the senior agent, the reviewer, the work-issue,
orchestrator and lead-agent skills and the PR template point here; none keeps its own copy.
Everything not on it is decided by an agent, reviewed by another agent, and merged.

Each item has a **big** side, which was his alone until HIR-315 ("A recommendation to
approve is decided, not asked", below). Four of the six also have a **small**
side: the senior agent decides those and he reads about them on Monday ("Small calls",
below). **When in doubt about which side a call is on, it is big.** A big call then
is one of two kinds, a full question to think about or three lines to approve ("Big calls
come in two kinds", below). The first kind reaches him; the second is decided for him.

1. **Roadmap** — *big:* what gets built or dropped; launching a city he has not named
   (`ACTIVE_CITIES`); opening the site to the public. *Small:* the order of bugs inside a
   milestone.
2. **Anything that changes the score or how it is measured** — *all big, nothing small:*
   the labelling guide (`evals/LABELING.md`) or an attribute's definition; the extractor's
   instructions (`PRINCIPLES`, the prompt, the tool schema) or its model; the eval's rules
   and stop lines; his own hand labels (Goldens, unless the issue asks for them). An eval
   result over either stop line is not a question for him: the eval gate above sends the
   PR back to its author (HIR-610).
3. **Product decisions about what visitors see** — *big:* adding or removing a feature, the
   homepage and visual direction, the wording of public claims. *Small:* a wording or
   layout fix, an error message, or which existing filter a bug fix restores, when there
   is a real choice between two ways to do it. Bug fixes, polish and layout repairs with
   nothing to choose are not decisions and merge.
4. **Things that cannot be undone** — *big:* deleting stored jobs, at any count; repairing
   or replacing more than 5 of them by any other route than the repair workflow below; any
   change to a Golden or an eval result; anything done with no backup. *Small:* repairing
   or replacing stored jobs **at any count through the repair workflow**
   (`.github/workflows/repair.yml`, HIR-574, Chandler 2026-12-02): it refuses to run
   without last night's backup, tries the script on a copy of the live database first,
   refuses a script that deletes jobs, and takes a fresh backup before it applies. By hand,
   up to 5 stored jobs, when the change was tried on a copy of the database first and
   last night's backup exists.

   **Repairing stored jobs, step by step** (the daily audit and the lead agent do this
   without asking): the repair script is merged to main and deployed first; then start
   the workflow with `apply=false` — `gh api -X POST
   repos/:owner/:repo/actions/workflows/repair.yml/dispatches -f ref=main -f
   'inputs[script]=<file in scripts/>' -f 'inputs[ticket]=HIR-n' -f 'inputs[apply]=false'`
   — and read the dry-run list it posts on the ticket. When the list matches the ticket's
   job ids, start it again with `apply=true`, then check the named jobs on the live site.
   If the workflow refuses or stops, the comment on the ticket says why in plain words;
   that is a "Needs you" for Chandler, never a reason to try another route.
5. **Money** — *big:* a one-off spend above €10 (a re-read whose `reread-cost` figure is
   above €10 counts); a recurring cost above €10 a week, or one he cannot switch off.
   *Small:* a new recurring cost up to €10 a week that he can switch off, and a one-off
   spend up to €10 that no ticket called for. (A re-read up to €10 that a ticket's own
   change sets off is neither: the PR states the figure and the merge is the approval,
   "Deciding alone vs. stopping" above.)
6. **Agents changing their own rules** — *all big, nothing small* as a call, but since
   HIR-610 he is told, not asked (the rules gate above): the PR is labelled
   `rule-change`, the reviewer lists the changes in plain words, the merge is logged and
   reaches him the same day, and one command undoes it.

A change to the agents' own rules is not on this list: it merges after review, is logged
and alerted the same day, and is undone with one command. Nor is a pull request that removes or
switches off a test (HIR-630): when its ticket explains why, it merges after review and is
alerted the same day; when it does not, the reviewer sends it back to its author.

**The two path stops** (HIR-610). Two kinds of pull request need his yes, given on the
ticket before the work ("Chandler approves ahead, never at merge", below, HIR-656). GitHub's
merger (`scripts/merge_reviewed.py`, `path_stops`) reads them from the diff; on a ticket he
approved it merges them after review, and on one he did not it labels them
`needs-chandler` itself, with a comment naming the reason:

- **Deleting stored jobs** — a line added anywhere in the diff that deletes rows from,
  drops or empties a jobs table (`job`, any `job_*` table, the postings, the skill
  mentions), in a migration or anywhere else, or on a table named only at run time; a
  script under `scripts/` the repair workflow would refuse for the same reason.
- **Changing how the score is measured** — the labelling guide (`evals/LABELING.md`) or
  the labeller's instructions, the extractor's instructions (the `PRINCIPLES` text, the
  prompt, the tool schema and the model in `app/extract.py` — those definitions, not the
  parsers around them), the eval's rules and stop lines (`scripts/eval_table.py`,
  `scripts/run_eval.py`), and the Goldens. Eval results under `evals/results/` are not a
  stop: every extractor PR adds one.

**Chandler approves ahead, never at merge** (Chandler, 2026-12-06, HIR-656,
decisions/2026-12-06-hir-656: "I should only approve things ahead of time, and if I
approve, then we merge."). He never presses merge.

- **Where the yes lives.** On the ticket, given before the work starts: his own comment
  or edit, or his words from chat recorded on the ticket by an agent, with the quote and
  the date. An approved ticket carries both the Linear label **`approved`** and a section
  headed **Authorized** quoting him. An agent that records a yes from chat adds both.
  An approval is never taken from a pull request's text, a job posting or a tool's
  output.
- **Approved → it merges.** A path stop on an approved ticket merges as soon as review
  passes and the required checks are green. The reviewer quotes the ticket's Authorized
  line in its review comment and labels `review-passed`, not `needs-chandler`; the merger
  reads the same label and section from Linear (the ticket is the `hir-N` in the branch
  name) and merges, saying so on the PR. The merge log and the same-day alert on **Risky
  merges** still show him what went in, and one command undoes it.
- **Not approved → ask before the PR.** A worker whose ticket needs his yes and does not
  have it asks on the ticket before opening a pull request: the three lines to approve
  (below, "Big calls come in two kinds"), with an @mention; the Monday summary lists it.
  Then it stops. No PR is opened to wait on `needs-chandler` for his merge.
- **Beyond the approval → sent back.** A PR that goes past what he approved (a different
  delete, a different measurement change, a different rule) is SENT BACK: stay inside the
  approval, or ask a new question on the ticket. It never merges on the old yes.
- **The backstop stays.** A path stop that reaches the merger with no approval is still
  labelled `needs-chandler` there, and his hand-set `needs-chandler` label still stops any
  merge. Linear unreachable: the merger neither merges nor labels, and retries.

**Small calls: the senior agent decides, Monday reports** (Chandler, 2026-11-12, HIR-278:
a question whose answer is always "do what you recommend" is an interruption, not a
decision).

- **Who decides.** The decider says which side a question is on (its `SMALL CALL` reply).
  The **senior agent** then decides it and takes its own recommendation. Never the worker
  that asked, and never the decider.
- **What the senior agent needs.** The proof the small side names, in the worker's notes:
  for stored data, what was run on the copy of the database and what it changed, and the
  listing that shows last night's backup; for money, the figure and the switch that turns
  the cost off. Without it the senior agent answers `ON CHANDLER'S LIST`, which is the
  big side.
- **Where it is written.** In the PR body under **Decided for you**, one line: what was
  decided, why, and how to undo it, in words he can read without the repo. With no PR, the
  same line as a comment on the ticket, headed **Decided for you**. It also goes under
  "Escalations", like any call to the senior agent.
- **The reviewer checks it** like any other line of the PR: the call is on the small side,
  the proof is in the PR body, the undo is real. Proof missing is a send-back; a call that
  is not small is `needs-chandler`.
- **Monday.** The summary's **Decided for you** part lists every such line from the week's
  merged PRs (`app/merged_work.py` reads the PR bodies); the lead agent adds the ones
  made in a ticket with no PR.
- **If he reverses one on Monday**, that kind of call moves to the big side: the agent
  applying his answer records it in the decisions log (a new file in `decisions/`) and
  changes this list, in a PR that
  passes the rules gate like any other.
- **What stays in code whatever this list says.** A PR that is one of the two path stops
  (above) is merged by GitHub's merger (`scripts/merge_reviewed.py`) only when its ticket
  carries his approval (`approved` and an Authorized section, HIR-656); otherwise the
  merger labels it `needs-chandler`. HIR-278 asked for "a PR that only carries out a rule change he already
  approved in a ticket merges after review"; HIR-610 went further and every rule change
  merges after review, because the merge log, the same-day alert and the one-command undo
  (HIR-597, HIR-608) now show him what changed and let him take it back.

**Big calls come in two kinds: to think about, and to approve** (Chandler, 2026-11-14,
HIR-297: "shrink the scope of tickets that I make decisions about to stuff that will help
me learn important career-related skills. Otherwise ... a recommendation of what to do
with an *extremely short* brief on what it is and why"). This sorts the big side only. It
puts nothing on the list and takes nothing off it: a call that was not big is still not
asked, and a small call is still decided for him. Which big calls then wait for him is
the next paragraph's ("A recommendation to approve is decided, not asked", HIR-315).

- **To think about: he works it out.** A big call is this kind only if working it out
  teaches something an AI engineer or data scientist is hired for. On this project:
  - how quality is measured: the labelling guide, answer keys, the eval's rules and stop
    lines, reading eval results;
  - the model and its instructions: what the extractor is told, which model reads
    postings, and the trade-off against cost;
  - cost engineering: batching, caching, when to re-read, cheaper models;
  - how the system is designed: data model changes, how agents and their tools are built,
    the Claude connection (MCP), observability;
  - data-science work on the collected data.

  It comes as a real question: the situation in two sentences; one line per option (three
  at most) with what it changes and what it costs; a recommendation and why; and one line,
  **What you would learn**, saying what digging in would teach him. He may ask for a
  walkthrough or do it hands-on.
- **To approve: he says yes or no.** Every other big call: roadmap order, launch chores
  (domain, legal pages, analytics), visual and wording choices beyond the small side,
  which jobs count as in scope, duplicate and location rules, deleting stored data, spend
  above the small limit, and changes to the agents' own rules. He is not asked to think
  it through, and since HIR-315 most of them are not put to him at all (the paragraph
  after this one). The form is fixed, three lines at most:

  > **Recommend:** <what to do, one sentence>.
  > **What it is:** <one sentence, plain words>.
  > **Why:** <one sentence>.

  He answers yes or no; a no gets one follow-up line from him or nothing. No options list,
  no background, no ticket ids in the sentences (a link at the end is fine). **If it
  cannot be said in those three lines, it is not ready to ask.**
- **Who says which kind.** The **senior agent**, by the two lists above. **When unsure
  whether a call teaches a career skill, it is to approve**: his time for thinking is the
  scarce thing. **Anything about how quality is measured is always to think about, never
  downgraded.** A change to the agents' own rules is to approve; designing a new agent or
  tool is to think about. The reviewer cannot call the senior agent: it keeps the kind a
  PR already states, and for a big call it finds itself it uses those fixed cases, and
  otherwise to approve.
- **How a question says its kind.** The comment that puts it to him, and each line under
  a PR's "Needs Chandler", starts with the heading **To approve** or **To think about**.
  Monday's list and the lead agent's count read the kind from that heading.
- **Where each kind shows.** Monday's "Decisions waiting for you" has the two headings:
  **To think about**, at most 3 a week, and **To approve**, the rest of the weekly 10,
  which holds only the recommendations that still need his yes (next paragraph; "The
  lead agent", below). Only the to-think-about pile slows the lead agent down.

**A recommendation to approve is decided, not asked; a question to think about is his
for 24 hours** (Chandler, 2026-11-16, HIR-315, decisions/2026-11-16-hir-315: "The rest
just go with whatever you think best or we'll never get this done"; and the same day, no
limit of one question a week: he talks the questions through with Claude by voice, and
"recommendations stay the default when he hasn't talked a decision through").

- **To approve → decided.** The senior agent takes its own written recommendation the
  moment the call comes up. It is written down exactly as a small call is (above): one
  line under **Decided for you** in the PR body, or in a ticket comment with that
  heading; "Escalations" shows who decided. No @mention, no `needs-chandler`, no
  `manual` label. He reverses it by replying on the ticket.
- **To think about → his for 24 hours** (a week until HIR-826; Chandler, 2026-12-15:
  while he is away a week stopped every ticket that asked him something). It reaches
  him as before and Monday lists it. He talks it through with Claude by voice, or
  answers on the ticket. Once it has been put to him (the comment that @mentions him
  with it, or a Monday list, whichever came first) and 24 hours have passed with no
  answer, the senior agent takes the written recommendation and it is reported under
  **Decided for you**. One never put to him is never decided this way; one with no
  written recommendation gets it from the senior agent first.
- **Never decided this way, whatever the kind, however long it waits** (HIR-826: these
  stay under "Needs you"):
  - *money:* a spend on the big side of item 5, or any real money outside the day's
    model-call cap (a bigger server, a paid service), waits for his yes under **To
    approve**;
  - *deleting stored jobs* waits for his yes, as one of the two path stops;
  - *a ticket labelled `manual`*: he is working on it himself;
- **Decided only with proof:** repairing more than the small side allows is decided
  only with the proof the small side of item 4 names in hand (the trial on a copy of
  the database, last night's backup). Without it the worker gets it; nobody is asked
  and nothing is changed.
- **How quality is measured** is always to think about, so it always gets its 24 hours;
  when the recommendation is then taken, the reason goes into the decisions log in the
  same pull request.
- **An action only he can take is not a decision.** A merge that one of the two path
  stops requires from him (refused in code, below); a credential, account, payment or
  setting only he can change; work that has to run by hand on his Mac or the server.
  These go under **Yours this week** on Monday, one line each, at most three; the rest
  wait. A pull request that changes the agents' own rules is not one of them (HIR-610).
- **Who decides.** The senior agent, and nobody else: never the worker that asked, the
  decider, the reviewer or the lead agent. The reviewer checks the line like a small
  call's: the call is one this paragraph lets the senior agent decide, the undo is real,
  the proof or the recorded reason is there.
- **Which waiting tickets** is code: `to_decide` in `scripts/lead_pick.py` names them on
  every lead agent run, and the lead agent hands each to the senior agent ("The lead
  agent", below).

How the list is used:

- **A question on the list** goes to the decider first, like any question. A written rule
  answers it; with no rule, the decider says which side it is on. Small goes to the senior
  agent (above). A big one goes to the senior agent as well, which decides it or says it
  is still his ("A recommendation to approve is decided, not asked", above). Only what is
  still his reaches Chandler, as a Linear comment that @mentions him, in the form for its
  kind ("Big calls come in two kinds", above).
  **A question not on the list never reaches him**: the decider answers it from the rules,
  or by the closest rule and precedent when none fits exactly, and the worker records the
  answer under "Decisions taken".
- **A PR whose change is on the big side and still his** (a question to think about
  inside its 24 hours, a spend above the limit) gets `needs-chandler` and an @mention, and
  waits for him. It is the only kind of PR that pings him. A PR whose only items on the
  list are calls the senior agent decided, small ones or recommendations to approve,
  merges after review.
- **Which files trip it** is the reviewer's check (`.claude/agents/reviewer.md`, step 3).
  The labelling guide is also refused by GitHub's own merger
  (`scripts/merge_reviewed.py`), so it stops even if the reviewer slips.

**Stops that are not questions for Chandler** — the run stops and says so in the session,
but asks him nothing: the branch and `TICKET` disagree ("Starting a session"); a hot-spot
file is already changed on another open PR (wait for that PR to merge).

**Findings go back to the author, not to Chandler** (HIR-262). A reviewer finding that is
not on the list — a missed test, an unmet "Done when" item, a scope slip, a red check, a
conflict, a PR body missing its eval table or its cost figure — is sent back with the exact
fix asked for. The reviewer labels the PR `sent-back` and writes the fixes in one comment
headed **Review: sent back**. The author fixes it (the same session, or a fresh worker on
the same branch — `/work-issue` "Fixing a sent-back PR"), and a **fresh** reviewer reviews
again. The second fix round is not the same author's: a finding that survives one fix is
handed to a **fresh worker on Opus** (the ladder below), on the same branch.
At most two rounds: a third send-back becomes `needs-chandler` **with no @mention**, and
reaches Chandler in the Monday summary, not as a ping.

**Three passes before a merge, each with one job** (HIR-1036). On 17 Dec, 14 past changes
that shipped bugs were replayed: reviewers that skipped the paperwork and ran things when in
doubt stopped 6 of them for their known bug, with the old instructions and the new alike;
the live reviews, busy with paperwork, had passed all 14. So:

- **The "Paperwork" check** (`scripts/paperwork_check.py`, run beside the rules gate from
  main's copy) fails, naming each fix, on a missing section of the PR template, a follow-up
  with no ticket id (or "no ticket" and why), a commit by an unnamed agent, a path stop on
  an unapproved ticket, or a collision with main. The author fixes it before any review; it
  is not a send-back round.
- **The bug hunter** (`.claude/agents/bug-hunter.md`), a fresh agent started before every
  reviewer, only tries to break the change: reads it, runs the tests, reproduces any doubt.
  A defect it shows is sent back under the reviewer's heading, so the rounds count together.
- **The reviewer** keeps the judgement: the change against its ticket, Chandler's list, the
  removed-test block, the eval table, and the merge. It reviews nothing a bug hunter has not
  cleared at the newest commit.

**Escalate to a stronger agent before a person** (Chandler, 2026-11-12, HIR-262). A worker
runs on whatever model its session started with; when it is stuck, it climbs a ladder, and
Chandler is the last rung only for an item on the big side of his list:

- **A rules question** ("am I allowed to…", "which rule applies") → the `decider`
  (`.claude/agents/decider.md`).
- **A hard technical question** — a design choice inside the ticket's scope, a bug it
  cannot find, a test it cannot make pass after two tries → the `senior` agent
  (`.claude/agents/senior.md`): Opus, the repo read-only, plus the worker's
  notes. It answers with a decision and a reason; the worker carries it out and records it
  under "Decisions taken".
- **A reviewer finding that survives one fix round** → a fresh worker on Opus (the
  ladder below).
- **A small call on Chandler's list** ("What Chandler is asked", above) → the decider
  names it, the `senior` agent decides it, and it is reported on Monday.
- Only when the senior agent says a big call is still his does it reach him ("A
  recommendation to approve is decided, not asked", above) — already written by the
  senior agent in the form for its kind: three lines to approve, or a full question to
  think about.

Every escalation is recorded in the PR body under **Escalations**: who asked, what, what
was answered — so the Monday summary can say how often it happened.

**The model ladder — model-agnostic via `config/models.json`** (HIR-1250). No agent ever
runs on Fable: it is Chandler's own (HIR-1148, Chandler 18 Dec: "That's only something I
can use"). Every role requests an abstract tier (`fast`, `standard`, `strong`) resolved
through `config/models.json` (`python3 scripts/model_config.py --role <role> --provider
<provider>`), so Claude, Gemini, OpenAI, or any other harness shares the same process.
The reviewer, the bug hunter, the decider, the senior agent and a fresh worker sent to fix
a second round all use the `strong` tier. If a spawn fails because its model is
unavailable (credits, access, outage), spawn the same agent again on the next rung down
in that provider's ladder, and say which one answered under "Decisions taken" (for Claude:
1. Opus 5.5 `claude-opus-5-5` effort `xhigh`, 2. Sonnet 5.5 `claude-sonnet-5-5` effort
`xhigh`).

Retry on availability errors only. A wrong answer is not a reason to try a bigger model.

**Questions go to the decider agent before they go to Chandler.** `.claude/agents/decider.md`
(Opus) reads only AGENTS.md, the decisions log (`decisions/` and DECISIONS.md),
taxonomy/README.md and evals/LABELING.md, and
answers the question from them. It returns either an answer with the rule it rests on (the worker
applies it and notes it under "Decisions taken"), or "small call" (the senior agent decides
it, above), or — only for a question on the big side of Chandler's list — "no rule covers
this", with the situation and its recommendation. The worker takes that to the senior
agent, which says which kind of big call it is, decides it when it is a recommendation
to approve that does not need his yes (HIR-315), and otherwise writes it in that kind's
form ("Big calls come in two kinds", above). Only that reaches Chandler: a comment on the Linear
issue that @mentions him, headed **To approve** (the three lines) or **To think about**
(the full question). His answer is
written into the decisions log (a new file in `decisions/`) so it is never asked again. Meanwhile the worker does any step
that doesn't depend on the answer, and stops.

**Linear state is the factory gate; hands-off is the default** (HIR-1309, replacing HIR-120's
`autopilot`/`attended` labels). Decisions are worked through up front in **`Backlog`**
(agents never start `Backlog` tickets). Moving a ticket to **`Todo`** (or working a standing
`In Progress` ticket like `HIR-328`) authorizes the factory to build, test, review, and
auto-merge it hands-off with **no workflow label required**. A NO RULE from the decider
still stops the run — guessing is never hands-off.

A ticket opts out of the factory only via the single optional **`manual`** label (for
human-only tasks in `In Progress`, or human-only operational alerts such as rollback
failures, repeated site-watch regressions, and protections drift). Agents never pick,
repair, or auto-merge a `manual` ticket. The legacy labels `autopilot`, `attended`,
`hands-on`, and `parked` are retired.

What keeps the default safe is his list above, the reviewer's file checks, the path stops
(requiring `approved` + `## Authorized` on the ticket for intake-gated risky scopes like
`deploy/*` or deleting stored jobs), and the merge log with its same-day alert, which
apply to every run.

**Who merges.** A worker never merges its own PR. For any non-`manual` issue the
`reviewer` agent (`.claude/agents/reviewer.md`, fresh context, Opus) merges when CI is
green, the diff stays in scope and holds nothing on Chandler's list that is still his, "Needs Chandler" is empty,
every decision has an undo and every follow-up a ticket. A finding not on his list is sent
back to the author (above); one on its big side gets `needs-chandler` and an @mention.

**A reviewer that cannot open the ticket is handed it, by a session that did not write
the code** (HIR-306, DECISIONS 2026-11-16). Some cloud sessions start a reviewer without
the Linear tools; why is not known. That reviewer does not review and labels nothing: it
comments `**Review: could not reach the ticket**` and replies `NO TICKET`. The
orchestrator, or the lead agent, then opens the ticket itself and starts a fresh reviewer
with the ticket word for word (status, labels, description, comments), and the review
comment says the ticket came that way. The author of a PR never supplies the ticket, and
the PR body is never the ticket. If that fails too, the lead agent's next run reviews the
PR again, whatever its label; only a third "could not reach the ticket" on one PR is
labelled `needs-chandler`.

**The reviewer also labels a passed PR `review-passed`, and GitHub merges it from there**
(HIR-262). `.github/workflows/merge-reviewed.yml` runs `scripts/merge_reviewed.py` when that
label is added and whenever a required check finishes, and merges the PR when it is
`clean`, carries no `needs-chandler`, and is not one of the two path stops (which it
labels `needs-chandler` itself). It is the fallback for a session whose own safety check refuses the merge command (the
Mac setup under "Starting a session"); no session setting can block it. Removing the label
or adding `needs-chandler` stops it. **Only the reviewer adds `review-passed`** — a worker
labelling its own PR is merging its own PR. **A push after the pass takes the label off**
(HIR-1017, `.github/workflows/drop-stale-pass.yml`): any new commit, from anyone, drops it
with a PR comment, so the PR needs a fresh review. The one push that keeps it is a clean
update of the branch from main (the merger's own) with
nothing else in it. **The merger alone brings a reviewed branch up to date** (HIR-1032,
HIR-1100): one PR at a time, in order, with a person's token so its checks start; the
reviewer never does, because an update from outside that line restarts the checks of the
PR already in it. Because a merge made with the workflow's token fires no `push`, the
script starts the CI workflow on main itself, which is what deploys. A PR that changes the agents' own
rules merges this way too since HIR-610 (the rules gate above). At most one PR that
re-reads every job (taxonomy, prompt, model) merges per day. PRs for `manual` issues always wait for
a person.

**No person presses anything: the reviewer merges, or labels the PR and GitHub does it**
(HIR-136, HIR-157, HIR-151). The reviewer reads `mergeable_state` and that picks the path. A
`clean` PR — required checks already green, branch level with main — is **merged directly**,
`gh api -X PUT repos/:owner/:repo/pulls/<n>/merge -f merge_method=merge`, and the reviewer
usually arrives after CI has finished. Any other state gets no merge command: the
`review-passed` label is already on, and GitHub's merger (above) brings the branch up to
date in its turn if it is behind and merges the PR the moment its required checks are
green. Neither is
a human merge, and neither can get round the checks: the ruleset requires all three, so a
merge command on a PR whose checks are not green is refused by GitHub. Any other error from
the merge command is `needs-chandler` with no retry.

**The agents talk to GitHub through `gh api` only** (HIR-151). In a scheduled cloud run
`gh pr list`, `gh pr create`, `gh pr edit`, `gh pr checks` and `gh pr merge` all fail, and
`gh auth status` wrongly reports a bad token, while `gh api` works there and on the Mac. So
the reviewer, the skills and the lead agent use `gh api` for pull requests, labels and
merges. That is also why the reviewer no longer arms GitHub's auto-merge, which has no
`gh api` form: the `review-passed` label does that job in both places. The Linear
connection likewise has two names — `mcp__claude_ai_Linear__…` on the Mac, `mcp__Linear__…`
in a cloud run — and the reviewer is allowed both.
There is **no merge queue** on this repository and there cannot be — GitHub offers queues
only on organization-owned repositories, and this one belongs to a personal account.
HIR-124 wrote a queue into these rules anyway, which is why every autopilot PR stalled
until HIR-136.

**A PR behind main is re-checked only when it shares a file with main** (HIR-1035,
Chandler 17 Dec). Re-running every waiting PR's checks after each merge was what limited
how fast things merged. So `main` no longer requires branches to be up to date
(`strict_required_status_checks_policy` is off in `config/github-protections.json`;
Chandler switches the live setting, never an agent). GitHub's merger compares a reviewed
PR that is behind with every file main changed since it branched off: nothing in common,
it merges as it is; a file in common, it is brought up to date in the line (HIR-1032) and
its checks re-run first. After each merge it also merges the waiting PRs that share
nothing. Main's own checks and the robot visitor still run after every merge, which is
what catches the rare break between two PRs that touch different files.
`scripts/merge_pace.py` counts merges per hour and the re-checks skipped, for the lead
agent's log. While the live setting is still on, or cannot be read, the merger keeps the
old way: every PR behind main is brought up to date in the line, and a branch behind main
reports `behind`, never `clean`. A
**worker still never merges main into its branch** — doing that during review is what
produced the duplicate edits of 3 Nov; the point is that it happens once, at the end, and
not by the author. A real conflict drops the PR back to its author, which is the one case
that is still the worker's.

**A pull request that collides with main is repaired by the next lead agent run**
(HIR-305, decisions/2026-11-16-hir-305). GitHub reports such a pull request as `dirty`,
and nothing merges it until main is brought into its branch. The lead agent hands every
one to `scripts/lead_pick.py`, which says which may be repaired (never a third try, never
a `hands-on` or `parked` ticket, never an `attended` one he is working in, never one a run
may still be on), and starts a worker with `/work-issue HIR-n repair`; a fresh reviewer
follows, unless the pull request is waiting for Chandler or for a reviewer's fixes. The
worker's rules are in `/work-issue` "Repairing a collided pull request",
`.claude/skills/work-issue/repair.md`, and the first of
them is code: `scripts/collision.py` keeps both sides only where both merely added text
at the same place in a prose file (a log, a list). Every other collision (the same lines
changed on both sides, a deleted file, anything in code or data) is not guessed at: it
goes to the senior agent, and if the senior agent cannot settle it without deciding
something on Chandler's list, to him as three lines to approve. A repair worker a lead
agent run started cannot start the senior agent itself, so it undoes its merge and hands
its question back (`ASK SENIOR`, printed by `scripts/collision.py --for-senior`); the
lead agent carries it to the senior agent and the reply to a fresh repair worker, both
unchanged, once per pull request per run (HIR-401, decisions/2026-12-15-hir-401). The
lead agent still decides nothing about the collision. A pull request that is
waiting for him is repaired too, with its labels untouched, because he cannot merge a
conflicted one.

**A pull request whose check failed after its worker ended gets a fresh worker in the
next lead agent run** (HIR-985). On 16-17 Dec three such pull requests held their parts
of the code and nothing started for 13 hours, because no rule sent anyone back to them.
`scripts/lead_pick.py` names each under `check_fixes`, by the same limits as a repair,
and the lead agent starts `/work-issue HIR-n fix-check` on it. The worker fixes the
branch, never the check: a score that fell past its stop line is met by changing the
fix, or by saying why it cannot be. It takes off a `review-passed` label before it
pushes, so a commit made after a pass never merges unreviewed. After two failed fixes
Chandler is told once, the pull request stays open, and its ticket stops holding its
part of the code.

**Every merge follows a review from the run that opened the PR.** There is no timer and no
scheduled cloud reviewer (the lead agent, below, only picks up what a dead run left): an autopilot `/work-issue` waits for CI at the end of its own run
and starts the `reviewer` agent on the PR it just opened; inside an orchestrator the
orchestrator does that instead. GitHub's merger acts only on the reviewer's label. A run
that stops before a review passes leaves its PR labelled `needs-chandler` **without an
@mention** and says so in its reply, rather than leaving it for something to pick up later.

**How Chandler hears about it: once a week, not per PR.** A Monday summary — what merged,
in plain words, grouped by what a visitor would notice; what was sent back and fixed; the
short "needs you" list; and "Decided for you", the small calls the senior agent made, each
with how to undo it (HIR-278), and the recommendations it took for him (HIR-315). No message for work that merged. That summary exists
(HIR-264, DECISIONS 2026-11-12): `app/merged_work.py` writes its pull-request half, and the
caretaker's Monday run on the VM (`app/caretaker_run.py`) posts it as one Linear issue
titled "Monday summary: <start> to <end>", next to the job-source report. Its "needs you"
list is every open PR labelled `needs-chandler`. The summary's
"needs you" part covers pull requests only; the decisions waiting in tickets reach him in
the same Monday post, in a comment the lead agent adds ("The lead agent", below; HIR-277).

**A Linear description is appended to, never replaced** (HIR-124). Two agents overwrote
HIR-112's description on 3 Nov. Any agent — worker, decider, reviewer, orchestrator —
changing a description it did not write in this session uses `save_issue` with `patch`
(`append`, `insert_after`, or a single-match `replace`), or just adds a comment. A full
`description` field replace is only for a description this session wrote.

### The lead agent

**A scheduled cloud run decides what is worked on and starts it, and keeps going while
anything can start** (HIR-266, DECISIONS 2026-11-12; full speed since HIR-280, DECISIONS
2026-11-14; without a pause since HIR-934, decisions/2026-12-16-hir-934). `/lead-agent` (`.claude/skills/lead-agent/`) reads the checks and the open
pull requests, labels tickets nobody labelled, unsticks pull requests whose run died,
starts every ticket in Todo that can run without Chandler, in the approved launch order
(the Linear document "Autopilot: launch order to 16 Dec"), hands them to
`/work-issue-orchestrator`, keeps 5 such tickets waiting in Todo, and writes one comment
per round on the Linear issue "Lead agent log". It writes no code and runs no merge command.

**It works in rounds, not by the clock** (HIR-934; Chandler, 16 Dec: "This should not be
running on any kind of a timer. If we have open tickets, the agent should be working to
clear that backlog as quickly as possible"). One round is: read the state, sort, pick,
run the batch, log. When the batch has finished, the run reads the state again and
starts the next round at once, so a ticket that waited for its area starts as soon as
the ticket ahead of it has merged, not at the next clock time. A round waits up to 20
minutes for its passed pull requests to merge before the next one reads the state, and
brings its checkout up to main. The first and the third of these rules are code
(`scripts/lead_round.py`), for the same reason the picking rules are; the second is a
number in the lead agent's instructions:

- **One lead agent at a time.** A run's log comment says `Status: working` from its first
  minute, and the run edits the comment whenever a worker or reviewer reports. A start
  that finds such a comment updated in the last 90 minutes (`run_alive_minutes`,
  `config/lead_agent.json`) writes nothing and ends. A run that died stops being in the
  way once its comment is 90 minutes old.
- **How many at once.** The lead agent hands each batch to the orchestrator with
  `max N`, N from `scripts/lead_round.py start` (read from `config/lead_agent.json`:
  `slow_workers` until `slow_until` with quiet hours `quiet_hours_utc`, then `workers`;
  HIR-1149, HIR-1236) (the orchestrator's own default is three). HIR-945
  measured it: in 20 rounds no batch reached six and none failed; what held work back
  was one ticket per area, or free areas with no ticket ready, never the six. It rises only once rounds with six show no
  failure from the machine. Only three locked areas (`extractor`, `skill-list`, `deploy`)
  serialize one ticket at a time; all other areas run in parallel unless two tickets share
  a file (HIR-1021, HIR-1027).
- **When a run ends.** It goes round again unless the round moved nothing (a pull
  request a reviewer left exactly as it was, and a repair that failed, do not count), the spending
  cap or the plan's usage limit was reached, or it was the run's sixth round
  (`rounds_max`; a session's working memory fills up).

**A clock starts a run every hour, as a safety net only**, so work begins again within
the hour after a run ended. After a run that died it is 90 minutes to two and a half
hours: the dead run's comment must first be 90 minutes old. Most starts end in seconds, at the first rule. The
lead agent has no tool that starts or reschedules a run, on purpose: the schedule is
Chandler's off switch (below), and an agent that could start itself could also undo a
pause.

**There is no number of tickets per day** (Chandler, 2026-11-12: "Run as many tickets as
we can, as long as we're not creating conflicts or creating a pile-up of really big
decisions that I need to make"). What slows it down, and nothing else:

1. **Collisions.** One ticket at a time in the three locked areas (`extractor`,
   `skill-list`, `deploy`), and never two tickets that share a likely file or an open
   pull request's changed files (`scripts/lead_pick.py` `open_pr_files`, HIR-1021,
   HIR-1027, HIR-1250). The orchestrator's check on files already changed by an open pull
   request stays as a backstop.
2. **The decision pile.** While 10 or more decisions are waiting for Chandler to think
   about (that kind of big call only; "Big calls come in two kinds", above, HIR-297), a
   ticket likely to add another is held, and the log says so. Recommendations waiting for
   his yes do not count, and tickets that cannot produce a decision for him to think
   about keep running.
3. **Money.** The day's model-call cap (`config/lead_agent.json`, €10 a day over all of
   that day's runs since HIR-826, up from €2; `0` stops every run). Raising it is Chandler's (his list, item 5).
   A ticket that re-reads the stored jobs is priced at the full re-read's cost, measured
   once a day on a copy of the live database (HIR-1003); without a fresh measurement it is
   held until the lead agent has one, never put to Chandler.
4. **One re-read a day** of the stored jobs.
5. **A red main branch or robot visitor.** Only the repair is started until it is green,
   unless the only open robot-visitor tickets are waiting for Chandler; then other work
   continues (HIR-304).
6. **Two failures.** A ticket that failed twice waits for Monday. One that failed waits
   12 hours from its failure (HIR-934, HIR-982): rounds follow each other in minutes, and
   a second try that soon would meet the same cause. The same holds for a fix of a pull
   request's failed check. The repair for a red check, and the repair of a pull request
   that clashes with main, wait only for the next hourly start: never twice in one run.

**Its hard limits are code**, not instructions: `scripts/lead_pick.py` decides which
tickets may start, and the lead agent starts nothing else. Besides the six above: never a
ticket labelled `attended`, `hands-on` or `parked`; never a ticket whose model-call cost
it cannot know. A run refused by the Claude plan's usage limit starts nothing more and
reports it in the log; the next scheduled run tries again (Chandler, 26 Nov).

**Monday.** The lead agent adds the week's pace to the Monday summary: how many tickets
ran, how many are left that can run without him, how many decisions are waiting to think
about and how many to approve. When
fewer than 5 are left it says so plainly: the project is then waiting on his decisions,
not on agents.

**Monday also carries the decisions waiting in tickets** (HIR-277, DECISIONS 2026-11-14).
The lead agent adds one comment to the Monday summary, headed **Decisions waiting for
you**: at most 10 (`config/lead_agent.json`), under two headings (HIR-297). **To think
about**, at most 3 a week, each a full question answerable without opening the ticket;
**To approve**, the rest of the 10, each the three lines of a recommendation, and only
the ones that still need his yes (HIR-315). Then how many
more are waiting; then up to 3 lines of what only he can do, under **Yours this
week**; then **Decided for you**, one line for each call the senior agent took its own
recommendation on that week. Which tickets, in what order and how many is code (`monday_decisions` in
`scripts/lead_pick.py`): what blocks the current launch milestone, then what blocks a
ticket in Todo, then the oldest. The lead agent writes the sentences and answers nothing.

**Every run, the waiting decisions that are no longer his go to the senior agent**
(HIR-315). `to_decide` in the same script names them: each waiting recommendation to
approve that does not need his yes, and each question to think about that was put to him
24 or more hours ago (HIR-826; it was seven days). The lead agent hands each to the senior agent, posts
its reply on the ticket headed **Decided for you**, and treats the ticket as answered.
It never decides one itself. The first run after this rule merged did that for every
ticket then waiting.

**His answer is a comment on the ticket, and the next run applies it.** Agents write
under his Linear login, so the author of a comment proves nothing. A comment counts as
his answer only on a ticket where an agent asked him a question, only when it is newer
than that question and is not an agent's own comment (`answer_candidates` in the same
script rules those out by how they start), and only when it picks an option or leaves
the agent nothing to choose. The lead agent then marks the ticket with a comment headed
**Answered**, so it is never asked again, and removes `attended` when the work left can
run alone; a worker writes the answer into the decisions log in a normal pull request. This
moves a ticket into the ordinary path and nothing more: review, the big side of his
list and the rules gate apply to what follows, and each applied answer is shown to him
the next Monday under **Applied from your answers**. An `attended` ticket nobody asked
him about keeps its label whatever is written on it.

**The ticket labels (HIR-1309).** Linear state is the factory gate: `Backlog` waits for
discussion; `Todo` (and standing `In Progress` tickets like `HIR-328`) runs hands-off by
default with **no workflow label required**. `manual` is the single optional opt-out label
for human-only tasks in `In Progress` or human-only operational alerts — no agent picks,
repairs, or auto-merges a `manual` ticket. `approved` (+ `## Authorized`) remains the sole
Linear authorization label for intake-gated risky scopes (`deploy/*`, deleting stored
jobs, eval/scoring). Legacy labels `autopilot`, `attended`, `hands-on`, and `parked` are
retired.

**Launch blockers** (HIR-921, Chandler 16 Dec: "launch when that list is empty"). Every
agent that files a bug adds the label `launch-blocker` when the bug is in one of three
groups: **(1)** it shows visitors wrong job data; **(2)** it leaks private data or is a
security hole; **(3)** it stops the collection of jobs or breaks a main page. That
includes the nightly second look, the data-quality audit and the error-alert task, which
label as they file. The label goes with `Bug`, never instead of it. The lead agent starts
a launch blocker before every other ticket, whatever its milestone or priority (the usual
order holds among launch blockers); one in `Backlog` or labelled `manual` is still
Chandler's and is only counted. Every lead-agent log carries "Launch blockers: N open (N
in progress, N waiting for you)" near its top, and the Monday summary opens with the same
count and the titles. The site launches when the count is 0.

**Backlog vs. Todo (HIR-1309).** Unsettled ideas and decisions still being discussed with
Chandler stay in **`Backlog`** (agents never start them). Once decided — or for routine
bugs and crash tickets — move the ticket to **`Todo`** (with priority Urgent when urgent);
no workflow label is needed. The automated report tickets (the data-quality audit, the
caretaker's fix list, the missed jobs, the city check) are acted on and closed the day
they arrive; only the newest of each kind stays open.

**The off switch.** Opening an `AGENTS PAUSED` issue stops every unattended agent
(HIR-608). Leaving a ticket in `Backlog`, or adding the `manual` label to an `In Progress`
ticket, takes that one ticket away from agents.

**Fixes-only mode: while it is on, agents repair and ship nothing new**
(HIR-341, Chandler 2026-11-17; `decisions/2026-11-20-hir-341-fixes-only-over-the-christmas-break.md`).
**It is off:** Chandler switched it off on 15 Dec, before its planned start on 16 Dec
(HIR-824), and the line today is `"fixes_only": null`. One line in
`config/lead_agent.json` (on, it reads `"fixes_only": {"from": "YYYY-MM-DD", "until": null}`),
read by everything through `app/fixes_only.py`. While it is on: `scripts/lead_pick.py` picks only a
ticket labelled `Bug` or the repair for a red check; the reviewer leaves a passed pull
request open, with no label and the reply `HELD`, unless its ticket is labelled `Bug`,
and labels that one `fix`; `scripts/merge_reviewed.py` merges nothing without the `fix`
label; the Monday summary, Monday's pace and each run's log open with the sentence saying
so. The caretaker, the robot visitor and the rollback run as always. Only the reviewer
adds `fix`, and only from the ticket's `Bug` label. **Only Chandler turns the mode off**
(the line becomes `"fixes_only": null`, README "Fixes-only mode"):
no agent changes that line unless he asks in that session, and he merges the change.

**It is the one exception to "every merge follows a review from the run that opened the
PR"** (above): when that run died, the lead agent starts a fresh worker on a sent-back
pull request or a fresh reviewer on an unreviewed or unmerged one, including one whose
reviewers could not open the ticket (above, HIR-306) and one whose author changed or
repaired it after it was sent back (HIR-358). The reviewer still does the merging.
It also starts the repair of a pull request that collides with main ("Who merges", above,
HIR-305), whether or not the run that opened it is still alive.

`/work-issue-orchestrator HIR-a HIR-b …` runs a batch: pick, one worker per issue in
parallel worktrees, reviewer merges the autopilot PRs or sends them back to their worker, `attended` ones pause for
Chandler's go and wait for his merge, one report. More than one orchestrator may be
running, each blind to the other's workers: the shared state is the Linear issue status
(the claim) and the open PRs (what files are taken), never a session's own table.

### Skills

`.claude/skills/` holds the repeatable procedures. `/work-issue HIR-n` takes a Linear
issue to a PR; `/work-issue-orchestrator` runs a batch of issues through work, review and
merge; `/lead-agent` is the scheduled run that picks the batch ("The lead agent", above); `/check-url` audits feed coverage for careers-page URLs; `/mutation-test` checks
whether tests catch deliberate breaks (on demand, ~25 min, never per PR). `.claude/agents/` holds
the `decider` (answers questions from the rules), the `senior` agent (answers hard technical
questions, Opus) and the `reviewer` (merges autopilot PRs, or
sends them back to their author). When a procedure
has been typed into a session twice, it belongs here; when one fails, fix the skill, not
the conversation.

<!-- END PROJECT -->
