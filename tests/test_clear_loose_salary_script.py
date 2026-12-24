"""scripts/clear_loose_salary.py (HIR-706): pay the first rule-based reader stored that the
stricter reader leaves empty (bonus-inclusive totals, pay for another place) is emptied,
through the repair workflow. Dry run by default; --apply writes only the salary; no job
or row is ever removed; a salary the model read itself is never touched.

The postings are cut from the live jobs named on the ticket (ids as keys)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db, job_facts
from app.pay_text_v1 import read_pay as read_pay_v1
from tests.test_pay_text import (
    ADOBE,
    ADOBE_QUOTE,
    ASSEMBLYAI,
    BAFIN,
    BASE_IN_TOTAL,
    BASE_IN_TOTAL_QUOTE,
    BLUE_CROSS,
    NEWTYN,
    NEWTYN_QUOTE,
    NOMINAL,
    RED_VENTURES,
    RED_VENTURES_QUOTE,
    ZYPP,
)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

TENSTORRENT = (
    "Compensation for all engineers at Tenstorrent ranges from $100k - $500k including "
    "base and variable compensation targets. Experience, skills, education, background "
    "and location all impact the actual offer made."
)
SIEMENS = (
    "**Our Benefits & Rewards**The total cash compensation range for this position is "
    "€85,100 to €215,700 with 30% of this being comprised of an annual incentive target."
)
GSK = (
    "• If you are based in Cambridge, MA; Waltham, MA; Rockville, MD; or San Francisco, CA, "
    "the annual base salary for new hires in this position ranges $158,400 to $264,000. "
    "The US salary ranges take into account a number of factors."
)
VISA = (
    "For roles located in the US, the estimated salary range for this position is "
    "$123,400.00 to $ 191,100.00 USD per year, which may include potential sales incentive "
    "payments (if applicable). Salary may vary depending on job-related factors."
)

# job id -> (posting, city, how its stored salary got there)
JOBS = {
    1260: (TENSTORRENT, "Austin", "rule"),
    2238: (SIEMENS, "Munich", "rule"),
    1191: (GSK, "London", "rule"),
    2573: (VISA, "Austin", "rule"),
    3448: (BAFIN, "Frankfurt", "rule"),  # base pay read right: kept
    3472: (ZYPP, "Amsterdam", "rule"),  # base pay read right: kept
    # Same figures, but quoted from another sentence than the pay sentence: not the first
    # reader's work, kept.
    1262: (TENSTORRENT, "Austin", "other sentence"),
}
# Live, 2238 and 2573 hold a shorter cut of the pay sentence than the first reader quotes
# (read from hiringradar.app/api/jobs/<id> on 2026-12-08): they are stored that way here.
LIVE_QUOTES = {
    2238: (
        "The total cash compensation range for this position is €85,100 to €215,700 with "
        "30% of this being comprised of an annual incentive target"
    ),
    2573: (
        "the estimated salary range for this position is $123,400.00 to $ 191,100.00 USD per year"
    ),
}
EMPTIED = {1260, 2238, 1191, 2573}
SALARY = ("salary_min", "salary_max", "salary_currency", "salary_period", "salary_signal")


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    for job_id, (text, city, how) in JOBS.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', 'AI Engineer', 'x', ?, ?, ?,"
            " 'ai-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, city, city, text),
        )
        first = read_pay_v1(job_facts.extraction_input("AI Engineer", text))
        assert first is not None, job_id  # the first reader did store pay for each of these
        quote = LIVE_QUOTES.get(job_id, first.quote)
        if how == "other sentence":
            quote = "Experience, skills, education, background and location all impact"
        facts = job_facts.Facts(summary="Builds AI.", salary_min=first.min,
                                salary_max=first.max, salary_currency=first.currency,
                                salary_period=first.period, salary_signal=quote)  # fmt: skip
        job_facts.store(c, job_id, facts, "f1", "m")
    c.commit()
    c.close()
    return p


def run(path, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "clear_loose_salary.py"), *args],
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


def listed(out):
    return {int(line.split(" · ")[0]) for line in out.splitlines() if " · " in line}


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check("clear_loose_salary.py") is None


def test_the_dry_run_lists_the_jobs_and_writes_nothing(path):
    before = snapshot(path)
    out = run(path)
    assert snapshot(path) == before
    assert listed(out) == EMPTIED
    assert "dry run: 4 job(s) would have their salary emptied" in out


def test_apply_empties_the_salary_and_nothing_else(path):
    jobs_before, facts_before = snapshot(path)
    run(path, "--apply")
    jobs_after, facts_after = snapshot(path)
    assert jobs_after == jobs_before  # no job removed or changed
    assert set(facts_after) == set(facts_before)  # no reading removed
    for job_id in EMPTIED:
        assert all(facts_after[job_id][k] is None for k in SALARY)
        rest = lambda d: {k: v for k, v in d.items() if not k.startswith("salary_")}  # noqa: E731
        assert rest(facts_after[job_id]) == rest(facts_before[job_id])
    # Base pay read right, and the model's own reading, are kept as they were.
    for job_id in set(JOBS) - EMPTIED:
        assert facts_after[job_id] == facts_before[job_id]
    # A second run finds nothing.
    assert "applied: 0 job(s)" in run(path, "--apply")


def test_a_salary_with_other_figures_than_the_first_reader_is_not_touched(path):
    # Other figures than the first reader reads, on a posting it would have emptied: the
    # salary did not come from that reader, so it stays.
    c = db.connect(path)
    c.execute("UPDATE job_facts SET salary_min = 41000, salary_max = 42000 WHERE job_id = 1260")
    c.commit()
    c.close()
    out = run(path, "--apply")
    assert 1260 not in listed(out)
    assert snapshot(path)[1][1260]["salary_max"] == 42000


def test_only_jobs_the_public_site_serves_are_touched(path):
    c = db.connect(path)
    c.execute("UPDATE job SET duplicate_of = 3448 WHERE id = 2238")
    c.commit()
    c.close()
    out = run(path, "--apply")
    assert listed(out) == EMPTIED - {2238}
    assert snapshot(path)[1][2238]["salary_max"] == 215700


@pytest.mark.parametrize("job_id", sorted(LIVE_QUOTES))
def test_a_shorter_cut_of_the_same_pay_sentence_is_emptied_2238_2573(path, job_id):
    c = db.connect(path)
    stored = c.execute("SELECT salary_signal FROM job_facts WHERE job_id = ?", (job_id,))
    assert stored.fetchone()[0] == LIVE_QUOTES[job_id]  # the quote as the live site holds it
    c.close()
    assert job_id in listed(run(path))
    run(path, "--apply")
    assert all(snapshot(path)[1][job_id][k] is None for k in SALARY)


# HIR-722: a salary the model read itself, whose figures are an OTE total including
# commission (job 3680), is emptied too; its reading keeps everything else.
def test_a_model_read_total_including_commission_is_emptied_3680(path):
    c = db.connect(path)
    c.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
        " family, first_seen, last_seen) VALUES (3680, 'AssemblyAI', 'Forward Deployed"
        " Engineer, Onboarding', 'x', 'London', 'London', ?, 'forward-deployed-engineer',"
        " '2026-12-09T00:00:00Z', '2026-12-09T00:00:00Z')",
        (ASSEMBLYAI,),
    )
    facts = job_facts.Facts(summary="Wins customers.", salary_min=80000, salary_max=125000,
                            salary_currency="GBP", salary_period="year",
                            salary_signal="Salary range: £80,000 - 125,000 OTE")  # fmt: skip
    job_facts.store(c, 3680, facts, "f1", "model")
    c.commit()
    c.close()
    _, before = snapshot(path)
    out = run(path)
    assert listed(out) == EMPTIED | {3680}
    run(path, "--apply")
    _, after = snapshot(path)
    assert all(after[3680][k] is None for k in SALARY)
    assert after[3680]["summary"] == before[3680]["summary"]
    for job_id in set(JOBS) - EMPTIED:
        assert after[job_id] == before[job_id]


# HIR-771: a model-read salary labelled "Total Cash Compensation Range" (job 3842) is
# emptied; a model-read base salary whose next sentence calls base "one part of total
# compensation" states a separate base figure and is kept.
def test_a_model_read_total_cash_compensation_is_emptied_and_a_base_inside_it_kept_3842(path):
    c = db.connect(path)
    for job_id, text in ((3842, RED_VENTURES), (3843, BASE_IN_TOTAL)):
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw,"
            " description_text, family, first_seen, last_seen) VALUES (?, 'Red Ventures',"
            " 'AI Engineering Manager | Platform', 'x', 'New York', 'New York', ?,"
            " 'ai-engineer', '2026-12-10T00:00:00Z', '2026-12-10T00:00:00Z')",
            (job_id, text),
        )
    total = job_facts.Facts(summary="Leads a platform team.", salary_min=185000,
                            salary_max=235000, salary_currency="USD", salary_period="year",
                            salary_signal=RED_VENTURES_QUOTE)  # fmt: skip
    base = job_facts.Facts(summary="Leads a platform team.", salary_min=150000,
                           salary_max=200000, salary_currency="USD", salary_period="year",
                           salary_signal=BASE_IN_TOTAL_QUOTE)  # fmt: skip
    job_facts.store(c, 3842, total, "f1", "model")
    job_facts.store(c, 3843, base, "f1", "model")
    c.commit()
    c.close()
    _, before = snapshot(path)
    assert listed(run(path)) == EMPTIED | {3842}
    run(path, "--apply")
    _, after = snapshot(path)
    assert all(after[3842][k] is None for k in SALARY)
    assert after[3842]["summary"] == before[3842]["summary"]
    assert after[3843] == before[3843]


# HIR-771 follow-up: the live dry run (repair run 48758519775) listed seven jobs; four of them
# hold the right pay. Each job here is stored as it is live: who read it, its figures and its
# quote. Only 2832 (pounds on a San Francisco job), 3483 (a total compensation figure) and
# 3842 (total cash compensation) are emptied.
ADOBE_2605 = ADOBE.replace("$139,000", "$172,500").replace("$177,900", "$211,800")
ADOBE_2605 = ADOBE_2605.replace("$257,550", "$306,625")
ADOBE_2605_QUOTE = ADOBE_QUOTE.replace("$177,900", "$211,800").replace("$257,550", "$306,625")
DRY_RUN = {
    # job id: (posting, places, (min, max, currency), quote, read by; None = first reader)
    1575: (ADOBE, ["San Jose"], (177900, 257550, "USD"), ADOBE_QUOTE, "model"),
    2605: (ADOBE_2605, ["San Francisco", "San Jose"], (211800, 306625, "USD"),
           ADOBE_2605_QUOTE, "model"),
    2786: (ADOBE_2605, ["San Jose"], (211800, 306625, "USD"), ADOBE_2605_QUOTE, "model"),
    3012: (BLUE_CROSS, ["Boston"], (151200, 184800, "USD"), None, None),
    2832: (NOMINAL, ["San Francisco"], (180000, 220000, "GBP"), None, None),
    3483: (NEWTYN, ["New York"], (185000, 215000, "USD"), NEWTYN_QUOTE, "model"),
    3842: (RED_VENTURES, ["Austin"], (185000, 235000, "USD"), RED_VENTURES_QUOTE, "model"),
}  # fmt: skip


@pytest.mark.parametrize("job_id", sorted(DRY_RUN))
def test_the_live_dry_run_empties_only_the_wrong_pay(path, job_id):
    text, places, (lo, hi, cur), quote, how = DRY_RUN[job_id]
    c = db.connect(path)
    c.execute(
        "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
        " family, first_seen, last_seen) VALUES (?, 'Acme', 'AI Engineer', 'x', ?, ?, ?,"
        " 'ai-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
        (job_id, places[0], places[0], text),
    )
    for place in places:
        c.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place))
    if how is None:  # the first rule-based reader stored it
        first = read_pay_v1(job_facts.extraction_input("AI Engineer", text))
        assert (first.min, first.max, first.currency) == (lo, hi, cur)
        quote = first.quote
    facts = job_facts.Facts(summary="Builds AI.", salary_min=lo, salary_max=hi,
                            salary_currency=cur, salary_period="year", salary_signal=quote)  # fmt: skip
    job_facts.store(c, job_id, facts, "f1", how or "m")
    c.commit()
    c.close()
    wrong = job_id in {2832, 3483, 3842}
    assert (job_id in listed(run(path))) is wrong
    run(path, "--apply")
    kept = snapshot(path)[1][job_id]
    assert (kept["salary_max"] is None) is wrong


# HIR-689 (2026-12-10 audit): a model-read single figure whose quote gives it as a floor,
# "$110,000 + depending on qualifications" (job 3735), is emptied; a model-read single
# figure that is a plain salary (3736) is kept, as is everything else in the reading.
def test_a_model_read_floor_stored_as_one_figure_is_emptied_3735(path):
    c = db.connect(path)
    posts = {
        3735: ("Salary: $110,000 + depending on qualifications.", "$110,000 + depending on qualifications"),
        3736: ("Salary: $110,000 per year, paid monthly.", "$110,000 per year"),
    }  # fmt: skip
    for job_id, (text, quote) in posts.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw,"
            " description_text, family, first_seen, last_seen) VALUES (?, 'University',"
            " 'AI Engineer', 'x', 'Austin', 'Austin', ?, 'ai-engineer',"
            " '2026-12-10T00:00:00Z', '2026-12-10T00:00:00Z')",
            (job_id, text),
        )
        facts = job_facts.Facts(summary="Builds AI.", salary_min=110000, salary_max=110000,
                                salary_currency="USD", salary_period="year",
                                salary_signal=quote)  # fmt: skip
        job_facts.store(c, job_id, facts, "f1", "model")
    c.commit()
    c.close()
    _, before = snapshot(path)
    assert listed(run(path)) == EMPTIED | {3735}
    run(path, "--apply")
    _, after = snapshot(path)
    assert all(after[3735][k] is None for k in SALARY)
    assert after[3735]["summary"] == before[3735]["summary"]
    assert after[3736] == before[3736]
    assert listed(run(path)) == set()  # safe to run twice


# HIR-923: single figures stored from a minimum written another way ("€60,000 or more",
# "over €60,000", "Minimum salary: $120,000", "Mindestgehalt:") are emptied by the clean-up;
# a plain single salary (9004) is kept.
def test_a_minimum_in_any_wording_stored_as_one_figure_is_emptied(path):
    c = db.connect(path)
    posts = {
        9001: ("Salary: €60,000 or more a year.", "€60,000 or more", 60000, "EUR"),
        9002: ("Salary: over €60,000 a year.", "over €60,000", 60000, "EUR"),
        9003: ("Minimum salary: $120,000 per year.", "Minimum salary: $120,000", 120000, "USD"),
        9004: ("Salary: $110,000 per year, paid monthly.", "$110,000 per year", 110000, "USD"),
        9005: ("Mindestgehalt: 60.000 € pro Jahr.", "Mindestgehalt: 60.000 €", 60000, "EUR"),
    }
    for job_id, (text, quote, value, cur) in posts.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw,"
            " description_text, family, first_seen, last_seen) VALUES (?, 'Acme',"
            " 'AI Engineer', 'x', 'Austin', 'Austin', ?, 'ai-engineer',"
            " '2026-12-17T00:00:00Z', '2026-12-17T00:00:00Z')",
            (job_id, text),
        )
        facts = job_facts.Facts(summary="Builds AI.", salary_min=value, salary_max=value,
                                salary_currency=cur, salary_period="year",
                                salary_signal=quote)  # fmt: skip
        job_facts.store(c, job_id, facts, "f1", "model")
    c.commit()
    c.close()
    _, before = snapshot(path)
    assert listed(run(path)) == EMPTIED | {9001, 9002, 9003, 9005}
    run(path, "--apply")
    _, after = snapshot(path)
    for job_id in (9001, 9002, 9003, 9005):
        assert all(after[job_id][k] is None for k in SALARY)
        assert after[job_id]["summary"] == before[job_id]["summary"]
    assert after[9004] == before[9004]
    assert listed(run(path)) == set()  # safe to run twice


# HIR-822: "USD 121, per year" (job 4209), a figure the job board cut off, is emptied; an
# internship at EUR 350 a month (job 2206) is real pay and is kept.
def test_a_yearly_salary_too_small_to_be_one_is_emptied_4209(path):
    c = db.connect(path)
    posts = {
        4209: ("Base salary range: USD 121, per year (Seattle, WA onsite).", "Seattle", 121, "USD", "year"),
        2206: ("Een stagevergoeding van € 350 per maand", "Amsterdam", 350, "EUR", "month"),
    }  # fmt: skip
    for job_id, (text, city, n, cur, period) in posts.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw,"
            " description_text, family, first_seen, last_seen) VALUES (?, 'Acme',"
            " 'AI Engineer', 'x', ?, ?, ?, 'ai-engineer',"
            " '2026-12-14T00:00:00Z', '2026-12-14T00:00:00Z')",
            (job_id, city, city, text),
        )
        facts = job_facts.Facts(summary="Builds AI.", salary_min=n, salary_max=n,
                                salary_currency=cur, salary_period=period,
                                salary_signal=text)  # fmt: skip
        job_facts.store(c, job_id, facts, "f1", "model")
    c.commit()
    c.close()
    _, before = snapshot(path)
    assert listed(run(path)) == EMPTIED | {4209}
    run(path, "--apply")
    _, after = snapshot(path)
    assert all(after[4209][k] is None for k in SALARY)
    assert after[4209]["summary"] == before[4209]["summary"]
    assert after[2206] == before[2206]
    assert listed(run(path)) == set()  # safe to run twice


# HIR-822 follow-up: a base range with extras on top (job 4091) is kept, and a posting stored
# as markup is judged on the text the site shows, whichever text its quote came from.
def test_a_base_range_with_incentives_on_top_is_kept_4091(path):
    plain = "The annual salary range is $250,800–$286,200, with performance-based incentives."
    markup = (
        "<p>The annual salary range is $250,800&ndash;$286,200, with performance-based "
        "incentives.</p><p>Apply</p>"
    )
    total = "<p>Salary range:</p><p>$185,000 - $235,000 OTE</p>"
    posts = {
        4091: (plain, "The annual salary range is $250,800–$286,200", 250800, 286200),
        5001: (markup, "The annual salary range is $250,800–$286,200", 250800, 286200),
        5002: (total, "$185,000 - $235,000", 185000, 235000),
    }
    c = db.connect(path)
    for job_id, (text, quote, lo, hi) in posts.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw,"
            " description_text, family, first_seen, last_seen) VALUES (?, 'Acme',"
            " 'AI Engineer', 'x', 'San Jose', 'San Jose', ?, 'ai-engineer',"
            " '2026-12-14T00:00:00Z', '2026-12-14T00:00:00Z')",
            (job_id, text),
        )
        facts = job_facts.Facts(summary="Builds AI.", salary_min=lo, salary_max=hi,
                                salary_currency="USD", salary_period="year",
                                salary_signal=quote)  # fmt: skip
        job_facts.store(c, job_id, facts, "f1", "model")
    c.commit()
    c.close()
    assert listed(run(path)) == EMPTIED | {5002}


# HIR-922: a year's salary stored as monthly pay is emptied too; real monthly pay is kept.
def test_a_yearly_salary_stored_as_monthly_is_emptied(path):
    c = db.connect(path)
    posts = {
        5001: ("Salary: €70,000 – €90,000, plus a monthly team event.", 70000, 90000),
        5002: ("Salary: €4,500 per month.", 4500, 4500),
    }
    for job_id, (text, lo, hi) in posts.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw,"
            " description_text, family, first_seen, last_seen) VALUES (?, 'Acme',"
            " 'AI Engineer', 'x', 'Berlin', 'Berlin', ?, 'ai-engineer',"
            " '2026-12-16T00:00:00Z', '2026-12-16T00:00:00Z')",
            (job_id, text),
        )
        facts = job_facts.Facts(summary="Builds AI.", salary_min=lo, salary_max=hi,
                                salary_currency="EUR", salary_period="month",
                                salary_signal=text)  # fmt: skip
        job_facts.store(c, job_id, facts, "f1", "model")
    c.commit()
    c.close()
    _, before = snapshot(path)
    assert listed(run(path)) == EMPTIED | {5001}
    run(path, "--apply")
    _, after = snapshot(path)
    assert all(after[5001][k] is None for k in SALARY)
    assert after[5002] == before[5002]


# HIR-1176 (810-2, 810-3, 855-4): stored single-figure rows with over-short quotes from floor
# postings, common minimum wordings, and trailing "+" after currency are emptied; a plain
# single salary with a short quote (9106) and a full min/max range (9107) are kept.
def test_hir_1176_over_short_quotes_and_floors_are_emptied(path):
    c = db.connect(path)
    posts = {
        9101: ("Salary: from €60,000 a year.", "€60,000", 60000, 60000, "EUR"),
        9102: ("Minimum Pay Range\n€60,000", "€60,000", 60000, 60000, "EUR"),
        9103: ("Salary: €60,000 or more", "€60,000", 60000, 60000, "EUR"),
        9104: (
            "Minimum salary of €60,000 per year.",
            "Minimum salary of €60,000 per year.",
            60000,
            60000,
            "EUR",
        ),
        9105: ("Salary: 90.000€+ Bonus", "90.000€+ Bonus", 90000, 90000, "EUR"),
        9106: ("Salary: €60,000 a year.", "€60,000", 60000, 60000, "EUR"),
        9107: (
            "Minimum Pay Range\n€60,000\nMaximum Pay Range\n€80,000",
            "€60,000",
            60000,
            80000,
            "EUR",
        ),
    }
    for job_id, (text, quote, lo, hi, cur) in posts.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw,"
            " description_text, family, first_seen, last_seen) VALUES (?, 'Acme',"
            " 'AI Engineer', 'x', 'Berlin', 'Berlin', ?, 'ai-engineer',"
            " '2026-12-22T00:00:00Z', '2026-12-22T00:00:00Z')",
            (job_id, text),
        )
        facts = job_facts.Facts(
            summary="Builds AI.",
            salary_min=lo,
            salary_max=hi,
            salary_currency=cur,
            salary_period="year",
            salary_signal=quote,
        )
        job_facts.store(c, job_id, facts, "f1", "model")
    c.commit()
    c.close()
    _, before = snapshot(path)
    assert listed(run(path)) == EMPTIED | {9101, 9102, 9103, 9104, 9105}
    run(path, "--apply")
    _, after = snapshot(path)
    for job_id in (9101, 9102, 9103, 9104, 9105):
        assert all(after[job_id][k] is None for k in SALARY)
        assert after[job_id]["summary"] == before[job_id]["summary"]
    assert after[9106] == before[9106]
    assert after[9107] == before[9107]
    assert listed(run(path)) == set()


# HIR-1061 (job 428): a model-read salary whose posting sentence says the band covers
# "base and equity" is emptied; a base salary with "+ equity" on top is kept.
def test_hir_1061_base_and_equity_band_is_emptied_428(path):
    from tests.test_pay_text import CLERA_428, CLERA_428_QUOTE

    c = db.connect(path)
    posts = {
        428: (CLERA_428, CLERA_428_QUOTE, 180000, 400000),
        429: (
            "Base salary: $180,000 - $220,000 + equity.",
            "$180,000 - $220,000",
            180000,
            220000,
        ),
    }
    for job_id, (text, quote, lo, hi) in posts.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw,"
            " description_text, family, first_seen, last_seen) VALUES (?, 'Clera',"
            " 'AI Engineer (Mid-Level)', 'x', 'San Francisco', 'San Francisco', ?,"
            " 'ai-engineer', '2026-12-22T00:00:00Z', '2026-12-22T00:00:00Z')",
            (job_id, text),
        )
        facts = job_facts.Facts(
            summary="Builds AI.",
            salary_min=lo,
            salary_max=hi,
            salary_currency="USD",
            salary_period="year",
            salary_signal=quote,
        )
        job_facts.store(c, job_id, facts, "f1", "model")
    c.commit()
    c.close()
    _, before = snapshot(path)
    assert listed(run(path)) == EMPTIED | {428}
    run(path, "--apply")
    _, after = snapshot(path)
    assert all(after[428][k] is None for k in SALARY)
    assert after[428]["summary"] == before[428]["summary"]
    assert after[429] == before[429]
    assert listed(run(path)) == set()


# HIR-896: older HTML postings whose pay sits in a bullet, after a "Range:" sub-label, or in
# a sentence under a "Salary" / "Base salary" heading still state that salary after cleaning,
# so re-running the clean-up keeps all three; a total-compensation bullet (9204) is emptied.
def test_hir_896_heading_layouts_in_html_are_kept_by_cleanup(path):
    c = db.connect(path)
    posts = {
        9201: "<h3>Salary:</h3><ul><li>€60.000 - €80.000</li></ul>",
        9202: "<h3>Salary</h3><p>Range:</p><p>€60.000 - €80.000 per year</p>",
        9203: "<h3>Base salary</h3><p>The range is €60.000 - €80.000 per year</p>",
        9204: "<h3>Total compensation</h3><ul><li>€60.000 - €80.000</li></ul>",
    }
    for job_id, text in posts.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw,"
            " description_text, family, first_seen, last_seen) VALUES (?, 'Acme',"
            " 'AI Engineer', 'x', 'Berlin', 'Berlin', ?, 'ai-engineer',"
            " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, text),
        )
        first = read_pay_v1(job_facts.extraction_input("AI Engineer", text))
        assert first is not None, job_id
        assert (first.min, first.max, first.currency, first.period) == (
            60000,
            80000,
            "EUR",
            "year",
        )
        facts = job_facts.Facts(
            summary="Builds AI.",
            salary_min=first.min,
            salary_max=first.max,
            salary_currency=first.currency,
            salary_period=first.period,
            salary_signal=first.quote,
        )
        job_facts.store(c, job_id, facts, "f1", "m")
    c.commit()
    c.close()
    _, before = snapshot(path)
    assert listed(run(path)) == EMPTIED | {9204}
    run(path, "--apply")
    _, after = snapshot(path)
    for job_id in (9201, 9202, 9203):
        assert after[job_id] == before[job_id]
    assert all(after[9204][k] is None for k in SALARY)
    assert listed(run(path)) == set()


# HIR-827 (job 2043): a closed Databricks job whose stored salary came from a single
# "Zone 1 Pay Range" (plain text or HTML, full quote or figures-only quote) is emptied by the
# clean-up; a zone that explicitly names every city of the job (2045) is kept.
def test_hir_827_single_unnamed_zone_is_emptied_2043(path):
    from tests.test_pay_text import DATABRICKS_2043

    c = db.connect(path)
    posts = {
        2043: (
            DATABRICKS_2043,
            "Zone 1 Pay Range\n$219,765—$302,220 USD",
            ["San Francisco", "New York", "Boston", "Chicago"],
        ),
        2044: (
            "<h3>Zone 1 Pay Range</h3><p>$219,765&mdash;$302,220 USD</p>",
            "$219,765—$302,220 USD",
            ["San Francisco", "New York", "Boston", "Chicago"],
        ),
        2046: (
            "<h3>Zone 1 Pay Range</h3>\n<p>$219,765&mdash;$302,220 USD</p>",
            "$219,765-$302,220 USD",
            ["San Francisco", "New York", "Boston", "Chicago"],
        ),
        2045: (
            "Zone 1 (San Francisco) Pay Range: $219,765 - $302,220 USD",
            "Zone 1 (San Francisco) Pay Range: $219,765 - $302,220 USD",
            ["San Francisco"],
        ),
    }
    for job_id, (text, quote, places) in posts.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw,"
            " description_text, family, first_seen, last_seen) VALUES (?, 'Databricks',"
            " 'Staff AI Engineer', 'x', ?, ?, ?, 'ai-engineer',"
            " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, places[0], ", ".join(places), text),
        )
        for place in places:
            c.execute(
                "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
            )
        facts = job_facts.Facts(
            summary="Builds AI platforms.",
            salary_min=219765,
            salary_max=302220,
            salary_currency="USD",
            salary_period="year",
            salary_signal=quote,
        )
        job_facts.store(c, job_id, facts, "f1", "m")
    c.commit()
    c.close()
    _, before = snapshot(path)
    assert listed(run(path)) == EMPTIED | {2043, 2044, 2046}
    run(path, "--apply")
    _, after = snapshot(path)
    for job_id in (2043, 2044, 2046):
        assert all(after[job_id][k] is None for k in SALARY)
        assert after[job_id]["summary"] == before[job_id]["summary"]
    assert after[2045] == before[2045]
    assert listed(run(path)) == set()
