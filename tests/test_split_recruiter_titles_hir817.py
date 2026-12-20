"""HIR-817 / HIR-1213: the stored-job repair that splits a recruiter's different same-title
jobs apart.

Runs scripts/split_recruiter_titles_hir817.py on a scratch database shaped like jobs 432 and
2020 on the live site, with Clera's real posting texts (tests/fixtures/clera_hir1213.json,
printed on 19 Dec 2026 by scripts/show_recruiter_texts_hir1179.py) and the board's fetch
replaced by a fixed list, so no network is used.

Job 432 is Clera's San Francisco "Founding AI Engineer" (construction documents); it also
held a San Francisco pricing job, the Berlin job for tradespeople, Clera's reworded repost of
its own role, and copies from other sites. Job 2020 is a New York "Forward Deployed Engineer"
(hardware design) whose own posting has closed; it held three other Forward Deployed
Engineer jobs (Munich, New York, Berlin)."""

import dataclasses
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from app import db, dedup
from app.html_text import clean_posting_text
from app.ingest import ingest_one
from app.sources import Posting

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

FEED = {"type": "ashby", "enabled": True, "token": "clera", "company": "Clera"}
REAL = json.loads((ROOT / "tests" / "fixtures" / "clera_hir1213.json").read_text())


def _real(prefix: str, company: str = "Clera") -> Posting:
    (p,) = [p for p in REAL["postings"] if p["id"].startswith(prefix)]
    return Posting("ashby", p["id"], p["url"], company, p["title"], p["location"], p["text"])


def _clera(sid, location, text, title="Founding AI Engineer"):
    """A made-up Clera posting, for shapes the real texts don't have."""
    return Posting(
        "ashby", sid, f"https://jobs.ashbyhq.com/Clera/{sid}", "Clera", title, location, text
    )


# Job 432's "Founding AI Engineer" postings.
SF = _real("3dc0a0f6")  # the job's own posting: its stored text, word for word
SF_REWORDED = _real("da862873")  # the same role, posted again reworded (reads 0.217)
PRICING = _real("be9768a3")  # a different San Francisco job (B2B pricing)
BERLIN = _real("1aa33133")  # a different Berlin job (software for tradespeople)
# Job 2020's "Forward Deployed Engineer" postings, all different jobs from its own.
MUNICH = _real("1eccbcd7")
NEW_YORK = _real("d43fbb9f")
BERLIN_FDE = _real("b380fb07")
SF_FDE = _real("ec366354")  # stored on another job (4649) on the live site
# Job 2020's own posting, closed: its text is what the job has stored.
HARDWARE = Posting(
    "ashby",
    "3712024f-43ce-428d-bd91-4411c2cfc417",
    "https://jobs.ashbyhq.com/Clera/3712024f-43ce-428d-bd91-4411c2cfc417",
    "Clera",
    REAL["stored"]["2020"]["title"],
    REAL["stored"]["2020"]["location"],
    REAL["stored"]["2020"]["text"],
)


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


def _fold(conn, job_id, p, first_seen="2026-12-13T07:00:00Z", places=(), source=None, sid=None):
    """What ingest did before HIR-817: the posting stored as one more sighting of job_id."""
    with conn:
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (job_id, source or p.source, sid or p.source_job_id, p.url, first_seen, first_seen),
        )
        for place in places:
            conn.execute(
                "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
            )


def _make_432(conn, copies=True):
    job = ingest_one(conn, SF, when="2026-11-04T06:00:00Z").job_id
    _fold(conn, job, PRICING, first_seen="2026-11-04T06:01:11Z")
    _fold(conn, job, SF_REWORDED, first_seen="2026-11-04T06:01:11Z")
    if copies:  # the Indeed copy that brought San Jose, and a startup.jobs copy
        _fold(conn, job, SF, source="jsearch", sid="0vUDuC58iVvqNH65AAAAAA==", places=["San Jose"])
        _fold(conn, job, SF, source="startup_jobs", sid="11036572")
    _fold(conn, job, BERLIN, first_seen="2026-12-14T06:10:28Z", places=["Berlin"])
    return job


def _make_2020(conn):
    job = ingest_one(conn, HARDWARE, when="2026-11-26T06:01:25Z").job_id
    _fold(conn, job, NEW_YORK, first_seen="2026-12-14T06:11:08Z")
    _fold(conn, job, MUNICH, first_seen="2026-12-15T06:12:10Z", places=["Munich"])
    _fold(conn, job, BERLIN_FDE, first_seen="2026-12-16T06:24:22Z", places=["Berlin"])
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job, "San Francisco")
        )
    return job


@pytest.fixture
def folded(conn):
    return _make_432(conn)


LISTED_432 = [SF, PRICING, SF_REWORDED, BERLIN]
LISTED_2020 = [MUNICH, NEW_YORK, BERLIN_FDE, SF_FDE]


def _run(conn, listed, jobs=None):
    return _script().split(
        conn, [FEED], fetch=lambda feed: list(listed), when="2026-12-19T12:00:00Z", jobs=jobs
    )


def _sim(a, b):
    return dedup.similarity(clean_posting_text(a.description_text), clean_posting_text(b))


def test_the_fixture_is_the_real_texts_the_report_measured():
    # The figures the report printed on 19 Dec: the reworded repost is under the recruiter
    # bar, and every different job reads plainly apart.
    assert _sim(SF, REAL["stored"]["432"]["text"]) == 1.0
    assert round(_sim(SF, SF_REWORDED.description_text), 3) == 0.217
    assert _sim(SF, SF_REWORDED.description_text) < dedup.RECRUITER_SAME_TITLE
    for p in (PRICING, BERLIN):
        assert _sim(SF, p.description_text) < 0.03
    for p in LISTED_2020:
        assert _sim(HARDWARE, p.description_text) < 0.03


def test_432_shows_only_under_san_francisco(conn, folded):
    assert _places(conn, folded) == {"Berlin", "San Francisco", "San Jose"}
    _run(conn, LISTED_432)
    assert _places(conn, folded) == {"San Francisco"}
    assert conn.execute("SELECT city FROM job WHERE id = ?", (folded,)).fetchone()[0] == (
        "San Francisco"
    )


def test_the_reworded_san_francisco_repost_stays_on_432_and_is_not_a_second_entry(conn, folded):
    lines = _run(conn, LISTED_432)
    assert _job_of(conn, SF_REWORDED) == folded
    assert any("kept on it, not plainly another job: da862873" in line for line in lines)
    construction = conn.execute(
        "SELECT COUNT(*) FROM job WHERE description_text LIKE '%construction documents%'"
    ).fetchone()[0]
    assert construction == 1


def test_the_berlin_and_pricing_jobs_get_jobs_of_their_own(conn, folded):
    lines = _run(conn, LISTED_432)
    berlin_job, pricing_job = _job_of(conn, BERLIN), _job_of(conn, PRICING)
    assert len({folded, berlin_job, pricing_job}) == 3
    assert "Berlin" in _places(conn, berlin_job)
    row = conn.execute(
        "SELECT description_text, first_seen FROM job WHERE id = ?", (pricing_job,)
    ).fetchone()
    assert "B2B pricing platform" in row["description_text"]
    # The moved sighting keeps the date it was first seen, and so does its new job.
    assert row["first_seen"] == "2026-11-04T06:01:11Z"
    assert lines[-1] == "2 sightings moved to their own job, 2 places taken off"


def test_432_keeps_its_own_posting_its_repost_and_its_copies_on_other_sites(conn, folded):
    _run(conn, LISTED_432)
    assert _sightings(conn, folded) == {
        SF.source_job_id,
        SF_REWORDED.source_job_id,
        "0vUDuC58iVvqNH65AAAAAA==",
        "11036572",
    }


def test_2020_shows_only_in_new_york_and_its_three_other_jobs_move_off(conn):
    job = _make_2020(conn)
    other = ingest_one(conn, SF_FDE, when="2026-12-10T06:00:00Z").job_id  # job 4649 live
    lines = _run(conn, LISTED_2020)
    assert _places(conn, job) == {"New York"}
    assert _sightings(conn, job) == {HARDWARE.source_job_id}
    moved = {_job_of(conn, p) for p in (MUNICH, NEW_YORK, BERLIN_FDE)}
    assert job not in moved and other not in moved and len(moved) == 3
    assert _job_of(conn, SF_FDE) == other
    assert any("its own posting is no longer listed; its stored text decides" in x for x in lines)
    assert lines[-1] == "3 sightings moved to their own job, 3 places taken off"


def test_the_run_touches_only_the_jobs_named(conn, folded):
    job = _make_2020(conn)
    _run(conn, LISTED_432 + LISTED_2020, jobs=(job,))
    assert _places(conn, folded) == {"Berlin", "San Francisco", "San Jose"}
    assert _job_of(conn, BERLIN) == folded
    assert _places(conn, job) == {"New York"}


def test_the_script_is_for_jobs_432_and_2020():
    assert _script().JOBS == (432, 2020)


def test_the_berlin_posting_joins_its_employers_own_job_when_there_is_one(conn, folded):
    # The Berlin posting is the same role as handly's job 1002, posted under handly's own
    # name; it may rightly join that job instead of becoming a new one.
    handly = dataclasses.replace(
        BERLIN, company="handly", source_job_id="h1", url="https://jobs.ashbyhq.com/handly/h1"
    )
    handly_job = ingest_one(conn, handly, when="2026-12-01T06:00:00Z").job_id
    _run(conn, LISTED_432)
    assert _job_of(conn, BERLIN) == handly_job


def test_a_sighting_no_longer_listed_stays_on_the_job(conn, folded):
    _run(conn, [SF, BERLIN])  # the pricing job and the repost have closed
    assert _job_of(conn, BERLIN) != folded
    assert _job_of(conn, PRICING) == folded
    assert _places(conn, folded) == {"San Francisco"}


def test_a_job_with_no_stored_text_is_left_alone(conn, folded):
    with conn:
        conn.execute("UPDATE job SET description_text = '' WHERE id = ?", (folded,))
    lines = _run(conn, LISTED_432)
    assert _job_of(conn, BERLIN) == folded
    assert "Berlin" in _places(conn, folded)
    assert any("no stored text says which posting it is; left alone" in x for x in lines)


def test_an_ordinary_employers_job_is_not_touched(conn):
    acme = [
        dataclasses.replace(p, company="Acme", source_job_id=sid, url=f"https://a/{sid}")
        for sid, p in (("a1", SF), ("a2", BERLIN))
    ]
    job = ingest_one(conn, acme[0], when="2026-11-20T06:00:00Z").job_id
    assert ingest_one(conn, acme[1], when="2026-11-21T06:00:00Z").job_id == job  # HIR-108
    feed = {"type": "ashby", "enabled": True, "token": "acme", "company": "Acme"}
    _script().split(conn, [feed], fetch=lambda f: acme, when="2026-12-19T12:00:00Z")
    assert _sightings(conn, job) == {"a1", "a2"}


def test_a_title_with_a_city_in_it_is_still_the_jobs_own_posting(conn):
    # HIR-964: the board's title "Founding AI Engineer - Munich" is stored tidied, as
    # "Founding AI Engineer". The same text under the two titles is one job, not two.
    munich = dataclasses.replace(
        SF, source_job_id="3dc0a0f8", location_raw="Munich", title=f"{SF.title} - Munich"
    )
    job = ingest_one(conn, SF, when="2026-11-20T06:00:00Z").job_id
    _fold(conn, job, munich, places=["Munich"])
    _fold(conn, job, BERLIN, places=["Berlin"])
    lines = _run(conn, [SF, munich, BERLIN])
    assert _sightings(conn, job) == {SF.source_job_id, munich.source_job_id}
    assert "Munich" in _places(conn, job)
    assert "Berlin" not in _places(conn, job)
    assert lines[-1] == "1 sightings moved to their own job, 1 places taken off"


def test_a_via_mark_keeps_the_ordinary_bar(conn):
    # Only a recruiter's own board has had its reposts measured (HIR-965): under a "via"
    # mark the reworded repost is not read as the job's own, though it is not split off.
    via = [dataclasses.replace(p, company="via Clera") for p in (SF, SF_REWORDED, BERLIN)]
    job = ingest_one(conn, via[0], when="2026-11-20T06:00:00Z").job_id
    _fold(conn, job, via[1])
    _fold(conn, job, via[2], places=["Berlin"])
    lines = _script().split(
        conn,
        [{"type": "ashby", "enabled": True, "token": "clera", "company": "via Clera"}],
        fetch=lambda feed: via[1:],
        when="2026-12-19T12:00:00Z",
    )
    assert _job_of(conn, via[1]) == job
    assert _job_of(conn, via[2]) != job
    assert any("kept on it, not plainly another job: da862873" in x for x in lines)


def test_a_failed_fetch_leaves_the_board_alone(conn, folded):
    def boom(feed):
        raise OSError("down")

    lines = _script().split(conn, [FEED], fetch=boom)
    assert any("fetch failed" in line for line in lines)
    assert len(_sightings(conn, folded)) == 6


def test_running_it_twice_changes_nothing_the_second_time(conn, folded):
    job = _make_2020(conn)
    listed = LISTED_432 + LISTED_2020
    _run(conn, listed)
    before = conn.execute("SELECT job_id, source_job_id FROM job_source ORDER BY id").fetchall()
    places = {j: _places(conn, j) for j in (folded, job)}
    lines = _run(conn, listed)
    after = conn.execute("SELECT job_id, source_job_id FROM job_source ORDER BY id").fetchall()
    assert [tuple(r) for r in before] == [tuple(r) for r in after]
    assert {j: _places(conn, j) for j in (folded, job)} == places
    assert lines[-1] == "0 sightings moved to their own job, 0 places taken off"


def test_the_next_poll_keeps_each_job_where_the_repair_put_it(conn, folded):
    _run(conn, LISTED_432)
    berlin_job = _job_of(conn, BERLIN)
    assert ingest_one(conn, BERLIN, when="2026-12-20T06:00:00Z").job_id == berlin_job
    assert ingest_one(conn, SF_REWORDED, when="2026-12-20T06:00:00Z").job_id == folded
    ingest_one(conn, SF, when="2026-12-20T06:00:00Z")
    assert _places(conn, folded) == {"San Francisco"}


def test_no_job_or_sighting_is_deleted(conn, folded):
    jobs = conn.execute("SELECT COUNT(*) FROM job").fetchone()[0]
    rows = conn.execute("SELECT COUNT(*) FROM job_source").fetchone()[0]
    _run(conn, LISTED_432)
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == jobs + 2
    assert conn.execute("SELECT COUNT(*) FROM job_source").fetchone()[0] == rows


def test_the_dry_run_writes_nothing(tmp_path, monkeypatch, capsys):
    path = tmp_path / "live.db"
    c = _db(path)
    job = _make_432(c)
    c.close()
    mod = _script()
    monkeypatch.setattr(mod, "JOBS", (job,))
    monkeypatch.setattr(mod.registry, "fetch", lambda feed: LISTED_432)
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
