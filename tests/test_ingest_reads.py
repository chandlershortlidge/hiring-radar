"""How much of the job table a poll reads per posting (HIR-861).

Every posting used to read every stored job's company and posting text before the title and
city check, and the ones that passed read the whole table again for dedup. These tests count
the statements that read the job table, with SQLite's own record of what was run."""

import json
import pathlib
import re

import pytest

from app import db
from app.ingest import StoredJobs, ingest, ingest_one
from app.sources import Posting

JD = (
    "AI Engineer. Requirements: 3+ years Python, experience with LLM applications, RAG "
    "pipelines and vector databases. Nice to have: Kubernetes, AWS. We build agents in Berlin."
)
OTHER = (
    "Machine learning engineer for recommendation systems. PyTorch, feature stores, ranking "
    "models, offline evaluation and A/B tests. Our team sits in Berlin Mitte."
)
READS_JOB = re.compile(r"\bFROM job\b(?!_)", re.IGNORECASE)
WHOLE_TABLE = "SELECT id, company, title, duplicate_of FROM job WHERE company IS NOT NULL"


def posting(sid, company="Acme GmbH", title="AI Engineer (m/w/d)", text=JD, location="Berlin"):
    return Posting("greenhouse", sid, f"https://x/{sid}", company, title, location, text)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def traced(conn):
    seen: list[str] = []
    conn.set_trace_callback(seen.append)
    return seen


def stored_jobs(conn, n):
    """n stored jobs, each its own employer and role."""
    ingest(
        conn,
        [posting(f"s{i}", company=f"Firm {i}", title=f"AI Engineer {i}") for i in range(n)],
        when="2026-12-01T00:00:00Z",
    )


@pytest.mark.parametrize(
    "out_of_scope",
    [
        posting("x1", title="Account Executive"),  # the title check
        posting("x2", location="Lima, Peru", text="AI Engineer role in Lima."),  # the city check
    ],
)
def test_a_posting_the_title_or_city_turns_away_reads_no_stored_job(conn, out_of_scope):
    stored_jobs(conn, 5)
    seen = traced(conn)
    out = ingest_one(conn, out_of_scope, when="2026-12-02T00:00:00Z")
    assert out.kind in ("skipped_title", "skipped_city")
    assert [s for s in seen if READS_JOB.search(s)] == []


def test_a_fetch_reads_the_stored_names_once_and_posting_text_only_for_likely_matches(conn):
    stored_jobs(conn, 30)
    seen = traced(conn)
    ingest(
        conn,
        [
            posting(f"n{i}", company=f"Newco {i}", title="Data Analyst AI Engineer")
            for i in range(10)
        ]
        + [posting(f"o{i}", title="Account Executive") for i in range(20)],
        when="2026-12-02T00:00:00Z",
    )
    reads = [s for s in seen if READS_JOB.search(s)]
    assert sum(WHOLE_TABLE in s for s in reads) == 1
    # Every other read of the job table names the rows it wants, or one row by id.
    assert all("json_each" in s or "WHERE id=" in s or WHOLE_TABLE in s for s in reads), reads


def test_a_job_another_process_stores_during_a_fetch_is_still_found(conn, tmp_path):
    jobs = StoredJobs(conn)
    when = "2026-12-02T00:00:00Z"
    # The fetch has read the stored names (none yet).
    assert ingest_one(
        conn, posting("a0", company="Zed", title="AI Engineer"), when, jobs=jobs
    ).is_new
    other = db.connect(tmp_path / "t.db")
    ingest_one(other, posting("b1", company="Acme GmbH"), when)
    other.close()
    out = ingest_one(conn, posting("a1", company="Acme GmbH"), when, jobs=jobs)
    assert out.kind == "merged"


def test_a_spelling_stored_earlier_in_the_same_fetch_names_the_next_one(conn):
    """The employer-name lookup sees a job the fetch itself just stored."""
    r = ingest(
        conn,
        [
            posting("a1", company="Databricks", title="AI Engineer"),
            posting("a2", company="Databricks, Inc.", title="ML Engineer", text=OTHER),
        ],
        when="2026-12-02T00:00:00Z",
    )
    assert r.new == 2
    assert {row[0] for row in conn.execute("SELECT company FROM job")} == {"Databricks"}


def test_a_job_boards_repost_under_another_name_still_joins_it_within_a_fetch(conn):
    """HIR-538: a stored job under another company name whose title agrees is still compared,
    now that a fetch reads only the jobs its names and titles point to."""
    long = json.loads(
        (pathlib.Path(__file__).parent / "fixtures" / "dedup" / "real_cases.json").read_text(
            encoding="utf-8"
        )
    )["cloover_full"]["description_text"]
    ingest(conn, [posting("e1", company="Amazon Web Services", text=long)])
    r = ingest(
        conn,
        [
            posting("o1", title="Account Executive"),
            posting("b2", company="The Briefed", title="AI Engineer (m/w/d) - Berlin", text=long),
        ],
    )
    assert (r.merged, r.new) == (1, 0)
