"""Past a set number of public reads under way, the server answers "busy, try again" at
once instead of making everyone wait (app/busy.py, HIR-801); and the live server runs
more than one process."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app import busy, db
from app.api import create_app
from tests.test_api import TAX


async def _run(mw, path, method="GET"):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        sent.append(msg)

    await mw({"type": "http", "method": method, "path": path, "headers": []}, receive, send)
    return sent[0]


def test_the_read_past_the_limit_is_refused_at_once_and_the_others_finish():
    release = asyncio.Event()

    async def slow_app(scope, receive, send):
        await release.wait()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    mw = busy.InFlightLimit(slow_app, limit=2)

    async def go():
        first = [asyncio.create_task(_run(mw, "/api/skills")) for _ in range(2)]
        await asyncio.sleep(0)
        refused = await _run(mw, "/api/jobs")  # answered while the two are still under way
        write = asyncio.create_task(_run(mw, "/api/jobs/1/flag", "POST"))
        sign_in = asyncio.create_task(_run(mw, "/api/auth/state"))
        mine = asyncio.create_task(_run(mw, "/api/me/saved"))
        page = asyncio.create_task(_run(mw, "/"))
        release.set()
        done = await asyncio.gather(*first, write, sign_in, mine, page)
        return refused, done

    refused, done = asyncio.run(go())
    assert refused["status"] == 503
    assert dict(refused["headers"])[b"retry-after"] == b"1"
    assert [d["status"] for d in done] == [200] * 6  # writes, sign-in, own data, pages: never
    assert mw.in_flight == 0 and mw.refused == 1


@pytest.mark.parametrize(
    "method,path,expected",
    [
        ("GET", "/api/skills", True),
        ("HEAD", "/api/stats", True),
        ("POST", "/api/jobs/1/flag", False),
        ("POST", "/api/jobs/matching", True),  # a read sent as a POST (HIR-972)
        ("POST", "/api/jobs/by-ids", True),  # the kept jobs' load, also a read (HIR-869)
        ("GET", "/api/auth/state", False),
        ("GET", "/api/me", False),
        ("GET", "/mcp", False),
        ("GET", "/assets/app.js", False),
    ],
)
def test_only_public_reads_are_counted(method, path, expected):
    assert busy.counted({"method": method, "path": path}) is expected


def test_the_app_answers_busy_with_a_short_message(tmp_path):
    path = tmp_path / "t.db"
    db.migrate(db.connect(path))
    client = TestClient(create_app(path, TAX, skill_added={}, max_in_flight=0))
    r = client.get("/api/stats")
    assert r.status_code == 503 and r.json() == {"detail": busy.BUSY}
    assert client.get("/api/auth/state").status_code != 503


def test_serve_starts_the_number_of_processes_asked_for(monkeypatch):
    import uvicorn

    from app import __main__ as cli

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: calls.append(k))
    monkeypatch.setattr(cli, "open_db", lambda: type("C", (), {"close": lambda self: None})())
    cli.cmd_serve(type("A", (), dict(host="h", port=1, reload=False, workers=2))())
    cli.cmd_serve(type("A", (), dict(host="h", port=1, reload=True, workers=2))())
    assert [c["workers"] for c in calls] == [2, 1]  # --reload needs one


def test_the_live_server_runs_two_processes():
    from pathlib import Path

    unit = (Path(__file__).resolve().parent.parent / "deploy" / "hiring-radar.service").read_text()
    assert "app serve --host 127.0.0.1 --port 8000 --workers 2" in unit


def test_the_archived_jobs_check_is_refused_as_busy_too(tmp_path):
    # HIR-972: it is public, so in a spike it must not keep adding work the guard can't see.
    path = tmp_path / "t.db"
    db.migrate(db.connect(path))
    client = TestClient(create_app(path, TAX, skill_added={}, max_in_flight=0))
    r = client.post("/api/jobs/matching", json={"job_ids": [1]})
    assert r.status_code == 503 and r.json() == {"detail": busy.BUSY}


def test_unfinished_archived_jobs_checks_hold_no_place_and_the_pages_still_answer():
    # HIR-1050: more half-sent requests than the limit, never finished; reads still answer.
    stalled = asyncio.Event()  # never set: these bodies never arrive in full

    async def app(scope, receive, send):
        if scope["method"] == "POST":  # reads the whole body, as the real route does
            while (await receive()).get("more_body"):
                pass
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    mw = busy.InFlightLimit(app, limit=2)

    async def half_sent(path):
        first = True

        async def receive():
            nonlocal first
            if first:
                first = False
                return {"type": "http.request", "body": b"{", "more_body": True}
            await stalled.wait()

        await mw({"type": "http", "method": "POST", "path": path, "headers": []}, receive, None)

    async def go():
        held = [asyncio.create_task(half_sent("/api/jobs/matching")) for _ in range(5)]
        held.append(asyncio.create_task(half_sent("/api/jobs/by-ids")))
        await asyncio.sleep(0.01)
        answers = [await _run(mw, p) for p in ("/api/stats", "/api/jobs", "/api/skills")]
        in_flight = mw.in_flight
        for t in held:
            t.cancel()
        return answers, in_flight

    answers, in_flight = asyncio.run(go())
    assert [a["status"] for a in answers] == [200, 200, 200]
    assert in_flight == 0 and mw.refused == 0


def test_a_finished_archived_jobs_check_is_counted_and_gets_its_whole_body():
    # HIR-1050: once arrived, it takes a place as before (HIR-972) and the route reads it all.
    release = asyncio.Event()
    bodies = []

    async def app(scope, receive, send):
        bodies.append((await receive())["body"])
        await release.wait()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    mw = busy.InFlightLimit(app, limit=1)

    async def post(parts):
        sent = []
        msgs = [
            {"type": "http.request", "body": p, "more_body": i < len(parts) - 1}
            for i, p in enumerate(parts)
        ]

        async def receive():
            return msgs.pop(0)

        async def send(msg):
            sent.append(msg)

        scope = {"type": "http", "method": "POST", "path": "/api/jobs/matching", "headers": []}
        await mw(scope, receive, send)
        return sent[0]

    async def go():
        first = asyncio.create_task(post([b'{"job_ids"', b": [1]}"]))
        await asyncio.sleep(0.01)
        refused = await post([b'{"job_ids": [2]}'])
        release.set()
        return refused, await first

    refused, first = asyncio.run(go())
    assert refused["status"] == 503 and first["status"] == 200
    assert bodies == [b'{"job_ids": [1]}']


def test_a_sender_who_leaves_mid_request_is_dropped_without_a_place():
    called = []

    async def app(scope, receive, send):
        called.append(scope)

    mw = busy.InFlightLimit(app, limit=1)
    msgs = [
        {"type": "http.request", "body": b"{", "more_body": True},
        {"type": "http.disconnect"},
    ]

    async def receive():
        return msgs.pop(0)

    scope = {"type": "http", "method": "POST", "path": "/api/jobs/matching", "headers": []}
    asyncio.run(mw(scope, receive, None))
    assert called == [] and mw.in_flight == 0


def test_the_real_server_answers_while_more_half_sent_checks_than_the_limit_are_open(tmp_path):
    # HIR-1050, the reproduction from the ticket: raw sockets send the headers and one byte
    # of a long body, then stall; ordinary reads on fresh connections must still answer.
    import socket
    import threading
    import time

    import httpx
    import uvicorn

    path = tmp_path / "t.db"
    db.migrate(db.connect(path))
    app = create_app(path, TAX, skill_added={}, max_in_flight=2)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)
    held = []
    try:
        for _ in range(5):
            s = socket.create_connection(("127.0.0.1", port))
            s.sendall(
                b"POST /api/jobs/matching HTTP/1.1\r\nHost: x\r\n"
                b"Content-Type: application/json\r\nContent-Length: 100000\r\n\r\n{"
            )
            held.append(s)
        time.sleep(0.3)
        codes = [httpx.get(f"http://127.0.0.1:{port}/api/stats").status_code for _ in range(3)]
        assert codes == [200, 200, 200]
        big = httpx.post(
            f"http://127.0.0.1:{port}/api/jobs/matching",
            content=b"x" * 300_000,
            headers={"content-type": "application/json"},
        )
        assert big.status_code == 413  # the size limit still holds
    finally:
        for s in held:
            s.close()
        server.should_exit = True
        thread.join(5)
