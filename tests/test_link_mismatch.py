"""A link that names a different job than the one stored is marked at save time (HIR-527)."""

import importlib.util
from pathlib import Path

import pytest

from app import db
from app.ingest import ingest_one, link_mismatch
from app.sources import Posting

JD = (
    "AI Engineer. Requirements: 3+ years Python, experience with LLM applications, RAG "
    "pipelines and vector databases. Nice to have: Kubernetes, AWS. We build agents in Berlin."
)
WHEN = "2026-12-01T00:00:00Z"

# The two links of the ticket, as they were stored.
PLASTICS = "https://jobs.epmonthly.com/job/plastics-process-engineer-arlington-vt-8123456"
BONN = (
    "https://www.stepstone.de/stellenangebote--Sicherheitsmitarbeiter-Wareneingang-m-w-d-"
    "Rechenzentrum-Bonn-8668621-inline.html"
)


@pytest.mark.parametrize(
    "url, title",
    [
        (PLASTICS, "Remote AI Engineer"),  # job 1577
        (BONN, "Junior Software & AI Engineer"),  # job 2639
    ],
)
def test_the_ticket_links_are_mismatches(url, title):
    assert link_mismatch(url, title)


@pytest.mark.parametrize(
    "url, title",
    [
        # The address repeats the title.
        (
            "https://de.linkedin.com/jobs/view/agentic-ai-software-engineer-at-machine-learning-reply-gmbh-4484010832",
            "Agentic AI Software Engineer",
        ),
        (
            "https://www.efinancialcareers.de/jobs-Deutschland-Mitte-AI__Machine_Learning_Engineer_II.id24947955",
            "AI / Machine Learning Engineer II | Mitte, DE",
        ),
        # Different words, both AI/ML: the same kind of job.
        ("https://acme.com/careers/machine-learning-engineer-berlin", "KI Engineer"),
        # Plural and singular.
        ("https://acme.com/careers/ai-agents-builder-berlin", "Agent Builder"),
        # Too few words to judge: numeric, hashed and uuid links name no job.
        ("https://boards.greenhouse.io/acme/jobs/4567", "AI Engineer"),
        (
            "https://de.trabajo.org/stellenangebot-1403-9254378ad8267b6221c1d1d824994538",
            "AI Engineer",
        ),
        ("https://jobs.lever.co/acme/0f3a2b1c-dead-beef-cafe-0123456789ab", "ML Engineer"),
        ("https://de.talent.com/view?id=643709482803079975", "AI Engineer"),
        ("", "AI Engineer"),
        (None, "AI Engineer"),
    ],
)
def test_matching_or_unjudgeable_links_are_not_mismatches(url, title):
    assert not link_mismatch(url, title)


def test_a_shared_role_word_alone_is_not_a_match():
    # "engineer" is in both, but says nothing about which job it is.
    assert link_mismatch(
        "https://x.com/job/plastics-process-engineer-arlington", "Remote AI Engineer"
    )


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def posting(sid, url, title="Remote AI Engineer", company="Turnblock.io", source="jsearch"):
    return Posting(source, sid, url, company, title, "Berlin", JD)


def flags(conn):
    return [
        tuple(r) for r in conn.execute("SELECT job_id, link_mismatch FROM job_source ORDER BY id")
    ]


def test_a_new_job_with_a_foreign_link_is_stored_and_marked(conn):
    out = ingest_one(conn, posting("j1", PLASTICS), when=WHEN)
    assert out.is_new
    assert flags(conn) == [(out.job_id, 1)]


def test_a_new_job_with_its_own_link_is_marked_checked(conn):
    ingest_one(conn, posting("j1", "https://acme.com/careers/remote-ai-engineer-berlin"), when=WHEN)
    assert flags(conn) == [(1, 0)]


def test_a_merged_sighting_is_judged_against_the_stored_title(conn):
    # Same company, same text, so dedup merges it; its own title fits its link, but the
    # stored job is the AI role, so the link is marked. (No bracket: "(Plastics)" added to the
    # stored title would name another role, and dedup would keep it apart, HIR-776.)
    first = ingest_one(
        conn, posting("j1", "https://acme.com/careers/remote-ai-engineer-berlin"), when=WHEN
    )
    second = ingest_one(
        conn,
        posting("s9", PLASTICS, title="Remote AI Engineer Plastics", source="arbeitnow"),
        when=WHEN,
    )
    assert second.job_id == first.job_id
    assert flags(conn) == [(1, 0), (1, 1)]


def _script():
    path = Path(__file__).resolve().parent.parent / "scripts" / "flag_link_mismatch.py"
    spec = importlib.util.spec_from_file_location("flag_link_mismatch", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_one_off_judges_only_links_stored_before_the_check(conn):
    script = _script()
    ingest_one(conn, posting("j1", PLASTICS), when=WHEN)
    ingest_one(
        conn,
        posting(
            "j2",
            "https://acme.com/careers/data-scientist-nlp-berlin",
            title="Data Scientist NLP",
            company="Other GmbH",
        ),
        when=WHEN,
    )
    conn.execute("UPDATE job_source SET link_mismatch = NULL")  # as stored before migration 032
    conn.commit()

    judged = script.judge(conn, WHEN)
    assert [(j["job_id"], j["mismatch"], j["arrived"], j["open"]) for j in judged] == [
        (1, True, "first", True),
        (2, False, "first", True),
    ]
    assert [j["job_id"] for j in script.judge(conn, WHEN, [2])] == [2]

    script.mark(conn, judged, commit=False)  # dry run writes nothing
    assert flags(conn) == [(1, None), (2, None)]
    script.mark(conn, judged, commit=True)
    assert flags(conn) == [(1, 1), (2, 0)]
    assert script.judge(conn, WHEN) == []  # a second run finds nothing
