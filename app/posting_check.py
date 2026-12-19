"""The daily check of each open job's posting link (HIR-739).

Does: once a day, after the morning poll, open the posting link of every open job first
seen more than CHECK_AFTER_DAYS days ago, and record in `posting_check` (migration 045)
what the page said. A link whose site answers "not found" or "gone" (GONE_STATUSES), or
whose page loads and says the posting is over (ENDED_WORDING, per job site), is dead: the
open rule (app/queries.py `open_clause`) then counts the job closed until a source lists
it again. The link opened is the one the job list's Apply button goes to (app/queries.py
`apply_url`, HIR-843): a link a complete feed or company board lists first, then the most
recently seen. A job such a source listed in the last day is not visited at all: that
source just said the posting is live, and an old job-board copy's dead link must not close
it (HIR-843).

Why: a job known only from a search source stays open 30 days after its last sighting,
because those sources stop re-finding a live posting at a fixed age (decisions/
2026-12-01-hir-533-search-and-manual-jobs-open-30-days.md). Job 912 (xHeron on StepStone)
was second in the Berlin list days after StepStone took it down.

Polite by construction: one visit per job per day (a job checked in the last
RECHECK_AFTER_HOURS hours is skipped), a normal browser's identity, PAUSE_S seconds between
visits, and a site that refuses REFUSALS_TO_STOP visits in a row (REFUSED_STATUSES) is left
alone for the rest of the run.

Does NOT: close a job on a refusal, an error or a timeout (those are 'refused' / 'unclear'
and leave the verdict as it was); change or remove a row of `job`; call a model.
"""

import http.client
import sqlite3
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from app.queries import FEED_SOURCES, apply_url, open_clause

CHECK_AFTER_DAYS = 7
RECHECK_AFTER_HOURS = 20
# A job a complete feed or company board listed this recently is not visited (HIR-843): the
# polls run daily (boards twice), so this is "listed in its latest poll".
LISTED_WITHIN_HOURS = 24
PAUSE_S = 1.0
TIMEOUT_S = 20
MAX_BYTES = 2_000_000
REFUSALS_TO_STOP = 3

GONE_STATUSES = frozenset({404, 410})
REFUSED_STATUSES = frozenset({401, 403, 429})

# What a job site's page says when it still loads but the posting is over, per site: a
# part of the site's host name -> phrases, compared lowercased against the page. Collected
# from real dead links only; a site not listed here is judged by its status code alone.
ENDED_WORDING: dict[str, tuple[str, ...]] = {
    # Job 912, 2026-12-10: the page loads normally and says this.
    "stepstone.": ("this job posting is no longer available",),
}

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,de;q=0.8",
}

OUTCOMES = ("live", "gone", "ended", "refused", "unclear")
DEAD = frozenset({"gone", "ended"})


@dataclass(frozen=True)
class Page:
    """What a visit got back: the status code and the page text (empty for an error page)."""

    status: int
    text: str = ""


# A fetcher takes a link and returns a Page, or raises OSError (no answer, a timeout),
# http.client.HTTPException (a broken answer) or ValueError (a link it cannot open).
Fetcher = Callable[[str], Page]


def _decode(body: bytes, headers) -> str:
    """The page as text, in the character set it names, or as UTF-8 when it names none or
    one Python cannot decode text with: an unknown name such as "utf8mb4", or a codec that
    is not a text encoding such as "hex" or "base64". Either stopped the whole run every
    day (HIR-844)."""
    name = headers.get_content_charset() or "utf-8"
    try:
        return body.decode(name, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def fetch(url: str) -> Page:
    """Open `url` as a browser would; an HTTP error status comes back as a Page."""
    req = urllib.request.Request(url, headers=BROWSER_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            body = r.read(MAX_BYTES)
            return Page(r.status, _decode(body, r.headers))
    except urllib.error.HTTPError as e:
        return Page(e.code)


def site(url: str) -> str:
    """The link's host, without a leading www.: how the report groups jobs by job site."""
    host = (urlparse(url).hostname or "").lower()
    return host.removeprefix("www.")


def verdict(url: str, page: Page) -> tuple[str, str]:
    """(outcome, detail) for one visit's answer. Pure."""
    if page.status in GONE_STATUSES:
        return "gone", f"status {page.status}"
    if page.status in REFUSED_STATUSES:
        return "refused", f"status {page.status}"
    if not 200 <= page.status < 300:
        return "unclear", f"status {page.status}"
    host = site(url)
    phrases_for_host = [phrases for part, phrases in ENDED_WORDING.items() if part in host]
    if phrases_for_host:
        text = page.text.lower()
        for phrases in phrases_for_host:
            for phrase in phrases:
                if phrase in text:
                    return "ended", phrase
    return "live", f"status {page.status}"


def _hours_ago(now: str, hours: float) -> str:
    t = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (t - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def due(conn: sqlite3.Connection, now: str) -> list[tuple[int, str]]:
    """(job id, link) for every open job first seen more than CHECK_AFTER_DAYS days before
    `now` that has a link and was not checked in the last RECHECK_AFTER_HOURS hours, by id.
    Not a job a complete feed or company board listed in the last LISTED_WITHIN_HOURS
    (HIR-843): that source lists every live posting, so it just said the job is live, and it
    closes the job itself once it stops listing it. The link is the job's Apply link
    (app/queries.py `apply_url`)."""
    rule, params = open_clause(now)
    ids = [
        r[0]
        for r in conn.execute(
            f"""SELECT j.id FROM job j
                 WHERE {rule} AND j.first_seen < ?
                   AND NOT EXISTS (SELECT 1 FROM posting_check c
                                    WHERE c.job_id = j.id AND c.checked_at > ?)
                   AND NOT EXISTS (SELECT 1 FROM job_source s
                                    WHERE s.job_id = j.id AND s.source IN {FEED_SOURCES}
                                      AND s.last_seen >= ?)
                 ORDER BY j.id""",
            [
                *params,
                _hours_ago(now, CHECK_AFTER_DAYS * 24),
                _hours_ago(now, RECHECK_AFTER_HOURS),
                _hours_ago(now, LISTED_WITHIN_HOURS),
            ],
        )
    ]
    if not ids:
        return []
    import json

    by_job: dict[int, list[dict]] = {jid: [] for jid in ids}
    for jid, source, url, first_seen, last_seen in conn.execute(
        "SELECT job_id, source, url, first_seen, last_seen FROM job_source"
        " WHERE job_id IN (SELECT value FROM json_each(?))"
        " ORDER BY job_id, first_seen, id",
        (json.dumps(ids),),
    ):
        by_job[jid].append(
            {"source": source, "url": url, "first_seen": first_seen, "last_seen": last_seen}
        )
    jobs = []
    for job_id in ids:
        url = apply_url(by_job[job_id])
        if url:
            jobs.append((job_id, url))
    return jobs


def record(
    conn: sqlite3.Connection, job_id: int, url: str, now: str, outcome: str, detail: str
) -> None:
    """Write one check's verdict over the job's last one. A dead link sets dead_at to now, a
    live one empties it, a refused or unclear visit leaves it as it was."""
    if outcome not in OUTCOMES:
        raise ValueError(f"unknown outcome {outcome!r}")
    dead = "excluded.checked_at" if outcome in DEAD else "NULL" if outcome == "live" else "dead_at"
    conn.execute(
        f"""INSERT INTO posting_check (job_id, url, checked_at, outcome, detail, dead_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (job_id) DO UPDATE SET
                url = excluded.url, checked_at = excluded.checked_at,
                outcome = excluded.outcome, detail = excluded.detail, dead_at = {dead}""",
        (job_id, url, now, outcome, detail, now if outcome in DEAD else None),
    )


@dataclass
class Run:
    """What one run did, per job site: outcome -> count, and the sites it stopped visiting."""

    by_site: dict[str, Counter] = field(default_factory=dict)
    stopped: list[str] = field(default_factory=list)

    def add(self, host: str, outcome: str) -> None:
        self.by_site.setdefault(host, Counter())[outcome] += 1

    def closed(self) -> int:
        return sum(c[o] for c in self.by_site.values() for o in DEAD)


def run(
    conn: sqlite3.Connection,
    now: str,
    fetcher: Fetcher = fetch,
    pause: Callable[[float], None] = time.sleep,
    limit: int | None = None,
) -> Run:
    """Check every due job's link once, committing results in batches (and at the end),
    and return the tally."""
    result = Run()
    refusals: Counter = Counter()
    jobs = due(conn, now)
    if limit is not None:
        jobs = jobs[:limit]
    pending: list[tuple[int, str, str, str]] = []
    batch_size = 25

    def _flush() -> None:
        if not pending:
            return
        with conn:
            for jid, u, out, det in pending:
                record(conn, jid, u, now, out, det)
        pending.clear()

    try:
        for n, (job_id, url) in enumerate(jobs):
            host = site(url)
            if host in result.stopped:
                result.add(host, "skipped")
                continue
            if n:
                pause(PAUSE_S)
            try:
                outcome, detail = verdict(url, fetcher(url))
            except (
                OSError,
                ValueError,
                http.client.HTTPException,
            ) as e:  # no answer, a timeout, a bad link
                outcome, detail = "unclear", f"{type(e).__name__}: {e}"[:300]
            pending.append((job_id, url, outcome, detail))
            if len(pending) >= batch_size:
                _flush()
            result.add(host, outcome)
            refusals[host] = refusals[host] + 1 if outcome == "refused" else 0
            if refusals[host] >= REFUSALS_TO_STOP:
                result.stopped.append(host)
    finally:
        _flush()
    return result


def report_lines(result: Run) -> list[str]:
    """The run's summary for the journal: per job site, how many were checked, closed and
    not judged, busiest site first."""
    lines = [f"posting check: {result.closed()} job(s) closed for a dead link"]
    for host, counts in sorted(result.by_site.items(), key=lambda kv: -sum(kv[1].values())):
        parts = ", ".join(f"{o} {counts[o]}" for o in (*OUTCOMES, "skipped") if counts[o])
        lines.append(f"  {host or '(no host)'}: {parts}")
    for host in result.stopped:
        lines.append(f"  stopped visiting {host}: it refused {REFUSALS_TO_STOP} visits in a row")
    return lines
