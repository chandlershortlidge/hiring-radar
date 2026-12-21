"""Per-IP rate limiting for public /api/* reads (HIR-1265).

Protects the server's two uvicorn workers from scrapers or single-IP traffic spikes while
leaving normal browsing, the robot visitor, and the test bench unaffected.

Does:
  - count public API reads (`busy.counted(scope)`: GET/HEAD under /api/ excluding
    /api/auth/* and /api/me*, plus POST /api/jobs/matching and /api/jobs/by-ids);
  - enforce a per-IP token bucket (`DEFAULT_BURST` burst, `DEFAULT_RATE` req/s sustained)
    shared across server workers via `mcp_server.SharedCounts` (RAM disk in /dev/shm,
    one-way hashed keys — raw IP addresses are never written to disk);
  - return HTTP 429 Too Many Requests with `Retry-After` and `Cache-Control: no-store`.

Does NOT:
  - limit `/mcp` (has its own `mcp_server.RateLimit`), `/hooks/sentry`, `/admin`,
    `/api/auth/*`, `/api/me*`, or static HTML/JS/CSS assets;
  - block when `burst <= 0` or `rate <= 0` (allows disabling via env if needed).
"""

import json
import math
import os
import time
from typing import Callable

from app import busy
from app.mcp_server import Buckets, SharedCounts

DEFAULT_BURST = int(os.environ.get("HIRING_RADAR_API_RATE_BURST", "400"))
DEFAULT_RATE = float(os.environ.get("HIRING_RADAR_API_RATE_PER_SEC", "12.0"))
TOO_MANY = "Too many requests. Please slow down and try again shortly."


def client_address(scope) -> str:
    """Visitor IP address from ASGI scope (populated by uvicorn --proxy-headers behind Caddy)."""
    client = scope.get("client")
    if client and client[0]:
        return str(client[0])
    return "unknown"


class PublicApiRateLimit:
    """ASGI middleware: per-IP token bucket for public /api/* reads."""

    def __init__(
        self,
        app,
        burst: int = DEFAULT_BURST,
        rate: float = DEFAULT_RATE,
        clock: Callable[[], float] | None = None,
        shared: SharedCounts | None = None,
    ):
        self.app = app
        self.enabled = burst > 0 and rate > 0
        chosen_clock = clock or (time.time if shared is not None else time.monotonic)
        self.buckets = Buckets(burst, rate, chosen_clock, shared=shared, kind="api_public")
        self.refused = 0

    async def __call__(self, scope, receive, send):
        if not self.enabled or scope["type"] != "http" or not busy.counted(scope):
            return await self.app(scope, receive, send)
        wait = self.buckets.take(client_address(scope))
        if wait > 0:
            self.refused += 1
            retry_after = str(max(1, math.ceil(wait)))
            body = json.dumps({"detail": TOO_MANY}).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"retry-after", retry_after.encode()),
                        (b"cache-control", b"no-store"),
                        (b"content-length", str(len(body)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        return await self.app(scope, receive, send)
