"""Every state and every transition of the small state machines the stored data moves
through (HIR-495, "every-state checks").

Each machine is written out as a table — (state before, what happens) → state after — and
one test runs every row, so a transition nobody wrote down fails here rather than on the
dashboard. Two machines already have whole-table tests elsewhere and are not repeated:

* a job open → closed → open again: tests/test_queries.py
  `test_open_clause_and_status_agree_on_every_case`;
* a place or track incubating → live: tests/test_incubating.py.

The four here:

* reading a job: never read, read blank once, up to date, out of date, legacy, dropped;
* a "doesn't belong here" flag: open, open with a note, closed by a second click, closed as fixed;
* a skill the model proposed: pending, accepted, rejected;
* a company board found from the dashboard: waiting, filed.
"""

import sqlite3

import pytest

from app import boards_to_add, db, flags
from app.extract import (
    EmptyExtractionError,
    Extraction,
    ExtractionError,
    Mention,
    Proposed,
    extractor_version,
)
from app.ingest import SKIPPED_UNREADABLE, ingest_one, now_iso
from app.pipeline import extract_pending, forget_stale_drops, store_extraction
from app.queries import resolve_proposed
from app.sources import Posting
from app.taxonomy import Taxonomy

TAX = Taxonomy(
    {
        "version": 3,
        "skills": [{"id": "python", "display": "Python"}, {"id": "rust", "display": "Rust"}],
    }
)
MODEL = "test-model"
VERSION = extractor_version(TAX, MODEL)
TEXT = "We hire an AI Engineer who writes Python and some Rust. " * 12


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def posting(n=1):
    return Posting(
        "greenhouse",
        f"gh-{n}",
        f"https://boards.greenhouse.io/acme/jobs/{n}",
        f"Acme{n}",
        "AI Engineer",
        "Berlin, Germany",
        TEXT,
    )


def stored_job(conn, n=1):
    return ingest_one(conn, posting(n), now_iso()).job_id


# --- reading a job -------------------------------------------------------------------

NEW, NEW_BLANK1, CURRENT, STALE, STALE_BLANK1, LEGACY, DROPPED = (
    "never read",
    "never read, blank once",
    "up to date",
    "out of date",
    "out of date, blank once",
    "legacy",
    "dropped",
)

SETUP = {  # state -> (extracted_version, blank_extractions)
    NEW: (None, 0),
    NEW_BLANK1: (None, 1),
    CURRENT: (VERSION, 0),
    STALE: ("x2-older", 0),
    STALE_BLANK1: ("x2-older", 1),
    LEGACY: ("legacy", 0),
}

OK, BLANK, FAIL = "read fine", "read blank", "call failed"

READING = {
    (NEW, OK): CURRENT,
    (NEW, BLANK): NEW_BLANK1,
    (NEW, FAIL): NEW,
    (NEW_BLANK1, OK): CURRENT,
    (NEW_BLANK1, BLANK): DROPPED,
    (NEW_BLANK1, FAIL): NEW_BLANK1,
    # Up to date and legacy jobs are in no queue: whatever the model would say, nothing is read.
    (CURRENT, OK): CURRENT,
    (CURRENT, BLANK): CURRENT,
    (CURRENT, FAIL): CURRENT,
    (LEGACY, OK): LEGACY,
    (LEGACY, BLANK): LEGACY,
    (LEGACY, FAIL): LEGACY,
    # A re-read that reads blank counts like a first read's (HIR-199): blank twice in a row drops.
    (STALE, OK): CURRENT,
    (STALE, BLANK): STALE_BLANK1,
    (STALE, FAIL): STALE,
    (STALE_BLANK1, OK): CURRENT,
    (STALE_BLANK1, BLANK): DROPPED,
    (STALE_BLANK1, FAIL): STALE_BLANK1,
}


def reading_state(conn, job_id):
    row = conn.execute(
        "SELECT extracted_version v, read_version r, blank_extractions b FROM job WHERE id=?",
        (job_id,),
    ).fetchone()
    if row is None:
        return DROPPED
    if row["v"] == "legacy":
        return LEGACY
    if row["v"] is None:
        assert row["r"] is None
        return NEW if row["b"] == 0 else NEW_BLANK1
    if row["v"] == VERSION:
        return CURRENT if row["b"] == 0 else None
    return STALE if row["b"] == 0 else STALE_BLANK1


def model_that(outcome):
    def call(text, tax, model):
        if outcome == BLANK:
            raise EmptyExtractionError("nothing at all")
        if outcome == FAIL:
            raise ExtractionError("connection reset")
        return Extraction(
            mentions=[Mention("python", "required", "Python")],
            extractor_version=VERSION,
            taxonomy_version=TAX.version,
        )

    return call


def test_the_reading_table_covers_every_state_and_outcome():
    assert set(READING) == {(s, o) for s in SETUP for o in (OK, BLANK, FAIL)}


@pytest.mark.parametrize("before,outcome", sorted(READING))
def test_reading_a_job_moves_it_to_exactly_one_next_state(conn, before, outcome):
    job_id = stored_job(conn)
    version, blanks = SETUP[before]
    conn.execute(
        "UPDATE job SET extracted_version=?, read_version=?, blank_extractions=? WHERE id=?",
        (version, version, blanks, job_id),
    )
    conn.commit()
    assert reading_state(conn, job_id) == before

    extract_pending(conn, TAX, model_that(outcome), MODEL, log=lambda *_: None, job_ids=[job_id])

    after = READING[(before, outcome)]
    assert reading_state(conn, job_id) == after
    if after == CURRENT and before != CURRENT:
        assert (
            conn.execute("SELECT read_version FROM job WHERE id=?", (job_id,)).fetchone()[0]
            == VERSION
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM extraction_log WHERE job_id=?", (job_id,)
            ).fetchone()[0]
            == 1
        )
    if after == DROPPED:
        assert (
            conn.execute(
                "SELECT extractor_version FROM dropped_posting WHERE source_job_id='gh-1'"
            ).fetchone()[0]
            == VERSION
        )


def _drop(conn):
    job_id = stored_job(conn)
    for _ in range(2):
        extract_pending(conn, TAX, model_that(BLANK), MODEL, log=lambda *_: None, job_ids=[job_id])
    assert reading_state(conn, job_id) == DROPPED


def test_a_dropped_posting_listed_again_by_its_feed_stays_dropped(conn):
    _drop(conn)
    assert ingest_one(conn, posting(), now_iso(), skip_dropped=True).kind == SKIPPED_UNREADABLE


def test_a_dropped_posting_added_by_hand_is_stored_again(conn):
    _drop(conn)
    assert ingest_one(conn, posting(), now_iso()).kind != SKIPPED_UNREADABLE


def test_a_dropped_posting_gets_fresh_tries_once_the_extractor_changes(conn):
    _drop(conn)
    assert forget_stale_drops(conn, "x2-next") == 1
    assert ingest_one(conn, posting(), now_iso(), skip_dropped=True).kind != SKIPPED_UNREADABLE


# --- a "doesn't belong here" flag ----------------------------------------------------

OPEN, NOTED, UNFLAGGED, FIXED = "open", "open with a note", "closed: unflagged", "closed: fixed"
NOTE, UNFLAG, MARK_FIXED = "note", "unflag", "mark fixed"

FLAG = {
    (OPEN, NOTE): NOTED,
    (OPEN, UNFLAG): UNFLAGGED,
    (OPEN, MARK_FIXED): FIXED,
    (NOTED, NOTE): NOTED,
    (NOTED, UNFLAG): UNFLAGGED,
    (NOTED, MARK_FIXED): FIXED,
    # A closed flag is frozen: every action is a no-op.
    (UNFLAGGED, NOTE): UNFLAGGED,
    (UNFLAGGED, UNFLAG): UNFLAGGED,
    (UNFLAGGED, MARK_FIXED): UNFLAGGED,
    (FIXED, NOTE): FIXED,
    (FIXED, UNFLAG): FIXED,
    (FIXED, MARK_FIXED): FIXED,
}
NOW = "2026-11-28T10:00:00Z"


def flag_state(conn, flag_id):
    r = conn.execute(
        "SELECT note, closed_at, closed_reason FROM job_flag WHERE id=?", (flag_id,)
    ).fetchone()
    if r["closed_at"] is None:
        assert r["closed_reason"] is None
        return NOTED if r["note"] else OPEN
    return {"unflagged": UNFLAGGED, "fixed": FIXED}[r["closed_reason"]]


def flag_in(conn, state):
    job_id = stored_job(conn)
    flag_id = flags.add_flag(conn, job_id, {"page": "list"}, None, NOW)
    {
        OPEN: lambda: None,
        NOTED: lambda: flags.set_note(conn, flag_id, "first"),
        UNFLAGGED: lambda: flags.unflag(conn, job_id, NOW),
        FIXED: lambda: flags.mark_fixed(conn, [flag_id], NOW),
    }[state]()
    assert flag_state(conn, flag_id) == state
    return job_id, flag_id


def test_the_flag_table_covers_every_state_and_action():
    assert set(FLAG) == {
        (s, a) for s in (OPEN, NOTED, UNFLAGGED, FIXED) for a in (NOTE, UNFLAG, MARK_FIXED)
    }


@pytest.mark.parametrize("before,action", sorted(FLAG))
def test_a_flag_moves_to_exactly_one_next_state(conn, before, action):
    job_id, flag_id = flag_in(conn, before)
    note_before = conn.execute("SELECT note FROM job_flag WHERE id=?", (flag_id,)).fetchone()[0]
    {
        NOTE: lambda: flags.set_note(conn, flag_id, "second"),
        UNFLAG: lambda: flags.unflag(conn, job_id, "2026-11-29T10:00:00Z"),
        MARK_FIXED: lambda: flags.mark_fixed(conn, [flag_id], "2026-11-29T10:00:00Z"),
    }[action]()
    assert flag_state(conn, flag_id) == FLAG[(before, action)]
    if before in (UNFLAGGED, FIXED):
        r = conn.execute("SELECT note, closed_at FROM job_flag WHERE id=?", (flag_id,)).fetchone()
        assert (r["note"], r["closed_at"]) == (note_before, NOW)


# Writes past the app, as a script might try: the database itself refuses each one.
RAW_REFUSED = {
    "reopen a closed flag": (
        FIXED,
        "UPDATE job_flag SET closed_at=NULL, closed_reason=NULL WHERE id=?",
    ),
    "change why it closed": (UNFLAGGED, "UPDATE job_flag SET closed_reason='fixed' WHERE id=?"),
    "note a closed flag": (FIXED, "UPDATE job_flag SET note='late' WHERE id=?"),
    "close with no reason": (
        OPEN,
        "UPDATE job_flag SET closed_at='2026-11-29T10:00:00Z' WHERE id=?",
    ),
    "give a reason without closing": (OPEN, "UPDATE job_flag SET closed_reason='fixed' WHERE id=?"),
    "rewrite what was on screen": (OPEN, "UPDATE job_flag SET view='{}' WHERE id=?"),
    "delete an open flag": (OPEN, "DELETE FROM job_flag WHERE id=?"),
    "delete a closed flag": (FIXED, "DELETE FROM job_flag WHERE id=?"),
}


@pytest.mark.parametrize("what", sorted(RAW_REFUSED))
def test_the_database_refuses_every_transition_the_flag_table_leaves_out(conn, what):
    state, sql = RAW_REFUSED[what]
    _, flag_id = flag_in(conn, state)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, (flag_id,))
    conn.rollback()
    assert flag_state(conn, flag_id) == state


# --- a skill the model proposed ------------------------------------------------------

PENDING, ACCEPTED, REJECTED, GONE = "pending", "accepted", "rejected", "gone"
ACCEPT, REJECT, REREAD = "accept as Rust", "reject", "job read again"

PROPOSAL = {
    (PENDING, ACCEPT): ACCEPTED,
    (PENDING, REJECT): REJECTED,
    # A re-read replaces the job's pending suggestions with the new reading's.
    (PENDING, REREAD): GONE,
    # A decided proposal is final: nothing moves it, and a re-read keeps it.
    (ACCEPTED, ACCEPT): ACCEPTED,
    (ACCEPTED, REJECT): ACCEPTED,
    (ACCEPTED, REREAD): ACCEPTED,
    (REJECTED, ACCEPT): REJECTED,
    (REJECTED, REJECT): REJECTED,
    (REJECTED, REREAD): REJECTED,
}


def read(conn, job_id, proposed=()):
    store_extraction(
        conn,
        job_id,
        Extraction(
            mentions=[Mention("python", "required", "Python")],
            proposed=[Proposed(p, "required", p) for p in proposed],
            extractor_version="x1",
            taxonomy_version=3,
        ),
    )


def proposal_state(conn, pid):
    r = conn.execute(
        "SELECT status, resolved_skill_id FROM proposed_skill WHERE id=? AND label='Rustlang'",
        (pid,),
    ).fetchone()
    if r is None:
        return GONE
    assert (r["status"] == ACCEPTED) == (r["resolved_skill_id"] is not None)
    return r["status"]


def act(conn, job_id, pid, action):
    if action == ACCEPT:
        resolve_proposed(conn, [pid], "accepted", "rust", 3)
    elif action == REJECT:
        resolve_proposed(conn, [pid], "rejected", None, 3)
    else:  # the new reading suggests something else (ids can be reused, so the label tells them apart)
        read(conn, job_id, proposed=("Zig",))


def test_the_proposal_table_covers_every_state_and_action():
    assert set(PROPOSAL) == {
        (s, a) for s in (PENDING, ACCEPTED, REJECTED) for a in (ACCEPT, REJECT, REREAD)
    }


@pytest.mark.parametrize("before,action", sorted(PROPOSAL))
def test_a_proposal_moves_to_exactly_one_next_state(conn, before, action):
    job_id = stored_job(conn)
    read(conn, job_id, proposed=("Rustlang",))
    pid = conn.execute("SELECT id FROM proposed_skill WHERE job_id=?", (job_id,)).fetchone()[0]
    if before != PENDING:
        act(conn, job_id, pid, ACCEPT if before == ACCEPTED else REJECT)
    assert proposal_state(conn, pid) == before
    act(conn, job_id, pid, action)
    assert proposal_state(conn, pid) == PROPOSAL[(before, action)]
    has_rust = conn.execute(
        "SELECT 1 FROM skill_mention WHERE job_id=? AND skill_id='rust'", (job_id,)
    ).fetchone()
    # Accepting puts the skill on the job; a re-read writes the job's skills afresh.
    assert bool(has_rust) == (PROPOSAL[(before, action)] == ACCEPTED and action != REREAD)


def test_a_rejected_label_is_not_proposed_again_by_a_re_read(conn):
    job_id = stored_job(conn)
    read(conn, job_id, proposed=("Rustlang",))
    pid = conn.execute("SELECT id FROM proposed_skill WHERE job_id=?", (job_id,)).fetchone()[0]
    resolve_proposed(conn, [pid], "rejected", None, 3)
    read(conn, job_id, proposed=("rustlang",))
    assert (
        conn.execute(
            "SELECT count(*) FROM proposed_skill WHERE job_id=? AND status='pending'", (job_id,)
        ).fetchone()[0]
        == 0
    )


# --- a company board found from the dashboard ----------------------------------------


def record_board(conn, token="acme"):
    conn.execute(
        "INSERT INTO board_to_add (source, token, company, url, recorded_at) VALUES"
        " ('greenhouse', ?, 'Acme', 'https://boards.greenhouse.io/acme/jobs/1', ?)",
        (token, NOW),
    )
    conn.commit()


def board(conn, token="acme"):
    return conn.execute(
        "SELECT ticket, filed_at FROM board_to_add WHERE token=?", (token,)
    ).fetchone()


def test_a_waiting_board_is_filed_once_and_then_stays_filed(conn):
    record_board(conn)
    posted = []
    assert (
        boards_to_add.file_ticket(
            conn, [], lambda t, b: posted.append(t) or "HIR-1", NOW, log=lambda *_: None
        )
        == "HIR-1"
    )
    assert tuple(board(conn)) == ("HIR-1", NOW)
    # Filed is final: the next run files nothing and leaves the row alone.
    assert (
        boards_to_add.file_ticket(
            conn, [], lambda t, b: "HIR-2", "2026-11-29T10:00:00Z", log=lambda *_: None
        )
        is None
    )
    assert tuple(board(conn)) == ("HIR-1", NOW) and len(posted) == 1


def test_with_no_linear_key_a_board_keeps_waiting(conn):
    record_board(conn)
    assert boards_to_add.file_ticket(conn, [], None, NOW, log=lambda *_: None) is None
    assert tuple(board(conn)) == (None, None)


def test_a_board_that_reached_the_feed_list_stops_waiting_without_a_ticket(conn):
    record_board(conn)
    assert boards_to_add.waiting(conn, [{"type": "greenhouse", "token": "ACME"}]) == []


def test_the_same_board_is_recorded_once_however_it_is_spelled(conn):
    record_board(conn, "acme")
    with pytest.raises(sqlite3.IntegrityError):
        record_board(conn, "ACME")


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE board_to_add SET ticket='HIR-9'",
        "UPDATE board_to_add SET filed_at='2026-11-28T10:00:00Z'",
    ],
)
def test_the_database_refuses_a_board_half_filed(conn, sql):
    record_board(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql)
