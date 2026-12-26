"""HIR-700: new jobs filed under a city their posting never names, and a US-only remote job
in Remote (EU), found in the 8 Dec 2026 audit.

One test per job the ticket named, with each posting's own wording cut to the lines that
decide its place, and its link as it is on the live site (8 Dec 2026). The adapter tests go
through `jsearch.parse`, which is where a search's town is taken off; the repair tests run
the stored-job fix on a scratch database.
"""

import importlib.util
import re

import pytest

from app import db, geo
from app.sources import jsearch

R = geo.REMOTE_EU

GP_TRIAGE = (
    "The right to work in the UK already in place. We are not able to sponsor visas for this "
    "role.\nBenefitsHybrid working from our Birmingham office, three days a week on-site"
)
GP_URL = "https://www.learn4good.com/jobs/frankfurt-am-main/deutschland/software_entwicklung/5699911522/g/"
PAPAYA = "We are seeking an AI GTM Engineer to join our Marketing team in Israel."
PAPAYA_URL = (
    "https://www.simplyhired.co.uk/job/ufQ2L_wNCtqckeYv-II9ah44XL7XDkojv_3NQBj5PAwVHtsiguxg5g"
)
PWC = (
    "Für unseren Geschäftsbereich Consulting suchen wir dich als Forward Deployed Engineer.\n"
    "Flexibilität – In Abstimmung mit deinem Team erwartet dich ein Mix aus gemeinsamen "
    "Bürotagen und Home Office.\nMelde dich gerne bei Noemia Gryzia unter +49 69 9585-2222."
)
PWC_URL = "https://jobs.pwc.de/de/en/job/2844/Forward-Deployed-Engineer-Public-Infrastructure-w-m-d"
ISTA = (
    "Raum für persönlichen Austausch und echte Zusammenarbeit an gemeinsamen Bürotagen von "
    "Montag bis Mittwoch, mit der Flexibilität, am Donnerstag und Freitag mobil arbeiten zu können"
)
ISTA_URL = "https://de.linkedin.com/jobs/view/chapter-lead-ai-ml%E2%80%AFengineering-m-w-d-at-ista-4414001887"
FIELDFISHER = (
    "A cross-functional team works together as an independent pillar of the legal system in "
    "Germany.\nÜber unsFieldfisher ist eine internationale Wirtschaftskanzlei. Bei uns findest "
    "Du eine einzigartige Gemeinschaft: von Hamburg über Berlin, Düsseldorf und Frankfurt am "
    "Main bis nach München – und in unseren Büros weltweit."
)
FF_URL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/13635-4caf55a8_JB5303316-S"
REPLY = "Hybrides Arbeiten: Eine individuelle Kombination aus Remote Work, Office und Einsätzen beim Kunden"
REPLY_URL = "https://de.talent.com/view?id=648997416368147533"
ML6 = (
    "Strong communication skills in English (extra plus when speaking a local language like "
    "Dutch or German on top)br /We offer an attractive, optimized total package (100-125k/y)."
)
ML6_URL = "https://nl.jooble.org/jdp/-177860572617161985"
MAIBORNWOLFF = (
    "• Reisebereitschaft: Du bist zu gelegentlichen Reisen innerhalb Deutschlands bereit.\n"
    "• New Work. Home Office & Office, flexible Arbeitszeiten."
)
GISA = (
    "Bei GISA kannst du Berufsleben und Privates durch flexible Arbeitszeiten, Mobile Work "
    "zwischen den Standorten sowie Weiterbildungen harmonisch verbinden.\n"
    "Das Unternehmen beschäftigt mehr als 900 Mitarbeitende an fünf Standorten."
)
TEKFORTUNE = (
    "Tekfortune Inc. in the United States is hiring a Generative AI Engineer to advance GenAI "
    "projects.\n\nThe role supports remote or hybrid work in the PST zone, offers a $45 per "
    "hour rate, and requires USC status. Four positions are available."
)
TEK_TITLE = "GenAI Engineer - Remote (PST) AI App Prototyping"
TEK_URL = (
    "https://talents.vaia.com/companies/tekfortune-inc/san-jose/"
    "genai-engineer-remote-pst-ai-app-prototyping-267377331/"
)


def _parse(title, text, url, location, **kw):
    item = {
        "job_id": "x",
        "job_title": title,
        "job_description": text,
        "employer_name": "C",
        "job_location": location,
        "job_apply_link": url,
        **kw,
    }
    (p,) = jsearch.parse({"data": [item]})
    return p


def _places(p):
    return geo.places_of(p.location_raw, p.title, p.description_text, p.url)


# --- the jobs the fix moves, as they arrive from JSearch ----------------------------------


@pytest.mark.parametrize(
    "job, title, text, url, location",
    [
        (3581, "Machine Learning Engineer (Clinical AI)", GP_TRIAGE, GP_URL, "Frankfurt am Main"),
        (3593, "AI GTM Engineer", PAPAYA, PAPAYA_URL, "London"),
        (3576, "Forward Deployed Engineer - Public & Infrastructure", PWC, PWC_URL, "Berlin"),
        (3577, "Chapter Lead AI/ML Engineering (m/w/d)", ISTA, ISTA_URL, "Berlin"),
        (3572, "AI Software Engineer (m/f/d)", FIELDFISHER, FF_URL, "Berlin"),
        (3578, "Lead AI Engineer (m/w/d) - Microsoft Azure", REPLY, REPLY_URL, "Hamburg"),
        (3600, "Principal Ai Engineer - Cx", ML6, ML6_URL, "Amsterdam"),
        (3441, "Lead AI Engineer", MAIBORNWOLFF, "https://de.indeed.com/viewjob?jk=bd10", "Berlin"),
        (
            3441,
            "Lead AI Engineer",
            MAIBORNWOLFF,
            "https://de.indeed.com/viewjob?jk=e2e8",
            "Hamburg",
        ),
    ],
)
def test_a_city_the_posting_never_names_is_not_kept(job, title, text, url, location):
    p = _parse(title, text, url, location + "     •  über X")
    assert p.location_raw is None, job
    assert _places(p) == [], job
    # Before the fix the board's town was the job's place.
    assert geo.places_of(location, title, text, url) == geo._cities_in(location), job


def test_a_remote_job_keeps_its_remote_part_when_its_city_goes():
    p = _parse(
        "Lead AI Engineer", REPLY, REPLY_URL, "Hamburg", job_is_remote=True, job_country="DE"
    )
    assert p.location_raw == "Remote (Germany)"


def test_a_city_in_an_office_list_is_not_named_but_one_office_is():
    assert not geo.posting_names_city("Berlin", "AI Engineer", FIELDFISHER, [FF_URL])
    assert geo.posting_names_city("Berlin", "AI Engineer", "Work from our office in Berlin.")
    assert geo.posting_names_city(
        "Berlin", "AI Engineer", "With offices in New York and London. You join us in Berlin."
    )


# --- jobs whose posting does name the city keep it ----------------------------------------


@pytest.mark.parametrize(
    "title, text, url, location, place",
    [
        (
            "ML Engineer",
            "Join our team in Frankfurt am Main, hybrid.",
            PWC_URL,
            "Frankfurt",
            "Frankfurt",
        ),
        ("ML Engineer (Berlin)", "We build agents.", PWC_URL, "Berlin", "Berlin"),
        ("ML Engineer", "Standort: München", ISTA_URL, "München", "Munich"),
        # The listing's own title in the board's link (Microsoft, job 711, HIR-686).
        (
            "Senior Research Engineer",
            "Microsoft Research AI for Science is hiring.",
            "https://de.jooble.org/jdp/4913762585852474805/"
            "Senior-Research-Engineer-Machine-Learning%2C-AI-for-Science-Berlin",
            "Berlin",
            "Berlin",
        ),
        # The listing's own place in the board's link (Experteer, job 3444, HIR-686).
        (
            "Senior AI Engineer - Agentic Engineering (m/w/d)",
            "In dieser Rolle gestalten Sie die nächsten KI-gestützten Features.",
            "https://www.experteer.de/career/view-jobs/"
            "senior-ai-engineer-agentic-engineering-m-w-d-berlin-deutschland-60801134",
            "Berlin     •  über Experteer.de",
            "Berlin",
        ),
    ],
)
def test_a_city_the_posting_names_is_kept(title, text, url, location, place):
    p = _parse(title, text, url, location)
    assert _places(p) == [place]


def test_learn4good_link_town_is_the_searchs_not_the_listings():
    assert geo.listing_link_text(GP_URL) == ""
    assert "frankfurt" not in geo.listing_link_text(GP_URL).lower()


# Round 2 (12 Dec 2026 audit): job 3906 was filed under Hamburg from XING's link alone; its
# text says "Ort: Bundesweit". The link here has 3906's shape (town first, then the title).
XING_URL = "https://www.xing.com/jobs/hamburg-data-scientist-genai-m-w-d-151234567"


def test_xing_link_town_is_the_boards_not_the_listings():
    assert geo.listing_link_text(XING_URL) == ""
    p = _parse(
        "Data Scientist GenAI (m/w/d)", "Ort: Bundesweit\nWir bauen KI.", XING_URL, "Hamburg"
    )
    assert p.location_raw is None and "Hamburg" not in _places(p)


def test_xing_job_whose_text_names_the_city_keeps_it():
    text = "Ort: Hamburg\nWir bauen KI in unserem Team an der Alster."
    p = _parse("Data Scientist GenAI (m/w/d)", text, XING_URL, "Hamburg")
    assert _places(p) == ["Hamburg"]


def test_a_us_city_is_not_touched():
    # On the recorded Boston search two of eight real Boston jobs never name Boston.
    p = _parse("Principal Software Engineer", "The Role: lead our data tools.", "", "Boston, MA")
    assert p.location_raw == "Boston, MA" and _places(p) == ["Boston"]


def test_a_location_with_no_tracked_city_is_unchanged():
    p = _parse("AI Engineer", "We build agents.", "", "Leipzig     •  über LinkedIn")
    # Only the job board's ending is cut off (HIR-300); the place itself stays.
    assert p.location_raw == "Leipzig"


def test_a_board_from_the_employer_itself_keeps_its_location():
    # 3440 GISA: the federal job board's own work-place field lists its five sites, which is
    # what "an fünf Standorten" says. Not a JSearch location: geo is unchanged for it.
    loc = "Berlin; Chemnitz, Sachsen; Leipzig; Cottbus; Halle (Saale)"
    url = "https://www.arbeitsagentur.de/jobsuche/jobdetail/11956-3100241796079600-S"
    assert geo.places_of(loc, "GISA GmbH: AI Platform Architect (m/w/d)*", GISA, url) == ["Berlin"]


# --- a US-only remote job is not Remote (EU) ----------------------------------------------


def test_3302_pst_zone_and_usc_status_are_not_remote_eu():
    assert geo.text_ties_to_non_eu(TEK_TITLE, TEKFORTUNE)
    assert not geo.is_remote_eu("Remote", TEK_TITLE, TEKFORTUNE)
    p = _parse(
        TEK_TITLE,
        TEKFORTUNE,
        TEK_URL,
        "San Jose, CA",
        job_city="San Jose",
        job_is_remote=True,
        job_country="US",
    )
    assert _places(p) == ["San Jose"]
    # Its own link names San Jose: the city stays.
    assert geo.posting_names_city("San Jose", TEK_TITLE, TEKFORTUNE, [TEK_URL])


@pytest.mark.parametrize(
    "text",
    [
        "You will work remotely in the Pacific time zone.",
        "Fully remote, within the EST time zone.",
        "Remote. Must be USC or GC.",
        "Applicants need US work authorization; we do not sponsor.",
        "Requires work authorization in the United States.",
    ],
)
def test_us_zone_citizen_status_and_work_authorisation_tie_a_job_to_the_us(text):
    assert geo.text_ties_to_non_eu("AI Engineer", text)
    assert not geo.is_remote_eu("Remote", "AI Engineer", text)


@pytest.mark.parametrize(
    "text",
    [
        "Fully remote; at least 4 hours of overlap with PST.",
        "Remote across Europe, in the CET time zone or within the EST time zone.",
        "We are a USC-backed spinout, fully remote.",
        "Remote. You work in the Central European time zone.",
    ],
)
def test_an_overlap_or_an_eu_zone_is_still_remote_eu(text):
    assert geo.is_remote_eu("Remote", "AI Engineer", text)


# --- fix round 1: the first dry run took off cities these postings do name ----------------

PPLWISE = (
    "Условия:\n3 days in office (Mannheim, Berlin or Munich) Start: As soon as possible "
    "Compensation: Top of market"
)
PERSONIO = (
    "This role requires 2 days per week in the office and is based in Munich, Berlin, or "
    "Dublin.\n\nWho will thrive here"
)
NOMINAL_TITLE = "Staff Machine Learning Engineer, Time Series & Statistical Methods - UK"
NOMINAL = "🏢 In-office 5 days per week\n\nThe base pay range for this role is £180,000 – £220,000 per year."


@pytest.mark.parametrize(
    "job, city, title, text, company",
    [
        (84, "Berlin", "AI engineer in manufacturing", PPLWISE, "pplwise GmbH"),
        (88, "Munich", "AI engineer in manufacturing", PPLWISE, "pplwise GmbH"),
        (
            261,
            "Berlin",
            "AI Agent Engineer (m/w/d)",
            "# AI Agent Engineer (m/w/d)BerlinVollzeit\nWir bauen Agenten.",
            "Vectoryx",
        ),
        (
            362,
            "Berlin",
            "AI Engineer",
            "Ob im Berliner Office oder remote: du entscheidest.",
            "getpress",
        ),
        (
            325,
            "Berlin",
            "AI Engineer",
            "Alternativ stehen dir unsere Offices in Köln, Berlin und Hamburg offen.",
            "Sunhat",
        ),
        (1028, "Berlin", "Senior Software Engineer (d/f/m) - Internal AI", PERSONIO, "Medwing"),
        (
            1185,
            "London",
            "AI Engineer",
            "Job Title: AI Engineer - Business ApplicationsLocation: LondonAbout the role",
            "Capgemini",
        ),
        (1912, "London", "ML Engineer (Shoreditch)", "We build models.", "C"),
        (2733, "London", "AI Engineer", "You will work from our office in Marylebone.", "Forsters"),
        (3236, "Amsterdam", "AI Engineer", "Elke dag lunch aan de Keizersgracht.", "Gaide"),
        (188, "Berlin", "AI Engineer", "4 Bürotage pro Woche. BVG company ticket.", "eGroup"),
        (
            3225,
            "Berlin",
            "KI-Ingenieur (m/w/d)",
            "Wir suchen dich.",
            "Charité – Universitätsmedizin Berlin",
        ),
        (
            3592,
            "London",
            "Applied Scientist",
            "Join our team.",
            "Amazon Development Centre (London) Limited",
        ),
    ],
    ids=lambda v: str(v) if isinstance(v, int) else None,
)
def test_round_1_the_posting_names_its_city(job, city, title, text, company):
    assert geo.posting_names_city(city, title, text, [], company), job
    assert geo.search_town_cities([city], title, text, [], company) == [], job


def test_round_1_why_84_and_88_lost_berlin():
    # The repair reads the stored posting text. Its sentence names two tracked cities and the
    # word "office", which the first version took for a company's list of offices. An office
    # list now needs wording about where the company is, as Fieldfisher's has ("weltweit").
    assert not geo._office_list("3 days in office (Mannheim, Berlin or Munich)")
    assert geo._office_list(
        "von Hamburg über Berlin, Düsseldorf und Frankfurt am Main bis nach München – und in "
        "unseren Büros weltweit."
    )
    assert geo._office_list("With offices in New York, Berlin, London, São Paulo, and Iași.")


def test_round_1_2832_a_uk_job_does_not_keep_a_us_city_it_never_names():
    gone = geo.search_town_cities(["London", "Los Angeles"], NOMINAL_TITLE, NOMINAL, [], "Nominal")
    assert gone == ["London", "Los Angeles"]
    # A US city stays when the posting is not tied to the UK.
    assert geo.search_town_cities(["Los Angeles"], "ML Engineer", "We build models.") == []


@pytest.mark.parametrize("title", ["ML Engineer - New England", "ML Engineer - New South Wales"])
def test_round_1_new_england_and_new_south_wales_are_not_the_uk(title):
    # Review of #498: "England" / "Wales" inside these names must not take a US city off.
    assert not geo.uk_tied(title, "We build models.")
    assert geo.search_town_cities(["Boston"], title, "We build models.") == []
    assert geo.uk_tied("ML Engineer - England", "We build models.")
    assert geo.uk_tied("ML Engineer - Wales", "We build models.")


def test_round_1_the_adapter_keeps_a_city_named_another_way():
    p = _parse("AI Engineer", "Ob im Berliner Office oder remote.", "", "Berlin")
    assert p.location_raw == "Berlin"
    p = _parse("KI-Ingenieur", "Wir suchen dich.", "", "Berlin", employer_name="Charité Berlin")
    assert p.location_raw == "Berlin"


# --- the stored-job repair ----------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix700", "scripts/fix_places_hir700.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (id, location, title, text, [(source, url)], places today, family)
JOBS = [
    (
        3581,
        "Frankfurt am Main",
        "Machine Learning Engineer",
        GP_TRIAGE,
        [("jsearch", GP_URL)],
        ["Frankfurt"],
    ),
    (3593, "London", "AI GTM Engineer", PAPAYA, [("jsearch", PAPAYA_URL)], ["London"]),
    (3576, "Berlin", "Forward Deployed Engineer", PWC, [("jsearch", PWC_URL)], ["Berlin"]),
    (3577, "Berlin", "Chapter Lead AI/ML Engineering", ISTA, [("jsearch", ISTA_URL)], ["Berlin"]),
    (3572, "Berlin", "AI Software Engineer", FIELDFISHER, [("jsearch", FF_URL)], ["Berlin"]),
    (3578, "Hamburg", "Lead AI Engineer", REPLY, [("jsearch", REPLY_URL)], ["Hamburg"]),
    (3600, "Amsterdam", "Principal Ai Engineer - Cx", ML6, [("jsearch", ML6_URL)], ["Amsterdam"]),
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
        3302,
        "San Jose, CA; Remote",
        TEK_TITLE,
        TEKFORTUNE,
        [("jsearch", TEK_URL)],
        ["San Jose", R],
    ),
    # 3440 GISA: the federal job board's own field; left alone.
    (
        3440,
        "Berlin; Chemnitz, Sachsen; Leipzig; Cottbus; Halle (Saale)",
        "AI Platform Architect",
        GISA,
        [("arbeitsagentur", "https://www.arbeitsagentur.de/jobsuche/jobdetail/11956")],
        ["Berlin"],
    ),
    # The posting names its city: kept.
    (
        9001,
        "Berlin",
        "ML Engineer",
        "Join our team in Berlin.",
        [("jsearch", "https://de.linkedin.com/jobs/view/9001")],
        ["Berlin"],
    ),
    # Also on the employer's own board: its location is the employer's, kept.
    (
        9002,
        "Berlin",
        "ML Engineer",
        PWC,
        [("jsearch", PWC_URL), ("greenhouse", "https://boards.greenhouse.io/x/1")],
        ["Berlin"],
    ),
    # A US city the text never names: not touched.
    (
        9003,
        "Boston, MA",
        "Principal Software Engineer",
        "The Role: lead our data tools.",
        [("jsearch", "https://www.indeed.com/viewjob?jk=7d4a")],
        ["Boston"],
    ),
    # Remote (EU) with only an overlap with PST: kept.
    (
        9004,
        "Remote",
        "AI Engineer",
        "Fully remote; at least 4 hours of overlap with PST.",
        [("jsearch", "https://de.linkedin.com/jobs/view/9004")],
        [R],
    ),
    # A job of the shape the public cannot see: left alone.
    (
        9005,
        "Berlin",
        "Software Engineer AI",
        PWC,
        [("jsearch", "https://de.linkedin.com/jobs/view/9005")],
        ["Berlin"],
        "software-engineer",
    ),
    # Fix round 1. 84 pplwise: the cities offered to the hire are named: kept.
    (
        84,
        "Berlin     •  über JobLeads",
        "AI engineer in manufacturing",
        PPLWISE,
        [
            (
                "jsearch",
                "https://www.jobleads.com/de/job/ai-engineer-in-manufacturing--berlin--e280c1",
            )
        ],
        ["Berlin"],
    ),
    # 2832 Nominal: a UK job; London and Los Angeles are never named: both off.
    (
        2832,
        "London",
        NOMINAL_TITLE,
        NOMINAL,
        [
            (
                "jsearch",
                "https://uk.linkedin.com/jobs/view/staff-ml-engineer-uk-at-nominal-4487133057",
            )
        ],
        ["London", "Los Angeles"],
    ),
]
AFTER = {
    2832: set(),
    3581: set(),
    3593: set(),
    3576: set(),
    3577: set(),
    3572: set(),
    3578: set(),
    3600: set(),
    3441: set(),
    # HIR-667: pure talents.vaia.com row (3302) is hidden from public reads.
}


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
            " VALUES (?, ?, ?, ?, '2026-12-08', '2026-12-08')",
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


def _stored(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def test_repair_dry_run_writes_nothing(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)
    assert lines[-1] == "9 jobs, 11 places taken off"
    assert all(_stored(conn, j[0]) == set(j[5]) for j in JOBS)
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 0


@pytest.mark.parametrize("job", JOBS, ids=[str(j[0]) for j in JOBS])
def test_repair_leaves_each_job_with_its_posting_places(repaired, job):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    job_id, before = job[0], set(job[5])
    after = AFTER.get(job_id, before)
    assert _stored(conn, job_id) == after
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
    assert len(lines) == 11  # HIR-667: 3302 is a hidden pure talents.vaia.com row
    for line in lines:
        quote = re.search(r'"([^"]*)"$', line)
        assert quote, line
        assert 0 < len(quote.group(1).split()) <= 15, line


def test_repair_never_removes_a_job(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == len(JOBS)


def test_repair_twice_changes_nothing_more(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert fix.fix(conn, commit=True) == ["0 jobs, 0 places taken off"]


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir700.py") is None
