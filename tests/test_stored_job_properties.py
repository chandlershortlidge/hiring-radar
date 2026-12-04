"""Rules every stored job must keep, whatever the feeds send (HIR-494).

Hypothesis plays the feeds: it generates days of fetches from boards and country-wide
sources, with repeats, respellings, markup, blank companies and postings already dropped,
and each fetch goes through the real collector into a migrated database. The rules are
the ones past bugs broke at the moment of storing:

* a job with no company could never be matched as a duplicate (HIR-173, HIR-198, HIR-207);
* a posting stored as markup showed as raw HTML (HIR-420);
* a posting dropped for reading blank twice was re-added by its feed the next day and
  read twice again (HIR-176);
* a job's family is its title's family, and its city the first place its posting names;
* a repost is counted only from a board, whose fetch is the whole board (HIR-6);
* a read handed a list of jobs reads only those, and an empty list reads none, never the
  whole queue (HIR-426).

One migrated database is copied in memory for each generated input, as in
tests/test_related_skills_properties.py.
"""

import pytest
from hypothesis import event, given, strategies as st

from app import db, dedup, geo, html_text, ingest, pipeline
from app.sources import Posting

SOURCES = ("greenhouse", "ashby", "arbeitnow", "jsearch")
COMPANIES = (
    "Acme GmbH",
    "acme",
    "ACME  GmbH",
    "Zeta Global",
    "",
    "  ",
    "-",
    "GmbH",
    None,
    "Logen.ai",
)
TITLES = (
    "AI Engineer",
    "Senior AI Engineer (m/w/d)",
    "ML Engineer",
    "Data Scientist",
    "Applied Scientist",
    "MLOps Engineer",
    "Sales Engineer, AI",
)
LOCATIONS = ("Berlin", "Berlin; Munich", "Remote (EU)", "Remote", "Munich, Germany", "New York, NY")
TEXTS = (
    "We build agents in Python.",
    "<p>We build <strong>RAG</strong> systems.</p><ul><li>Python</li></ul>",
    "&lt;p&gt;Escaped markup&lt;/p&gt;&lt;p&gt;again&lt;/p&gt;",
    "Fully remote team. LLM evals.",
)
DAYS = ("2026-11-01T07:00:00Z", "2026-11-02T07:00:00Z", "2026-11-03T07:00:00Z")

posting = st.builds(
    Posting,
    st.sampled_from(SOURCES),
    st.sampled_from(("1", "2", "3", "4")),
    st.just("https://example.com/job"),
    st.sampled_from(COMPANIES),
    st.sampled_from(TITLES),
    st.sampled_from(LOCATIONS),
    st.sampled_from(TEXTS),
)
fetches = st.lists(st.lists(posting, min_size=1, max_size=4), min_size=1, max_size=len(DAYS))
dropped = st.lists(
    st.tuples(st.sampled_from(SOURCES), st.sampled_from(("1", "2"))), max_size=2, unique=True
)


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    conn = db.connect(tmp_path_factory.mktemp("stored") / "template.db")
    db.migrate(conn)
    conn.commit()
    yield conn
    conn.close()


@given(fetches, dropped, st.lists(st.integers(1, 12), max_size=4, unique=True))
def test_every_stored_job_keeps_the_storing_rules(template, days, dropped_ids, named):
    conn = db.connect(":memory:")
    try:
        template.backup(conn)
        with conn:
            conn.executemany(
                "INSERT INTO dropped_posting VALUES (?, ?, 'v1', ?)",
                [(s, i, DAYS[0]) for s, i in dropped_ids],
            )
        for day, fetch in zip(DAYS, days):
            # One fetch per source per day, as the collector runs them.
            for source in SOURCES:
                ingest.ingest(conn, [p for p in fetch if p.source == source], when=day)

        jobs = conn.execute("SELECT * FROM job").fetchall()
        event("jobs stored" if jobs else "nothing stored")
        for job in jobs:
            assert dedup.company_key(job["company"]), job["company"]
            assert not html_text.looks_like_markup(job["description_text"])
            assert job["family"] == ingest.family_of(job["title"])
            assert job["city"] == geo.place_of(
                job["location_raw"], job["title"], job["description_text"]
            )
            assert job["first_seen"] <= job["last_seen"]
            assert not ingest.sales_title(job["title"])
            sources = {
                r[0]
                for r in conn.execute("SELECT source FROM job_source WHERE job_id=?", (job["id"],))
            }
            if not sources & set(ingest.REPOST_SOURCES):
                assert job["repost_count"] == 0
        stored_ids = set(conn.execute("SELECT source, source_job_id FROM job_source").fetchall())
        assert not {tuple(r) for r in stored_ids} & set(dropped_ids)

        waiting = pipeline.pending_jobs(conn, "v-next", job_ids=named)
        assert {r["id"] for r in waiting} <= set(named)
        assert pipeline.pending_count(conn, "v-next", job_ids=named) == len(waiting)
    finally:
        conn.close()
