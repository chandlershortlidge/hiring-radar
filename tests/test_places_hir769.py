"""HIR-769: US-only remote contract jobs (Monster, CareerBuilder) and a Helsing office job
shown as Remote (EU); a "Hamburg or remote within Germany" job missing Hamburg; an AWS job
missing the cities of its Amazon-style pay lines. Found in the 11 Dec 2026 audit.

One test per job the ticket named, with each posting's own wording cut to the lines that
decide its place and its real link. The repair tests run the stored-job fix on a scratch
database.
"""

import importlib.util

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

R = geo.REMOTE_EU

LRS_3882_URL = (
    "https://www.monster.com/job-openings/software-developer-ai-remote-san-jose-ca--"
    "a0d832ae-0de3-4151-966f-f056c1916b2b"
)
LRS_3882 = (
    "Codeworks, an LRS company, is seeking a Software Developer AI for a contract position. "
    "This position offers the opportunity to work on multiple AI initiatives while "
    "collaborating with cross-functional teams in a fully remote environment.\n\n"
    "The base range for this contract position is $65.00 - $75.00 per hour, depending on "
    "experience. The range displayed reflects the minimum and maximum target for new hires of "
    "this position across all U.S. locations. Individual pay is determined by work location "
    "and additional job-related factors.\n\nRemote\n\nSkills:\nMicrosoft .NET, PostgreSQL"
)
LRS_3878_URL = (
    "https://www.monster.com/job-openings/ai-developer-remote-chicago-il--"
    "b423bad7-835c-4f9d-bc8f-263d41e32a40"
)
LRS_3878 = (
    "LRS Consulting Services is seeking (2) AI Developers for a 6-month contract to hire "
    "opportunity with our client in Central Illinois!\n\n"
    "Expert Candidate must be able to effectively communicate in English (written & verbal)\n\n"
    "Candidate must have permanent authorization to work in the USA for any employer\n\n"
    "The base range for this contract position is $40 - $70 per hour, depending on experience."
    "\n\nRemote"
)
SYNERGISTIC_3881_URL = (
    "https://www.careerbuilder.com/job-details/junior-software-engineer-spring-boot-junior-ai-"
    "engineer-remote-san-jose-ca--cace8818-8fb4-4098-9ea0-ed643cbe6eaa"
)
SYNERGISTIC_3881 = (
    "Since 2010, we've helped thousands of candidates land full-time jobs at tech leaders like "
    "Google, Apple, PayPal, Visa, Western Union, Wells Fargo and hundreds more with Job offers "
    "of $95k to $154k.\n\nRemote\n\nSynergisticIT\n\nSynergisticIT is a California-based "
    "technology company specializing in software development solutions."
)
HELSING_3905_URL = (
    "https://de.linkedin.com/jobs/view/ai-research-engineer-gpu-simulation-at-helsing-4454637128"
)
HELSING_3905 = (
    "What we offer\n\n• Competitive salary and VSOP options\n"
    "• Relocation support: up to €2,500 and 4 weeks temporary accommodation\n"
    "• Enhanced parental leave: 22 weeks fully paid for primary caregivers & 6 weeks for "
    "secondary caregivers\n"
    "• Family support: 5 days of paid family emergency leave, 100% remote work option during "
    "pregnancy and phased return to work\n\n"
    "These are the core benefits across all locations, there may be additional benefits in "
    "certain locations."
)
DEEPREC_2628 = (
    "AI Ops Engineer\n\nHamburg or remote within Germany | Permanent\n\n"
    "If you've run chatbots and LLM-based agents in production, read on.\n\n"
    "30 days' holiday, flexible hours, a free on-site gym in Hamburg and a learning budget."
)
AWS_3827 = (
    "Starting Day 1 of employment, Amazon offers EAP, Mental Health Support, Medical Advice "
    "Line, 401(k) matching.\n\n"
    "Boston, MA, USA - 129,000.00 USD Annually\n\n"
    "East Palo Alto, CA, USA - 148,400.00 USD Annually\n\n"
    "New York City, NY, USA - 141,900.00 USD Annually\n\n"
    "Seattle, WA, USA - 129,000.00 USD Annually\n\n"
    "Company - Amazon.com Services LLC"
)
AWS_3827_TITLE = "Forward Deployed Engineer, AWS SDE Early Career (US) 2027"

# --- the place reader: one test per job ---------------------------------------------------


@pytest.mark.parametrize("loc", ["Remote", None])
def test_3882_monster_contract_across_all_us_locations_has_no_place(loc):
    assert geo.places_of(loc, "Software Developer AI", LRS_3882, LRS_3882_URL) == []
    # The text alone ties it to the US, whatever the link.
    assert geo.text_ties_to_non_eu("Software Developer AI", LRS_3882) is True


@pytest.mark.parametrize("loc", ["Remote", None])
def test_3878_monster_authorization_to_work_in_the_usa_has_no_place(loc):
    assert geo.places_of(loc, "AI Developer - Remote", LRS_3878, LRS_3878_URL) == []
    assert geo.is_remote_eu("Remote", "AI Developer - Remote", LRS_3878) is False


def test_3881_careerbuilder_us_site_has_no_place():
    title = "Junior Software Engineer (Spring Boot)/Junior AI Engineer – Remote"
    assert geo.places_of("Remote", title, SYNERGISTIC_3881, SYNERGISTIC_3881_URL) == []
    assert geo.link_us(SYNERGISTIC_3881_URL) is True


@pytest.mark.parametrize("loc", ["Remote", None])
def test_3905_helsing_remote_only_during_pregnancy_is_not_remote_eu(loc):
    title = "AI Research Engineer - GPU Simulation"
    assert geo.places_of(loc, title, HELSING_3905, HELSING_3905_URL) == []
    assert geo.remote_only_as_benefit(HELSING_3905) is True


def test_2628_hamburg_or_remote_within_germany_is_every_german_city():
    # HIR-769 put it under Hamburg; HIR-498 lists a Germany-only remote job under every
    # German city, Hamburg among them.
    assert geo.places_of("Remote", "AI Ops Engineer", DEEPREC_2628) == list(geo.GERMAN_CITIES)


def test_3827_amazon_pay_lines_add_boston_and_seattle():
    assert geo.pay_line_cities(AWS_3827) == ["New York", "Boston", "Seattle"]
    assert geo.places_of("New York, NY", AWS_3827_TITLE, AWS_3827) == [
        "New York",
        "Boston",
        "Seattle",
    ]


# --- what must not change -----------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "We are a 100% remote team across Europe.",
        "Fully remote across the EU. 100% remote work, any time zone from Lisbon to Warsaw.",
        "100% remote within Europe. Benefits: 100% remote work option during pregnancy too.",
    ],
)
def test_a_remote_across_europe_posting_with_100_percent_remote_keeps_remote_eu(text):
    assert geo.places_of("Remote", "AI Engineer", text) == [R]
    assert geo.places_of(None, "AI Engineer", text) == [R]


def test_a_remote_title_beside_a_pregnancy_benefit_stays_remote():
    text = "Benefits: 100% remote work option during pregnancy."
    assert geo.places_of("Remote", "AI Engineer - Remote", text) == [R]


@pytest.mark.parametrize(
    "url",
    [
        "https://www.monster.de/stellenangebote/ai-engineer-remote--1234",
        "https://www.monster.co.uk/job-openings/ai-engineer-remote--1234",
        "https://www.careerbuilder.de/job-details/ai-engineer--1234",
    ],
)
def test_monster_and_careerbuilder_outside_the_us_are_not_us_sites(url):
    assert geo.link_us(url) is False
    assert geo.places_of("Remote", "AI Engineer", "Remote across Europe.", url) == [R]


@pytest.mark.parametrize(
    "text",
    [
        "Applicants must be authorized to work in the EU. Remote across Europe.",
        "Our offices span all U.S. and European locations; this role is remote across Europe.",
    ],
)
def test_us_wording_that_does_not_tie_the_job_keeps_remote_eu(text):
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


def test_germany_only_remote_without_a_city_is_every_german_city():
    # The separate decision this test waited for (HIR-498): every German city, not Remote (EU).
    text = "100% remote within Germany."
    assert geo.places_of("Remote", "AI Engineer", text) == list(geo.GERMAN_CITIES)


def test_east_palo_alto_pay_line_is_not_san_jose():
    assert geo.pay_line_cities("East Palo Alto, CA, USA - 148,400.00 USD Annually") == []


def test_a_company_list_of_offices_is_not_city_or_remote():
    text = "We have offices in Berlin, London and Hamburg. Remote across Europe."
    assert geo.named_cities("AI Engineer", text) == []


# --- the stored-job repair ----------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix769", "scripts/fix_places_hir769.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (id, title, text, url, places today)
JOBS = [
    (3882, "Software Developer AI", LRS_3882, LRS_3882_URL, [R]),
    (3878, "AI Developer - Remote", LRS_3878, LRS_3878_URL, [R]),
    (
        3881,
        "Junior Software Engineer (Spring Boot)/Junior AI Engineer – Remote",
        SYNERGISTIC_3881,
        SYNERGISTIC_3881_URL,
        [R],
    ),
    (3905, "AI Research Engineer - GPU Simulation", HELSING_3905, HELSING_3905_URL, [R]),
    (
        2628,
        "AI Ops Engineer",
        DEEPREC_2628,
        "https://www.deeprec.ai/jobs/ai-ops-engineer-129630",
        [R],
    ),
    (3827, AWS_3827_TITLE, AWS_3827, "https://www.linkedin.com/jobs/view/4500615412", ["New York"]),
]
AFTER = {
    3882: set(),
    3878: set(),
    3881: set(),
    3905: set(),
    2628: {"Hamburg"},
    3827: {"New York", "Boston", "Seattle"},
}


def _places_of_job(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def _add_job(conn, job_id, title, text, url, places):
    row = {
        "id": job_id,
        "company": "C",
        "title": title,
        "location_raw": "Remote" if R in places else places[0],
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
        " VALUES (?, 'url', ?, ?, '2026-12-10', '2026-12-10')",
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
    assert lines[-1] == "3 places added, 5 places taken off"
    assert all(_places_of_job(conn, j[0]) == set(j[4]) for j in JOBS)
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
    assert removed == set(job[4]) - after


def test_repair_gives_the_evidence_on_every_line(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)[:-1]
    assert len(lines) == 8
    assert all(" — link:" in line or " — text:" in line for line in lines)


def test_repair_skips_a_job_today_s_reader_does_not_agree_with(repaired):
    fix, conn = repaired
    conn.execute("UPDATE job SET description_text = 'Remote across Europe.' WHERE id = 3905")
    conn.execute("UPDATE job SET description_text = 'Remote across Europe.' WHERE id = 2628")
    conn.commit()
    lines = fix.fix(conn, commit=True)
    assert "job 3905: skipped, today's reader does not agree" in lines
    assert "job 2628: skipped, today's reader does not agree" in lines
    assert _places_of_job(conn, 3905) == {R}
    assert _places_of_job(conn, 2628) == {R}


def test_repair_never_removes_a_job(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == len(JOBS)


def test_repair_twice_changes_nothing_more(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert fix.fix(conn, commit=True) == ["0 places added, 0 places taken off"]


def test_a_later_sighting_does_not_add_remote_eu_back(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    _add_places(conn, 3905, Posting("lever", "z", "u", "Helsing", "t", "Remote", R))
    assert R not in _places_of_job(conn, 3905)


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir769.py") is None
