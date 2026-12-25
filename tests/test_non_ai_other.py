"""Dedicated hidden family `non-ai-other` for non-AI postings ejected from AI tracks (HIR-1298)."""

import shutil

import pytest

from app import admin, db, discover, ingest, pipeline, queries, scope
from app.sources import Posting

WHEN = "2026-12-20T07:00:00Z"
TEXT = (
    "Manage cloud CI/CD pipelines, Kubernetes clusters, and on-call infrastructure reliability." * 4
)


def _posting(
    title: str, location: str = "Berlin", company: str = "Acme", sid: str = "1"
) -> Posting:
    return Posting("greenhouse", sid, f"https://example.com/{sid}", company, title, location, TEXT)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def test_non_ai_other_is_hidden_not_a_career_track_and_refused_by_public_filters():
    assert ingest.NOT_AI_FAMILY == scope.NON_AI_FAMILY == "non-ai-other"
    assert scope.NON_AI_FAMILY not in scope.TRACKS
    assert scope.NON_AI_FAMILY not in scope.live_tracks()
    assert scope.NON_AI_FAMILY not in scope.incubating_tracks()
    assert scope.NON_AI_FAMILY in scope.stored_families()
    assert scope.track_places(scope.NON_AI_FAMILY) is None
    with pytest.raises(ValueError, match="bad family 'non-ai-other'"):
        queries.make_filters({}, families=["non-ai-other"])


def test_non_ai_other_is_never_queued_or_counted_as_waiting_even_with_include_held(conn):
    ai_stored = ingest.ingest_one(conn, _posting("AI Engineer", company="AcmeAI", sid="a1"), WHEN)
    swe_stored = ingest.ingest_one(
        conn, _posting("Senior Software Engineer", company="AcmeSWE", sid="s1"), WHEN
    )
    non_ai_stored = ingest.ingest_one(
        conn, _posting("Senior DevOps Engineer AI Services", company="AcmeInfra", sid="n1"), WHEN
    )
    assert (ai_stored.is_new, swe_stored.is_new, non_ai_stored.is_new) == (True, True, True)
    fams = dict(conn.execute("SELECT id, family FROM job"))
    assert fams[ai_stored.job_id] == "ai-engineer"
    assert fams[swe_stored.job_id] == "software-engineer"
    assert fams[non_ai_stored.job_id] == "non-ai-other"
    assert queries.is_public(conn, ai_stored.job_id) is True
    assert queries.is_public(conn, swe_stored.job_id) is False
    assert queries.is_public(conn, non_ai_stored.job_id) is False

    # Default queue: only AI Engineer (SWE is held on purpose, non-ai-other is never read)
    assert [r["title"] for r in pipeline.jobs_needing_extraction(conn, "v1", now=WHEN)] == [
        "AI Engineer"
    ]
    # include_held=True: includes SWE and AI, STILL excludes non-ai-other
    assert pipeline.held_count(conn, "v1", now=WHEN) == 1
    by_fam = pipeline.pending_counts_by_family(conn, "v1", include_held=True, now=WHEN)
    assert "non-ai-other" not in by_fam
    assert by_fam.get("ai-engineer") == 1
    assert by_fam.get("software-engineer") == 1
    by_place = pipeline.pending_counts_by_place(conn, "v1", include_held=True, now=WHEN)
    assert by_place.get("Berlin") == 2


def test_admin_overview_excludes_non_ai_other_and_swe_readiness_ignores_devops_goldens(conn):
    ingest.ingest_one(conn, _posting("Senior Software Engineer", sid="s1"), WHEN)
    ingest.ingest_one(conn, _posting("Senior DevOps Engineer AI Services", sid="n1"), WHEN)
    rows = admin.overview(conn, WHEN, "v1")
    track_rows = {r.name: r for r in rows if r.kind == admin.TRACK}
    assert "non-ai-other" not in track_rows
    assert track_rows["software-engineer"].stored == 1
    assert track_rows["software-engineer"].waiting == 1

    # Readiness must NOT count AI-DevOps / AI Data Engineer Goldens as software-engineer Goldens
    picks = [
        (
            "20261108T182552Z_label",
            [
                {
                    "golden_id": "golden_111",
                    "place": "Hamburg",
                    "title": "Senior DevOps Engineer mit KI- und Security-Erfahrung (m/w/d)",
                },
                {
                    "golden_id": "golden_117",
                    "place": "Hamburg",
                    "title": "Senior AI Data Engineer (all genders)",
                },
            ],
        )
    ]
    ready = admin.readiness(admin.TRACK, "software-engineer", picks, {"golden_111", "golden_117"})
    assert ready.goldens == 0


def test_discover_skips_non_ai_other_postings_safely():
    roles = [
        _posting("Senior DevOps Engineer AI Services", sid="n1"),
        _posting("AI Engineer", sid="a1"),
    ]
    assert discover.relevant_roles(roles) == ["AI Engineer (Berlin)"]


def test_065_keeps_stored_families_accepts_non_ai_other_and_preserves_indexes(tmp_path):
    upto64 = tmp_path / "upto64"
    upto64.mkdir()
    for m in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if int(m.name[:3]) <= 64:
            shutil.copy(m, upto64 / m.name)
    c = db.connect(tmp_path / "t.db")
    db.migrate(c, upto64)
    c.execute(
        "INSERT INTO job (title, description_text, first_seen, last_seen, family)"
        " VALUES ('Senior Software Engineer', 'jd', ?, ?, 'software-engineer')",
        (WHEN, WHEN),
    )
    c.commit()
    assert 65 in db.migrate(c)
    assert c.execute("SELECT family FROM job WHERE id = 1").fetchone()[0] == "software-engineer"
    c.execute("UPDATE job SET family = 'non-ai-other' WHERE id = 1")
    indexes = {
        r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'index'").fetchall()
    }
    assert {"job_family", "job_filter"} <= indexes
    with pytest.raises(db.sqlite3.IntegrityError):
        c.execute("UPDATE job SET family = 'not-a-family' WHERE id = 1")
