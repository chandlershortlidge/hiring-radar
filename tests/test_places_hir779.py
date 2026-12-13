"""HIR-779: a New York office job shown as Remote (EU) (Sonder Health via Eleve Talent, job
4096), and a fully remote UK-or-Europe job filed under London only (Mimica, job 4103). Found
in the 13 Dec 2026 audit.

One test per job the ticket named, with each posting's own wording cut to the lines that
decide its place and its real link; tests that nearby wordings keep their places; and the
stored-job repair on a scratch database.
"""

import importlib.util

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

R = geo.REMOTE_EU

SONDER_4096_TITLE = "Founding Product Engineer, AI & Full-stack"
SONDER_4096_URL = (
    "https://www.arbeitnow.com/jobs/companies/eleve-talent/"
    "remote-founding-product-engineer-ai-full-stack-322115"
)
SONDER_4096 = (
    "About the Role\n\nAs a Founding Engineer at Sonder Health, you’ll work directly with our "
    "Head of Engineering and co-founders.\n\nYou Could Be a Great Fit If You:\n\n-\n"
    "Are excited to work directly with leading healthcare institutions and front-line care "
    "teams, including spending time in person to understand their workflows.\n\n-\n"
    "Are based in the NYC metro area and excited to work together in-office 3–4 days a week."
    "\n\nWorking @ Sonder Health\n\n💰 Compensation\n\n$185,000–$215,000 base salary and "
    "competitive founding engineer equity, depending on experience and scope of ownership.\n\n"
    "Office: Beautiful office in NoMad with dedicated desk space, breakfast, and other perks"
    "\n\nFind Jobs in Germany on Arbeitnow"
)
MIMICA_4103_TITLE = "Senior/Lead Machine Learning Engineer"
MIMICA_4103_URL = (
    "https://www.arbeitnow.co.uk/jobs/companies/mimica/"
    "senior-lead-machine-learning-engineer-london-110462"
)
MIMICA_4103 = (
    "Our team\n\nBehind our platform is a team of exceptionally talented people, remote-first "
    "and globally distributed across 16+ countries.\n\nLocation\n\nThis is a fully remote "
    "position. To make sure we work well together, we’re only considering candidates based in "
    "the UK or Europe, in time zones compatible with London (typically UTC-1 to UTC+3).\n\n"
    "What we offer\n\n🏢 Distributed work: Work from anywhere - fully remote, in our hubs, or a "
    "mix.\n\nFind Jobs in United Kingdom on Arbeitnow"
)
PEM_1163_TITLE = "AI Content Systems Engineer"
PEM_1163_URL = (
    "https://www.arbeitnow.com/jobs/companies/platform-engineering-masters/"
    "ai-content-systems-engineer-berlin-422124"
)
PEM_1163 = (
    "This position is fully remote and is open to applicants based in Europe.\n\n"
    "Fully remote across Europe, strong async culture, low-ego team."
)

# --- the place reader: one test per job ---------------------------------------------------


@pytest.mark.parametrize("location", ["Remote", "Remote (Germany)"])
def test_4096_nyc_metro_with_set_office_days_is_new_york_not_remote_eu(location):
    assert geo.required_office_time(SONDER_4096) is True
    assert geo.is_remote_eu(location, SONDER_4096_TITLE, SONDER_4096) is False
    assert geo.places_of(location, SONDER_4096_TITLE, SONDER_4096, SONDER_4096_URL) == ["New York"]


def test_4103_fully_remote_uk_or_europe_is_london_and_remote_eu():
    assert geo.remote_open_to_europe(MIMICA_4103) is True
    assert geo.places_of("London", MIMICA_4103_TITLE, MIMICA_4103, MIMICA_4103_URL) == [
        "London",
        R,
    ]


def test_1163_fully_remote_open_to_europe_adds_remote_eu_beside_its_city():
    assert geo.places_of("Berlin", PEM_1163_TITLE, PEM_1163, PEM_1163_URL) == ["Berlin", R]


# --- what must not change -----------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # Office days offered, not required.
        "Remote across Europe. You can work in-office 2–3 days a week if you like.",
        # A company's offices, not a metro the hire must live in.
        "Remote across Europe. We have offices in Berlin, London and NYC.",
        "Remote across Europe. Our customers are based in the NYC area.",
    ],
)
def test_a_remote_in_europe_posting_keeps_remote_eu(text):
    assert geo.places_of("Remote", "AI Engineer", text) == [R]


@pytest.mark.parametrize(
    "text",
    [
        # Fully remote, but only for people in the UK.
        "This is a fully remote position open to candidates based in the UK.",
        # Europe named, but the job is not fully remote.
        "Hybrid role: we consider candidates based in the UK or Europe willing to relocate.",
        # Fully remote and Europe, but in different paragraphs: the company, not the hire.
        "We are a fully remote company.\n\nOur customers are based in Europe and the US.",
        # Fully remote and Europe in one paragraph, but no residence sentence.
        "Our fully remote team sells across Europe.",
    ],
)
def test_a_city_posting_without_remote_open_to_europe_keeps_its_city_only(text):
    assert geo.places_of("London", "ML Engineer", text) == ["London"]


@pytest.mark.parametrize(
    "text",
    [
        "Work in our Seattle office 3–4 days a week.",
        "Expect to be in-office 3 days per week.",
        "Expect to be in the office 2—3 days a week.",
    ],
)
def test_office_days_with_an_en_or_em_dash_are_set_office_time(text):
    assert geo.required_office_time(text) is True


# --- the stored-job repair ----------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix779", "scripts/fix_places_hir779.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (id, title, text, url, location, places today)
JOBS = [
    (4096, SONDER_4096_TITLE, SONDER_4096, SONDER_4096_URL, "Remote (Germany)", [R]),
    (4103, MIMICA_4103_TITLE, MIMICA_4103, MIMICA_4103_URL, "London", ["London"]),
    (1163, PEM_1163_TITLE, PEM_1163, PEM_1163_URL, "Berlin", ["Berlin"]),
]
# Jobs the repair must leave alone.
BYSTANDERS = [
    (5000, "AI Engineer", "Remote across Europe.", "https://jobs.ashbyhq.com/a/1", "Remote", [R]),
    (5001, "ML Engineer", "Hybrid, 3 days in our office.", "https://x.io/2", "London", ["London"]),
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
        " VALUES (?, 'url', ?, ?, '2026-12-13', '2026-12-13')",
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
    assert lines[-1] == "3 places added, 1 places taken off"
    assert _places_of_job(conn, 4096) == {R}
    assert _places_of_job(conn, 4103) == {"London"}
    assert _places_of_job(conn, 1163) == {"Berlin"}
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 0


def test_repair_moves_4096_to_new_york(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert _places_of_job(conn, 4096) == {"New York"}
    assert _city(conn, 4096) == "New York"
    removed = {
        r[0] for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = 4096")
    }
    assert removed == {R}


@pytest.mark.parametrize("job_id, city", [(4103, "London"), (1163, "Berlin")])
def test_repair_adds_remote_eu_beside_the_city(repaired, job_id, city):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert _places_of_job(conn, job_id) == {city, R}
    assert _city(conn, job_id) == city


def test_repair_leaves_other_jobs_alone(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert _places_of_job(conn, 5000) == {R}
    assert _places_of_job(conn, 5001) == {"London"}


def test_repair_gives_the_evidence_on_every_line(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)[:-1]
    assert len(lines) == 4
    assert all(" — text:" in line for line in lines)


def test_repair_skips_a_job_today_s_reader_does_not_agree_with(repaired):
    fix, conn = repaired
    conn.execute("UPDATE job SET description_text = 'Remote across Europe.' WHERE id = 4096")
    conn.execute("UPDATE job SET description_text = 'Hybrid in London.' WHERE id = 4103")
    conn.commit()
    lines = fix.fix(conn, commit=True)
    assert "job 4096: skipped, today's reader does not agree" in lines
    assert "job 4103: skipped, today's reader does not agree" in lines
    assert _places_of_job(conn, 4096) == {R}
    assert _places_of_job(conn, 4103) == {"London"}


def test_repair_never_removes_a_job(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == len(JOBS) + len(BYSTANDERS)


def test_repair_twice_changes_nothing_more(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert fix.fix(conn, commit=True) == ["0 places added, 0 places taken off"]


def test_a_later_sighting_does_not_add_remote_eu_back_to_4096(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    _add_places(
        conn,
        4096,
        Posting("arbeitnow", "z", SONDER_4096_URL, "C", SONDER_4096_TITLE, "Remote", SONDER_4096),
    )
    assert _places_of_job(conn, 4096) == {"New York"}


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir779.py") is None
