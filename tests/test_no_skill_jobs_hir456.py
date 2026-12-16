import importlib.util
from pathlib import Path

import pytest

from app import db

_spec = importlib.util.spec_from_file_location(
    "no_skill_jobs_hir456", Path(__file__).parent.parent / "scripts" / "no_skill_jobs_hir456.py"
)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def _add_job(
    conn, *, job_id=None, chars=2000, version="x2-abc", skills=0, url=None, source="jsearch"
):
    job = conn.execute(
        "INSERT INTO job (id, company, title, title_key, city, description_text, first_seen,"
        " last_seen, extracted_version, german)"
        " VALUES (?, 'Acme', 'MLOps Engineer', 'mlops engineer', 'Berlin', ?, 't1', 't2', ?, 'required')",
        (job_id, "x" * chars, version),
    ).lastrowid
    for i in range(skills):
        conn.execute(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
            " taxonomy_version, extractor_version) VALUES (?, ?, 'required', 'q', 1, 'v1')",
            (job, f"skill-{i}"),
        )
    if url is not None or source is not None:
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, 't1', 't2')",
            (job, source, f"s{job}", url),
        )
    conn.commit()
    return job


def _version(conn, job):
    return conn.execute("SELECT extracted_version FROM job WHERE id=?", (job,)).fetchone()[0]


def test_counts_no_skill_jobs_by_site_and_length(conn):
    _add_job(conn, chars=300, url="https://www.jobleads.com/us/job/1")
    _add_job(conn, chars=500, url="https://www.jobleads.com/us/job/2")
    _add_job(conn, chars=3000, url="https://www.energyjobline.com/job/3")
    _add_job(conn, chars=3000, url="https://www.jobleads.com/us/job/4", skills=2)  # has skills
    _add_job(conn, chars=100, version="legacy", url="https://x.org/5")  # legacy import
    _add_job(conn, chars=100, version=None, url="https://x.org/6")  # not read yet
    _add_job(conn, chars=100, source=None)  # no sighting at all
    counts = script.no_skill_counts(conn)
    lo, mid, hi = script.BANDS
    assert dict(counts["by_site"]["jobleads.com"]) == {lo: 1, mid: 1}
    assert dict(counts["by_site"]["energyjobline.com"]) == {hi: 1}
    assert dict(counts["by_site"]["(no source)"]) == {lo: 1}
    assert set(counts["by_site"]) == {"jobleads.com", "energyjobline.com", "(no source)"}
    assert counts["total"] == {lo: 2, mid: 1, hi: 1}


def test_site_falls_back_to_the_source_name():
    assert script.site(None, "greenhouse") == "greenhouse"
    assert (
        script.site("https://boards.greenhouse.io/acme/1", "greenhouse") == "boards.greenhouse.io"
    )


def test_requeues_job_1823_when_its_text_is_long_enough(conn):
    job = _add_job(conn, job_id=1823, chars=script.MIN_TEXT_CHARS)
    assert "back in the reading queue" in script.requeue(conn)
    assert _version(conn, job) is None
    assert conn.execute("SELECT blank_extractions FROM job WHERE id=?", (job,)).fetchone()[0] == 0


def test_leaves_a_fragment_alone(conn):
    job = _add_job(conn, job_id=1823, chars=script.MIN_TEXT_CHARS - 1)
    assert "fragment" in script.requeue(conn)
    assert _version(conn, job) == "x2-abc"


def test_dry_run_changes_nothing_and_never_deletes(conn, capsys):
    job = _add_job(conn, job_id=1823, chars=2000, url="https://www.energyjobline.com/job/1823")
    script.print_report(conn)
    out = capsys.readouterr().out
    assert "energyjobline.com" in out and "2000 characters" in out
    assert _version(conn, job) == "x2-abc"
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 1


def test_missing_job_is_reported_not_fatal(conn, capsys):
    script.print_report(conn)
    assert "not stored" in capsys.readouterr().out
    assert "not stored" in script.requeue(conn)


def test_the_repair_workflow_accepts_it():
    from scripts import repair_guard

    assert repair_guard.check("no_skill_jobs_hir456.py") is None
