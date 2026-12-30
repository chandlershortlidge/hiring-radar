"""Tests for optional IndexNow verification route, URL filtering, batching, and poll hook (HIR-1358)."""

from __future__ import annotations

import json
import urllib.error

import pytest
from fastapi.testclient import TestClient

from app import db, indexnow
from app.api import create_app
from app.extract import Degree, Extraction, German, Mention, Production, Seniority
from app.ingest import ingest_one
from app.pipeline import store_extraction
from app.sources import Posting
from tests.test_api import TAX

NOW = "2026-12-29T10:00:00Z"
KEY = "hr-indexnow-key-123456"
BODY = " Build production AI systems with Python, SQL, and Docker in an engineering team." * 8


def _add_job(
    conn,
    *,
    company: str,
    title: str,
    location: str,
    sid: str,
    family_override: str | None = None,
) -> int:
    p = Posting(
        "greenhouse",
        sid,
        f"https://boards.greenhouse.io/acme/jobs/{sid}",
        company,
        title,
        location,
        f"{title} at {company}.{BODY}",
    )
    jid = ingest_one(conn, p, NOW, require_city=False, trust_title=True).job_id
    if family_override is not None:
        conn.execute("UPDATE job SET family = ? WHERE id = ?", (family_override, jid))
        conn.commit()
    ex = Extraction(
        seniority=Seniority("mid", "stated", title),
        german=German(None, None, None),
        degree=Degree(None, None, False, None),
        production=Production(None, None, None),
        mentions=[Mention("python", "required", "Python")],
        extractor_version="x1",
        taxonomy_version=3,
    )
    text = conn.execute("SELECT description_text FROM job WHERE id=?", (jid,)).fetchone()[0]
    store_extraction(conn, jid, ex, "model", text)
    return jid


class _FakeResponse:
    def __init__(self, status: int = 200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("", None),
        ("short", None),
        ("bad/key/with/slash", None),
        ("bad key space 1234", None),
        ("a" * 129, None),
        (KEY, KEY),
        (f"  {KEY}  ", KEY),
    ],
)
def test_configured_key_validation(raw, expected):
    assert indexnow.configured_key({"INDEXNOW_KEY": raw}) == expected


def test_key_verification_route_only_registered_when_configured(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        '<html><head><title>Hiring Radar</title></head><body><div id="root"></div></body></html>'
    )
    monkeypatch.setattr("app.api.WEB_DIST", dist)

    monkeypatch.delenv("INDEXNOW_KEY", raising=False)
    with TestClient(create_app(tmp_path / "off.db", TAX)) as c_off:
        assert c_off.get(f"/{KEY}.txt").status_code == 404

    monkeypatch.setenv("INDEXNOW_KEY", KEY)
    with TestClient(create_app(tmp_path / "on.db", TAX)) as c_on:
        for method in ("GET", "HEAD"):
            r = c_on.request(method, f"/{KEY}.txt")
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/plain")
        assert c_on.get(f"/{KEY}.txt").text == KEY
        assert c_on.get("/wrong-key-123456.txt").status_code == 404


def test_urls_for_jobs_excludes_incubating_and_deduplicates(tmp_path):
    conn = db.connect(tmp_path / "u.db")
    db.migrate(conn)
    pub_id = _add_job(
        conn, company="Acme", title="AI Engineer", location="Berlin, Germany", sid="p1"
    )
    inc_id = _add_job(
        conn,
        company="Stealth",
        title="Software Engineer",
        location="Berlin, Germany",
        sid="i1",
        family_override="software-engineer",
    )

    urls = indexnow.urls_for_jobs(conn, [pub_id, inc_id, pub_id])
    assert f"https://hiringradar.app/jobs/{pub_id}" in urls
    assert "https://hiringradar.app/berlin" in urls
    assert "https://hiringradar.app/berlin/market" in urls
    assert "https://hiringradar.app/berlin/ai-engineer" in urls
    assert "https://hiringradar.app/berlin/ai-engineer/market" in urls
    assert "https://hiringradar.app/" in urls
    assert f"https://hiringradar.app/jobs/{inc_id}" not in urls
    assert not any("software-engineer" in u for u in urls)
    assert len(urls) == len(set(urls))
    conn.close()


def test_submit_batches_payload_dry_run_and_no_key(monkeypatch):
    monkeypatch.delenv("INDEXNOW_KEY", raising=False)
    calls = []

    def fake_open(req, timeout=0):
        calls.append((req.full_url, req.method, json.loads(req.data.decode("utf-8")), timeout))
        return _FakeResponse(202)

    no_key = indexnow.submit(["https://hiringradar.app/"], opener=fake_open)
    assert no_key["skipped"] is True and no_key["reason"] == "no_key" and calls == []

    dry = indexnow.submit(["https://hiringradar.app/"], key=KEY, opener=fake_open, dry_run=True)
    assert (
        dry["skipped"] is True and dry["reason"] == "dry_run" and dry["sent"] == 1 and calls == []
    )

    many = [f"https://hiringradar.app/jobs/{i}" for i in range(10_005)]
    res = indexnow.submit(many, key=KEY, opener=fake_open)
    assert res == {
        "sent": 10_005,
        "batches": 2,
        "statuses": [202, 202],
        "errors": [],
        "skipped": False,
    }
    assert len(calls) == 2
    assert calls[0][0] == indexnow.ENDPOINT
    assert calls[0][1] == "POST"
    assert calls[0][2]["host"] == "hiringradar.app"
    assert calls[0][2]["key"] == KEY
    assert calls[0][2]["keyLocation"] == f"https://hiringradar.app/{KEY}.txt"
    assert len(calls[0][2]["urlList"]) == 10_000
    assert len(calls[1][2]["urlList"]) == 5


def test_notify_after_poll_swallows_errors_and_is_silent_without_key(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "n.db")
    db.migrate(conn)
    jid = _add_job(conn, company="Acme", title="AI Engineer", location="Berlin, Germany", sid="p1")
    lines: list[str] = []

    monkeypatch.delenv("INDEXNOW_KEY", raising=False)
    r_off = indexnow.notify_after_poll(
        conn,
        [jid],
        log=lines.append,
        opener=lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not call")),
    )
    assert r_off["skipped"] is True and lines == []

    monkeypatch.setenv("INDEXNOW_KEY", KEY)

    def boom(req, timeout=0):
        raise urllib.error.URLError("network down")

    r_err = indexnow.notify_after_poll(conn, [jid], log=lines.append, opener=boom)
    assert r_err["sent"] == 0 and r_err["errors"]
    assert any("partial/failed" in line for line in lines)
    conn.close()
