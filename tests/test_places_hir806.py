"""HIR-806: a remote job's Vaia search town, and a worldwide-remote job's city, that the
posting never names are not the job's place."""

import pytest

from app import geo
from app.sources import jsearch

R = geo.REMOTE_EU

NUBEERO = (
    "Senior Staff Machine Learning Engineer, Post Training via Greenhouse | Location: Remote | "
    "Employment Type: Full Time | Location Type: Remote | Department: Software Engineering | "
    "Compensation: Not disclosed About the role Airbnb was born in 2007 when two hosts welcomed "
    "three guests to their San Francisco home."
)
NUBEERO_TITLE = (
    "A Senior Staff Machine Learning Engineer, Post Training Airbnb via Greenhouse Remote - USA "
    "Software"
)
NUBEERO_URL = (
    "https://talents.vaia.com/companies/nubeero-limited/new-york/a-senior-staff-machine-"
    "learning-engineer-post-training-airbnb-via-greenhouse-remote-usa-software-279796007/"
)
PRAXIS = (
    "Paylocity is seeking a Manager of Machine Learning Engineering to lead a talented team. "
    "The role requires 5+ years in AI/ML, 2+ years in people leadership, and hands-on Python "
    "with AWS. This remote position offers strong compensation and bonus potential within the "
    "Paylocity ecosystem."
)
PRAXIS_TITLE = "ML Engineering Manager — AI Platform Lead"
PRAXIS_URL = (
    "https://talents.vaia.com/companies/praxis-inc/new-york/remote-ml-engineering-manager-ai-"
    "platform-lead-279882973/"
)
MCGRAW = (
    "McGraw Hill is seeking a Lead Engineer to help build digital learning products. The "
    "position is fully remote for applicants authorized to work in the United States, with an "
    "annual base pay range of $140,000–$176,000 and a potential annual bonus."
)
MCGRAW_TITLE = "Lead Engineer, AI-Powered Learning Products"
MCGRAW_URL = (
    "https://talents.vaia.com/companies/mcgraw-hill/chicago/remote-lead-engineer-ai-powered-"
    "learning-products-279845388/"
)
WILLWERK = (
    "Wil jij bouwen aan de AI-modellen die tekst en beeld slim samenbrengen?\n\n"
    "Arbeidsvoorwaarden\n- Vast contract\n- Salaris in overleg\n"
    "- 100% remote werken, wereldwijd\n- Een werkplek in een internationaal team vol talent"
)
WILLWERK_TITLE = "AI Research Engineer (Multi-Modal & Vision)"
WILLWERK_URL = (
    "https://www.willwerk.nl/vacatures/word-ai-research-engineer-multi-modal-vision-in-"
    "amsterdam-f12c15"
)
TEKFORTUNE = (
    "Tekfortune Inc. in the United States is hiring a Generative AI Engineer.\n\nThe role "
    "supports remote or hybrid work in the PST zone, offers a $45 per hour rate, and requires "
    "USC status."
)
TEK_TITLE = "GenAI Engineer - Remote (PST) AI App Prototyping"
TEK_URL = (
    "https://talents.vaia.com/companies/tekfortune-inc/san-jose/"
    "genai-engineer-remote-pst-ai-app-prototyping-267377331/"
)

LOCATIONS = ["New York", "New York, NY", "New York; Remote (US)", "New York, NY, United States"]


@pytest.mark.parametrize("location", LOCATIONS)
@pytest.mark.parametrize(
    "title, text, url",
    [(NUBEERO_TITLE, NUBEERO, NUBEERO_URL), (PRAXIS_TITLE, PRAXIS, PRAXIS_URL)],
)
def test_4117_4118_vaia_new_york_is_the_search_town(title, text, url, location):
    assert "New York" not in geo.places_of(location, title, text, url)


@pytest.mark.parametrize("location", ["Chicago", "Chicago, IL", "Chicago; Remote (US)"])
def test_4144_vaia_chicago_is_the_search_town(location):
    places = geo.places_of(location, MCGRAW_TITLE, MCGRAW, MCGRAW_URL)
    assert "Chicago" not in places
    assert R not in places  # US work authorisation: not open to the EU


def test_4118_gets_no_remote_eu_from_a_bare_remote_position():
    # The text never ties it to the US, but it never says the job is open to Europe either.
    assert geo.places_of("New York", PRAXIS_TITLE, PRAXIS, PRAXIS_URL) == []
    assert geo.places_of("New York; Remote (US)", PRAXIS_TITLE, PRAXIS, PRAXIS_URL) == []


@pytest.mark.parametrize("location", ["Amsterdam", "Amsterdam, Netherlands"])
def test_4112_worldwide_remote_is_remote_eu_not_amsterdam(location):
    assert geo.worldwide_remote(WILLWERK_TITLE, WILLWERK)
    assert geo.places_of(location, WILLWERK_TITLE, WILLWERK, WILLWERK_URL) == [R]


def test_the_four_jobs_as_they_arrive_from_jsearch():
    def parse(title, text, url, **kw):
        item = {
            "job_id": "x",
            "job_title": title,
            "job_description": text,
            "employer_name": "C",
            "job_apply_link": url,
            **kw,
        }
        (p,) = jsearch.parse({"data": [item]})
        return geo.places_of(p.location_raw, p.title, p.description_text, p.url)

    us = {"job_city": "New York", "job_is_remote": True, "job_country": "US"}
    assert parse(NUBEERO_TITLE, NUBEERO, NUBEERO_URL, **us) == []
    assert parse(PRAXIS_TITLE, PRAXIS, PRAXIS_URL, job_location="New York, NY") == []
    assert parse(MCGRAW_TITLE, MCGRAW, MCGRAW_URL, job_location="Chicago, IL") == []
    assert parse(WILLWERK_TITLE, WILLWERK, WILLWERK_URL, job_location="Amsterdam") == [R]


# --- what stays -------------------------------------------------------------------------


def test_3302_remote_or_hybrid_keeps_its_vaia_town():
    assert not geo.says_remote_job(TEK_TITLE, TEKFORTUNE)
    assert "San Jose" in geo.places_of("San Jose, CA", TEK_TITLE, TEKFORTUNE, TEK_URL)


def test_a_vaia_job_whose_text_names_the_town_keeps_it():
    text = NUBEERO + " You will join our New York team, fully remote."
    assert "New York" in geo.places_of("New York", NUBEERO_TITLE, text, NUBEERO_URL)


def test_a_vaia_job_that_does_not_say_remote_keeps_its_town():
    text = "Paylocity is seeking a Manager of Machine Learning Engineering."
    url = "https://talents.vaia.com/companies/praxis-inc/new-york/ml-manager-1/"
    assert geo.places_of("New York", "ML Manager", text, url) == ["New York"]


def test_a_remote_job_on_another_board_keeps_its_city():
    # Only Vaia's link town is a search town here; a worldwide job is another rule.
    url = "https://boards.greenhouse.io/acme/jobs/1"
    assert geo.places_of("New York", NUBEERO_TITLE, NUBEERO, url) == ["New York"]


def test_a_worldwide_job_that_names_its_city_keeps_it():
    text = WILLWERK + "\nOns kantoor staat in Amsterdam."
    assert "Amsterdam" in geo.places_of("Amsterdam", WILLWERK_TITLE, text, WILLWERK_URL)


def test_a_worldwide_job_with_hybrid_wording_keeps_its_city():
    text = WILLWERK + "\n- Hybride werken mogelijk, hybrid"
    assert geo.places_of("Amsterdam", WILLWERK_TITLE, text, WILLWERK_URL) == ["Amsterdam"]


def test_vaia_link_town():
    assert geo.link_search_town_cities(NUBEERO_URL) == ["New York"]
    assert geo.link_search_town_cities(MCGRAW_URL) == ["Chicago"]
    assert geo.link_search_town_cities(WILLWERK_URL) == []
    assert geo.link_search_town_cities(None) == []


# --- the repair script --------------------------------------------------------------------

import importlib.util  # noqa: E402

from app import db  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location("fix806", "scripts/fix_places_hir806.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (id, title, text, url, location, places today)
JOBS = [
    (4117, NUBEERO_TITLE, NUBEERO, NUBEERO_URL, "New York; Remote (US)", ["New York"]),
    (4118, PRAXIS_TITLE, PRAXIS, PRAXIS_URL, "New York, NY", ["New York"]),
    (4144, MCGRAW_TITLE, MCGRAW, MCGRAW_URL, "Chicago, IL", ["Chicago"]),
    (4112, WILLWERK_TITLE, WILLWERK, WILLWERK_URL, "Amsterdam", ["Amsterdam"]),
]
BYSTANDERS = [
    (3302, TEK_TITLE, TEKFORTUNE, TEK_URL, "San Jose, CA; Remote", ["San Jose"]),
    (5001, "ML Engineer", "Hybrid, 3 days in our office.", "https://x.io/2", "London", ["London"]),
]
# Not named by the ticket, read the same way: listed, never changed.
LOOK = (
    5002,
    "AI Engineer - Remote",
    "This is a fully remote role.",
    "https://talents.vaia.com/companies/acme/boston/remote-ai-engineer-1/",
    "Boston, MA",
    ["Boston"],
)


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
def conn(tmp_path):
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    for job in JOBS + BYSTANDERS + [LOOK]:
        _add_job(c, *job)
    c.commit()
    return c


def test_dry_run_changes_nothing(conn):
    lines = _load_script().fix(conn, commit=False)
    assert lines[-1] == "1 places added, 4 places taken off"
    assert _places_of_job(conn, 4117) == {"New York"}
    assert _places_of_job(conn, 4112) == {"Amsterdam"}


def test_apply_moves_the_four_jobs_and_leaves_the_rest(conn):
    lines = _load_script().fix(conn, commit=True)
    assert _places_of_job(conn, 4117) == set()
    assert _places_of_job(conn, 4118) == set()
    assert _places_of_job(conn, 4144) == set()
    assert _places_of_job(conn, 4112) == {R}
    assert _city(conn, 4117) is None
    assert _city(conn, 4112) == R
    removed = {(r[0], r[1]) for r in conn.execute("SELECT job_id, place FROM job_place_removed")}
    assert removed == {
        (4117, "New York"),
        (4118, "New York"),
        (4144, "Chicago"),
        (4112, "Amsterdam"),
    }
    # Bystanders and the listed job are untouched.
    assert _places_of_job(conn, 3302) == {"San Jose"}
    assert _places_of_job(conn, 5001) == {"London"}
    assert _places_of_job(conn, 5002) == {"Boston"}
    assert any(l.startswith("look: job 5002") and "Boston" in l for l in lines)
    assert not any(l.startswith(("look: job 3302", "look: job 5001")) for l in lines)


def test_a_line_today_s_reader_disagrees_with_is_skipped(conn):
    conn.execute(
        "UPDATE job SET description_text = ? WHERE id = 4118",
        (PRAXIS + " You will join us in New York.",),
    )
    conn.commit()
    lines = _load_script().fix(conn, commit=True)
    assert "job 4118: skipped, today's reader does not agree" in lines
    assert _places_of_job(conn, 4118) == {"New York"}


def test_a_place_a_repair_took_off_before_is_not_added_back(conn):
    conn.execute(
        "INSERT INTO job_place_removed (job_id, place, removed_at, reason)"
        " VALUES (4112, ?, '2026-12-01', 'x')",
        (R,),
    )
    conn.commit()
    _load_script().fix(conn, commit=True)
    assert R not in _places_of_job(conn, 4112)


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir806.py") is None
