"""US-only postings stop falling back to Remote (EU), and land in their US city when they
name one (HIR-647). One test per job the 5 Dec audit found, with the posting's own words."""

import importlib.util
from pathlib import Path

import pytest

from app import db, geo
from app.geo import REMOTE_EU

_spec = importlib.util.spec_from_file_location(
    "untag_non_eu_remote", Path(__file__).parent.parent / "scripts" / "untag_non_eu_remote.py"
)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

# The locations these feeds store for a remote posting with no country: a bare "Remote", and
# the "Remote (Germany)" a German search writes for one (jsearch, country "de").
REMOTE_LOCATIONS = ["Remote", "Remote (Germany)"]

MOTUS_3294 = (
    "Where required by law, Motus provides a reasonable range of compensation for specific "
    "roles. The pay range for this role is $175,000 - $200,000. This position is eligible for "
    "company benefits including medical, dental, and vision insurance, participation in a "
    "401k program with company match, and additional voluntary benefits.\n• Motus-Fidelity "
    "401K Plan\n#LI-REMOTE"
)
NETFLIX_3286 = (
    "The range for this role is $500,000.00 - $860,000.00. This compensation range will vary "
    "based on location.\n\nNetflix provides comprehensive benefits including Health Plans, a "
    "401(k) Retirement Plan with employer match, Stock Option Program."
)
SKADDEN_3253 = (
    "We are seeking a AI Engineer, Knowledge Systems to join our Firm. This position will be "
    "based in our White Plains office or New York office (hybrid). Position Summary: ... "
    "Comprehensive health care (medical, dental, vision), savings plan/401(k) and voluntary "
    "benefits."
)
PLAID_3263 = (
    "Plaid# Staff Machine Learning Engineer (Research Scientist) - DFAI$249k–368k "
    "Remote-friendly Remote United StatesAT A GLANCEStaff ML Engineer leading end-to-end "
    "foundation model development\n\nPlaid's network covers 12,000 financial institutions "
    "across the US, Canada, UK and Europe."
)
TECHNIPROS_3269 = (
    "Job Title: Generative AI Engineer\nLocation: Austin, TX, Houston, TX, San Antonio, TX, "
    "Dallas, TX.\nContract: 12+ Months\nLooking for W2 candidates. No C2C\n"
)
TECHNIPROS_3172 = (
    "Job Role: AI/ML Engineer\nLocation: Chicago, IL, Minneapolis, MN, Detroit, MI, Madison, "
    "WI, Columbus, OH\nContact: 12+ Months\nLooking for W2 candidates. No C2C\n"
)
EY_3282 = (
    "https://www.jobleads.com/us/job/client-facing-ai-engineer-manager-scalable-ml-genai"
    "--seattle--e582ec073a1a08bfa15991372056d2865"
)
CLOUDBIGD_3291 = (
    "https://www.jobleads.com/us/job/gen-ai-engineer-embedded-ai-solution-architect-remote"
    "--chicago--e015c236cd15b2abfcae75b34caa3cbbb"
)


@pytest.mark.parametrize("location", REMOTE_LOCATIONS)
def test_3294_motus_401k_is_not_remote_eu(location):
    assert geo.places_of(location, "AI & Automation Engineer, Revenue Operations", MOTUS_3294) == []


@pytest.mark.parametrize("location", REMOTE_LOCATIONS)
def test_3286_netflix_401k_is_not_remote_eu(location):
    assert geo.places_of(location, "AI Software Engineer 5", NETFLIX_3286) == []


@pytest.mark.parametrize("location", REMOTE_LOCATIONS)
def test_3253_skadden_new_york_office_is_new_york(location):
    assert geo.places_of(location, "AI Engineer, Knowledge Systems", SKADDEN_3253) == ["New York"]


@pytest.mark.parametrize("location", REMOTE_LOCATIONS)
def test_3263_plaid_remote_united_states_is_not_remote_eu(location):
    title = "Staff Machine Learning Engineer (Research Scientist)"
    assert geo.places_of(location, title, PLAID_3263) == []


@pytest.mark.parametrize("location", REMOTE_LOCATIONS)
def test_3269_technipros_w2_austin_is_austin(location):
    title = "Gen AI Engineer - Austin, TX, Houston, TX, San Antonio"
    assert geo.places_of(location, title, TECHNIPROS_3269) == ["Austin"]


@pytest.mark.parametrize("location", REMOTE_LOCATIONS)
def test_3172_technipros_w2_chicago_is_chicago(location):
    title = "AI/ML Engineer - Chicago, IL, Minneapolis, MN, Detroit, MI, Madison, WI, Columbus, OH."
    assert geo.places_of(location, title, TECHNIPROS_3172) == ["Chicago"]


@pytest.mark.parametrize("location", REMOTE_LOCATIONS)
def test_3282_ey_jobleads_us_seattle_link_is_seattle(location):
    text = "EY seeks a Forward Deployed Engineer Manager to lead AI initiatives for clients."
    title = "Client-Facing AI Engineer Manager — Scalable ML/GenAI"
    assert geo.places_of(location, title, text, EY_3282) == ["Seattle"]
    assert geo.places_of(location, title, text) == [REMOTE_EU]  # the link is what decides


@pytest.mark.parametrize("location", REMOTE_LOCATIONS)
def test_3291_cloudbigd_jobleads_remote_chicago_link_is_chicago(location):
    text = "CloudBigD seeks a GenAI Forward Deployed Engineer to bridge frontier AI products."
    title = "Gen AI Engineer: Embedded AI Solution Architect"
    assert geo.places_of(location, title, text, CLOUDBIGD_3291) == ["Chicago"]


def test_a_jobleads_us_link_with_no_tracked_town_is_no_place():
    url = "https://www.jobleads.com/us/job/ai-engineer--omaha--e0123456789abcdef"
    assert geo.places_of("Remote", "AI Engineer", "Build agents.", url) == []


def test_a_jobleads_germany_link_keeps_remote_eu():
    url = "https://www.jobleads.com/de/job/ai-engineer-remote--geldern--e0123456789abcdef"
    assert geo.places_of("Remote (Germany)", "AI Engineer", "Build agents.", url) == [REMOTE_EU]


# Worldwide remote, kept in Remote (EU) (the ticket's "not errors").
DUCKDUCKGO_3318 = (
    "Hi, we're DuckDuckGo, the online protection company and remote-first team of 400+.\n"
    "Compensation\n\n-\nUnited States: $239,033 USD\n\n-\nUnited Kingdom: £167,433 GBP\n\n-\n"
    "All other regions*: €195,750 EUR\n\nEligibility for company-sponsored health benefits is "
    "limited to team members based in the United States.\n\nFind Jobs in Germany on Arbeitnow"
)
CLICKHOUSE_968 = (
    "Flexible work environment - Click House is a globally distributed company and "
    "remote-friendly. We currently operate in over 25 countries. Time off - Flexible time off "
    "in the US, generous entitlement in other countries. A USD $500 Home office setup."
)
KAKE_967 = (
    "Kake is a remote-first company and a people-first global community of senior engineers.\n"
    "• US Timezone Overlap: 5h–6h daily PST\n• 💰 Competitive Pay in USD: Work globally, get "
    "paid globally.\n• 🌎 Fully Remote: Simply put, we trust you."
)


@pytest.mark.parametrize(
    "title, text",
    [
        ("Staff Data Scientist", DUCKDUCKGO_3318),
        ("Senior Software Engineer; Backend; AI/ML", CLICKHOUSE_968),
        ("Senior AI/LLM Engineer (Python) - Remote", KAKE_967),
    ],
    ids=["3318", "968", "967"],
)
def test_3318_968_967_worldwide_remote_keep_remote_eu(title, text):
    assert geo.places_of("Remote (Germany)", title, text) == [REMOTE_EU]


def test_401k_beside_a_europe_mention_keeps_remote_eu():
    text = "Remote across Europe. US employees get a 401(k) match."
    assert geo.places_of("Remote", "AI Engineer", text) == [REMOTE_EU]


def test_a_w2_word_that_is_not_the_tax_status_keeps_remote_eu():
    text = "Fully remote. You will tune the W2 kernel of our compiler."
    assert geo.places_of("Remote", "AI Engineer", text) == [REMOTE_EU]


def test_a_company_name_before_the_role_names_no_city():
    assert geo.places_of("Remote", "Boston Dynamics ML Engineer", "Fully remote.") == [REMOTE_EU]


def test_a_city_in_the_location_still_wins():
    # The job is not read as remote. Since HIR-650 a location city the posting never names
    # (Berlin here) gives way to the posting's own "Location:" line and title (Chicago).
    assert geo.places_of("Berlin", "AI Engineer - Chicago", TECHNIPROS_3172) == ["Chicago"]
    # A posting that also names the location's city keeps it beside its own (HIR-652).
    text = TECHNIPROS_3172 + "Team based in Berlin.\n"
    assert geo.places_of("Berlin", "AI Engineer - Chicago", text) == ["Berlin", "Chicago"]


# The stored-job cleanup.


def _add_job(conn, title, text, location="Remote (Germany)", url=None, places=(REMOTE_EU,)):
    job = conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text, "
        "first_seen, last_seen) VALUES ('Acme', ?, ?, ?, ?, ?, '2026-12-04', '2026-12-04')",
        (title, title.lower(), places[0], location, text),
    ).lastrowid
    for p in places[1:]:
        conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (job, p))
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen) "
        "VALUES (?, 'jsearch', ?, ?, '2026-12-04', '2026-12-04')",
        (job, f"sid-{job}", url),
    )
    conn.commit()
    return job


def _places(conn, job):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job,))}


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def test_cleanup_moves_the_audit_jobs_out_of_remote_eu(conn):
    jobs = {
        3294: _add_job(conn, "AI & Automation Engineer", MOTUS_3294),
        3286: _add_job(conn, "AI Software Engineer 5", NETFLIX_3286),
        3253: _add_job(conn, "AI Engineer, Knowledge Systems", SKADDEN_3253),
        3263: _add_job(conn, "Staff ML Engineer", PLAID_3263),
        3269: _add_job(conn, "Gen AI Engineer - Austin, TX, Houston, TX", TECHNIPROS_3269),
        3282: _add_job(conn, "Client-Facing AI Engineer Manager", "EY seeks.", url=EY_3282),
        3291: _add_job(conn, "Gen AI Engineer", "CloudBigD seeks.", url=CLOUDBIGD_3291),
        3172: _add_job(conn, "AI/ML Engineer - Chicago, IL", TECHNIPROS_3172),
    }
    kept = _add_job(conn, "Staff Data Scientist", DUCKDUCKGO_3318)

    result = script.untag(conn, commit=True)

    assert {c["id"] for c in result["fixed"]} == set(jobs.values()) and result["look"] == []
    expected = {
        3294: set(),
        3286: set(),
        3253: {"New York"},
        3263: set(),
        3269: {"Austin"},
        3282: {"Seattle"},
        3291: {"Chicago"},
        3172: {"Chicago"},
    }
    assert {k: _places(conn, j) for k, j in jobs.items()} == expected
    assert _places(conn, kept) == {REMOTE_EU}
    assert script.untag(conn, commit=True) == {"fixed": [], "look": []}


def test_cleanup_1842_together_ai_is_san_francisco_only(conn):
    """Its "US base salary range" alone is not a rule (dollar pay is not evidence), so the
    job is named by hand, as the ticket does."""
    text = "The US base salary range for this full-time position is: $270,000 - $300,000 OTE."
    job = _add_job(
        conn,
        "Forward Deployed Engineer, Applied AI",
        text,
        location="San Francisco",
        places=("San Francisco", REMOTE_EU),
    )

    script.untag(conn, commit=True, ids=[job])

    assert _places(conn, job) == {"San Francisco"}


def test_ingest_stores_3291_under_chicago_from_its_link(conn):
    """HIR-667: jobleads.com is now refused at ingest; `geo.places_of` still resolves the link
    in `test_3291_cloudbigd_jobleads_remote_chicago_link_is_chicago` above."""
    from app.ingest import ingest_one
    from app.sources import Posting

    p = Posting(
        "jsearch",
        "sid-3291",
        CLOUDBIGD_3291,
        "CloudBigD",
        "Gen AI Engineer: Embedded AI Solution Architect",
        "Remote (Germany)",
        "CloudBigD seeks a GenAI Forward Deployed Engineer to bridge frontier AI products "
        "and production-grade reality within customer environments. " * 5,
    )

    stored = ingest_one(conn, p, when="2026-12-04T00:00:00Z")

    assert stored.kind == "skipped_blocked"
    assert stored.job_id is None


# The 6 Dec dry run (repair run 47637315508) also listed jobs it should not have. JobLeads'
# European sites name the town of the search, not of the job, so only the US site's town is
# read; and a job whose stored location already names its city is not this cleanup's.
PROJEKT3T_2806_URL = (
    "https://www.jobleads.com/de/job/senior-conversational-ai-engineer-gn-voice-chat-agents"
    "--berlin--e8bb6f765d5c0b726b55836758e77cb57"
)
PROJEKT3T_2806 = (
    "100 % remote innerhalb von Deutschland möglich\n\nFür unseren Mandanten, einen der großen "
    "Finanzdienstleister in Deutschland, suchen wir einen Senior Conversational AI Engineer.\n"
    "• Bis zu 100 % remote, Teamtreffen nach Absprache."
)
FIONEER_322_URL = (
    "https://www.jobleads.com/de/job/ai-engineer-for-banking-solutions"
    "--berlin--edc5c00f46271ed9fe12ebc28b1a985ab"
)
FIONEER_322 = (
    "At SAP Fioneer, innovation drives everything we do. Global collaboration - Work with "
    "colleagues and clients across continents Flexibility - Remote-first with occasional travel."
)
# Alignerr's 411 and 1101 are not public, so their text was not read; their AI-trainer remote
# contracts reach us through JobLeads' German site, filed under the search's town.
ALIGNERR_1101_URL = (
    "https://www.jobleads.com/de/job/software-engineer-machine-learning-ai-training"
    "--berlin--e0123456789abcdef0123456789abcdef0"
)
EIGHTBIT_1177 = (
    "• Location: Remote\n• Start: from 01.01.2027\n• Remote share: almost complete\n"
    "Project details\n• Start: 2027-01\n• Remote: remote\n• Location: Berlin, Deutschland, DE\n"
)
LOOPFORGE_998 = "Founding engineer: AI that reads mechanical designs (Berlin / remote EU):\n"


def test_2806_projekt3t_jobleads_germany_town_is_not_berlin_alone():
    # JobLeads' Berlin is the search's town (HIR-647); the posting is "100 % remote innerhalb
    # von Deutschland", so since HIR-498 it is every German city, not Remote (EU).
    title = "Senior Conversational AI Engineer (gn) - Voice & Chat Agents"
    location = "Beliebiger Ort   •  über JobLeads; Remote (Germany)"
    assert geo.places_of(location, title, PROJEKT3T_2806, PROJEKT3T_2806_URL) == list(
        geo.GERMAN_CITIES
    )


def test_322_sap_fioneer_jobleads_germany_town_is_not_berlin():
    location = "Beliebiger Ort   •  über JobLeads; Remote"
    title = "AI engineer for banking solutions"
    assert geo.places_of(location, title, FIONEER_322, FIONEER_322_URL) == [REMOTE_EU]


def test_1101_alignerr_jobleads_germany_town_is_not_berlin():
    location = "Beliebiger Ort   •  über JobLeads; Remote (Germany)"
    title = "Software Engineer – Machine Learning (AI Training)"
    text = "Remote contract. Help train AI models by reviewing code."
    assert geo.places_of(location, title, text, ALIGNERR_1101_URL) == [REMOTE_EU]


def test_1177_eightbit_location_line_berlin_is_berlin():
    """Kept on purpose: the posting's own "Location: Berlin, Deutschland, DE" line names the
    place of work beside "Location: Remote", and "Berlin or remote" is Berlin."""
    location = "Beliebiger Ort   •  über 9am | Freelancer; Remote (Germany)"
    title = "Senior Test Engineer - AI Process Automation"
    assert geo.places_of(location, title, EIGHTBIT_1177) == ["Berlin"]


def test_cleanup_leaves_the_jobleads_germany_jobs_alone(conn):
    jobs = [
        _add_job(conn, "Senior Conversational AI Engineer", PROJEKT3T_2806, url=PROJEKT3T_2806_URL),
        _add_job(
            conn,
            "AI engineer for banking solutions",
            FIONEER_322,
            location="Beliebiger Ort   •  über JobLeads; Remote",
            url=FIONEER_322_URL,
        ),
        _add_job(
            conn,
            "Software Engineer (AI Training) — Remote Contract",
            "Remote contract. Help train AI models by reviewing code.",
            location="Beliebiger Ort   •  über LinkedIn; Remote",
            url=ALIGNERR_1101_URL,
        ),
    ]

    result = script.untag(conn, commit=True)

    assert result == {"fixed": [], "look": []}
    assert all(_places(conn, j) == {REMOTE_EU} for j in jobs)


def test_cleanup_998_loopforgelab_located_in_berlin_is_not_touched(conn):
    """Its stored location is "Berlin", so today's rule gives Berlin by the location; its
    Remote (EU) place came from another sighting and is not this cleanup's to remove."""
    job = _add_job(
        conn,
        "Founding engineer, AI on CAD geometry (co-founder equity)",
        LOOPFORGE_998,
        location="Berlin",
        url=PROJEKT3T_2806_URL,
        places=("Berlin", REMOTE_EU),
    )

    assert script.untag(conn, commit=True) == {"fixed": [], "look": []}
    assert _places(conn, job) == {"Berlin", REMOTE_EU}


def test_cleanup_1177_eightbit_moves_to_berlin(conn):
    job = _add_job(
        conn,
        "Senior Test Engineer - AI Process Automation",
        EIGHTBIT_1177,
        location="Beliebiger Ort   •  über 9am | Freelancer; Remote (Germany)",
    )

    result = script.untag(conn, commit=True)

    assert [(c["id"], c["why"], c["city_after"]) for c in result["fixed"]] == [
        (job, script.NAMED, "Berlin")
    ]
    assert _places(conn, job) == {"Berlin"}
