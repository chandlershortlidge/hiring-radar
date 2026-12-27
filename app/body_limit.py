"""Refuse oversized requests to open endpoints before reading them (HIR-972, HIR-1030).

The job list's "which of my archived jobs are in this list" check (POST
/api/jobs/matching), the Saved and Archived views' one-request load (POST
/api/jobs/by-ids, HIR-869), and the sign-in and account addresses (/api/auth/*,
/api/me, /api/me/*, HIR-1030) are open to anyone without the site password.

Their largest real request is the first sign-in's copy of the browser's data
(POST /api/me/import: 2,000 saved + 5,000 archived job ids + a full profile),
which is about 90 KB (~100 KB worst case). Without a cap, a multi-megabyte request
could be read whole and tie up one of the two server processes.

Does: answer 413 at once, without reading the body, when a request to a capped
path declares a Content-Length over MAX_BYTES (or an invalid Content-Length);
and for chunked/streaming requests without Content-Length (or with Transfer-Encoding),
stop reading and answer 413 as soon as received bytes exceed MAX_BYTES, before
reaching the app. The web server (deploy/Caddyfile) enforces the same 256 KB cap.

Does NOT: cap any other path, or the number of ids (the routes themselves allow at
most account_data.SAVED_MAX and account_data.ARCHIVED_MAX).
"""

import json

MAX_BYTES = 256 * 1024
MCP_MAX_BYTES = 64 * 1024
PATHS = ("/api/jobs/matching", "/api/jobs/by-ids", "/api/me", "/mcp")
PREFIXES = ("/api/auth/", "/api/me/")
TOO_LARGE = "The request is too large."
_BODYLESS_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def max_bytes_for(path: str) -> int | None:
    """Pure: the byte limit for this path, or None if uncapped."""
    if path == "/mcp":
        return MCP_MAX_BYTES
    if path in PATHS or path.startswith(PREFIXES):
        return MAX_BYTES
    return None


def is_capped(path: str) -> bool:
    """Pure: whether requests to this path are subject to a body size cap."""
    return max_bytes_for(path) is not None


def too_large(scope) -> bool:
    """Pure: whether this request declares a body over the cap on a capped path."""
    limit = max_bytes_for(scope.get("path", ""))
    if limit is None:
        return False
    for name, value in scope.get("headers", []):
        if name.lower() == b"content-length":
            try:
                length = int(value)
            except ValueError:
                return True
            if length < 0 or length > limit:
                return True
    return False


async def _send_413(send) -> None:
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


class BodyLimit:
    """ASGI middleware: 413 before an oversized body is read or passed to the app."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        limit = max_bytes_for(scope.get("path", ""))
        if scope["type"] != "http" or limit is None:
            return await self.app(scope, receive, send)
        if too_large(scope):
            return await _send_413(send)
        headers = scope.get("headers", [])
        has_content_length = any(name.lower() == b"content-length" for name, _ in headers)
        has_transfer_encoding = any(name.lower() == b"transfer-encoding" for name, _ in headers)
        method = scope.get("method", "GET").upper()
        if not has_transfer_encoding and (has_content_length or method in _BODYLESS_METHODS):
            return await self.app(scope, receive, send)
        chunks: list[bytes] = []
        seen = 0
        while True:
            msg = await receive()
            if msg.get("type") == "http.disconnect":
                return
            if msg.get("type") != "http.request":
                continue
            chunk = msg.get("body", b"")
            seen += len(chunk)
            if seen > limit:
                return await _send_413(send)
            chunks.append(chunk)
            if not msg.get("more_body", False):
                break
        buffered = b"".join(chunks)
        sent_body = False

        async def replay_receive():
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        return await self.app(scope, replay_receive, send)
