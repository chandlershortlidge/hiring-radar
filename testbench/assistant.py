"""Two helpers for the bench's AI assistant suite (web/e2e/bench/assistant.spec.js, HIR-1009).

    uv run python -m testbench.assistant connect http://127.0.0.1:8010/mcp
    uv run python -m testbench.assistant fingerprint web/bench-out/bench.db

connect: open a connection with the `mcp` package's own client (the library assistant apps
and their makers build on, not the suite's hand-written requests), list the tools, ask one
first question (open jobs, one result) and print {"server", "tools", "first"} as JSON; or
{"error"} and exit 1 when a step fails.

fingerprint: print one hash per table of the database, read-only, leaving out the
assistant connection's own usage log (the one thing a call is meant to write, on its own
connection, after it answers). Two equal prints mean nothing else changed.

Does NOT: connect anywhere but the address it is given (the suite only passes the bench's),
call a model, or open the database for writing.
"""

import asyncio
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

from mcp import Client

# The usage log (app/mcp_usage.py): written after every call by design, never by a tool.
USAGE_LOG = {"mcp_call", "mcp_session", "mcp_call_daily"}


async def first_contact(url: str) -> dict:
    async with Client(url, read_timeout_seconds=20) as client:
        tools = await client.list_tools()
        first = await client.call_tool("search_jobs", {"limit": 1})
        return {
            "server": getattr(getattr(client, "server_info", None), "name", None),
            "tools": sorted(t.name for t in tools.tools),
            "first": {
                "is_error": bool(first.is_error),
                "data": first.structured_content,
                "text": " ".join(getattr(c, "text", "") or "" for c in first.content)[:1500],
            },
        }


def fingerprint(db: Path) -> dict[str, str]:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
        out = {}
        for t in tables:
            if t in USAGE_LOG:
                continue
            h = hashlib.sha256()
            # Every row, in a fixed order, so the hash changes with any insert, edit or delete.
            for row in conn.execute(f'SELECT * FROM "{t}" ORDER BY 1'):
                h.update(repr(row).encode())
            out[t] = h.hexdigest()
        return out
    finally:
        conn.close()


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] not in ("connect", "fingerprint"):
        print(
            json.dumps(
                {"error": "usage: python -m testbench.assistant connect|fingerprint <target>"}
            )
        )
        return 2
    try:
        if args[0] == "connect":
            print(json.dumps(asyncio.run(first_contact(args[1]))))
        else:
            print(json.dumps(fingerprint(Path(args[1]))))
    except Exception as e:  # the suite prints this as the failure
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
