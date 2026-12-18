"""Refuse an oversized archived-jobs check before reading it (HIR-972).

The job list's "which of my archived jobs are in this list" check (POST
/api/jobs/matching) is open to anyone. Its largest real request, 5,000 job ids, is about
45 KB. Without a cap, a 20 MB request was read whole and echoed back in the error,
holding one of the two server processes for seconds.

Does: answer 413 at once, without reading the body, when the request says it is over
MAX_BYTES (its Content-Length). The web server (deploy/Caddyfile) caps the same path at
the same size, which also covers a request that does not say its length.

The Saved and Archived views' one-request load (POST /api/jobs/by-ids, HIR-869) takes
the same list of ids, so it has the same cap.

Does NOT: cap any other path, or the number of ids (the route itself allows at most
account_data.ARCHIVED_MAX).
"""

import json

MAX_BYTES = 256 * 1024
PATHS = ("/api/jobs/matching", "/api/jobs/by-ids")
TOO_LARGE = "The request is too large."


def too_large(scope) -> bool:
    """Pure: whether this request declares a body over the cap on a capped path."""
    if scope.get("path") not in PATHS:
        return False
    for name, value in scope.get("headers", []):
        if name == b"content-length":
            try:
                return int(value) > MAX_BYTES
            except ValueError:
                return True
    return False


class BodyLimit:
    """ASGI middleware: 413 before the body is read."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not too_large(scope):
            return await self.app(scope, receive, send)
        body = json.dumps({"detail": TOO_LARGE}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
