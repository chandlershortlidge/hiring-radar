"""Unit tests for scripts/mcp_audit.py (HIR-1369) with mocked HTTP responses."""

from __future__ import annotations

import datetime as dt
import http.client
import io
import json
import urllib.error
from email.message import Message
from pathlib import Path

import pytest

import scripts.mcp_audit as mcp_audit


class _FakeResponse:
    def __init__(self, body: str, headers: dict[str, str] | None = None) -> None:
        self._body = body.encode("utf-8")
        self.headers = Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _http_error(
    code: int, body: str = "", headers: dict[str, str] | None = None
) -> urllib.error.HTTPError:
    msg = Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError(
        url="https://hiringradar.app/mcp",
        code=code,
        msg="err",
        hdrs=msg,
        fp=io.BytesIO(body.encode("utf-8")),
    )


def test_parse_sse_or_json_handles_json_and_sse() -> None:
    raw_json = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"ok": True}})
    assert mcp_audit.parse_sse_or_json(raw_json, "application/json")["result"] == {"ok": True}

    sse = (
        "event: message\n"
        'data: {"jsonrpc":"2.0","method":"notifications/progress","params":{}}\n\n'
        "event: message\n"
        'data: {"jsonrpc":"2.0","id":2,"result":{"structuredContent":{"total":7}}}\n\n'
    )
    parsed = mcp_audit.parse_sse_or_json(sse, "text/event-stream")
    assert parsed["id"] == 2
    assert mcp_audit.extract_tool_payload(parsed) == {"total": 7}


def test_extract_tool_payload_falls_back_to_text_content_and_raises_on_error() -> None:
    msg = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"type": "text", "text": '{"total": 3}'}]},
    }
    assert mcp_audit.extract_tool_payload(msg) == {"total": 3}

    err_msg = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"isError": True, "content": [{"type": "text", "text": "job not found"}]},
    }
    with pytest.raises(mcp_audit.MCPError, match="job not found"):
        mcp_audit.extract_tool_payload(err_msg)


def test_client_reuses_session_and_retries_429_with_retry_after() -> None:
    seen_headers: list[dict[str, str]] = []
    sleeps: list[float] = []
    responses: list[object] = [
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"serverInfo": {"name": "hr"}}}),
            {"Content-Type": "application/json", "Mcp-Session-Id": "sess-123"},
        ),
        _http_error(429, "slow down", {"Retry-After": "3"}),
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"structuredContent": {"total": 5}}}),
            {"Content-Type": "application/json", "Mcp-Session-Id": "sess-123"},
        ),
    ]

    def fake_open(req, timeout=30.0):
        seen_headers.append(dict(req.header_items()))
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client = mcp_audit.MCPClient(opener=fake_open, sleep_fn=sleeps.append)
    payload = client.call_tool("search_postings", {"text": "GBP", "limit": 0})
    assert payload == {"total": 5}
    assert sleeps == [3.0]
    assert seen_headers[0]["User-agent"] == mcp_audit.USER_AGENT
    assert seen_headers[0]["X-hiring-radar-agent"] == mcp_audit.AGENT_HEADER_VALUE
    assert seen_headers[1]["X-hiring-radar-agent"] == mcp_audit.AGENT_HEADER_VALUE
    assert seen_headers[1]["Mcp-session-id"] == "sess-123"
    assert seen_headers[2]["Mcp-session-id"] == "sess-123"


def test_client_reinitializes_once_on_expired_session_404() -> None:
    responses: list[object] = [
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}),
            {"Mcp-Session-Id": "old-sid"},
        ),
        _http_error(404, "unknown session"),
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 3, "result": {}}),
            {"Mcp-Session-Id": "new-sid"},
        ),
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"structuredContent": {"ok": 1}}}),
            {"Mcp-Session-Id": "new-sid"},
        ),
    ]

    def fake_open(req, timeout=30.0):
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client = mcp_audit.MCPClient(opener=fake_open, sleep_fn=lambda _s: None)
    assert client.call_tool("get_job", {"job_id": 1}) == {"ok": 1}
    assert client._session_id == "new-sid"


def test_page_search_jobs_dedupes_and_computes_exact_cutoffs() -> None:
    today = dt.date(2027, 1, 2)
    # 7 days before 2027-01-02 is 2026-12-26; strictly before (<) is stale.
    # 30 days before 2027-01-02 is 2026-12-03; strictly before (<) is past-close.
    # 2 days before 2027-01-02 is 2026-12-31; strictly before (<) with read=False is unread bug.
    page1 = {
        "total": 4,
        "jobs": [
            {
                "id": 1,
                "first_seen": "2027-01-02",
                "last_seen": "2026-12-26",
                "read": True,
            },  # exactly 7d: NOT stale
            {
                "id": 2,
                "first_seen": "2026-12-30",
                "last_seen": "2026-12-25",
                "read": False,
            },  # stale + unread>2d
        ],
    }
    page2 = {
        "total": 4,
        "jobs": [
            {
                "id": 2,
                "first_seen": "2026-12-30",
                "last_seen": "2026-12-25",
                "read": False,
            },  # duplicate across page shift
            {
                "id": 3,
                "first_seen": "2026-11-10",
                "last_seen": "2026-12-02",
                "read": True,
            },  # stale + past_close>30d
        ],
    }
    pages = [page1, page2]

    class _StubClient(mcp_audit.MCPClient):
        def call_tool(self, name, arguments=None):
            assert name == "search_jobs"
            return pages.pop(0)

    summary, jobs = mcp_audit.page_search_jobs(
        _StubClient(), window="open", cities=["Berlin"], today=today
    )
    assert [j["id"] for j in jobs] == [1, 2, 3]
    assert summary["count"] == 3
    assert summary["reported_total"] == 4
    assert summary["stale_over_7d"] == 2
    assert summary["past_close_over_30d"] == 1
    assert summary["past_close_ids"] == [3]
    assert summary["unread_over_2d"] == 1
    assert summary["unread_over_2d_ids"] == [2]


def test_run_fixed_queries_and_fetch_jobs_handle_errors(tmp_path: Path) -> None:
    calls: list[tuple[str, dict]] = []

    class _StubClient(mcp_audit.MCPClient):
        def call_tool(self, name, arguments=None):
            args = dict(arguments or {})
            calls.append((name, args))
            if name == "search_jobs" and args.get("city") == ["Remote (EU)"]:
                return {
                    "total": 2,
                    "jobs": [
                        {
                            "id": 10,
                            "first_seen": "2026-12-20",
                            "last_seen": "2026-12-20",
                            "read": True,
                        },
                        {
                            "id": 11,
                            "first_seen": "2027-01-01",
                            "last_seen": "2027-01-02",
                            "read": True,
                        },
                    ],
                }
            if name == "search_jobs" and args.get("city") == ["Berlin"]:
                return {
                    "total": 1,
                    "jobs": [
                        {
                            "id": 20,
                            "first_seen": "2027-01-01",
                            "last_seen": "2027-01-02",
                            "read": True,
                        }
                    ],
                }
            if name == "search_postings":
                return {"total": {"GBP": 3, "USD": 8, "United Kingdom": 13}[args["text"]]}
            if name == "search_jobs" and args.get("company_or_title") == "View role":
                return {"total": 1, "jobs": []}
            if name == "search_jobs" and args.get("company_or_title") == "arbeitnow":
                return {"total": 2, "jobs": []}
            if name == "search_jobs" and args.get("company_or_title") == "Solutions Engineer":
                return {"total": 0, "jobs": []}
            if name == "get_job":
                if args["job_id"] == 9999:
                    raise mcp_audit.MCPError("not found")
                return {"id": args["job_id"], "title": "AI Engineer"}
            raise AssertionError(f"Unexpected call: {name} {args}")

    client = _StubClient()
    fixed = mcp_audit.run_fixed_queries(client, today=dt.date(2027, 1, 2))
    assert fixed["stale_remote_eu"]["stale"] == 1
    assert fixed["stale_remote_eu"]["total"] == 2
    assert fixed["stale_berlin"]["stale"] == 0
    assert fixed["uk_us_remote_eu"] == {"GBP": 3, "USD": 8, "United Kingdom": 13}
    assert fixed["title_junk"]["total"] == 3
    assert fixed["solutions_engineer_misfiled"] == 0

    bundle = mcp_audit.fetch_jobs(client, [10, 9999])
    assert bundle["summary"] == {"requested": 2, "ok": 1, "errors": 1}
    assert bundle["jobs"]["10"]["title"] == "AI Engineer"
    assert "not found" in bundle["jobs"]["9999"]["error"]


def test_client_initializes_once_even_without_session_id() -> None:
    methods: list[str] = []

    def fake_open(req, timeout=30.0):
        body = json.loads(req.data.decode("utf-8"))
        methods.append(body["method"])
        return _FakeResponse(
            json.dumps(
                {"jsonrpc": "2.0", "id": body["id"], "result": {"structuredContent": {"ok": True}}}
            ),
            {"Content-Type": "application/json"},
        )

    client = mcp_audit.MCPClient(opener=fake_open, sleep_fn=lambda _s: None)
    assert client.call_tool("search_postings", {"text": "GBP", "limit": 0}) == {"ok": True}
    assert client.call_tool("search_postings", {"text": "USD", "limit": 0}) == {"ok": True}
    assert methods == ["initialize", "tools/call", "tools/call"]


def test_client_retries_timeout_and_http_exception_and_wraps_exhaustion() -> None:
    sleeps: list[float] = []
    responses: list[object] = [
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}),
            {"Mcp-Session-Id": "sid-1"},
        ),
        http.client.RemoteDisconnected("closed"),
        TimeoutError("read timed out"),
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"structuredContent": {"id": 1327}}}),
            {"Mcp-Session-Id": "sid-1"},
        ),
    ]

    def fake_open(_req, timeout=30.0):
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client = mcp_audit.MCPClient(max_retries=2, opener=fake_open, sleep_fn=sleeps.append)
    assert client.call_tool("get_job", {"job_id": 1327}) == {"id": 1327}
    assert sleeps == [1.0, 2.0]

    # Exhaustion wraps in MCPError so fetch_jobs isolates per-ID failures instead of crashing.
    fail_responses: list[object] = [
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}),
            {"Mcp-Session-Id": "sid-2"},
        ),
        http.client.RemoteDisconnected("drop 1"),
        TimeoutError("timeout 2"),
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 3, "result": {"structuredContent": {"id": 713}}}),
            {"Mcp-Session-Id": "sid-2"},
        ),
    ]

    def fake_open_fail(_req, timeout=30.0):
        item = fail_responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client2 = mcp_audit.MCPClient(max_retries=1, opener=fake_open_fail, sleep_fn=lambda _s: None)
    bundle = mcp_audit.fetch_jobs(client2, [1327, 713])
    assert bundle["summary"] == {"requested": 2, "ok": 1, "errors": 1}
    assert "Network error" in bundle["jobs"]["1327"]["error"]
    assert bundle["jobs"]["713"] == {"id": 713}


def test_summarize_jobs_excludes_closed_jobs_from_open_metrics() -> None:
    today = dt.date(2027, 1, 2)
    jobs = [
        {
            "id": 99,
            "status": "closed",
            "first_seen": "2026-11-10",
            "last_seen": "2026-11-20",
            "read": False,
        },
        {
            "id": 100,
            "status": "open",
            "first_seen": "2027-01-01",
            "last_seen": "2027-01-02",
            "read": True,
        },
        {
            "id": 101,
            "status": "open",
            "first_seen": "2026-12-20",
            "last_seen": "2026-12-20",
            "read": True,
        },
    ]
    summary = mcp_audit.summarize_jobs(jobs, today)
    assert summary["count"] == 3
    assert summary["open_count"] == 2
    assert summary["stale_over_7d"] == 1
    assert summary["stale_pct"] == 50.0
    assert summary["past_close_over_30d"] == 0
    assert summary["past_close_ids"] == []
    assert summary["unread_over_2d"] == 0
    assert summary["unread_over_2d_ids"] == []


def test_client_reinitializes_and_replays_even_with_zero_retries_or_after_429() -> None:
    # Case 1: max_retries=0 still replays after one-time session reinit on 404.
    responses_zero: list[object] = [
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}),
            {"Mcp-Session-Id": "old-sid"},
        ),
        _http_error(404, "unknown session"),
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 3, "result": {}}),
            {"Mcp-Session-Id": "new-sid"},
        ),
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"structuredContent": {"ok": 1}}}),
            {"Mcp-Session-Id": "new-sid"},
        ),
    ]

    def fake_open_zero(_req, timeout=30.0):
        item = responses_zero.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client_zero = mcp_audit.MCPClient(
        max_retries=0, opener=fake_open_zero, sleep_fn=lambda _s: None
    )
    assert client_zero.call_tool("get_job", {"job_id": 1}) == {"ok": 1}
    assert client_zero._session_id == "new-sid"

    # Case 2: max_retries=1 exhausted by a 429, then 404 still re-initializes and replays.
    responses_after_429: list[object] = [
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}),
            {"Mcp-Session-Id": "old-sid-2"},
        ),
        _http_error(429, "slow down", {"Retry-After": "1"}),
        _http_error(404, "unknown session"),
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 3, "result": {}}),
            {"Mcp-Session-Id": "fresh-sid-2"},
        ),
        _FakeResponse(
            json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"structuredContent": {"ok": 2}}}),
            {"Mcp-Session-Id": "fresh-sid-2"},
        ),
    ]

    def fake_open_429(_req, timeout=30.0):
        item = responses_after_429.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client_429 = mcp_audit.MCPClient(max_retries=1, opener=fake_open_429, sleep_fn=lambda _s: None)
    assert client_429.call_tool("get_job", {"job_id": 2}) == {"ok": 2}
    assert client_429._session_id == "fresh-sid-2"
