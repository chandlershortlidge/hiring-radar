"""HIR-1131: jobs in the wrong cities, and the repair of the stored ones. The wording is
the stored postings' own."""

import importlib.util

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

R = geo.REMOTE_EU

THAMM = (
    "Principal Data & AI Engineer (m/w/d)",
    "Startdatum\n\nWir suchen Dich ab sofortan einem unserer deutschen Standorte in München, "
    "Nürnberg, Essen, Leipzig, Berlin oder Frankfurt am Main !\n\nDeine Aufgaben\n\n"
    "Data und AI sind Dein zu Hause?",
    "https://en.devjobs.de/job/6f4ea23e39c38f5f7f76207b745ea09d",
)
AWS = (
    "Software Development Engineer, Specialist AI Tooling, Specialist Technology Team",
    "Learn more about our benefits at https://amazon.jobs/en/benefits.\n\n"
    "USA, NJ, Jersey City - 158,100.00 - 213,800.00 USD annually\n\n"
    "USA, NY, New York - 158,100.00 - 213,800.00 USD annually\n\n"
    "USA, TX, Austin - 143,700.00 - 194,400.00 USD annually\n\n"
    "USA, WA, Seattle - 143,700.00 - 194,400.00 USD annually",
    "https://www.indeed.com/viewjob?jk=f3d174f507eba035",
)
AMPERATECH = (
    "Advanced Machine Learning Engineer (PyTorch, TensorFlow, Snowflake, Databricks & Python MLOps)",
    "automated MLOps pipelines, and cloud lakehouse workflows in a Remote full‑time role, an "
    "opportunity is open for an Advanced Machine Learning Engineer with 5+ years of experience.",
    "https://talents.vaia.com/companies/amperatech-ai/new-york/"
    "advanced-machine-learning-engineer-pytorch-tensorflow-279803322/",
)
MACHINA = (
    "Junior AI/ML Product Engineer",
    "You will develop backend services and infrastructure.\n\nThe full-time, onsite role is "
    "available in Carlsbad, California; Lafayette, Indiana; or Northern Virginia.\nJ-18808-Ljbffr",
    "https://us.trabajo.org/job-2283-2c7822e1a4760242a2f465d16ec4c0f1",
)
# The same wordings on three jobs the ticket does not name (HIR-1140).
THAMM_GENAI = (
    "Senior Generative AI Engineer (m/w/d)",
    "Wir suchen Dich ab sofort an einem unserer deutschen Standorte in München, Nürnberg, "
    "Leipzig, Berlin, Essen oder Frankfurt am Main !\n\nDeine Aufgaben",
    "https://www.arbeitnow.com/jobs/companies/alexander-thamm-gmbh/"
    "senior-generative-ai-engineer-munich-7125",
)
AMAZON = (
    "Machine Learning Engineer, Sponsored Products and Brands",
    "USA, NY, New York - 158,100.00 - 213,800.00 USD annually\n\n"
    "USA, WA, SEATTLE - 143,700.00 - 194,400.00 USD annually",
    "https://www.indeed.com/viewjob?jk=ca01db8c693afe6d",
)
ANNAPURNA = (
    "ASIC AI/ML Engineer, Annapurna Labs, MLA SOC, Methodology & Infrastructure",
    "USA, CA, Cupertino - 176,600.00 - 247,300.00 USD annually\n\n"
    "USA, TX, Austin - 153,600.00 - 215,000.00 USD annually",
    "https://www.indeed.com/viewjob?jk=3d6f0a43bcc7fb4c",
)

# (id, posting, places stored, places after, places taken off)
JOBS = [
    (2789, THAMM, {"Munich", R}, {"Berlin", "Frankfurt", "Munich", R}, set()),
    (4493, AWS, {"Seattle"}, {"New York", "Austin", "Seattle"}, set()),
    (4464, AMPERATECH, {"New York"}, set(), {"New York"}),
    (4499, MACHINA, {"Los Angeles"}, set(), {"Los Angeles"}),
    (1989, THAMM_GENAI, {"Munich"}, {"Berlin", "Frankfurt", "Munich"}, set()),
    (1038, AMAZON, {"New York"}, {"New York", "Seattle"}, set()),
    (2084, ANNAPURNA, {"Austin"}, {"Austin", "San Jose"}, set()),
]


@pytest.mark.parametrize(
    "location, posting, places",
    [
        ("Munich", THAMM, ["Berlin", "Frankfurt", "Munich"]),
        ("Seattle", AWS, ["New York", "Austin", "Seattle"]),
        ("New York", AMPERATECH, []),  # and not Remote (EU)
        ("New York; Remote", AMPERATECH, []),
        ("Los Angeles", MACHINA, []),
        ("Munich", THAMM_GENAI, ["Berlin", "Frankfurt", "Munich"]),
        ("New York", AMAZON, ["New York", "Seattle"]),
        ("Austin", ANNAPURNA, ["Austin", "San Jose"]),
        ("Austin; Cupertino", ANNAPURNA, ["Austin", "San Jose"]),  # Cupertino is San Jose
    ],
)
def test_each_posting_is_listed_where_its_text_says(location, posting, places):
    assert geo.places_of(location, *posting) == places


@pytest.mark.parametrize(
    "text",
    [
        "USA, CA, East Palo Alto - 176,600.00 - 247,300.00 USD annually",
        "We have offices in the USA, NY, New York - 400 people work there.",
        "Wir haben einen unserer deutschen Standorte in Berlin eröffnet.",
    ],
)
def test_wording_that_is_no_list_of_the_jobs_cities_adds_none(text):
    assert geo.places_of("Seattle", "ML Engineer", text) == ["Seattle"]


@pytest.mark.parametrize(
    "city, places",
    [
        ("Los Angeles", "El Segundo, California; or Lafayette, Indiana"),  # a suburb
        ("Los Angeles", "Southern California"),
        ("Los Angeles", "Carlsbad, California; or anywhere in the US"),  # not only towns
        ("Los Angeles", "Carlsbad, California; or Los Angeles, California"),
        ("San Francisco", "Menlo Park, California; or Boulder, Colorado"),
        ("Berlin", "several locations"),
    ],
)
def test_a_role_available_near_the_city_or_in_no_named_town_keeps_it(city, places):
    text = f"The onsite role is available in {places}."
    assert geo.places_of(city, "ML Engineer", text) == [city]


def _load_script():
    spec = importlib.util.spec_from_file_location("fix1131", "scripts/fix_places_hir1131.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _places(conn, job_id, table="job_place"):
    return {r[0] for r in conn.execute(f"SELECT place FROM {table} WHERE job_id=?", (job_id,))}


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    rows = [(j, p, before) for j, p, before, _, _ in JOBS]
    rows.append((9000, AMPERATECH, {"New York"}))  # reads like 4464 but is not named
    for job_id, (title, text, url), places in rows:
        city = next((x for x in geo.CITIES if x in places), R)
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " first_seen, last_seen) VALUES (?,'Acme',?,'x',?,?,?,'2026-12-17','2026-12-17')",
            (job_id, title, city, "; ".join(sorted(places)), text),
        )
        c.execute(
            "INSERT INTO job_source (job_id, source, url, first_seen, last_seen)"
            " VALUES (?,'url',?,'2026-12-17','2026-12-17')",
            (job_id, url),
        )
        for p in places:
            c.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?,?)", (job_id, p))
    c.commit()
    return c


def test_dry_run_changes_nothing(conn):
    lines = _load_script().fix(conn, commit=False)
    assert lines[-1] == "8 places added, 2 places taken off"
    assert not any("skipped" in line for line in lines)
    assert all(_places(conn, j[0]) == j[2] for j in JOBS)
    assert conn.execute("SELECT count(*) FROM job_place_removed").fetchone()[0] == 0


def test_apply_gives_each_job_its_postings_places_and_leaves_the_rest(conn):
    _load_script().fix(conn, commit=True)
    for job_id, _, _, after, off in JOBS:
        assert _places(conn, job_id) == after, job_id
        assert _places(conn, job_id, "job_place_removed") == off, job_id
    assert _places(conn, 9000) == {"New York"}
    assert conn.execute("SELECT city FROM job WHERE id=4464").fetchone()[0] is None
    for (reason,) in conn.execute("SELECT reason FROM job_place_removed").fetchall():
        assert "HIR-1131" in reason and "HIR-939" not in reason
    assert _load_script().fix(conn, commit=True)[-1] == "0 places added, 0 places taken off"


def test_the_next_collection_does_not_undo_the_repair(conn):
    _load_script().fix(conn, commit=True)
    for job_id, (title, text, url), before, after, _ in JOBS:
        location = "; ".join(sorted(before))
        _add_places(
            conn,
            job_id,
            Posting(
                source="url",
                source_job_id=None,
                company="Acme",
                title=title,
                url=url,
                location_raw=location,
                description_text=text,
            ),
        )
        assert _places(conn, job_id) == after, job_id


def test_a_job_whose_text_changed_is_skipped(conn):
    conn.execute("UPDATE job SET description_text='Work in Berlin.' WHERE id=2789")
    conn.commit()
    lines = _load_script().fix(conn, commit=True)
    assert any(line.startswith("job 2789: skipped, its stored text") for line in lines)
    assert _places(conn, 2789) == {"Munich", R}


def test_the_repair_workflow_accepts_the_script():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir1131.py") is None
