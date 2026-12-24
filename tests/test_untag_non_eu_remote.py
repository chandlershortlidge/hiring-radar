"""Stored jobs wrongly under Remote (EU) lose that place, and nothing else (HIR-455)."""

import importlib.util
from pathlib import Path

import pytest

from app import db, queries

_spec = importlib.util.spec_from_file_location(
    "untag_non_eu_remote", Path(__file__).parent.parent / "scripts" / "untag_non_eu_remote.py"
)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

NOW = "2026-11-24T00:00:00Z"
FULLSTACK = "Senior Forward Deployed AI Engineer - LLMs & RAG - Remote - USA"  # job 1826


def _add_job(
    conn,
    title,
    location_raw,
    city="Remote (EU)",
    sightings=1,
    text="jd",
    url=None,
    source="jsearch",
):
    job = conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text, "
        "first_seen, last_seen) VALUES ('Acme', ?, ?, ?, ?, ?, ?, ?)",
        (title, title.lower(), city, location_raw, text, NOW, NOW),
    ).lastrowid
    for i in range(sightings):
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (job, source, f"sid-{job}-{i}", url, NOW, NOW),
        )
    conn.commit()
    return job


def _places(conn, job):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job,))}


def _city(conn, job):
    return conn.execute("SELECT city FROM job WHERE id = ?", (job,)).fetchone()[0]


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def test_only_jobs_naming_a_non_eu_country_are_candidates(conn):
    fullstack = _add_job(conn, FULLSTACK, "Geldern; Remote (Germany)")
    us_location = _add_job(conn, "AI Engineer", "Remote (US)")
    _add_job(conn, "AI Engineer", "Remote (Germany)")  # a real Remote (EU) job
    _add_job(conn, "AI Engineer - Remote (US or Europe)", "Remote")  # names both: kept
    _add_job(conn, "AI Engineer", "Remote, Spain")  # placed differently today, but not this cleanup
    _add_job(conn, FULLSTACK, "Berlin", city="Berlin")  # never under Remote (EU)

    found = {c["id"]: c["why"] for c in script.candidates(conn)}

    assert found == {fullstack: script.TITLE, us_location: script.LOCATION}


def test_untag_removes_the_remote_place_and_nothing_else(conn):
    fullstack = _add_job(conn, FULLSTACK, "Geldern; Remote (Germany)")
    real = _add_job(conn, "AI Engineer", "Remote (Germany)")
    jobs_before = conn.execute("SELECT count(*) FROM job").fetchone()[0]

    result = script.untag(conn, commit=True)

    assert [c["id"] for c in result["fixed"]] == [fullstack]
    assert _places(conn, fullstack) == set() and _city(conn, fullstack) is None
    assert _places(conn, real) == {"Remote (EU)"} and _city(conn, real) == "Remote (EU)"
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == jobs_before
    # Out of the remote view, which is what the ticket asks for.
    clause, params = queries.job_set_clause(
        queries.Filters(cities=("Remote (EU)",)), NOW, include_legacy=True
    )
    assert [r[0] for r in conn.execute(f"SELECT j.id FROM job j WHERE {clause}", params)] == [real]
    # Safe to run twice.
    assert script.untag(conn, commit=True) == {"fixed": [], "look": []}


def test_a_dry_run_writes_nothing(conn):
    fullstack = _add_job(conn, FULLSTACK, "Geldern; Remote (Germany)")

    result = script.untag(conn)

    assert [c["id"] for c in result["fixed"]] == [fullstack]
    assert _places(conn, fullstack) == {"Remote (EU)"} and _city(conn, fullstack) == "Remote (EU)"


def test_a_job_with_another_place_keeps_it(conn):
    job = _add_job(conn, FULLSTACK, "Geldern; Remote (Germany)")
    conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, 'New York')", (job,))
    conn.commit()

    script.untag(conn, commit=True)

    assert _places(conn, job) == {"New York"} and _city(conn, job) == "New York"


def test_a_merged_job_found_by_location_alone_is_left_for_a_look(conn):
    """Only the first posting's location is stored, so another sighting may really have
    said Remote (EU). A title that names the country is the same on every sighting."""
    by_location = _add_job(conn, "AI Engineer", "Remote (US)", sightings=2)
    by_title = _add_job(conn, FULLSTACK, "Remote (Germany)", sightings=2)

    result = script.untag(conn, commit=True)

    assert [c["id"] for c in result["look"]] == [by_location]
    assert [c["id"] for c in result["fixed"]] == [by_title]
    assert _places(conn, by_location) == {"Remote (EU)"}


# --- HIR-534: the posting's text, the board's site, and the job's own office ---------------

UK_OFFICE = "This role is based in United Kingdom. Work from our United Kingdom office at least 3 days per week."
UK_SITE = "https://www.arbeitnow.co.uk/jobs/companies/honeycomb/ai-engineer-1"


def test_stored_jobs_with_non_eu_text_lose_the_tag_even_when_merged(conn):
    """The text is the employer's, the same on every sighting: no "look" for it."""
    bjak = _add_job(
        conn,
        "Android Developer - AI Finance Agent",
        "Remote (Germany)",
        text=UK_OFFICE,
        sightings=2,
    )
    clearance = _add_job(conn, "ML Engineer", "Remote", text="- Active US Security clearance")
    footer = _add_job(
        conn,
        "AI Engineer",
        "Remote (Germany)",
        text="Build.\nFind Jobs in United Kingdom on Arbeitnow",
    )
    pounds = _add_job(
        conn, "Platform Engineer", "Remote (Germany)", text="Salary: £96,400—£108,960 GBP"
    )
    real = _add_job(
        conn, "AI Engineer", "Remote (Germany)", text="Salary £90k. We hire anywhere in Europe."
    )

    result = script.untag(conn, commit=True)

    assert sorted(c["id"] for c in result["fixed"]) == [bjak, clearance, footer, pounds]
    assert {c["why"] for c in result["fixed"]} == {script.TEXT}
    assert all(_places(conn, j) == set() for j in (bjak, clearance, footer, pounds))
    assert _places(conn, real) == {"Remote (EU)"}


def test_a_job_only_ever_seen_on_the_uk_site_loses_the_tag(conn):
    """The adapter used to write "Remote (Germany)" for an empty remote posting on any site."""
    uk = _add_job(conn, "AI Engineer", "Remote (Germany)", url=UK_SITE, source="arbeitnow")
    de = _add_job(
        conn,
        "ML Engineer",
        "Remote (Germany)",
        source="arbeitnow",
        url="https://www.arbeitnow.com/jobs/companies/acme/ml-engineer-2",
    )
    employer_wrote_it = _add_job(
        conn, "Data Scientist", "Remote - Europe", url=UK_SITE, source="arbeitnow"
    )

    result = script.untag(conn, commit=True)

    assert [(c["id"], c["why"]) for c in result["fixed"]] == [(uk, script.BOARD)]
    assert _places(conn, uk) == set() and _city(conn, uk) is None
    assert _places(conn, de) == {"Remote (EU)"} and _places(conn, employer_wrote_it) == {
        "Remote (EU)"
    }


def test_a_remote_job_naming_its_berlin_office_moves_to_berlin(conn):
    """Job 1005, Hybrid Heroes: "office in Berlin Schöneberg"."""
    job = _add_job(
        conn, "AI Developer", "Remote (Germany)", text="Hybrid: our office in Berlin Schöneberg."
    )

    result = script.untag(conn, commit=True)

    assert [(c["id"], c["why"], c["city_after"]) for c in result["fixed"]] == [
        (job, script.OFFICE, "Berlin")
    ]
    assert _places(conn, job) == {"Berlin"} and _city(conn, job) == "Berlin"
    assert script.untag(conn, commit=True) == {"fixed": [], "look": []}


def test_uk_and_gbp_counts_drop_to_zero(conn):
    _add_job(conn, "Android Developer", "Remote (Germany)", text=UK_OFFICE)
    _add_job(conn, "Platform Engineer", "Remote (Germany)", text="Salary: £96,400—£108,960 GBP")
    _add_job(
        conn,
        "AI Engineer",
        "Remote (Germany)",
        text="Pay £90k. Open to the United Kingdom and Europe.",
    )

    assert script.uk_gbp_counts(conn) == {"United Kingdom": 2, "GBP": 2}
    script.untag(conn, commit=True)
    # What is left names Europe too: open to the EU, the case the ticket lets stay.
    assert script.uk_gbp_counts(conn) == {"United Kingdom": 1, "GBP": 1}


def test_a_worldwide_remote_job_from_the_uk_site_keeps_the_tag(conn):
    """HIR-575: Tether and GitLab postings from arbeitnow's UK site lost Remote (EU) on
    2026-12-02 because of the board's footer, although they are open worldwide."""
    footer = "\nFind Jobs in United Kingdom on Arbeitnow"
    tether = _add_job(
        conn,
        "AI Research Engineer - 100% Remote Worldwide",
        "Remote (Germany)",
        text="Build models." + footer,
        url=UK_SITE,
        source="arbeitnow",
    )
    gitlab = _add_job(
        conn,
        "Data Scientist",
        "Remote",
        text="GitLab hires new team members in countries around the world." + footer,
    )
    uk_only = _add_job(conn, "ML Engineer", "Remote", text="Build models." + footer)

    result = script.untag(conn, commit=True)

    assert [c["id"] for c in result["fixed"]] == [uk_only]
    assert _places(conn, tether) == {"Remote (EU)"} and _places(conn, gitlab) == {"Remote (EU)"}


def test_stored_two_part_locations_tied_to_a_non_eu_country_lose_the_tag(conn):
    """HIR-511: "Remote; United States" was read as remote naming no region."""
    us = _add_job(conn, "AI Engineer", "Remote; United States")
    canada = _add_job(conn, "AI Engineer", "Canada | Remote")
    kept = _add_job(conn, "AI Engineer", "Remote; Germany")

    result = script.untag(conn, commit=True)

    assert sorted((c["id"], c["why"]) for c in result["fixed"]) == [
        (us, script.LOCATION),
        (canada, script.LOCATION),
    ]
    assert _places(conn, us) == set() and _city(conn, us) is None
    assert _places(conn, canada) == set()
    assert _places(conn, kept) == {"Remote (EU)"}


# --- HIR-589: the removal is kept, and named jobs can be taken out too ------------------


def _removed(conn, job):
    return {
        r[0] for r in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job,))
    }


def test_untag_records_each_removal_so_a_sighting_cannot_undo_it(conn):
    from app.ingest import _add_places
    from app.sources import Posting

    fullstack = _add_job(conn, FULLSTACK, "Geldern; Remote (Germany)")
    script.untag(conn, commit=True, when=NOW)
    assert _places(conn, fullstack) == set() and _removed(conn, fullstack) == {"Remote (EU)"}
    _add_places(
        conn, fullstack, Posting("jsearch", "x", "", "Acme", "AI Engineer", "Remote, Europe", "jd")
    )
    assert _places(conn, fullstack) == set()


def test_named_jobs_lose_the_tag_whatever_the_rule_says(conn):
    """3071 Air Apps (onsite in Lisbon) and 3076 (a German freelance project) read as
    Remote (EU) by today's rule; a person named them."""
    lisbon = _add_job(
        conn,
        "AI Engineer",
        "Remote (Europe)",
        text="Fully onsite position, based at our office in Lisbon.",
    )
    london = _add_job(conn, "AI Engineer", "Remote (Europe)")
    conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, 'London')", (london,))
    kept = _add_job(conn, "AI Engineer", "Remote (Germany)")
    gone = _add_job(conn, "AI Engineer", "Berlin", city="Berlin")  # no Remote (EU) place today
    conn.commit()

    dry = script.untag(conn, ids=[lisbon, london, gone, 99999])
    assert {c["id"]: c["why"] for c in dry["fixed"]} == {
        lisbon: script.HAND,
        london: script.HAND,
        gone: script.HAND,
    }
    assert (
        _places(conn, lisbon) == {"Remote (EU)"} and _removed(conn, lisbon) == set()
    )  # rolled back

    script.untag(conn, commit=True, ids=[lisbon, london, gone], when=NOW)
    assert _places(conn, lisbon) == set() and _city(conn, lisbon) is None
    assert _places(conn, london) == {"London"} and _city(conn, london) == "London"
    assert _places(conn, gone) == {"Berlin"} and _removed(conn, gone) == {"Remote (EU)"}
    assert _places(conn, kept) == {"Remote (EU)"} and _removed(conn, kept) == set()


# --- HIR-443: required office days untagged from any board ------------------------------


def test_required_office_days_jobs_lose_remote_eu_and_keep_city(conn):
    from app.ingest import _add_places
    from app.sources import Posting

    berlin = _add_job(
        conn,
        "ML Engineer",
        "Berlin",
        text="This is a hybrid role with 3 office days a week in Berlin.",
        sightings=2,
        source="ashby",
    )
    conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, 'Berlin')", (berlin,))
    perk = _add_job(
        conn,
        "AI Engineer",
        "Berlin",
        text="We work in our Berlin office 2 days a week (optional lunch provided).",
        source="greenhouse",
    )
    conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, 'Berlin')", (perk,))
    remote_only = _add_job(
        conn,
        "AI Engineer",
        "Remote",
        text="We expect you on-site four days a week.",
        source="lever",
    )
    zero_range = _add_job(
        conn,
        "AI Engineer",
        "Remote (EU)",
        text="Fully remote across Europe; 0-2 office days a week.",
        source="ashby",
    )
    opt_after = _add_job(
        conn,
        "AI Engineer",
        "Remote (EU)",
        text="Remote across Europe. 2-3 office days a week, optional.",
        source="ashby",
    )
    conn.commit()

    dry = script.untag(conn, commit=False, when=NOW)
    assert {c["id"]: c["why"] for c in dry["fixed"]} == {
        berlin: script.OFFICE_DAYS,
        perk: script.OFFICE_DAYS,
        remote_only: script.OFFICE_DAYS,
    }
    assert _places(conn, berlin) == {"Berlin", "Remote (EU)"}
    assert _removed(conn, berlin) == set()

    jobs_before = conn.execute("SELECT COUNT(*) FROM job").fetchone()[0]
    script.untag(conn, commit=True, when=NOW)
    assert _places(conn, berlin) == {"Berlin"} and _city(conn, berlin) == "Berlin"
    assert _places(conn, perk) == {"Berlin"} and _city(conn, perk) == "Berlin"
    assert _places(conn, remote_only) == set() and _city(conn, remote_only) is None
    assert _places(conn, zero_range) == {"Remote (EU)"}
    assert _places(conn, opt_after) == {"Remote (EU)"}
    assert all(_removed(conn, j) == {"Remote (EU)"} for j in (berlin, perk, remote_only))
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == jobs_before

    # Safe to run twice and later sightings cannot put Remote (EU) back.
    assert script.untag(conn, commit=True, when=NOW) == {"fixed": [], "look": []}
    _add_places(
        conn,
        berlin,
        Posting("ashby", "twin", "https://example.com/t", "Acme", "ML Engineer", "Remote", "x"),
    )
    assert _places(conn, berlin) == {"Berlin"}


def test_untag_non_eu_remote_passes_repair_guard():
    from scripts import repair_guard

    assert repair_guard.check("untag_non_eu_remote.py") is None
