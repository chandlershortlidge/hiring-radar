"""HIR-621: an employer's different roles folded into one job are split back out.

The ingest test is the ticket's first "Done when": two postings listed side by side on one
Greenhouse board, with different ids and titles, become two jobs. The rest run the
stored-job repair (scripts/split_folded_roles_hir621.py) on a scratch database, with the
board's fetch replaced by a fixed list, so no network is used."""

import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

from app import db
from app.ingest import ingest
from app.sources import Posting

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

BODY = (
    "you will work with customers to build and productionize solutions to their data & AI "
    "challenges using the Databricks platform. You will own the architecture, lead design "
    "decisions, and implement end-to-end systems spanning data engineering, AI, and "
    "application development. We work cross-functionally to shape long-term strategic "
    "priorities and initiatives alongside engineering, product, and developer relations. "
    "FDEs deliver with customer empathy, integrating with client systems, training, and other "
    "technical needs to help customers get most value out of their data. This is a hands-on, "
    "customer-facing role for builders who thrive at the intersection of technology and "
    "business impact. Comfortable writing code in either Python, Scala, JavaScript/TypeScript."
)
FEED = {"type": "greenhouse", "enabled": True, "token": "databricks", "company": "databricks"}


def _gh(sid, title, location, first="As a Forward Deployed Engineer (FDE)"):
    return Posting(
        "greenhouse",
        sid,
        f"https://databricks.com/company/careers/open-positions/job?gh_jid={sid}",
        "Databricks",
        title,
        location,
        f"{first} {BODY}",
    )


EMEA = _gh(
    "8439047002",
    "Forward Deployed Engineer - Emerging Enterprise & DNB",
    "London, United Kingdom",
    "As a Forward Deployed Engineer (FDE) for the Emerging Enterprise & Digital Natives "
    "business in EMEA.",
)
STAFF_BERLIN = _gh("8653264002", "Staff Forward Deployed Engineer", "Berlin, Germany")
STAFF_MUNICH = _gh("8653264003", "Staff Forward Deployed Engineer", "Munich, Germany")
EMEA_AMSTERDAM = _gh(
    "8439047003",
    "Forward Deployed Engineer - Emerging Enterprise & DNB",
    "Amsterdam, Netherlands",
    "As a Forward Deployed Engineer (FDE) for the Emerging Enterprise & Digital Natives "
    "business in EMEA.",
)
CLOSED = "8000000001"  # a sighting the board no longer lists


def _script():
    spec = importlib.util.spec_from_file_location(
        "split621", ROOT / "scripts" / "split_folded_roles_hir621.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def _jobs(conn):
    return {r["title"]: r["id"] for r in conn.execute("SELECT id, title FROM job")}


def _places(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def _sightings(conn, job_id):
    return {
        r[0]
        for r in conn.execute("SELECT source_job_id FROM job_source WHERE job_id = ?", (job_id,))
    }


def _fold(conn, job_id, p, first_seen="2026-12-03T07:54:58Z", places=()):
    """What ingest did before HIR-718: the posting stored as one more sighting of job_id."""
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


@pytest.fixture
def folded(conn):
    """Job 'EMEA' holding the two Staff postings, as on the live site."""
    ingest(conn, [EMEA], when="2026-11-26T06:00:00Z")
    job = _jobs(conn)[EMEA.title]
    _fold(conn, job, STAFF_BERLIN, places=["Berlin"])
    _fold(conn, job, STAFF_MUNICH, places=["Munich"])
    return job


def _run(conn, listed):
    return _script().split(conn, [FEED], fetch=lambda feed: list(listed))


# --- ingest ------------------------------------------------------------------------------


def test_two_postings_on_one_board_with_different_ids_and_titles_are_two_jobs(conn):
    r = ingest(conn, [EMEA, STAFF_BERLIN], when="2026-12-03T07:54:58Z")
    assert r.new == 2
    assert set(_jobs(conn)) == {EMEA.title, STAFF_BERLIN.title}


# --- the stored-job repair ---------------------------------------------------------------


def test_the_staff_role_is_split_out_into_a_job_of_its_own(conn, folded):
    lines = _run(conn, [EMEA, STAFF_BERLIN, STAFF_MUNICH])
    jobs = _jobs(conn)
    staff = jobs[STAFF_BERLIN.title]
    assert staff != folded
    assert _sightings(conn, folded) == {EMEA.source_job_id}
    # One role posted once per city stays one job, counted under each city (HIR-289).
    assert _sightings(conn, staff) == {STAFF_BERLIN.source_job_id, STAFF_MUNICH.source_job_id}
    assert _places(conn, staff) == {"Berlin", "Munich"}
    assert _places(conn, folded) == {"London"}
    assert "2 sightings split out" in lines[-1]


def test_the_split_out_job_keeps_the_date_it_was_first_seen(conn, folded):
    _run(conn, [EMEA, STAFF_BERLIN, STAFF_MUNICH])
    staff = _jobs(conn)[STAFF_BERLIN.title]
    first = conn.execute("SELECT first_seen FROM job WHERE id = ?", (staff,)).fetchone()[0]
    assert first == "2026-12-03T07:54:58Z"


def test_a_link_check_of_the_staff_posting_finds_the_new_job(conn, folded):
    _run(conn, [EMEA, STAFF_BERLIN, STAFF_MUNICH])
    row = conn.execute(
        "SELECT job_id FROM job_source WHERE source = 'greenhouse' AND source_job_id = ?",
        (STAFF_BERLIN.source_job_id,),
    ).fetchone()
    assert row[0] == _jobs(conn)[STAFF_BERLIN.title]


def test_the_same_role_in_another_city_stays_on_the_job(conn, folded):
    _fold(conn, folded, EMEA_AMSTERDAM, places=["Amsterdam"])
    _run(conn, [EMEA, EMEA_AMSTERDAM, STAFF_BERLIN, STAFF_MUNICH])
    assert _sightings(conn, folded) == {EMEA.source_job_id, EMEA_AMSTERDAM.source_job_id}
    assert "Amsterdam" in _places(conn, folded)


def test_a_sighting_no_longer_listed_is_left_and_the_places_stay(conn, folded):
    _fold(conn, folded, _gh(CLOSED, "Gone", "Paris"))
    lines = _run(conn, [EMEA, STAFF_BERLIN, STAFF_MUNICH])
    assert _sightings(conn, folded) == {EMEA.source_job_id, CLOSED}
    assert {"Berlin", "Munich"} <= _places(conn, folded)
    assert any("places left as they are" in line for line in lines)


def test_nothing_is_split_when_the_jobs_own_posting_is_not_listed(conn, folded):
    lines = _run(conn, [STAFF_BERLIN, STAFF_MUNICH])
    assert len(_sightings(conn, folded)) == 3
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 1
    assert any("own posting is not listed" in line for line in lines)


def test_a_failed_fetch_leaves_the_board_alone(conn, folded):
    def boom(feed):
        raise OSError("down")

    lines = _script().split(conn, [FEED], fetch=boom)
    assert len(_sightings(conn, folded)) == 3
    assert any("fetch failed" in line for line in lines)


def test_running_it_twice_changes_nothing_the_second_time(conn, folded):
    _run(conn, [EMEA, STAFF_BERLIN, STAFF_MUNICH])
    before = conn.execute("SELECT job_id, source_job_id FROM job_source ORDER BY id").fetchall()
    lines = _run(conn, [EMEA, STAFF_BERLIN, STAFF_MUNICH])
    after = conn.execute("SELECT job_id, source_job_id FROM job_source ORDER BY id").fetchall()
    assert [tuple(r) for r in before] == [tuple(r) for r in after]
    assert lines[-1] == "0 sightings split out"


def test_the_survey_lists_jobs_with_more_than_five_sightings_from_one_board(conn, folded):
    for i in range(4):
        _fold(conn, folded, _gh(f"77700{i}", f"Role {i}", "Berlin"))
    lines = _script().survey(conn)
    assert lines == [f"job {folded} Databricks · {EMEA.title}: 7 greenhouse sightings"]


def test_the_dry_run_writes_nothing(tmp_path, monkeypatch, capsys):
    path = tmp_path / "live.db"
    c = db.connect(path)
    db.migrate(c)
    ingest(c, [EMEA], when="2026-11-26T06:00:00Z")
    job = _jobs(c)[EMEA.title]
    _fold(c, job, STAFF_BERLIN, places=["Berlin"])
    c.close()
    mod = _script()
    monkeypatch.setattr(mod.registry, "fetch", lambda feed: [EMEA, STAFF_BERLIN])
    monkeypatch.setattr(mod.split, "__defaults__", (lambda feed: [EMEA, STAFF_BERLIN],))
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    monkeypatch.setattr(sys, "argv", ["split"])
    mod.main()
    out = capsys.readouterr().out
    assert "[dry run] job" in out and "1 sightings split out" in out
    after = sqlite3.connect(path)
    assert after.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 1
    assert after.execute("SELECT COUNT(*) FROM job_source").fetchone()[0] == 2


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("split_folded_roles_hir621.py") is None


# --- HIR-878: a split-out role never lands in another wrong job ----------------------------

FINSERV_MUNICH = _gh(
    "8653264099", "Sr. Forward Deployed Engineer (FDE) - Financial Services", "Munich, Germany"
)


def _split_one_into_a_world_with(conn, folded, other):
    """Store `other` (a similar Databricks job with another title, not on today's board),
    fold the Financial Services role into the EMEA job, and run the repair."""
    ingest(conn, [other], when="2026-11-20T06:00:00Z")
    other_job = _jobs(conn)[other.title]
    _fold(conn, folded, FINSERV_MUNICH, places=["Munich"])
    lines = _run(conn, [EMEA, STAFF_BERLIN, STAFF_MUNICH, FINSERV_MUNICH])
    return other_job, lines


def _assert_own_job(conn, folded, other_job, lines):
    own = _jobs(conn)[FINSERV_MUNICH.title]
    assert own not in (folded, other_job)
    assert _sightings(conn, own) == {FINSERV_MUNICH.source_job_id}
    assert "Munich" not in _places(conn, other_job)
    repost = conn.execute("SELECT repost_count FROM job WHERE id = ?", (other_job,)).fetchone()
    assert repost[0] == 0
    assert any(f"→ job {own} {FINSERV_MUNICH.title!r} (new)" in line for line in lines)


def test_a_split_out_role_does_not_join_a_similar_closed_job(conn, folded):
    closed = _gh(
        "8000000777", "Senior Forward Deployed Engineer - Healthcare", "London, United Kingdom"
    )
    other_job, lines = _split_one_into_a_world_with(conn, folded, closed)
    _assert_own_job(conn, folded, other_job, lines)


def test_a_split_out_role_does_not_join_a_similar_job_known_only_from_search(conn, folded):
    searched = Posting(
        "jsearch",
        "js-1",
        "https://example.com/databricks-fde-healthcare",
        "Databricks",
        "Senior Forward Deployed Engineer - Healthcare",
        "London, United Kingdom",
        f"As a Forward Deployed Engineer (FDE) {BODY}",
    )
    other_job, lines = _split_one_into_a_world_with(conn, folded, searched)
    _assert_own_job(conn, folded, other_job, lines)


def test_a_split_out_role_joins_a_closed_job_with_the_same_title(conn, folded):
    closed_staff = _gh("8000000888", "Staff Forward Deployed Engineer", "Amsterdam, Netherlands")
    ingest(conn, [closed_staff], when="2026-11-20T06:00:00Z")
    staff = _jobs(conn)[STAFF_BERLIN.title]
    lines = _run(conn, [EMEA, STAFF_BERLIN, STAFF_MUNICH])
    assert _sightings(conn, staff) == {
        closed_staff.source_job_id,
        STAFF_BERLIN.source_job_id,
        STAFF_MUNICH.source_job_id,
    }
    assert any(f"→ job {staff} {STAFF_BERLIN.title!r} (merged)" in line for line in lines)
