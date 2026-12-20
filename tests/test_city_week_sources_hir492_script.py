"""scripts/city_week_sources_hir492.py: counts a city's new jobs per week by the source
that first found them, lists the city's Google for Jobs runs, writes nothing even with
--apply, and passes the repair workflow's guard."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

SCRIPT = "city_week_sources_hir492.py"


def add_job(c, job_id, first_seen, place, sources):
    c.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
        " first_seen, last_seen) VALUES (?, 'Acme', 'ML Engineer', 'x', ?, ?, 'text', ?, ?)",
        (job_id, place, place, first_seen, first_seen),
    )
    c.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place))
    for i, (source, seen) in enumerate(sources):
        c.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, 'https://example.com', ?, ?)",
            (job_id, source, f"{job_id}-{i}", seen, seen),
        )


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    sf = "San Francisco"
    # before week (19-25 Nov): two company-page jobs
    add_job(c, 1, "2026-11-20T10:00:00Z", sf, [("ashby", "2026-11-20T10:00:00Z")])
    add_job(c, 2, "2026-11-25T23:59:00Z", sf, [("greenhouse", "2026-11-25T23:59:00Z")])
    # after week (29 Nov - 5 Dec): one Google first, one company page later also on Google
    add_job(c, 3, "2026-11-29T15:00:00Z", sf, [("jsearch", "2026-11-29T15:00:00Z")])
    add_job(
        c,
        4,
        "2026-12-05T08:00:00Z",
        sf,
        [("ashby", "2026-12-05T08:00:00Z"), ("jsearch", "2026-12-05T15:00:00Z")],
    )
    # outside both weeks, and another city in the week: not counted
    add_job(c, 5, "2026-12-06T00:00:00Z", sf, [("ashby", "2026-12-06T00:00:00Z")])
    add_job(c, 6, "2026-11-30T00:00:00Z", "New York", [("jsearch", "2026-11-30T00:00:00Z")])
    for day, label, ok, seen, err in (
        ("2026-11-29", "jsearch:AI engineer in San Francisco", 1, 10, None),
        ("2026-11-30", "jsearch:machine learning engineer in San Francisco", 0, 0, "HTTP 429"),
        ("2026-11-30", "jsearch:AI engineer in New York", 1, 9, None),
    ):
        c.execute(
            "INSERT INTO feed_run (day, ran_at, label, kind, ok, seen, error)"
            " VALUES (?, ? || 'T15:00:00Z', ?, 'search', ?, ?, ?)",
            (day, day, label, ok, seen, err),
        )
    c.commit()
    c.close()
    return p


def run(path, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / SCRIPT), *args],
        env={**os.environ, "HIRING_RADAR_DB": str(path)},
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_counts_each_week_by_first_source(path):
    out = run(path)
    before, after = out.split("\n\n")[:2]
    assert "San Francisco, 19 Nov to 25 Nov (UTC): 2 new jobs" in before
    assert "company job pages: 2" in before
    assert "found by Google for Jobs at all (first or later): 0" in before
    assert "San Francisco, 29 Nov to 05 Dec (UTC): 2 new jobs" in after
    assert "Google for Jobs: 1" in after
    assert "company job pages: 1" in after
    assert "found by Google for Jobs at all (first or later): 2" in after


def test_lists_only_the_citys_google_runs_with_errors(path):
    out = run(path)
    assert "jsearch:AI engineer in San Francisco: 10 postings returned, ok" in out
    assert (
        "machine learning engineer in San Francisco: 0 postings returned, FAILED: HTTP 429" in out
    )
    assert "New York" not in out


def test_other_city_and_week(path):
    out = run(path, "--city", "New York", "--week", "2026-11-29")
    assert "New York, 29 Nov to 05 Dec (UTC): 1 new jobs" in out
    assert "jsearch:AI engineer in New York: 9 postings returned, ok" in out


def test_writes_nothing_even_with_apply(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert "read only: nothing written" in run(path, "--apply")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


def test_passes_the_repair_guard():
    assert repair_guard.check(SCRIPT) is None


def test_a_week_with_no_search_runs_says_they_may_have_been_skipped_for_the_cap(path):
    """HIR-1186: a search skipped for the month's request cap writes no row, so "none
    recorded" alone would read as if nothing was tried."""
    out = run(path, "--week", "2026-10-01")
    assert "none recorded (a search skipped because the month's request cap was reached" in out
