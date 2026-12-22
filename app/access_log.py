"""Strip query strings from uvicorn's access log (HIR-1029).

Sign-in links arrive as `/api/auth/email/callback?token=...`, and visitors' search filters
also travel in the query string. Uvicorn's default access log writes the full request
target including `?query` to stdout, which journald captures and the public "Server logs"
workflow can print.

This module is stdlib-only so spawned uvicorn workers can resolve `StripQueryFilter` via
`logging.config.dictConfig` without importing the CLI or any third-party packages.
"""

import copy
import logging
import re

# Matches a path (starting with `/`) followed by `?` and the query/fragment up to
# whitespace or quotes, capturing the path so the query part can be dropped.
_PATH_QUERY_RE = re.compile(r"(/[^\s\"'?]*)\?[^\s\"']*")


def strip_query_from_path(path: str) -> str:
    """Drop `?` and everything after it from an HTTP request target."""
    return path.split("?", 1)[0]


def strip_query_from_text(text: str) -> str:
    """Drop `?query` from any path inside a pre-formatted access log message."""
    return _PATH_QUERY_RE.sub(r"\1", text)


class StripQueryFilter(logging.Filter):
    """Remove query strings from `uvicorn.access` records before formatting.

    Keeps the HTTP method, path, and status code. Handles both uvicorn's 5-tuple
    `record.args` (`client_addr, method, full_path, http_version, status_code`) and
    pre-formatted `record.msg` strings.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            record.args = (
                args[0],
                args[1],
                strip_query_from_path(args[2]),
                args[3],
                args[4],
            )
        elif isinstance(args, tuple) and args:
            record.args = tuple(strip_query_from_text(a) if isinstance(a, str) else a for a in args)
        elif isinstance(args, dict):
            record.args = {
                k: strip_query_from_text(v) if isinstance(v, str) else v for k, v in args.items()
            }
        if isinstance(record.msg, str) and "?" in record.msg:
            record.msg = strip_query_from_text(record.msg)
        return True


def log_config(base_config: dict) -> dict:
    """Return a copy of uvicorn's logging config with `StripQueryFilter` on `uvicorn.access`."""
    cfg = copy.deepcopy(base_config)
    cfg.setdefault("filters", {})["strip_query"] = {
        "()": "app.access_log.StripQueryFilter",
    }
    access_logger = cfg.setdefault("loggers", {}).setdefault("uvicorn.access", {})
    filters = list(access_logger.get("filters", []))
    if "strip_query" not in filters:
        filters.append("strip_query")
    access_logger["filters"] = filters
    return cfg
