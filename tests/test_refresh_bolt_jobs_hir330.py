import importlib.util
from pathlib import Path

import pytest

from app import db
from tests.test_check import BOLT_URL, assert_bolt_description, bolt_page, bolt_rsc_props, next_f

_spec = importlib.util.spec_from_file_location(
    "refresh_bolt_jobs_hir330",
    Path(__file__).parent.parent / "scripts" / "refresh_bolt_jobs_hir330.py",
)
refresh_bolt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(refresh_bolt)

MENU_TEXT = "Senior Data Scientist, Delivery Consumer Discovery\nData\nBerlin\nRides Food Scooters"


def full_page(url):
    assert url == BOLT_URL, url
    return bolt_page(next_f(bolt_rsc_props()))


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def _add_job(conn, *, url=BOLT_URL, source="url", text=MENU_TEXT, version="v1", blank=1):
    """A stored job; by default job 759's shape: the menu text, already read, no skills."""
    job = conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text,"
        " first_seen, last_seen, extracted_version, blank_extractions)"
        " VALUES ('Bolt', 'Senior Data Scientist', 'senior data scientist', 'Berlin', 'Berlin',"
        " ?, 't1', 't2', ?, ?)",
        (text, version, blank),
    ).lastrowid
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, ?, ?, ?, 't1', 't2')",
        (job, source, None if source == "url" else f"id-{job}", url),
    )
    conn.commit()
    return job


def _job(conn, job_id):
    return conn.execute(
        "SELECT description_text, extracted_version, blank_extractions, title, city"
        " FROM job WHERE id = ?",
        (job_id,),
    ).fetchone()


def test_menu_text_is_replaced_and_the_job_goes_back_to_be_read(conn):
    job = _add_job(conn)
    out = refresh_bolt.refresh(conn, fetch=full_page)
    assert [r["id"] for r in out["refreshed"]] == [job]
    row = _job(conn, job)
    assert_bolt_description(row["description_text"])
    assert (row["extracted_version"], row["blank_extractions"]) == (None, 0)
    assert (row["title"], row["city"]) == ("Senior Data Scientist", "Berlin")  # untouched


def test_dry_run_changes_nothing(conn):
    job = _add_job(conn)
    out = refresh_bolt.refresh(conn, fetch=full_page, commit=False)
    assert len(out["refreshed"]) == 1
    assert _job(conn, job)["description_text"] == MENU_TEXT
    assert _job(conn, job)["extracted_version"] == "v1"


def test_second_run_leaves_the_job_alone(conn):
    _add_job(conn)
    refresh_bolt.refresh(conn, fetch=full_page)
    out = refresh_bolt.refresh(conn, fetch=full_page)
    assert out["refreshed"] == [] and len(out["unchanged"]) == 1


def test_page_without_data_or_unreachable_changes_nothing(conn):
    job = _add_job(conn)

    def no_data(url):
        return bolt_page("")

    out = refresh_bolt.refresh(conn, fetch=no_data)
    assert out["unchanged"][0]["how"] == "page-text"

    def gone(url):
        raise OSError("HTTP Error 404: Not Found")

    out = refresh_bolt.refresh(conn, fetch=gone)
    assert "404" in out["failed"][0]["error"]
    assert _job(conn, job)["description_text"] == MENU_TEXT


def test_other_links_are_not_fetched(conn):
    _add_job(conn, url="https://careers.example.com/jobs/1")

    def no_fetch(url):
        raise AssertionError(url)

    assert refresh_bolt.refresh(conn, fetch=no_fetch) == {
        "refreshed": [],
        "unchanged": [],
        "failed": [],
    }


def test_repair_workflow_accepts_the_script():
    from scripts import repair_guard

    assert repair_guard.check("refresh_bolt_jobs_hir330.py") is None
