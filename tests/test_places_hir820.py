"""HIR-820: eight jobs filed under a city their posting does not give them, or under one city
of six. The wording is the stored postings' own."""

import importlib.util

import pytest

from app import db, geo

R = geo.REMOTE_EU
VAIA = "https://talents.vaia.com/companies/"

WILLWERK = (
    "AI Research Engineer (Agentic Post-training) in Amsterdam",
    "Wil jij bouwen aan AI-modellen die niet alleen slim praten?\nArbeidsvoorwaarden\n"
    "- Vast dienstverband\n- 100% remote werken, wereldwijd\n- Salaris in overleg",
    "https://nl.jooble.org/jdp/6176521872461237897",
)
# The same job once the title cleaner has taken the board's tail off.
WILLWERK_CLEAN = ("AI Research Engineer (Agentic Post-training)", *WILLWERK[1:])
NETFLIX = (
    "AI Software Engineer (L5) - Machine Learning",
    "AI Software Engineer (L5) - Machine Learning Remote, United States Netflix is one of the "
    "world's leading entertainment services. Members can play, pause and resume watching as much "
    "as they want, anytime, anywhere.",
    VAIA + "netflix/chicago/ai-software-engineer-l5-machine-learning-279845218/",
)
ZILLOW = (
    "Principal Machine Learning Engineer, Agentic AI",
    'This role has been categorized as a Remote position. "Remote" employees do not have a '
    "permanent corporate office workplace. U.S. employees may live in any of the 50 United "
    "States, with limited exceptions.\n\nIn California, Connecticut, Maryland, Massachusetts, "
    "New Jersey, New York, Washington state, and Washington DC the standard base pay range for "
    "this role is $209,400.00 - $334,600.00 annually.",
    VAIA + "zillow-inc/new-york/principal-machine-learning-engineer-agentic-ai-280437934/",
)
ARETIFORCE = (
    "Principal Software Engineer – AI-Driven Platform Leader",
    "Aretiforce | B Corp™ is seeking a Principal Software Engineer. This fully remote role "
    "offers the chance to shape architecture, mentor teams, and drive AI-enabled development "
    "across globally distributed teams.",
    VAIA + "aretiforce-b-corp/new-york/remote-principal-software-engineer-279848307/",
)
TWILIO = (
    "AI Innovation Engineer, Emerging Technologies",
    "Twilio is hiring Senior and Staff Applied Research Software Engineers. In this remote US "
    "role, engineers collaborate across functions.",
    VAIA + "twilio-inc/new-york/remote-ai-innovation-engineer-emerging-technologies-279864320/",
)
MAXIMUS = (
    "Lead AI Engineer - Data Science and Algorithms",
    "Maximus is currently seeking a Lead AI Engineer.\nThis is a remote position.\n"
    "• US Citizen and able to obtain a Public Trust.",
    "https://jooble.org/jdp/2850318628945153821",
)
APPIAN = (
    "Lead AI Developer Tooling Engineer",
    "This role is based at our headquarters in McLean, Virginia. Appian was built on a culture "
    "of in-person collaboration. Employees hired for this position are expected to be in the "
    "office 5 days a week to foster that culture.\n\nRemote\n\nSkills:\nAutomation",
    "https://www.monster.com/job-openings/lead-ai-developer-tooling-engineer-remote-austin-tx"
    "--7207b46e-cff3-4686-8dec-7655e321afc8",
)
NOMINAL = (
    "AI Engineer, Building Agents for Advanced Hardware",
    "Nominal is hiring a full-time Forward Deployed Engineer, AI, based in one of several "
    "offices including San Francisco, New York, Los Angeles, Austin, Seattle, or London. You "
    "will demonstrate measurable value to build partners.",
    "https://us.trabajo.org/job-2283-ba0dbef17a81f01a426993ee133871d1",
)
SIX = {"San Francisco", "New York", "Los Angeles", "Austin", "Seattle", "London"}

# (id, posting, stored city, places after)
JOBS = [
    (4260, WILLWERK, "Amsterdam", {R}),
    (4218, NETFLIX, "Chicago", set()),
    (4174, ZILLOW, "New York", set()),
    (4029, ARETIFORCE, "New York", set()),
    (4017, TWILIO, "New York", set()),
    (4199, MAXIMUS, "Boston", set()),
    (4193, APPIAN, "Austin", set()),
    (4207, NOMINAL, "Seattle", SIX),
]


@pytest.mark.parametrize("job_id, posting, city, after", JOBS, ids=[str(j[0]) for j in JOBS])
def test_the_eight_jobs(job_id, posting, city, after):
    assert set(geo.places_of(city, *posting)) == after
    if city != "Amsterdam":  # a US job board's remote flag
        assert set(geo.places_of(f"{city}; Remote (US)", *posting)) == after


@pytest.mark.parametrize("location", ["Amsterdam", "Amsterdam; Remote", "Remote", None])
@pytest.mark.parametrize("posting", [WILLWERK, WILLWERK_CLEAN])
def test_4260_with_or_without_the_boards_title_tail(posting, location):
    assert geo.places_of(location, *posting) == [R]


# --- what stays -------------------------------------------------------------------------


def test_a_title_city_stays_off_the_reposting_boards_or_when_the_text_names_it():
    title, text, url = WILLWERK
    assert geo.places_of("Amsterdam", title, text, "https://jobs.lever.co/a/1") == ["Amsterdam"]
    named = text + "\nOns kantoor staat in Amsterdam."
    assert "Amsterdam" in geo.places_of("Amsterdam", title, named, url)
    assert geo.places_of("Amsterdam", title, "Werken in een team.", url) == ["Amsterdam"]


def test_2703_not_eligible_for_remote_is_not_a_remote_job():
    text = (
        "Please note: This role is not eligible for 100% remote work. Employees must live within "
        "a commutable distance of a Slalom office."
    )
    assert not geo.says_remote_job("AI/ML Engineer", text)
    url = "https://jooble.org/jdp/-6499243328665457472"
    assert geo.places_of("Chicago", "AI/ML Engineer", text, url) == ["Chicago"]


def test_a_jooble_job_keeps_its_city_without_the_plain_sentence_or_when_it_names_it():
    title, text, url = MAXIMUS
    loose = text.replace("This is a remote position.", "We are a remote-first company.")
    assert geo.places_of("Boston", title, loose, url) == ["Boston"]
    assert geo.places_of("Boston", title, text + " Join us in Boston.", url) == ["Boston"]
    assert geo.places_of("Boston", title, text, url + "/Lead-AI-Engineer-Boston") == ["Boston"]


@pytest.mark.parametrize(
    "extra",
    [
        "You will join our New York office.",
        "Pay in New York and California is $200,000.",
        "Offices in California, New York and London.",
    ],
)
def test_new_york_outside_a_list_of_states_is_the_city(extra):
    title, text, url = ZILLOW
    assert geo.places_of("New York", title, f"{text}\n{extra}", url) == ["New York"]


def test_a_us_search_town_leaves_remote_eu_when_the_posting_names_europe():
    title, text, url = ARETIFORCE
    assert geo.places_of("New York", title, text + " Open to candidates in Europe.", url) == [R]


def test_a_role_based_at_an_untracked_office_keeps_a_city_the_posting_names():
    title, text, url = APPIAN
    assert "Austin" in geo.places_of("Austin", title, text + "\nOr work from Austin, TX.", url)
    here = text.replace("McLean, Virginia", "Austin, Texas")
    assert geo.places_of("Austin", title, here, url) == ["Austin"]
    company = text.replace("This role is based", "Appian is based")
    assert geo.places_of("Austin", title, company, url) == ["Austin"]


def test_a_company_office_list_adds_no_city():
    title, _, url = NOMINAL
    text = "Nominal has several offices including San Francisco, New York and London."
    assert geo.places_of("Seattle", title, text, url) == ["Seattle"]


# --- the repair script --------------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix820", "scripts/fix_places_hir820.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _places(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def _city(conn, job_id):
    return conn.execute("SELECT city FROM job WHERE id = ?", (job_id,)).fetchone()[0]


def _add_job(conn, job_id, posting, city):
    title, text, url = posting
    row = {
        "id": job_id,
        "company": "C",
        "title": title,
        "location_raw": city,
        "description_text": text,
        "city": city,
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
        " VALUES (?, 'url', ?, ?, '2026-12-14', '2026-12-14')",
        (job_id, str(job_id), url),
    )
    conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, city))


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    for job_id, posting, city, _ in JOBS:
        _add_job(c, job_id, posting, city)
    _add_job(c, 5001, TWILIO, "New York")  # read the same way, not on the ticket
    c.commit()
    return c


def test_dry_run_changes_nothing(conn):
    lines = _load_script().fix(conn, commit=False)
    assert lines[-1] == "6 places added, 7 places taken off"
    assert all(_places(conn, j) == {city} for j, _, city, _ in JOBS)


@pytest.mark.parametrize("title", [WILLWERK[0], WILLWERK_CLEAN[0]])
def test_apply_moves_the_eight_jobs_and_only_lists_the_rest(conn, title):
    conn.execute("UPDATE job SET title = ? WHERE id = 4260", (title,))
    conn.commit()
    lines = _load_script().fix(conn, commit=True)
    for job_id, _, _, after in JOBS:
        assert _places(conn, job_id) == after
    assert (_city(conn, 4260), _city(conn, 4218), _city(conn, 4207)) == (R, None, "Seattle")
    removed = {(r[0], r[1]) for r in conn.execute("SELECT job_id, place FROM job_place_removed")}
    assert removed == {(j, city) for j, _, city, _ in JOBS if j != 4207}
    assert _places(conn, 5001) == {"New York"}
    assert any(l.startswith("look: job 5001") for l in lines)
    # A second run finds nothing left to do.
    assert _load_script().fix(conn, commit=True)[-1] == "0 places added, 0 places taken off"


def test_a_job_whose_text_changed_is_skipped(conn):
    conn.execute(
        "UPDATE job SET description_text = 'Join us in our New York office.' WHERE id = 4017"
    )
    conn.commit()
    lines = _load_script().fix(conn, commit=True)
    assert "job 4017: skipped, today's reader does not agree" in lines
    assert _places(conn, 4017) == {"New York"}


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir820.py") is None
