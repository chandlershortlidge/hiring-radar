# The end-to-end test bench

The robot visitor (`web/e2e/site-watch.spec.js`) checks that the live site's pages load and
have data. It cannot check that the data is right, and it cannot sign in or save anything,
because it must not change the live site. The bench is the other half (HIR-1007): a private
copy of the site, on this machine, filled with postings whose right answers are written
down. A browser opens each job and fails when the page shows anything else.

```bash
cd web && npm run bench          # build the site, start the bench, run every check, stop
cd web && npm run bench:serve    # only start it, to look around: http://127.0.0.1:8010
```

Needs `uv`, Node, a browser for Playwright (`npx playwright install chromium`, or
`BENCH_CHROME=/path/to/chrome`) and `caddy` (`brew install caddy`). No key, no network.
CI runs it on every pull request as the check "Test bench (known jobs)".

## What happens

1. **The postings.** `testbench/cases/` holds one folder per posting: about 40 made-up
   postings, among them every wrong-data bug of the December sweeps, and one job that
   closes.
2. **The collection.** `testbench/build.py` runs the command the server runs every morning
   (`python -m app poll`), twice, on an empty database: the first time on a clock set three
   days back, as an earlier morning's run, the second time now. Only three things are swapped: the
   list of feeds, the boards' answers (`fake_board.py` serves the postings in Greenhouse's,
   Ashby's and Lever's own formats, so they come in through the real adapters) and the
   model (`fake_model.py` answers each posting with its recorded answer). Everything in
   between is the real code: screening, title cleaning, places, duplicates, the checks on
   the model's answer, the rule-based pay reader. A posting marked `closes` is on its board
   the first time only, so after the second run the site's own open rule counts it closed
   (a board that stops listing a job for two days closes it), as on the live site.
3. **The site.** `testbench/serve.py` starts the real app on that database, with accounts
   switched on and a fake email box, behind Caddy running the live site's own rules
   (`deploy/Caddyfile`, with only the address, the port and the password changed).
4. **The browser.** `web/e2e/bench/known-jobs.spec.js` opens every job's page and the job
   lists it belongs in and compares what a visitor reads with the written-down answer.
   `pages.spec.js` opens every other page and control (city lists, sorts, filters, the
   chart, compare mode, the job page, the admin page, errors, phone width, keyboard) and
   checks what they show against `truth.js`, which works the right answer out from the
   cases alone. `safety.spec.js` runs the safety probes. `add-skill-phone.spec.js` checks,
   in Chrome's phone mode at 320px and 390px, that the "Add skill" box stays on screen as
   skills are added (HIR-1160).
5. **The AI assistant connection.** `web/e2e/bench/assistant.spec.js` (HIR-1009) asks every
   tool of the "Connect MCP" connection about the known jobs and compares its answers with
   the written-down ones (`assistantTruth.js` works out the counts from the cases), checks
   that a handful of jobs read the same through the assistant and on their page, connects
   with the official MCP client (`testbench/assistant.py connect`), sends bad requests, runs
   the request limit past its count with one server process and with two, and checks that
   calling every tool leaves the database as it was (`testbench/assistant.py fingerprint`).
   A job whose case is marked as a known open bug is left out of the counts that bug could
   change, the same rule as for its own page.

## A case

```
testbench/cases/salary-yearly-with-monthly-team-event/
  posting.txt   the posting, as the board shows it
  case.json     where it is posted, and the right answer
  model.json    the recorded model answers for it
```

`case.json`:

- `board`, `company`, `title`, `location` (and `remote` when the board marks it remote):
  the posting as the board lists it.
- `closes`: `true` when the board stops listing the posting after the first collection, so
  the bench holds it as a closed job (`job-that-closes`, HIR-1240). It is served last, so
  adding one moves no other case's job number. A closed job stays in its city's list
  (HIR-788) and leaves the counts of open jobs (`truth.js` `openOnly`). `board` is `greenhouse:<name>`, `ashby:<name>` or
  `lever:<name>`.
- `visitor_sees`: one or two plain sentences on what a visitor should see. A failure
  prints it, followed by what the site showed instead:
  *"… Its salary is $150k–180k per year. … But the site shows a salary of $150,000–180,000
  per month; it should show a salary of $150k–180k per year."*
- `expect`: the same answer as values the browser checks. `listed` is always there (false:
  the job must not be on the site at all). The rest is checked only when given: `title`,
  `company`, `cities`, `track` (the job is in each city's list for that track), `salary`
  (the Salary box's words, or `null` for "Not specified"), `seniority`, `language`,
  `required`, `nice_to_have` (the skill chips), `same_job_as` (a copy: both postings are one
  job) and `separate_from` (a different role: two jobs).
- `bug`: the ticket whose bug this case would have caught, if any.
- `expected_to_fail` and `wrong_today`: only for a bug that is still open (below).

`model.json` holds two answers in the exact shape of the model's tool calls:
`record_skills` (skills, seniority, German, degree, production experience) and
`record_facts` (summary, duties, work mode, years, salary). They were written by hand in
that shape, not captured from a paid call, so they say what a correct reading says and no
more. Every quote in them must be in the posting, as for a live answer: the site drops a
fact whose quote it cannot find, and `tests/test_testbench.py` fails on such a recording.
A posting with no recording is an error, never a model call.

## Adding a case (every wrong-data bug gets one)

AGENTS.md, "Project rules": a wrong-data bug is fixed only when its case is on the bench.

1. Copy a folder in `testbench/cases/` under a name that says what the case is about.
2. Write the posting that shows the bug into `posting.txt` (400 characters or more; a
   shorter posting is hidden as too short). Make it up; never paste a real posting.
3. Write the right answer into `case.json`, and the answers a correct reading gives into
   `model.json`.
4. `cd web && npm run bench`. On the fixed code the case passes. To see that it would have
   caught the bug, run it once on the code from before the fix.

## A bug that is still open

Its case goes in now, marked:

```json
"expected_to_fail": "HIR-922",
"wrong_today": ["salary"]
```

`wrong_today` names the checks that bug gets wrong (the names are the keys of `expect`,
plus `read`, `copies` and `separate`). The case then passes while the site is wrong in
exactly those checks, and the run lists it as a known open bug. It fails in two situations:

- **The fix landed.** The job now shows the right answer. The failure says so and says to
  delete the two lines; the pull request that fixes the bug does that, and from then on the
  bench guards the fix.
- **Something else broke.** The job is wrong in a check the bug does not explain. A mark
  never hides a second bug.

## Adding a suite (accounts, the AI assistant connection, other pages)

Add a spec file to `web/e2e/bench/`; nothing else. `web/e2e/bench/bench.js` gives it:

- `bench`: the site's address (`bench.site`), the app's own address behind the web server
  (`bench.app`), the admin password (`bench.admin`) and the database file;
- `cases` and `jobOf(caseId)`: which stored job each known posting became;
- `mailTo(request, address)`, `linkIn(mail)`, `emptyMailbox(request)`: the fake email box.
  Sign-in by emailed link works end to end (see `safety.spec.js`); Google and GitHub
  sign-in are not set up on the bench;
- `test` with the `problems` fixture: a page error, a "couldn't load" box or a server
  error fails the test;
- `rawGet(origin, path)`: a request whose path is sent exactly as typed.
- `truth.js` (import it yourself): one entry per stored job, worked out from the cases,
  with `listOf` (which jobs a list holds, closed ones too), `openOnly` (the open jobs a
  count is of), `SORT_ORDER`, `skillCounts`, and `unsureIn` /
  `sure` to leave out the jobs a known open bug gets wrong. A page list lives in the head of
  `pages.spec.js`: a new page gets a line there and a test.

The database is built fresh for every run and thrown away, so a suite may sign in, save
and delete. Tests run one at a time, in file order, against the one database: a suite that
writes should use its own email addresses and leave the known jobs as they are.

Two limits to know: the app limits how many sign-in emails go to one email address and
to one visitor address in an hour (`app/accounts.py`), and the bench does not lift that;
and a posting that crashes the collection cannot be a case yet, because it would stop the
build for every other case.
