"""HIR-817: a recruiter's different jobs with the same title stay different jobs.

Clera posts jobs for many employers on its own Ashby board, often under one title. On 15 Dec
2026 it listed three "Founding AI Engineer" jobs at once (construction documents in San
Francisco, software for tradespeople in Berlin, B2B pricing in San Francisco), and the exact-
title rule (HIR-108) folded them into job 432: the San Francisco text, listed under Berlin as
well. Under a name that posts for many employers the texts now have to agree. The texts below
are shortened from the three postings.
"""

import pytest

from app import db, dedup, employer
from app.ingest import Stored, ingest_one
from app.sources import Posting

TITLE = "Founding AI Engineer"

SF_CONSTRUCTION = """About the company. A seed-stage startup in San Francisco is building AI
that reads construction documents: drawings, specifications and submittals, so general
contractors catch conflicts before they reach the job site. What you will do: build the
document understanding pipeline end to end, from PDF parsing and layout detection to retrieval
and LLM review of thousands of pages per project. Work directly with superintendents and
project managers. Requirements: 4+ years shipping production Python, experience with vision
language models and evaluation. Compensation: $120,000 to $180,000 plus equity. On-site in
San Francisco five days a week. You must be authorized to work in the United States."""

BERLIN_TRADES = """Über das Unternehmen. A Berlin software company builds tools for
tradespeople: electricians, plumbers and heating installers who quote, schedule and invoice
from their phones. As the first AI engineer you will add voice notes that turn into quotes,
automatic material lists from photos, and an assistant that answers customer calls after
hours. Stack: TypeScript, Python, Postgres, OpenAI and open models. Requirements: 3+ years
building product features, comfort talking to customers in German or English. Salary: 80,000
to 110,000 EUR plus virtual shares. Hybrid in Berlin Kreuzberg, three days in the office."""

SF_PRICING = """About the company. A San Francisco startup helps B2B software companies set
prices: it reads deal desks, CRM history and usage data and recommends a price for every
quote. As founding AI engineer you will own the recommendation models, the agent that drafts
pricing proposals for sales teams, and the evaluation harness that proves a recommendation
raised win rates. Requirements: strong Python and SQL, experience with experimentation and
causal inference, and production LLM agents. In person in San Francisco, Mission District."""


@pytest.mark.parametrize("company", ["Clera", "via Clera", "via Jobot", employer.UNNAMED])
def test_one_recruiters_jobs_under_one_title_with_different_texts_stay_apart(company):
    cands = [
        dedup.Candidate(432, company, TITLE, SF_CONSTRUCTION),
        dedup.Candidate(500, company, TITLE, SF_PRICING),
    ]
    assert dedup.find_match(company, TITLE, BERLIN_TRADES, cands) is None


def test_the_same_recruiter_posting_listed_again_still_merges():
    # The text agrees, so a copy is still found: the title is just not enough alone.
    edited = SF_CONSTRUCTION.replace("five days a week", "five days per week")
    cands = [dedup.Candidate(432, "Clera", TITLE, SF_CONSTRUCTION)]
    m = dedup.find_match("Clera", TITLE, edited, cands)
    assert m and m.job_id == 432


def test_one_role_posted_once_per_city_by_the_recruiter_still_merges():
    # HIR-718 left Clera's one-role-per-city postings as one job on purpose: same text, a
    # different location line.
    munich = SF_CONSTRUCTION.replace("San Francisco five days", "Munich five days")
    cands = [dedup.Candidate(2020, "Clera", TITLE, SF_CONSTRUCTION)]
    m = dedup.find_match("Clera", TITLE, munich, cands)
    assert m and m.job_id == 2020


def test_an_ordinary_employer_keeps_the_exact_title_pass():
    # HIR-108's pass is untouched outside recruiters: same employer and title, unrelated text.
    cands = [dedup.Candidate(1, "Acme", TITLE, SF_PRICING)]
    m = dedup.find_match("Acme", TITLE, BERLIN_TRADES, cands)
    assert m and m.job_id == 1


def test_a_recruiter_and_an_ordinary_name_with_one_key_still_need_the_text():
    # The stored job is the recruiter's, the new posting spells the name differently.
    cands = [dedup.Candidate(432, "Clera Inc.", TITLE, SF_CONSTRUCTION)]
    assert dedup.find_match("CLERA", TITLE, BERLIN_TRADES, cands) is None


def test_title_alone_off_leaves_only_the_text_paths():
    assert dedup.is_same_posting(TITLE, SF_CONSTRUCTION, TITLE, BERLIN_TRADES)
    assert not dedup.is_same_posting(
        TITLE, SF_CONSTRUCTION, TITLE, BERLIN_TRADES, title_alone=False
    )
    assert dedup.is_same_posting(TITLE, SF_CONSTRUCTION, TITLE, SF_CONSTRUCTION, title_alone=False)


@pytest.mark.parametrize(
    "name,many",
    [
        ("Clera", True),
        ("CLERA", True),
        ("via Clera", True),
        ("via People Hive", True),
        (employer.UNNAMED, True),
        ("Confidential", True),
        ("Acme GmbH", False),
        ("Clerahealth", False),
        (None, False),
    ],
)
def test_which_names_post_for_many_employers(name, many):
    assert employer.posts_for_many(name) is many


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def _places(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id=?", (job_id,))}


def test_the_berlin_posting_becomes_its_own_job_when_stored(conn):
    def p(sid, location, text):
        return Posting(
            "ashby", sid, f"https://jobs.ashbyhq.com/Clera/{sid}", "Clera", TITLE, location, text
        )

    first = ingest_one(conn, p("3dc0a0f6", "San Francisco", SF_CONSTRUCTION))
    berlin = ingest_one(conn, p("1aa33133", "Berlin", BERLIN_TRADES))
    assert first.kind == "new" and berlin.kind == "new"
    assert berlin.job_id != first.job_id
    assert "Berlin" not in _places(conn, first.job_id)
    assert "Berlin" in _places(conn, berlin.job_id)
    # Polled again tomorrow: each stays on its own job.
    assert ingest_one(conn, p("1aa33133", "Berlin", BERLIN_TRADES)) == Stored(
        "still_listed", berlin.job_id
    )
