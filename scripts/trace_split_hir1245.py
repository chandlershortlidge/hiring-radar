"""Count December's LangSmith traces for 1–9 Dec by kind of run (HIR-1245, step 1 of HIR-724).

Why: LangSmith's free 5,000 traces for December ran out on 9 Dec. HIR-724 capped MCP traces
at 4,000 a month on an estimate of what used them up; the real split was never taken,
because only the server holds the LangSmith key. The repair workflow
(.github/workflows/repair.yml) runs this on the server, with the server's settings, and
posts the output on the ticket it is given.

Does, for 1 Dec 00:00 to 10 Dec 00:00 UTC:
  1. asks LangSmith for every trace (root run) of every project in that window, and counts
     them per day by kind: MCP tool calls ("mcp <tool>"), daily collections ("poll"),
     re-reads ("re-read"), other live runs (adds, backfills), and other projects (eval
     experiments, which share the plan);
  2. reads the server's own MCP usage log (HIR-448) for the same days and counts the calls
     by who made them: the robot visitor (its client name), our own agents (a client name in
     OWN_AGENT_NAMES: Claude Code, which is what our agents run in), and everyone else as
     real visitors. Before HIR-724 (18 Dec) every MCP call was one trace, so these counts
     are the MCP traces, until the plan ran out on 9 Dec. Every client name seen is printed
     with its count, so the "own agents" line can be checked by eye;
  3. reads the record of model runs (model_run, HIR-449) per kind per day, which stands in
     for collections and re-reads on a day LangSmith no longer returns (it keeps traces for
     a limited time). Runs that read nothing are not in that record;
  4. prints the split: per day, LangSmith's count where it has that day, else the stand-in,
     with the source named; MCP traces are divided among our agents, the robot and visitors
     in the proportions of that day's usage log;
  5. projects January under today's rules (HIR-724): extraction runs always traced, one
     ordinary visitor call in ten plus every failed one, our agents and the robot not at
     all, MCP traces stopped once the month's total reaches 4,000.

Does NOT: write to the database or to LangSmith, change the cap or the sampling. Without
LANGSMITH_API_KEY it says so and stops with exit 1, before reading anything. The `--apply`
switch is there only because the repair workflow sends no script without one
(scripts/repair_guard.py); with --apply it prints one line and stops, so the workflow's
trial on a copy does not ask LangSmith a second time.

    HIRING_RADAR_DB=/path/to/copy.db LANGSMITH_API_KEY=... uv run python scripts/trace_split_hir1245.py
"""

import argparse
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, langsmith_live, mcp_usage  # noqa: E402

START = datetime(2026, 12, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 10, tzinfo=timezone.utc)  # exclusive: 1–9 Dec
DAYS = [(START + timedelta(days=i)).date().isoformat() for i in range((END - START).days)]

# Client names (lowercased, prefix) our own agents connect with. They all run in Claude Code;
# a visitor using Claude Code would be counted here too, which the per-name table shows.
OWN_AGENT_NAMES = ("claude-code",)

# The rows of the split, in print order.
OWN, ROBOT, VISITORS = (
    "MCP calls: our own agents",
    "MCP calls: robot visitor",
    "MCP calls: visitors",
)
POLL, REREAD = "daily collections", "re-reads"
OTHER_LIVE, OTHER_PROJECTS = "other live runs (adds, backfills)", "other projects (evals)"
ROWS = (OWN, ROBOT, VISITORS, POLL, REREAD, OTHER_LIVE, OTHER_PROJECTS)

FREE_PLAN = 5_000
JANUARY_DAYS = 31


# --- LangSmith ------------------------------------------------------------------------------


def kind_of_trace(project: str, name: str | None) -> str:
    """Which line of the split a root run of `project` named `name` belongs to; MCP traces
    are "mcp" here and divided among callers later."""
    if project != langsmith_live.project_name():
        return OTHER_PROJECTS
    name = name or ""
    if name.startswith(f"{langsmith_live.MCP} "):
        return langsmith_live.MCP
    if name == langsmith_live.POLL:
        return POLL
    if name == langsmith_live.REREAD:
        return REREAD
    return OTHER_LIVE


def _day(t) -> str:
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc).date().isoformat()


def langsmith_counts(client) -> tuple[dict[str, Counter], Counter, list[str]]:
    """({day: Counter(kind)}, Counter(project), problems) for every root run in the window.
    A project that cannot be read is a problem line, not a failure."""
    by_day: dict[str, Counter] = defaultdict(Counter)
    by_project: Counter = Counter()
    problems: list[str] = []
    end_filter = f'lt(start_time, "{END.strftime("%Y-%m-%dT%H:%M:%SZ")}")'
    for p in client.list_projects():
        last = getattr(p, "last_run_start_time", None)
        if last is not None and _aware(last) < START:
            continue  # nothing since 1 Dec
        if _aware(p.start_time) >= END:
            continue  # created after 9 Dec
        # Counted apart and merged only once the whole project has been read: a read that
        # breaks off partway would otherwise leave a part-day labelled as LangSmith's.
        days: dict[str, Counter] = defaultdict(Counter)
        n = 0
        try:
            for r in client.list_runs(
                project_id=p.id,
                is_root=True,
                start_time=START,
                filter=end_filter,
                select=["id", "name", "run_type", "start_time"],
            ):
                if not (START <= _aware(r.start_time) < END):
                    continue
                days[_day(r.start_time)][kind_of_trace(p.name, r.name)] += 1
                n += 1
        except Exception as e:  # noqa: BLE001 - one unreadable project is reported, not fatal
            problems.append(f"project {p.name!r} could not be read: {type(e).__name__}: {e}")
            continue
        for day, kinds in days.items():
            by_day[day].update(kinds)
        if n:
            by_project[p.name] += n
    return by_day, by_project, problems


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo is not None else t.replace(tzinfo=timezone.utc)


# --- the server's own records -----------------------------------------------------------------


def caller_of(name: str | None) -> str:
    if name == mcp_usage.ROBOT:
        return ROBOT
    if (name or "").strip().lower().startswith(OWN_AGENT_NAMES):
        return OWN
    return VISITORS


def _has(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,))
    return row.fetchone() is not None


def usage_log(conn: sqlite3.Connection) -> tuple[dict[str, Counter], dict[str, Counter], Counter]:
    """({day: Counter(caller)} calls, {day: Counter(caller)} failed calls, Counter(name)).

    Calls still in the log keep their client name (or their connection's); a day already
    rolled up (older than 30 days) only has the summary, whose client column holds the same
    name where one was known."""
    calls: dict[str, Counter] = defaultdict(Counter)
    failed: dict[str, Counter] = defaultdict(Counter)
    names: Counter = Counter()
    lo, hi = START.strftime("%Y-%m-%dT%H:%M:%SZ"), END.strftime("%Y-%m-%dT%H:%M:%SZ")
    raw_days: set[str] = set()
    if _has(conn, "mcp_call"):
        session = (
            "(SELECT s.client_name FROM mcp_session s WHERE s.id = mcp_call.session_id)"
            if _has(conn, "mcp_session")
            else "NULL"
        )
        for day, name, ok, n in conn.execute(
            f"SELECT substr(called_at, 1, 10), COALESCE(client_name, {session}), ok, count(*)"
            " FROM mcp_call WHERE called_at >= ? AND called_at < ? GROUP BY 1, 2, 3",
            (lo, hi),
        ):
            raw_days.add(day)
            calls[day][caller_of(name)] += n
            names[name or "(no name)"] += n
            if not ok:
                failed[day][caller_of(name)] += n
    if _has(conn, "mcp_call_daily"):
        for day, name, n, bad in conn.execute(
            "SELECT day, client, sum(calls), sum(validation_error + runtime_error)"
            " FROM mcp_call_daily WHERE day >= ? AND day < ? GROUP BY 1, 2",
            (DAYS[0], END.date().isoformat()),
        ):
            if day in raw_days:
                continue
            calls[day][caller_of(name)] += n
            failed[day][caller_of(name)] += bad
            names[name or "(no name)"] += n
    return calls, failed, names


def model_runs(conn: sqlite3.Connection) -> dict[str, Counter]:
    """{day: Counter(kind)} from the record of model runs: a stand-in for collections and
    re-reads on days LangSmith does not return."""
    out: dict[str, Counter] = defaultdict(Counter)
    if not _has(conn, "model_run"):
        return out
    kinds = {"poll": POLL, "re-read": REREAD}
    for day, kind, n in conn.execute(
        "SELECT substr(started_at, 1, 10), kind, count(*) FROM model_run"
        " WHERE started_at >= ? AND started_at < ? GROUP BY 1, 2",
        (START.strftime("%Y-%m-%dT%H:%M:%SZ"), END.strftime("%Y-%m-%dT%H:%M:%SZ")),
    ):
        out[day][kinds.get(kind, OTHER_LIVE)] += n
    return out


# --- the split --------------------------------------------------------------------------------


def split(
    ls_days: dict[str, Counter],
    calls: dict[str, Counter],
    runs: dict[str, Counter],
) -> tuple[dict[str, Counter], dict[str, str]]:
    """({day: Counter(row)}, {day: source}). A day the live project returned traces for is
    taken from LangSmith, its MCP traces divided among callers in that day's usage-log
    proportions (largest remainder, so the parts add up); any other day from the stand-ins.
    Other projects' traces (evals) are added from LangSmith either way: they alone do not
    make a day a LangSmith day, since eval traces can outlive the live ones (HIR-1245
    review)."""
    live_kinds = (langsmith_live.MCP, POLL, REREAD, OTHER_LIVE)
    out: dict[str, Counter] = {}
    source: dict[str, str] = {}
    for day in DAYS:
        ls = ls_days.get(day, Counter())
        if any(ls.get(k) for k in live_kinds):
            row = Counter({k: v for k, v in ls.items() if k != langsmith_live.MCP})
            row.update(_divide(ls.get(langsmith_live.MCP, 0), calls.get(day, Counter())))
            out[day], source[day] = row, "LangSmith"
        else:
            row = Counter(calls.get(day, Counter()))
            row.update(runs.get(day, Counter()))
            row[OTHER_PROJECTS] += ls.get(OTHER_PROJECTS, 0)
            out[day], source[day] = +row, "server's own log"
    return out, source


def _divide(total: int, shares: Counter) -> Counter:
    whole = sum(shares.values())
    if not total:
        return Counter()
    if not whole:
        return Counter({VISITORS: total})  # no log for the day: nobody to tell apart
    exact = {k: total * v / whole for k, v in shares.items()}
    parts = Counter({k: int(x) for k, x in exact.items()})
    left = total - sum(parts.values())
    for k in sorted(exact, key=lambda k: exact[k] - parts[k], reverse=True)[:left]:
        parts[k] += 1
    return parts


def january(
    table: dict[str, Counter],
    source: dict[str, str],
    calls: dict[str, Counter],
    failed: dict[str, Counter],
) -> dict[str, float]:
    """Traces a day in January under today's rules, from 1–9 Dec's daily averages: with our
    agents marked (not traced), and without (traced like visitors)."""
    n = len(DAYS)
    runs_per_day = sum(table[d][k] for d in DAYS for k in (POLL, REREAD, OTHER_LIVE)) / n
    evals_per_day = sum(table[d][OTHER_PROJECTS] for d in DAYS) / n

    def sampled(who: str) -> float:
        ok = sum(calls.get(d, Counter())[who] - failed.get(d, Counter())[who] for d in DAYS)
        bad = sum(failed.get(d, Counter())[who] for d in DAYS)
        return (ok * langsmith_live.SAMPLE_RATE + bad) / n

    marked = runs_per_day + sampled(VISITORS)
    return {
        "extraction runs": runs_per_day,
        "evals and other projects": evals_per_day,
        "server, our agents marked": marked,
        "server, our agents not marked": marked + sampled(OWN),
    }


def report(ls, calls, failed, names, runs, out=print) -> None:
    ls_days, by_project, problems = ls if ls is not None else ({}, Counter(), [])
    table, source = split(ls_days, calls, runs)

    out("== LangSmith: traces per project, 1–9 Dec ==")
    if not by_project:
        out("  LangSmith returned no traces for 1–9 Dec (it keeps traces for a limited time).")
    for name, n in by_project.most_common():
        out(f"  {n:6d}  {name}")
    for p in problems:
        out(f"  ! {p}")

    out("")
    out("== The server's MCP usage log: calls per client name, 1–9 Dec ==")
    for name, n in names.most_common():
        out(f"  {n:6d}  {name}  -> {caller_of(None if name == '(no name)' else name)}")

    out("")
    out("== Traces per kind of run, per day ==")
    out("  day         " + "  ".join(f"{i + 1:>6d}" for i in range(len(ROWS))) + "   total  source")
    for day in DAYS:
        row = table[day]
        cells = "  ".join(f"{row[k]:6d}" for k in ROWS)
        out(f"  {day}  {cells}  {sum(row[k] for k in ROWS):6d}  {source[day]}")
    out("  columns: " + "; ".join(f"{i + 1} {k}" for i, k in enumerate(ROWS)))

    out("")
    out("== Total, 1–9 Dec ==")
    totals = Counter()
    for day in DAYS:
        totals.update({k: table[day][k] for k in ROWS})
    grand = sum(totals.values())
    for k in ROWS:
        share = f"{100 * totals[k] / grand:5.1f}%" if grand else "    -"
        out(f"  {totals[k]:6d}  {share}  {k}")
    out(f"  {grand:6d}          all (the free plan is {FREE_PLAN:,} a month)")
    stand_in = [d for d in DAYS if source[d] != "LangSmith"]
    if stand_in:
        out(
            f"  {len(stand_in)} of {len(DAYS)} days are from the server's own log, not LangSmith:"
            f" {', '.join(stand_in)}. Its MCP counts are calls, each one a trace until the plan"
            " ran out on 9 Dec, so 9 Dec counts calls LangSmith refused."
        )

    out("")
    out("== January under today's rules (from 1–9 Dec's daily averages) ==")
    j = january(table, source, calls, failed)
    for k, v in j.items():
        out(f"  {v:8.1f} a day  {k}")
    for label in ("server, our agents marked", "server, our agents not marked"):
        month = j[label] * JANUARY_DAYS
        last = (
            f"reaches 4,000 on day {int(langsmith_live.MCP_CEILING // j[label]) + 1}"
            if j[label] and month > langsmith_live.MCP_CEILING
            else "stays under 4,000 all month"
        )
        out(f"  {label}: about {month:,.0f} in January; {last}")
    out("  (rate-limit refusals are traced too and are not in the usage log)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="does nothing: this script only reads")
    args = ap.parse_args(argv)
    if args.apply:
        print("read-only: nothing to apply; the counts are in the dry run above")
        return 0
    if not os.environ.get("LANGSMITH_API_KEY"):
        print(
            "STOPPED: LANGSMITH_API_KEY is not set in this environment, so LangSmith cannot be asked."
        )
        return 1

    from langsmith import Client  # only here: the key is checked first

    try:
        ls = langsmith_counts(Client())
    except Exception as e:  # noqa: BLE001 - LangSmith unreachable: the server's log still answers
        print(f"! LangSmith could not be read: {type(e).__name__}: {e}")
        ls = None

    path = os.environ.get("HIRING_RADAR_DB") or str(
        Path(__file__).resolve().parents[1] / "data" / "hiring-radar.db"
    )
    conn = db.connect_readonly(path)
    try:
        calls, failed, names = usage_log(conn)
        runs = model_runs(conn)
    finally:
        conn.close()
    report(ls, calls, failed, names, runs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
