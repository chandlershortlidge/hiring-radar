"""HIR-805: Remote (EU) held a UK-only remote job (Datapao, job 4149), a relocate-to-Germany
hybrid job (Celonis, job 1680), and two reopened jobs today's rule already put nowhere
(QuBit, job 2723; fal, job 1588). Found in the 14 Dec 2026 audit.

One test per job the ticket named, with each posting's own wording cut to the lines that
decide its place and its real link; tests that nearby wordings keep Remote (EU); and the
stored-job repair on a scratch database.
"""

import importlib.util

import pytest

from app import db, geo
from app.ingest import _add_places
from app.sources import Posting

R = geo.REMOTE_EU

DATAPAO_4149_TITLE = "Senior AI Engineer (Databricks)"
DATAPAO_4149_URL = (
    "https://www.arbeitnow.co.uk/jobs/companies/datapao/senior-ai-engineer-databricks-uk-124847"
)
DATAPAO_4149 = (
    "Databricks EMEA Emerging Business Partner of the Year (2024).\n\n"
    "We are currently looking for a Senior AI Engineer to join us remotely in the UK. This "
    "will be our first AI hire in the UK.\n\n"
    "Strategic Advisory: Between active project cycles, act as a senior technical advisor for "
    "our EMEA customers and Databricks partners.\n\n"
    "The chance to work remotely - as we don't have a physical office in the UK yet, we offer "
    "a fully remote setup for the time being. However, given our strong community emphasis, "
    "we'd expect you to spend a couple of weeks in our Budapest hub during onboarding and a "
    "couple of times a year for community events. We also have a permanent coworking space in "
    "London, which would be great to attend at least once per month.\n\n"
    "The standard gross salary for this position ranges from 80.000 to 100.000 GBP/year.\n\n"
    "We're backed by Databricks itself and act as their delivery and training partner across "
    "Europe.\n\nFind more English Speaking Jobs in United Kingdom on Arbeitnow"
)
CELONIS_1680_TITLE = "Principal Enterprise Architect - AI & Cloud Integrations"
CELONIS_1680_URL = (
    "https://www.arbeitnow.nl/jobs/companies/celonis/"
    "remote-principal-enterprise-architect-ai-cloud-integrations-162065"
)
CELONIS_1680 = (
    "The Role:\n\nThis is an excellent career step if you’re looking for a relocation "
    "opportunity to Germany. Right to work in the region and fluent German will be required. "
    "\n\n- Work-Life Integration: Enjoy Unlimited PTO (in applicable regions) and generous PTO "
    "globally, as well as a flexible hybrid work model that balances remote focus with vibrant "
    "office collaboration.\n\nCelonis is headquartered in Munich, Germany, and New York City, "
    "USA, with more than 20 offices worldwide.\n\nFind Jobs in Netherlands on Arbeitnow"
)
QUBIT_2723_TITLE = "Senior AI Engineer Kunden-Service"
QUBIT_2723_URL = (
    "https://www.arbeitnow.ch/jobs/companies/qubit-consulting-solutions-ag/"
    "remote-senior-ai-engineer-kunden-service-bern-487704"
)
QUBIT_2723 = (
    "Für ein anspruchsvolles Umfeld bei einem führenden Schweizer Finanzdienstleister suchen "
    "wir einen erfahrenen AI Engineer.\n\nRahmenbedingungen\n\n-\nRemote-Anteil: 60–80 %\n\n-\n"
    "Präsenz: In der Regel ein Tag pro Woche im Raum Bern\n\n"
    "Find more English Speaking Jobs in Switzerland on Arbeitnow"
)
FAL_1588_TITLE = "AI Fabric Architect"
FAL_1588_URL = "https://www.arbeitnow.com/jobs/companies/fal-ai/remote-ai-fabric-architect-51975"
FAL_1588 = (
    "What we offer at fal:\n\n-\nCompetitive salary and equity\n\n-\n"
    "We offer relocation assistance to San Francisco.\n\n-\n"
    "Health, dental, and vision insurance (US)\n\n"
    "Find more English Speaking Jobs in Germany on Arbeitnow"
)

# --- the place reader: one test per job ---------------------------------------------------


def test_4149_remote_in_the_uk_is_not_remote_eu():
    assert geo.text_ties_to_non_eu(DATAPAO_4149_TITLE, DATAPAO_4149) is True
    assert geo.is_remote_eu("Remote", DATAPAO_4149_TITLE, DATAPAO_4149) is False
    # The London coworking space is a suggestion, not the job's place.
    assert geo.places_of("Remote", DATAPAO_4149_TITLE, DATAPAO_4149, DATAPAO_4149_URL) == []


def test_1680_relocation_to_germany_with_a_hybrid_model_is_not_remote_eu():
    assert geo.relocation_hybrid(CELONIS_1680) is True
    assert geo.is_remote_eu("Remote", CELONIS_1680_TITLE, CELONIS_1680) is False
    assert geo.places_of("Remote", CELONIS_1680_TITLE, CELONIS_1680, CELONIS_1680_URL) == []


@pytest.mark.parametrize(
    "title, text, url",
    [
        (QUBIT_2723_TITLE, QUBIT_2723, QUBIT_2723_URL),
        (FAL_1588_TITLE, FAL_1588, FAL_1588_URL),
    ],
)
def test_2723_and_1588_already_have_no_place(title, text, url):
    assert geo.places_of("Remote", title, text, url) == []


# --- the wordings, one by one -------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Join us remotely in the UK.",
        "You will work remotely in the United Kingdom.",
        "This role is remote within the UK.",
        "Candidates must be based in the UK.",
        "Work remotely in the US.",
    ],
)
def test_remote_work_in_one_non_eu_country_is_not_remote_eu(text):
    assert geo.is_remote_eu("Remote", "AI Engineer", text) is False


@pytest.mark.parametrize(
    "text",
    [
        # Europe offered beside the UK in the same sentence.
        "Join us remotely in the UK or anywhere in Europe.",
        "You can work remotely in the UK or the EU.",
        # "Remotely" without a country.
        "Work remotely in a team spread across Europe.",
    ],
)
def test_remote_work_with_a_europe_alternative_keeps_remote_eu(text):
    assert geo.is_remote_eu("Remote", "AI Engineer", text) is True


@pytest.mark.parametrize(
    "text",
    [
        "We offer relocation support to Berlin and a hybrid setup.",
        "Relocation to the Netherlands is offered. We work hybrid.",
        "Relocation package to Munich; hybrid work model.",
    ],
)
def test_relocation_with_a_hybrid_model_is_not_remote_eu(text):
    assert geo.relocation_hybrid(text) is True
    assert geo.is_remote_eu("Remote", "AI Engineer", text) is False


@pytest.mark.parametrize(
    "text",
    [
        # Relocation, but fully remote.
        "Fully remote across Europe. Relocation support to Berlin if you want it. Hybrid optional.",
        # Hybrid, but no relocation.
        "Remote across Europe, or hybrid in Berlin if you prefer.",
        # Relocation with no named place, and no hybrid.
        "Remote across Europe. No need to relocate.",
        # "relocate to work" names no place.
        "Remote across Europe; nobody has to relocate to work with us, hybrid is optional.",
    ],
)
def test_nearby_wordings_keep_remote_eu(text):
    assert geo.is_remote_eu("Remote", "AI Engineer", text) is True


# --- the stored-job repair ----------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix805", "scripts/fix_places_hir805.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (id, title, text, url, location, places today)
JOBS = [
    (4149, DATAPAO_4149_TITLE, DATAPAO_4149, DATAPAO_4149_URL, "Remote", [R]),
    (1680, CELONIS_1680_TITLE, CELONIS_1680, CELONIS_1680_URL, "Remote", [R]),
    (2723, QUBIT_2723_TITLE, QUBIT_2723, QUBIT_2723_URL, "Remote", [R]),
    (1588, FAL_1588_TITLE, FAL_1588, FAL_1588_URL, "Remote", [R]),
]
# Jobs the repair must leave alone; 5002 is one the "look" list must name.
BYSTANDERS = [
    (5000, "AI Engineer", "Remote across Europe.", "https://jobs.ashbyhq.com/a/1", "Remote", [R]),
    (5001, "ML Engineer", "Hybrid, 3 days in our office.", "https://x.io/2", "London", ["London"]),
    (5002, "Data Scientist", "Join us remotely in the UK.", "https://x.io/3", "Remote", [R]),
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
    assert lines[-1] == "4 places taken off"
    for job_id, *_ in JOBS:
        assert _places_of_job(conn, job_id) == {R}
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 0


@pytest.mark.parametrize("job_id", [4149, 1680, 2723, 1588])
def test_repair_takes_remote_eu_off_each_named_job(repaired, job_id):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert _places_of_job(conn, job_id) == set()
    assert _city(conn, job_id) is None
    removed = {
        r[0]
        for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job_id,))
    }
    assert removed == {R}


def test_repair_lists_other_jobs_with_a_new_wording_but_leaves_them(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=True)
    assert [line for line in lines if line.startswith("look:")] == [
        "look: job 5002 'Data Scientist': a new HIR-805 wording, not changed"
    ]
    assert _places_of_job(conn, 5000) == {R}
    assert _places_of_job(conn, 5001) == {"London"}
    assert _places_of_job(conn, 5002) == {R}


def test_repair_gives_the_evidence_on_every_line(repaired):
    fix, conn = repaired
    lines = [line for line in fix.fix(conn, commit=False)[:-1] if not line.startswith("look:")]
    assert len(lines) == 4
    assert all(" — text:" in line for line in lines)


def test_repair_skips_a_job_today_s_reader_does_not_agree_with(repaired):
    fix, conn = repaired
    conn.execute("UPDATE job SET description_text = 'Remote across Europe.' WHERE id = 4149")
    conn.commit()
    lines = fix.fix(conn, commit=True)
    assert "job 4149: skipped, today's reader does not agree" in lines
    assert _places_of_job(conn, 4149) == {R}


def test_repair_never_removes_a_job(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == len(JOBS) + len(BYSTANDERS)


def test_repair_twice_changes_nothing_more(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    lines = fix.fix(conn, commit=True)
    assert lines[-1] == "0 places taken off"
    assert not [line for line in lines if not line.startswith("look:")][:-1]


def test_a_later_sighting_does_not_add_remote_eu_back_to_1680(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    _add_places(
        conn,
        1680,
        Posting("arbeitnow", "z", CELONIS_1680_URL, "C", CELONIS_1680_TITLE, "Remote", "Remote"),
    )
    assert _places_of_job(conn, 1680) == set()


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir805.py") is None
