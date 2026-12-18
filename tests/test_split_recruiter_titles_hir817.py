"""HIR-817: the stored-job repair that splits a recruiter's different same-title jobs apart.

Runs scripts/split_recruiter_titles_hir817.py on a scratch database shaped like job 432 on
the live site (Clera's San Francisco "Founding AI Engineer" also holding the Berlin one and a
second San Francisco one), with the board's fetch replaced by a fixed list, so no network is
used."""

import dataclasses
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from app import db
from app.ingest import ingest_one
from app.sources import Posting
from tests.test_dedup_hir817 import BERLIN_TRADES, SF_CONSTRUCTION, SF_PRICING, TITLE

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

FEED = {"type": "ashby", "enabled": True, "token": "clera", "company": "Clera"}


def _clera(sid, location, text, title=TITLE):
    return Posting(
        "ashby", sid, f"https://jobs.ashbyhq.com/Clera/{sid}", "Clera", title, location, text
    )


SF = _clera("3dc0a0f6", "San Francisco", SF_CONSTRUCTION)
BERLIN = _clera("1aa33133", "Berlin", BERLIN_TRADES)
PRICING = _clera("be9768a3", "San Francisco", SF_PRICING)
SF_AGAIN = _clera("3dc0a0f7", "San Francisco", SF_CONSTRUCTION.replace("five days", "5 days"))


def _script():
    spec = importlib.util.spec_from_file_location(
        "split817", ROOT / "scripts" / "split_recruiter_titles_hir817.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _db(path):
    c = db.connect(path)
    db.migrate(c)
    return c


@pytest.fixture
def conn(tmp_path):
    return _db(tmp_path / "t.db")


def _places(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def _sightings(conn, job_id):
    return {
        r[0]
        for r in conn.execute("SELECT source_job_id FROM job_source WHERE job_id = ?", (job_id,))
    }


def _job_of(conn, p):
    return conn.execute(
        "SELECT job_id FROM job_source WHERE source = ? AND source_job_id = ?",
        (p.source, p.source_job_id),
    ).fetchone()[0]


def _fold(conn, job_id, p, first_seen="2026-12-13T07:00:00Z", places=()):
    """What ingest did before HIR-817: the posting stored as one more sighting of job_id."""
    with conn:
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (job_id, p.source, p.source_job_id, p.url, first_seen, first_seen),
        )
        for place in places:
            conn.execute(
                "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
            )


def _make_432(conn):
    job = ingest_one(conn, SF, when="2026-11-20T06:00:00Z").job_id
    _fold(conn, job, BERLIN, places=["Berlin"])
    _fold(conn, job, PRICING, first_seen="2026-11-25T06:00:00Z")
    _fold(conn, job, SF_AGAIN)
    return job


@pytest.fixture
def folded(conn):
    return _make_432(conn)


def _run(conn, listed):
    return _script().split(
        conn, [FEED], fetch=lambda feed: list(listed), when="2026-12-16T10:00:00Z"
    )


def test_the_berlin_job_gets_a_job_of_its_own_and_432_no_longer_shows_berlin(conn, folded):
    assert "Berlin" in _places(conn, folded)
    lines = _run(conn, [SF, BERLIN, PRICING, SF_AGAIN])
    berlin_job = _job_of(conn, BERLIN)
    assert berlin_job != folded
    assert "Berlin" in _places(conn, berlin_job)
    assert "Berlin" not in _places(conn, folded)
    assert "San Francisco" in _places(conn, folded)
    assert lines[-1] == "2 sightings moved to their own job, 1 places taken off"


def test_the_other_san_francisco_job_is_split_out_too(conn, folded):
    _run(conn, [SF, BERLIN, PRICING, SF_AGAIN])
    pricing_job = _job_of(conn, PRICING)
    assert pricing_job not in (folded, _job_of(conn, BERLIN))
    row = conn.execute(
        "SELECT description_text, first_seen FROM job WHERE id = ?", (pricing_job,)
    ).fetchone()
    assert "B2B software companies set" in row["description_text"]
    # The moved sighting keeps the date it was first seen, and so does its new job.
    assert row["first_seen"] == "2026-11-25T06:00:00Z"


def test_the_jobs_own_posting_and_its_copy_stay_on_it(conn, folded):
    _run(conn, [SF, BERLIN, PRICING, SF_AGAIN])
    assert _sightings(conn, folded) == {SF.source_job_id, SF_AGAIN.source_job_id}


def test_the_berlin_posting_joins_its_employers_own_job_when_there_is_one(conn, folded):
    # The ticket: the Berlin posting is the same role as handly's job 1002, posted under
    # handly's own name; it may rightly join that job instead of becoming a new one.
    handly = Posting(
        "ashby",
        "h1",
        "https://jobs.ashbyhq.com/handly/h1",
        "handly",
        TITLE,
        "Berlin",
        BERLIN_TRADES,
    )
    handly_job = ingest_one(conn, handly, when="2026-12-01T06:00:00Z").job_id
    _run(conn, [SF, BERLIN, PRICING, SF_AGAIN])
    assert _job_of(conn, BERLIN) == handly_job


def test_a_sighting_no_longer_listed_is_left_and_the_places_stay(conn, folded):
    lines = _run(conn, [SF, BERLIN])  # PRICING and SF_AGAIN have closed
    assert _job_of(conn, BERLIN) != folded
    assert _job_of(conn, PRICING) == folded
    assert "Berlin" in _places(conn, folded)
    assert any("places left as they are" in line for line in lines)


def test_nothing_is_split_when_no_listed_posting_is_the_jobs_own(conn, folded):
    lines = _run(conn, [BERLIN, PRICING])
    assert _sightings(conn, folded) == {
        SF.source_job_id,
        BERLIN.source_job_id,
        PRICING.source_job_id,
        SF_AGAIN.source_job_id,
    }
    assert any("left alone" in line for line in lines)


def test_an_ordinary_employers_job_is_not_touched(conn):
    acme = [
        Posting("ashby", sid, f"https://jobs.ashbyhq.com/acme/{sid}", "Acme", TITLE, loc, text)
        for sid, loc, text in (
            ("a1", "San Francisco", SF_CONSTRUCTION),
            ("a2", "Berlin", BERLIN_TRADES),
        )
    ]
    job = ingest_one(conn, acme[0], when="2026-11-20T06:00:00Z").job_id
    assert ingest_one(conn, acme[1], when="2026-11-21T06:00:00Z").job_id == job  # HIR-108
    feed = {"type": "ashby", "enabled": True, "token": "acme", "company": "Acme"}
    _script().split(conn, [feed], fetch=lambda f: acme, when="2026-12-16T10:00:00Z")
    assert _sightings(conn, job) == {"a1", "a2"}


def test_a_title_with_a_city_in_it_is_still_the_jobs_own_posting(conn):
    # HIR-964: the board's title "Founding AI Engineer - Munich" is stored tidied, as
    # "Founding AI Engineer". The same text under the two titles is one job, not two.
    munich = _clera("3dc0a0f8", "Munich", SF_CONSTRUCTION, title=f"{TITLE} - Munich")
    job = ingest_one(conn, SF, when="2026-11-20T06:00:00Z").job_id
    _fold(conn, job, munich, places=["Munich"])
    _fold(conn, job, BERLIN, places=["Berlin"])
    lines = _run(conn, [SF, munich, BERLIN])
    assert _sightings(conn, job) == {SF.source_job_id, munich.source_job_id}
    assert "Munich" in _places(conn, job)
    assert "Berlin" not in _places(conn, job)
    assert lines[-1] == "1 sightings moved to their own job, 1 places taken off"


def test_a_failed_fetch_leaves_the_board_alone(conn, folded):
    def boom(feed):
        raise OSError("down")

    lines = _script().split(conn, [FEED], fetch=boom)
    assert any("fetch failed" in line for line in lines)
    assert len(_sightings(conn, folded)) == 4


def test_running_it_twice_changes_nothing_the_second_time(conn, folded):
    listed = [SF, BERLIN, PRICING, SF_AGAIN]
    _run(conn, listed)
    before = conn.execute("SELECT job_id, source_job_id FROM job_source ORDER BY id").fetchall()
    lines = _run(conn, listed)
    after = conn.execute("SELECT job_id, source_job_id FROM job_source ORDER BY id").fetchall()
    assert [tuple(r) for r in before] == [tuple(r) for r in after]
    assert lines[-1] == "0 sightings moved to their own job, 0 places taken off"


def test_the_next_poll_keeps_each_job_where_the_repair_put_it(conn, folded):
    _run(conn, [SF, BERLIN, PRICING, SF_AGAIN])
    berlin_job = _job_of(conn, BERLIN)
    assert ingest_one(conn, BERLIN, when="2026-12-17T06:00:00Z").job_id == berlin_job
    ingest_one(conn, SF, when="2026-12-17T06:00:00Z")
    assert "Berlin" not in _places(conn, folded)


def test_no_job_or_sighting_is_deleted(conn, folded):
    jobs = conn.execute("SELECT COUNT(*) FROM job").fetchone()[0]
    rows = conn.execute("SELECT COUNT(*) FROM job_source").fetchone()[0]
    _run(conn, [SF, BERLIN, PRICING, SF_AGAIN])
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == jobs + 2
    assert conn.execute("SELECT COUNT(*) FROM job_source").fetchone()[0] == rows


def test_the_dry_run_writes_nothing(tmp_path, monkeypatch, capsys):
    path = tmp_path / "live.db"
    c = _db(path)
    _make_432(c)
    c.close()
    mod = _script()
    monkeypatch.setattr(mod.registry, "fetch", lambda feed: [SF, BERLIN, PRICING, SF_AGAIN])
    monkeypatch.setattr(mod, "FEEDS", tmp_path / "feeds.json")
    (tmp_path / "feeds.json").write_text(json.dumps({"feeds": [FEED]}))
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    monkeypatch.setattr(sys, "argv", ["split"])
    mod.main()
    out = capsys.readouterr().out
    assert "[dry run] job" in out and "2 sightings moved" in out
    after = sqlite3.connect(path)
    assert after.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 1
    assert after.execute("SELECT COUNT(*) FROM job_place WHERE place = 'Berlin'").fetchone()[0] == 1


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("split_recruiter_titles_hir817.py") is None


# HIR-1067: Clera posts a job again with its sentences reworded, so the posting job 432 links
# to today reads 0.56 against the text stored for it, under the 0.7 bar for an ordinary
# company. Ingest accepts that on a recruiter's own board (HIR-965); the repair has to too.
SF_REWORDED = _clera(
    "da862873",
    "San Francisco",
    """About the company. A seed-stage San Francisco startup builds AI that reads
construction documents: drawings, specifications and submittals, so general contractors
catch conflicts before they reach the job site. The role: build the document understanding
pipeline end to end, from PDF parsing and layout detection to retrieval and LLM review of
thousands of pages per project. You will work directly with superintendents and project
managers. What we look for: 4+ years shipping production Python, experience with vision
language models and evaluation. Pay: $120,000 to $180,000 plus equity. On-site in San
Francisco five days a week. US work authorization required.""",
)


def _make_reworded(conn):
    job = ingest_one(conn, SF, when="2026-11-20T06:00:00Z").job_id
    _fold(conn, job, SF_REWORDED)
    _fold(conn, job, BERLIN, places=["Berlin"])
    return job


def test_a_reworded_repost_of_the_jobs_own_posting_stays_on_it(conn):
    job = _make_reworded(conn)
    # The first posting has closed; only the reworded one and the Berlin one are listed.
    lines = _run(conn, [SF_REWORDED, BERLIN])
    assert _sightings(conn, job) == {SF.source_job_id, SF_REWORDED.source_job_id}
    assert _job_of(conn, BERLIN) != job
    assert not any("left alone" in line for line in lines)


def test_the_places_line_names_the_sighting_it_could_not_read(conn):
    job = _make_reworded(conn)
    lines = _run(conn, [SF_REWORDED, BERLIN])
    assert "Berlin" in _places(conn, job)  # the closed first posting cannot be read now
    assert any("could not be read now: ashby 3dc0a0f6" in line for line in lines)


def test_a_job_left_alone_says_how_close_each_listed_posting_reads(conn, folded):
    lines = _run(conn, [BERLIN, PRICING])
    line = next(line for line in lines if "left alone" in line)
    assert "1aa33133 (Berlin) 0.00" in line and "be9768a3 (San Francisco) 0.0" in line


def test_a_via_mark_keeps_the_ordinary_bar(conn):
    # Only a recruiter's own board has had its reposts measured (HIR-965); a "via" mark
    # does not get the lower bar, so the reworded posting is not read as the job's own.
    via = [dataclasses.replace(p, company="via Clera") for p in (SF, SF_REWORDED, BERLIN)]
    job = ingest_one(conn, via[0], when="2026-11-20T06:00:00Z").job_id
    _fold(conn, job, via[1])
    _fold(conn, job, via[2], places=["Berlin"])
    lines = _script().split(
        conn,
        [{"type": "ashby", "enabled": True, "token": "clera", "company": "via Clera"}],
        fetch=lambda feed: via[1:],
        when="2026-12-16T10:00:00Z",
    )
    assert any("none of its 2 listed postings" in line for line in lines)
