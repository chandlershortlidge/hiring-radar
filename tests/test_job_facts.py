"""The facts reading behind the opened job (HIR-545): validation, the queue, storage, the
API field and both ways of calling the model. No live call anywhere: `call_fn` and
`batch_fn` stand in for the API."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import db, job_facts, queries
from app.ingest import ingest_one, now_iso
from app.sources import Posting

FIXTURES = Path(__file__).parent / "fixtures"

POSTING = (
    "We build search for lawyers. You will build retrieval pipelines and ship LLM features. "
    "We need 6+ years of experience in software engineering. This role is hybrid, 3 days a week "
    "in our Berlin office. Salary: €78.000 – €88.000 / year. A Bachelor's degree in Computer "
    "Science or a related field is required. "
) * 2
ANSWER = {
    "summary": "Build search for lawyers. Ship LLM features.",
    "duties": [
        "Build retrieval pipelines",
        "Ship LLM features",
        "Mentor engineers",
        "A fourth one",
    ],
    "work_mode": "hybrid",
    "work_mode_signal": "This role is hybrid",
    "years_min": 6,
    "years_max": None,
    "years_signal": "6+ years of experience",
    "salary_min": 78000,
    "salary_max": 88000,
    "salary_currency": "EUR",
    "salary_period": "year",
    "salary_signal": "€78.000 – €88.000 / year",
    "education_field": "Computer Science or related",
    "education_signal": "Bachelor's degree in Computer Science or a related field",
}
# The same posting with a second, different pay figure: the rule-based pay reader (HIR-689)
# reads nothing from it, so these tests see only what the model's answer carries.
MODEL_ONLY = POSTING + "Pay rises to €95.000 a year after the first year. "
USAGE = dict(
    input_tokens=1500, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0
)


def message(answer=None, usage=USAGE, name="record_facts"):
    block = SimpleNamespace(
        type="tool_use", name=name, input=answer if answer is not None else ANSWER
    )
    return SimpleNamespace(stop_reason="tool_use", content=[block], usage=SimpleNamespace(**usage))


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def add(conn, sid="a1", text=POSTING, city="Berlin"):
    res = ingest_one(
        conn=conn,
        p=Posting(
            "arbeitnow",
            sid,
            "",
            f"Company {sid}",
            f"AI Engineer {sid}",
            city,
            f"{text} Ref {sid}." if len(text) > 100 else text,
        ),
    )
    assert res.job_id or text == "too short", res
    return res.job_id


# --- validation ---------------------------------------------------------------------


def test_a_full_answer_is_kept_and_duties_are_capped_at_three():
    f = job_facts.parse_facts(ANSWER, POSTING)
    assert f.work_mode == "hybrid" and f.years_min == 6 and f.years_max is None
    assert (f.salary_min, f.salary_max, f.salary_currency, f.salary_period) == (
        78000,
        88000,
        "EUR",
        "year",
    )
    assert f.education_field == "Computer Science or related"
    assert f.duties == ("Build retrieval pipelines", "Ship LLM features", "Mentor engineers")


@pytest.mark.parametrize(
    "key,prefix",
    [
        ("work_mode_signal", "work_mode"),
        ("years_signal", "years_min"),
        ("salary_signal", "salary_min"),
        ("education_signal", "education_field"),
    ],
)
def test_a_fact_whose_quote_is_not_in_the_posting_is_dropped(key, prefix):
    f = job_facts.parse_facts({**ANSWER, key: "words the posting never says"}, MODEL_ONLY)
    assert getattr(f, prefix) is None
    assert f.summary  # the rest of the answer survives


def test_a_fact_without_any_quote_is_dropped():
    f = job_facts.parse_facts({**ANSWER, "work_mode_signal": None, "salary_signal": ""}, MODEL_ONLY)
    assert f.work_mode is None and f.salary_min is None


@pytest.mark.parametrize(
    "change",
    [{"years_min": 50}, {"years_min": 8, "years_max": 3}, {"years_min": -1}, {"years_min": True}],
)
def test_impossible_years_are_dropped(change):
    assert job_facts.parse_facts({**ANSWER, **change}, POSTING).years_min is None


@pytest.mark.parametrize(
    "change",
    [
        {"salary_min": 0},
        {"salary_min": 90000, "salary_max": 80000},
        {"salary_currency": "BTC"},
        {"salary_period": "week"},
        {"salary_min": None, "salary_max": None},
        {"salary_min": None, "salary_max": 0},
    ],
)
def test_impossible_salaries_are_dropped(change):
    f = job_facts.parse_facts({**ANSWER, **change}, MODEL_ONLY)
    assert (f.salary_min, f.salary_max, f.salary_currency) == (None, None, None)


# HIR-689: when the model's salary is missing or dropped, the rule-based pay reader fills
# it from the posting, quoted; it never replaces a salary the model gave that passed.
def test_a_dropped_salary_is_filled_by_the_rule_based_reader():
    f = job_facts.parse_facts({**ANSWER, "salary_period": None}, POSTING)
    assert (f.salary_min, f.salary_max, f.salary_currency, f.salary_period) == (
        78000,
        88000,
        "EUR",
        "year",
    )
    assert f.salary_signal == "Salary: €78.000 – €88.000 / year."


def test_a_salary_the_model_gave_is_never_replaced_by_the_rule_based_reader():
    answer = {**ANSWER, "salary_min": 80000, "salary_signal": "€78.000 – €88.000 / year"}
    assert job_facts.parse_facts(answer, POSTING).salary_min == 80000


def test_the_rule_based_reader_fills_nothing_when_the_posting_says_two_things():
    f = job_facts.parse_facts({**ANSWER, "salary_min": None, "salary_max": None}, MODEL_ONLY)
    assert f.salary_max is None and f.salary_signal is None


def test_a_single_salary_figure_is_both_ends():
    f = job_facts.parse_facts({**ANSWER, "salary_max": None}, POSTING)
    assert (f.salary_min, f.salary_max) == (78000, 78000)


# HIR-570: two pay lines that were stated in the posting but stored empty.
HOURLY = "Hourly Base Pay Rate\n\n$28—$68 USD\n\nEqual Opportunity Employment Policy"
UP_TO = "Salary: Up to £90,000 + Excellent Benefits"


def _salary(answer, text):
    f = job_facts.parse_facts({**ANSWER, **answer}, text)
    return (f.salary_min, f.salary_max, f.salary_currency, f.salary_period)


@pytest.mark.parametrize("signal", ["$28—$68 USD", "$28-$68 USD", "$28–$68 USD"])
def test_an_hourly_range_with_a_long_dash_is_kept_however_the_dash_is_copied(signal):
    answer = dict(
        salary_min=28,
        salary_max=68,
        salary_currency="USD",
        salary_period="hour",
        salary_signal=signal,
    )
    assert _salary(answer, HOURLY) == (28, 68, "USD", "hour")


def test_up_to_a_figure_keeps_the_max_with_no_min():
    answer = dict(
        salary_min=None,
        salary_max=90000,
        salary_currency="GBP",
        salary_period="year",
        salary_signal="Up to £90,000",
    )
    assert _salary(answer, UP_TO) == (None, 90000, "GBP", "year")


def test_the_reader_is_told_that_up_to_is_a_max_alone():
    assert '"up to X" with no lower figure is min null, max X' in job_facts.PROMPT


def test_an_up_to_salary_reaches_the_api_sort_and_filter(conn):
    a, b = add(conn, "a1", UP_TO * 40), add(conn, "a2")
    up_to = dict(
        salary_min=None,
        salary_max=90000,
        salary_currency="GBP",
        salary_period="year",
        salary_signal="Up to £90,000",
    )
    job_facts.store(conn, a, job_facts.parse_facts({**ANSWER, **up_to}, UP_TO), "v", "m")
    job_facts.store(conn, b, job_facts.parse_facts(ANSWER, POSTING), "v", "m")
    salary = {"min": None, "max": 90000, "currency": "GBP", "period": "year"}
    now = now_iso()
    assert queries.job_detail(conn, a, now, include_incubating=True)["salary"] == salary
    listed = queries.list_jobs(
        conn, queries.Filters(), now, "salary", 10, 0, include_incubating=True, min_salary=89000
    )["jobs"]
    assert [(j["id"], j["salary"]) for j in listed] == [(a, salary)]


def test_an_unknown_work_mode_is_dropped():
    assert job_facts.parse_facts({**ANSWER, "work_mode": "flexible"}, POSTING).work_mode is None


def test_an_answer_with_no_summary_and_no_duties_is_a_failed_reading():
    with pytest.raises(job_facts.FactsError):
        job_facts.facts_from_message(message({**ANSWER, "summary": "", "duties": []}), POSTING)


def test_a_reply_without_the_tool_call_is_a_failed_reading():
    with pytest.raises(job_facts.FactsError):
        job_facts.facts_from_message(message(name="something_else"), POSTING)


# --- the queue and storage ----------------------------------------------------------


def test_the_queue_holds_open_unread_jobs_only(conn):
    good = add(conn, "a1")
    add(conn, "a2", text="too short")  # a fragment is never read
    closed = add(conn, "a3")
    conn.execute("UPDATE job SET last_seen = '2020-01-01T00:00:00Z' WHERE id = ?", (closed,))
    conn.execute(
        "UPDATE job_source SET last_seen = '2020-01-01T00:00:00Z' WHERE job_id = ?", (closed,)
    )
    legacy = add(conn, "a4")
    conn.execute("UPDATE job SET extracted_version = 'legacy' WHERE id = ?", (legacy,))
    ids = [r["id"] for r in job_facts.pending_jobs(conn, job_facts.facts_version())]
    assert ids == [good]


def test_a_job_read_at_the_current_version_leaves_the_queue_and_an_older_one_returns(conn):
    job = add(conn)
    v = job_facts.facts_version()
    job_facts.store(conn, job, job_facts.parse_facts(ANSWER, POSTING), v, "m")
    assert job_facts.pending_jobs(conn, v) == []
    assert [r["id"] for r in job_facts.pending_jobs(conn, "f1-other")] == [job]


def test_a_named_job_is_read_even_when_closed(conn):
    job = add(conn)
    conn.execute("UPDATE job SET last_seen = '2020-01-01T00:00:00Z' WHERE id = ?", (job,))
    conn.execute(
        "UPDATE job_source SET last_seen = '2020-01-01T00:00:00Z' WHERE job_id = ?", (job,)
    )
    assert [
        r["id"] for r in job_facts.pending_jobs(conn, job_facts.facts_version(), job_ids=[job])
    ] == [job]
    assert job_facts.pending_jobs(conn, job_facts.facts_version(), job_ids=[]) == []


def test_the_job_detail_carries_the_facts_and_the_region(conn):
    job = add(conn)
    assert queries.job_detail(conn, job, now_iso())["facts"] is None
    job_facts.store(
        conn, job, job_facts.parse_facts(ANSWER, POSTING), job_facts.facts_version(), "m"
    )
    d = queries.job_detail(conn, job, now_iso())
    assert d["region"] == "europe"
    assert d["facts"]["duties"] == [
        "Build retrieval pipelines",
        "Ship LLM features",
        "Mentor engineers",
    ]
    assert d["facts"]["salary_currency"] == "EUR" and d["facts"]["work_mode"] == "hybrid"
    assert "usage" not in d["facts"]


def test_the_list_row_carries_the_work_mode(conn):
    # HIR-604: the job list's rows show a work-mode tag, so the list sends the stored
    # work mode; None until the facts reading ran.
    job = add(conn)
    assert queries.list_jobs(conn, queries.Filters(), now_iso())["jobs"][0]["work_mode"] is None
    job_facts.store(
        conn, job, job_facts.parse_facts(ANSWER, POSTING), job_facts.facts_version(), "m"
    )
    assert queries.list_jobs(conn, queries.Filters(), now_iso())["jobs"][0]["work_mode"] == "hybrid"


def test_the_list_row_carries_the_summary(conn):
    # HIR-694: a list row shows one line of the job's summary, the same text the opened
    # job leads with; None until the facts reading ran, and then the row shows none.
    job = add(conn)
    assert queries.list_jobs(conn, queries.Filters(), now_iso())["jobs"][0]["summary"] is None
    job_facts.store(
        conn, job, job_facts.parse_facts(ANSWER, POSTING), job_facts.facts_version(), "m"
    )
    row = queries.list_jobs(conn, queries.Filters(), now_iso())["jobs"][0]
    assert row["summary"] == queries.job_detail(conn, job, now_iso())["facts"]["summary"]
    assert row["summary"]


def test_a_us_job_is_in_the_us_region(conn):
    job = add(conn, city="San Francisco")
    assert queries.job_detail(conn, job, now_iso())["region"] == "us"


# --- running ------------------------------------------------------------------------


def test_a_direct_run_stores_each_reading_and_reports_failures(conn):
    ok, bad = add(conn, "a1"), add(conn, "a2")
    sent = []

    def call(request):
        sent.append(request)
        if len(sent) == 2:
            raise RuntimeError("overloaded")
        return message()

    r = job_facts.read_pending(conn, call_fn=call, log=lambda *_: None)
    assert (r.attempted, r.succeeded, [j for j, _ in r.failed]) == (2, 1, [bad])
    assert r.cost_eur > 0
    assert job_facts.facts_for(conn, ok)["years_min"] == 6
    assert job_facts.facts_for(conn, bad) is None  # retried next run
    assert "Berlin" in sent[0]["messages"][0]["content"]  # the city picks the salary range


def test_a_batch_run_stores_results_like_direct_ones(conn):
    a, b = add(conn, "a1"), add(conn, "a2")

    def batch(requests):
        assert {r["custom_id"] for r in requests} == {str(a), str(b)}
        return {
            str(a): SimpleNamespace(type="succeeded", message=message()),
            str(b): SimpleNamespace(type="expired"),
        }

    r = job_facts.read_pending(conn, batch=True, batch_fn=batch, log=lambda *_: None)
    assert (r.succeeded, len(r.failed)) == (1, 1)
    assert r.model == job_facts.DEFAULT_MODEL and r.tokens.input > 0 and r.tokens.output > 0
    assert job_facts.facts_for(conn, a)["summary"].startswith("Build search")


def test_nothing_to_read_never_calls_the_model(conn):
    r = job_facts.read_pending(conn, call_fn=lambda _: pytest.fail("called"), log=lambda *_: None)
    assert r.attempted == 0


def test_a_run_above_the_cap_reads_nothing(conn, monkeypatch):
    add(conn)
    monkeypatch.setattr(job_facts, "RUN_CAP_EUR", 0.0)
    lines = []
    r = job_facts.read_pending(conn, call_fn=lambda _: pytest.fail("called"), log=lines.append)
    assert r.attempted == 0 and r.skipped_over_cap == 1 and "cap" in lines[0]


def test_the_tool_schema_keeps_nullable_enums_as_any_of():
    props = job_facts.TOOL["input_schema"]["properties"]
    for key in ("work_mode", "salary_currency", "salary_period"):
        assert "anyOf" in props[key]
    assert set(job_facts.TOOL["input_schema"]["required"]) == set(props)
    json.dumps(job_facts.TOOL)


def test_the_switch_turns_every_reading_off(conn, monkeypatch):
    add(conn)
    monkeypatch.setenv("HIRING_RADAR_FACTS", "off")
    r = job_facts.read_pending(conn, call_fn=lambda _: pytest.fail("called"), log=lambda *_: None)
    assert r.attempted == 0


# --- room to finish on long postings (HIR-642) ----------------------------------------

# Job 99's posting (DKB, Senior Applied AI Engineer, German), one of the 822 jobs whose
# reading stopped at the old 1024-token cap and stored nothing, every night.
JOB_99 = (FIXTURES / "job_facts" / "job_99.txt").read_text()
JOB_99_ANSWER = {
    "summary": "Build GenAI and machine-learning software at a German bank. "
    "The bank finances energy, housing and public services.",
    "duties": [
        "Design and build software on foundation models and classic ML",
        "Ship GenAI and NLP applications end to end",
        "Write well-tested Python and set up CI/CD and monitoring",
    ],
    "work_mode": "hybrid",
    "work_mode_signal": "flexibles und mobiles Arbeiten",
    "years_min": None,
    "years_max": None,
    "years_signal": None,
    "salary_min": None,
    "salary_max": None,
    "salary_currency": None,
    "salary_period": None,
    "salary_signal": None,
    "education_field": "a quantitative field",
    "education_signal": "Mathematik, Physik, (Wirtschafts-)Informatik oder eines anderen "
    "quantitativen Studiengangs",
}


def a_model_that_needs(tokens):
    """A stand-in for the live model on these postings: its answer takes `tokens` output
    tokens, and it stops at the request's cap, as the API does, when that is fewer."""

    def call(request):
        if request["max_tokens"] < tokens:
            cut = SimpleNamespace(type="text", text="I'll read the posting")
            return SimpleNamespace(
                stop_reason="max_tokens",
                content=[cut],
                usage=SimpleNamespace(**{**USAGE, "output_tokens": request["max_tokens"]}),
            )
        return message(JOB_99_ANSWER, usage={**USAGE, "output_tokens": tokens})

    return call


def test_a_long_german_posting_that_ran_past_the_old_cap_is_read_and_stored(conn):
    job = add(conn, "dkb", text=JOB_99)
    r = job_facts.read_pending(conn, call_fn=a_model_that_needs(1500), log=lambda *_: None)
    assert (r.attempted, r.succeeded, r.failed) == (1, 1, [])
    facts = job_facts.facts_for(conn, job)
    assert facts["work_mode"] == "hybrid"
    assert facts["education_field"] == "a quantitative field"


def test_the_old_cap_is_what_failed_these_postings(conn, monkeypatch):
    # The same posting and stand-in at the old cap: the failure the 822 jobs showed.
    job = add(conn, "dkb", text=JOB_99)
    monkeypatch.setattr(job_facts, "MAX_TOKENS", 1024)
    r = job_facts.read_pending(conn, call_fn=a_model_that_needs(1500), log=lambda *_: None)
    assert [j for j, _ in r.failed] == [job]
    assert "max_tokens" in r.failed[0][1]
    assert job_facts.facts_for(conn, job) is None


def test_the_facts_reading_has_the_room_the_skill_reading_has():
    # Same model, same habit of long answers: the skill reading's cap was measured for it.
    from app import extract

    req = job_facts.build_request("Senior Applied AI Engineer", JOB_99, "Berlin")
    assert req["max_tokens"] == job_facts.MAX_TOKENS >= extract.MAX_TOKENS


def test_raising_the_cap_re_reads_no_stored_job(monkeypatch):
    # Jobs that already have a reading keep it: the cap is not part of the reading's version.
    before = job_facts.facts_version()
    monkeypatch.setattr(job_facts, "MAX_TOKENS", 1024)
    assert job_facts.facts_version() == before


# HIR-722: a model salary that is a total with commission (OTE) is not base pay.
@pytest.mark.parametrize(
    "signal", ["Salary range: £80,000 - 125,000 OTE", "Salary range: £80,000 - 125,000"]
)
def test_a_model_salary_that_includes_commission_is_dropped_3680(signal):
    from tests.test_pay_text import ASSEMBLYAI

    text = ASSEMBLYAI if "OTE" in signal else ASSEMBLYAI.replace(" OTE", "")
    answer = {"salary_min": 80000, "salary_max": 125000, "salary_currency": "GBP",
              "salary_signal": signal}  # fmt: skip
    assert _salary(answer, text) == (None, None, None, None)


# HIR-771: a model salary labelled "total cash compensation" is not base pay (job 3842); a
# base figure the next sentence calls part of total compensation is kept.
def test_a_model_salary_labelled_total_cash_compensation_is_dropped_3842():
    from tests.test_pay_text import RED_VENTURES, RED_VENTURES_QUOTE

    answer = {"salary_min": 185000, "salary_max": 235000, "salary_currency": "USD",
              "salary_period": "year", "salary_signal": RED_VENTURES_QUOTE}  # fmt: skip
    assert _salary(answer, RED_VENTURES) == (None, None, None, None)


def test_a_model_base_salary_that_is_part_of_total_compensation_is_kept():
    from tests.test_pay_text import BASE_IN_TOTAL, BASE_IN_TOTAL_QUOTE

    answer = {"salary_min": 150000, "salary_max": 200000, "salary_currency": "USD",
              "salary_period": "year", "salary_signal": BASE_IN_TOTAL_QUOTE}  # fmt: skip
    assert _salary(answer, BASE_IN_TOTAL) == (150000, 200000, "USD", "year")


# HIR-689 (2026-12-10 audit, job 3735): "$110,000 + depending on qualifications" is where
# pay starts, not a fixed salary. Stored as 110,000-110,000 it showed a pay the posting
# never states; a model reading of a floor is dropped, and a real range is kept.
UT_FLOOR = "Salary: $110,000 + depending on qualifications. Benefits include health insurance."


@pytest.mark.parametrize("lo, hi", [(110000, 110000), (110000, None)])
def test_a_floor_the_model_read_as_one_figure_is_dropped_3735(lo, hi):
    answer = dict(
        salary_min=lo,
        salary_max=hi,
        salary_currency="USD",
        salary_period="year",
        salary_signal="$110,000 + depending on qualifications",
    )
    assert _salary(answer, UT_FLOOR) == (None, None, None, None)


# HIR-923: a model reading of a minimum written another way ("€60,000 or more", "over
# €60,000", "Minimum salary: $120,000") is dropped too.
@pytest.mark.parametrize(
    "text, quote, value, cur",
    [
        ("Salary: €60,000 or more a year.", "€60,000 or more", 60000, "EUR"),
        ("Salary: over €60,000 a year.", "over €60,000", 60000, "EUR"),
        ("Minimum salary: $120,000 per year.", "Minimum salary: $120,000", 120000, "USD"),
    ],
)
def test_a_minimum_the_model_read_as_one_figure_is_dropped(text, quote, value, cur):
    answer = dict(salary_min=value, salary_max=value, salary_currency=cur,
                  salary_period="year", salary_signal=quote)  # fmt: skip
    assert _salary(answer, text) == (None, None, None, None)


def test_a_range_whose_quote_holds_a_floor_word_is_kept():
    text = "Salary: from $90,000 to $110,000 per year, depending on experience."
    answer = dict(
        salary_min=90000,
        salary_max=110000,
        salary_currency="USD",
        salary_period="year",
        salary_signal="from $90,000 to $110,000 per year",
    )
    assert _salary(answer, text) == (90000, 110000, "USD", "year")


# HIR-822 (job 4209): a figure the job board cut off is not a year's pay, so it is not stored
# again; a small monthly figure (an internship, job 2206) is.
def test_a_yearly_salary_too_small_to_be_one_is_dropped_4209():
    text = "Base salary range: USD 121, per year (Seattle, WA onsite)."
    answer = dict(
        salary_min=121,
        salary_max=121,
        salary_currency="USD",
        salary_period="year",
        salary_signal="USD 121, per year",
    )
    assert _salary(answer, text) == (None, None, None, None)


def test_an_internship_paid_by_the_month_is_kept_2206():
    text = "Een stagevergoeding van € 350 per maand"
    answer = dict(
        salary_min=350,
        salary_max=350,
        salary_currency="EUR",
        salary_period="month",
        salary_signal="€ 350 per maand",
    )
    assert _salary(answer, text) == (350, 350, "EUR", "month")


# HIR-822 follow-up: when the model gives no pay for a posting stored as markup, the fallback
# reads it as the site shows it, so a later full reading keeps the filled salary (job 1587).
def test_the_fallback_reads_a_posting_stored_as_markup_as_shown_1587():
    text = (
        "<div>The annual gross salary range for this position is:</div><div><span>€74.000</span>"
        "<span>&mdash;</span><span>€100.100 EUR</span></div>"
    )
    answer = dict(
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        salary_period=None,
        salary_signal=None,
    )
    assert _salary(answer, text) == (74000, 100100, "EUR", "year")


# HIR-922: a year's salary the model gives per month is not stored as monthly pay; the
# rule-based reader then reads it as yearly from the words next to the figures.
def test_a_year_sized_salary_given_per_month_is_read_as_yearly():
    text = "Salary: €70,000 – €90,000, plus a monthly team event."
    answer = dict(
        salary_min=70000,
        salary_max=90000,
        salary_currency="EUR",
        salary_period="month",
        salary_signal="€70,000 – €90,000, plus a monthly team event",
    )
    assert _salary(answer, text) == (70000, 90000, "EUR", "year")


# HIR-1176 (810-2, 810-3, 855-4): an over-short quote from a floor posting ("€60,000" from
# "from €60,000 a year", "Minimum Pay Range\n€60,000", "Salary: €60,000 or more"), common
# minimum wordings, and trailing "+" after currency ("90.000€+ Bonus") are all dropped.
@pytest.mark.parametrize(
    "text, quote, value, cur",
    [
        ("Salary: from €60,000 a year.", "€60,000", 60000, "EUR"),
        ("Minimum Pay Range\n€60,000", "€60,000", 60000, "EUR"),
        ("Salary: €60,000 or more", "€60,000", 60000, "EUR"),
        ("Minimum salary of €60,000 per year", "Minimum salary of €60,000 per year", 60000, "EUR"),
        (
            "The minimum salary for this role is €60,000",
            "The minimum salary for this role is €60,000",
            60000,
            "EUR",
        ),
        ("Das Mindestgehalt beträgt 60.000 €", "Das Mindestgehalt beträgt 60.000 €", 60000, "EUR"),
        ("Salary: 90.000€+ Bonus", "90.000€+ Bonus", 90000, "EUR"),
        ("Salary: 150,000 USD+", "150,000 USD+", 150000, "USD"),
    ],
)
def test_over_short_quote_and_hir_1176_floors_are_dropped(text, quote, value, cur):
    answer = dict(
        salary_min=value,
        salary_max=value,
        salary_currency=cur,
        salary_period="year",
        salary_signal=quote,
    )
    assert _salary(answer, text) == (None, None, None, None)


def test_over_short_quote_from_fixed_salary_is_kept():
    text = "Salary: €60,000 a year."
    answer = dict(
        salary_min=60000,
        salary_max=60000,
        salary_currency="EUR",
        salary_period="year",
        salary_signal="€60,000",
    )
    assert _salary(answer, text) == (60000, 60000, "EUR", "year")


# HIR-1080: model-returned TC figures and untracked foreign cities in location_raw are dropped.
@pytest.mark.parametrize(
    "text",
    [
        "TC: £300k",
        "TC up to £300k",
        "£300k (TC)",
        "Up to £300k in TC",
        "£300k/year TC",
        "£300,000 per year TC",
        "Up to £300k total comp",
    ],
)
def test_hir_1080_tc_wordings_are_dropped_by_parse_facts(text):
    answer = dict(
        salary_min=None,
        salary_max=300000,
        salary_currency="GBP",
        salary_period="year",
        salary_signal=text,
    )
    assert _salary(answer, text) == (None, None, None, None)


def test_hir_1080_location_raw_blocks_unsigned_usd_for_non_us_city():
    text = "200K–300K base at Senior level."
    empty = dict(
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        salary_period=None,
        salary_signal=None,
    )
    dropped = job_facts.parse_facts(
        {**ANSWER, **empty},
        text,
        places=["San Francisco"],
        location_raw="San Francisco, CA; Toronto, Canada",
    )
    assert dropped.salary_max is None
    kept = job_facts.parse_facts(
        {**ANSWER, **empty},
        text,
        places=["San Francisco"],
        location_raw="San Francisco, CA",
    )
    assert (kept.salary_min, kept.salary_max, kept.salary_currency, kept.salary_period) == (
        200000,
        300000,
        "USD",
        "year",
    )


def test_hir_827_unnamed_zone_is_dropped_by_parse_facts():
    text = "Zone 1 Pay Range\n$219,765—$302,220 USD"
    for quote in (text, "$219,765—$302,220 USD"):
        answer = dict(
            salary_min=219765,
            salary_max=302220,
            salary_currency="USD",
            salary_period="year",
            salary_signal=quote,
        )
        facts = job_facts.parse_facts(
            {**ANSWER, **answer},
            text,
            places=["San Francisco", "New York", "Boston", "Chicago"],
        )
        assert facts.salary_max is None, quote
    named = "Zone 1 (San Francisco) Pay Range: $219,765 - $302,220 USD"
    kept = job_facts.parse_facts(
        {
            **ANSWER,
            "salary_min": 219765,
            "salary_max": 302220,
            "salary_currency": "USD",
            "salary_period": "year",
            "salary_signal": named,
        },
        named,
        places=["San Francisco"],
    )
    assert (kept.salary_min, kept.salary_max, kept.salary_currency, kept.salary_period) == (
        219765,
        302220,
        "USD",
        "year",
    )


def test_hir_827_html_dash_normalized_quote_is_dropped_by_parse_facts():
    html = "<h3>Zone 1 Pay Range</h3>\n<p>$219,765—$302,220 USD</p>"
    answer = dict(
        salary_min=219765,
        salary_max=302220,
        salary_currency="USD",
        salary_period="year",
        salary_signal="$219,765-$302,220 USD",
    )
    facts = job_facts.parse_facts(
        {**ANSWER, **answer},
        html,
        places=["San Francisco", "New York", "Boston", "Chicago"],
    )
    assert facts.salary_max is None


@pytest.mark.parametrize(
    "text, quote, lo, hi",
    [
        (
            "Zone 1\nBase salary range: 200,000 - 300,000",
            "Base salary range: 200,000 - 300,000",
            200000,
            300000,
        ),
        (
            "Zone 1\nBase salary range:\n200,000 - 300,000",
            "200,000 - 300,000",
            200000,
            300000,
        ),
        (
            "Zone 1\n• $200,000 - $250,000",
            "$200,000 - $250,000",
            200000,
            250000,
        ),
        (
            "Zone 1\n- $200,000 - $250,000",
            "$200,000 - $250,000",
            200000,
            250000,
        ),
    ],
)
def test_hir_827_r3_unsigned_and_bulleted_zone_dropped_by_parse_facts(text, quote, lo, hi):
    answer = dict(
        salary_min=lo,
        salary_max=hi,
        salary_currency="USD",
        salary_period="year",
        salary_signal=quote,
    )
    facts = job_facts.parse_facts(
        {**ANSWER, **answer},
        text,
        places=["San Francisco", "Boston"],
    )
    assert facts.salary_max is None, (text, quote)


def test_hir_827_r3_named_bulleted_zone_kept_by_parse_facts():
    text = "Zone 1 (San Francisco)\n• $200,000 - $250,000"
    answer = dict(
        salary_min=200000,
        salary_max=250000,
        salary_currency="USD",
        salary_period="year",
        salary_signal="$200,000 - $250,000",
    )
    facts = job_facts.parse_facts(
        {**ANSWER, **answer},
        text,
        places=["San Francisco"],
    )
    assert (facts.salary_min, facts.salary_max, facts.salary_currency, facts.salary_period) == (
        200000,
        250000,
        "USD",
        "year",
    )


def test_hir_827_r4_zone_heading_above_bare_figures_parse_facts():
    places = ["San Francisco", "Boston"]
    for text in (
        "Zone 1 Base Salary Range:\n200,000 - 300,000",
        "Zone 1 Pay Range:\n200,000 - 300,000",
        "Zone 1\n200,000 - 300,000",
    ):
        answer = dict(
            salary_min=200000,
            salary_max=300000,
            salary_currency="USD",
            salary_period="year",
            salary_signal="200,000 - 300,000",
        )
        facts = job_facts.parse_facts({**ANSWER, **answer}, text, places=places)
        assert facts.salary_max is None, text

    named = "Zone 1 (San Francisco, Boston) Base Salary Range:\n200,000 - 300,000"
    kept = job_facts.parse_facts(
        {
            **ANSWER,
            "salary_min": 200000,
            "salary_max": 300000,
            "salary_currency": "USD",
            "salary_period": "year",
            "salary_signal": "200,000 - 300,000",
        },
        named,
        places=places,
    )
    assert (kept.salary_min, kept.salary_max, kept.salary_currency, kept.salary_period) == (
        200000,
        300000,
        "USD",
        "year",
    )


# HIR-912: the full facts reading must pass all job_place cities (not just job.city)
# to both the model prompt and the rule-based pay reader / zone check.
_EMPTY_SALARY = {
    "salary_min": None,
    "salary_max": None,
    "salary_currency": None,
    "salary_period": None,
    "salary_signal": None,
}


_HIR_912_BODY = (
    " You will collaborate with product engineers, researchers, and infrastructure teams "
    "to take ideas from prototype to reliable production service, review design documents, "
    "mentor teammates, and measure real-world model quality with careful offline and online "
    "evaluation. We value clear writing, pragmatic engineering trade-offs, and ownership."
)


def test_hir_912_multi_city_job_reads_pay_naming_second_city_and_tells_model_all_cities(conn):
    text = (
        "We build distributed search systems for enterprise teams across the US. "
        "The base salary range for this role in New York is $180,000 - $220,000 per year. "
        "You will design, build, and evaluate production ML pipelines." + _HIR_912_BODY
    )
    job = add(conn, "hir912_ny", text=text, city="San Francisco")
    conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job, "New York"))

    # Salary-only fill sees all job_place cities and stores the New York band.
    filled = job_facts.fill_stated_salaries(conn)
    assert len(filled) == 1 and filled[0].job_id == job
    fill_values = (
        filled[0].min,
        filled[0].max,
        filled[0].currency,
        filled[0].period,
        filled[0].quote,
    )
    assert fill_values[:4] == (180000, 220000, "USD", "year")

    # The full facts reading replaces the salary-only row and must keep the exact same pay.
    sent = []

    def call(request):
        sent.append(request)
        return message(
            {
                **ANSWER,
                **_EMPTY_SALARY,
                "work_mode_signal": None,
                "years_signal": None,
                "education_signal": None,
            }
        )

    report = job_facts.read_pending(conn, call_fn=call, log=lambda *_: None)
    assert (report.attempted, report.succeeded, report.failed) == (1, 1, [])
    assert "The job's location: San Francisco, New York." in sent[0]["messages"][0]["content"]

    facts = job_facts.facts_for(conn, job)
    assert (
        facts["salary_min"],
        facts["salary_max"],
        facts["salary_currency"],
        facts["salary_period"],
        facts["salary_signal"],
    ) == fill_values


def test_hir_912_multi_city_job_with_conflicting_city_bands_stores_no_salary(conn):
    text = (
        "We build collision-avoidance software for delivery drones and operate across Europe. "
        "You will train perception models on embedded hardware and run simulation tests. "
        "Base salary in Europe: €70,000 – €90,000. Base salary in Munich: €80,000 – €100,000."
        + _HIR_912_BODY
    )
    job = add(conn, "hir912_muc_ams", text=text, city="Munich")
    conn.execute(
        "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job, "Amsterdam")
    )

    # Neither salary-only fill nor full facts reading should show Munich's band for both cities.
    assert job_facts.fill_stated_salaries(conn) == []

    sent = []

    def call(request):
        sent.append(request)
        return message(
            {
                **ANSWER,
                **_EMPTY_SALARY,
                "work_mode_signal": None,
                "years_signal": None,
                "education_signal": None,
            }
        )

    report = job_facts.read_pending(conn, call_fn=call, log=lambda *_: None)
    assert (report.attempted, report.succeeded, report.failed) == (1, 1, [])
    assert "The job's location: Munich, Amsterdam." in sent[0]["messages"][0]["content"]

    facts = job_facts.facts_for(conn, job)
    assert facts["salary_min"] is None
    assert facts["salary_max"] is None
    assert facts["salary_currency"] is None
    assert facts["salary_period"] is None
    assert facts["salary_signal"] is None


def test_hir_912_single_city_job_passes_only_that_city(conn):
    text = (
        "We build search systems for European legal teams with modern language models. "
        "The base salary range for this role in Berlin is €80,000 - €95,000 per year. "
        "You will build retrieval pipelines and evaluate ranking quality." + _HIR_912_BODY
    )
    job = add(conn, "hir912_ber", text=text, city="Berlin")

    sent = []

    def call(request):
        sent.append(request)
        return message(
            {
                **ANSWER,
                **_EMPTY_SALARY,
                "work_mode_signal": None,
                "years_signal": None,
                "education_signal": None,
            }
        )

    report = job_facts.read_pending(conn, call_fn=call, log=lambda *_: None)
    assert (report.attempted, report.succeeded, report.failed) == (1, 1, [])
    assert "The job's location: Berlin." in sent[0]["messages"][0]["content"]

    facts = job_facts.facts_for(conn, job)
    assert (
        facts["salary_min"],
        facts["salary_max"],
        facts["salary_currency"],
        facts["salary_period"],
    ) == (80000, 95000, "EUR", "year")


def test_hir_912_removed_fallback_city_is_not_readded_from_job_city(conn):
    text = (
        "We build distributed search systems for enterprise teams across the US. "
        "The base salary range for this role in San Francisco is $190,000 - $230,000 per year. "
        "You will design, build, and evaluate production ML pipelines." + _HIR_912_BODY
    )
    job = add(conn, "hir912_removed", text=text, city="San Francisco")
    conn.execute("DELETE FROM job_place WHERE job_id = ? AND place = ?", (job, "San Francisco"))
    conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (job, "New York"))

    sent = []

    def call(request):
        sent.append(request)
        return message(
            {
                **ANSWER,
                **_EMPTY_SALARY,
                "work_mode_signal": None,
                "years_signal": None,
                "education_signal": None,
            }
        )

    report = job_facts.read_pending(conn, call_fn=call, log=lambda *_: None)
    assert (report.attempted, report.succeeded, report.failed) == (1, 1, [])
    assert "The job's location: New York." in sent[0]["messages"][0]["content"]
    assert job_facts.facts_for(conn, job)["salary_max"] is None
