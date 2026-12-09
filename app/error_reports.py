"""Send the dashboard server's errors to Sentry, with no visitor details (HIR-259).

Does: start the Sentry SDK when `SENTRY_DSN` is set, so an unhandled error in a request
becomes one grouped entry in Sentry (decisions/2026-11-25-hir-259-errors-go-to-sentry.md).

Speed (HIR-728): one request in five (TRACE_RATE) is timed and sent, named by its route
("/api/jobs/{job_id}"), through the same filter as an error: no query string, no visitor.

Does NOT: send anything when the key is absent; profile, or keep logs;
collect who the visitor is (address, cookies, headers, request bodies, query strings,
local variables, MCP tool inputs and outputs), or any email address or sign-in token. The browser side is web/src/errorReports.js.
"""

import os
import re

# Every automatic collection category that could carry a visitor detail, switched off.
DATA_COLLECTION = {
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_headers": {"request": {"mode": "off"}},  # X-Forwarded-For holds the visitor's address
    "http_bodies": [],
    "url_query_params": {"mode": "off"},
    "stack_frame_variables": False,
    "mcp": {"inputs": False, "outputs": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "graphql": {"document": False, "variables": False},
    "database_query_data": False,
}


# Signed-in people (HIR-561): an email address, or a sign-in token or its hash, can end up in
# an error message, a log line kept as a breadcrumb, or an outgoing request's address. Every
# string in the event is searched for them. A token is `secrets.token_urlsafe(32)` (43
# characters) and a hash is 64 hex characters, so any run of 40 or more such characters goes;
# Sentry's own ids (32 hex) are shorter, and the keys below hold only Sentry's own fields or
# names from the code.
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{40,}")
_SENTRY_OWN = {
    "event_id",
    "timestamp",
    "start_timestamp",
    "release",
    "dist",
    "sdk",
    "contexts",
    "debug_meta",
    "modules",
    "platform",
    "environment",
    "level",
    # where a stack frame is: a long function or file name is not a token
    "function",
    "module",
    "filename",
    "abs_path",
}


def _redact(value):
    if isinstance(value, str):
        return _TOKEN.sub("[token]", _EMAIL.sub("[email]", value))
    if isinstance(value, dict):
        return {k: (v if k in _SENTRY_OWN else _redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


# Not our errors: the other side hung up before its request finished (a closed tab, a tool
# that gave up, a request in flight when a deploy restarted the app). Reporting them files a
# ticket nobody can act on (9 Dec, the first evening server reports were on).
_NOT_OURS = {"ClientDisconnect"}


def scrub(event: dict, _hint: dict | None = None) -> dict | None:
    """The last filter before an event leaves: no user block, no query string, no
    headers, cookies, body or client address, whatever an integration added; and no email
    address or sign-in token anywhere in what is left. Returns None, which drops the event,
    for an error in `_NOT_OURS`."""
    values = (event.get("exception") or {}).get("values") or []
    if values and values[-1].get("type") in _NOT_OURS:
        return None
    event.pop("user", None)
    req = event.get("request")
    if isinstance(req, dict):
        for k in ("query_string", "cookies", "headers", "data", "env"):
            req.pop(k, None)
        if isinstance(req.get("url"), str):
            req["url"] = req["url"].split("?", 1)[0]
    event.pop("server_name", None)
    return _redact(event)


TRACE_RATE = 0.2


def _no_query(value):
    return value.split("?", 1)[0] if isinstance(value, str) else value


def scrub_span(span: dict, _hint: dict | None = None) -> dict:
    """The last filter before a timed span leaves (HIR-728): no query string in its name or
    any attribute, no attribute holding one, and no email address or sign-in token."""
    for k in ("name", "description"):
        if k in span:
            span[k] = _no_query(span[k])
    attrs = span.get("attributes")
    if isinstance(attrs, dict):
        span["attributes"] = {
            k: _no_query(v)
            for k, v in attrs.items()
            if "query" not in k and "client.address" not in k
        }
    return _redact(span)


def options(dsn: str) -> dict:
    return {
        "dsn": dsn,
        "data_collection": DATA_COLLECTION,
        "before_send": scrub,
        "traces_sample_rate": TRACE_RATE,
        "before_send_span": scrub_span,
        "auto_session_tracking": False,
        "server_name": "",
        "max_request_body_size": "never",
    }


def start(env: dict | None = None) -> bool:
    """Start Sentry if the key is set. Returns whether it started."""
    dsn = (env if env is not None else os.environ).get("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    import sentry_sdk

    sentry_sdk.init(**options(dsn))
    return True
