"""The daily poll: fetch every enabled feed, ingest, then extract skills for new jobs.

Does: read config/feeds.json, call each adapter, hand postings to ingest, and run
extract_pending. Feeds that fail are logged and skipped so one bad source doesn't block
the rest. Each feed's result (worked or not, how many postings, which fields they carried)
is also kept in `feed_run`, which the morning caretaker reads (HIR-257).

With a region (`--region europe|us`, HIR-369) it fetches only that region's feeds
(`feed_regions`): the VM runs Europe at 07:00 Berlin and the US at 07:00 New York.

Does NOT: schedule itself (the systemd timers on the VM / `python -m app poll` do), or
retry a failed feed within a run.

Invariant: safe to run twice in a row — the second run finds everything still-listed and
nothing pending.
"""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app import error_reports, full_text, geo
from app.ingest import Report, StoredJobs, ingest

_DEFAULT_INGEST = ingest
from app.sources import jsearch, registry

ROOT = Path(__file__).resolve().parent.parent
FEEDS_PATH = ROOT / "config" / "feeds.json"


def load_feeds(path: Path = FEEDS_PATH) -> list[dict]:
    return [f for f in json.loads(path.read_text())["feeds"] if f.get("enabled", True)]


def fetch_feed(feed: dict) -> list:
    """Dispatch one feeds.json entry to its adapter. Which types exist and how each is
    fetched lives in the source registry (app/sources/registry.py), not here."""
    return registry.fetch(feed)


def feed_label(feed: dict) -> str:
    """`ashby:jupus`, `startup_jobs:AI engineer`, `arbeitnow` — what poll logs and `--only` matches."""
    key = feed.get("token") or feed.get("search")
    return feed["type"] + (f":{key}" if key else "")


def select_feeds(feeds: list[dict], only: list[str]) -> list[dict]:
    """Pure: the feeds whose label is in `only` (all of them when `only` is empty).
    An unknown label is an error, not a silent no-op poll."""
    if not only:
        return feeds
    unknown = set(only) - {feed_label(f) for f in feeds}
    if unknown:
        raise ValueError(f"no enabled feed labelled {sorted(unknown)}")
    return [f for f in feeds if feed_label(f) in only]


# Sources that only ever list jobs in Germany, whatever their search says (HIR-369).
GERMAN_SOURCES = ("arbeitsagentur", "arbeitnow")


def feed_regions(feed: dict) -> tuple[str, ...]:
    """Pure: which regional collections fetch this feed (HIR-369, DECISIONS 2026-11-19).

    A search naming a tracked city belongs to that city's region; one naming no city goes
    by its country (`us` → US, any other → Europe); the German sources are Europe. A
    company board can list jobs anywhere, so it is in both, as is anything not otherwise
    placed: a feed fetched twice costs a still-listed bump, a feed in neither is lost."""
    if feed["type"] in registry.BOARD_SOURCES:
        return geo.REGIONS
    if feed["type"] in GERMAN_SOURCES:
        return (geo.EUROPE,)
    city = geo.city_of(" ".join(str(feed.get(k) or "") for k in ("search", "where")))
    if city in geo.REGION_OF:
        return (geo.REGION_OF[city],)
    country = (feed.get("country") or "").lower()
    if country:
        return (geo.US,) if country == "us" else (geo.EUROPE,)
    return geo.REGIONS


def select_region(feeds: list[dict], region: str | None) -> list[dict]:
    """Pure: the feeds `region`'s collection fetches (all of them when `region` is None)."""
    if region is None:
        return feeds
    if region not in geo.REGIONS:
        raise ValueError(f"unknown region {region!r}; one of {', '.join(geo.REGIONS)}")
    return [f for f in feeds if region in feed_regions(f)]


def region_line(region: str, feeds: list[dict]) -> str:
    """The first line of a regional poll's log: the cities it covers and what it fetches."""
    shared = sum(1 for f in feeds if len(feed_regions(f)) > 1)
    return (
        f"region {region}: covers {', '.join(geo.region_places(region))}; "
        f"{len(feeds)} feeds, {shared} of them also fetched by the other region's run (company boards)"
    )


# Posting fields an adapter fills when the source gives them. One that was there last week
# and is missing today means the source changed its shape under the adapter (HIR-257).
OPTIONAL_FIELDS = ("company", "location_raw", "posted_at", "url")


def posting_fields(postings: list) -> list[str]:
    """Pure: the optional fields at least one posting filled, in OPTIONAL_FIELDS order."""
    return [f for f in OPTIONAL_FIELDS if any(getattr(p, f, None) for p in postings)]


def record_run(
    conn: sqlite3.Connection,
    feed: dict,
    postings: list | None,
    error: str | None = None,
    day: str | None = None,
) -> None:
    """Keep one feed's result in feed_run. `postings` is None when the fetch raised. With
    an `error` and postings, the fetch worked and storing them failed (HIR-1084): the run is
    failed, and `seen` is what was fetched."""
    source = registry.BY_NAME.get(feed["type"])
    conn.execute(
        "INSERT INTO feed_run (day, label, kind, ok, seen, error, fields) VALUES (?,?,?,?,?,?,?)",
        (
            day or datetime.now(timezone.utc).date().isoformat(),
            feed_label(feed),
            source.kind if source else "unknown",
            int(postings is not None and error is None),
            len(postings or []),
            error,
            json.dumps(posting_fields(postings or [])),
        ),
    )
    conn.commit()


STORING_FAILED = "storing: "  # starts a feed_run error from storing, not fetching (HIR-1084)


def board_history(conn: sqlite3.Connection, feed: dict) -> tuple[int, str | None]:
    """How many job_source rows this company-board feed produced, and when any of them was
    last seen. (0, None) for search feeds and boards that never gave us anything.

    A row counts when it carries this board (stored since HIR-858) or, for rows stored
    before that and not seen since, when its link names the board. The link alone missed
    every board whose links point to the company's own careers site (Databricks)."""
    token = feed.get("token")
    if not token:
        return 0, None
    row = conn.execute(
        "SELECT count(*), max(last_seen) FROM job_source"
        " WHERE source=? AND (lower(board)=lower(?) OR url LIKE ?)",
        (feed["type"], token, f"%/{token}/%"),
    ).fetchone()
    return (int(row[0]), row[1]) if row else (0, None)


def _known_postings(conn: sqlite3.Connection, feed: dict) -> int:
    """How many job_source rows this company-board feed produced before. 0 for search feeds.

    A board that once yielded postings and now yields none is almost never an empty board;
    it is usually the page format changing under the adapter (JOIN did this in October 2026),
    which the adapter reports as "no jobs" rather than an error."""
    return board_history(conn, feed)[0]


def jsearch_requests(conn: sqlite3.Connection, month: str) -> int:
    """JSearch requests spent in `month` (YYYY-MM, UTC): the polls' own and the searches for
    full posting texts (HIR-667), which share one cap."""
    return jsearch_polls(conn, month) + full_text.requests_made(month)


def full_text_allowance(conn: sqlite3.Connection, month: str) -> int:
    """How many full-text searches `month` still allows, a month of polls set aside."""
    feeds = sum(f["type"] == jsearch.SOURCE for f in load_feeds())
    return full_text.allowance(jsearch_polls(conn, month), feeds, month)


def jsearch_polls(conn: sqlite3.Connection, month: str) -> int:
    """The polls' JSearch requests in `month`: one per recorded JSearch feed run,
    failed runs included since a failed call may still have been billed. Every JSearch feed
    asks for one page; a feed with `num_pages` above 1 would be undercounted (HIR-352)."""
    row = conn.execute(
        "SELECT count(*) FROM feed_run WHERE label LIKE 'jsearch:%' AND day LIKE ?", (f"{month}-%",)
    ).fetchone()
    return int(row[0])


def poll_feeds(
    conn: sqlite3.Connection,
    feeds: list[dict],
    fetch=fetch_feed,
    log=print,
    jsearch_cap: int = jsearch.MONTHLY_CAP,
) -> Report:
    """Fetch and ingest each feed. JSearch feeds are skipped, not fetched, once this month's
    JSearch requests reach `jsearch_cap`: past the plan's limit every request is billed, so
    the searches stop until the month turns while every other feed carries on (HIR-352)."""
    total = Report()
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    jobs = StoredJobs(conn)
    for feed in feeds:
        label = feed_label(feed)
        if feed["type"] == jsearch.SOURCE and jsearch_requests(conn, month) >= jsearch_cap:
            log(f"{label}: SKIPPED, this month's JSearch requests reached the cap of {jsearch_cap}")
            continue
        try:
            postings = fetch(feed)
        except Exception as e:
            log(f"{label}: FAILED {type(e).__name__}: {str(e)[:200]}")
            record_run(conn, feed, None, f"{type(e).__name__}: {str(e)[:200]}")
            continue
        try:
            r = (
                ingest(conn, postings, jobs=jobs)
                if ingest is _DEFAULT_INGEST
                else ingest(conn, postings)
            )
        except Exception as e:
            # HIR-838: one posting the code cannot read costs this feed's run, not every
            # feed after it. Each posting is stored in its own transaction, so the postings
            # before it are kept. HIR-1084: the crash is still reported, and the feed's run
            # is recorded as failed so the morning check sees it (feed_run rows cannot be
            # changed once written, so the run is recorded after storing, not before).
            error = f"{type(e).__name__}: {str(e)[:200]}"
            log(f"{label}: INGEST FAILED {error}")
            conn.rollback()  # nothing the crash left half-written is kept by the next commit
            record_run(conn, feed, postings, STORING_FAILED + error)
            error_reports.report(e, f"poll: storing {label}", echo=False)
            continue
        record_run(conn, feed, postings)
        log(f"{label}: {r.line()}")
        if r.seen == 0 and (known := _known_postings(conn, feed)):
            log(
                f"{label}: WARNING seen=0 but {known} postings from this board are already in the "
                f"database; the board may have changed its page format (adapter needs checking)"
            )
        for k in (
            "seen",
            "still_listed",
            "merged",
            "reposts",
            "new",
            "skipped_title",
            "skipped_city",
            "skipped_company",
            "skipped_agency",
            "skipped_unreadable",
            "skipped_blocked",
            "skipped_track_place",
            "skipped_sales",
        ):
            setattr(total, k, getattr(total, k) + getattr(r, k))
        total.new_job_ids += r.new_job_ids
    return total
