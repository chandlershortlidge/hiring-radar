import importlib.util
import sqlite3
from pathlib import Path

import pytest

from app import db
from app.html_text import clean_posting_text, html_to_text
from tests.test_check import EXXETA_REQUIREMENTS, EXXETA_TASKS, exxeta_ld, page

_spec = importlib.util.spec_from_file_location(
    "refresh_split_postings_hir1124",
    Path(__file__).parent.parent / "scripts" / "refresh_split_postings_hir1124.py",
)
refresh_split = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(refresh_split)

URL = "https://jobs.exxeta.com/jobs/senior-ai-architect-agentic-platforms-all-genders/77aa"
TASKS_ONLY = clean_posting_text(html_to_text(EXXETA_TASKS))  # what the old reading stored
SPLIT_PAGE = page(ld=exxeta_ld(responsibilities=EXXETA_REQUIREMENTS))


def serve(markup):
    def fetch(url):
        return markup

    return fetch


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def _add_job(conn, *, url=URL, text=TASKS_ONLY):
    job = conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text,"
        " first_seen, last_seen, extracted_version, blank_extractions)"
        " VALUES ('Exxeta', 'Senior AI Architect', 'senior ai architect', 'Munich', 'Munich',"
        " ?, 't1', 't2', 'v1', 1)",
        (text,),
    ).lastrowid
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'url', NULL, ?, 't1', 't2')",
        (job, url),
    )
    conn.commit()
    return job


def _job(conn, job_id):
    return conn.execute(
        "SELECT description_text, extracted_version, blank_extractions, title, city"
        " FROM job WHERE id = ?",
        (job_id,),
    ).fetchone()


def test_split_posting_gains_its_requirements_and_is_read_again(conn):
    job = _add_job(conn)
    out = refresh_split.refresh(conn, fetch=serve(SPLIT_PAGE))
    assert [r["id"] for r in out["refreshed"]] == [job]
    assert out["refreshed"][0]["added"] == ["responsibilities"]
    row = _job(conn, job)
    assert row["description_text"].startswith(TASKS_ONLY)
    assert "fließend Deutsch" in row["description_text"]
    assert (row["extracted_version"], row["blank_extractions"]) == (None, 0)
    assert (row["title"], row["city"]) == ("Senior AI Architect", "Munich")  # untouched


def test_dry_run_changes_nothing(conn):
    job = _add_job(conn)
    out = refresh_split.refresh(conn, fetch=serve(SPLIT_PAGE), commit=False)
    assert len(out["refreshed"]) == 1
    assert "fließend Deutsch" in out["refreshed"][0]["text"]
    assert _job(conn, job)["description_text"] == TASKS_ONLY
    assert _job(conn, job)["extracted_version"] == "v1"


def test_second_run_leaves_the_job_alone(conn):
    _add_job(conn)
    refresh_split.refresh(conn, fetch=serve(SPLIT_PAGE))
    out = refresh_split.refresh(conn, fetch=serve(SPLIT_PAGE))
    assert out["refreshed"] == [] and len(out["unchanged"]) == 1


def test_whole_posting_in_description_is_left_alone(conn):
    whole = page(ld=exxeta_ld(description=EXXETA_TASKS + EXXETA_REQUIREMENTS))
    job = _add_job(conn, text=clean_posting_text(html_to_text(EXXETA_TASKS + EXXETA_REQUIREMENTS)))
    out = refresh_split.refresh(conn, fetch=serve(whole))
    assert out["refreshed"] == [] and [r["id"] for r in out["unchanged"]] == [job]


@pytest.mark.parametrize(
    "repeat", [lambda a, b: [a, b], lambda a, b: f"<p>{a}<br>{b}</p>"], ids=["list", "br"]
)
def test_field_repeating_the_descriptions_bullets_is_left_alone(conn, repeat):
    """HIR-1124 review, round 2: the stored text already holds every requirement, so the
    job is not rewritten and not read again."""
    a = "Mehrjährige Erfahrung mit Python und LLMs"
    b = "Du sprichst fließend Deutsch und Englisch"
    whole = f"{EXXETA_TASKS}<ul><li>{a}</li><li>{b}</li></ul>"
    stored = clean_posting_text(html_to_text(whole))
    job = _add_job(conn, text=stored)
    out = refresh_split.refresh(
        conn, fetch=serve(page(ld=exxeta_ld(description=whole, qualifications=repeat(a, b))))
    )
    assert out["refreshed"] == [] and [r["id"] for r in out["unchanged"]] == [job]
    assert _job(conn, job)["description_text"] == stored
    assert _job(conn, job)["extracted_version"] == "v1"


def test_text_from_elsewhere_is_left_alone(conn):
    """A stored text that is not the old reading (edited, or a fuller text found since)."""
    _add_job(conn, text=TASKS_ONLY + "\n\nA fuller text found later.")
    out = refresh_split.refresh(conn, fetch=serve(SPLIT_PAGE))
    assert out["refreshed"] == [] and len(out["unchanged"]) == 1


def test_board_api_links_are_not_fetched(conn):
    _add_job(conn, url="https://boards.greenhouse.io/acme/jobs/4012345")

    def no_fetch(url):
        raise AssertionError(f"fetched {url}")

    out = refresh_split.refresh(conn, fetch=no_fetch)
    assert all(out[k] == [] for k in out)


def test_unreachable_page_is_reported(conn):
    job = _add_job(conn)

    def gone(url):
        raise OSError("404")

    out = refresh_split.refresh(conn, fetch=gone)
    assert [r["id"] for r in out["failed"]] == [job]
    assert _job(conn, job)["description_text"] == TASKS_ONLY


def test_time_limit_leaves_the_rest_for_a_second_run(conn):
    first = _add_job(conn)
    second = _add_job(conn, url=URL + "-2")
    ticks = iter([0, 0, 10_000])  # start, first job in time, second past the limit
    out = refresh_split.refresh(conn, fetch=serve(SPLIT_PAGE), minutes=1, clock=lambda: next(ticks))
    assert [r["id"] for r in out["refreshed"]] == [first]
    assert [r["id"] for r in out["not_reached"]] == [second]
    assert _job(conn, second)["description_text"] == TASKS_ONLY


def test_two_short_runs_together_refresh_every_job(conn):
    """A run cut short by its time limit names where the next starts (review of HIR-1124)."""
    jobs = [_add_job(conn, url=f"{URL}-{n}") for n in range(4)]

    def two_pages_per_run():
        # start, then one tick per job: the first two in time, the rest past the limit
        return iter([0, 0, 0] + [10_000] * 10)

    ticks = two_pages_per_run()
    first = refresh_split.refresh(
        conn, fetch=serve(SPLIT_PAGE), minutes=1, clock=lambda: next(ticks)
    )
    assert [r["id"] for r in first["refreshed"]] == jobs[:2]
    assert [r["id"] for r in first["not_reached"]] == jobs[2:]
    after = refresh_split.resume_after(first)
    ticks = two_pages_per_run()
    second = refresh_split.refresh(
        conn, fetch=serve(SPLIT_PAGE), minutes=1, clock=lambda: next(ticks), after=after
    )
    assert [r["id"] for r in second["refreshed"]] == jobs[2:]
    assert second["not_reached"] == [] and refresh_split.resume_after(second) is None
    assert all("fließend Deutsch" in _job(conn, j)["description_text"] for j in jobs)


def test_another_writer_is_not_blocked_while_pages_are_fetched(conn, tmp_path):
    """HIR-1124 review, round 3: the repair held the write lock from its first refreshed job
    to the end of the run, across every remaining page fetch, so the server's writes failed
    with "database is locked". Now nothing is written until every page is fetched."""
    jobs = [_add_job(conn, url=f"{URL}-{n}") for n in range(3)]
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) > 1:  # the 2nd and 3rd page: the server writes meanwhile
            assert not conn.in_transaction
            server = sqlite3.connect(tmp_path / "t.db", timeout=0.5)
            server.execute("UPDATE job SET last_seen = ? WHERE id = ?", (f"t{len(calls)}", jobs[0]))
            server.commit()
            server.close()
        return SPLIT_PAGE

    out = refresh_split.refresh(conn, fetch=fetch)
    assert len(calls) == 3
    assert [r["id"] for r in out["refreshed"]] == jobs and out["failed"] == []
    assert all("fließend Deutsch" in _job(conn, j)["description_text"] for j in jobs)


def test_text_the_server_changed_during_fetching_is_not_overwritten(conn, tmp_path):
    jobs = [_add_job(conn, url=f"{URL}-{n}") for n in range(3)]
    servers_text = TASKS_ONLY + "\n\nA fuller text the server found meanwhile."
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) == 2:
            server = sqlite3.connect(tmp_path / "t.db", timeout=0.5)
            server.execute(
                "UPDATE job SET description_text = ? WHERE id = ?", (servers_text, jobs[1])
            )
            server.commit()
            server.close()
        return SPLIT_PAGE

    out = refresh_split.refresh(conn, fetch=fetch)
    assert [r["id"] for r in out["refreshed"]] == [jobs[0], jobs[2]]
    assert [r["id"] for r in out["failed"]] == [jobs[1]]
    assert "changed meanwhile" in out["failed"][0]["error"]
    assert _job(conn, jobs[1])["description_text"] == servers_text
    assert _job(conn, jobs[1])["extracted_version"] == "v1"


def test_open_transaction_is_refused(conn):
    job = _add_job(conn)
    conn.execute("UPDATE job SET last_seen = 't3' WHERE id = ?", (job,))
    with pytest.raises(AssertionError, match="open transaction"):
        refresh_split.refresh(conn, fetch=serve(SPLIT_PAGE))
    conn.rollback()
