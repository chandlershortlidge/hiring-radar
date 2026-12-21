"""Tests for public /api/* per-IP rate limiting middleware (HIR-1265)."""

from pathlib import Path

from fastapi.testclient import TestClient

from app import api, db
from app.mcp_server import SharedCounts
from app.rate_limit import PublicApiRateLimit


def _make_client(tmp_path: Path, *, burst: int = 3, rate: float = 0.1, shared=None) -> TestClient:
    db_path = tmp_path / "test.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    conn.close()
    app = api.create_app(
        db_path=db_path,
        api_rate_burst=burst,
        api_rate_per_sec=rate,
        api_rate_shared=shared,
    )
    return TestClient(app)


def test_public_api_rate_limit_allows_normal_traffic_and_enforces_429(tmp_path: Path):
    client = _make_client(tmp_path, burst=3, rate=0.05)
    for _ in range(3):
        r = client.get("/api/stats")
        assert r.status_code == 200

    blocked = client.get("/api/stats")
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.headers["cache-control"] == "no-store"
    assert "Too many requests" in blocked.json()["detail"]


def test_public_api_rate_limit_covers_post_reads(tmp_path: Path):
    client = _make_client(tmp_path, burst=2, rate=0.05)
    for _ in range(2):
        r = client.post("/api/jobs/by-ids", json={"job_ids": []})
        assert r.status_code == 200

    blocked = client.post("/api/jobs/by-ids", json={"job_ids": []})
    assert blocked.status_code == 429


def test_public_api_rate_limit_exempts_non_public_and_static_paths(tmp_path: Path):
    client = _make_client(tmp_path, burst=1, rate=0.01)
    assert client.get("/api/stats").status_code == 200
    assert client.get("/api/stats").status_code == 429

    # Exempt paths still answer normally (not 429):
    assert client.get("/llms.txt").status_code != 429
    assert client.get("/api/me").status_code != 429
    assert client.post("/hooks/sentry", content=b"{}").status_code != 429


def test_public_api_rate_limit_shared_across_two_workers(tmp_path: Path):
    shared_file = tmp_path / "shared-limit.db"
    c1 = _make_client(tmp_path, burst=2, rate=0.01, shared=SharedCounts(shared_file))
    c2 = _make_client(tmp_path, burst=2, rate=0.01, shared=SharedCounts(shared_file))

    assert c1.get("/api/stats").status_code == 200
    assert c2.get("/api/stats").status_code == 200
    # Both workers share the same 2-request burst for the same client IP:
    assert c1.get("/api/stats").status_code == 429
    assert c2.get("/api/stats").status_code == 429


def test_public_api_rate_limit_can_be_disabled(tmp_path: Path):
    client = _make_client(tmp_path, burst=0, rate=0.0)
    for _ in range(10):
        assert client.get("/api/stats").status_code == 200


def test_public_api_rate_limit_tracks_refused_count():
    now = [100.0]

    async def ok_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    mw = PublicApiRateLimit(ok_app, burst=1, rate=1.0, clock=lambda: now[0])
    assert mw.refused == 0


def test_default_rate_limit_allows_full_robot_visitor_sweep():
    """HIR-1276: 4 sequential site-watch viewport projects fire ~250+ /api/* reads in ~20s
    from one runner IP; the default burst must clear a full sweep without 429 while still
    throttling sustained scrapers."""
    now = [100.0]

    async def ok_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    mw = PublicApiRateLimit(ok_app, clock=lambda: now[0])
    assert mw.buckets.burst >= 300
    assert mw.buckets.rate >= 10.0
    for _ in range(300):
        assert mw.buckets.take("203.0.113.10") == 0.0
    # Sustained scraper past the burst is still throttled:
    throttled = any(mw.buckets.take("203.0.113.10") > 0 for _ in range(200))
    assert throttled
