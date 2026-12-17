"""scripts/fill_stated_salary.py (HIR-689): the stored jobs whose posting states pay the
reading missed get that pay, through the repair workflow. Dry run by default, --apply
writes only the salary, no job is ever removed."""

import html
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db, job_facts
from app.html_text import clean_posting_text
from tests.test_pay_text import (
    ABN_AMRO,
    ALMEDIA,
    ALMETRA,
    ASSEMBLYAI,
    BAFIN,
    CASPAR,
    CITI,
    CLERA,
    CONDUCTOR,
    CONSTRUCTOR,
    DATAPAO,
    DUCKDUCKGO,
    EXPEDIA,
    FEW_AND_FAR,
    GRAFANA,
    HARTLEYCO,
    PADDY,
    RYDER,
    SARAGOSSA,
    ZYPP,
)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

# The ticket's jobs, by live id. 3036 already has a facts reading with its salary empty;
# the others were never read for facts (HIR-642). 9001 already has a salary.
POSTINGS = {
    3448: BAFIN,
    2634: BAFIN,
    3472: ZYPP,
    3459: EXPEDIA,
    3435: CONSTRUCTOR,
    3036: GRAFANA,
    3318: DUCKDUCKGO,
    9001: "Salary: €70,000 - €80,000 a year.",
}
FILLED = {
    3448: (64000, 104000, "EUR", "year"),
    2634: (64000, 104000, "EUR", "year"),
    3472: (4500, 5500, "EUR", "month"),
    3036: (113000, 141251, "EUR", "year"),
}


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    for job_id, text in POSTINGS.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', 'AI Engineer', 'x', 'Berlin',"
            " 'Berlin', ?, 'ai-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, text),
        )
    read = job_facts.Facts(summary="Builds AI.", duties=("Build",), work_mode="remote",
                           work_mode_signal="remote")  # fmt: skip
    job_facts.store(c, 3036, read, "f1-old", "m")
    kept = job_facts.Facts(summary="x", salary_min=1, salary_max=2, salary_currency="EUR",
                           salary_period="year", salary_signal="kept")  # fmt: skip
    job_facts.store(c, 9001, kept, "f1-old", "m")
    c.commit()
    c.close()
    return p


def run(path, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "fill_stated_salary.py"), *args],
        env={**os.environ, "HIRING_RADAR_DB": str(path)},
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def snapshot(path):
    c = db.connect(path)
    jobs = [tuple(r) for r in c.execute("SELECT * FROM job ORDER BY id")]
    facts = {r["job_id"]: dict(r) for r in c.execute("SELECT * FROM job_facts")}
    c.close()
    return jobs, facts


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check("fill_stated_salary.py") is None


def test_the_dry_run_lists_the_jobs_and_writes_nothing(path):
    before = snapshot(path)
    out = run(path)
    assert snapshot(path) == before
    listed = {int(line.split(" · ")[0]) for line in out.splitlines() if " · " in line}
    assert listed == set(FILLED)
    assert "dry run: 4 job(s) would get a salary" in out


def test_apply_writes_the_salary_and_nothing_else(path):
    jobs_before, facts_before = snapshot(path)
    run(path, "--apply")
    jobs_after, facts_after = snapshot(path)
    assert jobs_after == jobs_before  # no job removed or changed
    salary = ("salary_min", "salary_max", "salary_currency", "salary_period")
    for job_id, want in FILLED.items():
        assert tuple(facts_after[job_id][k] for k in salary) == want
        assert facts_after[job_id]["salary_signal"] in POSTINGS[job_id]
    # 3036's reading keeps every other column.
    rest = lambda d: {k: v for k, v in d.items() if not k.startswith("salary_")}  # noqa: E731
    assert rest(facts_after[3036]) == rest(facts_before[3036])
    # A job never read gets a salary-only row that keeps it queued for its reading.
    assert facts_after[3448]["facts_version"] == job_facts.SALARY_ONLY_VERSION
    assert facts_after[3448]["summary"] is None
    # A salary already there is never touched; postings with two figures get none.
    assert facts_after[9001] == facts_before[9001]
    for job_id in (3459, 3435, 3318):
        assert job_id not in facts_after
    # A second run finds nothing.
    assert "applied: 0 job(s)" in run(path, "--apply")


def test_a_salary_only_job_stays_queued_for_its_reading(path):
    run(path, "--apply")
    c = db.connect(path)
    queued = {r["id"] for r in job_facts.pending_jobs(c, job_facts.facts_version(), job_ids=[3448])}
    c.close()
    assert queued == {3448}


def test_only_jobs_the_public_site_serves_are_touched(path):
    # A retired copy is hidden from the public site, so its pay cannot be checked there.
    c = db.connect(path)
    c.execute("UPDATE job SET duplicate_of = 3448 WHERE id = 3472")
    c.commit()
    c.close()
    out = run(path, "--apply")
    listed = {int(line.split(" · ")[0]) for line in out.splitlines() if " · " in line}
    assert listed == set(FILLED) - {3472}
    assert 3472 not in snapshot(path)[1]


# HIR-722: 1824's pay is written "120,000 - 130,000 euro" and gets filled; 2973 states pay
# only in its title, and 3680's figure is an OTE total including commission: both stay empty.
def test_euro_written_out_is_filled_and_title_only_or_ote_pay_is_not_1824_2973_3680(path):
    c = db.connect(path)
    for job_id, title, text, city in (
        (1824, "Staff Software Engineer, Applied AI", CONDUCTOR, "Berlin"),
        (2973, "Medior Ai Engineer - €63.000 - €90.000 A Year", ABN_AMRO, None),
        (3680, "Forward Deployed Engineer, Onboarding", ASSEMBLYAI, "London"),
    ):
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', ?, 'x', ?, ?, ?, 'ai-engineer',"
            " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, title, city, city, text),
        )
    c.commit()
    c.close()
    out = run(path)
    listed = {int(line.split(" · ")[0]) for line in out.splitlines() if " · " in line}
    assert listed == set(FILLED) | {1824}
    run(path, "--apply")
    facts = snapshot(path)[1]
    salary = ("salary_min", "salary_max", "salary_currency", "salary_period")
    assert tuple(facts[1824][k] for k in salary) == (120000, 130000, "EUR", "year")
    assert facts[1824]["salary_signal"] in CONDUCTOR
    assert 2973 not in facts and 3680 not in facts


# HIR-746: 3791's base pay with equity on top is filled; 3716's stored model reading is
# kept although its posting also states another range; 3806's hourly rate only in the
# title and 3731's contractor bill rate stay empty.
def test_base_pay_with_equity_on_top_is_filled_and_the_settled_cases_are_not_3791(path):
    c = db.connect(path)
    for job_id, title, text, city in (
        (3791, "AI Product Engineer", FEW_AND_FAR, "Berlin"),
        (
            3806,
            "Remote Backend Engineer For Ai Systems & Impact - $50 - $100 An Hour - Remote",
            "Remote Backend Engineer for AI systems, designing coding problems.",
            "Remote (EU)",
        ),
        (
            3731,
            "Senior ML Engineer",
            "A 12-month position with an advertised bill rate of $88 per hour.",
            "San Francisco",
        ),
        (
            3716,
            "AI Software Engineer",
            "Compensation is $5k–$8k/month based on qualifications.",
            "New York",
        ),
    ):
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', ?, 'x', ?, ?, ?, 'ai-engineer',"
            " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, title, city, city, text),
        )
    stored = job_facts.Facts(summary="x", salary_min=5000, salary_max=5500, salary_currency="USD",
                             salary_period="month", salary_signal="$5k–$5.5k/month")  # fmt: skip
    job_facts.store(c, 3716, stored, "f1-old", "m")
    c.commit()
    c.close()
    out = run(path)
    listed = {int(line.split(" · ")[0]) for line in out.splitlines() if " · " in line}
    assert listed == set(FILLED) | {3791}
    run(path, "--apply")
    facts = snapshot(path)[1]
    salary = ("salary_min", "salary_max", "salary_currency", "salary_period")
    assert tuple(facts[3791][k] for k in salary) == (80000, 120000, "EUR", "year")
    assert facts[3791]["salary_signal"] == "💰€80k - €120k base + meaningful equity"
    assert tuple(facts[3716][k] for k in salary) == (5000, 5500, "USD", "month")
    assert 3806 not in facts and 3731 not in facts


# HIR-781: pay with cents on the line under its label (4010), separate minimum and maximum
# lines (4074), a range in brackets under the job title (71) and "up to" with no bottom
# figure (4045) are all filled by the repair.
def test_labelled_lines_bracketed_ranges_and_up_to_are_filled_4010_4074_71_4045(path):
    c = db.connect(path)
    for job_id, title, text, city in (
        (4010, "AI Engineer", CITI, "New York"),
        (4074, "AI Engineer", RYDER, "Chicago"),
        (71, "AI Full Stack Engineer", ALMEDIA, "Berlin"),
        (4045, "Lead Python Engineer", SARAGOSSA, "Austin"),
    ):
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', ?, 'x', ?, ?, ?, 'ai-engineer',"
            " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, title, city, city, text),
        )
    c.commit()
    c.close()
    out = run(path)
    listed = {int(line.split(" · ")[0]) for line in out.splitlines() if " · " in line}
    assert listed == set(FILLED) | {4010, 4074, 71, 4045}
    run(path, "--apply")
    facts = snapshot(path)[1]
    salary = ("salary_min", "salary_max", "salary_currency", "salary_period")
    assert tuple(facts[4010][k] for k in salary) == (95770, 133630, "USD", "year")
    assert tuple(facts[4074][k] for k in salary) == (140000, 150000, "USD", "year")
    assert tuple(facts[71][k] for k in salary) == (60000, 130000, "EUR", "year")
    assert tuple(facts[4045][k] for k in salary) == (None, 200000, "USD", "year")
    for job_id, text in ((4010, CITI), (4074, RYDER), (71, ALMEDIA), (4045, SARAGOSSA)):
        assert facts[job_id]["salary_signal"] in text


# HIR-808: "€X to €Y annually, plus equity" under its label (1688), a money emoji and
# "/ Jahr" (293), a bare repeat of the salary (279), a sign-up bonus beside the salary (4149,
# once filed under the UK) and gross annual pay beside a perk in kind (297) are filled.
def test_plainly_stated_pay_is_filled_1688_293_279_4149_297(path):
    c = db.connect(path)
    for job_id, text, city in (
        (1688, CLERA, "Berlin"),
        (293, CASPAR, "Remote (EU)"),
        (279, ALMETRA, "Berlin"),
        (4149, DATAPAO, "London"),
        (297, PADDY, "Berlin"),
    ):
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', 'AI Engineer', 'x', ?, ?, ?,"
            " 'ai-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, city, city, text),
        )
    c.commit()
    c.close()
    out = run(path)
    listed = {int(line.split(" · ")[0]) for line in out.splitlines() if " · " in line}
    assert listed == set(FILLED) | {1688, 293, 279, 4149, 297}
    run(path, "--apply")
    facts = snapshot(path)[1]
    salary = ("salary_min", "salary_max", "salary_currency", "salary_period")
    assert tuple(facts[1688][k] for k in salary) == (85000, 160000, "EUR", "year")
    assert tuple(facts[293][k] for k in salary) == (78000, 88000, "EUR", "year")
    assert tuple(facts[279][k] for k in salary) == (45000, 58000, "EUR", "year")
    assert tuple(facts[4149][k] for k in salary) == (80000, 100000, "GBP", "year")
    assert tuple(facts[297][k] for k in salary) == (70000, 100000, "EUR", "year")
    for job_id, text in ((1688, CLERA), (293, CASPAR), (279, ALMETRA), (4149, DATAPAO),
                         (297, PADDY)):  # fmt: skip
        assert facts[job_id]["salary_signal"] in text


# HIR-822 follow-up: jobs stored before ingest cleaned markup hold the posting's tags (job
# 1587, Vinted through Arbeitnow). The site shows the cleaned text, and so does the fill read.
VINTED_MARKUP = (
    "<p>Home office support: a personal budget of up to &euro;540 for home workplace "
    'furniture</p><div class="content-pay-transparency"><div class="pay-input">'
    '<div class="title">The annual gross salary range for this position is:</div>'
    '<div class="pay-range"><span>€74.000</span><span class="divider">&mdash;</span>'
    "<span>€100.100 EUR</span></div></div></div>"
)


@pytest.mark.parametrize("escaped", [False, True])
def test_a_posting_stored_as_markup_is_read_as_the_site_shows_it_1587(path, escaped):
    stored = html.escape(VINTED_MARKUP) if escaped else VINTED_MARKUP
    c = db.connect(path)
    c.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
        " family, first_seen, last_seen) VALUES (1587, 'Vinted', 'Senior Data Scientist', 'x',"
        " 'Berlin', 'Berlin', ?, 'data-scientist', '2026-11-21T00:00:00Z',"
        " '2026-11-21T00:00:00Z')",
        (stored,),
    )
    c.commit()
    c.close()
    run(path, "--apply")
    jobs, facts = snapshot(path)
    got = facts[1587]
    assert (got["salary_min"], got["salary_max"]) == (74000, 100100)
    assert (got["salary_currency"], got["salary_period"]) == ("EUR", "year")
    # The quote is the posting's words as the site shows them, with no tag in it, and the
    # stored posting is left as it was.
    assert got["salary_signal"] in clean_posting_text(stored)
    assert "<" not in got["salary_signal"] and "&" not in got["salary_signal"]
    assert stored in [x for row in jobs for x in row]


# HIR-1002: 4374's "200K–300K base" names no currency; on a job only in San Francisco it is
# filled as dollars, and the same posting also open in London is left empty.
def test_a_us_base_range_with_no_currency_is_filled_4374(path):
    c = db.connect(path)
    for job_id, places in ((4374, ["San Francisco"]), (9002, ["San Francisco", "London"])):
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', 'Senior Backend Engineer', 'x',"
            " 'San Francisco', 'San Francisco', ?, 'ai-engineer', '2026-12-16T00:00:00Z',"
            " '2026-12-16T00:00:00Z')",
            (job_id, HARTLEYCO),
        )
        for place in places:
            c.execute(
                "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
            )
    c.commit()
    c.close()
    run(path, "--apply")
    facts = snapshot(path)[1]
    salary = ("salary_min", "salary_max", "salary_currency", "salary_period")
    assert tuple(facts[4374][k] for k in salary) == (200000, 300000, "USD", "year")
    assert facts[4374]["salary_signal"] in HARTLEYCO
    assert 9002 not in facts
