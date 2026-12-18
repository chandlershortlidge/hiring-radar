"""HIR-965: a recruiter's job posted again with reworded text is still one job.

Since HIR-817 two same-title postings on a recruiter's own board are one job only when their
texts agree, because Clera lists different employers' jobs under one title. But Clera also
takes a job down and posts it again with its sentences reworded: live jobs 4006 (12 Dec 2026)
and 4414 (16 Dec), both "AI Engineer, Core Product" in San Francisco with the same five duties,
read a Jaccard of 0.34 (containment 0.51), under the 0.7 the text path asks for, and were
listed twice. Clera's different jobs under one title read at most 0.22 (containment 0.38) that
day. On a recruiter's own board, with the exact same title, 0.3 is now enough.

The texts below are stand-ins written to the measured figures (the live texts are not in the
repository): REPOST against POSTED reads about 0.35, OTHER_CLIENT against POSTED about 0.22.
"""

import pytest

from app import db, dedup, employer
from app.ingest import ingest_one
from app.sources import Posting
from tests.test_dedup_hir817 import BERLIN_TRADES, SF_CONSTRUCTION, SF_PRICING
from tests.test_dedup_hir817 import TITLE as FOUNDING

TITLE = "AI Engineer, Core Product"

POSTED = """About Clera. Clera is the AI recruiter for top startups, and we place engineers with the
founders building the next generation of AI products. About the role. Our client, a Series A
company in San Francisco, is hiring an AI Engineer for its Core Product team. What you will do:
design and ship LLM features that customers use every day; build the retrieval and evaluation
pipelines behind them; own prompt and model quality from prototype to production; work with
design and product to decide what to build next; and keep latency and cost under control as
usage grows. What we look for: 3+ years writing production Python or TypeScript, hands-on
experience with LLM APIs and vector search, and a habit of measuring before shipping.
Compensation: $160,000 to $220,000 plus equity. On-site in San Francisco, four days a week."""

# The same job, taken down and posted again four days later with its sentences reworded.
REPOST = """About Clera. Clera is the AI recruiter for top startups, matching engineers with founders
who build AI products. The role. A Series A client in San Francisco is looking for an AI
Engineer to join its Core Product team. What you will do: design and ship LLM features that
customers use every day; build the retrieval and evaluation pipelines that power them; take
ownership of prompt and model quality from first prototype to production; partner with design
and product on what to build next; and keep latency and cost under control as usage grows. You
bring: three or more years of production Python or TypeScript, hands-on work with LLM APIs and
vector search, and a habit of measuring before shipping. Pay: $160,000 to $220,000 plus equity.
Based in San Francisco, in the office four days per week."""

# A different client's job under the same title, with Clera's own paragraph and layout.
OTHER_CLIENT = """About Clera. Clera is the AI recruiter for top startups, and we place engineers with the
founders building the next generation of AI products. About the role. Our client, a seed-stage
company in New York, is hiring an AI Engineer for its Core Product team, building agents that
reconcile invoices for finance teams. What you will do: own the agent that reads invoices and
purchase orders; build the evaluation suite that proves it matches them correctly; work with
customers' controllers to find where it fails; and ship weekly. What we look for: 2+ years
writing production Python, experience with document parsing and LLM agents. Compensation:
$150,000 to $190,000 plus equity. On-site in New York, five days a week."""


def test_the_stand_in_texts_read_as_the_live_pairs_did():
    # Pins the stand-ins to the measured band, so the tests below test the new bar and not
    # the old 0.7 one.
    assert dedup.RECRUITER_SAME_TITLE < dedup.similarity(POSTED, REPOST) < dedup.THRESHOLD
    assert dedup.containment(POSTED, REPOST) < dedup.CONTAINED
    assert dedup.similarity(POSTED, OTHER_CLIENT) < dedup.RECRUITER_SAME_TITLE


def test_a_reworded_repost_on_the_recruiters_board_is_one_job():
    cands = [dedup.Candidate(4006, "Clera", TITLE, POSTED)]
    m = dedup.find_match("Clera", TITLE, REPOST, cands)
    assert m and m.job_id == 4006


def test_another_clients_job_under_the_same_title_stays_apart():
    cands = [dedup.Candidate(4006, "Clera", TITLE, POSTED)]
    assert dedup.find_match("Clera", TITLE, OTHER_CLIENT, cands) is None


def test_the_repost_joins_its_own_job_and_not_another_clients():
    cands = [
        dedup.Candidate(4100, "Clera", TITLE, OTHER_CLIENT),
        dedup.Candidate(4006, "Clera", TITLE, POSTED),
    ]
    m = dedup.find_match("Clera", TITLE, REPOST, cands)
    assert m and m.job_id == 4006


def test_the_founding_ai_engineer_jobs_still_count_as_two():
    # Clera's San Francisco and Berlin "Founding AI Engineer" (HIR-817), and the pricing one.
    cands = [
        dedup.Candidate(432, "Clera", FOUNDING, SF_CONSTRUCTION),
        dedup.Candidate(500, "Clera", FOUNDING, SF_PRICING),
    ]
    assert dedup.find_match("Clera", FOUNDING, BERLIN_TRADES, cands) is None


def test_the_lower_bar_needs_the_exact_same_title():
    # A title the board rewrote ("Software Engineer, AI") is left to the usual 0.7 text bar.
    cands = [dedup.Candidate(4006, "Clera", TITLE, POSTED)]
    assert dedup.find_match("Clera", "Software Engineer, AI", REPOST, cands) is None


@pytest.mark.parametrize("company", ["via Clera", "via Jobot", employer.UNNAMED, "Confidential"])
def test_the_lower_bar_is_only_for_a_recruiters_own_board(company):
    # Under a "via" mark or an unnamed employer, postings from many sources share boilerplate
    # nobody has measured; they keep the 0.7 bar from HIR-817.
    cands = [dedup.Candidate(4006, company, TITLE, POSTED)]
    assert dedup.find_match(company, TITLE, REPOST, cands) is None


@pytest.mark.parametrize(
    "name,board",
    [
        ("Clera", True),
        ("CLERA", True),
        ("via Clera", False),
        (employer.UNNAMED, False),
        ("Acme", False),
    ],
)
def test_which_names_are_a_recruiters_own_board(name, board):
    assert employer.is_recruiter_board(name) is board


def test_is_same_posting_without_the_lower_bar_is_unchanged():
    assert not dedup.is_same_posting(TITLE, POSTED, TITLE, REPOST, title_alone=False)
    assert dedup.is_same_posting(
        TITLE, POSTED, TITLE, REPOST, title_alone=False, same_title_threshold=0.3
    )


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def test_the_repost_is_stored_on_the_first_job(conn):
    def p(sid, text):
        return Posting(
            "ashby",
            sid,
            f"https://jobs.ashbyhq.com/Clera/{sid}",
            "Clera",
            TITLE,
            "San Francisco",
            text,
        )

    first = ingest_one(conn, p("a1b2c3d4", POSTED))
    again = ingest_one(conn, p("e5f6a7b8", REPOST))
    other = ingest_one(conn, p("c9d0e1f2", OTHER_CLIENT))
    assert first.kind == "new"
    assert again.job_id == first.job_id and again.kind != "new"
    assert other.kind == "new" and other.job_id != first.job_id
