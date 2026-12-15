"""HIR-498: a remote job open only to people living in Germany is listed under every German
city we cover (Berlin, Hamburg, Frankfurt, Munich) and under no other place, not Remote (EU).
Chandler's decision, 14 Dec 2026.

One test per stored job the ticket's audits named, with each posting's own wording cut to the
lines that decide its place, in English and German; tests that "Germany or the UK", DACH-wide
and office-job wordings are read as before; and the stored-job repair on a scratch database.
"""

import importlib.util

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

R = geo.REMOTE_EU
DE = list(geo.GERMAN_CITIES)

FINDR_4162_TITLE = "Forward Deployed AI Engineer"
FINDR_4162_URL = (
    "https://www.jobleads.com/de/job/forward-deployed-ai-engineer-llms-agentic-ai-python-remote"
    "-germany-eur120-000--germany--e88c51036465542cce45197cfab1d3bba"
)
FINDR_4162 = (
    "A leading European digital and AI consultancy is hiring Forward Deployed AI Engineers for "
    "its growing Data & AI team, working fully remotely from anywhere in Germany. The role "
    "focuses on turning AI strategy into systems.\nAufgaben\n"
    "• Travel to clients and the Munich office around 20–30% of the time."
)
PROJEKT3T_2806_TITLE = "Senior Conversational AI Engineer (gn) - Voice & Chat Agents"
PROJEKT3T_2806_URL = (
    "https://www.jobleads.com/de/job/senior-conversational-ai-engineer-gn-voice-chat-agents"
    "--berlin--e8bb6f765d5c0b726b55836758e77cb57"
)
PROJEKT3T_2806 = (
    "100 % remote innerhalb von Deutschland möglich\n\n"
    "Für unseren Mandanten, einen der großen Finanzdienstleister in Deutschland, suchen wir eine "
    "erfahrene Persönlichkeit.\n\nBenefits\n\n• Bis zu 100 % remote, Teamtreffen nach Absprache."
)
SPORT_ALLIANCE_2202 = (
    "We offer: 100% mobile work within Germany, flexible working hours and 30 days of vacation."
)
GRAFANA_3036_TITLE = "Staff AI Engineer - Grafana AI/ML"
GRAFANA_3036_URL = (
    "https://www.arbeitnow.com/jobs/companies/grafanalabs/"
    "staff-ai-engineer-grafana-ai-ml-germany-remote-498014"
)
GRAFANA_3036 = (
    "We are a 100% remote company with team members across 40+ countries.\n\n"
    "This is a remote opportunity and we would be interested in applicants from Germany. \n\n"
    "In Germany, the Base compensation range for this role is EUR 113,000 - EUR 141,251.\n\n"
    "Find Jobs in Germany on Arbeitnow"
)
SYNERA_1910_TITLE = "Senior AI Engineer (f/m/d)"
SYNERA_1910 = (
    "Stellenbezeichnung: Senior AI Engineer (f/m/d) - Remote Most AI teams talk about "
    "evaluation.\nWhat we offer beyond salary:Flexible working: you decide when & where to work "
    "(as long as you have a residency in Germany).Home office setup support + access to our "
    "office in Bremen."
)
ANACISION_951 = "Was wir bieten: flexible Arbeitsorte (innerhalb Deutschlands), 30 Tage Urlaub."
MAIA_367 = "Du arbeitest komplett remote. Dein Wohnsitz muss in Deutschland liegen."
SODA_2241_TITLE = (
    "Senior Backend Engineer (AI / LLM) · TypeScript / Node.js · Berlin / Remote · "
    "Baugewerbe / Construction"
)
SODA_2241 = (
    "Unser Kunde ist ein gründergeführtes Software-Unternehmen mit Büro in Berlin.\n\nBenefits\n"
    "• Remote-first mit Büro in Berlin: Innerhalb Deutschlands kannst du überall wohnen und bist "
    "etwa einmal im Monat vor Ort."
)
DEEPREC_2628 = "This AI Ops Engineer role is Hamburg or remote within Germany."
ALIGNERR_1101 = (
    "Alignerr is hiring ML engineers in Berlin to help train AI models.\n"
    "Location: Remote (Germany-based)"
)


# --- the place reader: one test per job -------------------------------------------------


@pytest.mark.parametrize(
    "location, title, text, url",
    [
        # English
        ("Remote (Germany)", FINDR_4162_TITLE, FINDR_4162, FINDR_4162_URL),  # 4162
        ("Remote", "Senior Data Scientist", SPORT_ALLIANCE_2202, None),  # 2202
        ("Germany (remote)", GRAFANA_3036_TITLE, GRAFANA_3036, GRAFANA_3036_URL),  # 3036
        ("Remote", SYNERA_1910_TITLE, SYNERA_1910, None),  # 1064 / 1910
        ("Remote", "AI Ops Engineer", DEEPREC_2628, None),  # 2628
        ("Remote", "Machine Learning Engineer", ALIGNERR_1101, None),  # 1101 and its copies
        # German
        (
            "Beliebiger Ort; Remote (Germany)",
            PROJEKT3T_2806_TITLE,
            PROJEKT3T_2806,
            PROJEKT3T_2806_URL,
        ),
        ("Remote (Germany)", "Sr FDE AI Engineer", ANACISION_951, None),  # 951
        ("Remote", "Lead AI Engineer (m/w/d) – Remote", MAIA_367, None),  # 367
    ],
)
def test_germany_only_remote_job_is_every_german_city_and_not_remote_eu(location, title, text, url):
    assert geo.places_of(location, title, text, url) == DE
    assert geo.place_of(location, title, text, url) == "Berlin"  # what `job.city` holds


def test_2241_filed_under_berlin_is_every_german_city():
    # LinkedIn's Berlin is kept among them: the job is remote-first, open anywhere in Germany.
    assert geo.places_of("Berlin", SODA_2241_TITLE, SODA_2241) == DE


def test_2628_filed_under_hamburg_is_every_german_city():
    assert geo.places_of("Hamburg", "AI Ops Engineer", DEEPREC_2628) == DE


def test_1101_alignerr_includes_berlin():
    assert "Berlin" in geo.places_of("Remote", "Machine Learning Engineer", ALIGNERR_1101)


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer - Remote (Germany)",  # 393
        "AI Engineer (m/w/d) – Remote Deutschland",  # 874
        "AI Engineer (m/w/d) – Deutschlandweit, remote",  # 799, 378
        "AI Engineer (Remote, Germany) - UK market",  # the UK is the market, not the hire
    ],
)
def test_a_title_tying_a_remote_job_to_germany_alone(title):
    assert geo.places_of("Remote", title, "Build agents.") == DE


def test_germany_only_job_named_under_london_by_its_text_is_only_german_cities():
    # "under no other place": a remote job whose posting ties it to Germany alone.
    text = "London HQ. This role is remote, but candidates must be based in Germany."
    assert geo.places_of("Remote", "AI Engineer", text) == DE


def test_active_places_keeps_all_four():
    assert geo.active_places("Remote", "AI Engineer", "100% remote within Germany.") == DE


# --- what stays as it was ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # Germany or another country: out of scope (ticket), read as before.
        "Fully remote. Residing in and legally permitted to work in Germany or the UK.",
        "Fully remote within Germany or Austria.",
        "100 % remote innerhalb Deutschlands oder Österreichs.",
        "Fully remote. You can work remotely within Germany or anywhere in the EU.",
        # Nothing restricts the hire to Germany.
        "Fully remote. Our customers are across Germany.",
        "Fully remote. We are a Germany-based company.",
        "Fully remote. Reisebereitschaft innerhalb Deutschlands.",
    ],
)
def test_wordings_that_are_not_germany_only_keep_remote_eu(text):
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


def test_dach_wide_remote_stays_remote_eu():
    assert geo.places_of(
        "Remote (DACH)", "Data Engineer - Bochum oder remote (DACH)", "Remote."
    ) == [R]


def test_an_eu_remote_title_is_not_germany_only():
    text = "Fully remote. You need to live in Germany."
    assert geo.places_of("Remote", "AI Engineer - Remote (EU)", text) == [R]


def test_adapter_filled_remote_germany_location_alone_is_not_germany_only():
    # arbeitnow and JSearch write "Remote (Germany)" from the board's country.
    assert geo.places_of("Remote (Germany)", "AI Engineer", "Fully remote.") == [R]


@pytest.mark.parametrize(
    "text",
    [
        # An office job's home-office benefit is not a remote job.
        "Hybrid. Mobiles Arbeiten innerhalb Deutschlands möglich.",
        "Mobiles Arbeiten innerhalb Deutschlands möglich. 2 Tage pro Woche im Büro.",
        "You can work from home within Germany two days a week; 3 days per week in the office.",
    ],
)
def test_office_job_under_a_german_city_keeps_its_city(text):
    assert geo.places_of("Munich", "ML Engineer", text) == ["Munich"]


XCEDE_2136 = (
    "• Location: Berlin, Munich, or Frankfurt (Hybrid / Up to 80% Remote within Germany)\n"
    "• Flexible Hybrid Culture: Modern office hubs in Germany's top tech cities."
)


def test_2136_hybrid_in_its_named_cities_keeps_exactly_those():
    title = "Forward Deployed Engineer | AI & Enterprise Solutions"
    named = ["Berlin", "Frankfurt", "Munich"]
    assert geo.places_of("Berlin; Frankfurt; Munich", title, XCEDE_2136) == named
    assert geo.places_of("Berlin", title, XCEDE_2136) == named


@pytest.mark.parametrize(
    "phrase",
    [
        "Up to 80% remote within Germany.",
        "Bis zu 60 % remote innerhalb Deutschlands.",
        "Hybrid, remote within Germany.",
    ],
)
def test_part_remote_within_germany_is_not_germany_only_remote(phrase):
    assert not geo.germany_only_remote("AI Engineer", phrase)
    assert geo.places_of("Hamburg", "AI Engineer", phrase) == ["Hamburg"]


@pytest.mark.parametrize(
    "phrase",
    [
        "Bis zu 100 % remote innerhalb Deutschlands.",
        "Dresden (hybrid) oder remote deutschlandweit.",  # 714
    ],
)
def test_full_remote_within_germany_beside_another_choice_still_counts(phrase):
    assert geo.germany_only_remote("AI Engineer", phrase)


def test_strong_remote_under_a_german_city_with_set_office_time_keeps_its_city():
    text = "100% remote within Germany. 2 days per week in the office."
    assert geo.places_of("Munich", "ML Engineer", text) == ["Munich"]


def test_germany_only_text_under_a_city_outside_germany_is_left_alone():
    text = "Remote within Germany, or in our London office."
    assert geo.places_of("London", "ML Engineer", text) == ["London"]


# --- the stored-job repair ----------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix498", "scripts/fix_places_hir498.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (id, title, text, url, location, places today)
JOBS = [
    (4162, FINDR_4162_TITLE, FINDR_4162, FINDR_4162_URL, "Remote (Germany)", [R]),
    (2806, PROJEKT3T_2806_TITLE, PROJEKT3T_2806, PROJEKT3T_2806_URL, "Remote (Germany)", [R]),
    (3036, GRAFANA_3036_TITLE, GRAFANA_3036, GRAFANA_3036_URL, "Germany (remote)", ["London", R]),
    (2241, SODA_2241_TITLE, SODA_2241, "https://de.linkedin.com/jobs/view/1", "Berlin", ["Berlin"]),
    (2628, "AI Ops Engineer", DEEPREC_2628, "https://x.io/2628", "Remote", ["Hamburg", R]),
]
BYSTANDERS = [
    (5000, "AI Engineer", "Remote across Europe.", "https://jobs.ashbyhq.com/a/1", "Remote", [R]),
    (5001, "ML Engineer", "Hybrid, 3 days in our office.", "https://x.io/2", "Munich", ["Munich"]),
    (
        5002,
        "AI Engineer",
        "Fully remote. Residing in and legally permitted to work in Germany or the UK.",
        "https://x.io/3",
        "Remote",
        [R],
    ),
]


def _places_of_job(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def _city(conn, job_id):
    return conn.execute("SELECT city FROM job WHERE id = ?", (job_id,)).fetchone()[0]


def _add_job(conn, job_id, title, text, url, location, places):
    row = {
        "id": job_id,
        "company": "C",
        "title": title,
        "location_raw": location,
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
        " VALUES (?, 'url', ?, ?, '2026-12-14', '2026-12-14')",
        (job_id, str(job_id), url),
    )
    for p in places:
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))


@pytest.fixture
def repaired(tmp_path):
    fix = _load_script()
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    for job in JOBS + BYSTANDERS:
        _add_job(c, *job)
    c.commit()
    return fix, c


def test_repair_dry_run_writes_nothing(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)
    assert lines[-1] == "5 jobs: 18 German cities added, 4 Remote (EU) places taken off"
    for job_id, *_, places in JOBS:
        assert _places_of_job(conn, job_id) == set(places)
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 0


@pytest.mark.parametrize("job_id", [4162, 2806, 2241, 2628])
def test_repair_lists_each_job_under_every_german_city_only(repaired, job_id):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert _places_of_job(conn, job_id) == set(DE)
    assert _city(conn, job_id) in DE


def test_repair_moves_city_off_remote_eu_and_records_it_removed(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert _city(conn, 4162) == "Berlin"
    assert _city(conn, 2628) == "Hamburg"  # already a German city: kept
    removed = {
        r[0] for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = 4162")
    }
    assert removed == {R}


def test_repair_lists_a_city_outside_germany_but_leaves_it(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=True)
    assert [line for line in lines if line.startswith("look:")] == [
        f"look: job 3036 {GRAFANA_3036_TITLE!r}: Germany-only remote, also under London;"
        " not changed"
    ]
    assert _places_of_job(conn, 3036) == set(DE) | {"London"}


def test_repair_leaves_other_jobs_alone(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert _places_of_job(conn, 5000) == {R}
    assert _places_of_job(conn, 5001) == {"Munich"}
    assert _places_of_job(conn, 5002) == {R}


def test_repair_re_adds_a_german_city_an_earlier_repair_took_off(repaired):
    fix, conn = repaired
    conn.execute("DELETE FROM job_place WHERE job_id = 2806")
    conn.execute("UPDATE job SET city = NULL WHERE id = 2806")
    conn.execute(
        "INSERT INTO job_place_removed (job_id, place, removed_at, reason)"
        " VALUES (2806, 'Berlin', '2026-12-05', 'search town')"
    )
    conn.commit()
    lines = fix.fix(conn, commit=True)
    assert "job 2806: re-added 'Berlin' place" in lines
    assert _places_of_job(conn, 2806) == set(DE)
    assert _city(conn, 2806) == "Berlin"
    assert not conn.execute("SELECT 1 FROM job_place_removed WHERE job_id = 2806").fetchone()


def test_repair_skips_a_job_with_a_link_the_reader_does_not_agree_with(repaired):
    fix, conn = repaired
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (4162, 'url', 'us', 'https://www.indeed.com/viewjob?jk=1', '2026-12-14',"
        " '2026-12-14')"
    )
    conn.commit()
    fix.fix(conn, commit=True)
    assert _places_of_job(conn, 4162) == {R}


def test_repair_never_removes_a_job(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == len(JOBS) + len(BYSTANDERS)


def test_repair_twice_changes_nothing_more(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    lines = fix.fix(conn, commit=True)
    assert lines[-1] == "0 jobs: 0 German cities added, 0 Remote (EU) places taken off"


def test_a_later_sighting_does_not_add_remote_eu_back(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    # An older reader's sighting would have said Remote (EU); the removed record holds.
    conn.execute("DELETE FROM job_place WHERE job_id = 4162 AND place = 'Berlin'")
    _add_places(
        conn,
        4162,
        Posting("url", "z", FINDR_4162_URL, "C", FINDR_4162_TITLE, "Remote (Germany)", FINDR_4162),
    )
    assert R not in _places_of_job(conn, 4162)
    assert "Berlin" in _places_of_job(conn, 4162)


def test_repair_reads_the_text_as_the_job_page_shows_it(repaired):
    # Some stored texts still hold web markup, which hides the wording (HIR-830).
    fix, conn = repaired
    title = "Senior Data Scientist"
    markup = (
        "<p>We offer:</p><ul><li>100% mobile work within&nbsp;<strong>Germany</strong></li>"
        "<li>30 days of vacation</li></ul>"
    )
    assert geo.places_of("Remote", title, markup) == [R]
    _add_job(conn, 2202, title, markup, "https://x.io/2202", "Remote", [R])
    conn.commit()
    fix.fix(conn, commit=True)
    assert _places_of_job(conn, 2202) == set(DE)
    # The stored text itself is left as it was.
    stored = conn.execute("SELECT description_text FROM job WHERE id = 2202").fetchone()[0]
    assert stored == markup


# Office jobs that name all four cities: the reader gives the four German cities, but nothing
# says the job is open only to people living in Germany. (id, title, text, url, location, places)
FOUR_CITY_OFFICE_JOBS = [
    (
        268,
        "AI Engineer AI-Driven Software QA and Test Automation",
        "Stellenbezeichnung: AI Engineer for AI-Driven Software QA and Test Automation "
        "Einstiegsmöglichkeiten ab Q2 2026 an einem unserer Standorte: Bonn, Frankfurt, Hamburg, "
        "München (hybrid)Hast Du Lust, die Schnittstelle zwischen Künstlicher Intelligenz und "
        "Softwarequalität zu erkunden?",
        "https://www.learn4good.com/jobs/berlin/deutschland/software_entwicklung/5560881020/g/",
        "Berlin",
        ["Hamburg", "Frankfurt", "Munich"],
    ),
    (
        1058,
        "Senior AI Engineer & Consultant – Agentic Product Development (w|m|d)",
        "Standort(e): Berlin, Frankfurt a.M., Hamburg, Karlsruhe, Köln, Mannheim, München, "
        "Nürnberg, Stuttgart\nArt: Festanstellung, Vollzeit, Teilzeit und mobiles Arbeiten\n"
        "An einem unserer 9 kundennahen Standorte in Deutschland bist du Teil einer "
        "herstellerunabhängigen Technologie- und Unternehmensberatung.\n- Mobiles Arbeiten",
        "https://www.arbeitsagentur.de/jobsuche/jobdetail/15835-00090300614001-S",
        "Berlin",
        [*DE, R],
    ),
]


@pytest.mark.parametrize("job", FOUR_CITY_OFFICE_JOBS, ids=["268", "1058"])
def test_repair_leaves_an_office_job_that_names_all_four_cities(repaired, job):
    fix, conn = repaired
    job_id, title, text, url, location, places = job
    assert geo.places_of(location, title, text, url) == DE  # what the repair used to go by alone
    _add_job(conn, *job)
    if job_id == 268:  # Berlin, the board's search town, was taken off before
        conn.execute(
            "INSERT INTO job_place_removed (job_id, place, removed_at, reason)"
            " VALUES (268, 'Berlin', '2026-12-05', 'search town')"
        )
    conn.commit()
    removed = conn.execute("SELECT job_id, place FROM job_place_removed").fetchall()
    city = _city(conn, job_id)
    lines = fix.fix(conn, commit=True)
    assert not any(f"job {job_id}" in line for line in lines)
    assert _places_of_job(conn, job_id) == set(places)
    assert _city(conn, job_id) == city
    after = conn.execute(
        "SELECT job_id, place FROM job_place_removed WHERE job_id = ?", (job_id,)
    ).fetchall()
    assert [tuple(r) for r in after] == [tuple(r) for r in removed if r[0] == job_id]
