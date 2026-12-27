"""Open endpoints refuse oversized requests before reading them (HIR-972, HIR-1030):
in the app (app/body_limit.py) and at the web server (deploy/Caddyfile). One account's
most — 5,000 archived ids for /api/jobs/matching, and 2,000 saved + 5,000 archived ids
plus a full profile for POST /api/me/import — still goes through."""

import asyncio
import json
import re

import pytest
from fastapi.testclient import TestClient

from app import account_data, body_limit, db
from app.account_data import ARCHIVED_MAX, SAVED_MAX
from app.api import create_app
from app.taxonomy import Taxonomy
from tests import test_accounts
from tests.test_accounts import SITE, sign_in_by_email
from tests.test_api import TAX
from tests.test_caddyfile_domain import sites

env = test_accounts.env


def _client(tmp_path):
    path = tmp_path / "t.db"
    db.migrate(db.connect(path))
    return TestClient(create_app(path, TAX, skill_added={}))


def test_one_accounts_most_archived_jobs_still_fit_with_room_to_spare(tmp_path):
    # Ids far larger than any the site will reach, so the size is a worst case.
    ids = list(range(10**9, 10**9 + ARCHIVED_MAX))
    body = json.dumps({"job_ids": ids}).encode()
    assert len(body) < body_limit.MAX_BYTES / 3
    r = _client(tmp_path).post(
        "/api/jobs/matching", content=body, headers={"content-type": "application/json"}
    )
    assert r.status_code == 200 and r.json() == {"job_ids": []}


def test_an_oversized_request_is_refused_and_not_echoed(tmp_path):
    body = b'{"job_ids": [' + b"1," * body_limit.MAX_BYTES + b"1]}"
    r = _client(tmp_path).post(
        "/api/jobs/matching", content=body, headers={"content-type": "application/json"}
    )
    assert r.status_code == 413
    assert r.json() == {"detail": body_limit.TOO_LARGE}
    assert len(r.content) < 100


@pytest.mark.parametrize("path", ["/api/jobs/matching", "/api/auth/email", "/api/me/import"])
def test_the_body_is_never_read_when_refused(path):
    reads, sent = [], []

    async def app(scope, receive, send):  # pragma: no cover - must not run
        raise AssertionError("the app was reached")

    async def receive():
        reads.append(1)
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        sent.append(msg)

    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [(b"content-length", str(body_limit.MAX_BYTES + 1).encode())],
    }
    asyncio.run(body_limit.BodyLimit(app)(scope, receive, send))
    assert sent[0]["status"] == 413 and reads == []


@pytest.mark.parametrize("path", ["/api/auth/email", "/api/me/import", "/api/me"])
def test_chunked_oversized_request_stops_reading_at_cap_and_answers_413(path):
    """Without Content-Length, BodyLimit stops reading as soon as bytes exceed MAX_BYTES."""
    chunk = b"x" * (64 * 1024)  # 64 KB chunks; 5th chunk (320 KB) crosses 256 KB
    total_chunks = 20  # 1.28 MB total if not cut off
    reads, sent = [], []

    async def app(scope, receive, send):  # pragma: no cover - must not run
        raise AssertionError("the app was reached")

    async def receive():
        reads.append(1)
        return {
            "type": "http.request",
            "body": chunk,
            "more_body": len(reads) < total_chunks,
        }

    async def send(msg):
        sent.append(msg)

    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [(b"transfer-encoding", b"chunked")],
    }
    asyncio.run(body_limit.BodyLimit(app)(scope, receive, send))
    assert sent[0]["status"] == 413
    assert json.loads(sent[1]["body"]) == {"detail": body_limit.TOO_LARGE}
    assert len(reads) == 5  # stopped right after crossing 256 KB, never read the remaining 15


def test_chunked_request_within_cap_replays_full_body_to_app():
    received_body = bytearray()
    sent = []
    parts = [b'{"email":', b' "ada@example.com"}']

    async def app(scope, receive, send):
        while True:
            msg = await receive()
            received_body.extend(msg.get("body", b""))
            if not msg.get("more_body", False):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    idx = 0

    async def receive():
        nonlocal idx
        part = parts[idx]
        idx += 1
        return {"type": "http.request", "body": part, "more_body": idx < len(parts)}

    async def send(msg):
        sent.append(msg)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/auth/email",
        "headers": [(b"transfer-encoding", b"chunked")],
    }
    asyncio.run(body_limit.BodyLimit(app)(scope, receive, send))
    assert sent[0]["status"] == 200
    assert bytes(received_body) == b'{"email": "ada@example.com"}'


def test_only_open_capped_paths_are_capped():
    big = [(b"content-length", str(body_limit.MAX_BYTES + 1).encode())]
    for path in (
        "/api/jobs/matching",
        "/api/jobs/by-ids",
        "/api/auth/email",
        "/api/auth/logout",
        "/api/me",
        "/api/me/import",
        "/api/me/profile",
        "/api/me/last-search",
        "/api/me/saved/1",
        "/api/me/archived/1",
    ):
        assert body_limit.too_large({"path": path, "headers": big}), path
    for path in ("/api/jobs/1/flag", "/api/metrics", "/api/menu"):
        assert not body_limit.too_large({"path": path, "headers": big}), path
    assert not body_limit.too_large(
        {"path": "/api/jobs/matching", "headers": [(b"content-length", b"45000")]}
    )
    assert body_limit.too_large(
        {"path": "/api/jobs/matching", "headers": [(b"content-length", b"lots")]}
    )
    assert body_limit.too_large(
        {"path": "/api/auth/email", "headers": [(b"content-length", b"-1")]}
    )
    assert body_limit.too_large(
        {
            "path": "/api/auth/email",
            "headers": [
                (b"content-length", b"10"),
                (b"content-length", str(body_limit.MAX_BYTES + 1).encode()),
            ],
        }
    )


def test_oversized_sign_in_and_account_requests_return_413(env):
    """Both Content-Length and chunked oversized requests to /api/auth/* and /api/me/*
    are refused with 413 at once — even before auth/origin checks or email sending."""
    c = env.client()
    big = b'{"email":"' + b"a" * body_limit.MAX_BYTES + b'@example.com"}'

    # Content-Length oversized on /api/auth/email
    r = c.post("/api/auth/email", content=big, headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert r.json() == {"detail": body_limit.TOO_LARGE}
    assert env.mail.sent == []

    # Chunked (no Content-Length) oversized on /api/auth/email
    def stream_big():
        for i in range(0, len(big), 64 * 1024):
            yield big[i : i + 64 * 1024]

    r = c.post(
        "/api/auth/email",
        content=stream_big(),
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 413
    assert r.json() == {"detail": body_limit.TOO_LARGE}
    assert env.mail.sent == []

    # Oversized on /api/me/import and /api/me/profile (refused before auth/origin check)
    for method, path in (
        ("POST", "/api/me/import"),
        ("PUT", "/api/me/profile"),
        ("DELETE", "/api/me"),
    ):
        r = c.request(method, path, content=big, headers={"content-type": "application/json"})
        assert r.status_code == 413, f"{method} {path}"
        assert r.json() == {"detail": body_limit.TOO_LARGE}

    # Chunked oversized on /api/me/import
    r = c.post(
        "/api/me/import",
        content=stream_big(),
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 413
    assert r.json() == {"detail": body_limit.TOO_LARGE}


def test_largest_real_first_sign_in_import_still_succeeds(env):
    """The largest real first-sign-in copy (full profile with every taxonomy skill +
    30 max-length languages + 200-char degree_field + 2,000 saved + 5,000 archived
    10-digit job ids) fits comfortably under MAX_BYTES and succeeds."""
    real_tax = Taxonomy.load()
    all_skills = list(real_tax.skills.keys())
    full_profile = {
        "role": "LLM / applied scientist",
        "seniority": list(account_data.LEVELS),
        "languages": [
            f"Lang-{i:02d}-" + "x" * (account_data.LANGUAGE_CHARS - 8)
            for i in range(account_data.LANGUAGES_MAX)
        ],
        "degree": "master",
        "degree_field": "x" * account_data.DEGREE_FIELD_CHARS,
        "production": True,
        "skills": all_skills,
    }
    saved = list(range(10**9, 10**9 + SAVED_MAX))
    archived = list(range(10**9 + SAVED_MAX, 10**9 + SAVED_MAX + ARCHIVED_MAX))
    payload = json.dumps({"profile": full_profile, "saved": saved, "archived": archived}).encode()
    assert len(payload) < body_limit.MAX_BYTES / 2

    app = create_app(
        env.path,
        real_tax,
        {},
        account_settings=test_accounts.ON,
        mailer=env.mail,
    )
    c = TestClient(app, base_url=SITE, follow_redirects=False)
    assert sign_in_by_email(env, c, "ada@example.com").status_code == 303

    r = c.post(
        "/api/me/import",
        content=payload,
        headers={"content-type": "application/json", "Origin": SITE},
    )
    assert r.status_code == 200
    assert r.json()["profile"] == full_profile
    assert r.json()["profile_from"] == "browser"

    # Also succeeds when sent chunked without Content-Length.
    def stream_payload():
        for i in range(0, len(payload), 16 * 1024):
            yield payload[i : i + 16 * 1024]

    r = c.post(
        "/api/me/import",
        content=stream_payload(),
        headers={"content-type": "application/json", "Origin": SITE},
    )
    assert r.status_code == 200
    assert r.json()["profile"] == full_profile


def test_the_web_server_caps_the_archived_jobs_check_at_the_same_size():
    site = sites()["hiringradar.app"]
    block = re.search(r"handle @archived_check \{(.*?)reverse_proxy", site, re.S)
    assert block, "the archived-jobs check has its own handle block"
    size = re.search(r"request_body \{\s*max_size (\d+)KB\s*\}", block.group(1))
    assert size, "its body size is capped before the request reaches the app"
    assert int(size.group(1)) * 1000 <= body_limit.MAX_BYTES


def test_the_web_server_caps_account_addresses_at_the_same_size():
    site = sites()["hiringradar.app"]
    assert re.search(r"@accounts path /api/auth/\* /api/me /api/me/\*", site)
    block = re.search(r"handle @accounts \{(.*?)reverse_proxy", site, re.S)
    assert block, "the account addresses have their own handle block"
    size = re.search(r"request_body \{\s*max_size (\d+)KB\s*\}", block.group(1))
    assert size, "account request body size is capped before the request reaches the app"
    assert int(size.group(1)) * 1000 <= body_limit.MAX_BYTES


def test_the_web_server_caps_mcp_requests_at_64kb():
    site = sites()["hiringradar.app"]
    block = re.search(r"handle @mcp \{(.*?)reverse_proxy", site, re.S)
    assert block, "the MCP endpoint has its own handle block"
    assert "request_body" not in block.group(1), (
        "Caddy 2.6.2 turns request_body max_size into 502 before reverse_proxy"
    )
    match = re.search(r"header_regexp\s+\w+\s+Content-Length\s+(\S+)", block.group(1))
    assert match, "handle @mcp must reject oversized Content-Length before reverse_proxy"
    pattern = re.compile(match.group(1))
    for allowed in ("0", "1", "65535", "65536", "00065536"):
        assert not pattern.search(allowed), allowed
    for blocked in ("65537", "65540", "65600", "66000", "70000", "100104", "00065537"):
        assert pattern.search(blocked), blocked
    assert re.search(r"respond @mcp_too_large .* 413", block.group(1))


def test_mcp_body_limit_is_64kb_for_content_length_and_chunked():
    assert body_limit.max_bytes_for("/mcp") == 64 * 1024
    assert not body_limit.too_large(
        {"path": "/mcp", "headers": [(b"content-length", str(64 * 1024).encode())]}
    )
    assert body_limit.too_large(
        {"path": "/mcp", "headers": [(b"content-length", str(64 * 1024 + 1).encode())]}
    )
    assert not body_limit.too_large(
        {
            "path": "/api/jobs/matching",
            "headers": [(b"content-length", str(64 * 1024 + 1).encode())],
        }
    )

    chunk = b"x" * (32 * 1024)
    reads, sent = [], []

    async def app(scope, receive, send):  # pragma: no cover - must not run
        raise AssertionError("the app was reached")

    async def receive():
        reads.append(1)
        return {"type": "http.request", "body": chunk, "more_body": len(reads) < 10}

    async def send(msg):
        sent.append(msg)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/mcp",
        "headers": [(b"transfer-encoding", b"chunked")],
    }
    asyncio.run(body_limit.BodyLimit(app)(scope, receive, send))
    assert sent[0]["status"] == 413
    assert json.loads(sent[1]["body"]) == {"detail": body_limit.TOO_LARGE}
    assert len(reads) == 3  # stopped on 3rd 32 KB chunk (96 KB > 64 KB)
