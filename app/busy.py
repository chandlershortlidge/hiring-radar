"""Answer "busy, try again" at once instead of making every visitor wait (HIR-801).

When reads arrive faster than the server can answer them they queue, and every visitor
then waits behind everyone else, even for a request that costs nothing: on 14 Dec, at 40
simulated visitors, opening one job took 19 s. Past `limit` reads under way in this
process, a new read is answered 503 at once with `Retry-After: 1`, and the page asks once
more after that wait (web/src/api.js). The reads already under way finish in their usual
time.

Does: count the public reads under way (GET and HEAD under /api/, the data the pages
draw, plus the job list's archived-jobs check, a read sent as a POST only because its
list of ids can be long, HIR-972) and refuse the one past the limit.

Does NOT: count or refuse a write (a flag, a note), sign-in or a signed-in person's own
data (/api/auth/*, /api/me*), the AI-assistant endpoint (/mcp, which has its own rate
limit), or the pages and files of the site itself. A refused read is not an error report.

The limit is per server process (the live server runs two). HIRING_RADAR_MAX_IN_FLIGHT
sets it on the server without a code change.
"""

import json
import os

DEFAULT_LIMIT = int(os.environ.get("HIRING_RADAR_MAX_IN_FLIGHT", "24"))
BUSY = "The site is busy. Try again in a second."
_EXEMPT = ("/api/auth/", "/api/me")
# Reads sent as POST: public, stores nothing, so counted like a GET (HIR-972).
POST_READS = ("/api/jobs/matching", "/api/jobs/by-ids")


def counted(scope) -> bool:
    """Pure: whether this request is a public read the limit applies to."""
    path = scope.get("path", "")
    if scope.get("method") == "POST":
        return path in POST_READS
    return (
        scope.get("method") in ("GET", "HEAD")
        and path.startswith("/api/")
        and not path.startswith(_EXEMPT)
    )


class InFlightLimit:
    """ASGI middleware. The count lives on the event loop, which is one thread, so it needs
    no lock: it goes up when a read starts and down when its answer has been sent."""

    def __init__(self, app, limit: int = DEFAULT_LIMIT):
        self.app = app
        self.limit = limit
        self.in_flight = 0
        self.refused = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not counted(scope):
            return await self.app(scope, receive, send)
        if self.in_flight >= self.limit:
            self.refused += 1
            body = json.dumps({"detail": BUSY}).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 503,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"retry-after", b"1"),
                        (b"cache-control", b"no-store"),
                        (b"content-length", str(len(body)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        self.in_flight += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.in_flight -= 1
