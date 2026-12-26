"""Full posting texts for jobs stored with only a board's summary (HIR-667). Every search is
mocked. The summaries, postings and word counts in full_text_cases.json are real: ten thin
jobs of 2026-12-15, nine full postings, and how many of that day's 2,466 stored full texts
use each word of the summaries."""

import base64
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import db, full_text as ft, geo, poll
from app.ingest import ingest_one
from app.sources import Posting, jsearch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fill_full_texts  # noqa: E402
import repair_guard  # noqa: E402

CASES = json.loads((ROOT / "tests" / "fixtures" / "full_text_cases.json").read_text())
NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
STAMP = "2026-12-15T12:00:00Z"


def case_rarity() -> ft.Rarity:
    r = ft.Rarity([])
    r.n = CASES["postings"]
    r.df.update(CASES["df"])
    return r


RARITY = case_rarity()


def thin(job_id: int, **changes) -> ft.Thin:
    c = CASES["thin"][str(job_id)]
    job = ft.Thin(
        job_id,
        c["company"],
        c["title"],
        c["text"],
        tuple(c["places"]),
        c["url"],
        "us",
        c["first_seen"],
    )
    return replace(job, **changes)


def posting(key: str, **changes) -> Posting:
    c = CASES["posting"][key]
    p = Posting("jsearch", key, c["url"], c["company"], c["title"], c["location"], c["text"])
    return replace(p, **changes)


def judge(job_id: int, p: Posting, **changes) -> ft.Verdict:
    return ft.judge(thin(job_id, **changes), p, RARITY)


# --- the matcher on real jobs ----------------------------------------------------------


@pytest.mark.parametrize(
    ("job_id", "key"),
    [(4064, "safeguards"), (4197, "self"), (2672, "everlaw"), (2578, "samba_ml")],
)
def test_the_employers_own_posting_matches_the_rewritten_summary(job_id, key):
    v = judge(job_id, posting(key))
    assert v.ok, v.reason
    assert v.coverage >= ft.COVERAGE and len(v.details) >= ft.MIN_DETAILS


def test_the_employer_comes_from_the_summary_when_the_stored_company_is_wrong():
    assert ft.employers(thin(4064)) == ["Anthropic", "URise"]
    assert ft.employers(thin(1786))[0] == "Kanu AI"  # stored as a16z
    assert ft.employers(thin(3399))[0] == "Interfaze"  # stored as Adam AI Labs, Inc
    assert ft.opening_employer("Citibank, N.A. is seeking an AI Engineer to build.") == "Citibank"


def test_another_employers_posting_never_matches():
    v = judge(4064, posting("safeguards", company="OpenAI"))
    assert v.reason == "another employer"


def test_a_level_the_summary_does_not_state_is_refused():
    """Snap posts this role as Level 4 and Level 5 with almost the same text."""
    v = judge(1656, posting("snap4"))
    assert v.coverage > 0.85 and "level 4" in v.reason


def test_the_level_the_summary_states_is_accepted():
    title = "Senior Generative ML Engineer, Level 4"
    assert judge(1656, posting("snap4"), title=title).ok
    assert not judge(1656, posting("snap4", title=f"{title[:-1]}5"), title=title).ok


@pytest.mark.parametrize("key", ["samba_compiler", "samba_perf"])
def test_a_sibling_internship_with_the_same_boilerplate_is_refused(key):
    assert judge(2578, posting(key)).reason == "another role"


def test_the_same_title_with_other_pay_is_refused():
    """Sidley's older ad: same title and office, another salary range."""
    text = "The role builds machine learning solutions for the firm. " * 40
    ad = posting(
        "self",
        company="Sidley Austin LLP",
        title="Senior Data Scientist",
        location_raw="Chicago, IL",
        description_text=text + "The salary range is $140,000 - $175,000.",
    )
    assert judge(3973, ad).reason == "other pay"


def test_the_same_pay_for_another_job_is_refused():
    """Upstart pays several principal roles $238,400 to $330,200."""
    text = posting("self").description_text + "\nBase salary: $238,400 - $330,200 USD"
    other = posting(
        "self",
        company="Upstart",
        title="Principal Machine Learning Scientist",
        description_text=text,
    )
    assert not judge(2086, other).ok


def test_an_older_ad_with_the_same_title_is_refused():
    assert "older ad" in judge(4197, posting("self", posted_at="2026-05-02T00:00:00.000Z")).reason
    assert judge(4197, posting("self", posted_at="2026-11-20T00:00:00.000Z")).ok


def test_another_rank_place_or_team_is_refused():
    title = posting("safeguards").title
    assert judge(4064, posting("safeguards", title=title.replace("Staff+", "Senior"))).reason == (
        "another rank"
    )
    assert judge(4064, posting("safeguards", location_raw="Chicago, IL")).reason == "another place"
    team = posting("safeguards", title="Staff+ Software Engineer, Billing Ledger")
    assert "its title names" in judge(4064, team).reason


def _remote_job(job_id: int, place: str, country: str) -> ft.Thin:
    """A job of ours whose summary says remote, in `place`."""
    job = thin(job_id)
    return replace(job, text=job.text + " Remote.", places=(place,), country=country)


def _abroad(key: str, location: str, sentence: str = "") -> Posting:
    """The same employer's near-identical ad, filed under a city in another country: its
    text names that city where ours names Austin."""
    p = posting(key)
    text = p.description_text.replace("Austin", "Pune") + sentence
    return replace(p, location_raw=location, description_text=text)


@pytest.mark.parametrize(
    ("job_id", "key", "place", "country", "location"),
    [
        (4197, "self", "Austin", "us", "Bangalore, Karnataka, India"),
        (4197, "self", "Berlin", "de", "Toronto, ON, Canada"),
        (2672, "everlaw", "Austin", "us", "Toronto, ON, Canada"),
        (2672, "everlaw", "Berlin", "de", "Bangalore, Karnataka, India"),
    ],
)
def test_an_ad_in_another_country_saying_not_remote_is_refused(
    job_id, key, place, country, location
):
    """HIR-898: "remote" anywhere in the ad's text was enough, even "not remote"."""
    job = _remote_job(job_id, place, country)
    ad = _abroad(key, location, "\nThis role is not remote.")
    assert ft.judge(job, ad, RARITY).reason == "another place"
    assert ft.judge(job, _abroad(key, location), RARITY).reason == "another place"


@pytest.mark.parametrize(
    ("place", "country", "location", "fits"),
    [
        ("Austin", "us", "Remote (US)", True),
        ("Austin", "us", "Remote (IN)", False),
        ("Berlin", "de", "Remote (Germany)", True),
        ("Berlin", "de", "Remote (EMEA)", True),
        ("Berlin", "de", "Remote (IN)", False),
        ("Berlin", "de", "Remote (CA)", False),
        ("Berlin", "de", "Remote", False),
        ("Berlin", "de", "Remote, India", False),
        ("London", "gb", "Remote (GB)", True),
        ("London", "gb", "Remote (US)", False),
    ],
)
def test_a_remote_ad_fits_only_when_its_location_names_our_jobs_region(
    place, country, location, fits
):
    job = _remote_job(4197, place, country)
    assert ft._place_fits(job, _abroad("self", location)) is fits


def _remote_ad(key: str, **fields) -> dict:
    """`key`'s ad as JSearch answers it, flagged remote, with `fields` on top."""
    p = _abroad(key, "")
    item = {
        "job_id": base64.b64encode(f"{key}:token".encode()).decode(),
        "job_title": p.title,
        "employer_name": p.company,
        "job_description": p.description_text,
        "job_apply_link": p.url,
        "job_is_remote": True,
        "job_country": None,
    }
    return {"data": [{**item, **fields}]}


@pytest.mark.parametrize(
    ("fields", "fits"),
    [
        ({"job_location": "Bengaluru, Karnataka, India"}, False),
        ({"job_city": "Bengaluru", "job_location": "Bengaluru, Karnataka, India"}, False),
        ({"job_location": "Anywhere"}, False),
        ({"job_location": "Anywhere", "job_country": "US"}, True),
        ({"job_location": "Bengaluru, Karnataka, India", "job_country": "IN"}, False),
    ],
)
def test_a_remote_ad_with_no_country_is_not_taken_as_the_searched_one(fields, fits):
    """HIR-1087: JSearch's remote ad with no `job_country` read "Remote (US)" on a US search,
    so a Bengaluru ad fitted an Austin job."""
    job = _remote_job(4197, "Austin", "us")
    (v,) = ft.verdicts_on(job, [_remote_ad("self", **fields)], RARITY)
    assert (v.reason != "another place") is fits


@pytest.mark.parametrize(("country", "fits"), [(None, False), ("US", True)])
def test_anywhere_in_the_summary_is_no_place_the_ad_can_match(country, fits):
    """HIR-1087 review: a summary saying "Work from Anywhere in the US" let a remote ad with
    no country and location "Anywhere" pass as a place the summary names."""
    job = _remote_job(4197, "Austin", "us")
    job = replace(job, text=job.text + " Work from Anywhere in the US.")
    ad = _remote_ad("self", job_location="Anywhere", job_country=country)
    (v,) = ft.verdicts_on(job, [ad], RARITY)
    assert (v.reason != "another place") is fits


@pytest.mark.parametrize("country", ["us", "de", "gb"])
def test_a_remote_eu_job_never_takes_a_remote_us_ad(country):
    """HIR-1087: a Remote (EU) job whose text names the US is searched as "us"; its own
    country is then no European one, and "Remote (US)" must still be refused."""
    job = _remote_job(4197, geo.REMOTE_EU, country)
    assert ft._place_fits(job, _abroad("self", "Remote (US)")) is False


@pytest.mark.parametrize(
    ("fields", "fits"),
    [
        ({"job_city": "Bengaluru"}, False),
        ({"job_location": "Dallas, TX"}, False),
        ({"job_location": "Dallas, TX", "job_country": "US"}, False),
        ({}, True),
        ({"job_location": "Anywhere"}, True),
        ({"job_location": "Beliebiger Ort   •  über XING"}, True),
        ({"job_location": "Remote, Europe"}, True),
        ({"job_location": "Europa"}, True),
        ({"job_location": "Remote, Europa"}, True),
        ({"job_location": "Europaweit"}, True),
        ({"job_location": "Europäische Union"}, True),
        ({"job_location": "Weltweit"}, True),
    ],
)
def test_a_remote_eu_job_refuses_a_remote_ad_from_a_town_abroad(fields, fits):
    """HIR-1183: a remote ad naming a town but no country read as Remote (EU), so
    "Bengaluru; Remote" or "Dallas, TX; Remote" fitted a Remote (EU) job. One naming no
    town and no country still fits, as HIR-1087 left it."""
    job = _remote_job(4197, geo.REMOTE_EU, "us")
    (v,) = ft.verdicts_on(job, [_remote_ad("self", **fields)], RARITY)
    assert (v.reason != "another place") is fits


def test_a_town_abroad_still_fits_when_the_summary_names_it():
    """HIR-1183: the town check only drops the Remote (EU) shortcut; a summary that names
    the ad's town ("based in Bengaluru") still lets it fit."""
    job = _remote_job(4197, geo.REMOTE_EU, "us")
    job = replace(job, text=job.text + " The team is based in Bengaluru.")
    (v,) = ft.verdicts_on(job, [_remote_ad("self", job_city="Bengaluru")], RARITY)
    assert v.reason != "another place"


def test_a_us_city_ad_open_to_europe_still_fits_a_remote_eu_job():
    """HIR-1183 review: an ad filed under a US city whose own text says it is fully remote
    and open to Europe gets Remote (EU) from its text, not the no-country fallback, so a
    Remote (EU) job still accepts it."""
    job = _remote_job(4197, geo.REMOTE_EU, "de")
    text = posting("self").description_text + (
        "\nThis role is fully remote. We hire candidates based in the UK or Europe."
    )
    ad = _remote_ad("self", job_location="New York, NY", job_is_remote=False, job_description=text)
    (v,) = ft.verdicts_on(job, [ad], RARITY)
    assert v.reason != "another place"


def test_another_summary_or_a_cut_off_text_is_no_full_text():
    full = posting("self")
    short = replace(full, description_text=thin(4197).text)
    cut = replace(full, description_text=full.description_text + " Apply on the site ...")
    assert judge(4197, short).reason == judge(4197, cut).reason == "only a summary too"


def test_two_different_jobs_that_both_fit_are_both_refused():
    a = judge(1656, posting("snap4", title="Senior ML Engineer, Generative ML"))
    other_text = "\n".join(reversed(a.posting.description_text.split("\n")))
    b = judge(
        1656, posting("snap4", title="Senior ML Engineer, Video", description_text=other_text)
    )
    assert a.ok and b.ok
    best, why = ft.choose([a, b])
    assert best is None and "two different jobs fit" in why


def test_copies_of_one_posting_from_two_publishers_are_one_job():
    a, b = judge(4197, posting("self")), judge(4197, posting("self", source_job_id="other"))
    assert ft.choose([a, b])[0] is not None


def test_pay_figures_skip_company_money():
    assert ft.pay_figures("$98,300–$135,250, 80k, $2 billion raised, $88 per hour, £70k") == {
        98300,
        135250,
        88,
        70000,
    }


# --- the search ------------------------------------------------------------------------


def test_the_query_uses_the_role_and_employer_the_summary_names():
    assert ft.queries(thin(4197)) == (
        "Self Financial Principal Data Scientist, Machine Learning Austin",
        "Self Financial Principal Data Scientist, Machine Learning Analytics Austin",
    )
    # "a software engineer for its Safeguards Model Release team": the team says which one.
    assert ft.queries(thin(4064)) == (
        "Anthropic software engineer Safeguards Model Release Seattle",
        "Anthropic Staff+ Engineer, AI Safety Release Infrastructure Seattle",
    )
    assert ft.queries(thin(3635)) == (
        "NVIDIA software engineer Austin",
        "NVIDIA Senior AI Infrastructure Engineer, Agents & LLMs Austin",
    )
    assert ft.plain_title("Staff ML Engineer – Histopathology & AI") == "Staff ML Engineer"


def test_the_board_s_slogan_is_in_neither_search_and_the_two_differ():
    job = thin(2578, title="ML Engineer Intern: Power AI at Scale")
    first, second = ft.queries(job)
    assert first == "SambaNova Machine Learning Engineer Intern Austin"
    assert second == "SambaNova Machine Learning Engineer Intern"
    for i in CASES["thin"]:
        first, second = ft.queries(thin(int(i)))
        assert first != second


def test_the_country_is_the_jobs():
    assert ft.country_of(["Austin"], None, "") == "us"
    assert ft.country_of(["London"], None, "") == "gb"
    assert ft.country_of(["Berlin"], None, "") == "de"
    assert ft.country_of([], thin(4197).url, "") == "us"
    assert ft.country_of([geo.REMOTE_EU], "https://uk.jobrapido.com/x", "") == "gb"


# --- the database ----------------------------------------------------------------------


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def add(conn, job_id: int, **changes) -> int:
    job = thin(job_id, **changes)
    with conn:
        conn.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, first_seen,"
            " last_seen, extracted_version, read_version, blank_extractions)"
            " VALUES (?,?,?,?,?,?,?,?,'v1','v1',1)",
            (
                job.id,
                job.company,
                job.title,
                ft.dedup.title_key(job.title),
                job.places[0],
                job.text,
                f"{job.first_seen}T00:00:00Z",
                STAMP,
            ),
        )
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?,'jsearch',?,?,?,?)",
            (job.id, f"board-{job.id}", job.url, STAMP, STAMP),
        )
    return job.id


def payload(*keys: str, **changes) -> dict:
    """As RapidAPI answers: the list one level deeper."""
    jobs = []
    for key in keys:
        p = posting(key, **changes)
        jobs.append(
            {
                "job_id": base64.b64encode(f"{key}:token".encode()).decode(),
                "job_title": p.title,
                "employer_name": p.company,
                "job_description": p.description_text,
                "job_apply_link": p.url,
                "job_location": p.location_raw,
                "job_publisher": "LinkedIn",
                "job_highlights": {"unused": True},
            }
        )
    return {"data": {"jobs": jobs}}


class Searches:
    """Answers in turn. With no answers left: no results."""

    def __init__(self, *answers):
        self.answers, self.sent, self.excluded = list(answers), [], []

    def __call__(self, query, country, exclude=()):
        self.sent.append((query, country))
        self.excluded.append(exclude)
        answer = self.answers.pop(0) if self.answers else {"data": []}
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def rarity(monkeypatch):
    """The real word counts: a test database has too few postings to tell a rare word."""
    monkeypatch.setattr(ft, "Rarity", lambda texts: RARITY)


def go(conn, search, **options):
    options = {"max_requests": 10, "write": False, "log": lambda line: None, "now": NOW} | options
    options.setdefault("workers", 1)  # in order, so a list of answers fits
    return ft.run(conn, fetch=search, **options)


def job_row(conn, job_id):
    return conn.execute("SELECT * FROM job WHERE id=?", (job_id,)).fetchone()


def test_dry_run_then_apply_costs_one_request_and_can_be_undone(conn, rarity):
    add(conn, 4197)
    search, lines = Searches(payload("self")), []
    dry = go(conn, search, log=lines.append)
    assert (dry.count("match"), dry.requests, dry.stored) == (1, 1, 0)
    assert "from LinkedIn" in lines[0] and "acquisition" in lines[0]
    before = job_row(conn, 4197)
    assert before["description_text"] == thin(4197).text

    applied = go(conn, search, max_requests=0, write=True)
    assert (applied.requests, applied.stored, len(search.sent)) == (0, 1, 1)
    after = job_row(conn, 4197)
    assert after["description_text"] == posting("self").description_text
    assert (after["extracted_version"], after["blank_extractions"]) == (None, 0)
    for same in ("company", "title", "city", "first_seen", "last_seen"):
        assert after[same] == before[same]
    kept = conn.execute("SELECT * FROM full_text").fetchone()
    assert (kept["summary"], kept["publisher"]) == (thin(4197).text, "LinkedIn")
    assert go(conn, search, write=True).decisions == []

    assert ft.restore(conn, 4197, STAMP) and not ft.restore(conn, 4197, STAMP)
    assert job_row(conn, 4197)["description_text"] == thin(4197).text
    assert go(conn, search, write=True).decisions == []  # never looked up again
    assert len(search.sent) == 1


def test_the_plain_facts_are_read_again_too(conn, rarity):
    add(conn, 4197)
    with conn:
        conn.execute(
            "INSERT INTO job_facts (job_id, facts_version, model, read_at, duties, usage)"
            " VALUES (4197, 'current', 'm', ?, '[]', '{}')",
            (STAMP,),
        )
    go(conn, Searches(payload("self")), write=True)
    version = conn.execute("SELECT facts_version FROM job_facts").fetchone()[0]
    assert version == ft.STALE_FACTS


def test_a_result_already_stored_as_another_job_is_reported_not_copied(conn, rarity):
    add(conn, 4197)
    full = posting("self")
    add(
        conn,
        4064,
        company=full.company,
        title=full.title,
        text=full.description_text,
        places=("Austin",),
    )
    search = Searches(payload("self"))
    out = go(conn, search, write=True)
    assert [(d.kind, d.duplicate_of) for d in out.decisions] == [("duplicate", 4064)]
    assert search.sent == []  # seen from the stored jobs, no request spent
    assert job_row(conn, 4197)["description_text"] == thin(4197).text


def test_two_thin_copies_of_one_job_do_not_both_get_the_text(conn, rarity):
    add(conn, 4197)
    add(
        conn,
        4064,
        company="Self Financial",
        title=thin(4197).title,
        text=thin(4197).text,
        places=("Austin",),
    )
    out = go(conn, Searches(payload("self"), payload("self")), write=True)
    assert sorted(d.kind for d in out.decisions) == ["duplicate", "match"]
    assert out.stored == 1


def test_only_thin_open_jobs_are_looked_up(conn, rarity):
    add(conn, 4197)
    add(conn, 2672)
    add(conn, 1656)
    with conn:
        conn.executemany(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text, taxonomy_version,"
            " extractor_version) VALUES (2672, ?, 'required', 'x', 1, 'v1')",
            [("python",), ("rag",), ("sql",)],
        )
        conn.execute("UPDATE job_source SET last_seen='2026-06-01T00:00:00Z' WHERE job_id=1656")
        conn.execute("UPDATE job SET last_seen='2026-06-01T00:00:00Z' WHERE id=1656")
    assert [j.id for j in ft.thin_jobs(conn, STAMP)] == [4197]


def test_a_text_changed_since_the_lookup_is_left_alone(conn, rarity):
    add(conn, 4197)
    d = go(conn, Searches(payload("self"))).decisions[0]
    with conn:
        conn.execute("UPDATE job SET description_text='changed by hand' WHERE id=4197")
    assert ft.store(conn, d, STAMP) is False
    assert conn.execute("SELECT count(*) FROM full_text").fetchone()[0] == 0


def test_the_next_listing_neither_overwrites_the_text_nor_adds_a_job(conn, rarity):
    add(conn, 4197)
    go(conn, Searches(payload("self")), write=True)
    full = job_row(conn, 4197)["description_text"]
    j = thin(4197)
    # HIR-667: jobleads.com itself is now dropped at ingest.
    dropped = Posting("jsearch", "board-4197", j.url, j.company, j.title, "Austin, TX", j.text)
    assert ingest_one(conn, dropped).kind == "skipped_blocked"
    # Test the full-text preservation invariant using a still-collected summary board URL.
    board_url = "https://www.learn4good.com/jobs/4197"
    with conn:
        conn.execute("UPDATE job_source SET url = ? WHERE job_id = 4197", (board_url,))
    again = Posting("jsearch", "board-4197", board_url, j.company, j.title, "Austin, TX", j.text)
    assert ingest_one(conn, again).kind == "still_listed"
    # The board lists its summary again under a new id and a new headline. (The level stays:
    # a headline that drops or changes it names another role, HIR-776.)
    renamed = replace(
        again, source_job_id="new", title="Principal Machine Learning Scientist: Growth Models"
    )
    assert ingest_one(conn, renamed).kind == "merged"
    # Another publisher's full copy arrives.
    other = posting("self", source_job_id="full-copy")
    assert ingest_one(conn, other).kind == "merged"
    assert job_row(conn, 4197)["description_text"] == full
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 1


# --- requests --------------------------------------------------------------------------


def test_failed_requests_count_and_three_in_a_row_stop_the_asking(conn, rarity):
    for i in (4197, 4064, 2672, 1656, 2086):
        add(conn, i)
    search = Searches(*[OSError("429")] * 5)
    out = go(conn, search)
    assert len(search.sent) == ft.requests_made("2026-12-15") == ft.MAX_FAILURES
    assert (out.count("failed"), out.count("unasked")) == (3, 2)


def test_the_run_keeps_to_its_request_and_time_limits(conn, rarity):
    for i in (4197, 4064, 2672):
        add(conn, i)
    search = Searches()
    # One request: the first job still needs its second search, the others their first.
    assert go(conn, search, max_requests=1).count("unasked") == 3
    ticks = iter([0, 0, 600])
    out = go(conn, search, minutes=8, clock=lambda: next(ticks))
    assert out.requests == 1 and "stopped asking after 8 minutes" in out.stopped
    assert (out.count("none"), out.count("unasked")) == (1, 2)


def summary_copy(job_id: int, publisher: str = "JobLeads") -> dict:
    """The board's own summary, reposted: what the first live dry run mostly got back."""
    answer = payload("self", company=thin(job_id).company, description_text=thin(job_id).text)
    answer["data"]["jobs"][0]["job_publisher"] = publisher
    return answer


def test_only_summaries_in_the_first_search_bring_one_second_search(conn, rarity):
    add(conn, 4197)
    search = Searches(summary_copy(4197), payload("self"))
    out = go(conn, search)
    assert [d.kind for d in out.decisions] == ["match"]
    assert [q for q, _ in search.sent] == list(ft.queries(thin(4197)))
    assert out.summaries_from == {"JobLeads": 1}
    assert go(conn, search, max_requests=0, write=True).stored == 1


def test_never_a_third_search(conn, rarity):
    add(conn, 4197)
    search = Searches(summary_copy(4197), summary_copy(4197), payload("self"))
    for _ in range(3):
        out = go(conn, search)
    assert len(search.sent) == 2 and out.requests == 0
    assert out.reasons() == "only summaries found 1"


def test_a_full_text_of_this_employer_ends_the_asking(conn, rarity):
    add(conn, 2578)
    search = Searches(payload("samba_compiler"), payload("samba_ml"))
    out = go(conn, search)
    assert len(search.sent) == 1 and out.reasons() == "another role 1"


def test_answers_of_the_first_version_do_not_count_as_looked_up(conn, rarity):
    add(conn, 4197)
    old = {"asked_at": NOW.isoformat(), "query": "x", "country": "us", "payload": {"data": []}}
    (ft.cache_dir() / "4197.json").write_text(json.dumps(old))
    assert go(conn, Searches(), max_requests=0).count("unasked") == 1
    (ft.cache_dir() / "4197-1.json").write_text(json.dumps(old))  # another wording
    assert go(conn, Searches(), max_requests=0).count("unasked") == 1


def test_boards_that_only_send_summaries_are_left_out_of_the_searches(conn, rarity):
    def results(publisher, *lengths):
        return [
            {"job_publisher": publisher, "job_id": f"{publisher}-{k}", "job_description": "x" * n}
            for k, n in enumerate(lengths)
        ]

    data = (
        results("Talents By Vaia", *[480] * 6)
        + results("LinkedIn", *[5000] * 6, 400)
        + results("Two Seen", 400, 400)
        + results("Jobs, Inc", *[400] * 6)
    )
    (ft.cache_dir() / "4197.json").write_text(json.dumps({"payload": {"data": data}}))
    assert ft.summary_publishers() == (*ft.SUMMARY_PUBLISHERS, "Talents By Vaia")
    add(conn, 4197)
    search = Searches(payload("self"))
    assert go(conn, search).excluded == search.excluded[0] == ft.summary_publishers()


def test_one_short_ad_seen_for_many_searches_counts_once(conn, rarity):
    """HIR-898: one 1,400-character ad of an employer's own site, returned for five jobs,
    is one posting; it must not put that site on the list of summary boards. Its `job_id`
    differs on every answer, as JSearch's does (HIR-1087): base64 of "<docid>:<token>"."""

    def jid(docid: str, token: str) -> str:
        return base64.b64encode(f"{docid}:{token}".encode()).decode()

    ad = {"job_publisher": "Meta Careers", "job_description": "x" * 1400}
    for job_id in range(5):
        path = ft.cache_dir() / f"{job_id}-1.json"
        one = dict(ad, job_id=jid("meta-1", f"token{job_id}"))
        path.write_text(json.dumps({"payload": {"data": [one]}}))
    assert ft.summary_publishers() == ft.SUMMARY_PUBLISHERS
    others = [dict(ad, job_id=jid(f"meta-{k}", "token9")) for k in range(2, 6)]
    (ft.cache_dir() / "9-1.json").write_text(json.dumps({"payload": {"data": others}}))
    assert ft.summary_publishers() == (*ft.SUMMARY_PUBLISHERS, "Meta Careers")


def test_the_excluded_publishers_reach_the_request(monkeypatch):
    sent = []
    monkeypatch.setenv("JSEARCH_API_KEY", "k")
    monkeypatch.setattr(jsearch, "_pace", lambda: None)
    monkeypatch.setattr(jsearch, "fetch_json", lambda url, **kw: sent.append(url) or {})
    ft.search("Acme AI Engineer Boston", "us", ("JobLeads", "Trabajo.org"))
    assert "exclude_job_publishers=JobLeads%2CTrabajo.org" in sent[0]
    jsearch.fetch("AI engineer in Berlin")  # the daily polls are unchanged
    assert "exclude_job_publishers" not in sent[1]


def test_searches_sent_side_by_side_keep_the_limit_and_the_order(conn, rarity):
    ids = (4197, 4064, 2672, 1656, 2086, 3973)
    for i in ids:
        add(conn, i)
    out = go(conn, Searches(), max_requests=7, workers=4)
    assert out.requests == ft.requests_made("2026-12") == 7
    everything = go(conn, Searches(), max_requests=100, workers=4)
    assert everything.requests == 2 * len(ids) - 7
    assert [d.job.id for d in everything.decisions] == [j.id for j in ft.thin_jobs(conn, STAMP)]
    assert everything.reasons() == f"no results at all {len(ids)}"


def test_calls_from_several_threads_keep_their_distance(monkeypatch):
    now = [100.0]
    starts = []

    def sleep(seconds):
        now[0] += seconds

    def call(_):
        jsearch._pace(clock=lambda: now[0], sleep=sleep)
        starts.append(now[0])

    monkeypatch.setattr(jsearch, "_last_call", 0.0)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(call, range(8)))
    assert now[0] - 100.0 >= 7 * jsearch.MIN_INTERVAL_S


def test_the_reasons_are_counted_by_kind():
    job = thin(4197)
    reasons = (
        "none of 0 results is from this employer",
        "none of 7 results is from this employer",
        "neither the job nor its summary names an employer",
        "closest, 'Another role: shared': only a summary too (100%)",
        "closest, 'X': only a summary too (90%)",
        "closest, 'X': another rank (83%)",
        'closest, "Don\'t": only 2 telling details shared (70%)',
    )
    r = ft.Run([ft.Decision(job, "none", reason) for reason in reasons])
    assert r.reasons() == (
        "only summaries found 2, no results at all 1, nothing from this employer 1,"
        " no employer named 1, another rank 1, too few details shared 1"
    )


def test_a_kept_answer_expires(conn, rarity):
    add(conn, 4197)
    search = Searches(payload("self"), payload("self"))
    go(conn, search)
    go(conn, search, now=NOW + timedelta(days=ft.CACHE_DAYS - 1))
    assert len(search.sent) == 1
    job = thin(4197)
    assert ft.cached(job, 0, NOW + timedelta(days=ft.CACHE_DAYS + 1)) is None


def test_lookups_and_polls_share_one_monthly_cap(conn, rarity):
    month = "2026-12"
    feeds = sum(f["type"] == "jsearch" for f in poll.load_feeds())
    free = jsearch.MONTHLY_CAP - feeds * 31
    assert poll.full_text_allowance(conn, month) == free > 2000
    add(conn, 4197)
    go(conn, Searches())
    assert poll.jsearch_requests(conn, month) == 2  # no results: asked once more
    assert poll.full_text_allowance(conn, month) == free - 2
    assert ft.allowance(jsearch.MONTHLY_CAP, feeds, month) == 0


def test_the_daily_limit_fits_beside_the_polls():
    feeds = sum(f["type"] == "jsearch" for f in poll.load_feeds())
    daily = ft.config()["daily_requests"]
    assert (feeds + daily) * 31 <= jsearch.MONTHLY_CAP * 0.8


# --- the two ways to run ---------------------------------------------------------------


def test_the_daily_step_is_off_until_switched_on(conn, rarity):
    assert ft.config()["daily"] is False
    add(conn, 4197)
    search = Searches(payload("self"))
    assert ft.daily(conn, 100, fetch=search, now=NOW) is None and search.sent == []


def test_the_daily_step_stores_and_keeps_to_its_day(conn, rarity):
    add(conn, 4197)
    add(conn, 4064)
    on = {"daily": True, "daily_requests": 1}
    search, lines = Searches(payload("safeguards")), []
    first = ft.daily(conn, 100, log=lines.append, settings=on, fetch=search, now=NOW)
    assert first.requests == 1
    second = ft.daily(conn, 100, settings=on, fetch=search, now=NOW, log=lines.append)
    assert second.requests == 0 and len(search.sent) == 1
    third = ft.daily(
        conn, 0, settings=on, fetch=search, now=NOW + timedelta(days=1), log=lines.append
    )
    assert third.requests == 0  # the month's allowance is spent


def test_the_repair_script_asks_in_the_dry_run_and_stores_in_the_apply(
    tmp_path, monkeypatch, capsys, rarity
):
    path = tmp_path / "live.db"
    c = db.connect(path)
    db.migrate(c)
    add(c, 4197)
    fresh = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with c:
        c.execute("UPDATE job SET last_seen=?", (fresh,))
        c.execute("UPDATE job_source SET last_seen=?", (fresh,))
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    monkeypatch.delenv("JSEARCH_API_KEY", raising=False)
    assert repair_guard.check("fill_full_texts.py") is None
    assert fill_full_texts.main([]) == 1
    assert "JSEARCH_API_KEY is not set" in capsys.readouterr().out

    monkeypatch.setenv("JSEARCH_API_KEY", "k")
    sent = []
    monkeypatch.setattr(
        jsearch, "fetch_json", lambda url, **kw: sent.append(url) or payload("self")
    )
    monkeypatch.setattr(jsearch, "_pace", lambda: None)
    assert fill_full_texts.main([]) == 0
    assert "1 with a full text found (100%" in capsys.readouterr().out
    assert job_row(c, 4197)["description_text"] == thin(4197).text
    assert len(sent) == 1 and "date_posted=all" in sent[0]
    assert fill_full_texts.main(["--apply"]) == 0
    assert job_row(c, 4197)["description_text"] == posting("self").description_text
    assert fill_full_texts.main(["--undo", "4197"]) == 0
    assert job_row(c, 4197)["description_text"] != thin(4197).text
    assert fill_full_texts.main(["--undo", "4197", "--apply"]) == 0
    assert job_row(c, 4197)["description_text"] == thin(4197).text
    assert len(sent) == 1


def test_a_failure_in_the_daily_step_does_not_stop_the_poll(conn, monkeypatch, capsys):
    from app import __main__ as cli

    def broken(*a, **kw):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(ft, "daily", broken)
    cli.fill_full_texts(conn)
    assert "full texts: FAILED OperationalError" in capsys.readouterr().out


# HIR-1081: an opening that only describes the employer is not its name for the search.
@pytest.mark.parametrize(
    "text",
    [
        "A Stealth Startup is hiring a Data Scientist.",
        "A Stealth Start-up is hiring a Data Scientist.",
        "Our AI Team is seeking an ML Engineer.",
        "Our Growing Company is hiring an ML Engineer.",
    ],
)
def test_an_opening_that_describes_the_employer_names_none(text):
    assert ft.opening_employer(text) is None
