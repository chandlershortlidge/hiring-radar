"""Data Engineer as a live career track across every city (HIR-399,
decisions/2026-12-28-hir-399-data-engineer-track.md)."""

import asyncio
import json
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import api, db, flags, geo, ingest, mcp_server, poll, queries, scope
from app.ingest import family_of, in_scope_title, ingest_one
from app.sources import Posting, jsearch
from app.taxonomy import Taxonomy

DE = "data-engineer"
WHEN = "2026-12-28T07:00:00Z"
TEXT = (
    "Build and operate reliable SQL, Spark, Airflow, and dbt data pipelines on Snowflake "
    "and AWS. Strong experience with Python and data warehousing required. "
) * 5


def _posting(
    title: str = "Senior Data Engineer",
    location: str = "Berlin",
    sid: str = "1",
    company: str = "Acme",
    source: str = "greenhouse",
) -> Posting:
    return Posting(source, sid, f"https://example.com/{sid}", company, title, location, TEXT)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


# --- title pattern & scope -----------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "Data Engineer",
        "Senior Data Engineer",
        "Data Engineer (m/w/d)",
        "Data-Engineer (f/m/d)",
        "Analytics Engineer",
        "Senior Analytics Engineer (m/f/d)",
        "ETL Engineer",
        "Senior ETL Developer",
        "ETL/ELT Engineer",
        "ETL / Data Pipeline Engineer",
        "Data Pipeline Engineer",
        "Senior Data Pipelines Engineer",
        "Data Platform Engineer",
        "Staff Data Platform Engineer",
        "Senior Data Platform Engineer (Mid-Level)",
        "Sr Data Platform Engineer",
        "Interim - Azure Data Platform Engineer",
        "Dateningenieur (m/w/d)",
        "Dateningenieurin",
        "Daten-Ingenieur",
        "Data Engineer BI / Softwareentwickler BI (m/w/d)",
        "Data Engineer (Azure Databricks / Lakehouse)",
        "AI Data Engineer (Azure Databricks / Lakehouse)",
        "Senior Data Engineer - AI & Lakehouse (m/w/d)",
        # Data engineer titles with AI words land in data-engineer (no explicit AI/ML role)
        "Data Engineer – Data Warehouse & AI Foundation (m/w/d)",
        "Cloud AI & Data Engineer – Snowflake m/w/d - remote - deutschlandweit",
        "Berater Snowflake Data Engineer - AI & Data (w/m/d)",
        "Data Engineer (m/w/d) Data Platforms & AI",
        "Senior AI Data Engineer (all genders)",
        "Data Engineer / KI-Entwickler (m/w/d) – Geodaten & GIS",
        "Senior Data Engineer- Data & AI Platform (f/m/d)",
        "AI-First Analytics Engineer (m/f/d)",
        "Middle AI Analytics Engineer",
        "Senior Data Platform Engineer (AI)",
    ],
)
def test_data_engineer_titles_are_collected_and_filed_as_data_engineer(title):
    assert in_scope_title(title) is True
    assert family_of(title) == DE


@pytest.mark.parametrize(
    "title",
    [
        "Data Analyst",
        "Senior Data Analyst (m/w/d)",
        "Data Analyst / ETL",
        "BI Analyst",
        "Senior BI Analyst (f/m/d)",
        "BI Analyst / ETL Engineer",
        "Business Intelligence Analyst",
        "Pre-Sales Data Engineer",
        "Sales Engineer - Data",
        "Data Sales Engineer",
    ],
)
def test_excluded_and_sales_titles_are_not_collected(title):
    assert in_scope_title(title) is False


@pytest.mark.parametrize(
    "title,expected",
    [
        # Data Scientist stays its own family even alongside data engineering words
        ("Data Scientist", "data-scientist"),
        ("Data Scientist / Data Engineer", "data-scientist"),
        ("Senior Data Scientist, Data Platform Engineer", "data-scientist"),
        # BI Analyst with Developer falls to software-engineer, never data-engineer
        ("BI Analyst / ETL Developer", "software-engineer"),
        # Forward Deployed Engineer decides first
        ("Forward Deployed Data Engineer", "forward-deployed-engineer"),
        ("Forward Deployed Analytics Engineer", "forward-deployed-engineer"),
        ("FDE - Data Engineer", "forward-deployed-engineer"),
        # Boundary with ML Platform: pipelines/platforms for models -> ml-platform
        ("ML Platform Engineer", "ml-platform"),
        ("MLOps Engineer", "ml-platform"),
        ("Machine Learning Platform Engineer", "ml-platform"),
        ("MLOps & Data Engineer", "ml-platform"),
        ("ML Platform & Data Platform Engineer", "ml-platform"),
        ("ML Platforms & Data Engineer", "ml-platform"),
        ("ML Infra & Data Engineer", "ml-platform"),
        ("ML Infrastructure & Data Engineer", "ml-platform"),
        ("Machine Learning Infrastructure & Data Engineer", "ml-platform"),
        ("Machine Learning Platform & Data Engineer", "ml-platform"),
        ("Senior Data Engineer (ML Infrastructure)", "ml-platform"),
        # Explicit AI/ML role titles stay in their track
        ("Senior Data Engineer* / Machine Learning Engineer*", "ml-engineer"),
        ("Machine Learning Scientist / Data Engineer", "ml-engineer"),
        ("Senior AI Engineer – Data & ETL Pipelines (gn)", "ai-engineer"),
        ("Research Engineer, Data Engineering for LLMs", "research"),
        ("Seattle ML Engineer", "ml-engineer"),
        # Plain software platform engineer (not data platform) stays software-engineer
        ("Platform Engineer, Payments", "software-engineer"),
        # Non-DE lakehouse titles, trainer gigs, and paid panels (with or without AI words) stay non-ai-other
        ("DATA AI ENGINEER (M/F/D) || AZURE DATABRICKS / LAKEHOUSE", "non-ai-other"),
        ("AI Lakehouse Architect", "non-ai-other"),
        ("Data Engineer - AI Training (Freelance)", "non-ai-other"),
        ("Data Engineer, Paid Expert Panel", "non-ai-other"),
        ("AI Data Engineer, Paid Expert Panel", "non-ai-other"),
    ],
)
def test_precedence_and_boundary_with_other_tracks(title, expected):
    assert family_of(title) == expected


def test_data_engineer_is_live_everywhere_and_reads_now():
    track = scope.TRACKS[DE]
    assert track.state == scope.LIVE
    assert track.read == scope.READ_NOW
    assert track.places is None
    assert DE in scope.live_tracks()
    assert DE in queries.FAMILIES
    assert DE in ingest.FAMILIES
    assert DE in ingest.STORED_FAMILIES
    assert flags.FAMILY_LABELS[DE] == "Data Engineer"


def test_data_engineer_ingests_in_every_live_city_and_is_public(conn):
    for i, place in enumerate(("Berlin", "New York, NY", "San Francisco, CA", "London", "Munich")):
        stored = ingest_one(
            conn,
            _posting(title="Senior Data Engineer", location=place, sid=f"de-{i}", company=f"Co{i}"),
            WHEN,
        )
        assert stored.is_new
        row = conn.execute("SELECT family FROM job WHERE id = ?", (stored.job_id,)).fetchone()
        assert row["family"] == DE
        assert queries.is_public(conn, stored.job_id) is True


# --- API & MCP filter acceptance -----------------------------------------------------------


def test_api_and_mcp_accept_data_engineer_filter(tmp_path, monkeypatch):
    db_path = tmp_path / "t.db"
    c = db.connect(db_path)
    db.migrate(c)
    stored = ingest_one(c, _posting(title="Senior Data Engineer", location="Berlin"), WHEN)
    assert stored.is_new
    c.execute(
        "UPDATE job SET extracted_version = 'v1', read_version = 'v1' WHERE id = ?",
        (stored.job_id,),
    )
    c.execute(
        "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text, taxonomy_version,"
        " extractor_version) VALUES (?, 'python', 'required', 'Python', 1, 'v1')",
        (stored.job_id,),
    )
    c.commit()
    c.close()

    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))
    monkeypatch.setattr("app.api.now_iso", lambda: WHEN)
    app_inst = api.create_app(db_path=db_path)
    with TestClient(app_inst) as client:
        resp = client.get("/api/jobs", params={"family": DE, "city": "Berlin"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["jobs"][0]["family"] == DE
        skills_resp = client.get("/api/skills", params={"family": DE, "city": "Berlin"})
        assert skills_resp.status_code == 200
        assert skills_resp.json()["total"] == 1

    server = mcp_server.build_server(db_path, Taxonomy.load(), lambda: WHEN)
    raw = asyncio.run(server.call_tool("search_jobs", {"family": [DE], "city": ["Berlin"]}))
    data = json.loads(raw.content[0].text)
    assert data["total"] == 1
    assert data["jobs"][0]["family"] == DE


# --- migration 068 -------------------------------------------------------------------------


def test_068_keeps_stored_families_accepts_data_engineer_and_preserves_indexes(tmp_path):
    upto67 = tmp_path / "upto67"
    upto67.mkdir()
    for m in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if int(m.name[:3]) <= 67:
            shutil.copy(m, upto67 / m.name)
    c = db.connect(tmp_path / "t.db")
    db.migrate(c, upto67)
    c.execute(
        "INSERT INTO job (title, description_text, first_seen, last_seen, family)"
        " VALUES ('Senior Data Engineer', 'jd', ?, ?, 'non-ai-other')",
        (WHEN, WHEN),
    )
    c.commit()
    assert 68 in db.migrate(c)
    assert c.execute("SELECT family FROM job WHERE id = 1").fetchone()[0] == "non-ai-other"
    c.execute("UPDATE job SET family = 'data-engineer' WHERE id = 1")
    indexes = {
        r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'index'").fetchall()
    }
    assert {"job_family", "job_filter"} <= indexes
    filter_sql = c.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = 'job_filter'"
    ).fetchone()[0]
    assert "unreadable_version" in filter_sql
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("UPDATE job SET family = 'not-a-family' WHERE id = 1")


# --- JSearch collection & budget headroom --------------------------------------------------


def test_data_engineer_jsearch_feeds_cover_every_live_place_within_budget():
    feeds = [f for f in poll.load_feeds() if f["type"] == jsearch.SOURCE and f.get("enabled", True)]
    searches = {f["search"] for f in feeds}
    for place in scope.live_places():
        if place == geo.REMOTE_EU:
            assert {"remote data engineer", "remote analytics engineer"} <= searches
        else:
            assert {f"data engineer in {place}", f"analytics engineer in {place}"} <= searches, (
                place
            )
    assert all(f.get("num_pages", 1) == 1 for f in feeds)
    assert len(feeds) * 31 <= jsearch.MONTHLY_CAP * 0.8
