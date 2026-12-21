"""The caretaker's morning run: read what the poll recorded, judge it, log it, report.

Does:
  - read today's and recent `feed_run` rows (written by the poll), each board's history in
    job_source, the city totals and the reading queue;
  - hand them to the rules in app/caretaker.py and write every finding to `caretaker_log`;
  - on Mondays, build last week's summary from that log and post it as one Linear issue,
    the Monday summary; the pull-request half of that post (what needs Chandler, what
    merged, what was sent back and fixed: app/merged_work.py, HIR-264) is handed in as
    text and goes first, so the week is one message, not two; the robot visitor's week
    (app/site_watch_week.py, HIR-260) is handed in the same way and goes after it, except
    a break that came back after two fixes, which goes above everything;
  - on Mondays, add one line per place or career track that is collected in the background
    and not shown yet, from the admin page's own rows (app/admin.py, HIR-398);
  - post at once only what cannot wait a week (collection down two days running, spend cap,
    one model run that cost more than app/run_cost.py's RUN_ALERT_EUR, HIR-449, no
    successful database backup for over a day, read from BACKUP_STAMP, HIR-114);
  - on Mondays, add the week's model spend by kind of run (app/run_cost.py, HIR-449);
  - on Mondays, add the week's MCP tool calls per tool, with errors and the slowest call
    (app/mcp_usage.py, HIR-448);
  - on Mondays, add the red-team set's two scores from its newest committed runs
    (app/redteam.py, HIR-1052);
  - count the job links checked by hand that we had missed, by reason (app/misses.py,
    HIR-290): the last 7 days go into the Monday summary, and a reason that reaches
    misses.WEEKLY_TICKET_THRESHOLD in 7 days gets a Linear ticket of its own, at most once
    per misses.TICKET_QUIET_DAYS per reason. Below it, the 8-week trend (HIR-321): whether
    the share of checked links a feed already had is rising, overall and per city;
  - on Mondays, post the same trend as an issue of its own, "Job-link hit rate: week of
    <day>", and add the week's row to the Linear document that keeps its history, so the
    numbers can be read and kept without the server (HIR-505);
  - file the ticket for company boards "Add a job" found we do not collect and no ticket
    names yet (app/boards_to_add.py, HIR-324). The dashboard recorded those boards until
    "Add a job" left the site (HIR-346); this files whatever is still waiting.

Acts (HIR-261, `MODE = "act"`), in the two ways it has:
  - the day's fixes to the list of job sources (pause a dead board, switch a moved one,
    switch a recovered one back on) are filed as one Linear ticket, "Caretaker:
    job-source fixes for <day>", holding the exact edits and the command that makes them
    (`python -m app caretaker apply-fixes`). The agents' ordinary path turns that ticket
    into a reviewed pull request. A fix already filed is not filed again for
    FIX_QUIET_DAYS days;
  - a collection that did not run, or in which every source failed, is re-run once that
    day, on the server, through the injected `rerun()`.

Does NOT: change config/feeds.json on the server, open a pull request, or talk to GitHub
with a credential; the server has none. The edit of the file happens in the pull request.
The log is append-only, so "filed" and "re-run" are rows of their own (`fix_ticket`,
`rerun_done`), as the Monday summary and the urgent note already are; `done` stays 0.
It never calls a model; the only paid call is the Brave search for a moved board, capped
per day by app/caretaker.py. The re-run is the day's ordinary collection made late.
`MODE = "report"` puts it back to writing down what it would do and doing nothing.

Rules and thresholds: DECISIONS 2026-11-12 (HIR-257); acting:
decisions/2026-11-19-hir-261-caretaker-acts-through-a-ticket-no-server-credential.md.
"""

import json
import shutil
import sqlite3
import subprocess
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app import caretaker as ct
from app import (
    boards_to_add,
    fixes_only,
    geo,
    mcp_telemetry,
    mcp_usage,
    misses,
    poll,
    redteam,
    run_cost,
)
from app.caretaker import Budget, FeedRun, Finding
from app.sources import jsearch, registry

# "act": fixes are filed as a ticket and a failed collection is re-run (HIR-261).
# "report": nothing is filed or re-run; the summary says what it would have done.
MODE = "act"
# A fix filed in a ticket is not filed again for this many days: a dead board is found
# again every morning until the pull request that pauses it is merged and deployed.
FIX_QUIET_DAYS = 7
# The Hiring-radar team on Linear; LINEAR_TEAM_ID overrides it.
LINEAR_TEAM_ID = "536d7e60-8726-44aa-9e3a-b273910d72d5"
# The Linear document that keeps the hit rate's history, one row a week (HIR-505);
# LINEAR_HIT_RATE_DOC overrides it.
HIT_RATE_DOC_ID = "63f0dc92-56fd-4b7b-8073-3d5d63ec4aee"
# Written by deploy/backup.sh after each successful upload; its age is the backup check
# (HIR-114). The command line hands it to `morning`.
BACKUP_STAMP = Path("/var/lib/hiring-radar/last-backup-ok")
# The committed eval results, costed into the Monday summary's model spend (HIR-449).
EVAL_RESULTS = ct.ROOT / "evals" / "results"
# The committed red-team runs, whose two scores go into the Monday summary (HIR-1052).
REDTEAM_RESULTS = ct.ROOT / "evals" / "redteam" / "results"
# Log rows that are bookkeeping, not findings; the weekly summary leaves them out.
BOOKKEEPING = (
    "spend",
    "weekly_summary",
    "urgent_sent",
    "miss_ticket",
    "fix_ticket",
    "mcp_ticket",
    "rerun_done",
    "hit_rate_issue",
    "hit_rate_history",
    "morning_run",
)


def _day(d: str, n: int) -> str:
    return (date.fromisoformat(d) - timedelta(days=n)).isoformat()


# --- reading -----------------------------------------------------------------------------


def load_runs(conn: sqlite3.Connection, since: str, until: str) -> list[FeedRun]:
    """Every recorded feed run from `since` to `until`, oldest first."""
    rows = conn.execute(
        "SELECT day, label, kind, ok, seen, error, fields FROM feed_run "
        "WHERE day >= ? AND day <= ? ORDER BY day, id",
        (since, until),
    ).fetchall()
    return [
        FeedRun(
            r["label"],
            r["kind"],
            bool(r["ok"]),
            r["seen"],
            r["error"],
            frozenset(json.loads(r["fields"])),
            r["day"],
        )
        for r in rows
    ]


def latest_today(runs: list[FeedRun], day: str) -> dict[str, FeedRun]:
    """One run per feed for `day`: the last one, if the poll ran more than once."""
    out = {}
    for r in runs:
        if r.day == day:
            out[r.label] = r
    return out


def city_counts(conn: sqlite3.Connection, at: str) -> dict[str, int]:
    """Open jobs per city as of `at` (the dashboard's open rule), counting only jobs we
    already knew then, so yesterday's figure can be asked of today's database."""
    from app.queries import open_clause

    oc, params = open_clause(at)
    # Every place a job is posted for, as the dashboard counts them (HIR-289).
    rows = conn.execute(
        f"SELECT jpl.place, count(*) n FROM job j JOIN job_place jpl ON jpl.job_id = j.id"
        f" WHERE {oc} AND j.first_seen <= ? GROUP BY jpl.place",
        [*params, at],
    ).fetchall()
    return {r["place"]: r["n"] for r in rows}


def pending_count(conn: sqlite3.Connection) -> int:
    """Jobs the model still has to read at today's extractor: a count, no model call."""
    from app.extract import DEFAULT_MODEL, extractor_version
    from app.pipeline import jobs_needing_extraction
    from app.taxonomy import Taxonomy

    return len(jobs_needing_extraction(conn, extractor_version(Taxonomy.load(), DEFAULT_MODEL)))


def log_rows(conn: sqlite3.Connection, since: str, until: str) -> list[dict]:
    rows = conn.execute(
        "SELECT day, mode, subject, finding, action, detail, data, done FROM caretaker_log "
        "WHERE day >= ? AND day <= ? ORDER BY id",
        (since, until),
    ).fetchall()
    return [{**dict(r), "data": json.loads(r["data"]), "done": bool(r["done"])} for r in rows]


def spent_on(conn: sqlite3.Connection, day: str, looks: bool = True) -> float:
    """What the morning runs of `day` spent on searches. `looks=False` leaves out a look's
    spend (HIR-1189): a look must not use up the real run's daily cap."""
    rows = log_rows(conn, day, day)
    return sum(
        r["data"].get("eur", 0)
        for r in (rows if looks else without_looks(rows))
        if r["finding"] == "spend"
    )


def _is_look(r: dict) -> bool:
    return r["finding"] == "morning_run" and bool(r["data"].get("look"))


def without_looks(rows: list[dict]) -> list[dict]:
    """`rows` less everything a look that posts nothing logged (HIR-1189): from its marker
    to the next morning's marker, or to the end of its day. A look must change nothing a
    real run reads later: yesterday's findings, a cost already reported, the Monday
    summary, the day's spend."""
    out, look_day = [], None
    for r in rows:
        if r["finding"] == "morning_run":
            look_day = r["day"] if _is_look(r) else None
        elif look_day is not None and r["day"] != look_day:
            look_day = None
        if look_day is None:
            out.append(r)
    return out


def newest_morning(rows: list[dict]) -> list[dict]:
    """The rows of one day logged by its newest morning run and after it (HIR-1089). A
    look that posts nothing, or an earlier run, also logs its findings; a problem it saw
    that is over by now has no later row to replace it, so only the newest run's findings
    say what is wrong now. A day logged before runs were marked keeps all its rows."""
    starts = [i for i, r in enumerate(rows) if r["finding"] == "morning_run"]
    return rows[starts[-1] :] if starts else rows


def write_log(conn: sqlite3.Connection, findings: list[Finding], day: str) -> None:
    conn.executemany(
        "INSERT INTO caretaker_log (day, mode, subject, finding, action, detail, data, done) "
        "VALUES (?,?,?,?,?,?,?,0)",
        [
            (day, MODE, f.subject, f.finding, f.action, f.detail, json.dumps(f.data))
            for f in findings
        ],
    )
    conn.commit()


def cost_findings(conn: sqlite3.Connection, day: str) -> list[Finding]:
    """One finding per model run of `day` or the day before that cost more than the alert
    (HIR-449), unless an earlier morning already reported it. Two days, because the nightly
    collection can finish either side of midnight; the run id keeps it from being reported
    twice."""
    # Only an earlier day's report counts (HIR-1089): a look earlier today logged it but
    # sent nothing, and the real run's urgent note reads its own run's findings alone. A
    # look on an earlier day sent nothing either (HIR-1189).
    seen = {
        r["data"].get("run_id")
        for r in without_looks(log_rows(conn, _day(day, ct.FEED_HISTORY_DAYS), _day(day, 1)))
        if r["finding"] == "run_over_cost"
    }
    return [
        Finding(
            f"model_run:{r.id}",
            "run_over_cost",
            "report",
            r.words(),
            {"run_id": r.id, "kind": r.kind, "eur": round(r.cost_eur, 4)},
        )
        for r in run_cost.over_alert(run_cost.runs(conn, _day(day, 1), day))
        if r.id not in seen
    ]


def mcp_health_findings(conn: sqlite3.Connection, day: str, now: datetime) -> list[Finding]:
    """Read the last 24h of MCP telemetry, the robot benchmark, and the latest release diff,
    and hand them to the pure rules in app/caretaker.py (HIR-1271)."""
    until = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    since = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        summary = mcp_telemetry.summary(conn, since, until)
        tools = mcp_telemetry.per_tool(conn, since, until)
        benchmark = mcp_telemetry.robot_benchmark(conn)
        ba = mcp_telemetry.before_after(conn, _day(day, 14))
    except sqlite3.OperationalError:  # a database from before mcp_call existed
        return []
    return ct.judge_mcp_health(summary, tools, benchmark, ba)


# --- the morning judgement ---------------------------------------------------------------


def _parse_meminfo(text: str) -> tuple[float | None, float | None]:
    """Return (mem_total_mb, mem_avail_mb) from /proc/meminfo text."""
    values: dict[str, float] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] in ("MemTotal:", "MemAvailable:"):
            try:
                values[parts[0]] = float(parts[1]) / 1024.0
            except ValueError:
                pass
    return values.get("MemTotal:"), values.get("MemAvailable:")


def _count_oom_kills_24h() -> int:
    """Count kernel OOM-kill lines in the last 24 hours via journalctl; 0 if unavailable."""
    try:
        proc = subprocess.run(
            [
                "journalctl",
                "-k",
                "--since",
                "24 hours ago",
                "--grep",
                "Out of memory: Killed process|oom-kill:constraint=",
                "--no-pager",
                "-q",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return 0
    if getattr(proc, "returncode", 1) != 0:
        return 0
    return sum(1 for line in (getattr(proc, "stdout", "") or "").splitlines() if line.strip())


def read_server_health(
    disk_path: Path = Path("/"),
    meminfo_path: Path = Path("/proc/meminfo"),
    oom_reader=None,
) -> ct.ServerHealth:
    """Collect local VM disk, memory, and 24h OOM-kill readings (HIR-1264)."""
    disk_used_pct: float | None = None
    disk_free_gb: float | None = None
    try:
        usage = shutil.disk_usage(disk_path)
        if usage.total > 0:
            disk_used_pct = 100.0 * usage.used / usage.total
            disk_free_gb = usage.free / (1024**3)
    except OSError:
        pass
    mem_total_mb: float | None = None
    mem_avail_mb: float | None = None
    try:
        mem_total_mb, mem_avail_mb = _parse_meminfo(Path(meminfo_path).read_text())
    except OSError:
        pass
    oom_kills = int((oom_reader or _count_oom_kills_24h)())
    return ct.ServerHealth(
        disk_used_pct=disk_used_pct,
        disk_free_gb=disk_free_gb,
        mem_total_mb=mem_total_mb,
        mem_avail_mb=mem_avail_mb,
        oom_kills_24h=oom_kills,
    )


def morning(
    conn: sqlite3.Connection,
    day: str,
    feeds_doc: dict,
    rejected: set,
    search=None,
    fetch_board=None,
    now: datetime | None = None,
    backup_stamp: Path | None = None,
    server_health=None,
    look: bool = False,
) -> list[Finding]:
    """Judge `day`'s collection and log the findings. `search(query) -> [url]` is the Brave
    search, None when there is no key; `fetch_board(source, token)` fetches a board. Both are
    injected so tests never reach the network. `backup_stamp` is the file the nightly backup
    writes when it succeeds (BACKUP_STAMP on the server); None skips the backup check.
    `server_health` is the local VM's disk/memory/OOM snapshot (None skips the VM check).
    `look` is the command line's look that posts nothing (HIR-1189): its rows are marked,
    and no later real run, nor the Monday summary, reads them. Returns what was logged."""
    fetch_board = fetch_board or ct.default_fetch_board
    now = now or datetime.now(timezone.utc)
    runs = load_runs(conn, _day(day, ct.FEED_HISTORY_DAYS), day)
    today = latest_today(runs, day)
    # The US collection runs at 07:00 New York, after this check (HIR-369): a feed only that
    # run fetches is judged on its run from yesterday, so US searches are checked a day late.
    yesterday = latest_today(runs, _day(day, 1))
    # A look's searches count against a look's cap, never the real run's (HIR-1189).
    budget = Budget(spent=spent_on(conn, day, looks=look))
    start_spent = budget.spent
    known = {(f["type"], f["token"].lower()) for f in feeds_doc["feeds"] if f.get("token")}

    found = ct.judge_collection(day, list(today.values()))
    if search is None:
        found.append(
            Finding(
                "caretaker",
                "no_search_key",
                "report",
                "There is no Brave key on the server, so moved boards were not searched for.",
            )
        )
    for feed in feeds_doc["feeds"]:
        label = poll.feed_label(feed)
        if not feed.get("enabled", True):
            if "paused" in feed and ct.is_recheck_day(day, feed["paused"]["since"]):
                try:
                    found += ct.recheck_paused(feed, fetch_board(feed["type"], feed["token"]), None)
                except Exception as e:
                    found += ct.recheck_paused(feed, None, f"{type(e).__name__}: {str(e)[:120]}")
            continue
        run = yesterday.get(label) if poll.feed_regions(feed) == (geo.US,) else today.get(label)
        if run is None:
            continue
        history = [r for r in runs if r.label == label and r.day < run.day]
        source = registry.BY_NAME.get(feed["type"])
        if source and source.kind == "board":
            n, last_seen = poll.board_history(conn, feed)
            find_move = (
                (
                    lambda f=feed: ct.find_moved_board(
                        f, search, budget, known, rejected, fetch_board
                    )
                )
                if search
                else ct.no_search  # HIR-1188: nothing searched is not "nothing found"
            )
            found += ct.judge_board(feed, run, history, n, last_seen, find_move)
        else:
            found += ct.judge_feed(run, history)
    found += ct.judge_pending(pending_count(conn))
    stamp = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    found += ct.judge_cities(
        city_counts(conn, stamp(now)), city_counts(conn, stamp(now - timedelta(days=1)))
    )
    if backup_stamp is not None:
        try:
            stamp = Path(backup_stamp).read_text()
        except OSError:
            stamp = None
        found += ct.judge_backup(stamp, now)
    if server_health is not None:
        health = server_health() if callable(server_health) else server_health
        found += ct.judge_server_health(health)
    found += ct.spend_findings(budget)
    found += cost_findings(conn, day)
    found += mcp_health_findings(conn, day, now)
    if budget.spent > start_spent:
        found.append(
            Finding(
                "caretaker",
                "spend",
                "none",
                f"Spent €{budget.spent - start_spent:.3f} on board searches.",
                {"eur": round(budget.spent - start_spent, 4)},
            )
        )
    # The marker first, even when nothing was found: it is where this run's findings start
    # (newest_morning, HIR-1089). Not returned: it is not a finding. A look says so in it.
    marker = Finding(
        "caretaker",
        "morning_run",
        "none",
        "A look that posts nothing ran." if look else "The morning check ran.",
        {"look": True} if look else {},
    )
    write_log(conn, [marker] + found, day)
    return found


# --- reporting ---------------------------------------------------------------------------


def _as_findings(rows: list[dict]) -> list[Finding]:
    return [Finding(r["subject"], r["finding"], r["action"], r["detail"], r["data"]) for r in rows]


def urgent_now(conn: sqlite3.Connection, day: str) -> list[str]:
    """What cannot wait for Monday, unless it was already sent today."""
    rows = log_rows(conn, day, day)
    if any(r["finding"] == "urgent_sent" for r in rows):
        return []
    before = _day(day, 1)
    return ct.urgent(
        _as_findings(newest_morning(rows)),
        # Yesterday's real run, never a look after it (HIR-1189).
        _as_findings(newest_morning(without_looks(log_rows(conn, before, before)))),
    )


def weekly_due(conn: sqlite3.Connection, day: str) -> tuple[str, str] | None:
    """On a Monday: last Monday..Sunday, unless that week's summary was already made."""
    if date.fromisoformat(day).weekday() != 0:
        return None
    start, end = _day(day, 7), _day(day, 1)
    if any(
        r["finding"] == "weekly_summary" and r["data"].get("week_start") == start
        for r in log_rows(conn, day, day)
    ):
        return None
    return start, end


def weekly_text(conn: sqlite3.Connection, start: str, end: str) -> str:
    # The week before too (HIR-1088): a fix filed then and still waiting is not "needs you"
    # because this week's search for the same board failed. Only this week is listed.
    # A look's findings are left out (HIR-1189): a problem only a look saw was not there.
    rows = [
        r
        for r in without_looks(log_rows(conn, _day(start, 7), end))
        if r["finding"] not in BOOKKEEPING
    ]
    week = [r for r in rows if r["day"] >= start]
    # A week logged entirely before acting was switched on is still reported as
    # "would have": nothing in it was filed or re-run.
    acting = MODE == "act" and (not week or any(r["mode"] == "act" for r in week))
    return ct.weekly_summary(rows, start, end, acting=acting)


def jsearch_usage_text(conn: sqlite3.Connection, end: str) -> str:
    """One Monday line: Google for Jobs (JSearch) requests so far in the month of `end`,
    against our own cap (HIR-352). Past the cap the searches stop until the month turns."""
    used, cap = poll.jsearch_requests(conn, end[:7]), jsearch.MONTHLY_CAP
    line = f"Google for Jobs searches in {end[:7]}: {used:,} of our cap of {cap:,}."
    if used >= cap:
        line += " The cap is reached: those searches are stopped until the month turns."
    return line + "\n"


def incubating_text(
    conn: sqlite3.Connection, now: str | None = None, week: tuple[str, str] | None = None
) -> str:
    """The Monday lines for the places and career tracks collected in the background and
    not shown yet (HIR-398): one each, from the rows the admin page shows (app/admin.py),
    so the two print the same numbers. "" when nothing is incubating. With `week` (its
    first and last day), each incubating track also gets that week's volume (HIR-397)."""
    from app import admin, scope
    from app.extract import DEFAULT_MODEL, extractor_version
    from app.ingest import now_iso
    from app.taxonomy import Taxonomy

    rows = admin.overview(conn, now or now_iso(), extractor_version(Taxonomy.load(), DEFAULT_MODEL))
    weeks = {
        r.name: admin.week_volume(conn, r.name, *week)
        for r in rows
        if week and r.kind == admin.TRACK and r.state == scope.INCUBATING
    }
    return admin.incubating_section(rows, weeks)


def post_json(url: str, payload: dict, headers: dict) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers=headers, method="POST"
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def report(
    conn: sqlite3.Connection,
    day: str,
    post=None,
    log=print,
    changes=None,
    site_watch=None,
    feeds: list[dict] | None = None,
    mode: dict | None | bool = False,
    rerun=None,
    history=None,
    launch_blockers=None,
    dry_run: bool = False,
) -> None:
    """Send the urgent note and, on Mondays, the weekly summary; then file the day's
    job-source fixes as one ticket and, last, re-run a failed collection once (`rerun()`,
    injected; None re-runs nothing) (HIR-261). `post(title, body)` returns
    the Linear identifier; None when there is no Linear key, and then the text goes to the
    journal only. Each send is logged so a second run the same day does not repeat it.
    `changes(start, end)` returns the pull-request half of the Monday summary as Markdown
    (app/merged_work.week_text); it is injected so tests never reach GitHub, and None
    leaves the post as the job-source report alone. `feeds` is what the missed-jobs trend
    judges "would a feed catch it today" against (HIR-321); None reads config/feeds.json.
    `site_watch(start, end)` returns the
    robot visitor's two pieces (app/site_watch_week.week_text, HIR-260): what waits for
    Chandler, which goes above everything else, and the week's report, which goes after the
    pull requests; injected so tests never reach Linear, and None leaves both out.
    `mode` is the fixes-only setting (app/fixes_only.py, HIR-341): while it is on, the
    summary's first line says so. False reads config/lead_agent.json; None is "no mode".
    `launch_blockers()` returns the launch-blocker section (app/launch_blockers.week_text,
    HIR-921), the post's first section, right after that one line; injected so tests never
    reach Linear, and None leaves it out.
    `dry_run` is the command line's look that posts nothing (`--no-post`, HIR-874): the
    texts are printed, but nothing is logged as sent, so the real run later the same day
    still sends the urgent note, the Monday summary, the fix ticket and the miss tickets.
    Without a Linear key (post None, dry_run False) a send is logged as made, on purpose:
    the journal is then the only place it goes."""
    if items := urgent_now(conn, day):
        body = (
            "The caretaker found something that cannot wait for Monday:\n\n"
            + "\n".join(f"- {i}" for i in items)
            + "\n"
        )
        posted = post(f"Caretaker: needs you now ({day})", body) if post else None
        log(body + (f"posted as {posted}" if posted else _not_posted(dry_run)))
        _record(
            conn,
            [
                Finding(
                    "caretaker",
                    "urgent_sent",
                    "none",
                    "Urgent note sent.",
                    {"posted": posted, "items": items},
                )
            ],
            day,
            dry_run,
        )
    if week := weekly_due(conn, day):
        start, end = week
        robot_first, robot_week = site_watch(start, end) if site_watch else ("", "")
        frozen = fixes_only.sentence(fixes_only.load() if mode is False else mode, day)
        body = (
            (frozen + "\n\n" if frozen else "")
            + (launch_blockers() + "\n" if launch_blockers else "")
            + (robot_first + "\n" if robot_first else "")
            + (changes(start, end) + "\n" if changes else "")
            + (robot_week + "\n" if robot_week else "")
            + weekly_text(conn, start, end)
            + "\n"
            + jsearch_usage_text(conn, end)
            + "\n"
            + run_cost.week_text(run_cost.week_rows(conn, start, end, EVAL_RESULTS), start, end)
            + "\n"
            + mcp_usage.week_text(conn, start, end)
            + "\n"
            + redteam.week_text(REDTEAM_RESULTS)
            + (
                ("\n" + background)
                if (background := incubating_text(conn, week=(start, end)))
                else ""
            )
            + "\n"
            + misses.week_section(misses.records(conn, start, end), start, end)
            + "\n"
            + misses.trend_section(
                misses.records(conn), end, poll.load_feeds() if feeds is None else feeds
            )
        )
        posted = post(f"Monday summary: {start} to {end}", body) if post else None
        log(body + (f"\nposted as {posted}" if posted else "\n" + _not_posted(dry_run)))
        _record(
            conn,
            [
                Finding(
                    "caretaker",
                    "weekly_summary",
                    "none",
                    "Weekly summary made.",
                    {"posted": posted, "week_start": start},
                )
            ],
            day,
            dry_run,
        )
    hit_rate_issue(conn, day, post, log, feeds)
    hit_rate_history(conn, day, history, log)
    fix_ticket(conn, day, post, log, dry_run)
    mcp_ticket(conn, day, post, log, dry_run)
    miss_tickets(conn, day, post, log, dry_run)
    boards_to_add.file_ticket(
        conn,
        boards_to_add.load_config()[0],
        post,
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        log,
    )
    rerun_once(
        conn, day, rerun, log
    )  # last: a collection takes minutes, the posts do not wait for it


def _fix_key(r: dict) -> list:
    """What makes two logged fixes the same fix: the board, what to do, and where to."""
    return [r["subject"], r["action"], r["data"].get("to")]


def _not_posted(dry_run: bool) -> str:
    return "(not posted: a look that posts nothing)" if dry_run else "(not posted: no Linear key)"


def _record(conn: sqlite3.Connection, findings: list[Finding], day: str, dry_run: bool) -> None:
    """Log a send as made, except on a look that posts nothing (HIR-874): that look must
    not stop the real run the same day from sending it."""
    if not dry_run:
        write_log(conn, findings, day)


def fix_ticket(
    conn: sqlite3.Connection, day: str, post=None, log=print, dry_run: bool = False
) -> str | None:
    """File `day`'s fixes to the list of job sources as one Linear ticket (HIR-261); the
    pull request that makes them is opened from that ticket, never from the server. Leaves
    out a fix a ticket of the last FIX_QUIET_DAYS days already carries, and files nothing
    when none is left, in report mode, or when today's ticket was already filed. Returns
    the title filed. Without a Linear key the text goes to the journal only."""
    if MODE != "act":
        return None
    today = log_rows(conn, day, day)
    if any(r["finding"] == "fix_ticket" for r in today):
        return None
    # Only a ticket that reached Linear counts: a morning without the key filed nothing.
    filed = [
        k
        for r in log_rows(conn, _day(day, FIX_QUIET_DAYS - 1), day)
        if r["finding"] == "fix_ticket" and r["data"].get("posted")
        for k in r["data"].get("fixes", [])
    ]
    fixes: dict[str, dict] = {}
    for r in newest_morning(today):  # the newest run's fixes only (HIR-1089)
        if r["action"] in ct.FEED_FIXES and _fix_key(r) not in filed:
            fixes[r["subject"]] = r
    if not fixes:
        return None
    title, body = ct.fix_ticket_text(list(fixes.values()), day)
    posted = post(title, body) if post else None
    log(f"{title}\n{body}" + (f"posted as {posted}" if posted else _not_posted(dry_run)))
    _record(
        conn,
        [
            Finding(
                "caretaker",
                "fix_ticket",
                "none",
                title,
                {"posted": posted, "fixes": [_fix_key(r) for r in fixes.values()]},
            )
        ],
        day,
        dry_run,
    )
    return title


def _mcp_issue_key(r: dict) -> list:
    """What makes two MCP health findings the same issue: tool subject + finding kind."""
    return [r["subject"], r["finding"]]


def mcp_ticket(
    conn: sqlite3.Connection, day: str, post=None, log=print, dry_run: bool = False
) -> str | None:
    """File `day`'s MCP health regressions/benchmark issues as one Linear ticket (HIR-1271),
    deduped over FIX_QUIET_DAYS just like `fix_ticket`."""
    if MODE != "act":
        return None
    today = log_rows(conn, day, day)
    if any(r["finding"] == "mcp_ticket" for r in today):
        return None
    filed = [
        k
        for r in log_rows(conn, _day(day, FIX_QUIET_DAYS - 1), day)
        if r["finding"] == "mcp_ticket" and r["data"].get("posted")
        for k in r["data"].get("issues", [])
    ]
    issues: dict[tuple[str, str], dict] = {}
    for r in newest_morning(today):
        if r["finding"] in ct.MCP_TICKET_FINDINGS and _mcp_issue_key(r) not in filed:
            issues[(r["subject"], r["finding"])] = r
    if not issues:
        return None
    title, body = ct.mcp_ticket_text(list(issues.values()), day)
    posted = post(title, body) if post else None
    log(f"{title}\n{body}" + (f"posted as {posted}" if posted else _not_posted(dry_run)))
    _record(
        conn,
        [
            Finding(
                "caretaker",
                "mcp_ticket",
                "none",
                title,
                {"posted": posted, "issues": [_mcp_issue_key(r) for r in issues.values()]},
            )
        ],
        day,
        dry_run,
    )
    return title


def rerun_once(conn: sqlite3.Connection, day: str, rerun=None, log=print) -> bool:
    """Re-run the collection when `day`'s did not run or failed everywhere, once per day
    (HIR-261). `rerun()` starts it and is injected: the command line hands in the same
    `poll --region europe` the 07:00 service runs; None (a test, a dry look, report mode)
    re-runs nothing. Logged before it starts, so a re-run that dies is not tried again
    the same day. True when it was started."""
    if MODE != "act" or rerun is None:
        return False
    rows = log_rows(conn, day, day)
    # The newest run decides (HIR-1089): a look before the collection saw it missing.
    if not any(r["action"] == "rerun_collection" for r in newest_morning(rows)) or any(
        r["finding"] == "rerun_done" for r in rows
    ):
        return False
    write_log(
        conn,
        [Finding("caretaker", "rerun_done", "none", f"Re-ran the {day} collection once.")],
        day,
    )
    log(f"Re-running the {day} collection once.")
    rerun()
    return True


def miss_tickets(
    conn: sqlite3.Connection, day: str, post=None, log=print, dry_run: bool = False
) -> list[str]:
    """File one Linear ticket for each miss reason that reached the weekly threshold in the
    7 days up to `day`, unless that reason was ticketed in the last TICKET_QUIET_DAYS days.
    Returns the reasons ticketed. Each is logged, so a second run the same day, or the
    next morning with the same misses, does not file it again."""
    start = _day(day, 6)
    week = misses.records(conn, start, day)
    recent = {
        r["data"].get("reason")
        for r in log_rows(conn, _day(day, misses.TICKET_QUIET_DAYS - 1), day)
        if r["finding"] == "miss_ticket"
    }
    filed = []
    for reason, n in misses.over_threshold(week):
        if reason in recent:
            continue
        title, body = misses.ticket_text(reason, n, week, start, day)
        posted = post(title, body) if post else None
        log(f"{title}\n" + (f"posted as {posted}" if posted else _not_posted(dry_run)))
        _record(
            conn,
            [
                Finding(
                    "misses",
                    "miss_ticket",
                    "none",
                    title,
                    {"posted": posted, "reason": reason, "count": n},
                )
            ],
            day,
            dry_run,
        )
        filed.append(reason)
    return filed


def hit_rate_issue(
    conn: sqlite3.Connection, day: str, post=None, log=print, feeds: list[dict] | None = None
) -> str | None:
    """On a Monday, post last week's hit rate of checked job links as its own Linear issue
    (HIR-505), so the numbers can be read without the server. Once per week: only an
    issue that reached Linear counts, so a Monday without the key files it on the next
    run that has one. Returns the title posted, or None."""
    if date.fromisoformat(day).weekday() != 0:
        return None
    start, end = _day(day, 7), _day(day, 1)
    if any(
        r["finding"] == "hit_rate_issue"
        and r["data"].get("week_start") == start
        and r["data"].get("posted")
        for r in log_rows(conn, day, day)
    ):
        return None
    title, body = misses.hit_rate_issue(
        misses.records(conn), start, end, poll.load_feeds() if feeds is None else feeds
    )
    posted = post(title, body) if post else None
    log(f"{title}\n" + (f"posted as {posted}" if posted else "(not posted: no Linear key)"))
    write_log(
        conn,
        [
            Finding(
                "misses", "hit_rate_issue", "none", title, {"posted": posted, "week_start": start}
            )
        ],
        day,
    )
    return title if posted else None


def hit_rate_history(conn: sqlite3.Connection, day: str, append=None, log=print) -> bool:
    """On a Monday, add last week's row to the Linear document that keeps the hit rate's
    history (HIR-505). `append(row, marker)` adds the row unless a line already starts
    with `marker`, and says whether it added it; None (no Linear key) only logs the row.
    Returns whether a row was added. The document itself is what stops a second row for
    the same week, so a re-run, or a morning that lost its log, cannot repeat it."""
    if date.fromisoformat(day).weekday() != 0:
        return False
    start, end = _day(day, 7), _day(day, 1)
    if any(
        r["finding"] == "hit_rate_history"
        and r["data"].get("week_start") == start
        and r["data"].get("added")
        for r in log_rows(conn, day, day)
    ):
        return False
    row = misses.history_row(misses.records(conn, start, end), start)
    try:
        added = bool(append(row, f"| {start} |")) if append else False
        said = "added" if added else "(already there)" if append else "(not posted: no Linear key)"
    except Exception as e:  # a Linear failure must not stop the morning's other posts
        added, said = False, f"(not added: {type(e).__name__}: {str(e)[:200]})"
    log(f"{misses.HISTORY_TITLE}: {row}\n{said}")
    write_log(
        conn,
        [Finding("misses", "hit_rate_history", "none", row, {"added": added, "week_start": start})],
        day,
    )
    return added


def linear_history(key: str, doc_id: str):
    return lambda row, marker: ct.append_to_linear_document(doc_id, row, marker, key, post_json)


def linear_poster(key: str, team_id: str):
    return lambda title, body: ct.post_to_linear(title, body, key, team_id, post_json)
