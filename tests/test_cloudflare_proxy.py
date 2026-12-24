"""Cloudflare proxy (orange cloud) trusted-proxy and real-IP tests (HIR-471).

Proves:
- `app/client_ip.py` unwraps `CF-Connecting-IP` only when the peer is inside Cloudflare's
  published IPv4/IPv6 ranges, and ignores spoofed headers from any other address.
- Both `/api/*` (`PublicApiRateLimit`) and `/mcp` (`mcp_server.RateLimit`) count against the
  real visitor IP when behind Cloudflare and against the real peer IP when spoofed directly.
- `deploy/Caddyfile` lists the exact same Cloudflare CIDR set in `@not_cloudflare` and every
  `reverse_proxy` block, validates under real `caddy 2.6.2`, and strips a forged
  `CF-Connecting-IP` sent from a non-Cloudflare peer end-to-end.
"""

from __future__ import annotations

import asyncio
import http.server
import json
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from app import client_ip, mcp_server
from app.rate_limit import PublicApiRateLimit
from testbench.serve import bench_caddyfile
from tests.test_caddyfile_domain import sites

ROOT = Path(__file__).resolve().parent.parent
CADDYFILE = ROOT / "deploy" / "Caddyfile"
DUMMY_BCRYPT = "$2a$14$abcdefghijklmnopqrstuuABCDEFGHIJKLMNOPQRSTUVWXYZ01234"


def _run_asgi(app, *, peer: str, path: str = "/api/stats", method: str = "GET", headers=()):
    """Invoke an ASGI app with an explicit `scope['client']` peer IP and raw headers."""
    sent: list[dict] = []
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers],
        "client": (peer, 443),
        "server": ("hiringradar.app", 443),
    }

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], dict(start.get("headers", [])), body


# --- unit tests: client_ip resolution -------------------------------------------------------


def test_cloudflare_peer_unwraps_cf_connecting_ip_ipv4_and_ipv6():
    assert (
        client_ip.resolve_client_ip(
            "173.245.48.10",
            [
                (b"cf-connecting-ip", b"203.0.113.50"),
                (b"x-forwarded-for", b"9.9.9.9, 203.0.113.50"),
            ],
        )
        == "203.0.113.50"
    )
    # IPv6 Cloudflare edge and IPv6 visitor (canonical compressed form).
    assert (
        client_ip.resolve_client_ip(
            "2606:4700::1234",
            [(b"CF-Connecting-IP", b"2001:0db8:0000:0000:0000:0000:0000:0001")],
        )
        == "2001:db8::1"
    )
    # IPv4-mapped IPv6 Cloudflare peer is recognized too.
    assert (
        client_ip.resolve_client_ip(
            "::ffff:104.16.0.5",
            [(b"cf-connecting-ip", b"198.51.100.7")],
        )
        == "198.51.100.7"
    )


def test_non_cloudflare_peer_cannot_spoof_cf_connecting_ip_or_xff():
    for peer in ("198.51.100.99", "127.0.0.1", "::1", "testclient", "", None):
        assert (
            client_ip.resolve_client_ip(
                peer,
                [
                    (b"cf-connecting-ip", b"203.0.113.50"),
                    (b"x-forwarded-for", b"203.0.113.51"),
                ],
            )
            is None
        )


def test_cloudflare_peer_falls_back_to_rightmost_non_cloudflare_xff_when_header_missing():
    # Client tried to spoof 1.1.1.1 on the left; Cloudflare appended real IP 203.0.113.50.
    assert (
        client_ip.resolve_client_ip(
            "173.245.48.10",
            [(b"x-forwarded-for", b"1.1.1.1, 203.0.113.50, 173.245.48.10")],
        )
        == "203.0.113.50"
    )
    # Malformed CF-Connecting-IP falls back safely rather than raising or accepting garbage.
    assert (
        client_ip.resolve_client_ip(
            "173.245.48.10",
            [(b"cf-connecting-ip", b"not-an-ip"), (b"x-forwarded-for", b"203.0.113.77")],
        )
        == "203.0.113.77"
    )
    assert client_ip.resolve_client_ip("173.245.48.10", [(b"cf-connecting-ip", b"garbage")]) is None


# --- rate-limit integration: real IP vs spoofed IP ------------------------------------------


def test_public_api_rate_limit_keys_on_real_visitor_ip_behind_cloudflare_and_blocks_spoofing():
    now = [1000.0]

    async def ok_app(scope, receive, send):
        body = (scope["client"][0]).encode()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": body})

    stack = client_ip.CloudflareIPMiddleware(
        PublicApiRateLimit(ok_app, burst=2, rate=0.01, clock=lambda: now[0])
    )

    # 1. Two visitors behind the same Cloudflare edge IP get separate buckets.
    for visitor in ("203.0.113.10", "203.0.113.11"):
        for _ in range(2):
            status, _, body = _run_asgi(
                stack,
                peer="173.245.48.10",
                headers=[("CF-Connecting-IP", visitor)],
            )
            assert status == 200 and body == visitor.encode()

    # 2. Same visitor rotating across another Cloudflare PoP still shares their bucket -> 429.
    status, _, _ = _run_asgi(
        stack,
        peer="104.16.0.5",
        headers=[("CF-Connecting-IP", "203.0.113.10")],
    )
    assert status == 429

    # 3. Direct non-Cloudflare caller forging rotating CF-Connecting-IP headers is still counted
    #    against their real peer IP (198.51.100.99) and hits 429 on the 3rd request.
    for i in range(2):
        status, _, body = _run_asgi(
            stack,
            peer="198.51.100.99",
            headers=[("CF-Connecting-IP", f"203.0.113.{100 + i}")],
        )
        assert status == 200 and body == b"198.51.100.99"

    status, _, _ = _run_asgi(
        stack,
        peer="198.51.100.99",
        headers=[("CF-Connecting-IP", "203.0.113.200")],
    )
    assert status == 429


def test_mcp_rate_limit_keys_on_real_visitor_ip_behind_cloudflare_and_blocks_spoofing():
    now = [1000.0]

    async def ok_mcp(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    stack = client_ip.CloudflareIPMiddleware(
        mcp_server.RateLimit(
            ok_mcp,
            clock=lambda: now[0],
            burst=10,
            rate=10,
            ip_burst=2,
            ip_rate=0.01,
            new_burst=10,
            new_rate=10,
        )
    )

    # Visitor A behind Cloudflare uses up their 2-request IP ceiling.
    for _ in range(2):
        status, _, _ = _run_asgi(
            stack,
            peer="173.245.48.10",
            path="/mcp",
            method="POST",
            headers=[("CF-Connecting-IP", "203.0.113.20")],
        )
        assert status == 200
    status, _, _ = _run_asgi(
        stack,
        peer="104.16.0.5",
        path="/mcp",
        method="POST",
        headers=[("CF-Connecting-IP", "203.0.113.20")],
    )
    assert status == 429

    # Visitor B behind the same Cloudflare edge is unaffected.
    status, _, _ = _run_asgi(
        stack,
        peer="173.245.48.10",
        path="/mcp",
        method="POST",
        headers=[("CF-Connecting-IP", "203.0.113.21")],
    )
    assert status == 200

    # Non-Cloudflare caller forging different CF-Connecting-IP values still hits 429.
    for i in range(2):
        status, _, _ = _run_asgi(
            stack,
            peer="198.51.100.88",
            path="/mcp",
            method="POST",
            headers=[("CF-Connecting-IP", f"203.0.113.{50 + i}")],
        )
        assert status == 200
    status, _, _ = _run_asgi(
        stack,
        peer="198.51.100.88",
        path="/mcp",
        method="POST",
        headers=[("CF-Connecting-IP", "203.0.113.99")],
    )
    assert status == 429


# --- Caddyfile sync + real Caddy 2.6.2 verification -----------------------------------------


def test_caddyfile_cloudflare_cidrs_match_app_and_cover_every_reverse_proxy():
    site = sites()["hiringradar.app"]
    expected = list(client_ip.CLOUDFLARE_CIDRS)

    m = re.search(r"@not_cloudflare not remote_ip (.+)", site)
    assert m, "deploy/Caddyfile must define @not_cloudflare matcher"
    assert m.group(1).split() == expected
    assert "request_header @not_cloudflare -CF-Connecting-IP" in site

    proxies = re.findall(r"reverse_proxy 127\.0\.0\.1:8000 \{(.*?)\}", site, re.S)
    assert len(proxies) == 6
    for block in proxies:
        tm = re.search(r"trusted_proxies (.+)", block)
        assert tm, f"missing trusted_proxies in reverse_proxy block:\n{block}"
        assert tm.group(1).split() == expected


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_create_app_runs_cloudflare_middleware_before_rate_limits(tmp_path):
    """Verify app/api.py wires CloudflareIPMiddleware outermost so create_app() rate limits
    see the unwrapped visitor IP rather than the Cloudflare edge IP."""
    from app import api, db

    db_path = tmp_path / "app.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    conn.close()
    app = api.create_app(db_path=db_path, api_rate_burst=2, api_rate_per_sec=0.01)

    for visitor in ("203.0.113.30", "203.0.113.31"):
        for _ in range(2):
            status, _, _ = _run_asgi(
                app,
                peer="173.245.48.10",
                path="/api/stats",
                headers=[("CF-Connecting-IP", visitor)],
            )
            assert status == 200

    # Visitor 203.0.113.30 is now out of burst across another Cloudflare PoP -> 429.
    status, _, _ = _run_asgi(
        app,
        peer="104.16.0.5",
        path="/api/stats",
        headers=[("CF-Connecting-IP", "203.0.113.30")],
    )
    assert status == 429

    # Non-Cloudflare peer forging CF-Connecting-IP is still throttled on its own peer IP.
    for i in range(2):
        status, _, _ = _run_asgi(
            app,
            peer="198.51.100.77",
            path="/api/stats",
            headers=[("CF-Connecting-IP", f"203.0.113.{120 + i}")],
        )
        assert status == 200
    status, _, _ = _run_asgi(
        app,
        peer="198.51.100.77",
        path="/api/stats",
        headers=[("CF-Connecting-IP", "203.0.113.199")],
    )
    assert status == 429


def test_real_caddy_validates_caddyfile_and_strips_spoofed_cf_connecting_ip():
    """Run against the real `caddy` binary (2.6.2 in Debian 12 and CI) when available."""
    if shutil.which("caddy") is None:
        return

    raw = CADDYFILE.read_text()
    # 1. `caddy validate` accepts the full production deploy/Caddyfile.
    with tempfile.NamedTemporaryFile("w", suffix=".Caddyfile") as f:
        f.write(raw.replace("REPLACE_WITH_BCRYPT_HASH", DUMMY_BCRYPT))
        f.flush()
        res = subprocess.run(
            ["caddy", "validate", "--config", f.name, "--adapter", "caddyfile"],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr

    # 2. Live Caddy 2.6.2 strips forged CF-Connecting-IP and X-Forwarded-For from a
    #    non-Cloudflare peer (127.0.0.1) before proxying to the backend.
    seen_headers: list[dict[str, str]] = []

    class EchoHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen_headers.append({k.lower(): v for k, v in self.headers.items()})
            body = json.dumps(seen_headers[-1]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    app_port = _free_port()
    caddy_port = _free_port()
    backend = http.server.ThreadingHTTPServer(("127.0.0.1", app_port), EchoHandler)
    t = threading.Thread(target=backend.serve_forever, daemon=True)
    t.start()

    with tempfile.NamedTemporaryFile("w", suffix=".Caddyfile") as cfg:
        cfg.write(bench_caddyfile(raw, caddy_port, app_port, DUMMY_BCRYPT))
        cfg.flush()
        proc = subprocess.Popen(
            ["caddy", "run", "--config", cfg.name, "--adapter", "caddyfile"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            url = f"http://127.0.0.1:{caddy_port}/api/stats"
            req = urllib.request.Request(
                url,
                headers={
                    "CF-Connecting-IP": "203.0.113.99",
                    "X-Forwarded-For": "203.0.113.88",
                },
            )
            deadline = time.monotonic() + 5.0
            last_err: Exception | None = None
            data = None
            while time.monotonic() < deadline:
                try:
                    with urllib.request.urlopen(req, timeout=2) as r:
                        data = json.loads(r.read().decode())
                    break
                except Exception as exc:  # noqa: BLE001
                    last_err = exc
                    time.sleep(0.1)
            assert data is not None, f"Caddy did not answer: {last_err}"
            assert "cf-connecting-ip" not in data
            assert data.get("x-forwarded-for") == "127.0.0.1"
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            backend.shutdown()
            backend.server_close()
