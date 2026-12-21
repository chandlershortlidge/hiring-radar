"""The caretaker: each morning, notice broken job sources and decide what to do about them.

Does:
  - judge one company board from what today's poll got and what the database already
    holds: gone (404/410), dead (nothing new for EMPTY_DAYS), shape changed, or fine;
  - judge a country-wide feed or search against its own recent runs (far below its usual);
  - judge the collection as a whole (did not run, or every feed failed) and the cities
    (open-job count fell sharply overnight);
  - judge the nightly database backup by the time its last success wrote (HIR-114);
  - search for a dead or gone board's new home with the discovery code, and accept one
    only when it is the same company and has postings the poll would keep;
  - turn a decision into an edit of config/feeds.json — pause, unpause, switch token —
    through the one writer that is allowed to touch only that file;
  - write the day's fixes as the text of one ticket and read them back from it
    (`fix_ticket_text`, `fixes_from_text`, `apply_fixes`): the morning run files the
    ticket, and the pull request that carries it out runs `caretaker apply-fixes`, so the
    edit is made in a reviewed pull request and never on the server (HIR-261);
  - write the weekly summary and the short "cannot wait a week" alert.

Does NOT: call a model, delete or rewrite stored jobs, add a board for a company we don't
track, turn on a city, or touch any rule file. Those are the "never does" lines of HIR-257
and each one is a test in tests/test_caretaker.py. It does not read the database or the
network itself either: callers hand it the poll's numbers and inject `search` and
`fetch_board`, so every decision here is testable without I/O.

Rules and thresholds: DECISIONS 2026-11-12 (HIR-257); acting through a ticket:
decisions/2026-11-19-hir-261-caretaker-acts-through-a-ticket-no-server-credential.md.
"""

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median

from app import poll
from app.check import default_fetch_board
from app.discover import harvest, relevant_roles
from app.sources import Posting, registry

ROOT = Path(__file__).resolve().parent.parent
FEEDS_PATH = ROOT / "config" / "feeds.json"

EMPTY_DAYS = 3  # a board silent this long, after giving us postings, is dead
GONE_MARKERS = ("404", "410")  # an error naming one of these means the board no longer exists
FEED_LOW_SHARE = 0.5  # a feed under half its median is "far fewer than usual"
FEED_MIN_HISTORY = 5  # ...judged only once it has this many good runs to compare to
FEED_HISTORY_DAYS = 14
CITY_DROP_SHARE = 0.3  # a city losing more than 30% of its open jobs overnight
CITY_MIN_JOBS = 20  # ...from at least this many; small cities wobble
# The backup runs at 03:30 Berlin and this check at 10:00: a healthy morning sees a backup
# about 6.5 hours old, one missed night about 30.5 (HIR-114).
BACKUP_STALE_HOURS = 26
# VM health thresholds (HIR-1264): warn before disk fills up or memory pressure triggers OOM kills.
DISK_USED_WARN_PCT = 80.0
MEM_AVAIL_WARN_PCT = 15.0
MEM_AVAIL_WARN_MB = 150.0
DAILY_CAP_EUR = 0.50  # model calls plus searches, per day (HIR-257)
SEARCH_EUR = 0.005  # one Brave search: $5 per 1,000 (app/sources/brave.py), rounded up
MAX_CANDIDATES = 5  # boards fetched per moved-board search
# Where a moved board is looked for: one search per hosted board service, at the main
# address the one list of sources gives it. Also the list of what `apply` may pause or move.
BOARD_DOMAINS = registry.BOARD_MAIN_SITE
# The only actions there are. Anything else is refused by `apply`, which is how "never
# deletes, never adds a board, never turns on a city" stays true as code grows.
ACTIONS = ("none", "report", "pause", "unpause", "switch", "rerun_collection")


class Refused(RuntimeError):
    """The caretaker was asked to do something on its never-does list."""


@dataclass(frozen=True)
class FeedRun:
    """What one poll got from one feed."""

    label: str  # poll's label: greenhouse:doctolib, arbeitnow, ...
    kind: str  # registry kind: board / feed / search
    ok: bool  # False when the fetch raised
    seen: int = 0
    error: str | None = None
    fields: frozenset[str] = frozenset()  # Posting fields non-empty on at least one posting
    day: str = ""  # YYYY-MM-DD


@dataclass
class Finding:
    subject: str  # feed label, "collection", or "city:<name>"
    finding: str  # what is wrong, one word
    action: str  # one of ACTIONS
    detail: str  # one plain sentence for the weekly summary
    data: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.action not in ACTIONS:
            raise Refused(f"unknown caretaker action {self.action!r}")


# --- reading what the poll got ----------------------------------------------------------


def posting_fields(postings: list[Posting]) -> frozenset[str]:
    """The optional Posting fields that at least one posting filled (the poll records the
    same list in feed_run). A field that was there last week and is gone today means the
    source changed its shape under the adapter."""
    return frozenset(poll.posting_fields(postings))


def _days_before(day: str, n: int) -> str:
    return (date.fromisoformat(day) - timedelta(days=n)).isoformat()


def is_gone(error: str | None) -> bool:
    """The board answered 404 or 410. A crash while storing what it returned is not that,
    whatever its message happens to contain (HIR-1084)."""
    if error and error.startswith(poll.STORING_FAILED):
        return False
    return bool(error) and any(re.search(rf"\b{m}\b", error) for m in GONE_MARKERS)


# --- spend -------------------------------------------------------------------------------


@dataclass
class Budget:
    """Daily spend, checked before anything that costs money. `spent` starts at what earlier
    runs the same day already spent, so two runs cannot each spend the whole cap."""

    spent: float = 0.0
    cap: float = DAILY_CAP_EUR
    hit: bool = False

    def take(self, eur: float) -> bool:
        if self.spent + eur > self.cap + 1e-9:
            self.hit = True
            return False
        self.spent += eur
        return True


# --- the moved-board search --------------------------------------------------------------


def _squash(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# The endings a board or employer name may add to the company's name and still be that
# company: a legal form, a plain word like "careers", or a number (HIR-860). Any other
# extra text makes it another company: "dawinlabs" is not Awin, "nicehash" is not NiCE,
# "solarisunits" is not Solaris. Matched on names squashed to lowercase letters and digits.
_PLAIN_ENDING = re.compile(
    r"(?:gmbh|ag|se|inc|ltd|llc|bv|sa|sas|hq|group|ai|io|jobs|careers|global)?\d*"
)


# A board name shorter than this (squashed) never proves on its own whose board it is.
MIN_TOKEN_PROOF = 4


def _names(want: str, name: str | None) -> bool:
    """`name` names the company `want` (both squashed): equal, or one is the other plus a
    plain ending. Never 'appears somewhere inside', which matched other companies."""
    have = _squash(name)
    if not want or not have:
        return False
    short, long_ = sorted((want, have), key=len)
    return long_.startswith(short) and bool(_PLAIN_ENDING.fullmatch(long_[len(short) :]))


def same_company(company: str, token: str, employers: list[str | None]) -> bool:
    """A found board is this company's when its token names it, or the employer its jobs
    give names it — and never when its jobs give an employer and none of them names it
    (HIR-860). `employers` is each posting's company as the board itself reports it (empty
    for boards that do not say). `company` is the name already in feeds.json, so a match
    can only ever point at a company we track."""
    want = _squash(company)
    if not want:
        return False
    named = [e for e in employers if _squash(e)]
    if named:
        return any(_names(want, e) for e in named)
    # HIR-1188: a board name this short ("web", "x") is too common a word to prove it is
    # ours — "web" plus the ending "ai" read as webAI's. It needs its jobs to name us.
    if len(_squash(token)) < MIN_TOKEN_PROOF:
        return False
    return _names(want, token)


def _employers(postings: list[Posting]) -> list[str]:
    """The distinct employer names a board's jobs give, in first-seen order."""
    return list(dict.fromkeys(p.company for p in postings if _squash(p.company)))


class SearchStopped(RuntimeError):
    """The daily budget ran out before every search for a moved board ran (HIR-1088)."""


class NoSearchKey(RuntimeError):
    """There is no search key, so no search for a moved board can run (HIR-1188). Raised
    in place of a search result, so the board is reported as not searched, never paused."""


def no_search():
    raise NoSearchKey("there is no search key on the server")


@dataclass
class Move:
    board: tuple[str, str]
    relevant: int
    company: str  # the tracked company's name the new board was matched against
    employers: list[str] = field(default_factory=list)  # the employers its jobs name


def find_moved_board(
    feed: dict, search, budget: Budget, known: set, rejected: set, fetch_board=default_fetch_board
) -> Move | None:
    """search(query) -> list[url]. One search per board service for the company's name;
    each new board found is fetched and accepted only when it is the same company and has
    a posting the poll would keep. Stops searching when the budget says no.

    A search that raises does not throw away what the others found (HIR-902): the rest
    still run and their boards are looked at. Only when no board is accepted is the first
    failure raised, so the board is reported as not searched rather than paused.

    "Found nothing" is returned (None) only when every search ran and every candidate
    answered (HIR-1088): a search the budget stopped raises SearchStopped, and a candidate
    that failed for any reason but being gone (a timeout, a 5xx) is a failure like a
    failed search, so the board is looked at again tomorrow instead of paused."""
    company = feed.get("company") or feed.get("token")
    old = (feed["type"], feed["token"].lower())
    urls = []
    failures: list[Exception] = []
    for domain in BOARD_DOMAINS.values():
        if not budget.take(SEARCH_EUR):
            failures.insert(0, SearchStopped("the daily spending cap stopped the search"))
            break
        try:
            urls += search(f'site:{domain} "{company}"')
        except Exception as e:  # kept, and raised below if nothing is found
            failures.append(e)
    boards, _ = harvest(urls)
    best = None
    for board in [b for b in boards if b != old and b not in known and b not in rejected][
        :MAX_CANDIDATES
    ]:
        try:
            postings = fetch_board(*board)
        except Exception as e:
            if not is_gone(f"{type(e).__name__}: {e}"):  # HIR-1088: retried tomorrow
                failures.append(e)
            continue  # a gone (404/410) candidate is just not the answer
        n = len(relevant_roles(postings))
        employers = _employers(postings)
        if n and same_company(company, board[1], employers) and (best is None or n > best.relevant):
            best = Move(board, n, company, employers)
    if best is None and failures:
        raise failures[0]
    return best


# --- judging -----------------------------------------------------------------------------


def judge_board(
    feed: dict,
    run: FeedRun,
    history: list[FeedRun],
    known_postings: int,
    last_seen: str | None,
    find_move,
) -> list[Finding]:
    """One company board. `known_postings` and `last_seen` come from job_source (what this
    board gave us before, and when we last saw any of it); `find_move()` runs the search."""
    out = []
    label, day = run.label, run.day
    if run.error and run.error.startswith(poll.STORING_FAILED):
        # HIR-1188: the board answered and our code failed to store what it gave. That is
        # our fault, never the board's: report it, and never search for a new board or
        # pause this one, however many days it lasts.
        err = run.error[len(poll.STORING_FAILED) :]
        return [
            Finding(
                label,
                "store_failed",
                "report",
                f"{label} answered with {run.seen} postings, but storing them crashed on "
                f"our side ({err}); the board is fine, the storing code needs fixing.",
                {"error": run.error, "seen": run.seen},
            )
        ]
    silent = (not run.ok) or run.seen == 0
    dead = (
        silent
        and known_postings > 0
        and last_seen is not None
        and last_seen[:10] <= _days_before(day, EMPTY_DAYS)
    )
    gone = not run.ok and is_gone(run.error)
    if gone or dead:
        why = (
            f"answers {run.error}"
            if gone
            else f"has returned nothing we keep since {last_seen[:10]}"
        )
        try:
            move = find_move()
        except Exception as e:  # HIR-859: one failed search must not stop the morning
            err = f"{type(e).__name__}: {str(e)[:120]}"
            out.append(
                Finding(
                    label,
                    "search_failed",
                    "report",
                    f"{label} {why}; the search for its new board failed ({err}), "
                    "so it is looked at again tomorrow.",
                    {"error": err},
                )
            )
            return out
        if move:
            new = f"{move.board[0]}:{move.board[1]}"
            out.append(
                Finding(
                    label,
                    "board_moved",
                    "switch",
                    f"{label} {why}; the company's board is now {new} "
                    f"({move.relevant} postings we would keep), so switch to it.",
                    {
                        "to": list(move.board),
                        "relevant": move.relevant,
                        "company": move.company,
                        "employers": move.employers,
                    },
                )
            )
        elif dead:
            out.append(
                Finding(
                    label,
                    "board_dead",
                    "pause",
                    f"{label} {why}, and no new board was found, so pause it.",
                    {"last_seen": last_seen},
                )
            )
        else:
            out.append(
                Finding(
                    label,
                    "board_gone",
                    "report",
                    f"{label} {why} and no new board was found yet; it is paused "
                    f"if this lasts {EMPTY_DAYS} days.",
                    {"error": run.error},
                )
            )
        return out
    if not run.ok:
        out.append(
            Finding(
                label,
                "board_error",
                "report",
                f"{label} failed: {run.error}.",
                {"error": run.error},
            )
        )
        return out
    out += judge_shape(run, history)
    return out


def judge_shape(run: FeedRun, history: list[FeedRun]) -> list[Finding]:
    """Fields every posting used to carry somewhere this week and none carries today."""
    if not run.ok or run.seen == 0:
        return []
    week = _days_before(run.day, 7)
    before = frozenset().union(
        *[h.fields for h in history if h.ok and h.seen and week <= h.day < run.day]
    )
    missing = sorted(before - run.fields)
    if not missing:
        return []
    return [
        Finding(
            run.label,
            "shape_changed",
            "report",
            f"{run.label} stopped sending {', '.join(missing)}; its adapter may need a look.",
            {"missing": missing},
        )
    ]


def judge_feed(run: FeedRun, history: list[FeedRun]) -> list[Finding]:
    """A country-wide feed or search: an error, or far fewer postings than its usual."""
    if not run.ok:
        return [
            Finding(
                run.label,
                "feed_error",
                "report",
                f"{run.label} failed: {run.error}.",
                {"error": run.error},
            )
        ]
    since = _days_before(run.day, FEED_HISTORY_DAYS)
    past = [h.seen for h in history if h.ok and since <= h.day < run.day]
    out = judge_shape(run, history)
    if len(past) >= FEED_MIN_HISTORY:
        usual = median(past)
        if run.seen < FEED_LOW_SHARE * usual:
            out.append(
                Finding(
                    run.label,
                    "feed_low",
                    "report",
                    f"{run.label} returned {run.seen} postings; it usually returns about "
                    f"{usual:g}.",
                    {"seen": run.seen, "usual": usual},
                )
            )
    return out


def judge_collection(day: str, runs: list[FeedRun]) -> list[Finding]:
    """Did today's poll run, and did anything succeed. Either failure: re-run it once."""
    today = [r for r in runs if r.day == day]
    if not today:
        return [
            Finding(
                "collection",
                "collection_missing",
                "rerun_collection",
                f"The {day} collection did not run; re-run it once.",
            )
        ]
    if not any(r.ok for r in today):
        return [
            Finding(
                "collection",
                "collection_failed",
                "rerun_collection",
                f"Every source failed in the {day} collection; re-run it once.",
                {"feeds": len(today)},
            )
        ]
    return []


def judge_pending(pending: int) -> list[Finding]:
    """Jobs still waiting for the model after the poll: a re-read that stopped half way."""
    if pending <= 0:
        return []
    return [
        Finding(
            "collection",
            "extraction_unfinished",
            "report",
            f"{pending} jobs are still waiting to be read by the model after the collection.",
            {"pending": pending},
        )
    ]


def judge_cities(today: dict[str, int], yesterday: dict[str, int] | None) -> list[Finding]:
    out = []
    for city, before in sorted((yesterday or {}).items()):
        now = today.get(city, 0)
        if before >= CITY_MIN_JOBS and now < (1 - CITY_DROP_SHARE) * before:
            out.append(
                Finding(
                    f"city:{city}",
                    "city_drop",
                    "report",
                    f"{city} fell from {before} to {now} open jobs overnight.",
                    {"before": before, "now": now},
                )
            )
    return out


def judge_backup(stamp: str | None, now: datetime) -> list[Finding]:
    """The nightly backup, from the time its last successful run wrote (HIR-114). A failed
    run and a run that never happened both leave the time where it was, so one check
    catches both. `stamp` is the file's text, None when there is no file."""
    try:
        at = datetime.strptime((stamp or "").strip(), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return [
            Finding(
                "backup",
                "backup_stale",
                "report",
                "No successful database backup is recorded on the server, so there may be "
                "no copy to restore from.",
                {"last_ok": None},
            )
        ]
    hours = (now - at).total_seconds() / 3600
    if hours <= BACKUP_STALE_HOURS:
        return []
    return [
        Finding(
            "backup",
            "backup_stale",
            "report",
            f"The last successful database backup was {hours:.0f} hours ago ({at:%Y-%m-%d %H:%M} UTC); "
            "the nightly backup has failed or not run since.",
            {"last_ok": stamp.strip(), "hours": round(hours, 1)},
        )
    ]


@dataclass(frozen=True)
class ServerHealth:
    """Snapshot of the server's local disk, memory, and recent OOM kills (HIR-1264)."""

    disk_used_pct: float | None = None
    disk_free_gb: float | None = None
    mem_total_mb: float | None = None
    mem_avail_mb: float | None = None
    oom_kills_24h: int = 0


def judge_server_health(health: ServerHealth | None) -> list[Finding]:
    """Judge VM disk usage, available memory, and recent OOM kills (HIR-1264).
    Pure function: callers read the host's metrics and pass them in."""
    if health is None:
        return []
    out: list[Finding] = []
    if health.disk_used_pct is not None and health.disk_used_pct >= DISK_USED_WARN_PCT:
        free_note = (
            f" ({health.disk_free_gb:.1f} GB free)" if health.disk_free_gb is not None else ""
        )
        out.append(
            Finding(
                "server",
                "disk_full",
                "report",
                f"Server disk usage is at {health.disk_used_pct:.0f}%{free_note}; "
                f"above the {DISK_USED_WARN_PCT:.0f}% warning threshold.",
                {
                    "disk_used_pct": round(health.disk_used_pct, 1),
                    "disk_free_gb": round(health.disk_free_gb, 2)
                    if health.disk_free_gb is not None
                    else None,
                },
            )
        )
    if (
        health.mem_total_mb is not None
        and health.mem_total_mb > 0
        and health.mem_avail_mb is not None
    ):
        avail_pct = 100.0 * health.mem_avail_mb / health.mem_total_mb
        if avail_pct <= MEM_AVAIL_WARN_PCT or health.mem_avail_mb <= MEM_AVAIL_WARN_MB:
            out.append(
                Finding(
                    "server",
                    "memory_low",
                    "report",
                    f"Server available memory is low: {health.mem_avail_mb:.0f} MB free of "
                    f"{health.mem_total_mb:.0f} MB ({avail_pct:.0f}%).",
                    {
                        "mem_avail_mb": round(health.mem_avail_mb, 1),
                        "mem_total_mb": round(health.mem_total_mb, 1),
                        "mem_avail_pct": round(avail_pct, 1),
                    },
                )
            )
    if health.oom_kills_24h > 0:
        noun = "process was" if health.oom_kills_24h == 1 else "processes were"
        out.append(
            Finding(
                "server",
                "oom_kill",
                "report",
                f"The kernel OOM killer terminated {health.oom_kills_24h} {noun} in the last 24 hours.",
                {"oom_kills_24h": int(health.oom_kills_24h)},
            )
        )
    return out


# MCP health thresholds (HIR-1271).
MCP_REFUSAL_PCT = 25.0
MCP_REFUSAL_MIN_CALLS = 10
MCP_BENCH_SLOW_MS = 500.0
MCP_TICKET_FINDINGS = ("mcp_regression", "mcp_bench_changed", "mcp_bench_slow")


def judge_mcp_health(summary, tools, benchmark, before_after) -> list[Finding]:
    """Judge daily MCP telemetry: crashes, refusal spikes, release regressions, and robot
    benchmark count shifts or latency breaches (HIR-1271). Pure function over mcp_telemetry
    dataclasses."""
    out: list[Finding] = []
    if summary is not None and summary.crashed > 0:
        noun = "crash" if summary.crashed == 1 else "crashes"
        out.append(
            Finding(
                "mcp",
                "mcp_crash",
                "report",
                f"MCP had {summary.crashed} runtime {noun} in the last 24 hours.",
                {"crashed": summary.crashed},
            )
        )
    for t in tools or ():
        if t.tool == "(unknown tool)":
            continue
        if t.calls >= MCP_REFUSAL_MIN_CALLS and t.refused_pct >= MCP_REFUSAL_PCT:
            out.append(
                Finding(
                    f"mcp:{t.tool}",
                    "mcp_refusal_spike",
                    "report",
                    f"MCP tool {t.tool} refused {t.refused_pct:.1f}% of {t.calls} calls in the last 24 hours.",
                    {"tool": t.tool, "calls": t.calls, "refused_pct": t.refused_pct},
                )
            )
    if before_after is not None and before_after.before and before_after.after:
        for item in before_after.tools:
            if item.enough and item.worse:
                out.append(
                    Finding(
                        f"mcp:{item.tool}",
                        "mcp_regression",
                        "report",
                        f"MCP tool {item.tool} got worse on release {before_after.after} vs "
                        f"{before_after.before}: {', '.join(item.worse)}.",
                        {
                            "tool": item.tool,
                            "before": before_after.before,
                            "after": before_after.after,
                            "worse": list(item.worse),
                        },
                    )
                )
    if benchmark is not None and benchmark.releases:
        latest = benchmark.releases[-1]
        for tool, cells in sorted(benchmark.tools.items()):
            cell = cells.get(latest)
            if cell is None:
                continue
            if cell.changed:
                out.append(
                    Finding(
                        f"mcp:{tool}",
                        "mcp_bench_changed",
                        "report",
                        f"MCP robot benchmark count changed for {tool} on release {latest} "
                        f"with no poll in between ({cell.result_count} results).",
                        {"tool": tool, "release": latest, "result_count": cell.result_count},
                    )
                )
            if cell.p50_ms > MCP_BENCH_SLOW_MS:
                out.append(
                    Finding(
                        f"mcp:{tool}",
                        "mcp_bench_slow",
                        "report",
                        f"MCP robot benchmark median latency for {tool} is {cell.p50_ms:,.0f} ms "
                        f"(budget {MCP_BENCH_SLOW_MS:,.0f} ms) on release {latest}.",
                        {"tool": tool, "release": latest, "p50_ms": round(cell.p50_ms, 1)},
                    )
                )
    return out


def mcp_ticket_text(findings: list[dict], day: str) -> tuple[str, str]:
    """Title and Markdown body for the caretaker's MCP health ticket (HIR-1271)."""
    title = f"Caretaker: MCP health issues for {day}"
    lines = [
        "The morning MCP telemetry check flagged the following issues:\n",
        *[f"- {r['detail']}" for r in findings],
        "\nInspect `/admin/mcp` for per-tool breakdowns, retry loops, and release diffs.",
    ]
    return title, "\n".join(lines) + "\n"


def recheck_paused(feed: dict, postings: list[Posting] | None, error: str | None) -> list[Finding]:
    """A board the caretaker paused, re-fetched on its weekly check."""
    label = f"{feed['type']}:{feed['token']}"
    if postings is not None and (n := len(relevant_roles(postings))):
        return [
            Finding(
                label,
                "board_back",
                "unpause",
                f"{label} has {n} postings we would keep again, so switch it back on.",
                {"relevant": n},
            )
        ]
    why = error or "still nothing we would keep"
    return [Finding(label, "still_paused", "none", f"{label} stays paused: {why}.")]


def is_recheck_day(day: str, paused_since: str) -> bool:
    """Weekly: the same weekday as the pause, from a week after it."""
    gap = (date.fromisoformat(day) - date.fromisoformat(paused_since)).days
    return gap >= 7 and gap % 7 == 0


# --- acting: the only writes, all to config/feeds.json ----------------------------------


def _label(f: dict) -> str:
    return f"{f['type']}:{f['token']}" if f.get("token") else f["type"]


def apply(doc: dict, finding: Finding, day: str) -> dict:
    """The feeds.json document with `finding`'s action applied. Never adds or removes an
    entry; touches only the one board the finding is about; refuses a switch to another
    company or onto a board already listed, and refuses to switch on a board a person
    disabled."""
    feeds = [dict(f) for f in doc["feeds"]]
    matches = [f for f in feeds if _label(f) == finding.subject]
    if finding.action in ("none", "report", "rerun_collection"):
        return {**doc, "feeds": feeds}
    if len(matches) != 1:
        raise Refused(f"{finding.subject!r} is not exactly one entry in feeds.json")
    f = matches[0]
    if f["type"] not in BOARD_DOMAINS:
        raise Refused(f"{finding.subject} is not a company board; only boards are paused or moved")
    if finding.action == "pause":
        f["enabled"] = False
        f["paused"] = {"since": day, "reason": finding.detail}
    elif finding.action == "unpause":
        if "paused" not in f:
            raise Refused(
                f"{finding.subject} was disabled by a person, not paused by the caretaker"
            )
        f["enabled"] = True
        del f["paused"]
    elif finding.action == "switch":
        source, token = finding.data["to"]
        if (source, token.lower()) in {(g["type"], g.get("token", "").lower()) for g in feeds}:
            raise Refused(f"{source}:{token} is already in feeds.json")
        # Checked against the entry's own name, never against the finding's "company",
        # which is that same name copied in and so could never refuse (HIR-860).
        ours = f.get("company") or f["token"]
        if not same_company(ours, token, finding.data.get("employers") or []):
            raise Refused(f"{source}:{token} does not name {ours}")
        f["moved_from"] = finding.subject
        f["type"], f["token"] = source, token
        f.pop("paused", None)
        f["enabled"] = True
    return {**doc, "feeds": feeds}


def write_feeds(doc: dict, path: Path = FEEDS_PATH, allowed: Path = FEEDS_PATH) -> None:
    """The caretaker's one file write. `path` must be the feeds file (or, in a test or a dry
    run on a copy, a file with that same name outside the repo) — never the extractor, the
    skill list, a migration, or a rule file."""
    path = Path(path).resolve()
    if path.name != allowed.name:
        raise Refused(f"the caretaker writes only {allowed.name}, not {path}")
    if path.is_relative_to(ROOT) and path != allowed.resolve():
        raise Refused(f"the caretaker writes only {allowed}, not {path}")
    from app.discover import _write_one_per_line

    _write_one_per_line(path, doc, "feeds")


# --- the day's fixes as a ticket, and back (HIR-261) --------------------------------------

FIXES = ("switch", "pause", "unpause", "rerun_collection")
# The fixes that edit the list of job sources, so they travel as a ticket and are made in
# a pull request. Re-running the collection is the one fix made on the server itself.
FEED_FIXES = ("switch", "pause", "unpause")
FIXES_KEY = "caretaker_fixes"
APPLY_COMMAND = "uv run python -m app caretaker apply-fixes"
NO_SPEND_LINE = "Model-call spend: none. Changes only the list of job sources (config/feeds.json)."
_JSON_BLOCK = re.compile(r"```json\s*\n(.*?)\n```", re.S)


def fix_ticket_title(day: str) -> str:
    return f"Caretaker: job-source fixes for {day}"


def fix_ticket_text(rows: list[dict], day: str) -> tuple[str, str]:
    """(title, body) of the ticket that carries `day`'s fixes to a pull request. `rows` are
    logged findings (dicts with day + Finding fields). The body is one plain line per fix,
    then a collapsed block for the agent that picks the ticket up: the exact fixes as JSON
    and the one command that makes them. `fixes_from_text` reads that block back."""
    fixes = [
        {k: r[k] for k in ("subject", "finding", "action", "detail", "data", "day")} for r in rows
    ]
    if bad := [f["action"] for f in fixes if f["action"] not in FEED_FIXES]:
        raise Refused(f"a fix ticket carries only {', '.join(FEED_FIXES)}, not {bad[0]!r}")
    n = len(fixes)
    body = [
        f"The morning check of the job sources on {day} found "
        f"{n} fix{'es' if n != 1 else ''} to make to the list of job sources:",
        "",
    ]
    body += [f"- {f['detail']}" for f in fixes]
    body += [
        "",
        NO_SPEND_LINE,
        "",
        "**Done when:** a pull request that changes only the list of job sources makes "
        "exactly these fixes.",
        "",
        "+++ Agent notes",
        "",
        "Save this ticket's text to a file and run, from the repository root:",
        "",
        f"    {APPLY_COMMAND} <that file>",
        "",
        "It edits config/feeds.json and nothing else, or refuses and writes nothing "
        "when a fix no longer fits the file (already made, or the entry changed). "
        "Commit that one file and open the pull request.",
        "",
        "```json",
        json.dumps({FIXES_KEY: fixes}, indent=2, ensure_ascii=False),
        "```",
        "",
        "+++",
    ]
    return fix_ticket_title(day), "\n".join(body) + "\n"


def _fix_rows(text: str) -> list[dict]:
    """The fixes a ticket's text carries, checked: exactly one block, and nothing in it but
    edits of the list of job sources."""
    blocks = []
    for raw in _JSON_BLOCK.findall(text):
        try:
            doc = json.loads(raw)
        except ValueError:
            continue
        if isinstance(doc, dict) and FIXES_KEY in doc:
            blocks.append(doc[FIXES_KEY])
    if len(blocks) != 1:
        raise Refused(f"expected one block of caretaker fixes in the text, found {len(blocks)}")
    rows = blocks[0]
    if not isinstance(rows, list) or not rows:
        raise Refused("the block of caretaker fixes is empty")
    for r in rows:
        if not isinstance(r, dict) or r.get("action") not in FEED_FIXES:
            raise Refused(
                f"a fix ticket carries only {', '.join(FEED_FIXES)}, not "
                f"{r.get('action') if isinstance(r, dict) else r!r}"
            )
        try:
            date.fromisoformat(r["day"])
            Finding(r["subject"], r["finding"], r["action"], r["detail"], r.get("data") or {})
        except (KeyError, TypeError, ValueError) as e:
            raise Refused(f"a caretaker fix is not readable: {type(e).__name__}: {e}") from e
    return rows


def _as_finding(r: dict) -> Finding:
    return Finding(r["subject"], r["finding"], r["action"], r["detail"], r.get("data") or {})


def fixes_from_text(text: str) -> list[Finding]:
    """The findings a fix ticket carries, rebuilt from its text."""
    return [_as_finding(r) for r in _fix_rows(text)]


def apply_fixes(doc: dict, text: str) -> dict:
    """The feeds.json document with every fix in a ticket's text applied, each with the day
    it was found. All or nothing: one fix `apply` refuses and nothing is returned."""
    for r in _fix_rows(text):
        try:
            doc = apply(doc, _as_finding(r), r["day"])
        except (KeyError, TypeError, ValueError) as e:  # a switch with no readable target
            raise Refused(
                f"the fix for {r['subject']} is not readable: {type(e).__name__}: {e}"
            ) from e
    return doc


# --- reporting ---------------------------------------------------------------------------

# What reaches Chandler before Monday (HIR-257): the collection down two days running, the
# spend cap hit, one model run that cost more than app/run_cost.py's alert (HIR-449),
# no successful database backup for over a day (HIR-114), VM disk/memory/OOM alerts (HIR-1264),
# and MCP runtime crashes or high refusal spikes (HIR-1271).
URGENT = (
    "spend_cap",
    "run_over_cost",
    "backup_stale",
    "disk_full",
    "memory_low",
    "oom_kill",
    "mcp_crash",
    "mcp_refusal_spike",
)


def spend_findings(budget: Budget) -> list[Finding]:
    if not budget.hit:
        return []
    return [
        Finding(
            "caretaker",
            "spend_cap",
            "report",
            f"The caretaker reached its €{budget.cap:.2f} daily spending cap and stopped "
            "searching for moved boards until tomorrow.",
            {"spent": round(budget.spent, 4)},
        )
    ]


def urgent(today: list[Finding], yesterday: list[Finding]) -> list[str]:
    out = [f.detail for f in today if f.finding in URGENT]
    down = ("collection_missing", "collection_failed")
    if any(f.finding in down for f in today) and any(f.finding in down for f in yesterday):
        out.append("The job collection has failed two days running.")
    return out


def weekly_summary(rows: list[dict], start: str, end: str, acting: bool) -> str:
    """Markdown for the Monday post. `rows` are logged findings (dicts with day + Finding
    fields), oldest first; each subject is reported once, by its latest finding. A failed
    search does not replace a fix or pause filed earlier (HIR-902): there is still nothing
    for Chandler to do. `rows` may start before `start` (HIR-1088): those earlier rows
    only let a fix filed the week before hide this week's failed search, and are never
    listed themselves."""
    latest: dict[str, dict] = {}
    held: dict[str, dict] = {}  # failed searches a filed fix keeps out of "needs you"
    for r in rows:
        before = latest.get(r["subject"])
        if (
            r["finding"] == "search_failed"
            and before is not None
            and before["action"] in ("switch", "pause")
        ):
            held[r["subject"]] = r
            continue
        if r["action"] != "none" or before is None:
            latest[r["subject"]] = r
            held.pop(r["subject"], None)
    latest = {k: r for k, r in latest.items() if r["day"] >= start}
    # HIR-1188: a failed search held back by a fix filed before this week is still listed,
    # outside "needs you", so a week with failed searches never reads as all clear.
    held_over = [r for k, r in held.items() if r["day"] >= start and k not in latest]
    # Acting (HIR-261): a failed collection is re-run on the spot; an edit of the list of
    # job sources is filed as a ticket and made by the pull request that follows.
    fixed_title, paused_title = (
        ("What it fixed or filed to fix", "What it filed to pause")
        if acting
        else ("What it would have fixed", "What it would have paused")
    )
    broke = [r for r in latest.values() if r["action"] == "report"]
    fixed = [r for r in latest.values() if r["action"] in ("switch", "unpause", "rerun_collection")]
    paused = [r for r in latest.values() if r["action"] == "pause"]
    lines = [
        f"# Caretaker: {start} to {end}"
        + ("" if acting else " (report-only: nothing was changed)"),
        "",
    ]
    if not (broke or fixed or paused or held_over):
        return "\n".join(lines + ["Every source worked all week."])
    for title, group in (
        (fixed_title, fixed),
        (paused_title, paused),
        ("What broke and needs you", broke),
    ):
        if group:
            lines += [f"## {title}", ""] + [f"- {r['day']}: {r['detail']}" for r in group] + [""]
    if held_over:
        lines += ["## Searches that failed (nothing to do: a fix was filed earlier)", ""] + [
            f"- {r['day']}: the search for {r['subject']}'s new board failed; the fix or "
            "pause filed for it before this week still stands."
            for r in held_over
        ]
    return "\n".join(lines).rstrip() + "\n"


def as_row(f: Finding, day: str, mode: str, done: bool) -> dict:
    return {"day": day, "mode": mode, "done": done, **asdict(f)}


def append_to_linear_document(doc_id: str, row: str, marker: str, key: str, post_json) -> bool:
    """Add `row` as the last line of one Linear document, unless a line already starts
    with `marker` (HIR-505). Returns whether it added it. What is already in the document
    is sent back unchanged, so nothing above the new row is rewritten. post_json is
    injected so tests never reach Linear, as in post_to_linear."""
    headers = {"Authorization": key, "Content-Type": "application/json"}
    r = post_json(
        "https://api.linear.app/graphql",
        {
            "query": "query($id: String!) { document(id: $id) { content } }",
            "variables": {"id": doc_id},
        },
        headers,
    )
    doc = (r.get("data") or {}).get("document")
    if doc is None:
        raise RuntimeError(f"Linear has no document {doc_id}: {json.dumps(r)[:300]}")
    content = doc.get("content") or ""
    if any(line.startswith(marker) for line in content.splitlines()):
        return False
    q = (
        "mutation($id: String!, $input: DocumentUpdateInput!) "
        "{ documentUpdate(id: $id, input: $input) { success } }"
    )
    r = post_json(
        "https://api.linear.app/graphql",
        {
            "query": q,
            "variables": {
                "id": doc_id,
                "input": {"content": content.rstrip("\n") + "\n" + row + "\n"},
            },
        },
        headers,
    )
    if not ((r.get("data") or {}).get("documentUpdate") or {}).get("success"):
        raise RuntimeError(f"Linear refused the document update: {json.dumps(r)[:300]}")
    return True


def post_to_linear(title: str, body: str, key: str, team_id: str, post_json) -> str:
    """Create one Linear issue; returns its identifier. post_json(url, payload, headers) is
    injected so tests never reach Linear."""
    q = (
        "mutation($input: IssueCreateInput!) { issueCreate(input: $input) "
        "{ success issue { identifier } } }"
    )
    payload = {
        "query": q,
        "variables": {"input": {"teamId": team_id, "title": title, "description": body}},
    }
    r = post_json(
        "https://api.linear.app/graphql",
        payload,
        {"Authorization": key, "Content-Type": "application/json"},
    )
    created = (r.get("data") or {}).get("issueCreate") or {}
    if not created.get("success"):
        raise RuntimeError(f"Linear refused the issue: {json.dumps(r)[:300]}")
    return created["issue"]["identifier"]
