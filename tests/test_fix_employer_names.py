"""Stored jobs get the employer's name new postings now get, and nothing else changes (HIR-539)."""

import importlib.util
from pathlib import Path

import pytest

from app import db

_spec = importlib.util.spec_from_file_location(
    "fix_employer_names", Path(__file__).parent.parent / "scripts" / "fix_employer_names.py")
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

NOW = "2026-12-02T00:00:00Z"


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def _add(conn, company, text="jd", title="ML Engineer", url=None):
    job = conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text, first_seen, last_seen)"
        " VALUES (?, ?, ?, 'Berlin', 'Berlin', ?, ?, ?)", (company, title, title.lower(), text, NOW, NOW)).lastrowid
    conn.execute("INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
                 " VALUES (?, 'url', NULL, ?, ?, ?)", (job, url, NOW, NOW))
    conn.commit()
    return job


def _company(conn, job):
    return conn.execute("SELECT company FROM job WHERE id = ?", (job,)).fetchone()[0]


def test_dry_run_lists_and_writes_nothing(conn):
    job = _add(conn, "Loomans & Matz AG", "On behalf of KPMG we are hiring.")
    found = script.renames(conn)
    script.apply(conn, found, commit=False)
    assert [(c["id"], c["new"]) for c in found] == [(job, "KPMG")]
    assert _company(conn, job) == "Loomans & Matz AG"


def test_apply_renames_reposters_and_tidies_names_and_leaves_the_rest(conn):
    hrt = _add(conn, "wehrtyou", "Hudson River Trading brings a scientific approach.",
               url="https://www.hudsonrivertrading.com/careers/job/1")
    cisco = _add(conn, "020 Cisco Systems, Inc.")
    vinted = _add(conn, "Vinteden", "Vinted is Europe's largest marketplace.")
    kept = _add(conn, "Primetime", "We are hiring for a fast-growing scale-up.")
    fine = _add(conn, "Acme Robotics", "Join Melotech is not our name.")
    script.apply(conn, script.renames(conn), commit=True)
    assert [_company(conn, j) for j in (hrt, cisco, vinted, kept, fine)] == [
        "Hudson River Trading", "Cisco Systems, Inc.", "Vinted", "Primetime", "Acme Robotics"]
    assert script.renames(conn) == []          # a second run finds nothing


def test_a_rename_that_makes_two_jobs_alike_is_listed(conn):
    reposted = _add(conn, "SportsTechJobs", "Flo Health is looking for an ML Engineer.")
    direct = _add(conn, "Flo Health", "Our ML team.")
    found = script.renames(conn)
    script.apply(conn, found, commit=True)
    assert script.now_alike(conn, {c["id"] for c in found}) == [(reposted, direct)]
