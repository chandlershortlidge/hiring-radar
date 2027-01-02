#!/usr/bin/env python3
"""Read-only Streamable HTTP MCP client for the daily data-quality audit (HIR-1369).

Calls Hiring Radar's public `/mcp` endpoint with a single reused `Mcp-Session-Id`,
an explicit `User-Agent` (avoiding Cloudflare's default `Python-urllib` 403 block),
and bounded `429 Retry-After` / transient retry handling.

Subcommands:
    python3 scripts/mcp_audit.py call <tool> ['{"arg": "val"}']
    python3 scripts/mcp_audit.py page-open [--city Berlin ...] [--window open] [--out /tmp/open.json]
    python3 scripts/mcp_audit.py fixed-queries [--today YYYY-MM-DD]
    python3 scripts/mcp_audit.py get-jobs 1327 713 [--out /tmp/jobs.json]

Does NOT: write to any database, call any LLM, or mutate Linear/GitHub.
"""

from __future__ import annotations

import argparse
import datetime as dt
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

DEFAULT_MCP_URL = "https://hiringradar.app/mcp"
BERLIN_TZ = ZoneInfo("Europe/Berlin")
PROTOCOL_VERSION = "2025-03-26"
USER_AGENT = "hiring-radar-audit/1.0"
AGENT_HEADER = "X-Hiring-Radar-Agent"
AGENT_HEADER_VALUE = "data-quality-audit"
CLIENT_INFO = {"name": "hiring-radar-audit", "version": "1.0"}
PAGE_SIZE = 50
MAX_PAGES = 200  # hard safety cap (10,000 jobs) against infinite loops
SOLUTIONS_MISFILED_FAMILIES = [
    "ai-engineer",
    "ml-engineer",
    "data-scientist",
    "ml-platform",
    "research",
]


class MCPError(RuntimeError):
    """Raised when the Hiring Radar MCP server returns an error or malformed response."""


def parse_sse_or_json(body: str, content_type: str = "") -> dict[str, Any]:
    """Parse either an `application/json` or `text/event-stream` JSON-RPC response."""
    text = body.strip()
    if not text:
        raise MCPError("Empty response body from MCP server")
    if (
        "text/event-stream" in content_type.lower()
        or text.startswith("event:")
        or text.startswith("data:")
    ):
        messages: list[dict[str, Any]] = []
        data_lines: list[str] = []
        for raw_line in text.splitlines():
            line = raw_line.rstrip("\r")
            if not line:
                if data_lines:
                    payload = "\n".join(data_lines).strip()
                    data_lines = []
                    if payload and payload != "[DONE]":
                        try:
                            parsed = json.loads(payload)
                        except json.JSONDecodeError as exc:
                            raise MCPError(f"Invalid JSON in SSE event: {exc}") from exc
                        if isinstance(parsed, dict):
                            messages.append(parsed)
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            payload = "\n".join(data_lines).strip()
            if payload and payload != "[DONE]":
                try:
                    parsed = json.loads(payload)
                except json.JSONDecodeError as exc:
                    raise MCPError(f"Invalid JSON in trailing SSE event: {exc}") from exc
                if isinstance(parsed, dict):
                    messages.append(parsed)
        if not messages:
            raise MCPError("No JSON-RPC message found in SSE stream")
        # Prefer the last message carrying a JSON-RPC result or error.
        for msg in reversed(messages):
            if "result" in msg or "error" in msg:
                return msg
        return messages[-1]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise MCPError(f"Invalid JSON from MCP server: {exc}") from exc
    if not isinstance(parsed, dict):
        raise MCPError(f"Expected JSON object from MCP server, got {type(parsed).__name__}")
    return parsed


def extract_tool_payload(rpc_message: dict[str, Any]) -> Any:
    """Extract the decoded JSON payload from a JSON-RPC `tools/call` response."""
    if "error" in rpc_message and rpc_message["error"] is not None:
        err = rpc_message["error"]
        if isinstance(err, dict):
            raise MCPError(f"MCP JSON-RPC error {err.get('code')}: {err.get('message')}")
        raise MCPError(f"MCP JSON-RPC error: {err}")

    result = rpc_message.get("result")
    if not isinstance(result, dict):
        raise MCPError("MCP response missing 'result' object")

    if result.get("isError"):
        content = result.get("content") or []
        detail = ""
        if content and isinstance(content[0], dict):
            detail = str(content[0].get("text") or "")
        raise MCPError(f"MCP tool returned error: {detail or result}")

    if "structuredContent" in result and result["structuredContent"] is not None:
        return result["structuredContent"]

    content = result.get("content") or []
    if not content:
        return {}
    first = content[0]
    if isinstance(first, dict) and first.get("type") == "text":
        raw_text = first.get("text") or ""
        try:
            return json.loads(raw_text)
        except json.JSONDecodeError:
            return {"text": raw_text}
    return content


def _retry_after_seconds(headers: Any, default: float = 5.0) -> float:
    raw = headers.get("Retry-After") if headers else None
    if raw is None:
        return default
    try:
        val = float(str(raw).strip())
    except ValueError:
        return default
    return max(0.5, min(val, 65.0))


class MCPClient:
    """Minimal Streamable HTTP JSON-RPC client with session reuse and retry handling."""

    def __init__(
        self,
        url: str = DEFAULT_MCP_URL,
        *,
        timeout: float = 30.0,
        max_retries: int = 5,
        opener: Callable[..., Any] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.url = url
        self.timeout = timeout
        self.max_retries = max_retries
        self._opener = opener or urllib.request.urlopen
        self._sleep = sleep_fn
        self._session_id: str | None = None
        self._initialized = False
        self._next_id = 1

    def _post(self, payload: dict[str, Any], *, allow_reinit: bool = True) -> dict[str, Any]:
        body_bytes = json.dumps(payload).encode("utf-8")
        reinitialized = False
        attempt = 0
        while True:
            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "User-Agent": USER_AGENT,
                AGENT_HEADER: AGENT_HEADER_VALUE,
            }
            if self._session_id:
                headers["Mcp-Session-Id"] = self._session_id
            req = urllib.request.Request(self.url, data=body_bytes, headers=headers, method="POST")
            try:
                with self._opener(req, timeout=self.timeout) as resp:
                    sid = resp.headers.get("Mcp-Session-Id")
                    if sid:
                        self._session_id = sid
                    content_type = resp.headers.get("Content-Type", "")
                    raw = resp.read().decode("utf-8", errors="replace")
                    return parse_sse_or_json(raw, content_type)
            except urllib.error.HTTPError as exc:
                status = exc.code
                if status == 429 and attempt < self.max_retries:
                    delay = _retry_after_seconds(exc.headers)
                    self._sleep(delay)
                    attempt += 1
                    continue
                if status in (502, 503, 504) and attempt < self.max_retries:
                    self._sleep(min(2.0**attempt, 16.0))
                    attempt += 1
                    continue
                if status in (400, 404) and allow_reinit and self._session_id and not reinitialized:
                    reinitialized = True
                    self._session_id = None
                    self._initialized = False
                    self.initialize()
                    continue
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", errors="replace")[:300]
                except Exception:
                    pass
                raise MCPError(f"HTTP {status} from {self.url}: {detail}") from exc
            except (urllib.error.URLError, TimeoutError, http.client.HTTPException, OSError) as exc:
                if attempt < self.max_retries:
                    self._sleep(min(2.0**attempt, 16.0))
                    attempt += 1
                    continue
                raise MCPError(f"Network error contacting {self.url}: {exc}") from exc

    def initialize(self) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        res = self._post(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": CLIENT_INFO,
                },
            },
            allow_reinit=False,
        )
        self._initialized = True
        return res

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        if not self._initialized:
            self.initialize()
        req_id = self._next_id
        self._next_id += 1
        msg = self._post(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}},
            }
        )
        return extract_tool_payload(msg)


def _date_prefix(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    prefix = value[:10]
    try:
        dt.date.fromisoformat(prefix)
    except ValueError:
        return None
    return prefix


def summarize_jobs(jobs: list[dict[str, Any]], today: dt.date) -> dict[str, Any]:
    """Compute exact open-job unread (>2d), stale (>7d), and past-close (>30d) counts."""
    cutoff_2d = (today - dt.timedelta(days=2)).isoformat()
    cutoff_7d = (today - dt.timedelta(days=7)).isoformat()
    cutoff_30d = (today - dt.timedelta(days=30)).isoformat()

    open_count = 0
    unread_over_2d: list[int] = []
    stale_over_7d = 0
    past_close_over_30d: list[int] = []

    for job in jobs:
        if job.get("status", "open") != "open":
            continue
        open_count += 1
        job_id = job.get("id")
        first_seen = _date_prefix(job.get("first_seen"))
        last_seen = _date_prefix(job.get("last_seen"))
        if job.get("read") is False and first_seen and first_seen < cutoff_2d:
            if isinstance(job_id, int):
                unread_over_2d.append(job_id)
        if last_seen and last_seen < cutoff_7d:
            stale_over_7d += 1
        if last_seen and last_seen < cutoff_30d:
            if isinstance(job_id, int):
                past_close_over_30d.append(job_id)

    total = len(jobs)
    stale_pct = round(100.0 * stale_over_7d / open_count, 1) if open_count else 0.0
    return {
        "today": today.isoformat(),
        "count": total,
        "open_count": open_count,
        "stale_cutoff": cutoff_7d,
        "stale_over_7d": stale_over_7d,
        "stale_pct": stale_pct,
        "past_close_cutoff": cutoff_30d,
        "past_close_over_30d": len(past_close_over_30d),
        "past_close_ids": past_close_over_30d,
        "unread_cutoff": cutoff_2d,
        "unread_over_2d": len(unread_over_2d),
        "unread_over_2d_ids": unread_over_2d,
    }


def page_search_jobs(
    client: MCPClient,
    *,
    window: str = "open",
    cities: list[str] | None = None,
    today: dt.date | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Page `search_jobs` in batches of 50 until `total` is covered, deduplicating by job ID."""
    today = today or _today_berlin()
    offset = 0
    reported_total: int | None = None
    seen_ids: set[Any] = set()
    jobs: list[dict[str, Any]] = []
    pages = 0

    while pages < MAX_PAGES:
        args: dict[str, Any] = {"window": window, "limit": PAGE_SIZE, "offset": offset}
        if cities:
            args["city"] = cities
        data = client.call_tool("search_jobs", args)
        if not isinstance(data, dict):
            raise MCPError(f"Unexpected search_jobs payload: {type(data).__name__}")
        if reported_total is None:
            reported_total = int(data.get("total", 0))
        batch = data.get("jobs") or []
        if not batch:
            break
        for job in batch:
            if not isinstance(job, dict):
                continue
            jid = job.get("id")
            if jid is not None and jid in seen_ids:
                continue
            if jid is not None:
                seen_ids.add(jid)
            jobs.append(job)
        pages += 1
        offset += len(batch)
        if reported_total is not None and offset >= reported_total:
            break

    summary = summarize_jobs(jobs, today)
    summary["window"] = window
    summary["cities"] = cities or []
    summary["reported_total"] = reported_total or 0
    summary["pages"] = pages
    return summary, jobs


def run_fixed_queries(client: MCPClient, *, today: dt.date | None = None) -> dict[str, Any]:
    """Run the exact fixed queries defined in HIR-490's agent notes."""
    today = today or _today_berlin()
    remote_summary, _ = page_search_jobs(client, window="open", cities=["Remote (EU)"], today=today)
    berlin_summary, _ = page_search_jobs(client, window="open", cities=["Berlin"], today=today)

    uk_us: dict[str, int] = {}
    for term in ("GBP", "USD", "United Kingdom"):
        res = client.call_tool(
            "search_postings",
            {"text": term, "city": ["Remote (EU)"], "limit": 0},
        )
        uk_us[term] = int(res.get("total", 0)) if isinstance(res, dict) else 0

    title_junk_parts: dict[str, int] = {}
    for needle in ("View role", "arbeitnow"):
        res = client.call_tool(
            "search_jobs",
            {"company_or_title": needle, "window": "open", "limit": 1},
        )
        title_junk_parts[needle] = int(res.get("total", 0)) if isinstance(res, dict) else 0

    se_res = client.call_tool(
        "search_jobs",
        {
            "company_or_title": "Solutions Engineer",
            "family": SOLUTIONS_MISFILED_FAMILIES,
            "window": "30d",
            "city": ["Berlin", "Remote (EU)"],
            "limit": 1,
        },
    )
    se_misfiled = int(se_res.get("total", 0)) if isinstance(se_res, dict) else 0

    return {
        "today": today.isoformat(),
        "stale_remote_eu": {
            "stale": remote_summary["stale_over_7d"],
            "total": remote_summary["count"],
            "pct": remote_summary["stale_pct"],
            "past_close_over_30d": remote_summary["past_close_over_30d"],
            "past_close_ids": remote_summary["past_close_ids"],
        },
        "stale_berlin": {
            "stale": berlin_summary["stale_over_7d"],
            "total": berlin_summary["count"],
            "pct": berlin_summary["stale_pct"],
            "past_close_over_30d": berlin_summary["past_close_over_30d"],
            "past_close_ids": berlin_summary["past_close_ids"],
        },
        "uk_us_remote_eu": uk_us,
        "title_junk": {
            "total": sum(title_junk_parts.values()),
            "parts": title_junk_parts,
        },
        "solutions_engineer_misfiled": se_misfiled,
    }


def fetch_jobs(client: MCPClient, job_ids: list[int]) -> dict[str, Any]:
    """Fetch full posting details for each job ID, capturing per-ID errors without aborting."""
    results: dict[str, Any] = {}
    ok = 0
    errors = 0
    for jid in job_ids:
        try:
            results[str(jid)] = client.call_tool("get_job", {"job_id": jid})
            ok += 1
        except MCPError as exc:
            results[str(jid)] = {"error": str(exc)}
            errors += 1
    return {"summary": {"requested": len(job_ids), "ok": ok, "errors": errors}, "jobs": results}


def _today_berlin() -> dt.date:
    return dt.datetime.now(BERLIN_TZ).date()


def _parse_date(raw: str | None) -> dt.date:
    if not raw:
        return _today_berlin()
    return dt.date.fromisoformat(raw)


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only MCP helper for Hiring Radar audits.")
    parser.add_argument(
        "--url",
        default=os.environ.get("HIRING_RADAR_MCP_URL", DEFAULT_MCP_URL),
        help="MCP endpoint URL (default: https://hiringradar.app/mcp)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_call = sub.add_parser("call", help="Call a single MCP tool with JSON arguments.")
    p_call.add_argument("tool", help="MCP tool name, e.g. search_postings")
    p_call.add_argument("args_json", nargs="?", default="{}", help="JSON object of tool arguments")
    p_call.add_argument("--out", type=Path, help="Optional output JSON path")

    p_page = sub.add_parser(
        "page-open", help="Page search_jobs completely and summarize staleness."
    )
    p_page.add_argument("--city", action="append", default=[], help="City filter (repeatable)")
    p_page.add_argument("--window", default="open", choices=["open", "30d", "90d"])
    p_page.add_argument("--today", help="Override today's date (YYYY-MM-DD)")
    p_page.add_argument("--out", type=Path, help="Write full jobs + summary JSON to this path")

    p_fixed = sub.add_parser("fixed-queries", help="Run the HIR-490 fixed trend queries.")
    p_fixed.add_argument("--today", help="Override today's date (YYYY-MM-DD)")
    p_fixed.add_argument("--out", type=Path, help="Optional output JSON path")

    p_get = sub.add_parser("get-jobs", help="Fetch full postings via get_job for given IDs.")
    p_get.add_argument("job_ids", nargs="+", type=int, help="Numeric job IDs")
    p_get.add_argument("--out", type=Path, help="Write full job records to this path")

    args = parser.parse_args(argv)
    client = MCPClient(args.url)

    try:
        if args.cmd == "call":
            parsed_args = json.loads(args.args_json)
            if not isinstance(parsed_args, dict):
                raise MCPError("args_json must decode to a JSON object")
            result = client.call_tool(args.tool, parsed_args)
            if args.out:
                _write_json(args.out, result)
                print(json.dumps({"out": str(args.out), "tool": args.tool}))
            else:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0

        if args.cmd == "page-open":
            summary, jobs = page_search_jobs(
                client,
                window=args.window,
                cities=args.city or None,
                today=_parse_date(args.today),
            )
            if args.out:
                _write_json(args.out, {"summary": summary, "jobs": jobs})
                print(json.dumps({"out": str(args.out), "summary": summary}, indent=2))
            else:
                print(json.dumps({"summary": summary, "jobs": jobs}, indent=2, ensure_ascii=False))
            return 0

        if args.cmd == "fixed-queries":
            report = run_fixed_queries(client, today=_parse_date(args.today))
            if args.out:
                _write_json(args.out, report)
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0

        if args.cmd == "get-jobs":
            bundle = fetch_jobs(client, args.job_ids)
            if args.out:
                _write_json(args.out, bundle)
                print(json.dumps({"out": str(args.out), "summary": bundle["summary"]}, indent=2))
            else:
                print(json.dumps(bundle, indent=2, ensure_ascii=False))
            return 0
    except (MCPError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
