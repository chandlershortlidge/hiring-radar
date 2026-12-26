"""Thin, already-read postings with zero skills stay off public reads (HIR-456).

Job 1823 (Energy Jobline, 816 chars, generic intro only, 0 skills) was read into zero
skills and still showed on the dashboard with no fit score. Hiding read, non-legacy,
thin (< THIN_CHARS) postings with zero skill_mention rows keeps them off public reads
with zero row deletions while leaving unread jobs, legacy jobs, full-length jobs, and
thin jobs with >= 1 skill visible — and keeping them visible to `full_text.thin_jobs()`.
"""

import pytest

from app import db, full_text, queries

NOW = "2026-12-26T12:00:00Z"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    db.migrate(c)
    return c


def _add_job(
    conn,
    job_id,
    *,
    text,
    extracted_version="x2-test",
    read_version="x2-test",
    skills=(),
    source="jsearch",
    url="https://www.energyjobline.com/job/senior-mlops-llmops-engineer-32318045",
):
    conn.execute(
        "INSERT INTO job (id, company, title, location_raw, city, description_text,"
        " first_seen, last_seen, extracted_version, read_version)"
        " VALUES (?, 'via Energy Jobline ZR', 'Senior MLOps Engineer', 'Berlin', 'Berlin',"
        " ?, ?, ?, ?, ?)",
        (job_id, text, NOW, NOW, extracted_version, read_version),
    )
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (job_id, source, f"s-{job_id}", url, NOW, NOW),
    )
    conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, 'Berlin')", (job_id,))
    for sid in skills:
        conn.execute(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
            " taxonomy_version, extractor_version)"
            " VALUES (?, ?, 'required', 'Python', 15, ?)",
            (job_id, sid, extracted_version or "x2-test"),
        )
    conn.commit()


def test_thin_read_job_with_no_skills_is_hidden_from_public_reads(conn):
    _add_job(conn, 1823, text="Generic company culture intro. " * 27)  # ~837 chars
    assert not queries.is_public(conn, 1823)
    assert queries.job_detail(conn, 1823, NOW) is None
    assert queries.list_jobs(conn, queries.Filters(), NOW)["jobs"] == []
    # Still stored (zero deletion) and still visible to full_text.thin_jobs() for enrichment.
    assert conn.execute("SELECT COUNT(*) FROM job WHERE id = 1823").fetchone()[0] == 1
    assert [t.id for t in full_text.thin_jobs(conn, NOW)] == [1823]


def test_fragment_under_min_text_chars_read_with_no_skills_is_hidden(conn):
    _add_job(conn, 1, text="Short fragment.")
    assert not queries.is_public(conn, 1)


def test_unread_thin_job_with_no_skills_stays_visible(conn):
    _add_job(conn, 2, text="Short unread posting. " * 25, extracted_version=None, read_version=None)
    assert queries.is_public(conn, 2)


def test_legacy_thin_job_with_no_skills_stays_visible(conn):
    _add_job(
        conn, 3, text="Legacy posting. " * 30, extracted_version="legacy", read_version="legacy"
    )
    assert queries.is_public(conn, 3)


def test_thin_read_job_with_a_skill_stays_visible(conn):
    _add_job(conn, 4, text="Python engineer needed. " * 30, skills=("python",))
    assert queries.is_public(conn, 4)


def test_full_length_read_job_with_no_skills_stays_visible(conn):
    # Tracked by invariants.read_with_no_skills so real extractor misses are not swept under the rug.
    _add_job(conn, 5, text="Full length job description. " * 60)  # > 1500 chars
    assert queries.is_public(conn, 5)


def test_re_queued_thin_job_with_prior_read_version_and_no_skills_stays_hidden(conn):
    _add_job(
        conn,
        6,
        text="Truncated intro. " * 40,
        extracted_version=None,
        read_version="x2-old",
    )
    assert not queries.is_public(conn, 6)
