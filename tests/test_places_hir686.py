"""HIR-686: jobs filed under a city their posting never names, collected 6-7 Dec.

One test per job the ticket named. The geo tests use each posting's own wording, cut to the
lines that decide its place, with the stored location and link as they are on the live
site (7 Dec 2026). Jobs the posting does not support changing keep their places, and the
test says why. The repair tests run the stored-job fix on a scratch database.
"""

import importlib.util
import re

import pytest

from app import db, geo
from app.sources import jsearch

R = geo.REMOTE_EU

CAPGEMINI = (
    "Capgemini sucht einen Senior Machine Learning Operation Engineer (w/m/d) – Public Sector "
    "in Deutschland. Der Job bietet eine Vollzeit‑/Teilzeitposition im hybriden Arbeitsmodell."
)
CAPGEMINI_URL = (
    "https://www.jobleads.com/de/job/senior-mlops-engineer-public-sector-w-m-d"
    "--frankfurt--eaa0e6ca0baba14c7cedc2baab54b1347"
)
ZYPP = (
    "Bij Zypp werken we aan de toekomst door state-of-the-art AI-technologieën te ontwikkelen.\n"
    "• Een moderne werkplek in het hart van Rotterdam, te midden van een bruisende startup "
    "community\nWe zijn gevestigd in de CIC innovatie hub in Rotterdam."
)
ZYPP_URL = "https://nl.jooble.org/jdp/3549469333674331362"
PAYWARD = (
    "The AI Infrastructure team builds and operates the production systems that power "
    "intelligent products at scale.\nWe consider qualified applicants with criminal histories, "
    "consistent with the requirements of the San Francisco Fair Chance Ordinance."
)
PAYWARD_TITLE = "Software Engineer II – AI Infrastructure - Intelligence & Personalisation"
GISA = (
    "Bei GISA kannst du Berufsleben und Privates durch flexible Arbeitszeiten, Mobile Work "
    "zwischen den Standorten sowie Weiterbildungen harmonisch verbinden.\n"
    "Das Unternehmen beschäftigt mehr als 900 Mitarbeitende an fünf Standorten."
)
AKKODIS = "Es besteht die Möglichkeit zum Teil im Homeoffice /remote zu arbeiten."
MAIBORNWOLFF = (
    "• Reisebereitschaft: Du bist zu gelegentlichen Reisen innerhalb Deutschlands bereit.\n"
    "• New Work. Home Office & Office, flexible Arbeitszeiten."
)
ODD = "• Willing to relocate to Germany and to travel occasionally to research facilities worldwide"
SALESHAX = "Stellenbezeichnung: AI Engineer Trainee (m/w/d Deutschland SALESHAX ist ein Inkubator."
TAKTILE_NYC = (
    "- You are open to a hybrid work model and can work from our NYC office at least three "
    "days per week.\n\nAbout Us\n\nWith offices in New York, Berlin, London, São Paulo, and "
    "Iași, the company has raised $184M."
)
EXPEDIA = "The total cash range for this position in Madrid is €43,000.00 to €60,500.00."
FUNK = "In dieser Rolle gestalten Sie die nächsten KI-gestützten Features für unseren Chatbot."


# --- the jobs the fix moves ---------------------------------------------------------------


def test_3449_jobleads_de_search_town_is_not_the_jobs_city():
    loc = "Frankfurt am Main     •  über JobLeads"
    title = "Senior MLOps Engineer Public Sector (w/m/d)"
    assert geo.places_of(loc, title, CAPGEMINI, CAPGEMINI_URL) == []


def test_3472_jooble_amsterdam_for_a_rotterdam_job_is_not_amsterdam():
    assert geo.places_of("Amsterdam", "Software Engineer AI", ZYPP, ZYPP_URL) == []


def test_3460_jsearch_anywhere_without_a_remote_flag_is_not_remote_eu():
    item = {
        "job_id": "x",
        "job_title": PAYWARD_TITLE,
        "job_description": PAYWARD,
        "employer_name": "Payward",
        "job_city": None,
        "job_location": "Anywhere",
        "job_country": None,
        "job_is_remote": False,
        "job_apply_link": "https://uk.linkedin.com/jobs/view/4497578325",
    }
    p = jsearch.parse({"data": [item]}, country="gb")[0]
    assert p.location_raw is None
    assert geo.places_of(p.location_raw, p.title, p.description_text, p.url) == []
    # Before the fix: "Anywhere" alone read as remote with no region, so Remote (EU).
    assert geo.places_of("Anywhere", PAYWARD_TITLE, PAYWARD) == [R]


def test_anywhere_with_no_remote_flag_still_counts_when_the_posting_says_remote():
    item = {
        "job_id": "x",
        "job_title": "AI Engineer",
        "job_description": "We are a fully remote company.",
        "employer_name": "Acme",
        "job_location": "Anywhere",
    }
    p = jsearch.parse({"data": [item]})[0]
    assert geo.places_of(p.location_raw, p.title, p.description_text, p.url) == [R]


def test_a_search_town_board_keeps_a_city_the_posting_names():
    text = "Join our team in Frankfurt am Main, hybrid."
    assert geo.places_of("Frankfurt am Main", "ML Engineer", text, CAPGEMINI_URL) == ["Frankfurt"]


def test_a_search_town_board_reads_the_postings_own_location_line():
    text = "Location: Berlin, Germany\nWe build agents."
    assert geo.places_of("Frankfurt am Main", "ML Engineer", text, CAPGEMINI_URL) == ["Berlin"]


AVIV = (
    "AVIV Group runs some of Europe's best-known real estate platforms. You'll join our Trust "
    "& Safety team, a group of around twenty people. Homeday (one of Germany's fastest-growing "
    "PropTech companies)."
)


def test_376_a_search_town_board_keeps_its_town_when_the_posting_names_no_place():
    # AVIV Group's Berlin role never names Berlin and is in Berlin: with no place of its
    # own in the text, the board's town is all there is.
    url = "https://www.jobleads.com/de/job/staff-ml-engineer-trust-safety--berlin--ebc61e9ac3"
    loc = "Berlin     •  über JobLeads"
    assert geo.places_of(loc, "Staff ML Engineer - Trust & Safety", AVIV, url) == ["Berlin"]


def test_based_in_our_office_is_not_a_place_elsewhere():
    text = "You will be based in our office, located in a quiet street."
    assert geo.places_of("Berlin", "ML Engineer", text, CAPGEMINI_URL) == ["Berlin"]


def test_jobleads_us_town_is_still_the_listings_own():
    url = "https://www.jobleads.com/us/job/ml-engineer--seattle--e582aa"
    assert not geo.search_town_link(url)
    assert geo.places_of("Seattle", "ML Engineer", "We build agents.", url) == ["Seattle"]


MICROSOFT = (
    "Microsoft Research AI for Science is hiring.\nThe typical base pay range for this role "
    "across Germany is € 90,100.00 - € 152,500.00 per year."
)
MS_URL = (
    "https://de.jooble.org/jdp/4913762585852474805/"
    "Senior-Research-Engineer-Machine-Learning%2C-AI-for-Science-Berlin"
)
STELLDIRVOR = (
    "For legal reasons, we can only consider candidates who are already residing in Germany.\n"
    "We offer flexible hours and the option to work from our Munich office."
)
STELL_URL = "https://www.jobleads.com/de/job/ml-engineer-computer-vision-ml-ops--berlin--ed00882f5b"


def test_711_a_city_in_the_listings_own_title_in_the_link_is_kept():
    assert geo.link_title(MS_URL).endswith("AI for Science Berlin")
    assert geo.places_of("Berlin", "Senior Research Engineer", MICROSOFT, MS_URL) == ["Berlin"]


def test_933_the_office_the_posting_names_replaces_the_search_town():
    title = "ML Engineer Computer Vision / ML Ops"
    assert geo.places_of("Berlin     •  über JobLeads", title, STELLDIRVOR, STELL_URL) == ["Munich"]


def test_jobleads_town_in_the_link_is_not_read_as_the_listings_title():
    assert "berlin" not in geo.link_title(STELL_URL).lower()


# --- the jobs the posting does not support changing --------------------------------------


def test_3440_federal_board_lists_berlin_among_the_jobs_own_sites():
    loc = "Berlin; Chemnitz, Sachsen; Leipzig; Cottbus; Halle (Saale)"
    url = "https://www.arbeitsagentur.de/jobsuche/jobdetail/11956-3100241796079600-S"
    assert geo.places_of(loc, "GISA GmbH: AI Platform Architect (m/w/d)*", GISA, url) == ["Berlin"]


def test_203_federal_board_work_place_is_the_postings_own():
    url = "https://www.arbeitsagentur.de/jobsuche/jobdetail/12634-BB-646329-7878-7070-S"
    title = "Operations Engineer (m/w/d) Data & KI-Plattform"
    assert geo.places_of("Berlin", title, AKKODIS, url) == ["Berlin"]


@pytest.mark.parametrize(
    "loc, text, url, city",
    [
        # 3441 MaibornWolff: its own Indeed listings, one in Berlin and one in Hamburg.
        (
            "Berlin     •  über Indeed",
            MAIBORNWOLFF,
            "https://de.indeed.com/viewjob?jk=bd10",
            "Berlin",
        ),
        (
            "Hamburg     •  über Indeed",
            MAIBORNWOLFF,
            "https://de.indeed.com/viewjob?jk=e2e8",
            "Hamburg",
        ),
        # 3446 ODD Europe: its own Indeed listing in Hamburg.
        ("Hamburg     •  über Indeed", ODD, "https://de.indeed.com/viewjob?jk=305c", "Hamburg"),
    ],
)
def test_3441_3446_an_employers_own_indeed_listing_keeps_its_city(loc, text, url, city):
    assert geo.places_of(loc, "Lead AI Engineer", text, url) == [city]


def test_3447_germany_wide_role_keeps_its_city_until_hir_498():
    url = "https://www.learn4good.com/jobs/hamburg/deutschland/informationstechnik_and_it/5699236738/g/"
    assert geo.places_of("Hamburg", "AI Engineer Trainee (m/w/d)", SALESHAX, url) == ["Hamburg"]


@pytest.mark.parametrize("title", ["Senior Forward Deployed Engineer", "Sr. Applied AI Engineer"])
def test_3425_3427_taktile_nyc_posting_is_new_york_only(title):
    # The company's list of offices is not read as places: the NYC posting is New York only.
    # Berlin and London on the stored jobs come from Taktile's separate Berlin/London
    # posting merged into them, so the repair leaves them.
    url = "https://jobs.ashbyhq.com/taktile/5a16ec1c-d81d-44b2-8c24-19e832e49c38"
    assert geo.places_of("New York Office", title, TAKTILE_NYC, url) == ["New York"]


def test_3459_madrid_pay_sentence_alone_does_not_move_a_london_listing():
    url = "https://uk.indeed.com/viewjob?jk=297f6243e0b2b387"
    assert geo.places_of("London", "Technical & AI Solutions Engineer II", EXPEDIA, url) == [
        "London"
    ]


def test_3444_experteer_own_location_is_kept():
    url = (
        "https://www.experteer.de/career/view-jobs/"
        "senior-ai-engineer-agentic-engineering-m-w-d-berlin-deutschland-60801134"
    )
    loc = "Berlin     •  über Experteer.de"
    assert geo.places_of(loc, "Senior AI Engineer - Agentic Engineering (m/w/d)", FUNK, url) == [
        "Berlin"
    ]


# --- the stored-job repair ---------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix686", "scripts/fix_places_hir686.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (id, location, title, text, [(source, url)], places today)
JOBS = [
    (
        3449,
        "Frankfurt am Main     •  über JobLeads",
        "Senior MLOps Engineer",
        CAPGEMINI,
        [("jsearch", CAPGEMINI_URL)],
        ["Frankfurt"],
    ),
    (3472, "Amsterdam", "Software Engineer AI", ZYPP, [("jsearch", ZYPP_URL)], ["Amsterdam"]),
    (
        3460,
        "Anywhere",
        PAYWARD_TITLE,
        PAYWARD,
        [("jsearch", "https://uk.linkedin.com/jobs/view/4497578325")],
        [R],
    ),
    (
        3440,
        "Berlin; Chemnitz, Sachsen; Leipzig; Cottbus; Halle (Saale)",
        "AI Platform Architect",
        GISA,
        [("arbeitsagentur", "https://www.arbeitsagentur.de/jobsuche/jobdetail/11956")],
        ["Berlin"],
    ),
    (
        203,
        "Berlin",
        "Operations Engineer",
        AKKODIS,
        [("arbeitsagentur", "https://www.arbeitsagentur.de/jobsuche/jobdetail/12634-BB")],
        ["Berlin"],
    ),
    (
        3441,
        "Berlin     •  über Indeed",
        "Lead AI Engineer",
        MAIBORNWOLFF,
        [
            ("jsearch", "https://de.indeed.com/viewjob?jk=bd10"),
            ("jsearch", "https://de.indeed.com/viewjob?jk=e2e8"),
        ],
        ["Berlin", "Hamburg"],
    ),
    (
        3446,
        "Hamburg     •  über Indeed",
        "Scientific ML Engineer",
        ODD,
        [("jsearch", "https://de.indeed.com/viewjob?jk=305c")],
        ["Hamburg"],
    ),
    (
        3447,
        "Hamburg",
        "AI Engineer Trainee (m/w/d)",
        SALESHAX,
        [("jsearch", "https://www.learn4good.com/jobs/hamburg/deutschland/x/5699236738/g/")],
        ["Hamburg"],
    ),
    (
        3425,
        "New York Office",
        "Senior Forward Deployed Engineer",
        TAKTILE_NYC,
        [
            ("ashby", "https://jobs.ashbyhq.com/taktile/5a16ec1c"),
            ("ashby", "https://jobs.ashbyhq.com/taktile/d56d9c0d"),
        ],
        ["Berlin", "New York", "London"],
    ),
    (
        3427,
        "New York Office",
        "Sr. Applied AI Engineer",
        TAKTILE_NYC,
        [
            ("ashby", "https://jobs.ashbyhq.com/taktile/11d61fee"),
            ("ashby", "https://jobs.ashbyhq.com/taktile/fd4d4145"),
        ],
        ["Berlin", "New York", "London"],
    ),
    (
        3459,
        "London",
        "Technical & AI Solutions Engineer II",
        EXPEDIA,
        [
            ("jsearch", "https://uk.indeed.com/viewjob?jk=297f"),
            ("jsearch", "https://builtinlondon.uk/job/technical-ai-solutions-engineer-ii/129193"),
        ],
        ["London"],
    ),
    (
        3444,
        "Berlin     •  über Experteer.de",
        "Senior AI Engineer",
        FUNK,
        [("jsearch", "https://www.experteer.de/career/view-jobs/x-berlin-deutschland-60801134")],
        ["Berlin"],
    ),
    # A JobLeads job whose text names its city: not of the shape, left alone.
    (
        9001,
        "Frankfurt am Main     •  über JobLeads",
        "ML Engineer",
        "Join our team in Frankfurt am Main.",
        [("jsearch", CAPGEMINI_URL + "x")],
        ["Frankfurt"],
    ),
    # Found on JobLeads and on the employer's own board: the board's city may be real.
    (
        9002,
        "Frankfurt am Main",
        "ML Engineer",
        CAPGEMINI,
        [("jsearch", CAPGEMINI_URL + "y"), ("greenhouse", "https://boards.greenhouse.io/x/1")],
        ["Frankfurt"],
    ),
    # 376 AVIV: JobLeads only, Berlin never named, but no other place either: kept.
    (
        376,
        "Berlin     •  über JobLeads",
        "Staff ML Engineer - Trust & Safety",
        AVIV,
        [("jsearch", "https://www.jobleads.com/de/job/staff-ml-engineer--berlin--ebc61e9a")],
        ["Berlin"],
    ),
    # Fix round 1. 711 Microsoft: Jooble's link carries the listing's own title, which names
    # Berlin: kept.
    (
        711,
        "Berlin",
        "Senior Research Engineer Machine Learning",
        MICROSOFT,
        [("jsearch", MS_URL)],
        ["Berlin"],
    ),
    # 933 StellDirVor: JobLeads' Berlin, but the text names its Munich office: Munich instead.
    (
        933,
        "Berlin     •  über JobLeads",
        "ML Engineer Computer Vision / ML Ops",
        STELLDIRVOR,
        [("jsearch", STELL_URL)],
        ["Berlin"],
    ),
    # A job of the same shape the public cannot see (as 1736, 3227, 3451): left alone.
    (
        9003,
        "Frankfurt am Main     •  über JobLeads",
        "Software Engineer AI",
        CAPGEMINI,
        [("jsearch", CAPGEMINI_URL + "z")],
        ["Frankfurt"],
        "software-engineer",
    ),
]
AFTER = {3449: set(), 3472: set(), 3460: set(), 933: {"Munich"}}


def _add_job(conn, job_id, loc, title, text, sources, places, family=None):
    row = {
        "id": job_id,
        "family": family,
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
    for i, (source, url) in enumerate(sources):
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, '2026-12-07', '2026-12-07')",
            (job_id, source, f"{job_id}-{i}", url),
        )
    for p in places:
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))


@pytest.fixture
def repaired(tmp_path):
    fix = _load_script()
    conn = db.connect(str(tmp_path / "t.db"))
    db.migrate(conn)
    for job in JOBS:
        _add_job(conn, *job)
    conn.commit()
    return fix, conn


def _places(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def test_repair_dry_run_writes_nothing(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)
    assert lines[-1] == "4 jobs, 4 places taken off, 1 added"
    assert all(_places(conn, j[0]) == set(j[5]) for j in JOBS)
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 0


@pytest.mark.parametrize("job", JOBS, ids=[str(j[0]) for j in JOBS])
def test_repair_leaves_each_job_with_its_posting_places(repaired, job):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    job_id, before = job[0], set(job[5])
    after = AFTER.get(job_id, before)
    assert _places(conn, job_id) == after
    city = conn.execute("SELECT city FROM job WHERE id = ?", (job_id,)).fetchone()[0]
    assert (city in after) if after else city is None
    removed = {
        r[0]
        for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job_id,))
    }
    assert removed == before - after


def test_repair_prints_a_short_quote_for_every_change(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)[:-1]
    assert len(lines) == 5  # 4 places off, Munich on
    for line in lines:
        quote = re.search(r'"([^"]*)"$', line)
        assert quote, line
        assert 0 < len(quote.group(1).split()) <= 15, line
    text = "\n".join(lines)
    assert "Public Sector in Deutschland" in text  # 3449
    assert "hart van Rotterdam" in text  # 3472
    assert "our Munich office" in text  # 933
    assert "not marked remote" in text  # 3460


def test_repair_never_removes_a_job(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == len(JOBS)


def test_repair_twice_changes_nothing_more(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert fix.fix(conn, commit=True) == ["0 jobs, 0 places taken off, 0 added"]


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir686.py") is None
