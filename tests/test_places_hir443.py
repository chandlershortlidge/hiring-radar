"""HIR-443: repair script inspects bjak's jobs and removes `Remote (EU)` from stored jobs
whose text requires office days, recording each removal so later sightings stay clean."""

import importlib.util
from pathlib import Path

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

_spec = importlib.util.spec_from_file_location(
    "fix_places_hir443", Path(__file__).parent.parent / "scripts" / "fix_places_hir443.py"
)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

R = geo.REMOTE_EU
NOW = "2026-12-24T12:00:00Z"


def _add_job(
    conn,
    job_id,
    company,
    title,
    location_raw,
    text,
    places,
    *,
    source="ashby",
    url=None,
    duplicate_of=None,
):
    city = places[0] if places else None
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text, "
        "duplicate_of, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (job_id, company, title, title.lower(), city, location_raw, text, duplicate_of, NOW, NOW),
    )
    for p in places:
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (job_id, source, f"sid-{job_id}", url or f"https://example.com/{job_id}", NOW, NOW),
    )
    conn.commit()


def _places(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def _city(conn, job_id):
    return conn.execute("SELECT city FROM job WHERE id = ?", (job_id,)).fetchone()[0]


def _removed(conn, job_id):
    return {
        r[0]
        for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job_id,))
    }


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "hir443.db")
    db.migrate(c)
    _add_job(
        c,
        1327,
        "bjakcareer",
        "Applied AI Engineer",
        "London",
        "You will work from our London office at least three days a week.",
        ["London", R],
    )
    _add_job(
        c,
        1324,
        "bjakcareer",
        "Android Developer",
        "London",
        "You are expected to work from our United Kingdom office at least 3 days per week.",
        [R, "London"],
    )
    _add_job(
        c,
        2001,
        "OtherCo",
        "ML Engineer",
        "Berlin",
        "This is a hybrid role with 3 office days a week in Berlin.",
        ["Berlin", R],
        source="greenhouse",
    )
    _add_job(
        c,
        2002,
        "ThirdCo",
        "AI Engineer",
        "Remote",
        "We expect you on-site four days a week.",
        [R],
        source="lever",
    )
    _add_job(
        c,
        2003,
        "RemoteCo",
        "Senior AI Engineer",
        "Remote (EU)",
        "Fully remote across Europe. Optional: 2 office days a week.",
        [R],
        source="ashby",
    )
    _add_job(
        c,
        2004,
        "ZeroCo",
        "AI Engineer",
        "Remote (EU)",
        "Fully remote across Europe; 0-2 office days a week.",
        [R],
        source="ashby",
    )
    _add_job(
        c,
        2005,
        "DupCo",
        "AI Engineer",
        "London",
        "You will work from our London office at least three days a week.",
        ["London", R],
        duplicate_of=1327,
    )
    return c


def test_office_time_snippet_matches_required_office_time():
    samples = [
        "You will work from our London office at least three days a week.",
        "This is a hybrid role with 3 office days a week in Berlin.",
        "We expect you on-site four days a week.",
        "Fully remote across Europe. Optional: 2 office days a week.",
        "Fully remote across Europe; 0 office days a week.",
        "Fully remote across Europe; 0-2 office days a week.",
        "Remote across Europe. 2-3 office days a week (optional).",
        "Remote across Europe. We do not have 3 office days a week.",
        "On-site 3 days/week.",
        "You can work from our London office 3 days a week if you like.",
        "Plain remote role across the EU.",
    ]
    for s in samples:
        assert (script.office_time_snippet(s) is not None) == geo.required_office_time(s), s


def test_dry_run_inspects_and_writes_nothing(conn):
    found, counts, lines = script.fix(conn, commit=False, when=NOW)
    assert [c["id"] for c in found] == [1324, 1327, 2001, 2002]
    assert counts == {
        "remote_eu_total": 6,
        "remote_eu_with_city": 3,
        "matched_total": 4,
        "matched_with_city": 3,
    }
    assert any(line.startswith("bjak job 1327:") for line in lines)
    assert any(line.startswith("bjak job 1323: not found") for line in lines)
    assert _places(conn, 1327) == {"London", R}
    assert _places(conn, 1324) == {"London", R}
    assert _city(conn, 1324) == R
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 0


def test_apply_removes_remote_eu_updates_city_and_records_removal(conn):
    jobs_before = conn.execute("SELECT COUNT(*) FROM job").fetchone()[0]
    found, _, lines = script.fix(conn, commit=True, when=NOW)
    assert [c["id"] for c in found] == [1324, 1327, 2001, 2002]
    assert _places(conn, 1327) == {"London"} and _city(conn, 1327) == "London"
    assert _places(conn, 1324) == {"London"} and _city(conn, 1324) == "London"
    assert _places(conn, 2001) == {"Berlin"} and _city(conn, 2001) == "Berlin"
    assert _places(conn, 2002) == set() and _city(conn, 2002) is None
    assert _places(conn, 2003) == {R} and _places(conn, 2004) == {R}
    assert _places(conn, 2005) == {"London", R}  # duplicate left alone
    assert all(_removed(conn, j) == {R} for j in (1324, 1327, 2001, 2002))
    assert _removed(conn, 2003) == set()
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == jobs_before
    assert lines[-1] == "untagged: 4 job(s)"

    # Safe to run twice.
    found2, _, _ = script.fix(conn, commit=True, when=NOW)
    assert found2 == []


def test_later_sighting_cannot_readd_remote_eu(conn):
    script.fix(conn, commit=True, when=NOW)
    _add_places(
        conn,
        1327,
        Posting(
            "ashby", "twin", "https://example.com/t", "bjakcareer", "Applied AI", "Remote", "x"
        ),
    )
    assert _places(conn, 1327) == {"London"}


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir443.py") is None
