"""Save the jobs the inbox scan found in Chandler's job-alert emails as checks (HIR-509).

The scan (.claude/skills/inbox-scan) reads the LinkedIn and Indeed alert emails, looks each
relevant job up on the board, and has a second agent check the result. This module is the
step after that: it saves one check per job into the same log `/check-url` writes
(`url_check`), marked as the inbox's (HIR-505), so the weekly hit rate counts it without
anyone fetching a company link.

Does:
  - `alert_url`: the one address a job from an alert is saved under — its LinkedIn job page
    or its Indeed `viewjob` page, built from the job ID alone, so the same job from two
    emails is the same check;
  - `parse`: turn the scan's records (JSON) into rows, refusing the whole batch when one
    record is malformed;
  - `save`: store the rows a check of that address does not already hold, in one
    transaction. A hit is "a feed already had it" with the board's job number as its
    detail; a miss carries one reason from app.check's fixed list.

Does NOT: fetch anything, look a job up (the scan did, on the live board), call a model, or
write a job. A job's board number is the server's, so it is kept in the detail, never in
`job_id`, which means this database's own jobs.

Invariants: `save` is idempotent: an address already in the log is never saved again, so a
second run over the same emails adds nothing, and a link Chandler checked by hand first
keeps his check. `alert_url` and `parse` are pure.
"""

import re
import sqlite3
from dataclasses import dataclass

from app import geo, misses
from app.check import ALREADY_HAD, LINKEDIN_ONLY, MISS_REASONS, OTHER, careers_system

SITE = "https://hiringradar.app"
SOURCES = ("linkedin", "indeed")
NO_COMPANY_LINK = "no company link found"
HIT, MISS = "hit", "miss"
_LINKEDIN_ID = re.compile(r"^\d{6,}$")
_INDEED_ID = re.compile(r"^[0-9a-f]{16}$")


class BadRecord(ValueError):
    """A record the scan sent that cannot be saved as it is."""


@dataclass(frozen=True)
class Row:
    url: str
    found_via: str
    verdict: str
    feed_had_it: int
    company: str
    city: str | None
    careers_system: str
    reason: str
    detail: str
    title: str


def alert_url(source: str, source_id: str) -> str:
    """The address a job from an alert is saved under. Pure."""
    if source == "linkedin":
        return f"https://www.linkedin.com/jobs/view/{source_id}/"
    return f"https://de.indeed.com/viewjob?jk={source_id}"


def board_link(job_id: int) -> str:
    return f"{SITE}/jobs/{job_id}"


def _row(rec: dict) -> Row:
    source, sid = rec.get("source"), str(rec.get("source_id") or "")
    if source not in SOURCES:
        raise BadRecord(f"source must be one of {SOURCES}: {rec}")
    if not (_LINKEDIN_ID if source == "linkedin" else _INDEED_ID).match(sid):
        raise BadRecord(f"not a {source} job ID: {sid!r}")
    company, title = (rec.get("company") or "").strip(), (rec.get("title") or "").strip()
    if not company or not title:
        raise BadRecord(f"company and title are required: {rec}")
    city = rec.get("city") or None
    if city is not None and city not in geo.ACTIVE_CITIES:
        raise BadRecord(f"city must be a place the board covers, or empty: {city!r}")
    url = alert_url(source, sid)
    result = rec.get("result")
    if result == HIT:
        job = rec.get("board_job_id")
        if not isinstance(job, int) or job <= 0:
            raise BadRecord(f"a hit needs the board's job number: {rec}")
        return Row(
            url,
            source,
            "found",
            1,
            company,
            city,
            careers_system(url),
            ALREADY_HAD,
            f"board job {job}",
            title,
        )
    if result != MISS:
        raise BadRecord(f"result must be '{HIT}' or '{MISS}': {rec}")
    if rec.get("no_company_link"):
        # The scan found no posting of the company's own: the job only exists on the job
        # site. On LinkedIn that is the fixed list's own reason; on Indeed it is "other".
        reason = LINKEDIN_ONLY if source == "linkedin" else OTHER
        return Row(
            url,
            source,
            "not_found",
            0,
            company,
            city,
            careers_system(url),
            reason,
            NO_COMPANY_LINK,
            title,
        )
    reason = rec.get("reason")
    if reason not in MISS_REASONS or reason == ALREADY_HAD:
        raise BadRecord(f"a miss needs a reason from the fixed list (not already_had): {rec}")
    return Row(
        url,
        source,
        "not_found",
        0,
        company,
        city,
        careers_system(url),
        reason,
        (rec.get("detail") or "").strip(),
        title,
    )


def parse(records: list) -> list[Row]:
    """All or nothing: one malformed record refuses the batch. Pure."""
    if not isinstance(records, list):
        raise BadRecord("the records must be a JSON list")
    rows = [_row(r if isinstance(r, dict) else {}) for r in records]
    return list({r.url: r for r in rows}.values())  # the same job twice in a batch is one check


def save(conn: sqlite3.Connection, rows: list[Row], now: str) -> tuple[int, int]:
    """Store each row whose address the log does not hold yet. (saved, already held)."""
    saved = 0
    try:
        for r in rows:
            if conn.execute("SELECT 1 FROM url_check WHERE url=?", (r.url,)).fetchone():
                continue
            conn.execute(
                "INSERT INTO url_check (url, checked_at, found_via, verdict, job_id, feed_had_it,"
                " diagnosis, company, city, careers_system, reason, reason_detail, check_source)"
                " VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, 'inbox')",
                (
                    r.url,
                    now,
                    r.found_via,
                    r.verdict,
                    r.feed_had_it,
                    misses.INBOX_PREFIX + r.title,
                    r.company,
                    r.city,
                    r.careers_system,
                    r.reason,
                    r.detail or None,
                ),
            )
            saved += 1
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return saved, len(rows) - saved
