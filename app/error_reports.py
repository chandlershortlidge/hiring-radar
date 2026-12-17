"""Send the dashboard server's errors to Sentry, with no visitor details (HIR-259).

Does: start the Sentry SDK when `SENTRY_DSN` is set, so an unhandled error in a request
becomes one grouped entry in Sentry (decisions/2026-11-25-hir-259-errors-go-to-sentry.md).

Speed (HIR-728): one request in five (TRACE_RATE) is timed and sent, named by its route
("/api/jobs/{job_id}"), through the same filter as an error: no query string, no visitor.

HIR-750: `/mcp` requests are not timed (the admin page's MCP section covers their speed and
how each call ended); their errors are still reported. Each event names its release, the
same short git commit the MCP usage log stores. `install_hooks` sends errors raised outside
a request too: in the main thread, a background thread, or an async task nobody awaited.

Does NOT: send anything when the key is absent; profile, or keep logs;
collect who the visitor is (address, cookies, headers, request bodies, query strings,
local variables, MCP tool inputs and outputs), or any email address or sign-in token. The browser side is web/src/errorReports.js.
"""

import os
import re
import sys
import threading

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


def _unknown_mcp_resource(value: dict) -> bool:
    """An MCP client asked for a resource that doesn't exist (HIR-953, a QA probe): the
    server answered "unknown resource" correctly, so nothing of ours failed. It sits anywhere
    in the chain, because the server re-raises it as an MCPError. Matched on the MCP
    library's module too: langsmith has an unrelated ResourceNotFoundError we still want."""
    return value.get("type") == "ResourceNotFoundError" and str(
        value.get("module") or ""
    ).startswith("mcp.")


def scrub(event: dict, _hint: dict | None = None) -> dict | None:
    """The last filter before an event leaves: no user block, no query string, no
    headers, cookies, body or client address, whatever an integration added; and no email
    address or sign-in token anywhere in what is left. Returns None, which drops the event,
    for an error in `_NOT_OURS`."""
    values = (event.get("exception") or {}).get("values") or []
    if values and values[-1].get("type") in _NOT_OURS:
        return None
    if any(_unknown_mcp_resource(v) for v in values):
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


UNTIMED_PATHS = ("/mcp",)  # timed by the MCP usage log instead (HIR-750)


def _path_of(context: dict) -> str | None:
    scope = context.get("asgi_scope") or {}
    path = scope.get("path") if isinstance(scope, dict) else None
    if path is None:
        name = (context.get("transaction_context") or {}).get("name")
        path = name if isinstance(name, str) else None
    return path.split("?", 1)[0] if isinstance(path, str) else None


def traces_sampler(context: dict) -> float:
    """One request in five is timed (TRACE_RATE), except the MCP route: never."""
    path = _path_of(context)
    if path is not None and any(path == p or path.startswith(p + "/") for p in UNTIMED_PATHS):
        return 0.0
    return TRACE_RATE


def options(dsn: str) -> dict:
    from app import mcp_usage

    return {
        "dsn": dsn,
        "release": mcp_usage.release(),
        "data_collection": DATA_COLLECTION,
        "before_send": scrub,
        "traces_sampler": traces_sampler,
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


# --- errors outside a request (HIR-750) -------------------------------------------------------


def report(error: BaseException, where: str, echo: bool = True) -> None:
    """Send one error to Sentry, if it is on, and say so on stderr (unless the caller already
    printed it). Never raises: the hooks below call it while something has gone wrong."""
    if echo:
        print(f"  [error] {where}: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
    try:
        import sentry_sdk

        if sentry_sdk.is_initialized():
            sentry_sdk.capture_exception(error)
    except Exception:  # noqa: BLE001 - reporting must not raise a second error
        pass


def install_hooks() -> None:
    """Report an uncaught error in the main thread or in any other thread. The previous
    hooks still run, so the traceback is printed as before."""
    previous_sys, previous_thread = sys.excepthook, threading.excepthook

    def on_main(kind, error, tb):
        if not issubclass(kind, KeyboardInterrupt):
            report(error, "uncaught error")
        previous_sys(kind, error, tb)

    def on_thread(args):
        if args.exc_value is not None and not issubclass(args.exc_type, SystemExit):
            name = args.thread.name if args.thread is not None else "a thread"
            report(args.exc_value, f"uncaught error in {name}")
        previous_thread(args)

    if not getattr(sys.excepthook, "_hiring_radar", False):
        on_main._hiring_radar = True  # type: ignore[attr-defined]
        sys.excepthook = on_main
    if not getattr(threading.excepthook, "_hiring_radar", False):
        on_thread._hiring_radar = True  # type: ignore[attr-defined]
        threading.excepthook = on_thread


def install_loop_hook(loop) -> None:
    """Report an error from an async task nobody awaited, or a callback that raised, on
    `loop`; asyncio's own handler still logs it."""

    def on_loop(loop, context):
        error = context.get("exception")
        if isinstance(error, BaseException):
            report(error, context.get("message") or "error in the event loop")
        loop.default_exception_handler(context)

    loop.set_exception_handler(on_loop)
