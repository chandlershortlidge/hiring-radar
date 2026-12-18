"""HIR-718: jobs carrying another role's cities, an office list's cities, or a place their
posting rules out; and jobs missing a city their posting names. Found in the 9 Dec 2026
audit.

One test per job the ticket named, with each posting's own wording cut to the lines that
decide its place, and its location as stored on the live site (9 Dec 2026). The merged jobs
(Databricks 2040, Cohere 1145) go through `ingest`, which is where two of an employer's
roles were merged; OpenAI 444 through `jsearch.parse`, where a search's town is taken off;
the rest through `geo.places_of`. The repair tests run the stored-job fix on a scratch
database.
"""

import importlib.util

import pytest

from app import db, geo
from app.ingest import ingest
from app.sources import Posting, jsearch

R = geo.REMOTE_EU

# --- the place reader ---------------------------------------------------------------------

AIR_APPS = (
    "Born in Lisbon, Portugal in 2018—and now with offices in both Lisbon and San Francisco.\n"
    "• This is a fully onsite position, based at our office in Lisbon, where you will "
    "collaborate closely with cross-functional teams in person.\n"
    "• Ability to work collaboratively in a remote team environment."
)
AIR_APPS_LOC = "Beliebiger Ort   •  über BeBee; Remote (Germany)"
CONQUEST = (
    "Role: AI / ML Engineer\nAustin TX\n100% remote but must be in living in Austin TX\n"
    "Responsible for developing big data solutions using the Databricks platform."
)
CONQUEST_TITLE = "AI/ML Engineer-Only consultants local to Austin TX"
MICROSOFT = (
    "At Microsoft Research AI for Science we believe deep learning has the potential to "
    "transform scientific modelling.\n\nFor our labs in Amsterdam (NL), London (UK), "
    "Cambridge (UK), and Berlin (DE), we seek a highly motivated data and cloud engineer to "
    "join our density functional theory (DFT) team."
)
RED_COMMERCE = (
    "Stellenbezeichnung: AI Engineer/Agentic AI Entwickler-12+Monate-remote/Frankfurt Für "
    "unseren Kunden suchen wir derzeit einen AI Engineer.Projektdetails:Start: Mitte Januar "
    "2027Laufzeit: 12 Monate+Auslastung: 100 %Ort: Remote + FrankfurtSprache: Deutsch"
)
RED_TITLE = "AI Engineer/Agentic AI Entwickler--remote/Frankfurt"
RED_LOC = "Beliebiger Ort   •  über Learn4Good; Remote (Germany)"


def test_3071_a_fully_onsite_lisbon_job_is_not_remote_eu():
    assert geo.places_of(AIR_APPS_LOC, "AI/ML Engineer, Berlin", AIR_APPS) == []


@pytest.mark.parametrize(
    "text",
    [
        "This is not a fully on-site role: we work remote-first across Europe.",
        "Fully remote team, with an optional on-site week each quarter.",
    ],
)
def test_a_posting_that_only_mentions_on_site_work_stays_remote(text):
    assert geo.places_of("Remote (Germany)", "AI Engineer", text) == [R]


def test_3640_a_remote_job_for_people_living_in_austin_is_austin():
    assert geo.places_of(None, CONQUEST_TITLE, CONQUEST) == ["Austin"]


def test_812_the_labs_the_posting_hires_for_are_all_its_places():
    places = geo.places_of("Berlin     •  über Indeed", "Senior Data and Cloud Engineer", MICROSOFT)
    assert places == ["Berlin", "London", "Amsterdam"]


def test_1007_remote_slash_frankfurt_in_the_title_is_frankfurt():
    # A city wins over remote (HIR-289): a job never counts under both.
    assert geo.places_of(RED_LOC, RED_TITLE, RED_COMMERCE) == ["Frankfurt"]


def test_444_a_google_copy_of_a_us_role_is_not_filed_under_berlin():
    text = (
        "This role is based in our San Francisco or New York offices. We use a hybrid work "
        "model of 3 days in the office per week."
    )
    item = {
        "job_id": "x",
        "job_title": "Applied AI Engineer, Startups",
        "job_description": text,
        "employer_name": "OpenAI",
        "job_location": "Berlin     •  über LinkedIn",
        "job_apply_link": "https://de.linkedin.com/jobs/view/applied-ai-engineer-startups-at-openai-4490126203",
    }
    (p,) = jsearch.parse({"data": [item]})
    assert "Berlin" not in geo.places_of(p.location_raw, p.title, p.description_text, p.url)


# --- two roles an employer lists side by side ---------------------------------------------

# Databricks' FDE roles share almost all their text; only the first line and title differ.
FDE_BODY = (
    "you will work with customers to build and productionize solutions to their data & AI "
    "challenges using the Databricks platform. You will own the architecture, lead design "
    "decisions, and implement end-to-end systems spanning data engineering, AI, and "
    "application development. We work cross-functionally to shape long-term strategic "
    "priorities and initiatives alongside engineering, product, and developer relations. "
    "FDEs deliver with customer empathy, integrating with client systems, training, and other "
    "technical needs to help customers get most value out of their data. This is a hands-on, "
    "customer-facing role for builders who thrive at the intersection of technology and "
    "business impact. Comfortable writing code in either Python, Scala, JavaScript/TypeScript."
)


def _gh(sid, title, location, first):
    return Posting(
        "greenhouse",
        sid,
        f"https://databricks.com/company/careers/open-positions/job?gh_jid={sid}",
        "Databricks",
        title,
        location,
        f"{first} {FDE_BODY}",
    )


EMEA = _gh(
    "8439047002",
    "Forward Deployed Engineer - Emerging Enterprise & DNB",
    "London, United Kingdom",
    "As a Forward Deployed Engineer (FDE) for the Emerging Enterprise & Digital Natives "
    "business in EMEA.",
)
HEALTH_BOSTON = _gh(
    "8494142002",
    "Sr. Forward Deployed Engineer (FDE) - Healthcare & Life Sciences",
    "Boston, Massachusetts",
    "As a Forward Deployed Engineer (FDE)",
)
HEALTH_AUSTIN = _gh(
    "8494145002",
    "Sr. Forward Deployed Engineer (FDE) - Healthcare & Life Sciences",
    "Austin, Texas",
    "As a Forward Deployed Engineer (FDE)",
)


def _places_of_job(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


@pytest.mark.parametrize("order", ["emea_first", "us_first"])
def test_2040_two_databricks_roles_listed_together_are_two_jobs(conn, order):
    fetch = [EMEA, HEALTH_BOSTON, HEALTH_AUSTIN]
    if order == "us_first":
        fetch.reverse()
    ingest(conn, fetch, when="2026-11-26T06:01:52Z")
    jobs = {r["title"]: r["id"] for r in conn.execute("SELECT id, title FROM job")}
    assert len(jobs) == 2
    assert _places_of_job(conn, jobs[EMEA.title]) == {"London"}
    # One role posted once per city still counts under each city (HIR-289).
    assert _places_of_job(conn, jobs[HEALTH_BOSTON.title]) == {"Boston", "Austin"}
    # And the next day's fetch keeps them apart.
    ingest(conn, fetch, when="2026-11-27T06:01:52Z")
    assert _places_of_job(conn, jobs[EMEA.title]) == {"London"}


COHERE_BOILER = (
    "Cohere is the leading security-first enterprise AI company. We build cutting-edge "
    "foundation AI models and end-to-end products that are designed to solve real-world "
    "business problems. We are a global technology company headquartered in Toronto with key "
    "offices in London, New York City, San Francisco, Montreal, Paris, Berlin and Seoul. "
    "Internal Infrastructure builds the infrastructure and tools used to train, evaluate, and "
    "serve Cohere's foundation models. You will work with AI researchers and ML engineers on "
    "stability, scalability, and observability. Full health and dental benefits, including a "
    "separate budget for mental health. 6 weeks of paid vacation. Budget for traveling to "
    "other offices if you are remote, plus an annual company offsite."
)


def _ashby(sid, title, location):
    return Posting(
        "ashby",
        sid,
        f"https://jobs.ashbyhq.com/cohere/{sid}",
        "Cohere",
        title,
        location,
        COHERE_BOILER,
    )


def test_1145_cohere_ml_ops_does_not_take_the_gpu_roles_seattle(conn):
    ml_ops = _ashby(
        "2a9a9b65", "Software Engineer, ML Ops", "London; Europe; Berlin; United Kingdom"
    )
    gpu = _ashby("735f26a3", "Software Engineer, GPU Infrastructure", "Seattle; New York; Remote")
    ingest(conn, [ml_ops, gpu], when="2026-11-28T06:16:39Z")
    jobs = {r["title"]: r["id"] for r in conn.execute("SELECT id, title FROM job")}
    assert len(jobs) == 2
    assert _places_of_job(conn, jobs[ml_ops.title]) == {"Berlin", "London"}
    assert "Seattle" in _places_of_job(conn, jobs[gpu.title])


def test_a_renamed_listing_that_replaced_the_old_one_still_merges(conn):
    """The guard reads only listings up at the same time: a board that takes a role down and
    lists it again under a new title is the same job, a repost."""
    ingest(conn, [HEALTH_BOSTON], when="2026-11-01T06:00:00Z")
    renamed = _gh(
        "9999999999",
        "Senior Forward Deployed Engineer - Healthcare",
        "Boston, Massachusetts",
        "As a Forward Deployed Engineer (FDE)",
    )
    r = ingest(conn, [renamed], when="2026-11-20T06:00:00Z")
    assert (r.new, r.reposts) == (0, 1)


def test_two_alike_roles_listed_side_by_side_on_one_board_stay_two_jobs(conn):
    """HIR-951: the examples above are kept apart by other rules too, so they still pass
    with the side-by-side rule off. Here the two postings have the same text and titles
    alike enough to merge; only being listed together under different titles keeps them
    apart. Merged, one job would vanish and the other show both cities."""
    beside = _gh(
        "9999999999",
        "Senior Forward Deployed Engineer - Healthcare",
        "Austin, Texas",
        "As a Forward Deployed Engineer (FDE)",
    )
    r = ingest(conn, [HEALTH_BOSTON, beside], when="2026-11-20T06:00:00Z")
    jobs = {row["title"]: row["id"] for row in conn.execute("SELECT id, title FROM job")}
    assert (r.new, len(jobs)) == (2, 2)
    assert _places_of_job(conn, jobs[HEALTH_BOSTON.title]) == {"Boston"}
    assert _places_of_job(conn, jobs[beside.title]) == {"Austin"}


def test_2020_clera_per_city_copies_of_one_role_still_merge(conn):
    """Clera's board lists "Forward Deployed Engineer" once per city; under HIR-289 the job
    counts under each. Left as it is (2020 keeps Berlin and Munich)."""
    body = "Join a forward deployed engineering team integrating AI software. " + FDE_BODY

    def clera(sid, city):
        return Posting(
            "ashby", sid, f"https://jobs.ashbyhq.com/Clera/{sid}", "Clera",
            "Forward Deployed Engineer", city, f"{body} On-site in {city}.",
        )  # fmt: skip

    ingest(conn, [clera("ny", "New York"), clera("be", "Berlin")], when="2026-12-09T06:00:00Z")
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 1
    assert _places_of_job(conn, 1) == {"New York", "Berlin"}


# --- the stored-job repair ----------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix718", "scripts/fix_places_hir718.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


US8 = [
    "San Francisco",
    "New York",
    "Austin",
    "Boston",
    "Seattle",
    "Los Angeles",
    "Chicago",
    "San Jose",
]
# (id, location, title, text, url, places today)
JOBS = [
    (
        444,
        "San Francisco",
        "Applied AI Engineer, Startups",
        "This role is based in our San Francisco or New York offices.",
        "https://jobs.ashbyhq.com/openai/71e7252f",
        ["Berlin", "San Francisco", "New York", "Munich", "London"],
    ),
    (
        1145,
        "London; Europe; Berlin; United Kingdom",
        "Software Engineer, ML Ops",
        COHERE_BOILER,
        "https://jobs.ashbyhq.com/cohere/2a9a9b65",
        ["Berlin", "San Francisco", "New York", "London", "Seattle"],
    ),
    (
        2040,
        "London, United Kingdom",
        EMEA.title,
        EMEA.description_text,
        EMEA.url,
        ["Berlin", "Munich", "London", "Amsterdam", *US8],
    ),
    (3071, AIR_APPS_LOC, "AI/ML Engineer, Berlin", AIR_APPS, "https://bebee.com/de/jobs/x", [R]),
    (3640, None, CONQUEST_TITLE, CONQUEST, "https://www.adzuna.com/details/5993506931", [R]),
    (
        812,
        "Berlin     •  über Indeed",
        "Senior Data and Cloud Engineer",
        MICROSOFT,
        "https://de.indeed.com/viewjob?jk=7f",
        ["Berlin"],
    ),  # fmt: skip
    (1007, RED_LOC, RED_TITLE, RED_COMMERCE, "https://www.learn4good.com/jobs/online/x/g/", [R]),
    (
        2020,
        "New York",
        "Forward Deployed Engineer",
        "On-site in New York, New York, five days per week.",
        "https://jobs.ashbyhq.com/Clera/3712024f",
        ["Berlin", "San Francisco", "New York", "Munich"],
    ),
    (
        1151,
        "Munich",
        "Senior Manager, AI Forward Deployed Engineering",
        "Location: Munich or Berlin - Germany",
        "https://www.arbeitnow.com/jobs/companies/databricks/x",
        ["Berlin", "Munich", "London", "Amsterdam"],
    ),
]
AFTER = {
    444: {"San Francisco", "New York"},
    1145: {"Berlin", "London"},
    2040: {"Berlin", "Munich", "London", "Amsterdam"},
    3071: set(),
    3640: {"Austin"},
    812: {"Berlin", "Amsterdam", "London"},
    1007: {"Frankfurt"},
    2020: {"Berlin", "San Francisco", "New York", "Munich"},  # HIR-289: left alone
    1151: {"Berlin", "Munich", "London", "Amsterdam"},  # HIR-289: left alone
}


def _add_job(conn, job_id, loc, title, text, url, places):
    row = {
        "id": job_id,
        "company": "C",
        "title": title,
        "location_raw": loc,
        "description_text": text,
        "city": places[0] if places else None,
    }
    notnull = [
        r[1] for r in conn.execute("PRAGMA table_info(job)") if r[3] and r[4] is None and not r[5]
    ]
    row.update({c: f"{c}{job_id}" for c in notnull if c not in row})
    conn.execute(
        f"INSERT INTO job ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
        list(row.values()),
    )
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'jsearch', ?, ?, '2026-12-08', '2026-12-08')",
        (job_id, str(job_id), url),
    )
    for p in places:
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))


@pytest.fixture
def repaired(tmp_path):
    fix = _load_script()
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    for job in JOBS:
        _add_job(c, *job)
    c.commit()
    return fix, c


def test_repair_dry_run_writes_nothing(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)
    assert lines[-1] == "4 places added, 17 places taken off"
    assert all(_places_of_job(conn, j[0]) == set(j[5]) for j in JOBS)
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 0


@pytest.mark.parametrize("job", JOBS, ids=[str(j[0]) for j in JOBS])
def test_repair_leaves_each_job_with_its_own_places(repaired, job):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    job_id = job[0]
    after = AFTER[job_id]
    assert _places_of_job(conn, job_id) == after
    city = conn.execute("SELECT city FROM job WHERE id = ?", (job_id,)).fetchone()[0]
    assert (city in after) if after else city is None
    removed = {
        r[0]
        for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job_id,))
    }
    assert removed == set(job[5]) - after


def test_repair_gives_the_evidence_on_every_line(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)[:-1]
    assert len(lines) == 21
    assert all(" — " in line and ("text:" in line or "board" in line or "listing" in line or "title:" in line) for line in lines)  # fmt: skip


def test_repair_skips_a_job_today_s_reader_does_not_agree_with(repaired):
    fix, conn = repaired
    conn.execute("UPDATE job SET description_text = 'Remote across Europe.' WHERE id = 3071")
    conn.commit()
    lines = fix.fix(conn, commit=True)
    assert any(line.startswith("job 3071: skipped") for line in lines)
    assert _places_of_job(conn, 3071) == {R}


def test_repair_never_removes_a_job(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == len(JOBS)


def test_repair_twice_changes_nothing_more(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert fix.fix(conn, commit=True) == ["0 places added, 0 places taken off"]


def test_a_later_sighting_does_not_add_a_removed_place_back(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    from app.ingest import _add_places

    _add_places(conn, 444, Posting("jsearch", "z", "u", "OpenAI", "t", "Berlin", "Berlin"))
    assert "Berlin" not in _places_of_job(conn, 444)


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir718.py") is None
