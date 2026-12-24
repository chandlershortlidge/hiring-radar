"""Resolve the real visitor IP when requests arrive through Cloudflare (HIR-471).

Behind Cloudflare's orange cloud, every connection to Caddy comes from a Cloudflare edge
address, so without unwrapping Cloudflare's `CF-Connecting-IP` header all visitors behind
a PoP would share one rate-limit bucket.

This module provides defense in depth alongside `deploy/Caddyfile`:
- Caddy 2.6.2 strips `CF-Connecting-IP` on any connection outside Cloudflare's published
  IPv4/IPv6 ranges and sets `trusted_proxies` to those same ranges on `reverse_proxy`.
- Uvicorn's `ProxyHeadersMiddleware` trusts `127.0.0.1` (Caddy) and sets `scope["client"]`
  to the peer that connected to Caddy.
- `CloudflareIPMiddleware` (wrapped outermost in `app/api.py`) checks whether that peer is
  inside Cloudflare's published ranges. Only when it is does it replace `scope["client"]`
  with the visitor IP from `CF-Connecting-IP` (falling back to the rightmost non-Cloudflare
  IP in `X-Forwarded-For`). Requests from any other address ignore both headers completely,
  so nobody can spoof a visitor address to bypass rate limits.

Does NOT: trust `CF-Connecting-IP` or `X-Forwarded-For` from non-Cloudflare addresses,
fetch ranges over the network at startup, or write visitor IP addresses to disk.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable

# Published Cloudflare proxy egress ranges (https://www.cloudflare.com/ips/).
# Kept in sync with deploy/Caddyfile (enforced by tests/test_cloudflare_proxy.py).
CLOUDFLARE_IPV4_CIDRS: tuple[str, ...] = (
    "173.245.48.0/20",
    "103.21.244.0/22",
    "103.22.200.0/22",
    "103.31.4.0/22",
    "141.101.64.0/18",
    "108.162.192.0/18",
    "190.93.240.0/20",
    "188.114.96.0/20",
    "197.234.240.0/22",
    "198.41.128.0/17",
    "162.158.0.0/15",
    "104.16.0.0/13",
    "104.24.0.0/14",
    "172.64.0.0/13",
    "131.0.72.0/22",
)

CLOUDFLARE_IPV6_CIDRS: tuple[str, ...] = (
    "2400:cb00::/32",
    "2606:4700::/32",
    "2803:f800::/32",
    "2405:b500::/32",
    "2405:8100::/32",
    "2a06:98c0::/29",
    "2c0f:f248::/32",
)

CLOUDFLARE_CIDRS: tuple[str, ...] = CLOUDFLARE_IPV4_CIDRS + CLOUDFLARE_IPV6_CIDRS

CLOUDFLARE_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = tuple(
    ipaddress.ip_network(cidr) for cidr in CLOUDFLARE_CIDRS
)


def _parse_ip(raw: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Parse a bare IP literal (unwrapping IPv4-mapped IPv6), or None if invalid."""
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def is_cloudflare_ip(host: str | None) -> bool:
    """True when `host` is a valid IP inside Cloudflare's published proxy ranges."""
    ip = _parse_ip(host)
    if ip is None:
        return False
    return any(ip in net for net in CLOUDFLARE_NETWORKS)


def resolve_client_ip(peer_host: str | None, headers: Iterable[tuple[bytes, bytes]]) -> str | None:
    """Return the canonical visitor IP if `peer_host` is a Cloudflare proxy, else None."""
    if not is_cloudflare_ip(peer_host):
        return None

    cf_values: list[str] = []
    xff_values: list[str] = []
    for name, value in headers:
        key = name.lower()
        if key == b"cf-connecting-ip":
            cf_values.append(value.decode("latin-1"))
        elif key == b"x-forwarded-for":
            xff_values.append(value.decode("latin-1"))

    # Cloudflare overwrites CF-Connecting-IP with the single real visitor IP.
    for raw in cf_values:
        ip = _parse_ip(raw)
        if ip is not None:
            return ip.compressed

    # Fallback if CF-Connecting-IP is absent: rightmost non-Cloudflare IP in X-Forwarded-For.
    if xff_values:
        parts = [part.strip() for val in xff_values for part in val.split(",") if part.strip()]
        for part in reversed(parts):
            ip = _parse_ip(part)
            if ip is not None and not any(ip in net for net in CLOUDFLARE_NETWORKS):
                return ip.compressed

    return None


class CloudflareIPMiddleware:
    """Outermost ASGI middleware: unwrap Cloudflare's visitor IP before rate limiters run."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            client = scope.get("client")
            peer = client[0] if client else None
            real = resolve_client_ip(peer, scope.get("headers") or ())
            if real:
                scope = {**scope, "client": (real, 0)}
        return await self.app(scope, receive, send)
