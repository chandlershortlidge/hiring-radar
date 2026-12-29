# Operating the VM

Where Hiring Radar runs: one GCP Compute Engine VM, project `hiring-radar-512318`, zone
`europe-west3-a`, instance `hiring-radar` (e2-micro, Debian 12, 20 GB disk). Port 22 is
reachable only from Google's IAP range, so SSH goes through IAP. The dashboard is behind
Caddy (HTTPS) at `hiringradar.app`: open for reading, with basic auth on the admin page and
on every request that writes (HIR-519). Merging to `main` deploys.

Decided in HIR-29; design in [DECISIONS.md](../DECISIONS.md) (2026-10-21), final shape of
the setup in the 2026-11-01 entry.

## What is in this folder

| File | What it is |
|---|---|
| `provision.sh` | Builds the VM's software side from nothing. Safe to re-run. |
| `hiring-radar.service` | The API process (systemd unit, copied from the VM). |
| `hiring-radar-poll.service` / `.timer` | The Europe poll, 07:00 Europe/Berlin (`poll --region europe`). |
| `hiring-radar-poll-us.service` / `.timer` | The US poll, 07:00 America/New_York (`poll --region us`, HIR-369). |
| `hiring-radar-backup.service` / `.timer` | The 03:30 Europe/Berlin backup. |
| `hiring-radar-caretaker.service` / `.timer` | The 10:00 Europe/Berlin caretaker. |
| `hiring-radar-posting-check.service` / `.timer` | 09:00 Europe/Berlin, after the poll: `python -m app posting-check` opens the posting link of every open job first seen over 7 days ago, except one a company board or complete feed listed in the last 24 hours (that listing already says it is live; HIR-843), and closes the job when the page is missing or says the posting is over (HIR-739). The journal lists what it found per job site. |
| `hiring-radar-catch-up.service` / `.timer` | Every hour at half past, unless a poll is running: `python -m app catch-up` reads any job a poll stored but did not read, and fails (reported to Sentry) if a job has been unread for over 6 hours. |
| `install-units.sh` | Makes the unit files in `/etc/systemd/system` match the ones here. Run by every deploy and by `provision.sh`. |
| `Caddyfile` | HTTPS in front of the API. Reading (any GET or HEAD) is open, and so are `/mcp`, the pages that tell an agent where it is, sign-in (`/api/auth/*`, `/api/me`, HIR-561), the job list's archived-jobs check (`POST /api/jobs/matching`, HIR-911) and the address Sentry posts error alerts to (`/hooks/sentry`, HIR-764, which acts only on a signed post); the admin page and every write (flagging, unflagging, flag notes) ask for the password (HIR-519). The bcrypt hash is a placeholder. |
| `mcp-registry/server.json` | The MCP server's entry in the public MCP Registry, published by hand ("List the MCP server in the MCP Registry", below). |
| `backup.sh` | What the backup unit runs: snapshot → integrity check → gzip → bucket. |
| `remote-deploy.sh` | What the GitHub deploy job runs on the VM. |
| `install-caddyfile.sh` | Run by every deploy: installs `Caddyfile` with the server's password hash kept, after `caddy validate`; `--restore` is the undo (HIR-473). |
| `repair-on-vm.sh` | What the repair workflow runs on the VM: backup check, trial on a copy, fresh backup, apply (HIR-574). |
| `gcs-lifecycle.json` | Bucket rule: delete backups older than 30 days. |

The unit files and the Caddyfile are verbatim copies of what is in `/etc` on the VM (the
one exception is the Caddyfile's password hash), so `diff` against `/etc` says whether the
VM has drifted from the repo.

**Every deploy applies the unit files** (HIR-310): `remote-deploy.sh` runs
`install-units.sh`, which compares each `hiring-radar*.service` and `hiring-radar*.timer`
here with the one in `/etc/systemd/system`, installs those that differ or are missing, and
prints one line per file in the deploy log (`same` or `installed`, with why). So a merged
change to a schedule, or a new timer, is live after the deploy of that commit, with nothing
to do by hand.

**Every deploy applies the Caddyfile too** (HIR-473): `remote-deploy.sh` runs
`install-caddyfile.sh`, which keeps the user name and password hash already in
`/etc/caddy/Caddyfile` (the repo only has a placeholder), puts the rest of
`deploy/Caddyfile` around them, and installs the result only if `caddy validate` accepts it.
See "Caddy: what a deploy does, and the undo", below.

## SSH in

From the Mac, with `gcloud` logged in to the project:

```
gcloud compute ssh hiring-radar --zone europe-west3-a --tunnel-through-iap
```

`--tunnel-through-iap` is required because the firewall allows 22 only from
`35.235.240.0/20` (IAP) and 80/443 from anywhere. `exit` to leave. Everything below runs
on the VM unless it says otherwise.

## Where things are on the VM

| What | Where |
|---|---|
| Code (project root) | `/opt/hiring-radar/app` — a git checkout of `main`, owned by `hiring-radar` |
| Virtualenv | `/opt/hiring-radar/app/.venv`, built by `uv sync --frozen --no-dev` |
| Database | `/var/lib/hiring-radar/hiring-radar.db` |
| Secrets (`ANTHROPIC_API_KEY`, `LANGSMITH_API_KEY`, `HIRING_RADAR_DB`, …) | `/etc/hiring-radar.env`, root-only, never in git |
| API process | `hiring-radar.service` on `127.0.0.1:8000`, Caddy in front |
| Daily polls | Europe: `hiring-radar-poll.timer` → `hiring-radar-poll.service`, 07:00 Europe/Berlin. US: `hiring-radar-poll-us.timer` → `hiring-radar-poll-us.service`, 07:00 America/New_York (13:00 Berlin). Each fetches only its region's feeds; company boards are in both (HIR-369, DECISIONS 2026-11-19) |
| Nightly backup | `hiring-radar-backup.timer` → `backup.sh`, 03:30 Europe/Berlin, to `gs://hiring-radar-512318-backups/db/` |
| Caretaker | `hiring-radar-caretaker.timer` → `python -m app caretaker`, 10:00 Europe/Berlin: checks every job source, logs to `caretaker_log`, posts the Monday summary to Linear when `LINEAR_API_KEY` is set (HIR-257). The same post starts with the week's pull requests (needs you, merged, sent back and fixed), read from GitHub's public API and the checkout's git history, with no token (HIR-264). After them, one line on how many merged changes needed a worker to ask a stronger agent, and the lead agent's week (tickets that failed twice, and its "needs you" lines no open pull request carries), read from the comments on the "Lead agent log" Linear issue with the same `LINEAR_API_KEY` (HIR-274). Then the robot visitor's week (what broke on the live site, what was rolled back, what was fixed), read from its Linear tickets with the same `LINEAR_API_KEY`, one read-only request a week; a break that came back after two fixes is listed above everything else (HIR-260). It never edits `config/feeds.json` on the server and has no GitHub credential: each morning's fixes (pause a dead board, switch a moved one, switch a recovered one back on) are filed as one Linear ticket, "Caretaker: job-source fixes for <day>", which the agents turn into a reviewed pull request with `python -m app caretaker apply-fixes`. A collection that did not run or failed everywhere is re-run once that day, by the caretaker itself, as the same user with the same command as the 07:00 poll (HIR-261) |

`systemctl list-units | grep hiring` shows the exact unit names.

**Checks run on the Mac arrive over this SSH login** (HIR-294). The caretaker's miss count
reads this database, so `python -m app check` on the Mac ends by piping its check log to
`python -m app receive-checks` here, run as `hiring-radar` (`app/send_checks.py` holds the
exact command). It stores only the checks this database does not have, so a repeat is
harmless. `HIRING_RADAR_SEND_CHECKS=0` on the Mac switches it off.

## Is it healthy?

```
curl -s localhost:8000/api/stats | grep -o '"last_updated":"[^"]*"'   # moves on every ingest
systemctl list-timers --all | grep hiring                           # LAST / NEXT for poll + backup
journalctl -u hiring-radar-poll --since today --no-pager            # today's Europe poll log
journalctl -u hiring-radar-poll-us --since today --no-pager         # today's US poll log
```

`last_updated` is `max(last_seen)` across jobs: it advances whenever the poll ingests anything,
even with no new jobs. A healthy day shows it at ~06:00Z after the Europe poll and again around
11:00–12:00Z after the US one. Each poll log starts with a `region` line naming the cities it
covers, and ends with a `TOTAL`
line and an `extracted=` line; a feed line with `FAILED` or `WARNING seen=0` needs a look
(the warning means a company board that used to return postings returned none — usually
the board changed its page format, as JOIN did in October 2026). A `grounding:` line means
the model quoted evidence that is not in the posting — see [Tracing the poll](#tracing-the-poll).

**How many visitors at once it holds** (HIR-801): from the Mac, `uv run python tools/loadtest.py out/ --steps 20,50,100` replays recorded visitor clicks against the live site and prints, per step, the slowest 5% of clicks and the error share. The API runs two processes (`--workers 2` in `hiring-radar.service`). Each keeps answers in memory up to `HIRING_RADAR_ANSWERS_MB` (default 32), and past `HIRING_RADAR_MAX_IN_FLIGHT` reads under way (default 24) it answers "busy, try again" at once; either can be set in `/etc/hiring-radar.env`.

**How long the filter-menu counts and the skill answers take, and whether they still say the same** (HIR-949, HIR-988): `uv run python tools/bench_counts.py --compare tools/bench_counts_numbers.json`, on any machine, no database needed. The skill answers are the skill chart, the related-skills panel and the profile drawer's suggested skills. It prints a time per kind of page and exits 1 naming any number that changed. Compare times only between two runs on the same machine. A ticket that means to change which jobs count saves the numbers again with `--save`.

## Error reports (Sentry)

Errors from the dashboard server and from visitors' browsers go to separate Sentry projects,
one entry per distinct bug, with no visitor details (HIR-259, HIR-941,
`decisions/2026-11-25-hir-259-errors-go-to-sentry.md`). Keeping the server on its own
private project ensures nobody holding the public browser key can fake a server error.
Each side has its own key, and each is off until its key is set:

| Side | Sentry project | Key | Where it is set |
|---|---|---|---|
| Server | `hiring-radar-server` | `SENTRY_DSN` (VM) / `SENTRY_SERVER_DSN` (GitHub) | Private key in `/etc/hiring-radar.env` (then `sudo systemctl restart hiring-radar`), and in GitHub → repository settings → Actions → **Secrets** as `SENTRY_SERVER_DSN` so a deploy onto a fresh VM writes `SENTRY_DSN` automatically when it is not yet set |
| Browser | `hiring-radar` | `VITE_SENTRY_DSN` | Public key in GitHub → repository settings → Actions → **Variables** (not secrets: the key ships in the page). Read by the deploy's frontend build, so it takes effect on the next deploy |

The dashboard server reports, and so does any `python -m app` command run on the server (a crashed poll, the hourly catch-up). A new error group
reaches Chandler as Sentry's own email alert. To switch either side off, remove its key.

### Real-time alert verdicts (HIR-764, HIR-1346)

Sentry files a Linear ticket for a high-priority error when its Linear alert rule covers the
project. Its internal integration also posts to `https://hiringradar.app/hooks/sentry`, and for
an error from the server's own Sentry project (`hiring-radar-server`, `platform: "python"`),
the server sends a GitHub `repository_dispatch` event (`sentry-alert`) to trigger the Gemini
emergency-only workflow (`.github/workflows/agent-factory.yml`, `app/sentry_hook.py`). The
retired Claude Code routine trigger (`ALERT_ROUTINE_FIRE_URL` / `ALERT_ROUTINE_TOKEN`) is no
longer used and should be removed from `/etc/hiring-radar.env`. Errors from the browser project
never start a run — even if someone uses the public browser key to fake `platform: "python"`
(HIR-848, HIR-941). One dispatch per burst, never two for one Sentry issue. Off until these
are in `/etc/hiring-radar.env` (then `sudo systemctl restart hiring-radar`):

| Key | Where it comes from |
|---|---|
| `SENTRY_HOOK_SECRET` | Sentry → Settings → Developer Settings → the internal integration → Client Secret |
| `GITHUB_DISPATCH_TOKEN` | GitHub fine-grained PAT scoped only to `chandlershortlidge/hiring-radar` with **Contents: Read and write** (required by `repository_dispatch`) |
| `GITHUB_DISPATCH_REPO` | *(optional)* target `owner/repo` for `repository_dispatch`; defaults to `chandlershortlidge/hiring-radar` |
| `SENTRY_SERVER_PROJECT` | *(optional)* Sentry project slug allowed to start an immediate run; defaults to `hiring-radar-server` |

Without `SENTRY_HOOK_SECRET` every post is refused; without `GITHUB_DISPATCH_TOKEN` posts are accepted and logged but dispatch nothing.

## Uptime monitoring (HIR-371)

Two external checks watch `https://hiringradar.app` from outside the VM
(`decisions/2026-12-24-hir-371-gcp-cloud-monitoring-uptime-check.md`):

| Check | Target | Real cadence | When it fails |
|---|---|---|---|
| **Google Cloud Monitoring** (`hiring-radar-512318`, `hiringradar.app /api/stats`) | `GET https://hiringradar.app/api/stats` (HTTPS `2xx`, 10 s timeout, no login needed since HIR-519) | **Every 5 minutes** from multiple Google probe regions | Emails Chandler after 5 minutes of failure across regions |
| **GitHub Actions** (`.github/workflows/uptime.yml`) | `GET /` and `GET /api/stats` (retried once after 60 s) | **~Every 6–8 hours** (3–4×/day; cron is `*/5 * * * *`, throttled by GitHub) | Files one autopilot Linear ticket ("the site does not answer") |

Cloud Monitoring is free within GCP's 1M executions/month tier (~50k/month at 5-minute
intervals) and introduces no third-party vendor or shared password. Inspect run history at
`https://console.cloud.google.com/monitoring/uptime?project=hiring-radar-512318`.

## Accounts (sign-in)

Signing in with Google, GitHub or an emailed link (HIR-561, HIR-657, `app/accounts.py`) is off until
`HIRING_RADAR_ACCOUNTS=on` is in `/etc/hiring-radar.env`; off, its addresses answer 404.
The keys it reads from the same file:

| Key | What for |
|---|---|
| `HIRING_RADAR_ACCOUNTS` | `on` switches sign-in on; anything else, or absent, is off |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | sign-in with Google (redirect address `https://hiringradar.app/api/auth/google/callback`) |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | sign-in with GitHub, a classic OAuth App asking only for `read:user user:email` (redirect address `https://hiringradar.app/api/auth/github/callback`); without them the GitHub button stays hidden (`/api/auth/providers` says `"github": false`) |
| `RESEND_API_KEY` | the sign-in emails, sent from `login@hiringradar.app` |
| `HIRING_RADAR_SITE` | only to test elsewhere: the site's address, default `https://hiringradar.app` |
| `HIRING_RADAR_ROBOT_SECRET` | the account robot's sign-in (HIR-565, `app/robot_sign_in.py`): at least 32 characters; the same value goes in the GitHub repository secret `ROBOT_SIGN_IN_SECRET`. It opens only the test account `robot@hiringradar.app`, never anyone else's. Without it `/api/auth/robot` answers 404 and the robot's account check is skipped |

The account robot (`web/e2e/account-watch.spec.js`) runs with the robot visitor after every
deploy and every morning: it signs in to its test account, deletes it so each run starts
clean, signs in again, saves a job, sets a role and a level in the profile, and signs out.
A failure rolls the release back like any other robot path. To switch it on, make one
secret and put it in both places:

```
python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
# server: HIRING_RADAR_ROBOT_SECRET=<it> in /etc/hiring-radar.env, then restart
# GitHub: repository settings → Secrets → Actions → ROBOT_SIGN_IN_SECRET = <it>
```

Then `sudo systemctl restart hiring-radar`. The web server must let `/api/auth/*` and
`/api/me` through without the password; every deploy applies `deploy/Caddyfile`, which
does ("Caddy: what a deploy does, and the undo", below). Check from the Mac:

```
curl -s -o /dev/null -w '%{http_code}\n' https://hiringradar.app/api/me                 # 401 when on, 404 when off
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://hiringradar.app/api/auth/logout  # 403 when on (not sent from the site), 404 when off
```

A `401` on the second line means the web server is still asking for the password: look for
the `→ web server config` lines in the last deploy's log.

## The opened job's summary and facts

After each poll reads the skills, a second, cheap reading writes each new job's summary,
duties, work mode, years, salary and degree field, shown when a job is opened (HIR-545).
To switch it off, add `HIRING_RADAR_FACTS=off` to `/etc/hiring-radar.env`; the next poll
reads nothing and the page shows "Not specified" in those boxes. To read part of the
queue by hand: `python -m app read-facts --dry-run` prints the count and cost,
`python -m app read-facts --limit 50` reads 50.

## Tracing the poll

With `LANGSMITH_API_KEY` set in `/etc/hiring-radar.env`, every extraction run that has
something to read is one trace in the LangSmith project `hiring-radar-live`, with a child
span per job (HIR-160). An hourly catch-up that finds nothing waiting sends no trace
(HIR-1112), so a quiet hour with no trace is not broken tracing:

| Level | What is on it |
|---|---|
| the run | `poll`, `re-read`, `add` or `backfill`; jobs queued, how many were first reads and how many re-reads, jobs attempted/succeeded/failed/dropped, skills found, and the run's grounding totals |
| a job | the posting that was sent, the skills found, token usage, and its grounding — how many snippets the model quoted as evidence were really in the ad |
| the model call | tokens, latency and cost, measured by LangSmith from the wrapped Anthropic client |

One trace per run, not per job, however many cities are added. The free plan's 5,000
traces a month are shared with the eval and the MCP calls (below).

Turning it off is removing the key — there is no other switch, and a LangSmith outage can
only ever print a `[langsmith] … continuing without it` line on stderr. Override the
project name with `LANGSMITH_LIVE_PROJECT` if you ever want a run kept apart.

The LangSmith SDK has its own tracing switch, `LANGSMITH_TRACING=true`, which `run()` now
turns on by itself whenever the key is set (HIR-238) — the 10 Nov VM needed both, with the
key alone silently tracing nothing. If `LANGSMITH_TRACING=true` is already in
`/etc/hiring-radar.env` from that workaround, it is harmless to leave; it just no longer
does anything.

The `langsmith` package is a project dependency, so the deploy's `uv sync --frozen
--no-dev` installs it on the VM. It was dev-only until HIR-233, and the first traced poll
died on the missing import; a failed import is now tracing off with one warning, like any
other LangSmith failure.

**MCP calls (HIR-448, HIR-724).** The free plan's 5,000 traces ran out on 9 Dec 2026, used
up by MCP calls, one trace each. Since HIR-724:

- a call from our own agents or the robot visitor is never traced. They say so with the
  header `X-Hiring-Radar-Agent: <who>`; the robot sends it, and the MCP connection our
  agents use is added with it:
  `claude mcp add --transport http hiring-radar https://hiringradar.app/mcp --header "X-Hiring-Radar-Agent: chandler-mac"`.
  Anyone can send the header: it is trusted to skip the trace and for nothing else (the
  rate limit, the usage log and the admin page treat the call like any other);
- a failed call and a rate-limit refusal are always traced (tags `error`, `rate-limited`),
  and LangSmith shows them as errors: the error's type and outcome, never its message
  (HIR-1191);
- one ordinary call in ten is traced (tag `sampled`, `sample_rate` in its metadata), so a
  count in LangSmith is a tenth of the real one; the admin page's usage table has them all;
- every trace sent from the server is counted for the calendar month (UTC) in
  `langsmith-traces.db`, beside the job database (`LANGSMITH_BUDGET_FILE` overrides it).
  Once the month's count reaches 4,000, MCP calls are not traced until the 1st; extraction
  runs are never held back by the count. Deleting the file resets the month's count.

`LANGSMITH_MCP_TRACES=off` still stops MCP traces altogether.

**Tags worth filtering on.** `grounding-failure` on a run or a job means the model offered
a quote that is not in the posting it came from — it invented its evidence. The poll log
says so too, in a `grounding:` line printed only when it happens. `extraction-failure` and
`dropped` are jobs the model could not read; `reread` is a run whose queue held jobs being
read a second time after a version bump.

**The monitoring dashboard is four clicks in the LangSmith UI**, not something this repo
can create: the LangSmith SDK (0.14) has no dashboard API, so there is nothing to script.
Once, in `hiring-radar-live` → Dashboards → New:

1. **Cost per day** — metric `Total cost`, grouped by run name, filtered to root runs only.
2. **Jobs read per day** — metric `Run count`, filtered to `name = job`-prefixed spans (or
   sum the runs' `succeeded` output).
3. **Extraction errors per day** — metric `Run count`, filtered to tag `extraction-failure`.
4. **Grounding failures per day** — metric `Run count`, filtered to tag `grounding-failure`.

## Run the poll by hand

```
cd /opt/hiring-radar/app
sudo -u hiring-radar env HIRING_RADAR_DB=/var/lib/hiring-radar/hiring-radar.db \
  uv run python -m app poll --only join:motor-ai   # one feed; drop --only for all feeds
```

`HIRING_RADAR_DB` must be set: the real path lives in `/etc/hiring-radar.env`, which systemd
loads and a shell does not. Without it the poll creates an empty `data/hiring-radar.db` next
to the code and reports `applied migrations: [1, …]` — that is the tell. Run as the app user
so the DB file keeps its owner. `--no-extract` skips the LLM step.

## Service control

```
sudo systemctl restart hiring-radar          # after a manual code change
sudo systemctl status hiring-radar-poll.timer
journalctl -u hiring-radar -n 100 --no-pager
```

## How deploys work

Merging to `main` deploys. `.github/workflows/ci.yml` runs the Python tests and the
frontend build on every push and PR; on a push to `main` that passes both, the `release`
job runs `.github/workflows/site-watch.yml`: deploy the commit (`deploy.yml`), then the
robot visitor clicks through the live site (HIR-258). If the robot fails, the site is
rolled back to the last commit it passed (the `site-good` git tag) by deploying that
commit the same way, and a Linear ticket is filed. If the rolled-back site fails too, the
robot's second report picks the ticket (HIR-359): when no path passed on it, the ticket is
"Site down and rollback failed", Urgent and assigned to Chandler; when some path passed,
the site is up and the deploy is probably not the cause, so each path that still fails
gets an ordinary autopilot ticket that says so. If the deploy itself fails (say, the new
version's server does not answer within the start check's wait), the robot does not run on
it, but the site is rolled back and the rolled-back site checked all the same, and the
ticket says the deploy failed (HIR-760): "a deploy failed and was rolled back" for an agent
when the rolled-back site passes, the same Chandler tickets as above when it does not. A
deploy the server refused the login for changed nothing, so it is only a red run. The
rollback target is read before the deploy starts. The whole release is serialized
(`concurrency: release`, no cancel-in-progress), so a second merge waits until the first
is deployed and watched.

A rollback puts the old code back but not the old database: a migration the broken
commit applied stays applied. Most migrations only add, and old code runs on the newer
schema; a migration that rebuilds, drops or renames something (007, 008, 015 and 016 did)
can leave the old code unable to read it. Then the robot fails on the rolled-back site
too; when it fails every path there, that is the "rollback failed" ticket that goes
straight to Chandler.

The deploy job (`.github/workflows/deploy.yml`):

1. Builds `web/dist` on the runner and tars it — the e2-micro cannot run a Vite build in
   969 MB of RAM.
2. Gets a GCP credential with no stored key, through **workload identity federation**:
   GitHub mints an OIDC token for the run, GCP's provider `hiring-radar-repo` in pool
   `github` accepts it only when `assertion.repository == 'chandlershortlidge/hiring-radar'`
   **and** `assertion.ref == 'refs/heads/main'`, and swaps it for a token for the
   `github-deployer` service account. A fork, a branch or a PR gets nothing. There is no
   service-account key anywhere, and no GitHub secret to rotate.
3. Opens **one** `gcloud compute ssh` connection over IAP and does everything in it: the
   tarball goes in on that connection's stdin (`cat > /tmp/web-dist.tgz`), then `main` is
   fetched (and the commit itself, when it is a rollback target or a drill commit not on
   `main`) and `git reset --hard` to it, then
   `sudo bash deploy/remote-deploy.sh /tmp/web-dist.tgz`. `remote-deploy.sh` takes a
   backup first, then `uv sync --frozen --no-dev`, unpacks the new `web/dist` next to the
   live one and swaps it in at once (`install-dist.sh`: the site never goes without its
   page files mid-deploy, HIR-758), installs any unit file
   that differs from the VM's (`install-units.sh`, below), restarts the API, and
   polls `/api/stats` for up to 240 s. If the app does not answer it exits non-zero and
   prints the last 30 journal lines, so the workflow goes red. A tarball that arrives
   truncated fails `tar -xzf` in the same script, so that is loud too, and the old build keeps serving.

   The connection is made by `deploy/vm-ssh.sh` (HIR-317), the one way a workflow logs in
   to the VM. Each job registers a new throwaway key with OS Login and connects seconds
   later, and now and then the VM refuses it ("Permission denied (publickey)"). The script
   tries a refused login again, 3 tries 15 seconds apart, and the log shows
   `server login: try N of 3`. It tries nothing else again: a deploy that started and
   failed stays failed. Three refusals exit with code 75. The job fetches the script from
   the workflow's own commit into `.deploy-tools/`, because a rollback deploys an older
   commit that may not have it.

When the robot fails after a deploy and the rollback job itself fails, the ticket is
"Deploy failed the robot visitor and the rollback did not run": the site is still on the
new version, and the ticket says whether the rollback could not log in or failed later.

`github-deployer` holds exactly three roles: `roles/compute.viewer` and
`roles/iap.tunnelResourceAccessor` on the project, and `roles/compute.osAdminLogin` on the
instance only. **OS Login** (`enable-oslogin=TRUE` on the instance) is what turns that role
into a Linux account: no SSH keys live in instance metadata, and each run gets a throwaway
key (`--ssh-key-expire-after=30m`). `osAdminLogin` rather than `osLogin` because
`remote-deploy.sh` needs `sudo`.

Most of a deploy's wall clock is the IAP/OS Login connection, which provisions a fresh
throwaway key. Until HIR-106 there were two of them (an `scp`, then the `ssh`) and a deploy
took ~5 minutes; there is now one.

Migrations need no step here: the API applies any pending migration once when it starts,
before it serves a request (`app/api.py` → `_migrate_at_start`, HIR-757), so the restart is
what migrates. Requests no longer migrate. A migration that fails stops the server from
starting, and step 3's smoke check against `/api/stats` is what catches that.

**In `/etc`, a deploy installs the unit files, the Caddyfile and the log-retention file
(`/etc/systemd/journald.conf.d/hiring-radar-retention.conf`), and never touches
`/etc/hiring-radar.env` or the database.** Just before the restart, `install-units.sh` makes the units in
`/etc/systemd/system` match the commit being deployed and logs one line per file:

```
→ systemd units
same       hiring-radar.service
installed  hiring-radar-poll.timer (differed from the server's copy)
installed  hiring-radar-caretaker.timer (was not on the server)
units: 7 compared, 2 installed
```

When something was installed it reloads systemd, enables every timer (so a new one starts
ticking) and restarts each changed timer so the new time applies at once; restarting a
timer does not run its job. It never starts a job's service, and the API's restart is the
deploy's own next step. If it fails, the deploy stops there, red, with the old API still
running. Three limits: a unit deleted from the repo is not removed from the VM
(`systemctl disable --now` it and delete the file by hand); a rollback to a commit from
before HIR-310 leaves the units as the newer commit set them; and `/etc/hiring-radar.env`
is still changed only by hand or by `provision.sh`. (The Caddyfile is applied by its own
step since HIR-473, below.)

**The VM installs wheels only — it has no compiler.** `.python-version` pins the Python
every environment uses (3.13, the same one CI runs), and `requires-python` in
`pyproject.toml` caps the range, because a package without a wheel for the running Python
is built from source and `cc` does not exist on the instance. Until HIR-235 there was no
pin, so `uv` on the VM picked the newest Python it could find — 3.15, days old — and the
first dependency without a 3.15 wheel failed the deploy after the backup and before the
restart. `tests/test_deploy_install_set.py` now reads `uv.lock` and fails if anything in
the `--no-dev` set has no wheel for the pinned Python on linux. Raising the pin means
checking that test still passes; bumping it past the cap means raising the cap too.

## Deploying by hand

If Actions is unavailable, the same three lines from the Mac:

```
cd web && npm ci && npm run build && tar -czf ../web-dist.tgz dist && cd ..
gcloud compute scp web-dist.tgz hiring-radar:/tmp/web-dist.tgz --zone europe-west3-a --tunnel-through-iap
gcloud compute ssh hiring-radar --zone europe-west3-a --tunnel-through-iap --command \
  'sudo -u hiring-radar -H git -C /opt/hiring-radar/app pull --ff-only &&
   sudo bash /opt/hiring-radar/app/deploy/remote-deploy.sh /tmp/web-dist.tgz'
```

## Caddy: what a deploy does, and the undo

Every deploy runs `install-caddyfile.sh` before it restarts the API (HIR-473). It reads the
user name and bcrypt hash from the server's `/etc/caddy/Caddyfile`, puts them in place of
`chandler REPLACE_WITH_BCRYPT_HASH` in `deploy/Caddyfile`, and prints one line in the deploy
log:

```
→ web server config
same       Caddyfile
```

or `installed  Caddyfile (differed from the server's copy)`. Before installing, `caddy
validate` must accept the file, and the server's copy is saved as
`/etc/caddy/Caddyfile.before-deploy` (one copy, overwritten by the next install). It stops
the deploy, red, with the server's config untouched, when the server has no password line
to keep, when Caddy rejects the file, or when Caddy will not reload (then the saved copy
goes back first).

After an install, once the app answers, the deploy asks Caddy itself on the VM
(`→ web server check`): `/admin` must answer 401 and `/mcp` must answer with anything but
401. If the deploy fails before that check (for example, the app does not start) or the
check fails, the saved copy goes back and the deploy is red.

Undo by hand, on the VM: `sudo bash /opt/hiring-radar/app/deploy/install-caddyfile.sh --restore`
(the same as `sudo cp /etc/caddy/Caddyfile.before-deploy /etc/caddy/Caddyfile && sudo systemctl reload caddy`).

Two limits. A rollback to a commit from before 4 Dec (`cdf4a4ac`) leaves the config as the newer commit
set it. And a change of address is two merges, not one: first add the new name next to the
old one, then, after that deploy, remove or redirect the old one, so the uptime check (which
reads one address) stays green across each.

The same check from the Mac: the admin page still asks for the password, and `/mcp` answers without it.
(Before HIR-519 the home page answered 401 too; since then it is 200.)

```
curl -s -o /dev/null -w '%{http_code}\n' https://hiringradar.app/admin     # 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://hiringradar.app/mcp \
  -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -H 'mcp-protocol-version: 2025-06-18' -d '{"jsonrpc":"2.0","id":1,"method":"ping","params":{}}'   # 200
```

Add it to Claude: `claude mcp add --transport http hiring-radar https://hiringradar.app/mcp`,
or in claude.ai, Settings → Connectors → Add custom connector, with that URL.

After HIR-480's change, the pages that tell an agent where the MCP server is answer
without the password too, and every answer carries a `Link` header pointing to them:

```
for p in /llms.txt /mcp/server-card /.well-known/ai-catalog.json /.well-known/mcp.json; do
  curl -s -o /dev/null -w "%{http_code} $p\n" https://hiringradar.app$p; done     # 200 each
curl -sI https://hiringradar.app/ | grep -i '^link:'                              # the Link header (on the 401 before HIR-519, the 200 after)
```

## Cloudflare proxy (orange cloud, HIR-471)

`hiringradar.app` is configured to sit behind Cloudflare's proxy (orange cloud) without
collapsing every visitor into one rate-limit bucket
(`decisions/2026-12-24-hir-471-cloudflare-proxy-and-trusted-client-ip.md`):

- **Caddy (`deploy/Caddyfile`, Caddy 2.6.2):** strips `CF-Connecting-IP` on any connection
  outside Cloudflare's published IPv4/IPv6 ranges (`@not_cloudflare`) and sets
  `trusted_proxies` to those same ranges on every `reverse_proxy` block. Safe to deploy
  while DNS is still grey cloud.
- **App (`app/client_ip.py`):** outermost ASGI middleware checks the same CIDR list before
  reading `CF-Connecting-IP` into `scope["client"]`, so `/api/*`, `/mcp`, and
  `/api/auth/email` rate limits count per real visitor and ignore spoofed headers.

### Turning the proxy on (in order)

1. Confirm the `HIR-471` PR is deployed and green (`Deploy and watch`).
2. In **Cloudflare → SSL/TLS → Overview**, set encryption mode to **Full (strict)** so
   Cloudflare validates Caddy's Let's Encrypt certificate end to end.
3. In **Cloudflare → DNS → Records**, switch both `@` (`A`) and `www` (`CNAME`) from
   **DNS only** (grey cloud) to **Proxied** (orange cloud).
4. Verify the live site loads over HTTPS, `/mcp` responds, and the GitHub Actions
   **Site watch** robot visitor is green.
5. Close the direct IP side door so ports 80/443 on `34.159.223.190` only accept
   Cloudflare's IPv4 ranges (run from a machine authenticated to GCP project
   `hiring-radar-512318`; SSH via IAP on port 22 and local VM checks are unaffected):

```bash
gcloud compute firewall-rules update allow-web \
  --project=hiring-radar-512318 \
  --source-ranges=173.245.48.0/20,103.21.244.0/22,103.22.200.0/22,103.31.4.0/22,141.101.64.0/18,108.162.192.0/18,190.93.240.0/20,188.114.96.0/20,197.234.240.0/22,198.41.128.0/17,162.158.0.0/15,104.16.0.0/13,104.24.0.0/14,172.64.0.0/13,131.0.72.0/22
```

Confirm direct access is refused: `curl -sI --max-time 5 http://34.159.223.190` times out,
while `curl -sI https://hiringradar.app` answers `200`.

Undo the firewall change if needed (reopen 80/443, then switch DNS back to grey cloud):

```bash
gcloud compute firewall-rules update allow-web \
  --project=hiring-radar-512318 \
  --source-ranges=0.0.0.0/0
```

## Open the dashboard for reading (HIR-519): once, after its deploy

History: this was run once, before deploys applied the Caddyfile (HIR-473). The site becomes public for reading; the admin page and flagging keep the password. The
web server's settings change, and no deploy applies them, so after the merge's "Deploy and
watch" run is green, run this **one command from the Mac**. It did the by-hand recipe of the time in one
go: refuses to run if the server's code is older than this change, backs up the current
settings to `/etc/caddy/Caddyfile.before-public`, keeps the server's password hash, checks
the new settings, installs them and reloads the web server.

```
gcloud compute ssh hiring-radar --zone europe-west3-a --tunnel-through-iap --command 'bash -s' <<'EOF'
set -euo pipefail
NEW=/opt/hiring-radar/app/deploy/Caddyfile
grep -q '@public' "$NEW" || { echo "Not applied: the server's code is older than this change. Wait for the deploy, then run this again."; exit 1; }
sudo cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-public
HASH=$(sudo awk '$1 == "chandler" {print $2}' /etc/caddy/Caddyfile)
if [ -z "$HASH" ] || [ "$(printf '%s\n' "$HASH" | wc -l)" -ne 1 ]; then echo "Not applied: could not read the password hash from the server's settings."; exit 1; fi
umask 077
sudo sed "s|REPLACE_WITH_BCRYPT_HASH|$HASH|" "$NEW" > /tmp/Caddyfile
sudo caddy validate --config /tmp/Caddyfile --adapter caddyfile
sudo install -m 644 -o root -g root /tmp/Caddyfile /etc/caddy/Caddyfile
sudo systemctl reload caddy
rm -f /tmp/Caddyfile
echo "Applied. Undo: sudo cp /etc/caddy/Caddyfile.before-public /etc/caddy/Caddyfile && sudo systemctl reload caddy"
EOF
```

It ends with `Applied.`; anything else means nothing changed. Check from the Mac:

```
curl -s -o /dev/null -w '%{http_code}\n' https://hiringradar.app/                      # 200, no password
curl -s -o /dev/null -w '%{http_code}\n' https://hiringradar.app/admin                 # 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://hiringradar.app/api/jobs/1/flag \
  -H 'content-type: application/json' -d '{"view":{}}'                               # 401
```

Then in a browser: a private window opens the site with no prompt and no flag button.
Open the admin page in your normal browser and sign in once; back on the dashboard the
flag button is there and works. In a browser where the sign-in has expired, a flag click
says "Sign in on the admin page to flag"; opening the admin page again fixes it.

The robot visitor and the uptime check still send the login (the `SITE_LOGIN` secret);
open pages ignore it, so nothing changes for them. Search engines can now index the site.

Undo, from the Mac:
`gcloud compute ssh hiring-radar --zone europe-west3-a --tunnel-through-iap --command 'sudo cp /etc/caddy/Caddyfile.before-public /etc/caddy/Caddyfile && sudo systemctl reload caddy'`

## List the MCP server in the MCP Registry (HIR-480): once, at launch

The public MCP Registry (registry.modelcontextprotocol.io) is the directory MCP clients
search. The entry is `deploy/mcp-registry/server.json`; tests/test_discovery.py keeps it
equal to what the live Server Card says. Publish it once the site is public (HIR-82): the
Registry lists only servers anyone can reach, and the listing is public at once.

The name `app.hiringradar/hiring-radar` is proved by a DNS record on hiringradar.app, so
the login needs a key pair and one TXT record at the domain's apex (in Cloudflare's DNS
panel). On a Mac, `openssl` must be OpenSSL 3 (`brew install openssl@3`, then use
`/opt/homebrew/opt/openssl@3/bin/openssl`).

```
brew install mcp-publisher
openssl genpkey -algorithm Ed25519 -out mcp-registry-key.pem       # keep it out of the repo
PUBLIC_KEY="$(openssl pkey -in mcp-registry-key.pem -pubout -outform DER | tail -c 32 | base64)"
echo "hiringradar.app. IN TXT \"v=MCPv1; k=ed25519; p=${PUBLIC_KEY}\""
# add that TXT record at hiringradar.app (apex, not a subdomain), wait for it to show:
dig +short TXT hiringradar.app
MCP_PRIVATE_KEY="$(openssl pkey -in mcp-registry-key.pem -noout -text | sed -n '/priv:/,/pub:/p' | sed '1d;$d' | tr -d ' :\n')" \
  mcp-publisher login dns --domain hiringradar.app
mcp-publisher validate deploy/mcp-registry/server.json
mcp-publisher publish deploy/mcp-registry/server.json
curl -s "https://registry.modelcontextprotocol.io/v0.1/servers?search=app.hiringradar/hiring-radar"
```

A later change to the tools raises `VERSION` in app/mcp_server.py and the `version` here
together (the test checks they match), and is published again with the last two commands;
the Registry refuses a version it already has.

## The move to hiringradar.app (HIR-458): two stages around the merge

The uptime check and the robot visitor read one address: the old one before the merge, the
new one after it. So the server answers at both names across the merge.

1. **Before the merge**, the new name is added next to the old one, nothing redirected:
   ```
   sudo cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-domain
   umask 077
   { sudo sed '1s|^34-159-223-190\.sslip\.io {|hiringradar.app, 34-159-223-190.sslip.io {|' /etc/caddy/Caddyfile
     printf '\nwww.hiringradar.app {\n\tredir https://hiringradar.app{uri} 301\n}\n'; } > /tmp/Caddyfile
   grep -q '^hiringradar.app, 34-159-223-190.sslip.io {' /tmp/Caddyfile \
     && sudo caddy validate --config /tmp/Caddyfile --adapter caddyfile \
     && sudo install -m 644 -o root -g root /tmp/Caddyfile /etc/caddy/Caddyfile \
     && sudo systemctl reload caddy
   rm /tmp/Caddyfile
   ```
2. **After the merge's "Deploy and watch" run is green**, `deploy/Caddyfile` was applied by
   hand (`<change>` = `redirect`; since HIR-473 the deploy does this itself). The old address then forwards everything to
   `https://hiringradar.app` with the path kept, except `/mcp`, which it still serves so a
   Claude connected there keeps working.

The old address stays until 31 Jan 2027 (decisions/2026-11-25-hir-458-hiringradar-app.md).

## Get the database onto the Mac

The DB never travels with a deploy and nothing syncs it back. The local dashboard shows
whatever copy is in `data/`. To refresh it (from the Mac, overwrites the local file):

```
gcloud compute scp hiring-radar:/var/lib/hiring-radar/hiring-radar.db ./data/hiring-radar.db \
  --zone europe-west3-a --tunnel-through-iap
```

Or pull last night's backup from the bucket:

```
gcloud storage ls "gs://hiring-radar-512318-backups/db/hiring-radar-$(date -u +%Y-%m-%d)*"
gcloud storage cp gs://hiring-radar-512318-backups/db/<file>.gz . && gunzip <file>.gz
```

One day at a time, not the whole `db/` prefix — see [Backups](#backups) for why the full
listing misleads.

## Backups

`backup.sh` runs nightly via `hiring-radar-backup.timer`: SQLite `.backup`, integrity check,
gzip, copy to `gs://hiring-radar-512318-backups/db/`. `gcs-lifecycle.json` deletes copies
older than 30 days. The VM writes to the bucket as its own (default Compute Engine) service
account, which has project `roles/editor` — no extra grant.
`journalctl -u hiring-radar-backup --since yesterday --no-pager` shows the last run.
`systemctl start hiring-radar-backup.service` takes one on demand (a deploy does this).
After a successful upload it writes the time to `/var/lib/hiring-radar/last-backup-ok`. The
caretaker's morning check posts "Caretaker: needs you now" to Linear when that file is
missing or over 26 hours old, so a failed backup and one that never ran both reach
Chandler the same morning (HIR-114).

**To check that a backup landed, ask for one day, not for the whole bucket:**

```
gcloud storage ls "gs://hiring-radar-512318-backups/db/hiring-radar-$(date -u +%Y-%m-%d)*"
```

A nightly plus every deploy means the bucket holds 50+ objects, and a plain
`gcloud storage ls` of `db/` returns all of them oldest-first. Any wrapper or terminal that
clips long output then leaves you reading a *prefix* of the listing whose last line looks
like the newest backup — and `| sort | tail` does not save you if the clipping happens
before the pipe. The listing above is a few lines however the bucket grows, so there is
nothing to clip. HIR-112 was a two-day backup outage reported entirely from a clipped
listing; see DECISIONS.md (2026-11-03).

## Repair stored jobs (HIR-574)

Jobs already stored are repaired by a script under `scripts/` that has a dry run and an
`--apply` switch. Nobody needs to log in to the VM for it: the **Repair stored jobs**
workflow (`.github/workflows/repair.yml`) runs it, started from the Actions tab or by an
agent:

```
gh api -X POST repos/:owner/:repo/actions/workflows/repair.yml/dispatches -f ref=main \
  -f 'inputs[script]=untag_non_eu_remote.py' -f 'inputs[ticket]=HIR-568' -f 'inputs[apply]=false'
```

What it does, in order (`deploy/repair-on-vm.sh` on the VM), stopping at the first check
that fails and posting the result and output on the ticket:

1. On the runner, `scripts/repair_guard.py` refuses anything that is not a script with a
   dry run, or whose text deletes stored jobs. Only `main` may start it.
2. On the VM: the script must be the version on main (the deploy has caught up).
3. Last night's backup: `/var/lib/hiring-radar/last-backup-ok` under 26 hours old, and a
   backup from that date in the bucket (a date-glob listing, never an unbounded one).
4. A copy of the live database gets the dry run (the list posted on the ticket) and then
   the real run; the request is refused if the copy has fewer jobs afterwards.
5. With `apply=true` only: a fresh backup (`hiring-radar-backup.service`), then the real
   run on the live database, with the job count before and after.

To undo an applied repair, follow the undo line in the script's own docstring. Restoring
the whole backup it took (below) is the last resort: it also undoes every account, profile
and saved job since (HIR-1194). For a script that folds one
job into another (HIR-899), the docstring says the same as this:

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back.

## Undo one fold from the backup

Puts one folded copy back as it was in the backup and changes nothing else (HIR-1194). The
copy gets back its links, its places and the places a repair took off it, its skill
reading, its page facts, full text, screenshot and its last link check (the check that
decides whether a dead link closes it), and its last-seen date moves forward to the later of
its own in the backup and its own links' since. The kept job loses the places and removed
places only the copy had; its page facts, full text, screenshot and last link check go back to
what the backup holds for it (none, if it had none), so a fresh reading or check of the
kept job since the backup is undone too and comes again on the next run; its first-seen
date goes back to its own, and its last-seen date to the later of its own in the backup and
its own links' since. What stays on the kept job: people's saved and archived jobs, flags,
suggested new skills, and the logs of past readings and link checks; jobs, accounts and
everything else stored since the backup are untouched. `<copy id>` is the job the script retired, `<kept id>`
the job it was folded into; both are in the script's output on the ticket.

On the VM, with the backup taken just before the fold (its time is in the workflow's comment
on the ticket), downloaded and checked by the first four commands of "Restore a backup"
below. The app can keep running: it is one transaction. It works only on a copy that was
retired, not deleted: every fold since HIR-591 retires.

Write the file `/tmp/undo-fold.sql`: these three lines with the backup's path and the two
ids filled in,

```
.parameter set :backup "'/tmp/hiring-radar-2026-11-01T023000Z.db'"
.parameter set :copy <copy id>
.parameter set :keep <kept id>
```

then the whole block below, unchanged. Make the unzipped backup readable by `hiring-radar`,
then run the block from the file, never by pasting it into an open `sqlite3` prompt: at a
prompt the tool carries on after an error, so the check below would not stop it.

```
chmod a+r "/tmp/${BK%.gz}"
sudo -u hiring-radar sqlite3 -bail /var/lib/hiring-radar/hiring-radar.db < /tmp/undo-fold.sql
```

```sql
-- undo-one-fold: start
ATTACH :backup AS bk;
BEGIN;
CREATE TEMP TABLE fold_check (folded INTEGER CHECK (folded = 1));
INSERT INTO fold_check SELECT count(*) FROM job WHERE id = :copy AND duplicate_of = :keep;
DROP TABLE fold_check;
UPDATE job SET duplicate_of = NULL WHERE id = :copy;
UPDATE job_source SET job_id = :copy
  WHERE id IN (SELECT id FROM bk.job_source WHERE job_id = :copy);
INSERT OR IGNORE INTO job_place (job_id, place)
  SELECT job_id, place FROM bk.job_place WHERE job_id = :copy;
DELETE FROM job_place WHERE job_id = :keep
  AND place IN (SELECT place FROM bk.job_place WHERE job_id = :copy)
  AND place NOT IN (SELECT place FROM bk.job_place WHERE job_id = :keep);
INSERT OR IGNORE INTO job_place_removed
  SELECT * FROM bk.job_place_removed WHERE job_id = :copy;
DELETE FROM job_place_removed WHERE job_id = :keep
  AND place IN (SELECT place FROM bk.job_place_removed WHERE job_id = :copy)
  AND place NOT IN (SELECT place FROM bk.job_place_removed WHERE job_id = :keep);
INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text, taxonomy_version,
                           extractor_version, alternative_group)
  SELECT job_id, skill_id, requirement, raw_text, taxonomy_version,
         extractor_version, alternative_group
  FROM bk.skill_mention WHERE job_id = :copy;
INSERT INTO extraction_reject (job_id, reason, skill_id, raw_text, item, extractor_version)
  SELECT job_id, reason, skill_id, raw_text, item, extractor_version
  FROM bk.extraction_reject WHERE job_id = :copy;
DELETE FROM job_facts WHERE job_id = :keep;
INSERT INTO job_facts SELECT * FROM bk.job_facts WHERE job_id IN (:copy, :keep);
DELETE FROM full_text WHERE job_id = :keep;
INSERT INTO full_text SELECT * FROM bk.full_text WHERE job_id IN (:copy, :keep);
DELETE FROM posting_check WHERE job_id = :keep;
INSERT INTO posting_check SELECT * FROM bk.posting_check WHERE job_id IN (:copy, :keep);
DELETE FROM screenshot WHERE job_id = :keep;
INSERT INTO screenshot SELECT * FROM bk.screenshot WHERE job_id IN (:copy, :keep);
UPDATE job SET first_seen = (SELECT first_seen FROM bk.job WHERE id = :keep),
  last_seen = max((SELECT last_seen FROM bk.job WHERE id = :keep),
                  coalesce((SELECT max(last_seen) FROM job_source WHERE job_id = :keep), ''))
  WHERE id = :keep AND EXISTS (SELECT 1 FROM bk.job WHERE id = :keep);
UPDATE job SET last_seen = max(last_seen,
  coalesce((SELECT max(last_seen) FROM job_source WHERE job_id = :copy), ''))
  WHERE id = :copy;
COMMIT;
DETACH bk;
-- undo-one-fold: end
```

It stops with "CHECK constraint failed: folded = 1", and changes nothing, when the two ids
are wrong or the copy was already put back. The site shows the copy again on its next page
load. `tests/test_repair.py` reads this block from this file and runs it as written, so an
edit here is tested.

## Restore a backup

On the VM. The `-wal` and `-shm` files must go: SQLite will otherwise replay the old
write-ahead log over the file you just restored and you get a mix of both databases.

```
BK=hiring-radar-2026-11-01T023000Z.db.gz          # pick one from the bucket listing
gcloud storage cp "gs://hiring-radar-512318-backups/db/$BK" /tmp/
gunzip -f "/tmp/$BK"
sqlite3 "/tmp/${BK%.gz}" 'PRAGMA integrity_check;'          # expect: ok

sudo systemctl stop hiring-radar-poll.timer hiring-radar-poll-us.timer hiring-radar
sudo mv /var/lib/hiring-radar/hiring-radar.db /var/lib/hiring-radar/hiring-radar.db.before-restore
sudo rm -f /var/lib/hiring-radar/hiring-radar.db-wal /var/lib/hiring-radar/hiring-radar.db-shm
sudo install -o hiring-radar -g hiring-radar -m 644 "/tmp/${BK%.gz}" \
  /var/lib/hiring-radar/hiring-radar.db
sudo systemctl start hiring-radar hiring-radar-poll.timer hiring-radar-poll-us.timer

curl -s localhost:8000/api/stats | head -c 200
```

`install` rather than `mv` so the owner and mode are right in one step — the app runs as
`hiring-radar` and cannot write a root-owned file. Keep `.before-restore` until the
dashboard looks right, then delete it. Anything stored since the backup was taken is
gone. For jobs that is temporary: the next poll re-ingests whatever is still listed. For
accounts it is not: the same file holds them, so every sign-up, profile, saved and archived
job and login since the backup is lost for good, and accounts deleted since come back. To
undo one fold of two jobs, use "Undo one fold from the backup" above instead (HIR-1194).

## Building the VM from nothing

`provision.sh` does steps 3–7 below — everything inside the VM. Steps 1, 2 and 8 create GCP
resources and need admin credentials, so they are run from the Mac, by hand, once.

Set these first (from the Mac):

```
PROJECT=hiring-radar-512318
ZONE=europe-west3-a
REGION=europe-west3
REPO=chandlershortlidge/hiring-radar
gcloud config set project "$PROJECT"
```

### 1. Project, APIs, static IP, firewall

```
gcloud services enable compute.googleapis.com iap.googleapis.com \
  iamcredentials.googleapis.com storage.googleapis.com

gcloud compute addresses create hiring-radar-ip --region "$REGION"
gcloud compute addresses describe hiring-radar-ip --region "$REGION" --format='value(address)'

gcloud compute firewall-rules create allow-web \
  --allow tcp:80,tcp:443 --source-ranges 0.0.0.0/0 --target-tags web
gcloud compute firewall-rules create allow-ssh-iap \
  --allow tcp:22 --source-ranges 35.235.240.0/20
```

Port 22 is open only to IAP's range; there is no `default-allow-ssh`. The site's name is
`hiringradar.app` (Cloudflare Registrar; HIR-458): an `A` record for `@` pointing at the
static IP and a `CNAME` for `www`, both **DNS only** (grey cloud) so Caddy gets its own
Let's Encrypt certificate. A new IP means changing the `A` record. Before HIR-458 the
name was the IP with dots as dashes on sslip.io, which now only forwards.

### 2. The VM

```
gcloud compute instances create hiring-radar \
  --zone "$ZONE" --machine-type e2-micro \
  --image-family debian-12 --image-project debian-cloud --boot-disk-size 20GB \
  --tags web --address hiring-radar-ip \
  --metadata enable-oslogin=TRUE \
  --scopes https://www.googleapis.com/auth/cloud-platform
```

`enable-oslogin=TRUE` is what lets IAM decide who may log in (step 8 relies on it).
Then `gcloud compute ssh hiring-radar --zone "$ZONE" --tunnel-through-iap` and either run
`provision.sh` or steps 3–7 by hand.

### 3. Packages, swap, app user, directories

```
sudo apt-get update
sudo apt-get install -y git sqlite3 caddy        # caddy 2.6.2 is in bookworm
curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin sh

sudo fallocate -l 1G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

sudo useradd --system --home /opt/hiring-radar --create-home --shell /usr/sbin/nologin hiring-radar
sudo install -d -o hiring-radar -g hiring-radar -m 750 /var/lib/hiring-radar
```

1 GB of swap: an e2-micro has 969 MB of RAM, and `uv sync` plus the running app fit only
with it. The DB directory is `750` so only the app user and root can read the database.

### 4. The code

```
sudo -u hiring-radar -H git clone https://github.com/$REPO.git /opt/hiring-radar/app
sudo -u hiring-radar -H uv --directory /opt/hiring-radar/app sync --frozen --no-dev
```

`web/dist` is **not** in git; the first deploy (or a hand-built tarball) puts it there.
Until then the API serves the JSON endpoints and returns 404 for the dashboard.

### 5. Secrets

```
sudo install -m 600 /dev/null /etc/hiring-radar.env
sudo tee /etc/hiring-radar.env >/dev/null <<'ENV'
ANTHROPIC_API_KEY=sk-ant-...
BRAVE_API_KEY=...
LANGSMITH_API_KEY=lsv2_...
HIRING_RADAR_DB=/var/lib/hiring-radar/hiring-radar.db
ENV
```

Root-only, loaded by the systemd units, never in git. `HIRING_RADAR_DB` belongs here and
not in the unit files so that a unit file can be committed as it stands.

`LANGSMITH_API_KEY` is optional and is the only switch for tracing — see
[Tracing the poll](#tracing-the-poll). Blank or absent, the poll runs exactly as it did
before HIR-160 and nothing is sent anywhere.

### 6. systemd

```
sudo bash /opt/hiring-radar/app/deploy/install-units.sh   # copies the units, enables every timer
sudo systemctl enable --now hiring-radar
curl --retry 60 --retry-delay 1 --retry-connrefused -fsS localhost:8000/api/stats >/dev/null && echo "api up"
```

Starting the service creates the database file and applies every migration (HIR-757).
A healthy server takes a few seconds before it answers, so the `curl` asks again once a
second for up to a minute. If it still fails, the reason is in
`journalctl -u hiring-radar -n 50 --no-pager` (a migration that failed is one cause).

### 7. Caddy

```
HASH=$(caddy hash-password --plaintext 'the-dashboard-password')
sudo sed "s|REPLACE_WITH_BCRYPT_HASH|$HASH|" \
  /opt/hiring-radar/app/deploy/Caddyfile > /etc/caddy/Caddyfile
sudo systemctl reload caddy
journalctl -u caddy -n 20 --no-pager        # watch the certificate get issued
```

The committed Caddyfile carries the placeholder, so this substitution is the only step that
knows the password. `basicauth` (one word) is Caddy 2.6 syntax; 2.8 and later renamed it
`basic_auth`.

### 8. Backups bucket and the CD deployer

```
gcloud storage buckets create "gs://$PROJECT-backups" --location "$REGION" \
  --uniform-bucket-level-access
gcloud storage buckets update "gs://$PROJECT-backups" \
  --lifecycle-file /opt/hiring-radar/app/deploy/gcs-lifecycle.json

gcloud iam service-accounts create github-deployer

NUM=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
gcloud iam workload-identity-pools create github --location=global \
  --display-name="GitHub Actions"
gcloud iam workload-identity-pools providers create-oidc hiring-radar-repo \
  --location=global --workload-identity-pool=github \
  --issuer-uri=https://token.actions.githubusercontent.com \
  --attribute-mapping='google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref' \
  --attribute-condition="assertion.repository=='$REPO' && assertion.ref=='refs/heads/main'"

SA=github-deployer@$PROJECT.iam.gserviceaccount.com
gcloud iam service-accounts add-iam-policy-binding "$SA" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$NUM/locations/global/workloadIdentityPools/github/attribute.repository/$REPO"
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" \
  --role=roles/compute.viewer
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" \
  --role=roles/iap.tunnelResourceAccessor
gcloud compute instances add-iam-policy-binding hiring-radar --zone "$ZONE" \
  --member="serviceAccount:$SA" --role=roles/compute.osAdminLogin
```

`workload_identity_provider` and `service_account` in `.github/workflows/deploy.yml` must match
what this creates — the provider is named by project **number**, not id. The attribute
condition is the security boundary: only `main` of this repo can assume the account.

## Changing the server's size

The deploy robot may not stop or resize the server. Either run this from a laptop where
`gcloud` is logged in as the project owner, or grant `github-deployer` two roles for the day
(Compute Instance Admin (v1) and Service Account User, in IAM & Admin → IAM), run the
"Resize server" workflow with the same three modes, and remove the two roles afterwards.
`--check` lists any right still missing.

```
bash deploy/resize-server.sh --check      # changes nothing; says whether it is safe to go
bash deploy/resize-server.sh --rehearse   # boots a throwaway copy at the new size; no downtime
bash deploy/resize-server.sh --go         # about 5 minutes with the site offline
```

`--rehearse` copies the disk, starts the copy at the new size with no internet address, reads
its boot log (kernel, memory, app and proxy started) and deletes the copy. A restart of the
real server also starts whatever kernel an update installed since the last boot, so this is
what proves the disk boots before the real server is touched. `--go` refuses without a
rehearsal that passed on the same laptop in the last 24 hours.

`--go` takes a fresh database backup, stops the server, snapshots the whole disk, changes the
size (default `e2-small`, 2 GB; `NEW=e2-medium` for 4 GB), starts it and checks memory, swap,
the app, the proxy, the public site and that the address is the same. It refuses to start
while a collection, backup, deploy or repair is running. If the server will not start at the
new size it is put back to the old size and started. If the laptop loses its connection
while the server is stopped, `--go` again picks up from there. Run it outside collection
hours (07:00–09:00 and 13:00–15:15 Berlin) and when no pull request is about to merge.
The read-only "Server health" workflow shows the server's size and whether it is ready.
