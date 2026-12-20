"""The server's error reports to Sentry (HIR-259): off without a key, and an error from a
real request leaves with no visitor details (decisions/2026-11-25-hir-259-errors-go-to-sentry.md)."""

import json

import pytest
import sentry_sdk
from fastapi.testclient import TestClient
from sentry_sdk.transport import Transport

from app import accounts, db, error_reports
from app.api import create_app
from tests.test_api import TAX

DSN = "https://public@o1.ingest.de.sentry.io/1"


class Capture(Transport):
    events: list = []

    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.type == "event":
                Capture.events.append(item.payload.json)


@pytest.fixture
def sentry():
    Capture.events = []
    sentry_sdk.init(**error_reports.options(DSN), transport=Capture)
    yield Capture.events
    sentry_sdk.get_client().close()
    sentry_sdk.init()  # back to a client that sends nothing


def test_no_key_starts_nothing():
    assert error_reports.start({}) is False
    assert error_reports.start({"SENTRY_DSN": "  "}) is False


def test_options_switch_off_every_visitor_detail():
    o = error_reports.options(DSN)
    dc = o["data_collection"]
    assert (
        dc["user_info"] is False
        and dc["http_bodies"] == []
        and dc["stack_frame_variables"] is False
    )
    assert (
        dc["cookies"]["mode"]
        == dc["url_query_params"]["mode"]
        == dc["http_headers"]["request"]["mode"]
        == "off"
    )
    assert dc["mcp"] == {"inputs": False, "outputs": False}
    assert o["auto_session_tracking"] is False
    # HIR-728: one request in five is timed, through the same filter as an error; HIR-750:
    # never the MCP route, which the usage log times instead
    assert error_reports.TRACE_RATE == 0.2 and o["traces_sampler"] is error_reports.traces_sampler
    assert "traces_sample_rate" not in o
    assert o["before_send_span"] is error_reports.scrub_span


def test_a_timed_request_leaves_with_no_query_string_or_visitor():
    s = error_reports.scrub_span(
        {
            "name": "GET /api/jobs?text=my+cv",
            "attributes": {
                "url.full": "https://hiringradar.app/api/jobs?text=my+cv",
                "url.query": "text=my+cv",
                "http.query": "text=my+cv",
                "client.address": "1.2.3.4",
                "http.route": "/api/jobs",
                "note": "sent to a@b.com",
            },
        }
    )
    assert s == {
        "name": "GET /api/jobs",
        "attributes": {
            "url.full": "https://hiringradar.app/api/jobs",
            "http.route": "/api/jobs",
            "note": "sent to [email]",
        },
    }


def test_scrub_drops_what_an_integration_added():
    e = error_reports.scrub(
        {
            "user": {"ip_address": "1.2.3.4"},
            "server_name": "vm",
            "request": {
                "url": "https://x/api/jobs?q=me",
                "query_string": "q=me",
                "headers": {"X-Forwarded-For": "1.2.3.4"},
                "cookies": {"a": "b"},
                "data": "note",
                "env": {"REMOTE_ADDR": "1.2.3.4"},
            },
        }
    )
    assert e == {"request": {"url": "https://x/api/jobs"}}


def test_a_failing_request_is_reported_without_visitor_details(tmp_path, sentry):
    path = tmp_path / "t.db"
    c = db.connect(path)
    db.migrate(c)
    c.close()
    app = create_app(path, TAX)

    @app.post("/boom")
    def boom():
        raise RuntimeError("deliberate test error")

    client = TestClient(app, raise_server_exceptions=False, cookies={"c": "v"})
    r = client.post(
        "/boom?q=my+search",
        content=b"my private note",
        headers={"X-Forwarded-For": "203.0.113.7", "User-Agent": "test"},
    )
    assert r.status_code == 500
    sentry_sdk.flush()

    assert len(sentry) == 1
    ev = sentry[0]
    assert ev["exception"]["values"][-1]["type"] == "RuntimeError"
    assert "user" not in ev and "server_name" not in ev
    req = ev.get("request", {})
    assert req.get("url", "").endswith("/boom")
    assert not {"query_string", "headers", "cookies", "data", "env"} & set(req)
    # Outside the code listing around each line (which quotes this test's own source).
    text = repr({k: v for k, v in ev.items() if k != "exception"})
    for detail in ("203.0.113.7", "my private note", "my+search", "my search"):
        assert detail not in text
    for frame in ev["exception"]["values"][-1]["stacktrace"]["frames"]:
        assert "vars" not in frame


# --- signed-in people (HIR-561) -------------------------------------------------------------

EMAIL = "ada.lovelace+jobs@example.co.uk"
TOKEN = "Zq3-xT9_" + "a1B2c3D4e5" * 3 + "XyZ12"  # the shape of secrets.token_urlsafe(32)
HASH = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"


def test_scrub_removes_email_addresses_and_tokens_wherever_they_are():
    e = error_reports.scrub(
        {
            "event_id": "0123456789abcdef0123456789abcdef",
            "message": f"could not send to {EMAIL}",
            "exception": {"values": [{"type": "ValueError", "value": f"bad token {TOKEN}"}]},
            "breadcrumbs": {"values": [{"message": f"GET /cb?token={TOKEN} for {EMAIL}"}]},
            "extra": {"rows": [HASH, {"email": EMAIL}]},
            "request": {"url": f"https://x/api/auth/email/callback/{TOKEN}?token={TOKEN}"},
        }
    )
    text = json.dumps(e)
    assert EMAIL not in text and TOKEN not in text and HASH not in text
    assert "example.co.uk" not in text
    assert e["event_id"] == "0123456789abcdef0123456789abcdef"  # Sentry's own id is kept
    assert e["exception"]["values"][0] == {"type": "ValueError", "value": "bad token [token]"}


def test_scrub_keeps_long_function_names_in_the_stack():
    name = "test_a_failing_request_is_reported_without_visitor_details"
    frame = {"function": name, "module": "tests.test_error_reports", "filename": "x.py"}
    e = error_reports.scrub({"exception": {"values": [{"stacktrace": {"frames": [frame]}}]}})
    assert e["exception"]["values"][0]["stacktrace"]["frames"][0] == frame


def test_a_failing_sign_in_is_reported_without_the_email_or_the_token(tmp_path, sentry):
    """A real request through the sign-in code: the mailer fails with the address and the
    link in its message, as an email service's error might."""
    path = tmp_path / "t.db"
    c = db.connect(path)
    db.migrate(c)
    c.close()

    def failing_mailer(to, subject, text):
        raise RuntimeError(f"could not deliver to {to}: {text}")

    site = "https://testserver"
    app = create_app(
        path,
        TAX,
        {},
        account_settings=accounts.Settings(enabled=True, site=site, resend_api_key="k"),
        mailer=failing_mailer,
    )
    client = TestClient(app, base_url=site, raise_server_exceptions=False)
    r = client.post("/api/auth/email", json={"email": EMAIL}, headers={"Origin": site})
    assert r.status_code == 500
    sentry_sdk.flush()

    [ev] = sentry
    assert ev["exception"]["values"][-1]["type"] == "RuntimeError"
    stored = db.connect(path).execute("SELECT token_hash FROM login_token").fetchone()[0]
    text = json.dumps(ev)
    assert EMAIL not in text and "example.co.uk" not in text and stored not in text
    assert "/api/auth/email/callback?token=[token]" in text  # the link was there, not its token


def test_a_client_that_hung_up_is_not_reported():
    """9 Dec: a tool dropped its connection mid-request and that became a ticket."""
    from app import error_reports

    gone = {"exception": {"values": [{"type": "ClientDisconnect", "value": None}]}}
    assert error_reports.scrub(gone) is None
    ours = {"exception": {"values": [{"type": "ValueError", "value": "x"}]}}
    assert error_reports.scrub(ours) is not None


def _sentry_event(raise_it) -> dict:
    """The event Sentry builds from a raised exception, chain and module names included."""
    from sentry_sdk.utils import event_from_exception

    try:
        raise_it()
    except Exception:
        import sys

        event, _ = event_from_exception(sys.exc_info())
    return event


def test_an_mcp_request_for_an_unknown_resource_is_not_reported():
    """HIR-953: a probe asked the MCP endpoint for a resource that doesn't exist; the
    server answered "unknown resource" correctly, and Sentry filed a ticket anyway."""
    from mcp.server.mcpserver.exceptions import ResourceNotFoundError
    from mcp.shared.exceptions import MCPError

    from app import error_reports

    def probe():
        try:
            raise ResourceNotFoundError("Unknown resource: hiring-radar://qamcp-nope")
        except ResourceNotFoundError as err:  # what the MCP server does with it
            raise MCPError(code=-32602, message=str(err)) from err

    assert error_reports.scrub(_sentry_event(probe)) is None


def test_other_not_found_errors_are_still_reported():
    """HIR-953: only the MCP library's unknown resource is dropped, not a same-named
    error from elsewhere, nor an MCP error with another cause."""
    from langsmith.sandbox._exceptions import ResourceNotFoundError as OtherNotFound
    from mcp.shared.exceptions import MCPError

    from app import error_reports

    def other_library():
        raise OtherNotFound("sandbox gone")

    def mcp_failure():
        try:
            raise KeyError("boom")
        except KeyError as err:
            raise MCPError(code=-32603, message="internal") from err

    assert error_reports.scrub(_sentry_event(other_library)) is not None
    assert error_reports.scrub(_sentry_event(mcp_failure)) is not None


# --- HIR-750-----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "context, rate",
    [
        ({"asgi_scope": {"path": "/mcp"}}, 0.0),
        ({"asgi_scope": {"path": "/mcp/"}}, 0.0),
        ({"transaction_context": {"name": "/mcp"}}, 0.0),
        ({"asgi_scope": {"path": "/api/jobs"}}, 0.2),
        ({"asgi_scope": {"path": "/mcpx"}}, 0.2),
        ({}, 0.2),
    ],
)
def test_the_mcp_route_is_never_timed(context, rate):
    assert error_reports.traces_sampler(context) == rate


def test_errors_carry_the_release_the_usage_log_stores(monkeypatch):
    from app import mcp_usage

    monkeypatch.setattr(mcp_usage, "_RELEASE", ["abc1234"])
    assert error_reports.options("https://k@o.ingest.de.sentry.io/1")["release"] == "abc1234"


def test_an_error_in_a_background_thread_is_reported(monkeypatch):
    import threading

    sent = []
    monkeypatch.setattr(
        error_reports, "report", lambda e, where, echo=True: sent.append((e, where))
    )
    import sys

    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # restored after the test
    error_reports.install_hooks()

    def boom():
        raise RuntimeError("broken in a thread")

    t = threading.Thread(target=boom, name="worker-1")
    t.start()
    t.join()
    ((error, where),) = sent
    assert str(error) == "broken in a thread" and "worker-1" in where


def test_an_error_nobody_awaited_is_reported(monkeypatch):
    import asyncio

    sent = []
    monkeypatch.setattr(error_reports, "report", lambda e, where, echo=True: sent.append(e))

    async def go():
        loop = asyncio.get_running_loop()
        error_reports.install_loop_hook(loop)
        loop.call_exception_handler(
            {"message": "Task exception was never retrieved", "exception": ValueError("lost")}
        )

    asyncio.run(go())
    assert [str(e) for e in sent] == ["lost"]


def test_report_sends_to_sentry_when_it_is_on(monkeypatch, capsys):
    import sentry_sdk

    captured = []
    monkeypatch.setattr(sentry_sdk, "is_initialized", lambda: True)
    monkeypatch.setattr(sentry_sdk, "capture_exception", captured.append)
    error = RuntimeError("x")
    error_reports.report(error, "somewhere")
    assert captured == [error] and "somewhere" in capsys.readouterr().err


def test_a_kept_answer_that_cannot_be_refreshed_is_reported(monkeypatch):
    from app import response_cache

    sent = []
    monkeypatch.setattr(error_reports, "report", lambda e, where, echo=True: sent.append(where))

    def compute(key):
        raise RuntimeError("no")

    cache = response_cache.ResponseCache(compute, lambda: 1, spawn=lambda fn: fn())
    cache.warm("rag")
    assert sent == ["refreshing a kept answer"]
