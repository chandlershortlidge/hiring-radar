"""Tests for daily site speed and uptime from Sentry EU and the /admin Site speed section (HIR-789)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from app import __main__ as cli
from app import admin, db, site_speed
from app.api import create_app
from tests.test_api import TAX


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "speed.db")
    db.migrate(c)
    yield c
    c.close()


# --- schema, privacy, and baseline seeding -------------------------------------------------


def test_migration_058_stores_no_visitor_columns(conn):
    """Only dates, route addresses, counts, latency percentiles, markers, and uptime aggregates."""
    speed_cols = {r["name"] for r in conn.execute("PRAGMA table_info(site_speed_day)")}
    marker_cols = {r["name"] for r in conn.execute("PRAGMA table_info(site_speed_marker)")}
    uptime_cols = {r["name"] for r in conn.execute("PRAGMA table_info(site_uptime_day)")}
    assert speed_cols == {
        "day",
        "address",
        "sampled_requests",
        "p50_ms",
        "p95_ms",
        "p99_ms",
        "source",
    }
    assert marker_cols == {"id", "day", "label"}
    assert uptime_cols == {"day", "pass_share", "outage_count", "down_minutes", "outage_notes"}


def test_migration_058_seeds_marker_baseline_and_week_after(conn):
    markers = conn.execute("SELECT day, label FROM site_speed_marker").fetchall()
    assert [(m["day"], m["label"]) for m in markers] == [
        ("2026-12-13", "Server memory doubled, 13 Dec 2026")
    ]

    view = site_speed.build_admin_view(conn, "2026-12-22T10:00:00Z")
    assert view is not None
    assert view.has_sentry_data is False
    assert (view.before_start, view.before_end) == ("2026-12-06", "2026-12-12")
    assert (view.recent_start, view.recent_end) == ("2026-12-14", "2026-12-20")

    by_addr = {r.address: r for r in view.rows}
    # Exact 13 Dec baseline numbers
    assert by_addr["/api/skills"].before == site_speed.PeriodStats(11710, 442.0, 10014.0)
    assert by_addr["/api/jobs/counts"].before == site_speed.PeriodStats(5675, 1919.0, 36251.0)
    assert by_addr["/{path}"].before == site_speed.PeriodStats(4920, 14.0, 3991.0)
    assert by_addr["/api/stats"].before == site_speed.PeriodStats(2465, 1590.0, 35226.0)

    # Exact 20 Dec week-after numbers
    assert by_addr["/api/skills"].recent == site_speed.PeriodStats(120840, 8.0, 247.0)
    assert by_addr["/api/jobs/places"].recent == site_speed.PeriodStats(93240, 6.0, 76.0)
    assert by_addr["/api/jobs/places"].before is None
    assert by_addr["/api/jobs/counts"].recent == site_speed.PeriodStats(64210, 7.0, 1435.0)
    assert by_addr["/{path}"].recent == site_speed.PeriodStats(67715, 4.0, 29.0)

    # Top 5 busiest addresses in the after week
    assert [s.address for s in view.trend_series] == [
        "/api/skills",
        "/api/jobs/places",
        "/{path}",
        "/api/jobs/counts",
        "/api/jobs/{job_id}",
    ]


# --- Sentry events & uptime parsing (mocked replies) ---------------------------------------


def test_events_url_uses_eu_host_spans_dataset_and_both_projects():
    url = site_speed.events_url("2026-12-21")
    parsed = urllib.parse.urlsplit(url)
    qs = urllib.parse.parse_qs(parsed.query)
    assert parsed.scheme == "https" and parsed.netloc == "de.sentry.io"
    assert parsed.path == "/api/0/organizations/hiring-radar/events/"
    assert qs["dataset"] == ["spans"]
    assert qs["start"] == ["2026-12-21T00:00:00Z"]
    assert qs["end"] == ["2026-12-22T00:00:00Z"]
    assert set(qs["field"]) == {
        "transaction",
        "count()",
        "p50(span.duration)",
        "p95(span.duration)",
        "p99(span.duration)",
    }
    q = qs["query"][0]
    assert "is_transaction:true" in q
    assert "!transaction:/assets/*" in q
    assert "!transaction:/mcp*" in q
    assert "hiring-radar-web" in q and "hiring-radar" in q


def test_parse_speed_events_filters_assets_mcp_localhost_and_stores_p99():
    payload = {
        "data": [
            {
                "transaction": "/api/skills",
                "count()": 1200,
                "p50(span.duration)": 9.4,
                "p95(span.duration)": 210.2,
                "p99(span.duration)": 888.8,
            },
            {
                "transaction": "/{path:path}?utm_source=secret",
                "count()": 300,
                "p50(span.duration)": 4.0,
                "p95(span.duration)": 25.0,
                "p99(span.duration)": 90.0,
            },
            {
                "transaction": "/{path}",
                "count()": 100,
                "p50(span.duration)": 8.0,
                "p95(span.duration)": 45.0,
                "p99(span.duration)": 130.0,
            },
            {
                "transaction": "/assets/index-abc.js",
                "count()": 5000,
                "p50(span.duration)": 1.0,
                "p95(span.duration)": 5.0,
                "p99(span.duration)": 10.0,
            },
            {
                "transaction": "/mcp",
                "count()": 50,
                "p50(span.duration)": 90000.0,
                "p95(span.duration)": 180000.0,
                "p99(span.duration)": 240000.0,
            },
            {
                "transaction": "http://127.0.0.1:8000/assets/app.css",
                "count()": 80,
                "p50(span.duration)": 2.0,
                "p95(span.duration)": 6.0,
                "p99(span.duration)": 9.0,
            },
        ]
    }
    rows = site_speed.parse_speed_events("2026-12-21", payload)
    assert [r.address for r in rows] == ["/api/skills", "/{path}"]
    assert rows[0] == site_speed.SpeedRow(
        day="2026-12-21",
        address="/api/skills",
        sampled_requests=1200,
        p50_ms=9.4,
        p95_ms=210.2,
        p99_ms=888.8,
        source="sentry",
    )
    # /{path:path} and /{path} merged with weighted averages; query string stripped
    assert rows[1].sampled_requests == 400
    assert rows[1].p50_ms == 5.0
    assert rows[1].p95_ms == 30.0
    assert rows[1].p99_ms == 100.0


def test_uptime_checks_url_and_outage_detection():
    url = site_speed.uptime_checks_url("2026-12-21")
    assert (
        "https://de.sentry.io/api/0/projects/hiring-radar/hiring-radar/uptime/2881923/checks/"
        in url
    )

    # Before 13 Dec: never fetched or parsed
    assert site_speed.parse_uptime_payload("2026-12-12", [{"status": "ok"}]) is None

    # 2 consecutive failures is NOT an outage; 4 consecutive failures IS 1 outage (4 min down)
    checks = [
        {"scheduledCheckTime": "2026-12-21T01:00:00Z", "status": "ok"},
        {"scheduledCheckTime": "2026-12-21T01:01:00Z", "status": "failure"},
        {"scheduledCheckTime": "2026-12-21T01:02:00Z", "status": "failure"},
        {"scheduledCheckTime": "2026-12-21T01:03:00Z", "status": "ok"},
        {"scheduledCheckTime": "2026-12-21T02:00:00Z", "status": "failure"},
        {"scheduledCheckTime": "2026-12-21T02:01:00Z", "status": "failure"},
        {"scheduledCheckTime": "2026-12-21T02:02:00Z", "status": "failure"},
        {"scheduledCheckTime": "2026-12-21T02:03:00Z", "status": "failure"},
        {"scheduledCheckTime": "2026-12-21T02:04:00Z", "status": "ok"},
        {"scheduledCheckTime": "2026-12-21T02:05:00Z", "status": "ok"},
    ]
    up = site_speed.parse_uptime_payload("2026-12-21", {"data": checks})
    assert up is not None
    assert up.day == "2026-12-21"
    assert up.pass_share == pytest.approx(0.4)
    assert up.outage_count == 1
    assert up.down_minutes == 4.0
    notes = json.loads(up.outage_notes or "[]")
    assert len(notes) == 1 and notes[0]["minutes"] == 4


def test_fetch_uptime_day_handles_404_gracefully():
    def raise_404(url, token):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)  # type: ignore[arg-type]

    assert site_speed.fetch_uptime_day("2026-12-21", "tok", get_json=raise_404) is None


# --- daily sync, backfill, idempotency, and CLI --------------------------------------------


def test_daily_sync_backfills_on_first_run_and_syncs_yesterday_after(conn):
    speed_calls: list[str] = []
    uptime_calls: list[str] = []

    def fake_speed(day: str) -> list[site_speed.SpeedRow]:
        speed_calls.append(day)
        # Sentry still holds 2026-12-20 and 2026-12-21, but has dropped older days
        if day in ("2026-12-20", "2026-12-21"):
            return [
                site_speed.SpeedRow(
                    day=day,
                    address="/api/skills",
                    sampled_requests=18000,
                    p50_ms=7.0,
                    p95_ms=200.0,
                    p99_ms=777.0,
                )
            ]
        return []

    def fake_uptime(day: str) -> site_speed.UptimeDay | None:
        uptime_calls.append(day)
        if day in ("2026-12-20", "2026-12-21"):
            return site_speed.UptimeDay(day, 0.997, 1, 4.0, None)
        return None

    # First run: backfills and replaces 2026-12-20 seed row with live Sentry row,
    # while preserving 2026-12-06..2026-12-12 baseline seed rows.
    first = site_speed.daily_sync(conn, "2026-12-22", fake_speed, fake_uptime, max_backfill_days=25)
    assert first.days_synced == 2
    assert first.speed_rows == 2
    assert first.uptime_days == 2
    assert first.errors == []
    assert all(d >= "2026-12-13" for d in uptime_calls)

    # Verify 2026-12-20 was overwritten with source='sentry' and p99 stored
    r20 = conn.execute(
        "SELECT sampled_requests, p99_ms, source FROM site_speed_day"
        " WHERE day = '2026-12-20' AND address = '/api/skills'"
    ).fetchone()
    assert (r20["sampled_requests"], r20["p99_ms"], r20["source"]) == (18000, 777.0, "sentry")

    # Verify 2026-12-06 baseline seed row is still preserved
    r06 = conn.execute(
        "SELECT source FROM site_speed_day WHERE day = '2026-12-06' AND address = '/api/skills'"
    ).fetchone()
    assert r06["source"] == "seed"

    # Re-running backfill is idempotent: skips days that already have both speed and uptime
    speed_calls.clear()
    uptime_calls.clear()
    again = site_speed.backfill(conn, "2026-12-22", fake_speed, fake_uptime, max_days=2)
    assert (
        again.skipped_days == 2
        and again.days_synced == 0
        and speed_calls == []
        and uptime_calls == []
    )

    # Subsequent daily_sync on the next day only queries yesterday (2026-12-22)
    speed_calls.clear()
    uptime_calls.clear()
    next_run = site_speed.daily_sync(conn, "2026-12-23", fake_speed, fake_uptime)
    assert speed_calls == ["2026-12-22"]
    assert uptime_calls == ["2026-12-22"]
    assert next_run.days_synced == 0


def test_partial_failure_during_first_run_backfill_recovers_on_next_daily_sync(conn):
    """If fetch_uptime fails with HTTP 429/500 or fetch_speed times out mid-backfill,
    speed rows already fetched are kept, errors are sanitized (no token leaked), backfill is
    not marked complete, and the next daily_sync retries only the missing uptime/speed days."""
    secret = "sntryu_secret_token_never_leak"
    fail_phase = {"active": True}
    speed_calls: list[str] = []
    uptime_calls: list[str] = []

    def fake_speed(day: str) -> list[site_speed.SpeedRow]:
        speed_calls.append(day)
        if fail_phase["active"] and day == "2026-12-19":
            raise TimeoutError(f"timed out with {secret}")
        if day in ("2026-12-19", "2026-12-20", "2026-12-21"):
            return [
                site_speed.SpeedRow(
                    day=day,
                    address="/api/skills",
                    sampled_requests=12000,
                    p50_ms=8.0,
                    p95_ms=210.0,
                    p99_ms=650.0,
                )
            ]
        return []

    def fake_uptime(day: str) -> site_speed.UptimeDay | None:
        uptime_calls.append(day)
        if fail_phase["active"] and day == "2026-12-21":
            raise urllib.error.HTTPError(
                f"https://de.sentry.io/uptime?token={secret}",
                429,
                f"Too Many Requests ({secret})",
                {},  # type: ignore[arg-type]
                None,
            )
        if fail_phase["active"] and day == "2026-12-20":
            raise urllib.error.HTTPError(
                "https://de.sentry.io/uptime",
                500,
                "Internal Server Error",
                {},  # type: ignore[arg-type]
                None,
            )
        if day in ("2026-12-19", "2026-12-20", "2026-12-21"):
            return site_speed.UptimeDay(day, 0.999, 0, 0.0, None)
        return None

    # First run: day 1 (2026-12-21) stores speed, fails uptime 429; day 2 fails uptime 500;
    # day 3 (2026-12-19) times out on speed.
    first = site_speed.daily_sync(conn, "2026-12-22", fake_speed, fake_uptime, max_backfill_days=5)
    assert first.days_synced == 2
    assert first.uptime_days == 1  # 2026-12-19 uptime succeeded even though speed timed out
    assert "2026-12-21 uptime: HTTP 429" in first.errors
    assert "2026-12-20 uptime: HTTP 500" in first.errors
    assert "2026-12-19 speed: TimeoutError" in first.errors
    assert all(secret not in e for e in first.errors)
    assert site_speed.has_sentry_rows(conn, "2026-12-21")
    assert not site_speed.has_uptime_row(conn, "2026-12-21")
    assert not site_speed._backfill_completed(conn)

    # Next run after Sentry recovers: daily_sync re-runs backfill, skips already-stored speed
    # on 2026-12-21 and 2026-12-20, recovers their missing uptime rows, and fetches 2026-12-19 speed.
    fail_phase["active"] = False
    speed_calls.clear()
    uptime_calls.clear()
    second = site_speed.daily_sync(conn, "2026-12-22", fake_speed, fake_uptime, max_backfill_days=5)
    assert second.errors == []
    assert "2026-12-21" not in speed_calls and "2026-12-20" not in speed_calls
    assert "2026-12-19" in speed_calls
    assert "2026-12-21" in uptime_calls and "2026-12-20" in uptime_calls
    assert "2026-12-19" not in uptime_calls  # already stored on first run
    assert site_speed.has_uptime_row(conn, "2026-12-21")
    assert site_speed.has_uptime_row(conn, "2026-12-20")
    assert site_speed.has_sentry_rows(conn, "2026-12-19")
    assert site_speed._backfill_completed(conn)

    # Now that backfill completed cleanly, the following day's daily_sync only fetches yesterday.
    speed_calls.clear()
    uptime_calls.clear()
    third = site_speed.daily_sync(conn, "2026-12-23", fake_speed, fake_uptime, max_backfill_days=5)
    assert speed_calls == ["2026-12-22"]
    assert uptime_calls == ["2026-12-22"]
    assert third.errors == []


def test_systemd_site_speed_service_waits_for_network_online():
    from pathlib import Path

    unit = (
        Path(__file__).resolve().parent.parent / "deploy" / "hiring-radar-site-speed.service"
    ).read_text()
    assert "After=network-online.target" in unit
    assert "Wants=network-online.target" in unit


def test_cli_site_speed_sync_skips_cleanly_without_token(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "DB_PATH", tmp_path / "cli.db")
    monkeypatch.delenv("SENTRY_AUTH_TOKEN", raising=False)
    cli.main(["site-speed-sync"])
    out = capsys.readouterr().out
    assert "SENTRY_AUTH_TOKEN is not set" in out


# --- /admin page rendering & token privacy -------------------------------------------------


def test_admin_page_renders_site_speed_labels_marker_uptime_and_hides_p99_and_token(
    tmp_path, monkeypatch
):
    path = tmp_path / "admin_speed.db"
    c = db.connect(path)
    db.migrate(c)
    # Add a live Sentry day with a distinctive p99 value (98765 ms) and an outage day
    site_speed.store_speed_day(
        c,
        "2026-12-21",
        [
            site_speed.SpeedRow(
                day="2026-12-21",
                address="/api/skills",
                sampled_requests=15000,
                p50_ms=9.0,
                p95_ms=220.0,
                p99_ms=98765.0,
                source="sentry",
            )
        ],
    )
    site_speed.store_uptime_day(c, site_speed.UptimeDay("2026-12-20", 1.0, 0, 0.0, None))
    site_speed.store_uptime_day(c, site_speed.UptimeDay("2026-12-21", 0.9972, 1, 4.0, None))
    c.close()

    secret_token = "sntryu_super_secret_do_not_leak_1234567890"
    monkeypatch.setenv("SENTRY_AUTH_TOKEN", secret_token)
    monkeypatch.setattr("app.api.now_iso", lambda: "2026-12-22T10:00:00Z")

    client = TestClient(create_app(path, TAX, skill_added={}))
    resp = client.get("/admin")
    assert resp.status_code == 200
    body = resp.text

    # Isolate the Site speed section
    start = body.index("<section class=speed>")
    end = body.index("</section>", start)
    section = body[start:end]

    # Required labels & elements
    assert "<h2>Site speed</h2>" in section
    assert "Sampled requests" in section
    assert "p50" in section and "p95" in section
    assert "Server memory doubled, 13 Dec 2026" in section
    assert "<svg class=speed-chart" in section
    assert "class=marker" in section
    assert "class=outage" in section
    assert "Uptime (hiringradar.app)" in section
    assert "99.86%" in section  # average of 1.0 and 0.9972
    assert "1 outage" in section and "4 min down" in section

    # Forbidden labels in Site speed section (Chandler, 13 Dec): no "typical", "slowest", or "p99"
    low = section.lower()
    assert "typical" not in low
    assert "slowest" not in low
    assert "p99" not in low
    assert "98,765" not in section and "98765" not in section

    # Token stays server-side only
    assert secret_token not in body
    assert secret_token not in json.dumps(client.get("/openapi.json").json())


def test_site_speed_html_escapes_marker_and_address(conn):
    site_speed.add_marker(conn, "2026-12-15", "<script>alert(1)</script>")
    site_speed.store_speed_day(
        conn,
        "2026-12-21",
        [
            site_speed.SpeedRow(
                day="2026-12-21",
                address="/api/<b>bad</b>",
                sampled_requests=999999,
                p50_ms=5.0,
                p95_ms=25.0,
            )
        ],
    )
    view = site_speed.build_admin_view(conn, "2026-12-22T10:00:00Z")
    assert view is not None
    rendered = admin._site_speed_html(view)
    assert "<script>alert(1)</script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "/api/<b>bad</b>" not in rendered
    assert "/api/&lt;b&gt;bad&lt;/b&gt;" in rendered
