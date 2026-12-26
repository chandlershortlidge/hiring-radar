"""Tests for HIR-667 / HIR-502: dropping snippet-only aggregators."""

from pathlib import Path

import pytest

from app import check, db, ingest, invariants
from app import queries as q
from app.sources import Posting, jsearch, registry

NOW = "2026-12-26T12:00:00Z"


def _conn(tmp_path: Path):
    conn = db.connect(tmp_path / "test.db")
    db.migrate(conn)
    return conn


def _posting(
    url: str, *, source: str = "jsearch", text: str = "AI Engineer role in Berlin."
) -> Posting:
    return Posting(
        source=source,
        source_job_id=f"id-{url}",
        url=url,
        company="Acme AI",
        title="AI Engineer",
        location_raw="Berlin, Germany",
        description_text=text,
        posted_at=NOW,
    )


def _insert_job(conn, job_id: int, urls: list[tuple[str, str | None]], company: str = "Acme AI"):
    conn.execute(
        """
        INSERT INTO job (id, company, title, description_text, first_seen, last_seen,
                         extracted_version, read_version, family)
        VALUES (?, ?, 'AI Engineer', ?, ?, ?, 'x2-v1', 'x2-v1', 'ai-engineer')
        """,
        (job_id, company, "x" * 1600, NOW, NOW),
    )
    conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, 'Berlin')", (job_id,))
    for idx, (source, url) in enumerate(urls):
        conn.execute(
            """
            INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (job_id, source, f"s-{job_id}-{idx}", url, NOW, NOW),
        )


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.jobleads.com/us/job/1", "jobleads.com"),
        ("https://de.jobleads.com/de/job/1", "jobleads.com"),
        ("https://jobleads.com", "jobleads.com"),
        ("https://jobleads.com:443/x", "jobleads.com"),
        ("https://jobleads.com?a=1", "jobleads.com"),
        ("https://jobleads.com#top", "jobleads.com"),
        ("https://user@jobleads.com/x", "jobleads.com"),
        ("https://jobleads.com./x", "jobleads.com"),
        ("//jobleads.com/us/job/1", "jobleads.com"),
        ("https://us.trabajo.org/job/1", "us.trabajo.org"),
        ("https://www.us.trabajo.org/job/1", "us.trabajo.org"),
        ("https://talents.vaia.com/companies/acme/berlin/1", "talents.vaia.com"),
        ("https://de.trabajo.org/job/1", None),
        ("https://fakejobleads.com/x", None),
        ("https://not-jobleads.com/x", None),
        ("https://example.com/jobleads.com", None),
        ("https://example.com?ref=https://jobleads.com/1", None),
        ("https://example.com/foo.jobleads.com/1", None),
        ("https://boards.greenhouse.io/acme/1", None),
        ("http://[invalid", None),
        ("", None),
        (None, None),
    ],
)
def test_dropped_snippet_site_matches_host_only(url, expected):
    assert ingest.dropped_snippet_site(url) == expected


def test_ingest_stops_and_check_reason_for_dropped_snippet_sites(tmp_path: Path):
    conn = _conn(tmp_path)
    try:
        for url in (
            "https://www.jobleads.com/de/job/ai-eng--berlin--e123",
            "https://us.trabajo.org/job/123",
            "https://talents.vaia.com/companies/acme/berlin/1",
        ):
            p = _posting(url)
            assert ingest.screen(p) == ingest.SKIPPED_BLOCKED
            assert ingest.ingest_one(conn, p, NOW).kind == ingest.SKIPPED_BLOCKED
            msg = check._why_stopped(ingest.SKIPPED_BLOCKED, p)
            assert "snippet-only aggregator" in msg and ingest.dropped_snippet_site(url) in msg

        # Mentioning jobleads.com only in posting text does not drop a direct-employer posting.
        direct = _posting(
            "https://boards.greenhouse.io/acme/jobs/99",
            source="greenhouse",
            text="AI Engineer in Berlin. Previously posted on jobleads.com.",
        )
        assert ingest.dropped_snippet_site(direct.url) is None
        assert ingest.screen(direct) is None
    finally:
        conn.close()


def test_public_clause_hides_only_pure_snippet_jobs_and_invariants_ignore_them(tmp_path: Path):
    conn = _conn(tmp_path)
    try:
        # Hidden: pure snippet-aggregator jobs (single or multiple snippet sightings)
        _insert_job(conn, 1, [("jsearch", "https://www.jobleads.com/de/job/1")])
        _insert_job(
            conn,
            2,
            [
                ("jsearch", "https://us.trabajo.org/job/2"),
                ("jsearch", "https://talents.vaia.com/companies/acme/berlin/2"),
            ],
        )
        _insert_job(conn, 3, [("jsearch", "https://jobleads.com:443/x")])
        _insert_job(conn, 4, [("jsearch", "https://user@jobleads.com/x")])
        _insert_job(conn, 5, [("jsearch", "https://jobleads.com./x")])
        _insert_job(conn, 6, [("jsearch", "//jobleads.com/us/job/6")])

        # Visible: multi-source job with a direct board or non-snippet sighting
        _insert_job(
            conn,
            10,
            [
                ("jsearch", "https://www.jobleads.com/de/job/10"),
                ("greenhouse", "https://boards.greenhouse.io/acme/jobs/10"),
            ],
        )
        # Visible: multi-source job with a manual paste (url=NULL)
        _insert_job(
            conn,
            11,
            [
                ("jsearch", "https://www.jobleads.com/de/job/11"),
                ("paste", None),
            ],
        )
        # Visible: non-dropped subdomain / lookalike / query param / direct board
        _insert_job(conn, 12, [("jsearch", "https://de.trabajo.org/job/12")])
        _insert_job(conn, 13, [("jsearch", "https://fakejobleads.com/job/13")])
        _insert_job(conn, 14, [("jsearch", "https://example.com?ref=https://jobleads.com/14")])
        _insert_job(conn, 15, [("greenhouse", "https://boards.greenhouse.io/acme/jobs/15")])
        conn.commit()

        for hidden_id in (1, 2, 3, 4, 5, 6):
            assert not q.is_public(conn, hidden_id), f"expected job {hidden_id} hidden"
        for visible_id in (10, 11, 12, 13, 14, 15):
            assert q.is_public(conn, visible_id), f"expected job {visible_id} visible"

        # Historical snippet rows must not trip the fake/scam-site invariant.
        assert invariants.blocked_site(conn) == []
    finally:
        conn.close()


def test_jsearch_registry_passes_default_exclude_publishers(monkeypatch):
    seen = {}

    def fake_fetch_raw(query, country, date_posted, num_pages, api_key, host, exclude_publishers):
        seen["query"] = query
        seen["exclude_publishers"] = exclude_publishers
        return {"status": "OK", "data": []}

    monkeypatch.setattr(jsearch, "fetch_raw", fake_fetch_raw)
    registry._jsearch({"search": "AI engineer in Berlin", "country": "de", "date_posted": "week"})
    assert seen["exclude_publishers"] == jsearch.DEFAULT_EXCLUDE_PUBLISHERS
    assert "Trabajo.org" not in jsearch.DEFAULT_EXCLUDE_PUBLISHERS
    url, _ = jsearch.request(
        "AI engineer",
        "de",
        "week",
        1,
        1,
        "rapidapi",
        "k",
        exclude_publishers=jsearch.DEFAULT_EXCLUDE_PUBLISHERS,
    )
    assert "exclude_job_publishers=JobLeads%2CTalents.vaia" in url
