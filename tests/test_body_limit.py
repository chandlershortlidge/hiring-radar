"""The public archived-jobs check refuses an oversized request before reading it (HIR-972):
in the app (app/body_limit.py) and at the web server (deploy/Caddyfile). One account's
most, 5,000 job ids, still goes through."""

import asyncio
import json
import re

from fastapi.testclient import TestClient

from app import body_limit, db
from app.account_data import ARCHIVED_MAX
from app.api import create_app
from tests.test_api import TAX
from tests.test_caddyfile_domain import sites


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


def test_the_body_is_never_read_when_refused():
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
        "path": "/api/jobs/matching",
        "headers": [(b"content-length", str(body_limit.MAX_BYTES + 1).encode())],
    }
    asyncio.run(body_limit.BodyLimit(app)(scope, receive, send))
    assert sent[0]["status"] == 413 and reads == []


def test_only_the_archived_jobs_check_is_capped():
    big = [(b"content-length", str(body_limit.MAX_BYTES + 1).encode())]
    assert body_limit.too_large({"path": "/api/jobs/matching", "headers": big})
    assert body_limit.too_large({"path": "/api/jobs/by-ids", "headers": big})  # HIR-869
    assert not body_limit.too_large({"path": "/api/jobs/1/flag", "headers": big})
    assert not body_limit.too_large(
        {"path": "/api/jobs/matching", "headers": [(b"content-length", b"45000")]}
    )
    assert body_limit.too_large(
        {"path": "/api/jobs/matching", "headers": [(b"content-length", b"lots")]}
    )


def test_the_web_server_caps_the_archived_jobs_check_at_the_same_size():
    site = sites()["hiringradar.app"]
    block = re.search(r"handle @archived_check \{(.*?)reverse_proxy", site, re.S)
    assert block, "the archived-jobs check has its own handle block"
    size = re.search(r"request_body \{\s*max_size (\d+)KB\s*\}", block.group(1))
    assert size, "its body size is capped before the request reaches the app"
    assert int(size.group(1)) * 1000 <= body_limit.MAX_BYTES
