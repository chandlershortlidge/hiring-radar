"""HIR-774: two jobs shown as Remote (EU) though one is on-site (Clera, job 4006) and one is
on Indeed's US site (Block, job 3970). Found in the 12 Dec 2026 audit.

One test per job the ticket named, with each posting's own wording cut to the lines that
decide its place and its real link; tests that country Indeed sites and ordinary
remote-in-Europe postings keep Remote (EU); and the stored-job repair on a scratch database.
"""

import importlib.util

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

R = geo.REMOTE_EU

CLERA_4006_TITLE = "AI Engineer, Core Product"
CLERA_4006_URL = "https://jobs.ashbyhq.com/Clera/03286169-2a35-41db-b096-0044c13cfe44"
CLERA_4006 = (
    "ABOUT THE ROLE\n\nBuild and operate production AI features for a recruiting marketplace, "
    "working across LLM-powered agents, retrieval and ranking, RAG, and evaluation systems.\n\n"
    "WHAT WE'RE LOOKING FOR\n\n - Proficiency in Python and familiarity with modern ML "
    "frameworks and tools.\n\n\nLOCATION\n\nOn-site. The primary location was not provided."
)
BLOCK_3970_TITLE = "Senior Machine Learning Engineer, Platform"
BLOCK_3970_URL = "https://www.indeed.com/viewjob?jk=ccb73f966775037d"
BLOCK_3970 = (
    "We're remote-first by design and operate with intelligence at the center of everything "
    "we do.\n\nWhile there is no specific deadline to apply for this role, U.S. roles are "
    "typically open for an average of 55 days before being filled by a successful candidate."
    "\n\nRemote work, medical insurance, flexible time off, retirement savings plans, and "
    "modern family planning are just some of our offering."
)

# --- the place reader: one test per job ---------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        CLERA_4006,
        # The ticket's own quote, the heading and its line run together with a wide gap.
        "LOCATION  On-site. The primary location was not provided.",
        "Location: On-site",
        "Work location - onsite",
    ],
)
def test_4006_location_heading_on_site_is_not_remote_eu(text):
    assert geo.is_remote_eu("Remote", CLERA_4006_TITLE, text) is False
    assert geo.places_of("Remote", CLERA_4006_TITLE, text, CLERA_4006_URL) == []


def test_3970_us_indeed_link_with_bare_remote_has_no_place():
    assert geo.link_us(BLOCK_3970_URL) is True
    assert geo.places_of("Remote", BLOCK_3970_TITLE, BLOCK_3970, BLOCK_3970_URL) == []


@pytest.mark.parametrize(
    "url", ["https://indeed.com/viewjob?jk=1", "http://www.indeed.com/rc/clk?jk=1"]
)
def test_us_indeed_without_www_or_on_http_is_a_us_site(url):
    assert geo.link_us(url) is True


# --- what must not change -----------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://de.indeed.com/viewjob?jk=ccb73f966775037d",
        "https://uk.indeed.com/viewjob?jk=ccb73f966775037d",
        "https://nl.indeed.com/viewjob?jk=1",
        "https://www.indeed.de/viewjob?jk=1",
    ],
)
def test_country_indeed_sites_keep_remote_eu(url):
    assert geo.link_us(url) is False
    # The same Block text: on a country Indeed site the link alone does not take it off.
    assert geo.places_of("Remote", BLOCK_3970_TITLE, BLOCK_3970, url) == [R]
    assert geo.places_of("Remote", "AI Engineer", "Remote across Europe.", url) == [R]


@pytest.mark.parametrize(
    "text",
    [
        "Remote across Europe. Any time zone from Lisbon to Warsaw.",
        "Location: Remote (EU)",
        "LOCATION\n\nRemote within the EU.",
        "Location: On-site or remote across Europe",
        "Location: on-site / remote, anywhere in the EU",
        "We meet twice a year at our location on site for a team week. Remote across Europe.",
        "Relocation: on-site support for visas is not needed, the role is remote across Europe.",
    ],
)
def test_a_remote_in_europe_posting_keeps_remote_eu(text):
    assert geo.places_of("Remote", "AI Engineer", text) == [R]
    assert geo.places_of("Remote", "AI Engineer", text, "https://jobs.ashbyhq.com/acme/123") == [R]


# --- the stored-job repair ----------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix774", "scripts/fix_places_hir774.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (id, title, text, url, places today)
JOBS = [
    (4006, CLERA_4006_TITLE, CLERA_4006, CLERA_4006_URL, [R]),
    (3970, BLOCK_3970_TITLE, BLOCK_3970, BLOCK_3970_URL, [R]),
]
# A Remote (EU) job the repair must leave alone.
BYSTANDER = (
    5000,
    "AI Engineer",
    "Remote across Europe.",
    "https://de.indeed.com/viewjob?jk=abc",
    [R],
)


def _places_of_job(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def _add_job(conn, job_id, title, text, url, places):
    row = {
        "id": job_id,
        "company": "C",
        "title": title,
        "location_raw": "Remote",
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
        " VALUES (?, 'url', ?, ?, '2026-12-11', '2026-12-11')",
        (job_id, str(job_id), url),
    )
    for p in places:
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))


@pytest.fixture
def repaired(tmp_path):
    fix = _load_script()
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    for job in JOBS + [BYSTANDER]:
        _add_job(c, *job)
    c.commit()
    return fix, c


def test_repair_dry_run_writes_nothing(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)
    assert lines[-1] == "2 places taken off"
    assert all(_places_of_job(conn, j[0]) == {R} for j in JOBS)
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 0


@pytest.mark.parametrize("job", JOBS, ids=[str(j[0]) for j in JOBS])
def test_repair_takes_remote_eu_off_each_job(repaired, job):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    job_id = job[0]
    assert _places_of_job(conn, job_id) == set()
    assert conn.execute("SELECT city FROM job WHERE id = ?", (job_id,)).fetchone()[0] is None
    removed = {
        r[0]
        for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job_id,))
    }
    assert removed == {R}


def test_repair_leaves_other_remote_eu_jobs_alone(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert _places_of_job(conn, BYSTANDER[0]) == {R}


def test_repair_gives_the_evidence_on_every_line(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)[:-1]
    assert len(lines) == 2
    assert all(" — link:" in line or " — text:" in line for line in lines)


def test_repair_skips_a_job_today_s_reader_does_not_agree_with(repaired):
    fix, conn = repaired
    conn.execute("UPDATE job SET description_text = 'Remote across Europe.' WHERE id = 4006")
    conn.execute(
        "UPDATE job_source SET url = 'https://de.indeed.com/viewjob?jk=x' WHERE job_id = 3970"
    )
    conn.commit()
    lines = fix.fix(conn, commit=True)
    assert "job 4006: skipped, today's reader does not agree" in lines
    assert "job 3970: skipped, today's reader does not agree" in lines
    assert _places_of_job(conn, 4006) == {R}
    assert _places_of_job(conn, 3970) == {R}


def test_repair_never_removes_a_job(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == len(JOBS) + 1


def test_repair_twice_changes_nothing_more(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert fix.fix(conn, commit=True) == ["0 places taken off"]


def test_a_later_sighting_does_not_add_remote_eu_back(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    _add_places(conn, 4006, Posting("ashby", "z", "u", "Clera", "t", "Remote", R))
    assert R not in _places_of_job(conn, 4006)


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir774.py") is None
