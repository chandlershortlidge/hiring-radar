"""HIR-650: jobs filed under a city their posting never names (the aggregator's search town).

The geo tests use each posting's own wording, cut to the lines that decide its place, with
the board's city as the stored location. The repair tests check the stored-job fix for
every job the ticket and the 6 Dec audit named.
"""

import importlib.util

import pytest

from app import db, geo

MERCOR = (
    "About the job\nMercor connects elite creative and technical talent with leading AI "
    "research labs. Headquartered in San Francisco, our investors include Benchmark.\n"
    "Type: Contract\nCompensation: $100–$120/hour\nLocation: Remote\nRole Responsibilities\n"
    "• Train image classifiers and generative image models from scratch."
)
MAKERSITE = (
    "Senior Data Scientist - Research (m/f/x)\n\nLocation: EU\n\n(Remote)\n\n"
    "- Residing in and legally permitted to work in Germany or the UK.\n"
    "- Remote-First Flexibility – Work from anywhere in the EU, with the option to collaborate "
    "in person at our offices in Stuttgart, Berlin (role dependent)."
)
SIDEKICK = (
    "Framework Conditions\n-\nStart: ASAP\n-\nDuration: 4 months\n-\n"
    "Location: Remote (Europe)\n-\nLanguage: English\n-\nContract Type: Freelance"
)
MAIA = (
    "Much of the team works together in our office in Leipzig, centrally located between the "
    "city centre and the zoo. You work remotely from anywhere in Germany. You need to live in "
    "Germany for this role."
)
MYCAREERNOW = (
    "In unserer siebenmonatigen, geförderten Weiterbildung wirst du zum gefragten KI-Profi. "
    "100 % remote, mit persönlicher Begleitung."
)
DISNEY = "Sr Software Engineer\n\nLocation: New York, New York, United States\n\nBuild agents."


def test_3217_mercor_location_remote_is_not_berlin():
    places = geo.places_of("Berlin", "ML Scientist - Adversarial Robustness", MERCOR)
    assert "Berlin" not in places
    assert places == [geo.REMOTE_EU]


def test_247_mercor_location_remote_is_not_berlin():
    assert geo.places_of("Berlin, Germany", "ML Research Engineer PyTorch Expert", MERCOR) == [
        geo.REMOTE_EU
    ]


def test_789_location_remote_europe_is_remote_eu_not_berlin():
    title = "Oracle Fusion HCM Developer – AI-Assisted Delivery (Freelance, Europe)"
    assert geo.places_of("Berlin", title, SIDEKICK) == [geo.REMOTE_EU]


def test_367_368_369_remote_title_with_no_berlin_in_the_text_is_every_german_city():
    # The board's Berlin is still not the job's own place (HIR-650); since HIR-498 a remote
    # job open only to people living in Germany is every German city, not Remote (EU).
    assert geo.places_of("Berlin", "Lead AI Engineer (m/w/d) – Remote", MAIA) == list(
        geo.GERMAN_CITIES
    )


def test_352_remote_course_title_is_not_berlin():
    title = "KI Prompt Engineer/AI Consultant (m/w/d) - 100% remote"
    assert "Berlin" not in geo.places_of("Berlin", title, MYCAREERNOW)


def test_1753_a_posting_that_names_the_city_keeps_it():
    # Makersite names its Berlin office, so the board's Berlin is not contradicted (HIR-650);
    # since HIR-655 its "Location: EU\n(Remote)" / "Remote-First … anywhere in the EU" text
    # also lists it under Remote (EU).
    title = "Senior Data Scientist - Research EU/UK (m/f/x)"
    assert geo.own_location(["Berlin"], title, MAKERSITE) is None
    assert geo.places_of("Berlin", title, MAKERSITE) == ["Berlin", geo.REMOTE_EU]


def test_3355_location_line_naming_another_tracked_city_wins():
    assert geo.places_of("Seattle", "Sr Software Engineer - AI and Observability", DISNEY) == [
        "New York"
    ]


def test_a_city_the_text_never_names_stays_without_contrary_evidence():
    # Most ATS postings never repeat their city in the text; that alone changes nothing.
    assert geo.places_of("Berlin", "AI Engineer", "We build agents for banks.") == ["Berlin"]
    # A remote phrase in the text alone is not enough: hybrid postings write it.
    assert geo.places_of("Berlin", "AI Engineer", "We are a fully remote team.") == ["Berlin"]
    # A location line that names only a country does not say the job is elsewhere.
    assert geo.places_of("Berlin", "AI Engineer", "Location: Germany\nWe build agents.") == [
        "Berlin"
    ]


def test_a_remote_title_that_names_the_city_keeps_it():
    assert geo.places_of("Berlin", "AI Engineer - Berlin or Remote", "We build agents.") == [
        "Berlin"
    ]


# --- the stored-job repair ---------------------------------------------------------------


def _load_script():
    spec = importlib.util.spec_from_file_location("fix650", "scripts/fix_places_hir650.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _add_job(conn, job_id, places):
    row = {"id": job_id, "company": "C", "title": "T", "city": places[0] if places else None}
    notnull = [
        r[1] for r in conn.execute("PRAGMA table_info(job)") if r[3] and r[4] is None and not r[5]
    ]
    row.update({c: f"{c}{job_id}" for c in notnull if c not in row})
    conn.execute(
        f"INSERT INTO job ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
        list(row.values()),
    )
    for p in places:
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))


# The places each job carries today (from the live site, 6 Dec 2026).
BEFORE = {
    3217: ["Berlin"],
    3341: ["Amsterdam"],
    1122: ["New York"],
    1753: ["Berlin"],
    247: ["Berlin"],
    352: ["Berlin"],
    1600: ["Berlin", "London"],
    2818: ["Hamburg"],
    2819: ["Hamburg"],
    2806: ["Berlin", geo.REMOTE_EU],
    3355: ["Seattle"],
    3377: ["London"],
    3360: ["Los Angeles"],
    3371: ["Berlin"],
    789: ["Berlin"],
    367: ["Berlin"],
    368: ["Berlin"],
    369: ["Berlin"],
}


@pytest.fixture
def repaired(tmp_path):
    fix = _load_script()
    conn = db.connect(str(tmp_path / "t.db"))
    db.migrate(conn)
    for job_id, places in BEFORE.items():
        _add_job(conn, job_id, places)
    conn.commit()
    return fix, conn


def _places(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def test_repair_dry_run_writes_nothing(repaired):
    fix, conn = repaired
    lines = fix.fix(conn, commit=False)
    assert len(lines) == sum(len(c[1]) + len(c[2]) for c in fix.CHANGES)
    assert all(_places(conn, j) == set(p) for j, p in BEFORE.items())
    assert conn.execute("SELECT COUNT(*) FROM job_place_removed").fetchone()[0] == 0


def test_repair_covers_every_named_job_and_no_other(repaired):
    fix, _ = repaired
    assert {c[0] for c in fix.CHANGES} == set(BEFORE)


@pytest.mark.parametrize(
    "job_id, after",
    [
        (3217, {geo.REMOTE_EU}),
        (3341, set()),
        (1122, {geo.REMOTE_EU}),
        (1753, {"Berlin", geo.REMOTE_EU}),
        (247, {geo.REMOTE_EU}),
        (352, set()),
        (1600, set()),
        (2818, set()),
        (2819, set()),
        (2806, {geo.REMOTE_EU}),
        (3355, {"New York"}),
        (3377, set()),
        (3360, set()),
        (3371, set()),
        (789, {geo.REMOTE_EU}),
        # Germany-only remote: Berlin off, nothing added (HIR-498 is still open).
        (367, set()),
        (368, set()),
        (369, set()),
    ],
)
def test_repair_leaves_each_job_with_its_posting_places(repaired, job_id, after):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    assert _places(conn, job_id) == after
    city = conn.execute("SELECT city FROM job WHERE id = ?", (job_id,)).fetchone()[0]
    assert (city in after) if after else city is None
    removed = {
        r[0]
        for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job_id,))
    }
    assert removed == set(BEFORE[job_id]) - after
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == len(BEFORE)


def test_repair_twice_changes_nothing_more(repaired):
    fix, conn = repaired
    fix.fix(conn, commit=True)
    snapshot = {j: _places(conn, j) for j in BEFORE}
    fix.fix(conn, commit=True)
    assert {j: _places(conn, j) for j in BEFORE} == snapshot


def test_repair_does_not_add_back_a_place_removed_on_purpose(repaired):
    fix, conn = repaired
    conn.execute(
        "INSERT INTO job_place_removed (job_id, place, removed_at, reason) VALUES (?, ?, ?, ?)",
        (1753, geo.REMOTE_EU, "2026-12-01T00:00:00Z", "test"),
    )
    conn.commit()
    fix.fix(conn, commit=True)
    assert _places(conn, 1753) == {"Berlin"}


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir650.py") is None
