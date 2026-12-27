"""Run stage 2 over stored jobs that have no skills yet, and persist the results.

Does: find jobs whose `extracted_version` is not the current one, extract, and write
skill_mention + proposed_skill rows and the job's seniority / German / degree, then stamp the job. One job per transaction.

Each run is also one LangSmith trace with a child per job, carrying that job's tokens,
cost and whether the evidence the model quoted was really in the posting (app/grounding.py,
app/langsmith_live.py, HIR-160). Tracing is off unless LANGSMITH_API_KEY is set, and a
LangSmith failure never fails a run.

A poll or a re-read (`extract_pending(..., batch=True)`) submits every pending job as one
Anthropic Message Batch, waits for it, and stores each result through the same validation
and storage as a direct call — half the price, and the request itself is unchanged
(HIR-222). Adding one job by hand never batches: a person is waiting for that one. A short
summary whose batch answer held no skills is asked the one follow-up question directly
(`extract.finish_reading`, HIR-920) before anything is stored; if that call fails, the job
stays unread.

Does NOT: fetch postings, dedup, or decide which taxonomy to use (passed in). The model
and the call that reaches it are passed in too, but both have a default — the real stage-2
call against the current model — because every caller outside the tests wants exactly that
(HIR-210).

Invariants: a job holds exactly one extraction (the latest; older rows are replaced on
re-extract) but every extraction also appends a permanent `extraction_log` row, which is
never replaced — the current answer is what the dashboard reads, the log is the record of
every reading we paid for (HIR-170); a job is processed once per extractor_version, including jobs with zero skills; a failed extraction leaves the job unstamped and no partial rows, and is reported,
not raised; re-running is safe. The grounding check is measured and never enforced: a
quote the extractor kept is stored whatever the check says, so the poll cannot come to a
different answer from the eval about the same posting. A read that comes back with nothing at all is counted on
the job (`blank_extractions`) and the posting is deleted on the second one — try twice,
then drop (HIR-172, Chandler's decision of 5 Nov). The two must be consecutive: storing a
successful extraction resets the count to 0 in the same transaction that stamps the job, so
a reading that worked clears the blank before it (HIR-199). Migration 015's comment says the
count is never reset and is wrong on that point; a committed migration is never edited, so
this docstring and the DECISIONS entry of 6 Nov are the current rule. A dropped posting's feed ids are remembered
in `dropped_posting`, so the feed that lists it again tomorrow does not get it stored and read
twice more (HIR-176); the memory is kept per extractor_version and every run forgets the rows of
another version, so a changed prompt, model or skill list gives the posting two fresh tries.
Every other failure is retried for ever,
since it says nothing about the posting. Only one extraction runs per database at a time: a second
run (a poll started while an add is extracting, say) skips instead of paying for the same jobs
twice, and its jobs stay pending for the next run. A version bump re-reads only jobs that were
open at some moment in the "What's rising" panel's two periods, the last 2 × RISING_DAYS
days (`reread_window_clause`, HIR-303): that is every open job and the recently closed
ones the panel still compares, so both periods carry the same reading. Jobs closed before
that keep the skills and version stamp of their day, and a repost seen again counts as open
and re-enters the queue (HIR-195). A job never read at all is read whatever its status — a first read is not a re-read.
A job whose place or track is set to read later (app/scope.py, HIR-396) is in no queue this
module builds on its own: not a poll's, not a re-read's, not the count a re-read is priced
from. It is read only when a caller names it (`job_ids`): `read-pending`'s one bulk read,
or a person adding that posting by hand.
"""

import contextlib
import fcntl
import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass, field

from app import langsmith_live, scope, seniority, targeted_reread
from app.db import LIVE_JOB, live_job_clause
from app.extract import (
    DEFAULT_MODEL,
    LONG_MAX_TOKENS,
    CutOffError,
    EmptyExtractionError,
    Extraction,
    ExtractionError,
    build_request,
    extract,
    extraction_from_message,
    extraction_input,
    extractor_version,
    finish_reading,
    make_client,
    wants_summary_read,
)
from app.grounding import grounding
from app.ingest import now_iso
from app.queries import RISING_DAYS, _days_ago, open_clause
from app.reread_cost import MODEL_PRICES_USD_PER_MTOK, BATCH_DISCOUNT, Tokens, USAGE_KEYS, price_eur
from app.taxonomy import Taxonomy

BLANK_READ_LIMIT = (
    2  # reads that come back with nothing at all before the posting is marked unreadable
)
UNREADABLE_MARK_CAP = 20  # max jobs marked unreadable / re-read-failed in one run (HIR-679)
ALL_BLANK_MIN = 3  # a run at least this big where no job yields a single skill is an outage, not sparse postings
BATCH_POLL_INTERVAL_S = 20  # how often a batch run checks whether the Batch API has finished


@dataclass
class ExtractReport:
    attempted: int = 0
    succeeded: int = 0
    failed: list[tuple[int, str]] = field(default_factory=list)
    mentions: int = 0
    proposed: int = 0
    skipped_busy: bool = False
    dropped: list[tuple[int, str]] = field(default_factory=list)
    marked_unreadable: list[tuple[int, str]] = field(default_factory=list)
    reread_failed: list[tuple[int, str]] = field(default_factory=list)
    stopped_marking: bool = False
    logged: int = 0
    reread_queued: int = 0  # stale-stamped jobs in this run's queue (open in the re-read window)
    carried_over: int = 0  # stale-stamped open jobs moved to the new stamp unread (HIR-224)
    skipped_closed: int = (
        0  # stale-stamped jobs left out: closed before the re-read window (HIR-195, HIR-303)
    )
    # What this run actually spent, in euros, on its successful readings — priced at the
    # Batch API's half rate for a batch run, the standard rate otherwise (HIR-222).
    cost_eur: float = 0.0
    # The provider's own token counts summed over the same readings, by how each kind is
    # billed, and the model they were read with: what app/run_cost.py records (HIR-449).
    tokens: Tokens = field(default_factory=Tokens)
    model: str = ""
    # Grounding over this run's quotes: how many snippets the model offered as evidence,
    # and how many were really in the posting (app/grounding.py). Counted, never acted on
    # — a quote the extractor kept is stored whatever this says (HIR-160).
    quotes: int = 0
    grounded: int = 0

    @property
    def grounding_failures(self) -> int:
        """Quotes this run could not find in the posting they came from. Above zero is the
        shape of a model inventing its evidence, which the skills themselves do not show."""
        return self.quotes - self.grounded

    @property
    def all_blank(self) -> bool:
        """True when a real run of ALL_BLANK_MIN+ jobs produced not one skill mention —
        the shape of a broken prompt, schema or model, never of real postings (HIR-193).
        Every caller should fail loudly on it, however its jobs were chosen: a hand-add of
        one job is below the threshold by construction (HIR-425)."""
        return not self.skipped_busy and self.attempted >= ALL_BLANK_MIN and self.mentions == 0

    def line(self) -> str:
        if self.skipped_busy:
            return "extract: skipped, another extraction is running on this database (jobs stay pending)"
        parts = [
            f"extracted={self.succeeded}/{self.attempted}",
            f"mentions={self.mentions}",
            f"proposed={self.proposed}",
            f"failed={len(self.failed)}",
            f"dropped={len(self.dropped)}",
        ]
        if self.marked_unreadable or self.reread_failed or self.stopped_marking:
            parts.append(f"unreadable={len(self.marked_unreadable)}")
            parts.append(f"reread_failed={len(self.reread_failed)}")
        if self.stopped_marking:
            parts.append(f"stopped_marking=cap({UNREADABLE_MARK_CAP})")
        return " ".join(parts)

    def log_line(self, unlogged: int) -> str:
        """The second line of the poll report (HIR-170 step 4): how much of the model's own
        output we kept this run, and how many stored extractions still have no record of the
        reading that produced them. `unlogged` only ever shrinks — it counts extractions made
        before this logging existed, which cannot be filled in without paying to read again."""
        return f"extraction log: logged={self.logged} missing={unlogged}"

    def cost_line(self) -> str | None:
        """What this run actually spent, measured from the readings' own token counts —
        None when nothing was read. Reflects the Batch API's half price for a poll or a
        re-read (HIR-222); add-by-link, which never batches, is priced at the standard rate."""
        if not self.succeeded:
            return None
        return f"cost: €{self.cost_eur:.2f} ({self.succeeded} reading{'' if self.succeeded == 1 else 's'})"

    def grounding_line(self) -> str | None:
        """The run's grounding, or None when there is nothing to say.

        Printed only when a quote went missing, so a clean run stays quiet and a model
        inventing evidence is not something you have to open LangSmith to notice
        (AGENTS.md "Reporting a run": silence on failures is not cleanliness)."""
        if not self.grounding_failures:
            return None
        return (
            f"grounding: {self.grounding_failures} of {self.quotes} quoted snippets were not in "
            f"the posting they came from — the model is inventing evidence on some jobs"
        )


@contextlib.contextmanager
def _extraction_lock(conn: sqlite3.Connection):
    """Yield True if this process holds the database's extraction lock, False if another does.

    A lock file next to the database file, held with flock, so it is released when the
    process exits even after a crash. In-memory databases have no file and are never locked."""
    path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    if not path:
        yield True
        return
    with open(path + ".extract.lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def held_clause() -> tuple[str, list]:
    """WHERE fragment (over alias j) selecting the jobs whose reading waits on purpose
    (HIR-396): a job on a read-later track, or one all of whose places read later.

    A job also posted for a read-now place is not held: it is shown in that place
    (HIR-395's rule for a job in a live and an incubating city), so it needs its skills.
    A job with no place at all is held only by its track. With nothing set to read later
    the fragment is false for every job."""
    tracks, places = scope.read_later_tracks(), scope.read_later_places()
    parts: list[str] = []
    params: list = []
    if tracks:
        parts.append(f"j.family IN ({','.join('?' * len(tracks))})")
        params += tracks
    if places:
        parts.append(
            "(EXISTS (SELECT 1 FROM job_place hp WHERE hp.job_id = j.id)"
            " AND NOT EXISTS (SELECT 1 FROM job_place hp WHERE hp.job_id = j.id"
            f" AND hp.place NOT IN ({','.join('?' * len(places))})))"
        )
        params += places
    if not parts:
        return "0", []
    return "(" + " OR ".join(parts) + ")", params


def reread_window_clause(now: str) -> tuple[str, list]:
    """WHERE fragment (over alias j) true for the jobs a version bump re-reads: open at any
    moment in the last 2 × RISING_DAYS days (HIR-303, Chandler 16 Nov).

    The "What's rising" panel compares the last RISING_DAYS days with the RISING_DAYS
    before, counting a job in a period when it was open at any moment in it
    (queries._open_during: the open rule asked as of the period's start). Asked as of the
    earlier period's start, the same rule gives every job either period counts, so after a
    change to how postings are read both periods hold the new reading and a rise on the
    panel is the market's, not ours. A superset of the jobs open now (HIR-195's set)."""
    return open_clause(_days_ago(now, 2 * RISING_DAYS))


def _pending_clause(
    version: str, now: str | None = None, include_held: bool = False
) -> tuple[str, list]:
    """WHERE fragment (over alias j) selecting the jobs that need an extraction at `version`.

    The one definition of the queue's membership, so a count of it and the queue itself can
    never disagree (HIR-221). Retired duplicate copies are never queued (HIR-678). Jobs held
    back by a read-later setting (`held_clause`) are left out unless `include_held`, which
    only a caller naming its jobs passes (HIR-396)."""
    open_sql, open_params = reread_window_clause(now or now_iso())
    sql = (
        f"{live_job_clause()}"
        f" AND (j.extracted_version IS NULL OR (j.extracted_version != ? AND {open_sql}))"
        " AND j.extracted_version IS NOT 'legacy'"
        " AND (j.unreadable_version IS NULL OR j.unreadable_version != ?)"
    )
    params = [version, *open_params, version]
    if scope.HIDDEN_FAMILIES:
        placeholders = ",".join("?" * len(scope.HIDDEN_FAMILIES))
        sql += f" AND (j.family IS NULL OR j.family NOT IN ({placeholders}))"
        params += list(scope.HIDDEN_FAMILIES)
    if not include_held:
        held_sql, held_params = held_clause()
        sql += f" AND NOT {held_sql}"
        params += held_params
    return sql, params


def held_count(conn: sqlite3.Connection, version: str, now: str | None = None) -> int:
    """How many jobs are waiting unread on purpose: in the queue but for a read-later
    setting (HIR-396). Counted apart from the queue, so a report can tell "not read yet,
    as asked" from "should have been read and was not"."""
    held_sql, held_params = held_clause()
    if not held_params:  # nothing is set to read later: no job can be held, so no query
        return 0
    where, params = _pending_clause(version, now, include_held=True)
    return conn.execute(
        f"SELECT count(*) FROM job j WHERE {where} AND {held_sql}", [*params, *held_params]
    ).fetchone()[0]


def held_line(conn: sqlite3.Connection, version: str, now: str | None = None) -> str | None:
    """The report's line for the jobs stored unread on purpose, or None when there are none."""
    n = held_count(conn, version, now)
    if not n:
        return None
    names = ", ".join((*scope.read_later_places(), *scope.read_later_tracks()))
    return (
        f"stored unread on purpose: {n} job{'' if n == 1 else 's'} (read later: {names});"
        f" `python -m app read-pending` reads them"
    )


def _pending_where(
    version: str,
    *,
    job_ids: list[int] | None,
    place: str | None,
    family: str | None,
    include_held: bool,
    stale_only: bool,
    now: str | None,
    first_reads_only: bool = False,
) -> tuple[str, list]:
    """`_pending_clause` narrowed by the filters `pending_jobs` and `pending_count` take."""
    where, params = _pending_clause(version, now, include_held)
    if stale_only:
        where += " AND j.extracted_version IS NOT NULL"
    if first_reads_only:
        where += " AND j.extracted_version IS NULL"
    if place is not None:
        where += " AND EXISTS (SELECT 1 FROM job_place pp WHERE pp.job_id = j.id AND pp.place = ?)"
        params.append(place)
    if family is not None:
        where += " AND j.family = ?"
        params.append(family)
    if job_ids is not None:
        where += f" AND j.id IN ({','.join('?' * len(job_ids))})"
        params += list(job_ids)
    return where, params


def pending_jobs(
    conn: sqlite3.Connection,
    version: str,
    *,
    job_ids: list[int] | None = None,
    place: str | None = None,
    family: str | None = None,
    include_held: bool = False,
    stale_only: bool = False,
    now: str | None = None,
    limit: int | None = None,
    queue_order: bool = False,
    first_reads_only: bool = False,
) -> list[sqlite3.Row]:
    """The jobs waiting for a reading at `version`: the one public way to ask (HIR-426).

    Every filter narrows the queue (`_pending_clause`, HIR-221): `job_ids` to those jobs,
    `place` to jobs placed there, `family` to one career track, `stale_only` to jobs read
    before (a re-read, not a first read), `first_reads_only` to jobs never read (HIR-576:
    a poll of one board must not pay to re-read the whole database after a version bump).
    `job_ids=None` means no narrowing; an empty list
    means no jobs, and returns [] without asking the database: a planner that priced zero
    jobs must never be handed the whole queue to read.

    Held jobs (a read-later setting, HIR-396) are left out unless `include_held`. Rows carry
    id, extracted_version, title, description_text and family, oldest first; `queue_order`
    gives the extraction order instead (never-read first, newest first, HIR-193)."""
    if job_ids is not None and not job_ids:
        return []
    where, params = _pending_where(
        version,
        job_ids=job_ids,
        place=place,
        family=family,
        include_held=include_held,
        stale_only=stale_only,
        now=now,
        first_reads_only=first_reads_only,
    )
    sql = (
        f"SELECT j.id, j.extracted_version, j.read_version, j.title, j.description_text, j.family"
        f" FROM job j WHERE {where}"
    )
    sql += (
        " ORDER BY (j.extracted_version IS NOT NULL), j.id DESC"
        if queue_order
        else " ORDER BY j.id"
    )
    if limit:
        sql += f" LIMIT {int(limit)}"
    return conn.execute(sql, params).fetchall()


def pending_count(
    conn: sqlite3.Connection,
    version: str,
    *,
    job_ids: list[int] | None = None,
    place: str | None = None,
    family: str | None = None,
    include_held: bool = False,
    stale_only: bool = False,
    now: str | None = None,
) -> int:
    """How many jobs `pending_jobs` would return with the same filters, without reading
    their text. Same definition, so a count and the read after it cannot disagree."""
    if job_ids is not None and not job_ids:
        return 0
    where, params = _pending_where(
        version,
        job_ids=job_ids,
        place=place,
        family=family,
        include_held=include_held,
        stale_only=stale_only,
        now=now,
    )
    return conn.execute(f"SELECT count(*) FROM job j WHERE {where}", params).fetchone()[0]


def pending_counts_by_place(
    conn: sqlite3.Connection,
    version: str,
    *,
    include_held: bool = False,
    now: str | None = None,
) -> dict[str, int]:
    """`pending_count` grouped by place in a single pass (HIR-1266). Same queue definition
    as `pending_count(..., place=p)` so the counts cannot disagree."""
    where, params = _pending_clause(version, now, include_held)
    rows = conn.execute(
        f"SELECT jp.place, count(*) FROM job j"
        f" JOIN job_place jp ON jp.job_id = j.id"
        f" WHERE {where} GROUP BY jp.place",
        params,
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def pending_counts_by_family(
    conn: sqlite3.Connection,
    version: str,
    *,
    include_held: bool = False,
    now: str | None = None,
) -> dict[str, int]:
    """`pending_count` grouped by career track in a single pass (HIR-1266). Same queue
    definition as `pending_count(..., family=f)` so the counts cannot disagree."""
    where, params = _pending_clause(version, now, include_held)
    rows = conn.execute(
        f"SELECT j.family, count(*) FROM job j"
        f" WHERE {where} AND j.family IS NOT NULL GROUP BY j.family",
        params,
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def jobs_needing_extraction(
    conn: sqlite3.Connection,
    version: str,
    limit: int | None = None,
    job_ids: list[int] | None = None,
    now: str | None = None,
    first_reads_only: bool = False,
) -> list[sqlite3.Row]:
    """The extraction queue, in the order it is read; `job_ids` narrows to those jobs (the
    add endpoints, a launch's first read, read-pending), and an empty list reads none (HIR-426).

    Jobs stamped 'legacy' are never re-extracted: they carry the old summary as text, not
    the posting, so a fresh extraction would be worse than the labels they have.

    A job never read at all is always in the queue, but a re-read (a job stamped with an
    older version) only while the job is open or was open in the last 2 × RISING_DAYS
    days (`reread_window_clause`, HIR-303): older closed jobs keep the skills of their day,
    and nothing reads them any more, so a version bump must not pay to re-read them (HIR-195).
    A repost the poll sees again gets its last_seen bumped by ingest, counts as open, and
    re-enters the queue on its own.

    A job held back by a read-later setting is left out of the queue, unless `job_ids`
    names it: the bulk read and a posting added by hand are both asked for (HIR-396).

    Jobs never read at all come before re-reads, newest first in both: after a version
    bump the queue holds the whole database, and this morning's postings must not sit
    blank on the dashboard for hours behind thousands of re-reads (HIR-193)."""
    return pending_jobs(
        conn,
        version,
        job_ids=job_ids,
        include_held=job_ids is not None,
        now=now,
        limit=limit,
        queue_order=True,
        first_reads_only=first_reads_only,
    )


def reread_queue_size(conn: sqlite3.Connection, now: str | None = None) -> int:
    """How many jobs an extractor change merged now would read, without reading their text.

    Counted against a version stamp no job can be carrying, which is what a bump does to
    every stamp at once: the answer is the never-read jobs plus the stale-stamped open ones,
    exactly the queue `jobs_needing_extraction` would build (HIR-221)."""
    return pending_count(conn, "(no version: every stamp is stale)", now=now)


def closed_reread_skips(
    conn: sqlite3.Connection, version: str, job_ids: list[int] | None = None, now: str | None = None
) -> int:
    """How many stale-stamped jobs the queue left out because they closed before the
    re-read window (HIR-195, HIR-303). An empty `job_ids` names no jobs: 0."""
    if job_ids is not None and not job_ids:
        return 0
    open_sql, open_params = reread_window_clause(now or now_iso())
    sql = (
        "SELECT count(*) FROM job j"
        f" WHERE {live_job_clause()}"
        " AND j.extracted_version IS NOT NULL AND j.extracted_version != ?"
        f" AND j.extracted_version != 'legacy' AND NOT {open_sql}"
    )
    params: list = [version, *open_params]
    if job_ids is not None:
        sql += f" AND id IN ({','.join('?' * len(job_ids))})"
        params += list(job_ids)
    return conn.execute(sql, params).fetchone()[0]


def _input_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _job_input_matches(conn: sqlite3.Connection, job_id: int, expected_hash: str) -> bool:
    cur = conn.execute("SELECT title, description_text FROM job WHERE id=?", (job_id,)).fetchone()
    return (
        cur is not None
        and _input_sha256(extraction_input(cur["title"], cur["description_text"])) == expected_hash
    )


def _count_blank_read(
    conn: sqlite3.Connection, job_id: int, expected_input_hash: str | None = None
) -> int | None:
    """Record one blank read of this job and return how many it has had in a row.

    `store_extraction` sets the count back to 0, so this is a run of consecutive blank reads,
    not a lifetime tally: a posting we once read successfully starts again from one (HIR-199).
    When `expected_input_hash` is given, returns None without incrementing if the job was
    deleted or its `extraction_input` hash no longer matches inside the transaction (HIR-897)."""
    with conn:
        if expected_input_hash is not None and not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if expected_input_hash is not None and not _job_input_matches(
            conn, job_id, expected_input_hash
        ):
            return None
        conn.execute(
            "UPDATE job SET blank_extractions = blank_extractions + 1 WHERE id = ?", (job_id,)
        )
        return conn.execute("SELECT blank_extractions FROM job WHERE id = ?", (job_id,)).fetchone()[
            0
        ]


def _record_blank_read(
    conn: sqlite3.Connection,
    job_id: int,
    version: str,
    expected_input_hash: str | None = None,
    *,
    allow_mark: bool = True,
) -> tuple[int, bool] | None:
    """Record one blank read and mark the job unreadable if it hit BLANK_READ_LIMIT, in one
    transaction (HIR-679: never deletes the job row).

    Returns (blanks, marked), or None without mutating anything if the job was deleted or
    (when `expected_input_hash` is given) its `extraction_input` hash no longer matches
    inside the transaction (HIR-897). When `allow_mark` is False (per-run cap hit), the
    blank read is counted without setting `unreadable_version`."""
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if expected_input_hash is not None and not _job_input_matches(
            conn, job_id, expected_input_hash
        ):
            return None
        if not allow_mark:
            cur = conn.execute(
                "SELECT blank_extractions FROM job WHERE id = ?", (job_id,)
            ).fetchone()
            if cur is None:
                return None
            if cur[0] >= BLANK_READ_LIMIT - 1:
                return cur[0] + 1, False
        conn.execute(
            "UPDATE job SET blank_extractions = blank_extractions + 1 WHERE id = ?", (job_id,)
        )
        row = conn.execute("SELECT blank_extractions FROM job WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        blanks = row[0]
        if blanks >= BLANK_READ_LIMIT and allow_mark:
            marked = _drop_job(conn, job_id, version, expected_input_hash=expected_input_hash)
            return blanks, marked
        return blanks, False


def _drop_job(
    conn: sqlite3.Connection,
    job_id: int,
    version: str,
    expected_input_hash: str | None = None,
) -> bool:
    """Mark a posting unreadable (or re-read failed) for `version` after BLANK_READ_LIMIT
    blank reads in a row, leaving the job row and all prior skills, places, and sources intact
    (HIR-679; supersedes the HIR-172 auto-delete rule).

    Does NOT write to `dropped_posting`: keeping the row and its `job_source` rows in place
    prevents feeds from re-inserting it while keeping `app.invariants.dropped_but_stored`
    clean. Resets `blank_extractions = 0` so a future extractor version gets two fresh tries.
    When `expected_input_hash` is given, returns False without updating if the job was
    removed, its `extraction_input` hash changed, or `blank_extractions` is below
    BLANK_READ_LIMIT (HIR-897)."""
    with contextlib.nullcontext() if conn.in_transaction else conn:
        if expected_input_hash is not None:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            if not _job_input_matches(conn, job_id, expected_input_hash):
                return False
            row = conn.execute(
                "SELECT blank_extractions FROM job WHERE id = ?", (job_id,)
            ).fetchone()
            if row is None or row["blank_extractions"] < BLANK_READ_LIMIT:
                return False
        cur = conn.execute(
            "UPDATE job SET unreadable_version = ?, blank_extractions = 0 WHERE id = ?",
            (version, job_id),
        )
        return cur.rowcount == 1


def forget_stale_drops(conn: sqlite3.Connection, version: str) -> int:
    """Forget the dropped postings that an older extractor read blank; returns how many.

    A posting the model could not read under one prompt, model or skill list may be
    readable under the next, which is exactly when a fresh try is wanted (HIR-176)."""
    with conn:
        return conn.execute(
            "DELETE FROM dropped_posting WHERE extractor_version != ?", (version,)
        ).rowcount


def _reject_fields(item) -> tuple[str | None, str | None]:
    if not isinstance(item, dict):
        return None, None
    sid, raw = item.get("skill_id"), item.get("raw_text")
    return (str(sid) if sid is not None else None), (str(raw) if raw is not None else None)


def log_extraction(
    conn: sqlite3.Connection, job_id: int, ex: Extraction, model: str, input_text: str
) -> None:
    """Append the permanent record of one reading. Must run inside the caller's transaction.

    Append-only on purpose: `skill_mention` keeps only the latest answer, so without this a
    re-extract would destroy the earlier one, and the model version that produced it may be
    retired by the time anyone wants it back (HIR-170). `input_sha256` is the hash of the exact
    text that was sent, which is what ties a logged answer to the posting it answers even after
    the posting itself is edited or deleted."""
    conn.execute(
        "INSERT INTO extraction_log"
        " (job_id, extractor_version, taxonomy_version, model, raw_output, usage, input_sha256)"
        " VALUES (?,?,?,?,?,?,?)",
        (
            job_id,
            ex.extractor_version,
            ex.taxonomy_version,
            model or ex.model,
            json.dumps(ex.raw_output, ensure_ascii=False, sort_keys=True, default=str),
            json.dumps(ex.usage, ensure_ascii=False, sort_keys=True, default=str),
            hashlib.sha256(input_text.encode()).hexdigest(),
        ),
    )


def unlogged_extractions(conn: sqlite3.Connection) -> int:
    """Stored extractions with no row recording the reading that produced them.

    Only extractions made before HIR-170 landed; it never grows during a run. Checked
    against `read_version`, the reading the job's skills came from: a carried-over job's
    extracted_version names a version that never read it (HIR-224)."""
    return conn.execute(
        "SELECT count(*) FROM job j WHERE j.read_version IS NOT NULL"
        " AND j.read_version != 'legacy'"
        " AND NOT EXISTS (SELECT 1 FROM extraction_log l WHERE l.job_id = j.id"
        "                 AND l.extractor_version = j.read_version)"
    ).fetchone()[0]


def store_extraction(
    conn: sqlite3.Connection,
    job_id: int,
    ex: Extraction,
    model: str = "",
    input_text: str | None = None,
    expected_input_hash: str | None = None,
) -> bool:
    """Write the job's current answer, and append the log row when the caller passed what it needs.

    `model` and `input_text` default to unset so the seed and legacy-import scripts, which
    build an Extraction by hand rather than from a model call, store an answer without
    claiming a reading that never happened. When `expected_input_hash` is given, returns False
    without writing anything if the job was deleted or its `extraction_input` hash no longer
    matches inside the transaction (HIR-897)."""
    with conn:
        if expected_input_hash is not None and not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        job = conn.execute(
            "SELECT title, description_text FROM job WHERE id=?", (job_id,)
        ).fetchone()
        if expected_input_hash is not None and (
            job is None
            or _input_sha256(extraction_input(job["title"], job["description_text"]))
            != expected_input_hash
        ):
            return False
        conn.execute(
            "DELETE FROM skill_mention WHERE job_id=?", (job_id,)
        )  # one current extraction per job
        conn.executemany(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text, alternative_group,"
            " taxonomy_version, extractor_version) VALUES (?,?,?,?,?,?,?)",
            [
                (
                    job_id,
                    m.skill_id,
                    m.requirement,
                    m.raw_text,
                    m.alternative_group,
                    ex.taxonomy_version,
                    ex.extractor_version,
                )
                for m in ex.mentions
            ],
        )
        conn.execute("DELETE FROM extraction_reject WHERE job_id=?", (job_id,))
        conn.executemany(
            "INSERT INTO extraction_reject (job_id, reason, skill_id, raw_text, item, extractor_version)"
            " VALUES (?,?,?,?,?,?)",
            [
                (
                    job_id,
                    r["reason"],
                    *_reject_fields(r["item"]),
                    json.dumps(r["item"], ensure_ascii=False, default=str),
                    ex.extractor_version,
                )
                for r in ex.rejected
            ],
        )
        conn.execute("DELETE FROM proposed_skill WHERE job_id=? AND status='pending'", (job_id,))
        # A label rejected once stays rejected: re-extraction must not re-queue it.
        rejected = {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT lower(label) FROM proposed_skill WHERE status='rejected'"
            )
        }
        conn.executemany(
            "INSERT INTO proposed_skill (job_id, label, raw_text) VALUES (?,?,?)",
            [(job_id, p.label, p.raw_text) for p in ex.proposed if p.label.lower() not in rejected],
        )
        sen, ger, deg, prod = ex.seniority, ex.german, ex.degree, ex.production
        # One seniority rule after the reader (HIR-537, app/seniority.py): the title's level,
        # a years range at its midpoint, "internal" is not "intern".
        sen_level, sen_basis, sen_signal = seniority.settle(
            job["title"] if job else None,
            sen.level,
            sen.basis,
            sen.signal,
            job["description_text"] if job else None,
        )
        conn.execute(
            # blank_extractions=0: the two blank reads that drop a posting must be two in a
            # row. A reading that worked proves the posting is readable, so the earlier blank
            # stops counting against it (HIR-199); without this, blank -> success -> blank
            # deleted a job whose skills were already on the dashboard.
            # read_version: this is a real reading, so the job's skills now come from it
            # (HIR-224; a carry-over moves extracted_version alone).
            "UPDATE job SET extracted_version=?, read_version=?, blank_extractions=0,"
            " unreadable_version=NULL,"
            " seniority=?, seniority_basis=?, seniority_signal=?,"
            " german=?, german_basis=?, german_signal=?,"
            " degree=?, degree_requirement=?, degree_or_equivalent=?, degree_signal=?,"
            " production=?, production_basis=?, production_signal=? WHERE id=?",
            (
                ex.extractor_version,
                ex.extractor_version,
                sen_level,
                sen_basis,
                sen_signal,
                ger.requirement,
                ger.basis,
                ger.signal,
                deg.level,
                deg.requirement,
                int(deg.or_equivalent),
                deg.signal,
                prod.requirement,
                prod.basis,
                prod.signal,
                job_id,
            ),
        )
        # Same transaction as the answer itself: an extraction that is stored but not logged,
        # or logged but not stored, is the one outcome this table exists to rule out.
        if input_text is not None:
            log_extraction(conn, job_id, ex, model, input_text)
    return True


def default_extract_fn(client=None):
    """The real stage-2 call, which is what every caller outside the tests wants.

    Every caller used to build this same one-line wrapper itself (HIR-210). The client is
    created on the first job rather than up front, so a process with no credentials can
    still reach this function without a job to read — which is what lets the API boot
    without them.
    """
    # Wrapped for tracing here, where every real stage-2 call goes through, so no caller
    # has to remember to do it and none can wrap twice (HIR-160). A no-op without a
    # LANGSMITH_API_KEY, which is how the tests and anyone without a key run.
    held = {"client": langsmith_live.wrap_client(client)}

    def call(text: str, tax: Taxonomy, model: str) -> Extraction:
        if held["client"] is None:
            held["client"] = langsmith_live.wrap_client(make_client())
        return extract(text, tax, held["client"], model)

    return call


class BatchGone(Exception):
    """Anthropic no longer knows this batch (a 404): its results are lost (HIR-577)."""


def default_batch_fn(client=None, poll_interval: float = BATCH_POLL_INTERVAL_S):
    """The real Batch API submission, which is what a poll or a re-read wants (HIR-222).

    `requests` is a list of `{"custom_id": str(job_id), "params": build_request(...)}`.
    Submits them as one Message Batch, blocks until the batch has finished (usually much
    sooner than its 24-hour window), and returns `{custom_id: result}` for every item —
    `result.type` is "succeeded", "errored", "canceled" or "expired". The client is
    created on the first call rather than up front, for the same reason as
    `default_extract_fn`: a process with no credentials can still reach this function
    without a batch to submit.

    `on_submit(batch_id)` is called the moment Anthropic accepts the batch, before the
    wait, so the caller can write the id down (HIR-577). `call.resume(batch_id, wait)`
    collects a batch an earlier run submitted: its results once it has ended, None while it
    is still processing and `wait` is False, `BatchGone` if Anthropic no longer knows it.
    """
    held = {"client": client}

    def _client():
        if held["client"] is None:
            held["client"] = make_client()
        return held["client"]

    def _until_ended(batch, wait: bool = True):
        while batch.processing_status != "ended":
            if not wait:
                return None
            time.sleep(poll_interval)
            batch = _client().messages.batches.retrieve(batch.id)
        return {
            item.custom_id: item.result for item in _client().messages.batches.results(batch.id)
        }

    def call(requests: list[dict], on_submit=None) -> dict:
        batch = _client().messages.batches.create(requests=requests)
        if on_submit is not None:
            on_submit(batch.id)
        return _until_ended(batch)

    def resume(batch_id: str, wait: bool = True) -> dict | None:
        import anthropic  # imported here so tests never need credentials

        try:
            return _until_ended(_client().messages.batches.retrieve(batch_id), wait)
        except anthropic.NotFoundError as e:
            raise BatchGone(batch_id) from e

    call.resume = resume
    call.long_read = default_long_read_fn(client)  # a cut-off answer is read again
    call.summary_read = default_summary_read_fn(client)  # a blank summary's second question
    return call


# --- batches written down, so a killed run's batch is collected, not paid twice (HIR-577) ---


def record_batch(
    conn: sqlite3.Connection,
    batch_id: str,
    version: str,
    job_ids: list[int],
    input_hashes: dict[int, str] | None = None,
    kind: str = "skills",
) -> None:
    """Write a just-submitted batch down, in its own transaction, before anything waits on it."""
    hashes_json = (
        json.dumps({str(k): v for k, v in input_hashes.items()})
        if input_hashes is not None
        else None
    )
    with conn:
        conn.execute(
            "INSERT INTO extraction_batch"
            " (batch_id, submitted_at, version, job_ids_json, input_hashes_json, kind)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (batch_id, now_iso(), version, json.dumps(list(job_ids)), hashes_json, kind),
        )


def close_batch(conn: sqlite3.Connection, batch_id: str, outcome: str) -> None:
    """Mark a batch collected: "applied", "gone" or "stale_version" (migration 037)."""
    with conn:
        conn.execute(
            "UPDATE extraction_batch SET applied_at = ?, outcome = ? WHERE batch_id = ?",
            (now_iso(), outcome, batch_id),
        )


def open_batches(conn: sqlite3.Connection, kind: str | None = "skills") -> list[sqlite3.Row]:
    """Batches submitted but not yet collected, oldest first."""
    if kind is None:
        return conn.execute(
            "SELECT batch_id, submitted_at, version, job_ids_json, input_hashes_json, kind"
            " FROM extraction_batch WHERE applied_at IS NULL ORDER BY submitted_at, batch_id"
        ).fetchall()
    return conn.execute(
        "SELECT batch_id, submitted_at, version, job_ids_json, input_hashes_json, kind"
        " FROM extraction_batch WHERE applied_at IS NULL AND kind = ? ORDER BY submitted_at, batch_id",
        (kind,),
    ).fetchall()


def open_batch_lines(conn: sqlite3.Connection) -> list[str]:
    """`python -m app batches`: one line per batch still to collect, for a person to look at."""
    rows = open_batches(conn, kind=None)
    if not rows:
        return ["no batches waiting to be collected"]
    return [
        f"{r['batch_id']}  [{r['kind']}]  submitted {r['submitted_at']}"
        f"  {len(json.loads(r['job_ids_json']))} jobs  version {r['version']}"
        for r in rows
    ]


def resume_open_batches(
    conn, tax, batch_fn, model, log, trace, report, wait: bool = True
) -> set[int]:
    """Collect every batch an earlier run submitted and never applied, before a new queue is
    built (HIR-577). An ended batch's results go through `_apply_job_result` exactly as a
    fresh batch's would, for the jobs that still need them: a run killed half-way through
    applying must not store or blank-count a job twice. A batch Anthropic no longer knows is
    closed as gone, and its jobs, still unread, are queued again as usual. A batch read with
    an older extractor version is closed unread: storing it would stamp an old reading with
    the new version. Returns the job ids of batches still processing (only when `wait` is
    False), which the new queue must leave out."""
    resume = getattr(batch_fn, "resume", None)
    version = extractor_version(tax, model)
    in_flight: set[int] = set()
    for b in open_batches(conn):
        batch_id, job_ids = b["batch_id"], json.loads(b["job_ids_json"])
        if resume is None:  # a stand-in with no way to look a batch up: leave its jobs alone
            in_flight.update(job_ids)
            continue
        if b["version"] != version:
            log(f"  batch {batch_id}: read with an older extractor version; closed unread")
            close_batch(conn, batch_id, "stale_version")
            continue
        try:
            results = resume(batch_id, wait)
        except BatchGone:
            log(
                f"  batch {batch_id}: Anthropic no longer has it; its {len(job_ids)} jobs go back in the queue"
            )
            close_batch(conn, batch_id, "gone")
            continue
        if results is None:
            log(f"  batch {batch_id}: still processing; its {len(job_ids)} jobs wait for it")
            in_flight.update(job_ids)
            continue
        rows = (
            conn.execute(
                "SELECT id, title, description_text, extracted_version, read_version FROM job"
                f" WHERE {LIVE_JOB} AND id IN ({','.join('?' * len(job_ids))})"
                " AND extracted_version IS NOT ? AND unreadable_version IS NOT ?",
                [*job_ids, version, version],
            ).fetchall()
            if job_ids
            else []
        )
        log(
            f"  batch {batch_id}: collecting {len(rows)} reading{'' if len(rows) == 1 else 's'} from an earlier run"
        )
        raw_hashes = b["input_hashes_json"]
        expected_hashes = (
            {int(k): v for k, v in json.loads(raw_hashes).items()}
            if raw_hashes is not None
            else None
        )
        _apply_batch_results(
            conn,
            rows,
            results,
            tax,
            model,
            trace,
            report,
            log,
            version,
            long_read_fn=getattr(batch_fn, "long_read", None),
            summary_read_fn=getattr(batch_fn, "summary_read", None),
            expected_hashes=expected_hashes,
        )
        close_batch(conn, batch_id, "applied")
    return in_flight


def default_long_read_fn(client=None):
    """The retry for a batch answer that was cut off: one direct call with more room."""
    held = {"client": langsmith_live.wrap_client(client)}

    def call(text: str, tax: Taxonomy, model: str) -> Extraction:
        if held["client"] is None:
            held["client"] = langsmith_live.wrap_client(make_client())
        return extract(text, tax, held["client"], model, max_tokens=LONG_MAX_TOKENS)

    return call


def default_summary_read_fn(client=None):
    """The second question for a short summary whose batch answer held no skills (HIR-920):
    one direct call. Its few tokens are added to the job's reading and priced with it at the
    batch rate, so the logged cost is short by a fraction of a cent per summary."""
    held = {"client": langsmith_live.wrap_client(client)}

    def call(reading, text: str, tax: Taxonomy, model: str) -> Extraction:
        if held["client"] is None:
            held["client"] = langsmith_live.wrap_client(make_client())
        return finish_reading(reading, text, tax, held["client"], model)

    return call


def _apply_batch_results(
    conn,
    rows,
    results,
    tax,
    model,
    trace,
    report,
    log,
    version,
    long_read_fn=None,
    summary_read_fn=None,
    expected_hashes: dict[int, str] | None = None,
) -> None:
    for row in rows:
        expected_hash = expected_hashes.get(row["id"]) if expected_hashes is not None else None
        if expected_hash is not None:
            cur = conn.execute(
                "SELECT title, description_text FROM job WHERE id=?", (row["id"],)
            ).fetchone()
            sent = (
                extraction_input(cur["title"], cur["description_text"]) if cur is not None else ""
            )
            if cur is None or _input_sha256(sent) != expected_hash:
                log(
                    f"  job {row['id']}: posting text changed since batch was sent;"
                    " skipping stale reading"
                )
                continue
        else:
            sent = extraction_input(row["title"], row["description_text"])
        report.attempted += 1
        ex_or_exc = _result_to_extraction(results.get(str(row["id"])), tax, sent, model)
        if isinstance(ex_or_exc, CutOffError) and long_read_fn is not None:
            log(f"  job {row['id']}: answer cut off; reading again with more room")
            try:
                ex_or_exc = long_read_fn(sent, tax, model)
            except Exception as e:  # the job stays pending, as before
                ex_or_exc = e
        elif summary_read_fn is not None and wants_summary_read(ex_or_exc, sent):
            try:
                ex_or_exc = summary_read_fn(ex_or_exc, sent, tax, model)
            except Exception as e:  # not stamped: it did not have its whole reading
                ex_or_exc = e
        _apply_job_result(
            conn,
            row,
            sent,
            ex_or_exc,
            model,
            trace,
            report,
            log,
            batch=True,
            version=version,
            expected_input_hash=expected_hash,
        )


def _batch_usage_metadata(usage: dict, model: str) -> dict:
    """LangSmith's own usage/cost shape (`langsmith.schemas.UsageMetadata`) for one batch
    reading, priced at the Batch API's half rate. The automatic Anthropic wrapper never
    sees a batch call (app/langsmith_live.py), so without this LangSmith prices the job at
    the standard rate, or shows no cost for it at all (HIR-222)."""
    usd_in, usd_out, usd_read, usd_write = MODEL_PRICES_USD_PER_MTOK.get(
        model, MODEL_PRICES_USD_PER_MTOK[DEFAULT_MODEL]
    )
    inp, out = usage.get("input_tokens") or 0, usage.get("output_tokens") or 0
    cread, cwrite = (
        usage.get("cache_read_input_tokens") or 0,
        usage.get("cache_creation_input_tokens") or 0,
    )
    input_cost = (inp * usd_in + cread * usd_read + cwrite * usd_write) / 1e6 * BATCH_DISCOUNT
    output_cost = out * usd_out / 1e6 * BATCH_DISCOUNT
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "total_tokens": inp + out + cread + cwrite,
        "input_cost": input_cost,
        "output_cost": output_cost,
        "total_cost": input_cost + output_cost,
    }


def _apply_job_result(
    conn,
    row,
    sent,
    ex_or_exc,
    model,
    trace,
    report,
    log,
    batch: bool = False,
    version: str = "",
    expected_input_hash: str | None = None,
) -> bool:
    """Apply one job's reading to the report and the database — success or failure,
    however the reading was obtained. Shared by the per-job loop and the batch loop so a
    reading taken one at a time or recovered from a batch is validated and stored under
    exactly the same rules: blank-read counting and drop-after-two, grounding, storage
    (HIR-222). `ex_or_exc` is an `Extraction` on success, or the exception that was raised
    reading it. `version` is the extractor version of this run, kept with a dropped
    posting so the drop is forgotten when the version changes (HIR-176). When
    `expected_input_hash` is given, returns False without mutating the job or report if
    the job's `extraction_input` hash changed since the reading was sent (HIR-897).
    """
    with trace.job(row["id"], row["title"], sent) as span:
        if isinstance(ex_or_exc, BaseException):
            e = ex_or_exc
            if isinstance(e, EmptyExtractionError):
                # A blank read is the posting's own failure, not the connection's: try it twice,
                # then mark it unreadable for this version without deleting the row (HIR-679).
                # Once UNREADABLE_MARK_CAP jobs are marked in one run, stop marking (outage guard).
                marked_so_far = len(report.marked_unreadable) + len(report.reread_failed)
                allow_mark = not report.stopped_marking and marked_so_far < UNREADABLE_MARK_CAP
                recorded = _record_blank_read(
                    conn,
                    row["id"],
                    version,
                    expected_input_hash=expected_input_hash,
                    allow_mark=allow_mark,
                )
                if recorded is None:
                    reason = "posting text changed since reading was requested"
                    log(f"  job {row['id']}: {reason}; skipping stale blank read")
                    span.skipped(reason)
                    return False
                blanks, marked = recorded
                report.failed.append((row["id"], f"{type(e).__name__}: {e}"))
                log(
                    f"  job {row['id']}: FAILED {type(e).__name__}: {str(e)[:200]}"
                    f" (blank read {blanks} of {BLANK_READ_LIMIT})"
                )
                if marked:
                    had_reading = row["extracted_version"] is not None or (
                        "read_version" in row.keys() and row["read_version"] is not None
                    )
                    if had_reading:
                        report.reread_failed.append((row["id"], f"{blanks} blank re-reads"))
                        log(
                            f"  job {row['id']}: RE-READ FAILED after {blanks} blank reads"
                            f" (kept previous reading for version {row['extracted_version'] or row['read_version']})"
                        )
                    else:
                        report.marked_unreadable.append((row["id"], f"{blanks} blank reads"))
                        log(
                            f"  job {row['id']}: MARKED UNREADABLE for {version}"
                            f" after {blanks} blank reads (row kept)"
                        )
                    span.failed(f"{type(e).__name__}: {e}", dropped=False)
                elif blanks >= BLANK_READ_LIMIT and not allow_mark:
                    if not report.stopped_marking:
                        report.stopped_marking = True
                        log(
                            f"  STOPPED MARKING unreadable jobs after hitting cap"
                            f" ({UNREADABLE_MARK_CAP}) in this run"
                        )
                    span.failed(f"{type(e).__name__}: {e}")
                else:
                    span.failed(f"{type(e).__name__}: {e}")
            else:  # keep going; the job stays pending for the next run
                if expected_input_hash is not None and not _job_input_matches(
                    conn, row["id"], expected_input_hash
                ):
                    reason = "posting text changed since reading was requested"
                    log(f"  job {row['id']}: {reason}; skipping stale reading")
                    span.skipped(reason)
                    return False
                report.failed.append((row["id"], f"{type(e).__name__}: {e}"))
                log(f"  job {row['id']}: FAILED {type(e).__name__}: {str(e)[:200]}")
                span.failed(f"{type(e).__name__}: {e}")
            return False
        ex = ex_or_exc
        if not store_extraction(
            conn, row["id"], ex, model, sent, expected_input_hash=expected_input_hash
        ):
            reason = "posting text changed since reading was requested"
            log(f"  job {row['id']}: {reason}; skipping stale reading")
            span.skipped(reason)
            return False
        if not ex.mentions:
            log(
                f"  job {row['id']}: 0 skills"
            )  # legitimate for a partial posting; recorded, not retried
        # The same check the eval scores, run on every live reading (HIR-160). It is
        # measured, not enforced: the extractor has already dropped the quotes it could
        # not find, and re-deciding that here would make the poll disagree with the eval.
        grounded, quotes = grounding(sent, ex.mentions, ex.proposed, ex.rejected)
        report.grounded += grounded
        report.quotes += quotes
        usage_metadata = _batch_usage_metadata(ex.usage, model) if batch and ex.usage else None
        span.result(ex, grounded, quotes, usage_metadata=usage_metadata)
        report.logged += 1
        report.succeeded += 1
        report.mentions += len(ex.mentions)
        report.proposed += len(ex.proposed)
        if ex.usage:
            tokens = Tokens(*(float(ex.usage.get(k) or 0) for k in USAGE_KEYS))
            report.cost_eur += price_eur(tokens, model, batch=batch)
            report.tokens = report.tokens + tokens
        return True


def extract_pending(
    conn: sqlite3.Connection,
    tax: Taxonomy,
    extract_fn=None,
    model: str = DEFAULT_MODEL,
    limit: int | None = None,
    log=print,
    job_ids: list[int] | None = None,
    client=None,
    run_kind: str = langsmith_live.REREAD,
    batch: bool = False,
    batch_fn=None,
    first_reads_only: bool = False,
    wait_open_batches: bool = True,
    trace_idle: bool = True,
) -> ExtractReport:
    """extract_fn(text, tax, model) -> Extraction. Injected so tests never hit the API;
    left out, the real model call is used (`default_extract_fn`), with `client` if given.

    `run_kind` only names this run in LangSmith — "poll", "add", "backfill", or the
    default, draining the queue after a version bump, which is a re-read (HIR-160). It
    changes nothing about what is read or stored, and without a LANGSMITH_API_KEY it is
    never looked at.

    `batch=True` submits the whole queue as one Anthropic Message Batch instead of one
    call per job — half the price (HIR-222). The daily poll and any re-read pass it; a job
    added by hand never does, since a person is waiting for that one. `batch_fn` is the
    injection point for tests, the same way `extract_fn` is for the per-job call.

    `first_reads_only=True` reads the never-read jobs and leaves every re-read for the
    full daily poll (HIR-576). A poll limited to one board (`poll --only`) passes it: run
    from a machine whose database copy is behind, the full queue is the whole database
    again, and on 30 Nov and 2 Dec that cost six batches of ~950 re-reads for nothing.

    A batch run first collects any batch an earlier, killed run submitted and never
    applied (`resume_open_batches`, HIR-577), and never puts a job such a batch still
    covers into a new one. `wait_open_batches=False` skips a batch still processing
    instead of waiting for it; its jobs wait for a later run.

    `trace_idle=False` opens no LangSmith trace when the run has no job to read and, for a
    batch run, no earlier batch to collect (HIR-1112). The hourly catch-up passes it: most
    hours it finds nothing, and its empty traces used ~740 of the free plan's 5,000 a
    month. Everything else the run does is unchanged; only the trace is left out.
    """
    with _extraction_lock(conn) as held:
        if not held:
            # No trace: a run that read nothing and paid nothing is not a run.
            log("  extract: another extraction is running on this database; skipping")
            return ExtractReport(skipped_busy=True)
        if trace_idle or _has_work(conn, tax, model, job_ids, first_reads_only, batch):
            opened = langsmith_live.run(
                run_kind,
                metadata={
                    "model": model,
                    "taxonomy_version": tax.version,
                    "extractor_version": extractor_version(tax, model),
                },
                inputs={"limit": limit, "job_ids": job_ids},
            )
        else:
            opened = contextlib.nullcontext(langsmith_live.Run(None))
        with opened as trace:
            forgotten = forget_stale_drops(conn, extractor_version(tax, model))
            if forgotten:
                log(
                    f"  {forgotten} posting{'' if forgotten == 1 else 's'} dropped as unreadable by an"
                    f" earlier extractor version will be stored and tried again on the next poll"
                )
            carried = 0
            if job_ids is None:  # a named list, even an empty one, is read as named (HIR-426)
                carried = _carry_over(conn, tax, model, log, trace)
            if batch:
                batch_fn = batch_fn or default_batch_fn(client)
                report = _extract_pending_batch(
                    conn,
                    tax,
                    batch_fn,
                    model,
                    limit,
                    log,
                    job_ids,
                    trace,
                    first_reads_only,
                    wait_open_batches,
                )
            else:
                extract_fn = extract_fn or default_extract_fn(client)
                report = _extract_pending(
                    conn, tax, extract_fn, model, limit, log, job_ids, trace, first_reads_only
                )
            report.carried_over = carried
            report.model = model
            trace.finish(
                {
                    "carried_over": report.carried_over,
                    "attempted": report.attempted,
                    "succeeded": report.succeeded,
                    "failed": len(report.failed),
                    "dropped": len(report.dropped),
                    "marked_unreadable": len(report.marked_unreadable),
                    "reread_failed": len(report.reread_failed),
                    "stopped_marking": report.stopped_marking,
                    "mentions": report.mentions,
                    "proposed": report.proposed,
                    "reread_queued": report.reread_queued,
                    "skipped_closed": report.skipped_closed,
                    "quotes": report.quotes,
                    "grounded": report.grounded,
                    "grounding_failures": report.grounding_failures,
                }
            )
            if report.grounding_failures:
                trace.tag("grounding-failure")
        return report


def _has_work(conn, tax, model, job_ids, first_reads_only, batch) -> bool:
    """Whether an extraction run would read at least one job or, for a batch run, has an
    earlier run's batch to collect: the test for opening a trace when `trace_idle` is off
    (HIR-1112). Asks the same queue the run reads (`jobs_needing_extraction`)."""
    if batch and open_batches(conn):
        return True
    queue = jobs_needing_extraction(
        conn,
        extractor_version(tax, model),
        limit=1,
        job_ids=job_ids,
        now=now_iso(),
        first_reads_only=first_reads_only,
    )
    return bool(queue)


def _carry_over(conn, tax, model, log, trace) -> int:
    """Move the open jobs a skill-list addition cannot change to the current stamp, unread,
    before the queue is built (HIR-224). Returns how many it moved."""
    p = targeted_reread.carry_over(conn, tax, model)
    if p.carry:
        reread = len(p.reread)
        log(
            f"  targeted re-read: {reread} of {p.stale} open jobs name a new skill"
            f" ({', '.join(p.added_ids) or 'none added'}) or had it suggested"
            f" ({len(p.by_suggestion)}), or are short summaries without skills"
            f" ({len(p.by_summary)});"
            f" {len(p.carry)} keep their reading"
        )
        # The comparison HIR-224 asks for: this run against the full re-read it replaced.
        trace.note(
            {
                "targeted_reread": f"re-read {reread} of {p.stale} jobs",
                "added_skills": p.added_ids,
                "carried_over": len(p.carry),
                "reread_by_suggestion": len(p.by_suggestion),
                "reread_by_summary": len(p.by_summary),
            }
        )
        trace.tag("targeted-reread", *(f"added:{sid}" for sid in p.added_ids))
    return len(p.carry)


def progress_line(done, total, every=100):
    """Shows progress while the app re-reads many jobs ("extracted 300 of 2100")"""
    if done == 0:
        return None
    if done % every == 0:
        return f"  extracted {done} of {total}"
    return None


def _extract_pending(
    conn, tax, extract_fn, model, limit, log, job_ids, trace=None, first_reads_only: bool = False
) -> ExtractReport:
    trace = trace if trace is not None else langsmith_live.Run(None)
    version = extractor_version(tax, model)
    now = now_iso()
    report = ExtractReport()
    rows = jobs_needing_extraction(conn, version, limit, job_ids, now, first_reads_only)
    report.reread_queued = sum(1 for r in rows if r["extracted_version"] is not None)
    report.skipped_closed = closed_reread_skips(conn, version, job_ids, now)
    # On the trace as well as in the log: HIR-224's targeted re-read is compared against a
    # full one, and the comparison is these two numbers.
    trace.note(
        {
            "queued": len(rows),
            "first_reads": len(rows) - report.reread_queued,
            "reread_queued": report.reread_queued,
            "skipped_closed": report.skipped_closed,
        }
    )
    if report.reread_queued:
        trace.tag("reread")
    if report.reread_queued or report.skipped_closed:
        log(
            f"  re-reads: {report.reread_queued} jobs queued (open in the last {2 * RISING_DAYS} days);"
            f" {report.skipped_closed} older closed jobs skipped (keep their old skills)"
        )
    for row in rows:
        report.attempted += 1
        sent = extraction_input(row["title"], row["description_text"])
        sent_hash = _input_sha256(sent)
        try:
            ex_or_exc = extract_fn(sent, tax, model)
        except Exception as e:  # keep going; the job stays pending for the next run
            ex_or_exc = e
        _apply_job_result(
            conn,
            row,
            sent,
            ex_or_exc,
            model,
            trace,
            report,
            log,
            version=version,
            expected_input_hash=sent_hash,
        )
        line = progress_line(report.attempted, len(rows))
        if line:
            log(line)
    return report


def _result_to_extraction(result, tax, sent, model):
    """One batch item's result -> an `Extraction` on success, or the exception a direct
    call would have raised for the same outcome — so `_apply_job_result` handles a batched
    reading under exactly the same rules as a direct one (HIR-222)."""
    if result is None:
        return RuntimeError("batch result missing for this job")
    if result.type == "succeeded":
        try:
            return extraction_from_message(result.message, tax, sent, model)
        except ExtractionError as e:
            return e
    if result.type == "errored":
        return RuntimeError(f"batch item errored: {result.error}")
    if result.type == "expired":
        return RuntimeError("batch item expired before it was processed")
    return RuntimeError(f"batch item {result.type}")  # canceled


def _extract_pending_batch(
    conn,
    tax,
    batch_fn,
    model,
    limit,
    log,
    job_ids,
    trace=None,
    first_reads_only: bool = False,
    wait_open_batches: bool = True,
) -> ExtractReport:
    """Submit the whole queue as one Anthropic Message Batch, wait for it, then apply
    every result through `_apply_job_result` — the same validation and storage a direct
    call uses, at half the price (HIR-222). An earlier run's uncollected batches are
    collected first, and the new batch is written down before the wait (HIR-577)."""
    trace = trace if trace is not None else langsmith_live.Run(None)
    version = extractor_version(tax, model)
    report = ExtractReport()
    in_flight = resume_open_batches(
        conn, tax, batch_fn, model, log, trace, report, wait_open_batches
    )
    now = now_iso()
    rows = [
        r
        for r in jobs_needing_extraction(conn, version, limit, job_ids, now, first_reads_only)
        if r["id"] not in in_flight
    ]
    report.reread_queued = sum(1 for r in rows if r["extracted_version"] is not None)
    report.skipped_closed = closed_reread_skips(conn, version, job_ids, now)
    trace.note(
        {
            "queued": len(rows),
            "first_reads": len(rows) - report.reread_queued,
            "reread_queued": report.reread_queued,
            "skipped_closed": report.skipped_closed,
        }
    )
    if report.reread_queued:
        trace.tag("reread")
    if report.reread_queued or report.skipped_closed:
        log(
            f"  re-reads: {report.reread_queued} jobs queued (open in the last {2 * RISING_DAYS} days);"
            f" {report.skipped_closed} older closed jobs skipped (keep their old skills)"
        )
    if not rows:
        return report
    sent_by_id = {
        row["id"]: extraction_input(row["title"], row["description_text"]) for row in rows
    }
    sent_hashes = {jid: _input_sha256(sent) for jid, sent in sent_by_id.items()}

    def _with_batch_cache(params: dict) -> dict:
        # Message Batches can wait past the default 5-minute TTL (HIR-249); use Anthropic's
        # 1-hour ephemeral cache for batch requests without altering single-call defaults.
        system = [
            {**block, "cache_control": {"type": "ephemeral", "ttl": "1h"}}
            if isinstance(block, dict) and "cache_control" in block
            else block
            for block in params.get("system", ())
        ]
        return {**params, "system": system}

    requests = [
        {"custom_id": str(job_id), "params": build_request(tax, sent, model)}
        for job_id, sent in sent_by_id.items()
    ]
    for req in requests:
        req["params"] = _with_batch_cache(req["params"])
    log(f"  batch: submitting {len(requests)} reading{'' if len(requests) == 1 else 's'}")
    submitted: list[str] = []

    def on_submit(batch_id: str) -> None:
        record_batch(conn, batch_id, version, list(sent_by_id), input_hashes=sent_hashes)
        submitted.append(batch_id)

    # A test's stand-in may take only the requests; the real one writes the batch down.
    results = (
        batch_fn(requests, on_submit=on_submit)
        if hasattr(batch_fn, "resume")
        else batch_fn(requests)
    )
    _apply_batch_results(
        conn,
        rows,
        results,
        tax,
        model,
        trace,
        report,
        log,
        version,
        long_read_fn=getattr(batch_fn, "long_read", None),
        summary_read_fn=getattr(batch_fn, "summary_read", None),
        expected_hashes=sent_hashes,
    )
    for batch_id in submitted:
        close_batch(conn, batch_id, "applied")
    return report
