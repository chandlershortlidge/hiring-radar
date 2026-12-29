# Hiring Radar

**What skills do AI and data jobs actually ask for, and how does that differ by city?**

Hiring Radar collects job postings from company job boards and job feeds every day. A
language model reads each posting and lists the skills it asks for, from a fixed list of
skills, with the sentence each one came from. The dashboard then shows what share of open
jobs in a city ask for each skill. One posting that says "Python" five times counts once.

It is for people looking for AI and data roles who want to know what to learn next, and
which cities want what they already know.

Every choice behind it, and what was rejected, is written down in
[DECISIONS.md](DECISIONS.md) (choices up to 16 Nov 2026) and [decisions/](decisions/) (one
file per choice after that).

**Status, as of 29 Dec 2026:**

- **Live and open to anyone (no password):** the read-only dashboard at
  [hiringradar.app](https://hiringradar.app) (open since 30 Nov 2026), the MCP server at
  `https://hiringradar.app/mcp` ([below](#connect-your-ai-assistant-mcp)), optional visitor
  account routes (`/api/auth/*`, `/api/me*`), and the `/impressum`, `/datenschutz` and
  `/about-the-data` pages ([`deploy/Caddyfile`](deploy/Caddyfile)). Collection, extraction
  and evaluation run every day; the extractor runs on Claude Haiku 5.5 (`x2-029b652215`).
- **Behind Basic Auth:** `/admin` and write routes.

**Snapshot, as of 29 Dec 2026:**

| | |
|---|---|
| Markets | 15: 14 cities in 4 countries (Germany, United States, United Kingdom, Netherlands), plus remote jobs open across the EU |
| Feeds polled | 228 enabled (246 configured) |
| Jobs | 3,360 open (4,895 stored total, as of the 24 Dec 2026 DB snapshot) |
| Extractor | Claude Haiku 5.5 (`claude-haiku-5-5`, `x2-029b652215`), taxonomy v24 (331 skills) |
| Labelled postings | 165: 105 for tuning (`dev`), 60 held out |
| Latest tuning (`dev`) F1 | 0.936 (precision 0.929, recall 0.943) on the 78-posting committed baseline (`evals/results/20261229T091823Z_dev_x2-029b652215`, 3 repeats); 0.934 (P 0.939, R 0.928) across the expanded 105-posting benchmark including 20 Data Engineer keys (`evals/experiments/20261229T105226Z_dev_x2-029b652215`, 3 repeats) |
| Held-out F1 | 0.916 (precision 0.922, recall 0.911) on the v24 release check (`evals/experiments/20261229T105227Z_heldout_x2-029b652215`, 60 postings, 3 repeats). By city (keys): Berlin 0.918 (21), Munich 0.933 (15), Hamburg 0.882 (14), San Francisco 0.877 (5), Remote (EU) 0.971 (1), not recorded 0.932 (4). *(The historical 20 Nov run that selected Haiku 5.5 over Sonnet 5.5 scored 0.945 vs 0.922.)* |

What that looks like: Python is required by 70% of open AI and data jobs in Berlin, 56% in
San Francisco and 65% in London. RAG (building answers from retrieved documents) is
required by 24% in Berlin but 7% in San Francisco.

![The dashboard for AI Engineer jobs in Berlin: the skill chart beside the open jobs](docs/screens/02-dashboard.jpg)

You pick a job family and a city, and get that market's chart and its open jobs. Every
market has its own address (`/berlin/ai-engineer`), so a link to one opens the same view
for anyone. With a profile, the page opens filtered to your levels and languages; you can
loosen that for one visit. The Compare cities tab puts two or three cities side by side.
More screens are in
[docs/screens/](docs/screens/).

Each job also gets its seniority (including `intern`), whether it requires German, what degree it asks for,
and whether it asks for production experience. Jobs are sorted into seven live families by
title: AI Engineer, ML Engineer, Data Scientist, ML Platform, Research, Forward Deployed
Engineer, and Data Engineer (with Software Engineer incubating in the background).

You can describe yourself once (role, seniority, German, degree, the skills you have).
The dashboard then shows how much of each job's ask you cover and which in-demand skills
you are missing. By default your profile stays in your browser with no account required;
if you choose to sign in (Google, GitHub, or email link), your profile and saved jobs sync
across devices. Your CV is still read only in the browser and never reaches the server.

**What it is not:** it does not rewrite your CV, read your email, count applicants or use
LinkedIn. The predecessor did some of that, and it was cut on purpose (DECISIONS.md,
2026-10-16).

---

## Why trust the numbers

A chart built by a language model is only as good as the reading behind it. So the
reading is measured, not assumed.

**A labelled set.** 131 real postings have an answer key: the skills each one asks for,
whether each is required or nice-to-have, and the exact words that say so. Models draft
the answer keys and a person settles them. Two models from two companies (Claude Opus 5.5
and GPT-6.1) label each posting without seeing each other's answer; 107 of the 131 keys
record that pair (the first 24 predate this process and do not record who drafted them).
Where the two agree, the label stands. Where they disagree, a third model (Gemini 4)
judges the item, and I settle what is still split by hand: 453 labels across 101 of the
131 postings, 228 on the tuning set and 225 on the held-out set. A person also reviewed
seniority on 69 postings and the other job attributes (German, degree, production
experience) on 89. I also ran a blind spot-check of 30 labels the models agreed on, drawn
at random from the sealed held-out set and shown without the models' answers: 0 errors
(95% interval 0–11%, so it bounds the error rate rather than proving it zero). The
labelling rules and the spot-check protocol are in [evals/LABELING.md](evals/LABELING.md).

**Where both models were wrong together.** Two models agreeing is not proof when both
lean the same way, so the review looked for that. The biggest case: both read "experience
with one of X, Y or Z" as all three being required, which inflated the count of required
skills. A person caught it, not the models. The labelling guide got an "any one of" rule on
11 Nov, the extractor learned the same rule, and the 30 answer keys with that wording
were re-checked (19 tuning, 11 held-out). Smaller cases: both made Python required in
"Python experience is useful" (caught because a model flagged the label as uncertain, which
is why every uncertain label goes to review even when both models agree); the degree rule
changed to the lowest level a posting names (story 1 below); and "these are meant to be
indicative, not hard requirements" above a list was checked by hand and kept as is: it does
not on its own make the list nice-to-have.

**A held-out split.** The labelled set now has 165 postings: 105 for tuning (`dev`) and
60 sealed (`heldout`) that nobody tunes against and that are read only at release points.
A score on postings you tuned on can turn into a score of how well you memorised them;
the sealed set checks for that. The historical 20 Nov run that switched the live model to
Claude Haiku 5.5 scored **F1 0.945** (precision 0.974, recall 0.917) against Sonnet's 0.922
(story 2 below). The latest release check on taxonomy v24 (331 skills + `intern`,
29 Dec 2026, `evals/experiments/20261229T105227Z_heldout_x2-029b652215`) scored
**F1 0.916** (precision 0.922, recall 0.911), and Haiku 5.5 also beat Sonnet 5.5 on the
expanded 105-posting `dev` benchmark (0.934 vs 0.925 F1, 0.902 vs 0.679 `group_f1`, at
9.25× lower cost: `$0.0020` vs `$0.0183`/reading).

The latest sealed v24 score, city by city, so a city the model reads worse cannot hide
inside the pooled number:

| City | Sealed postings | Precision | Recall | F1 |
|---|---|---|---|---|
| Berlin | 21 | 0.915 | 0.921 | 0.918 |
| Munich | 15 | 0.930 | 0.936 | 0.933 |
| Hamburg | 14 | 0.917 | 0.849 | 0.882 |
| San Francisco | 5 | 0.910 | 0.846 | 0.877 |
| Remote (EU) | 1 | 1.000 | 0.944 | 0.971 |
| City not recorded (older labels) | 4 | 0.902 | 0.965 | 0.932 |
| All | 60 | 0.922 | 0.911 | 0.916 |

Five San Francisco postings give an indication, not a score: the lower recall there is a
reason to look, not a measured gap.

**A regression gate.** Any change to the extractor's instructions or to the skill list
must run the evaluation on the tuning set before it can merge. The result is committed
with the change, and the next change is measured against it. A CI check stops a pull
request that skips this.

What it caught: the degree problem in [story 1 below](#1-a-degree-filter-that-hid-jobs-from-bachelors-holders).

The gate has also paused three changes because one score fell past its stop line. Each
time a person looked, and the drop was within that score's normal swing between runs, so
the change merged and the paused run became the new baseline.

**A quote behind every skill.** Each extracted skill stores the sentence it came from.
Open a job on the dashboard and click a skill to see the quote, so any number on the
chart can be traced back to the posting's own words.

![One job opened: required and nice-to-have skills, and the quote behind one of them](docs/screens/05-job-quotes.jpg)

**A review queue for unknown skills.** The skill list is a versioned file
([taxonomy/skills.json](taxonomy/skills.json), 331 skills), not part of the prompt. When
the model finds a skill that is not on the list, it never reaches the chart. It goes to a
review queue instead (804 waiting on 22 Nov). A skill joins the list only after review.

---

## Notable failures and fixes

Three things that went wrong, how each was found, and what changed. Each links the pull
request and the decision record.

### 1. A degree filter that hid jobs from bachelor's holders

Postings that asked for "a bachelor's or master's degree" were recorded as wanting a
master's, so anyone filtering the dashboard by a bachelor's never saw them. The turning
point was a human ruling, not a score: on 10 Nov, on one such posting, I ruled that a
bachelor's is what the job requires and a master's is only welcome. The answer keys were
written to that ruling, but the model was still told to record the highest level named.
On 17 Nov an evaluation run showed six degree misses of exactly that shape. The labelling
guide made the ruling its rule on 19 Nov, and the model's instructions now carry that rule
in the same words, so the model and the answer keys are judged by one standard. Degree
accuracy on the tuning set went from 0.887 to 0.972: 7 postings went from wrong to right,
none from right to wrong.
([PR #224](https://github.com/chandlershortlidge/hiring-radar/pull/224),
[the labelling rule](decisions/2026-11-19-hir-245-degree-lowest-level.md),
[the model's rule](decisions/2026-11-19-hir-335-extractor-degree-lowest-level.md))

### 2. A cheaper model that could have looked better than it is

Claude Haiku 5.5 costs about an eighth as much per posting as Claude Sonnet 5.5 ($0.0021
against $0.0167 on the sealed set), and after three rounds of instruction changes it beat
Sonnet on the tuning set. The flaw was in the method: all three rounds were measured on
the same 71 postings, so some of that lead could have been fitted to them. The deciding
test was therefore one run on the 60 sealed postings, with nothing changed afterwards.
Haiku kept its lead there: F1 0.945 against 0.922. I decided to switch on 21 Nov and to
ship it on 25 Nov; it has been the live model since. Its weaknesses are recorded and left
alone, because fixing them from the sealed postings would stop the sealed set being an
honest test: it missed the broad skill "cloud" in 10 of 180 readings against Sonnet's 2,
and gets seniority wrong on about one more posting in 60.
([PR #247](https://github.com/chandlershortlidge/hiring-radar/pull/247),
[PR #287](https://github.com/chandlershortlidge/hiring-radar/pull/287),
[the sealed check](decisions/2026-11-20-hir-383-sealed-check-for-cheaper-model.md),
[the switch](decisions/2026-11-25-hir-409-haiku-is-the-live-reader.md))

**Why the cheaper model scored higher.** Tight instructions, a fixed skill list and a
fixed output format make this a narrow task, with little room for a larger model's extra
judgment to pay off. Part of the gap was also a failure on Sonnet's side: on one sealed
posting its answer was cut off at its output limit and returned nothing. Set that posting
aside and Sonnet scores 0.936, so the like-for-like lead is about 0.009. Haiku still loses
where the call is broader and more open to reading: "cloud", seniority, and production
experience marked as nice-to-have.

### 3. A rollback that could not log in

Every deploy is checked by a robot visitor that walks the live site, and a failed check
rolls the site back. On Sunday 15 Nov the robot failed a deploy, the rollback started, and
the server refused its login. The site stayed on the failing version, and agents started
no other work for a day. The ticket it filed made it worse: it said the site had been
rolled back and was still broken, when nothing had been rolled back. The job log showed
the login refused ten seconds after the job created a fresh login key, while the deploy
four minutes earlier had got in with the same steps. The likely cause, not proven, is that
the new key had not yet reached the server. Now a refused login is tried again, up to three
times, 15 seconds apart. Only a refused login is retried: a deploy that started and failed
is never run again. A rollback that never ran files a ticket that says exactly that.
Because this changed the deploy workflows, the repo's rules held it until I approved it
in writing; it merged on 16 Nov.
([PR #192](https://github.com/chandlershortlidge/hiring-radar/pull/192), the
16 Nov entry in [DECISIONS.md](DECISIONS.md))

The same caution shaped the caretaker, the program that checks every job source each
morning. It is plain code, not an AI agent, so each thing it must never do is a test
rather than an instruction a model might skip. It only reported for its first week. When
it started fixing things, it got no credential to change the code: it files a ticket, and
the fix goes through the same pull request, review and revert as any other change.
([PR #280](https://github.com/chandlershortlidge/hiring-radar/pull/280),
[the decision](decisions/2026-11-19-hir-261-caretaker-acts-through-a-ticket-no-server-credential.md))

---

## How it's built and run

```
company job boards, job feeds, a pasted link, pasted text or a screenshot
        │
        ├─ screenshot only → a vision model transcribes it word for word   (app/transcribe.py)
        ▼
  ingest: is this posting new, still listed, a duplicate, or a repost?     (app/ingest.py)
        │   kept only if the title is an AI/data role and the city is one we cover;
        │   recruiting agencies are screened out
        ▼
  extract: one model call per posting → skills from the list, each         (app/extract.py)
        │   required or nice-to-have, each with its quote; plus seniority,
        │   German, degree and production experience, each with a quote
        │   a skill not on the list → the review queue, never the chart
        ▼
  aggregate: share of open jobs per skill, per city and job family         (app/queries.py)
        │
        ├─ dashboard (React)                                               (web/)
        └─ MCP server: the same queries as tools for anyone's Claude       (app/mcp_server.py)
```

A posting under 400 characters is a fragment and stays out of the chart.

**Stack.** Python 3.13 with `uv` and FastAPI. The Anthropic SDK is called in-process.
SQLite, one file, with numbered migrations. React 18 and Vite for the dashboard, with no
chart library (the bars are CSS), served by the same process.

**Deployment.** One small Google Cloud VM (`e2-small`) in Frankfurt runs the app behind
Caddy (HTTPS) and Cloudflare's proxy (`hiringradar.app`), with cookieless Cloudflare Web
Analytics enabled ([`decisions/2026-12-29-hir-82-cloudflare-web-analytics.md`](decisions/2026-12-29-hir-82-cloudflare-web-analytics.md),
[`decisions/2026-12-29-hir-803-launch-on-e2-small.md`](decisions/2026-12-29-hir-803-launch-on-e2-small.md)).
The launch visitor number is read from **Cloudflare Account → Observability → Web Analytics**
— not the domain-level `hiringradar.app → Analytics` edge traffic view, which includes
uptime checks, CI proxies and crawlers ([`decisions/2026-12-29-hir-1347-launch-visitor-number.md`](decisions/2026-12-29-hir-1347-launch-visitor-number.md)).
On it:

- **Two collections a day**: Europe at 07:00 Berlin time, the US at 07:00 New York time.
- **A nightly backup** of the database to a storage bucket, kept 30 days.
- **A caretaker** runs every morning at 10:00. It checks each job source: a board that is
  gone, has posted nothing for days, or changed shape is paused or moved to its new
  address. A city whose open jobs fell sharply overnight raises an alert. It calls no
  model and never deletes jobs.

From GitHub Actions:

- **CI on every pull request**: Python and web tests, a frontend build, the test bench
  (known jobs end to end), the robot visitor, the eval gate, and the rules gate (below).
- **Deploy on merge**: every merge to `main` is deployed to the VM.
- **A robot visitor after each deploy**: a headless browser walks the live site's main
  paths. If it fails, the site is rolled back to the last version that passed, and a
  ticket is filed. It also runs every morning after the collection.
- **Uptime & error alerts**: Google Cloud Monitoring checks `/api/stats` every 5 minutes
  from outside the VM; high-priority server errors in Sentry file a Linear ticket and
  dispatch the Gemini emergency workflow (`agent-factory.yml`) via `/hooks/sentry`.

How to operate, rebuild and restore it: [deploy/README.md](deploy/README.md).

**How the code gets written.** Most changes are made by AI coding agents, under rules
written down in the repo:

1. Work starts as a ticket in Linear, with what "done" means and what is out of scope.
2. A lead agent works round after round while any ticket can start. It picks the tickets that can run without a
   person, in the agreed order, and starts one coding agent per ticket, each on its own
   branch.
3. Each pull request goes to a separate reviewer agent that did not write it. It checks
   the change against the ticket and the repo's rules, then merges it or sends it back
   with the exact fixes.
4. A rules gate in CI stops any pull request that changes the agents' own rules, or
   deletes or skips a test, until Chandler has approved it in writing. The reviewer
   cannot switch this off, because the check runs from `main`, not from the pull request.

The rules are in [AGENTS.md](AGENTS.md).

---

## Connect your AI assistant (MCP)

Hiring Radar has an MCP server: a way for an AI assistant (Claude, ChatGPT, Gemini, Grok
or any other MCP client) to call it as a set of tools. The tools read the same queries as the dashboard, so
the two cannot disagree. They only read: no tool writes or calls a model. There is no
sign-in, and each connection is rate limited (about 60 requests a minute; an address that
many connections share, such as an assistant's own servers, about 300).

The tools today:

| tool | what it answers |
|---|---|
| `search_jobs` | open jobs, with every dashboard filter (skills, city, seniority, German, degree, production experience, job family, time window), up to 50 per call |
| `search_postings` | how many jobs mention some words in their posting text ("Claude", "visa sponsorship"), split by city and job family, with the matching jobs |
| `get_job` | one job in full: its text, required and nice-to-have skills, and attributes |
| `skill_demand` | the chart: share of open jobs asking for each skill |
| `related_skills` | the related-skills panel: what else the jobs asking for given skills ask for, with how much more common each is there than overall |
| `rising_skills` | which skills a larger or smaller share of open jobs asks for: the last 28 days against the 28 before |
| `match_profile` | every open job ranked by how much of its ask a given profile covers, as the dashboard's "Best match" sort |

It also offers the skill list itself, so a client can map its own words to skill names.

To connect:

```bash
claude mcp add --transport http hiring-radar https://hiringradar.app/mcp
```

or in claude.ai: Settings → Connectors → Add custom connector, with the same URL.

It is open without sign-in; the web server's setup for it is in
[deploy/Caddyfile](deploy/Caddyfile).

---

## Status and roadmap

**Now (as of 29 Dec 2026):** collection, extraction, evaluation and the dashboard run
every day on the `e2-small` VM in Frankfurt, at [hiringradar.app](https://hiringradar.app),
behind Cloudflare's proxy with cookieless Cloudflare Web Analytics enabled. The read-only
dashboard (open since 30 Nov 2026), the MCP server, optional visitor account routes
(`/api/auth/*`, `/api/me*`), and the `/impressum`, `/datenschutz` and `/about-the-data`
pages are open without a password; `/admin` and write routes stay behind Basic Auth
([`deploy/Caddyfile`](deploy/Caddyfile)). Public `/api/*` reads are rate-limited per IP
([`app/rate_limit.py`](app/rate_limit.py)), and the web API adds no job and calls no
model. Seven career tracks are live (AI Engineer, ML Engineer, Data Scientist, ML Platform,
Research, Forward Deployed Engineer, and Data Engineer) across 15 markets, including `intern`
seniority. The extractor runs on Claude Haiku 5.5 (`x2-029b652215`, taxonomy v24, 331 skills),
and high-priority server errors in Sentry auto-file Linear tickets and dispatch the Gemini
emergency workflow (`HIR-1346`).

**Fixes-only mode is off.** It was planned for the break from 16 December, with agents
fixing only what breaks
([decisions/2026-11-20-hir-341-fixes-only-over-the-christmas-break.md](decisions/2026-11-20-hir-341-fixes-only-over-the-christmas-break.md)),
and was switched off on 15 December before it began (HIR-824): feature work goes on as
usual.

**New year:** the public push, starting with the Berlin tech community.

This is a rebuild of
[job-skills-dashboard](https://github.com/chandlershortlidge/job-skills-dashboard), a
one-day hackathon project whose extraction stopped improving for structural reasons.
DECISIONS.md records what went wrong.

---

# Technical details

## Quick start

```bash
uv sync
uv run pytest                 # model calls are always mocked

git config core.hooksPath .githooks   # once per clone: the branch guard below

cp .env.example .env          # add your Anthropic API key (gitignored)

uv run python -m app poll     # fetch feeds → ingest → extract
uv run python -m app serve    # dashboard at http://127.0.0.1:8000
```

The dashboard needs a frontend build first (`cd web && npm install && npm run build`).
To see the UI without any model calls:

```bash
HIRING_RADAR_DB=/tmp/demo.db uv run python scripts/seed_demo.py
```

### The branch guard

`git config core.hooksPath .githooks` points git at `.githooks/pre-commit`, which refuses
a commit on `main`/`master`, and on any branch whose name does not contain the ticket id
in a `TICKET` file at the repo root. `TICKET` is one line, gitignored, and written once
per branch:

```bash
git switch -c you/hir-NN-short-description
echo HIR-NN > TICKET
```

The config is per clone: git will not run a hook a repository hands it by default, so a
fresh clone has no guard until you set it.

## Commands

```bash
uv run python -m app poll --no-extract          # fetch + ingest only, no model calls
uv run python -m app poll --region europe       # one region's feeds (europe or us)
uv run python -m app poll --only ashby:jupus    # one named feed
uv run python -m app extract                    # extract anything still pending
uv run python -m app check <url>                # in the DB? if not, why no feed had it
uv run python -m app discover-boards            # find boards we don't poll yet
uv run python -m app stats                      # jobs by city and source, feed coverage
uv run python -m app reread-cost                # what re-reading every job would cost
uv run python -m app flags                      # why each job flagged "doesn't belong here" showed
uv run python -m app flags --fixed 3 7          # close flags whose cause is fixed

pbpaste | uv run python -m app add-text --company "Acme" --title "AI Engineer" \
  --location Berlin --found-via linkedin
uv run python -m app add-screenshot shot.png --company "Acme" --title "AI Engineer" \
  --location Berlin
```

## Evaluation

```bash
uv run python scripts/run_eval.py --repeats 1   # quick look on the tuning set
uv run python scripts/run_eval.py               # tuning set, 3 repeats
uv run python scripts/eval_table.py <run_id>    # compare a run with the last committed one
uv run python scripts/eval_by_city.py <run_id>  # the same run split by city (or --by language)
```

Results land in `evals/results/<run_id>/` with a `summary.md`. Metrics are
micro-averaged precision, recall and F1 over skills, plus required-vs-nice-to-have
accuracy, accuracy on each job attribute, rank correlation of skill frequencies and
top-ten overlap. Every `summary.md` ends with the same scores split by city, with the
number of labelled postings behind each. The held-out postings are read only at release points. Runs of a model or
prompt the live system does not use go in `evals/experiments/`, so they never become the
gate's baseline.

## Fixes-only mode

**The mode is off** (switched off on 15 December, before its planned start on
16 December; HIR-824). The switch is one line in `config/lead_agent.json`, and today it
reads:

```json
"fixes_only": null
```

While the mode is on, the lead agent only works on repairs (tickets labelled `Bug`, and
fixes for a failing check) and feature tickets wait. To turn it on, set the line to
`"fixes_only": {"from": "YYYY-MM-DD", "until": null}`; `until: null` keeps it on until it
is turned off, and a day in `until` is the last day in the mode. To turn it off, set the
line back to `"fixes_only": null` and merge the change yourself; agents will not merge it
while the mode is on.
`uv run python -m app.fixes_only` says whether it is on today.

## Layout

| path | what lives there |
|---|---|
| `app/sources/` | one adapter per feed type (Greenhouse, Lever, Ashby, JOIN, Arbeitnow, Bundesagentur, JSearch, …) |
| `app/ingest.py` | new / still listed / duplicate / repost, plus the title and city filters |
| `app/extract.py` | posting text → skills with quotes, and the job attributes |
| `app/scope.py` | which cities and job families are collected, and which are shown |
| `app/evaluation.py` | scoring and the evaluation runner |
| `app/queries.py` | the read queries behind the dashboard and the MCP tools |
| `app/api.py` | FastAPI routes: the reads and the job flag |
| `app/mcp_server.py` | the MCP server and its rate limit |
| `app/caretaker.py` | the daily job-source check |
| `taxonomy/skills.json` | the skill list, source of truth (v24, 331 skills) |
| `evals/goldens/` | the labelled postings, split into tuning (`dev`) and held-out |
| `config/feeds.json` | which boards and feeds get polled |
| `config/lead_agent.json` | the lead agent's limits, and fixes-only mode |
| `deploy/` | the VM's service and timer files, Caddy config, runbook |
| `web/src/` | the dashboard; `profile.js` holds the local profile (never sent to the server) |

Three layout rules: imports flow one direction, I/O is kept apart from pure logic so the
logic can be tested, and every module opens with a docstring saying what it does *not*
do.

Working in this repo (person or agent)? Read [AGENTS.md](AGENTS.md) first.

MIT licensed.
