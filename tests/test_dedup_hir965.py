"""HIR-965 & HIR-1235: a recruiter's job posted again with reworded text is still one job.

Since HIR-817 two same-title postings on a recruiter's own board are one job only when their
texts agree, because Clera lists different employers' jobs under one title. But Clera also
takes a job down and posts it again with its sentences reworded: in HIR-965 live jobs 4006
(12 Dec 2026) and 4414 (16 Dec), both "AI Engineer, Core Product" in San Francisco with the
same five duties, read a Jaccard of 0.34 (containment 0.51), under the 0.7 the text path asks
for, and were listed twice.

On 19 Dec 2026 a human review of the four same-title pairs kept apart below 0.3 on Clera's
board (HIR-1179, repair run 50474655912) showed all four were reworded reposts reading 0.14
to 0.26, while genuinely different Clera jobs under one title read 0.01 to 0.04. HIR-1235
therefore lowered `RECRUITER_SAME_TITLE` from 0.3 to 0.1, leaving room on both sides.
"""

import json
from itertools import combinations
from pathlib import Path

import pytest

from app import db, dedup, employer
from app.ingest import ingest_one
from app.sources import Posting
from tests.test_dedup_hir817 import BERLIN_TRADES, SF_CONSTRUCTION, SF_PRICING
from tests.test_dedup_hir817 import TITLE as FOUNDING

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CLERA_1213 = json.loads((FIXTURES / "clera_hir1213.json").read_text())
CLERA_1235 = json.loads((FIXTURES / "clera_hir1235.json").read_text())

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

# A different client's job under the same title (reads ~0.02 against POSTED, matching Clera's
# real different same-title jobs at 0.01–0.04).
OTHER_CLIENT = """ABOUT THE ROLE A seed-stage fintech company in New York is building agents that
reconcile invoices and purchase orders for finance teams. As an engineer on the core team you
will own the document extraction pipeline, write evaluation benchmarks with customer
controllers to catch accounting mismatches, and ship integrations with NetSuite and QuickBooks
weekly. Requirements: 2+ years shipping backend services in Go or Rust, experience with OCR
and structured extraction. Salary: $150,000 to $190,000 plus equity. In-office in Manhattan,
five days a week."""


def _four_real_reworded_pairs() -> list[tuple[str, str, str, float]]:
    """The four real Clera reworded-repost pairs from HIR-1179 (0.14–0.26)."""
    by_id = {p["id"][:8]: p for p in CLERA_1213["postings"]}
    pairs = [
        (
            "Founding AI Engineer",
            by_id["3dc0a0f6"]["text"],
            by_id["da862873"]["text"],
            0.217,
        )
    ]
    for entry in CLERA_1235["reworded_pairs"]:
        pairs.append(
            (
                entry["title"],
                entry["postings"][0]["text"],
                entry["postings"][1]["text"],
                entry["measured_similarity"],
            )
        )
    return pairs


def test_the_stand_in_texts_read_as_the_live_pairs_did():
    # Pins the stand-ins to the measured bands, so the tests below test the recruiter bar and not
    # the general 0.7 bar.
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
        TITLE, POSTED, TITLE, REPOST, title_alone=False, same_title_threshold=0.1
    )


@pytest.mark.parametrize(
    "title,text_a,text_b,expected_sim",
    _four_real_reworded_pairs(),
    ids=lambda v: v if isinstance(v, str) and len(v) < 60 else "",
)
def test_four_real_clera_reworded_reposts_join_as_one_job(title, text_a, text_b, expected_sim):
    # HIR-1235: all four real pairs from HIR-1179 (0.139–0.261) now merge on Clera's board,
    # while staying below the 0.7 ordinary text threshold and staying apart under "via Clera".
    sim = dedup.similarity(text_a, text_b)
    assert round(sim, 3) == expected_sim
    assert dedup.RECRUITER_SAME_TITLE <= sim < dedup.THRESHOLD
    cands = [dedup.Candidate(1, "Clera", title, text_a)]
    m = dedup.find_match("Clera", title, text_b, cands)
    assert m is not None and m.job_id == 1
    # "via <recruiter>" stays on the 0.7 bar and does NOT merge these.
    via_cands = [dedup.Candidate(1, "via Clera", title, text_a)]
    assert dedup.find_match("via Clera", title, text_b, via_cands) is None


def test_real_clera_different_same_title_jobs_stay_apart():
    # HIR-1235: Clera's four "Forward Deployed Engineer" postings + stored job 2020 (0.015–0.035)
    # and the three distinct "Founding AI Engineer" jobs (0.011–0.027) remain separate jobs.
    fde_texts = [CLERA_1213["stored"]["2020"]["text"]] + [
        p["text"] for p in CLERA_1213["postings"] if p["title"] == "Forward Deployed Engineer"
    ]
    assert len(fde_texts) == 5
    for a, b in combinations(fde_texts, 2):
        assert dedup.similarity(a, b) < 0.05
        assert (
            dedup.find_match(
                "Clera",
                "Forward Deployed Engineer",
                b,
                [dedup.Candidate(1, "Clera", "Forward Deployed Engineer", a)],
            )
            is None
        )

    by_id = {p["id"][:8]: p for p in CLERA_1213["postings"]}
    distinct_founding = [by_id["3dc0a0f6"], by_id["be9768a3"], by_id["1aa33133"]]
    for a, b in combinations(distinct_founding, 2):
        assert dedup.similarity(a["text"], b["text"]) < 0.05
        assert (
            dedup.find_match(
                "Clera",
                "Founding AI Engineer",
                b["text"],
                [dedup.Candidate(1, "Clera", "Founding AI Engineer", a["text"])],
            )
            is None
        )


def test_ordinary_employer_text_threshold_stays_at_0_7():
    # Ordinary employers keep THRESHOLD (0.7) for non-identical, non-conflicting titles;
    # the lowered 0.1 recruiter bar does not leak to them.
    title, text_a, text_b, _ = _four_real_reworded_pairs()[0]
    assert dedup.THRESHOLD == 0.7
    # Non-identical, non-conflicting title at an ordinary employer: text similarity 0.217 < 0.7.
    cands = [dedup.Candidate(1, "Acme", "Founding AI Engineer (SF)", text_a)]
    assert dedup.find_match("Acme", "Founding AI Engineer (San Francisco)", text_b, cands) is None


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
