"""Daily site speed and uptime from Sentry, kept in SQLite so history never ages out (HIR-789).

Does:
- Query Sentry EU (`de.sentry.io`, org `hiring-radar`, projects `hiring-radar-web` and
  `hiring-radar`) for the previous day's per-route latency (`count()`, `p50`, `p95`, `p99` of
  `span.duration` on the `spans` dataset), skipping `/assets/*`, `/mcp*`, and `127.0.0.1`
  asset paths.
- Query Sentry's uptime monitor (`id 2881923`, project `hiring-radar`, history starting
  `2026-12-13`) for daily pass share, outage count (3+ consecutive failed checks), and total
  minutes down.
- Backfill on first run for every day Sentry still holds, preserving the captured 13 Dec
  baseline ("before" week) and 20 Dec week-after ("after" week) seed rows for any days Sentry
  has already dropped.
- Build the read-only summary for `/admin`: per-address `p50`/`p95` and sampled requests for
  the last 7 days vs the 7 days before the latest marker, 7d/30d uptime summaries, and a daily
  `p95` trend for the 5 busiest addresses with markers and outages.

Does NOT:
- Store anything about visitors (no IPs, user agents, cookies, query strings, or user IDs):
  only dates, route patterns, sampled request counts, latency percentiles, markers, and
  uptime aggregates.
- Expose `SENTRY_AUTH_TOKEN` outside server-side HTTP requests to Sentry.
- Display `p99` on `/admin` (stored in SQLite for future analysis, omitted from the page).
"""

from __future__ import annotations

import json
import os
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

SENTRY_BASE_URL = "https://de.sentry.io"
SENTRY_ORG = "hiring-radar"
SENTRY_PROJECTS = ("hiring-radar-web", "hiring-radar")
UPTIME_PROJECT = "hiring-radar"
UPTIME_MONITOR_ID = "2881923"
UPTIME_START_DAY = "2026-12-13"
OUTAGE_MIN_FAILURES = 3

EVENTS_QUERY = (
    "is_transaction:true !transaction:/assets/* !transaction:/mcp* "
    "(project:hiring-radar-web OR project:hiring-radar)"
)
EVENTS_FIELDS = (
    "transaction",
    "count()",
    "p50(span.duration)",
    "p95(span.duration)",
    "p99(span.duration)",
)

SEED_SOURCE = "seed"
SENTRY_SOURCE = "sentry"

MARKER_MEMORY_UPGRADE = ("2026-12-13", "Server memory doubled, 13 Dec 2026")

BEFORE_WEEK_DAYS = (
    "2026-12-06",
    "2026-12-07",
    "2026-12-08",
    "2026-12-09",
    "2026-12-10",
    "2026-12-11",
    "2026-12-12",
)
# Captured 13 Dec 18:59 UTC (7 days before the memory upgrade): (address, total_requests, p50_ms, p95_ms)
BEFORE_BASELINE: tuple[tuple[str, int, float, float], ...] = (
    ("/api/skills", 11710, 442.0, 10014.0),
    ("/api/jobs/{job_id}", 7410, 11.0, 766.0),
    ("/api/jobs/counts", 5675, 1919.0, 36251.0),
    ("/{path}", 4920, 14.0, 3991.0),
    ("/api/jobs", 4450, 617.0, 8011.0),
    ("/api/stats", 2465, 1590.0, 35226.0),
    ("/api/taxonomy", 2410, 23.0, 1252.0),
    ("/api/skills/rising", 2385, 297.0, 11174.0),
    ("/api/auth/state", 2365, 88.0, 3254.0),
    ("/api/skills/related", 2095, 554.0, 14149.0),
)

AFTER_WEEK_DAYS = (
    "2026-12-14",
    "2026-12-15",
    "2026-12-16",
    "2026-12-17",
    "2026-12-18",
    "2026-12-19",
    "2026-12-20",
)
# Captured 20 Dec 18:00 UTC (first week after the memory upgrade): (address, total_requests, p50_ms, p95_ms)
AFTER_BASELINE: tuple[tuple[str, int, float, float], ...] = (
    ("/api/skills", 120840, 8.0, 247.0),
    ("/api/jobs/places", 93240, 6.0, 76.0),
    ("/{path}", 67715, 4.0, 29.0),
    ("/api/jobs/counts", 64210, 7.0, 1435.0),
    ("/api/jobs/{job_id}", 51960, 8.0, 61.0),
    ("/api/jobs", 45760, 6.0, 480.0),
    ("/api/stats", 38120, 11.0, 969.0),
    ("/api/taxonomy", 37885, 13.0, 32.0),
    ("/api/skills/related", 36975, 6.0, 489.0),
    ("/api/auth/state", 36305, 16.0, 43.0),
    ("/api/skills/rising", 33495, 7.0, 305.0),
)

_OK_STATUSES = {"ok", "success", "up", "0", "passed"}
_FAIL_STATUSES = {"failure", "failed", "down", "error", "timeout", "1", "2", "3"}


@dataclass(frozen=True)
class SpeedRow:
    day: str
    address: str
    sampled_requests: int
    p50_ms: float
    p95_ms: float
    p99_ms: float | None = None
    source: str = SENTRY_SOURCE


@dataclass(frozen=True)
class UptimeDay:
    day: str
    pass_share: float
    outage_count: int
    down_minutes: float
    outage_notes: str | None = None


@dataclass(frozen=True)
class Marker:
    day: str
    label: str


@dataclass(frozen=True)
class PeriodStats:
    sampled_requests: int
    p50_ms: float
    p95_ms: float


@dataclass(frozen=True)
class AddressSummary:
    address: str
    display: str
    recent: PeriodStats | None
    before: PeriodStats | None
    p50_change_pct: float | None
    p95_change_pct: float | None


@dataclass(frozen=True)
class UptimeWindow:
    days_window: int
    days_recorded: int
    pass_share: float | None
    outage_count: int
    down_minutes: float


@dataclass(frozen=True)
class TrendSeries:
    address: str
    display: str
    points: dict[str, float]  # day -> p95_ms


@dataclass(frozen=True)
class AdminSiteSpeed:
    recent_start: str
    recent_end: str
    before_start: str | None
    before_end: str | None
    latest_marker: Marker | None
    markers: list[Marker]
    rows: list[AddressSummary]
    trend_days: list[str]
    trend_series: list[TrendSeries]
    outage_days: list[UptimeDay]
    uptime_7d: UptimeWindow
    uptime_30d: UptimeWindow
    has_sentry_data: bool


@dataclass
class SyncResult:
    days_synced: int = 0
    speed_rows: int = 0
    uptime_days: int = 0
    skipped_days: int = 0
    seeded_rows: int = 0
    errors: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.errors is None:
            self.errors = []

    def line(self) -> str:
        parts = [
            f"site-speed: synced {self.days_synced} day(s)",
            f"{self.speed_rows} speed row(s)",
            f"{self.uptime_days} uptime day(s)",
        ]
        if self.skipped_days:
            parts.append(f"{self.skipped_days} already stored")
        if self.seeded_rows:
            parts.append(f"{self.seeded_rows} seed row(s) ensured")
        if self.errors:
            parts.append(f"{len(self.errors)} error(s)")
        return ", ".join(parts)


# --- address filtering & normalization -----------------------------------------------------


def normalize_address(raw: str | None) -> str | None:
    """Normalize a Sentry transaction name into a clean route address, or None to skip it.

    Skips static assets (`/assets/*`), MCP connections (`/mcp*`), and `127.0.0.1` asset paths.
    Strips any query string so no visitor parameter can ever be stored.
    """
    if not raw or not isinstance(raw, str):
        return None
    addr = raw.strip().split("?", 1)[0].strip()
    if not addr:
        return None
    low = addr.lower()
    if "127.0.0.1" in low:
        return None
    if low.startswith("/assets/") or low.startswith("assets/") or "/assets/" in low:
        return None
    if low == "/mcp" or low.startswith("/mcp/"):
        return None
    if addr == "/{path:path}":
        return "/{path}"
    return addr


def display_address(address: str) -> str:
    return "page itself (/{path})" if address == "/{path}" else address


# --- Sentry EU API helpers -----------------------------------------------------------------


def _next_day(day: str) -> str:
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def _prev_day(day: str, delta: int = 1) -> str:
    return (date.fromisoformat(day) - timedelta(days=delta)).isoformat()


def events_url(
    day: str,
    base_url: str = SENTRY_BASE_URL,
    org: str = SENTRY_ORG,
) -> str:
    """Build the Sentry EU events API URL for one UTC day on the spans dataset."""
    params: list[tuple[str, str]] = [
        ("dataset", "spans"),
        ("project", "-1"),
        ("query", EVENTS_QUERY),
        ("start", f"{day}T00:00:00Z"),
        ("end", f"{_next_day(day)}T00:00:00Z"),
        ("sort", "-count()"),
        ("per_page", "100"),
    ]
    for field in EVENTS_FIELDS:
        params.append(("field", field))
    base = base_url.rstrip("/")
    return f"{base}/api/0/organizations/{urllib.parse.quote(org, safe='')}/events/?{urllib.parse.urlencode(params)}"


def uptime_checks_url(
    day: str,
    base_url: str = SENTRY_BASE_URL,
    org: str = SENTRY_ORG,
    project: str = UPTIME_PROJECT,
    monitor_id: str = UPTIME_MONITOR_ID,
) -> str:
    """Build the Sentry EU uptime monitor checks URL for one UTC day."""
    params = urllib.parse.urlencode(
        {
            "start": f"{day}T00:00:00Z",
            "end": f"{_next_day(day)}T00:00:00Z",
            "per_page": "1500",
        }
    )
    base = base_url.rstrip("/")
    return (
        f"{base}/api/0/projects/{urllib.parse.quote(org, safe='')}/"
        f"{urllib.parse.quote(project, safe='')}/uptime/"
        f"{urllib.parse.quote(monitor_id, safe='')}/checks/?{params}"
    )


def sentry_get_json(url: str, token: str, timeout: float = 30.0) -> object:
    """Fetch JSON from Sentry using a server-side Bearer token."""
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _float_or_none(val: object) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def parse_speed_events(day: str, payload: object) -> list[SpeedRow]:
    """Pure: turn a Sentry `/events/` JSON response into normalized `SpeedRow`s for `day`."""
    if not isinstance(payload, dict):
        return []
    raw_rows = payload.get("data")
    if not isinstance(raw_rows, list):
        return []

    # Group by normalized address in case two raw names normalize to the same route
    # (e.g., `/{path}` and `/{path:path}`).
    grouped: dict[str, list[tuple[int, float, float, float | None]]] = {}
    for item in raw_rows:
        if not isinstance(item, dict):
            continue
        addr = normalize_address(item.get("transaction"))
        if addr is None:
            continue
        count_val = _float_or_none(item.get("count()"))
        p50 = _float_or_none(item.get("p50(span.duration)"))
        p95 = _float_or_none(item.get("p95(span.duration)"))
        p99 = _float_or_none(item.get("p99(span.duration)"))
        if count_val is None or p50 is None or p95 is None:
            continue
        count = int(round(count_val))
        if count <= 0:
            continue
        grouped.setdefault(addr, []).append((count, p50, p95, p99))

    out: list[SpeedRow] = []
    for addr, parts in grouped.items():
        total = sum(c for c, _, _, _ in parts)
        p50 = sum(c * v for c, v, _, _ in parts) / total
        p95 = sum(c * v for c, _, v, _ in parts) / total
        p99_parts = [(c, v) for c, _, _, v in parts if v is not None]
        p99 = sum(c * v for c, v in p99_parts) / sum(c for c, _ in p99_parts) if p99_parts else None
        out.append(
            SpeedRow(
                day=day,
                address=addr,
                sampled_requests=total,
                p50_ms=round(p50, 2),
                p95_ms=round(p95, 2),
                p99_ms=round(p99, 2) if p99 is not None else None,
                source=SENTRY_SOURCE,
            )
        )
    out.sort(key=lambda r: (-r.sampled_requests, r.address))
    return out


def _check_time(item: dict) -> str:
    for key in ("scheduledCheckTime", "timestamp", "checked_at", "time"):
        val = item.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


def _check_is_ok(item: dict) -> bool | None:
    raw = item.get("status")
    if raw is None:
        raw = item.get("checkStatus")
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if s in _OK_STATUSES:
        return True
    if s in _FAIL_STATUSES or "fail" in s or "error" in s or "timeout" in s or "down" in s:
        return False
    return None


def parse_uptime_payload(day: str, payload: object) -> UptimeDay | None:
    """Pure: turn a Sentry uptime monitor payload into one `UptimeDay`, or None if empty.

    Supports both:
    - a list of minute-by-minute check objects (or `{"data": [...]}`), where 3+ consecutive
      failed checks count as an outage; and
    - a pre-aggregated summary dict (`pass_share`/`uptime_percentage`, `outage_count`/`outages`,
      `down_minutes`/`downtime_seconds`).
    """
    if day < UPTIME_START_DAY:
        return None

    checks: list[dict] | None = None
    if isinstance(payload, list):
        checks = [x for x in payload if isinstance(x, dict)]
    elif isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            checks = [x for x in payload["data"] if isinstance(x, dict)]
        elif isinstance(payload.get("checks"), list):
            checks = [x for x in payload["checks"] if isinstance(x, dict)]
        else:
            # Summary payload format
            share = _float_or_none(payload.get("pass_share"))
            if share is None:
                pct = _float_or_none(payload.get("uptime_percentage"))
                if pct is not None:
                    share = pct / 100.0 if pct > 1.0 else pct
            if share is None:
                passed = _float_or_none(payload.get("checks_passed"))
                total = _float_or_none(payload.get("checks_total"))
                if passed is not None and total and total > 0:
                    share = passed / total
            if share is None:
                return None
            share = max(0.0, min(1.0, share))
            outages_raw = payload.get("outages")
            if isinstance(outages_raw, list):
                outage_count = len(outages_raw)
                notes = json.dumps(outages_raw) if outages_raw else None
            else:
                outage_count = int(_float_or_none(payload.get("outage_count")) or 0)
                notes = (
                    payload.get("outage_notes")
                    if isinstance(payload.get("outage_notes"), str)
                    else None
                )
            down_min = _float_or_none(payload.get("down_minutes"))
            if down_min is None:
                down_sec = _float_or_none(payload.get("downtime_seconds"))
                down_min = (down_sec / 60.0) if down_sec is not None else 0.0
            return UptimeDay(
                day=day,
                pass_share=round(share, 6),
                outage_count=max(0, outage_count),
                down_minutes=round(max(0.0, down_min), 2),
                outage_notes=notes,
            )

    if not checks:
        return None

    # Sort chronologically when timestamps are present.
    ordered = sorted(checks, key=_check_time)
    total = 0
    passed = 0
    outages: list[dict] = []
    run: list[dict] = []

    def _flush_run() -> None:
        if len(run) >= OUTAGE_MIN_FAILURES:
            outages.append(
                {
                    "start": _check_time(run[0]),
                    "end": _check_time(run[-1]),
                    "minutes": len(run),
                }
            )
        run.clear()

    for item in ordered:
        ok = _check_is_ok(item)
        if ok is None:
            continue
        total += 1
        if ok:
            passed += 1
            _flush_run()
        else:
            run.append(item)
    _flush_run()

    if total == 0:
        return None
    down_minutes = float(sum(o["minutes"] for o in outages))
    return UptimeDay(
        day=day,
        pass_share=round(passed / total, 6),
        outage_count=len(outages),
        down_minutes=round(down_minutes, 2),
        outage_notes=json.dumps(outages) if outages else None,
    )


def fetch_speed_day(
    day: str,
    token: str,
    *,
    base_url: str = SENTRY_BASE_URL,
    org: str = SENTRY_ORG,
    get_json: Callable[[str, str], object] = sentry_get_json,
) -> list[SpeedRow]:
    url = events_url(day, base_url=base_url, org=org)
    return parse_speed_events(day, get_json(url, token))


def fetch_uptime_day(
    day: str,
    token: str,
    *,
    base_url: str = SENTRY_BASE_URL,
    org: str = SENTRY_ORG,
    project: str = UPTIME_PROJECT,
    monitor_id: str = UPTIME_MONITOR_ID,
    get_json: Callable[[str, str], object] = sentry_get_json,
) -> UptimeDay | None:
    if day < UPTIME_START_DAY:
        return None
    url = uptime_checks_url(day, base_url=base_url, org=org, project=project, monitor_id=monitor_id)
    try:
        payload = get_json(url, token)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    return parse_uptime_payload(day, payload)


# --- database storage & seeding ------------------------------------------------------------


def store_speed_day(
    conn: sqlite3.Connection,
    day: str,
    rows: list[SpeedRow],
    source: str = SENTRY_SOURCE,
) -> int:
    """Store one day's speed rows idempotently.

    When `source == 'sentry'` and `rows` is non-empty, replaces any prior rows for `day`
    (including `'seed'` rows). When `source == 'seed'`, uses `INSERT OR IGNORE` so live
    Sentry rows are never overwritten.
    """
    if not rows:
        return 0
    with conn:
        if source == SENTRY_SOURCE:
            conn.execute("DELETE FROM site_speed_day WHERE day = ?", (day,))
            conn.executemany(
                "INSERT INTO site_speed_day"
                " (day, address, sampled_requests, p50_ms, p95_ms, p99_ms, source)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (r.day, r.address, r.sampled_requests, r.p50_ms, r.p95_ms, r.p99_ms, source)
                    for r in rows
                ],
            )
            return len(rows)
        before = conn.total_changes
        conn.executemany(
            "INSERT OR IGNORE INTO site_speed_day"
            " (day, address, sampled_requests, p50_ms, p95_ms, p99_ms, source)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (r.day, r.address, r.sampled_requests, r.p50_ms, r.p95_ms, r.p99_ms, source)
                for r in rows
            ],
        )
        return conn.total_changes - before


def store_uptime_day(conn: sqlite3.Connection, uptime: UptimeDay) -> None:
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO site_uptime_day"
            " (day, pass_share, outage_count, down_minutes, outage_notes)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                uptime.day,
                uptime.pass_share,
                uptime.outage_count,
                uptime.down_minutes,
                uptime.outage_notes,
            ),
        )


def add_marker(conn: sqlite3.Connection, day: str, label: str) -> None:
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO site_speed_marker (day, label) VALUES (?, ?)",
            (day, label),
        )


def _split_week_rows(
    days: tuple[str, ...], baseline: tuple[tuple[str, int, float, float], ...]
) -> list[SpeedRow]:
    n = len(days)
    out: list[SpeedRow] = []
    for address, total, p50, p95 in baseline:
        base, rem = divmod(total, n)
        for i, day in enumerate(days):
            out.append(
                SpeedRow(
                    day=day,
                    address=address,
                    sampled_requests=base + (1 if i < rem else 0),
                    p50_ms=p50,
                    p95_ms=p95,
                    p99_ms=None,
                    source=SEED_SOURCE,
                )
            )
    return out


def ensure_seed_data(conn: sqlite3.Connection) -> int:
    """Ensure the 13 Dec marker and the captured before/after weeks exist for any days
    that do not already have live Sentry data."""
    add_marker(conn, *MARKER_MEMORY_UPGRADE)
    added = 0
    for days, baseline in (
        (BEFORE_WEEK_DAYS, BEFORE_BASELINE),
        (AFTER_WEEK_DAYS, AFTER_BASELINE),
    ):
        sentry_days = {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT day FROM site_speed_day WHERE source = ? AND day BETWEEN ? AND ?",
                (SENTRY_SOURCE, days[0], days[-1]),
            ).fetchall()
        }
        rows = [r for r in _split_week_rows(days, baseline) if r.day not in sentry_days]
        if rows:
            with conn:
                before = conn.total_changes
                conn.executemany(
                    "INSERT OR IGNORE INTO site_speed_day"
                    " (day, address, sampled_requests, p50_ms, p95_ms, p99_ms, source)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            r.day,
                            r.address,
                            r.sampled_requests,
                            r.p50_ms,
                            r.p95_ms,
                            r.p99_ms,
                            SEED_SOURCE,
                        )
                        for r in rows
                    ],
                )
                added += conn.total_changes - before
    return added


def has_sentry_rows(conn: sqlite3.Connection, day: str | None = None) -> bool:
    if day is None:
        row = conn.execute(
            "SELECT 1 FROM site_speed_day WHERE source = ? LIMIT 1", (SENTRY_SOURCE,)
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT 1 FROM site_speed_day WHERE source = ? AND day = ? LIMIT 1",
            (SENTRY_SOURCE, day),
        ).fetchone()
    return row is not None


def has_uptime_row(conn: sqlite3.Connection, day: str) -> bool:
    row = conn.execute("SELECT 1 FROM site_uptime_day WHERE day = ? LIMIT 1", (day,)).fetchone()
    return row is not None


def _backfill_completed(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT backfill_completed_at FROM site_speed_sync_state WHERE id = 1"
    ).fetchone()
    return row is not None and row[0] is not None


def _mark_backfill_completed(conn: sqlite3.Connection, day: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO site_speed_sync_state (id, backfill_completed_at) VALUES (1, ?)"
            " ON CONFLICT(id) DO UPDATE SET backfill_completed_at = excluded.backfill_completed_at",
            (day,),
        )


def _format_sync_error(day: str, kind: str, exc: BaseException) -> str:
    """Sanitized one-line error summary; never includes auth headers, tokens, or response bodies."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"{day} {kind}: HTTP {exc.code}"
    if isinstance(exc, urllib.error.URLError):
        reason = type(exc.reason).__name__ if exc.reason is not None else "URLError"
        return f"{day} {kind}: URLError ({reason})"
    return f"{day} {kind}: {type(exc).__name__}"


# --- daily sync & backfill -----------------------------------------------------------------


def sync_day(
    conn: sqlite3.Connection,
    day: str,
    fetch_speed: Callable[[str], list[SpeedRow]],
    fetch_uptime: Callable[[str], UptimeDay | None] | None = None,
    *,
    force: bool = False,
) -> SyncResult:
    """Sync one UTC day from Sentry (speed + uptime when `day >= UPTIME_START_DAY`).

    Speed and uptime are checked and fetched independently, so a failure on one endpoint
    does not prevent retrying the missing half on the next run. Network/HTTP errors are
    caught and recorded as sanitized messages in `res.errors`.
    """
    res = SyncResult()
    need_speed = force or not has_sentry_rows(conn, day)
    need_uptime = (
        fetch_uptime is not None
        and day >= UPTIME_START_DAY
        and (force or not has_uptime_row(conn, day))
    )
    if not need_speed and not need_uptime:
        res.skipped_days += 1
        return res

    if need_speed:
        try:
            rows = fetch_speed(day)
        except (urllib.error.URLError, TimeoutError) as exc:
            res.errors.append(_format_sync_error(day, "speed", exc))
        else:
            if rows:
                res.speed_rows += store_speed_day(conn, day, rows, source=SENTRY_SOURCE)
                res.days_synced += 1

    if need_uptime and fetch_uptime is not None:
        try:
            uptime = fetch_uptime(day)
        except (urllib.error.URLError, TimeoutError) as exc:
            res.errors.append(_format_sync_error(day, "uptime", exc))
        else:
            if uptime is not None:
                store_uptime_day(conn, uptime)
                res.uptime_days += 1

    return res


def backfill(
    conn: sqlite3.Connection,
    today: str,
    fetch_speed: Callable[[str], list[SpeedRow]],
    fetch_uptime: Callable[[str], UptimeDay | None] | None = None,
    *,
    max_days: int = 30,
    force: bool = False,
) -> SyncResult:
    """Backfill every day Sentry still holds, walking backwards from yesterday up to `max_days`.

    Preserves the captured baseline and week-after seed rows for any days Sentry no longer holds.
    Marks backfill completed only when the scan finishes with zero errors so partial failures
    automatically retry missing speed/uptime days on the next `daily_sync`.
    """
    res = SyncResult()
    empty_streak = 0
    for offset in range(1, max_days + 1):
        day = _prev_day(today, offset)
        need_speed = force or not has_sentry_rows(conn, day)
        need_uptime = (
            fetch_uptime is not None
            and day >= UPTIME_START_DAY
            and (force or not has_uptime_row(conn, day))
        )
        if not need_speed and not need_uptime:
            res.skipped_days += 1
            empty_streak = 0
            continue
        day_res = sync_day(conn, day, fetch_speed, fetch_uptime, force=force)
        res.days_synced += day_res.days_synced
        res.speed_rows += day_res.speed_rows
        res.uptime_days += day_res.uptime_days
        res.errors.extend(day_res.errors)
        speed_errored = any(e.startswith(f"{day} speed:") for e in day_res.errors)
        if need_speed and day_res.speed_rows == 0 and not speed_errored:
            empty_streak += 1
            # Keep scanning at least back through the 13 Dec baseline week; after that,
            # three empty days in a row means Sentry has aged out older data.
            if empty_streak >= 3 and day < BEFORE_WEEK_DAYS[0]:
                break
        elif need_speed:
            empty_streak = 0

    res.seeded_rows = ensure_seed_data(conn)
    if not res.errors:
        _mark_backfill_completed(conn, today)
    return res


def daily_sync(
    conn: sqlite3.Connection,
    today: str,
    fetch_speed: Callable[[str], list[SpeedRow]],
    fetch_uptime: Callable[[str], UptimeDay | None] | None = None,
    *,
    max_backfill_days: int = 30,
) -> SyncResult:
    """First run (or after an incomplete backfill): backfill every day Sentry still holds.
    Subsequent runs: sync yesterday."""
    if not _backfill_completed(conn):
        return backfill(
            conn,
            today,
            fetch_speed,
            fetch_uptime,
            max_days=max_backfill_days,
        )
    yesterday = _prev_day(today, 1)
    return sync_day(conn, yesterday, fetch_speed, fetch_uptime, force=True)


def env_token(env: dict[str, str] | None = None) -> str:
    source = os.environ if env is None else env
    return source.get("SENTRY_AUTH_TOKEN", "").strip()


# --- read queries for /admin ---------------------------------------------------------------


def _period_stats(conn: sqlite3.Connection, start: str, end: str) -> dict[str, PeriodStats]:
    """Request-weighted p50 and p95 per address over `[start, end]` (both days included)."""
    rows = conn.execute(
        "SELECT address,"
        " sum(sampled_requests) AS reqs,"
        " sum(p50_ms * sampled_requests) / sum(sampled_requests) AS p50,"
        " sum(p95_ms * sampled_requests) / sum(sampled_requests) AS p95"
        " FROM site_speed_day"
        " WHERE day BETWEEN ? AND ? AND sampled_requests > 0"
        " GROUP BY address",
        (start, end),
    ).fetchall()
    return {
        r["address"]: PeriodStats(
            sampled_requests=int(r["reqs"]),
            p50_ms=round(float(r["p50"]), 1),
            p95_ms=round(float(r["p95"]), 1),
        )
        for r in rows
    }


def _pct_change(now_val: float, before_val: float) -> float | None:
    if before_val <= 0:
        return None
    return round(100.0 * (now_val - before_val) / before_val, 1)


def _uptime_window(conn: sqlite3.Connection, anchor_day: str, days: int) -> UptimeWindow:
    start = _prev_day(anchor_day, days - 1)
    rows = conn.execute(
        "SELECT pass_share, outage_count, down_minutes FROM site_uptime_day"
        " WHERE day BETWEEN ? AND ?",
        (start, anchor_day),
    ).fetchall()
    if not rows:
        return UptimeWindow(
            days_window=days,
            days_recorded=0,
            pass_share=None,
            outage_count=0,
            down_minutes=0.0,
        )
    avg_pass = sum(float(r["pass_share"]) for r in rows) / len(rows)
    outages = sum(int(r["outage_count"]) for r in rows)
    down = sum(float(r["down_minutes"]) for r in rows)
    return UptimeWindow(
        days_window=days,
        days_recorded=len(rows),
        pass_share=round(avg_pass, 6),
        outage_count=outages,
        down_minutes=round(down, 1),
    )


def build_admin_view(
    conn: sqlite3.Connection,
    now: str,
    *,
    trend_limit_days: int = 60,
    top_n: int = 5,
) -> AdminSiteSpeed | None:
    """Build the `/admin` Site speed data from SQLite. Returns None if migration 058 is absent."""
    try:
        latest_row = conn.execute("SELECT max(day) FROM site_speed_day").fetchone()
        markers_raw = conn.execute(
            "SELECT day, label FROM site_speed_marker ORDER BY day, id"
        ).fetchall()
    except sqlite3.OperationalError:
        return None

    today = now[:10]
    yesterday = _prev_day(today, 1)
    recent_end = latest_row[0] if (latest_row and latest_row[0]) else yesterday
    recent_start = _prev_day(recent_end, 6)

    markers = [Marker(r["day"], r["label"]) for r in markers_raw]
    latest_marker = markers[-1] if markers else None
    if latest_marker is not None:
        before_end = _prev_day(latest_marker.day, 1)
        before_start = _prev_day(latest_marker.day, 7)
        before_map = _period_stats(conn, before_start, before_end)
    else:
        before_start = None
        before_end = None
        before_map = {}

    recent_map = _period_stats(conn, recent_start, recent_end)
    all_addresses = set(recent_map) | set(before_map)

    summaries: list[AddressSummary] = []
    for addr in all_addresses:
        rec = recent_map.get(addr)
        bef = before_map.get(addr)
        p50_chg = _pct_change(rec.p50_ms, bef.p50_ms) if (rec and bef) else None
        p95_chg = _pct_change(rec.p95_ms, bef.p95_ms) if (rec and bef) else None
        summaries.append(
            AddressSummary(
                address=addr,
                display=display_address(addr),
                recent=rec,
                before=bef,
                p50_change_pct=p50_chg,
                p95_change_pct=p95_chg,
            )
        )
    summaries.sort(
        key=lambda r: (
            -(r.recent.sampled_requests if r.recent else 0),
            -(r.before.sampled_requests if r.before else 0),
            r.address,
        )
    )

    # Top N busiest addresses for the p95 trend line chart.
    top_addresses = [s.address for s in summaries[:top_n]]
    trend_start = _prev_day(recent_end, trend_limit_days - 1)
    day_rows = conn.execute(
        "SELECT DISTINCT day FROM site_speed_day WHERE day BETWEEN ? AND ? ORDER BY day",
        (trend_start, recent_end),
    ).fetchall()
    speed_days = {r[0] for r in day_rows}

    # Include marker days and uptime outage days on the timeline if within range.
    uptime_rows = conn.execute(
        "SELECT day, pass_share, outage_count, down_minutes, outage_notes"
        " FROM site_uptime_day WHERE day BETWEEN ? AND ? ORDER BY day",
        (trend_start, recent_end),
    ).fetchall()
    outage_days = [
        UptimeDay(
            day=r["day"],
            pass_share=float(r["pass_share"]),
            outage_count=int(r["outage_count"]),
            down_minutes=float(r["down_minutes"]),
            outage_notes=r["outage_notes"],
        )
        for r in uptime_rows
        if int(r["outage_count"]) > 0
    ]

    timeline_set = set(speed_days)
    if speed_days:
        min_d, max_d = min(speed_days), max(speed_days)
        for m in markers:
            if min_d <= m.day <= max_d:
                timeline_set.add(m.day)
        for o in outage_days:
            if min_d <= o.day <= max_d:
                timeline_set.add(o.day)
        # Fill every calendar day between min_d and max_d so x-axis spacing is proportional to time.
        cur = date.fromisoformat(min_d)
        end_d = date.fromisoformat(max_d)
        while cur <= end_d:
            timeline_set.add(cur.isoformat())
            cur += timedelta(days=1)
    trend_days = sorted(timeline_set)

    trend_series: list[TrendSeries] = []
    if top_addresses and trend_days:
        placeholders = ",".join("?" * len(top_addresses))
        pts_raw = conn.execute(
            f"SELECT day, address, p95_ms FROM site_speed_day"
            f" WHERE address IN ({placeholders}) AND day BETWEEN ? AND ?",
            (*top_addresses, trend_days[0], trend_days[-1]),
        ).fetchall()
        by_addr: dict[str, dict[str, float]] = {a: {} for a in top_addresses}
        for r in pts_raw:
            by_addr[r["address"]][r["day"]] = float(r["p95_ms"])
        trend_series = [
            TrendSeries(address=a, display=display_address(a), points=by_addr[a])
            for a in top_addresses
        ]

    # Uptime anchor: latest uptime day if present, else yesterday.
    latest_uptime_row = conn.execute("SELECT max(day) FROM site_uptime_day").fetchone()
    uptime_anchor = (
        latest_uptime_row[0] if (latest_uptime_row and latest_uptime_row[0]) else yesterday
    )
    uptime_7d = _uptime_window(conn, uptime_anchor, 7)
    uptime_30d = _uptime_window(conn, uptime_anchor, 30)

    return AdminSiteSpeed(
        recent_start=recent_start,
        recent_end=recent_end,
        before_start=before_start,
        before_end=before_end,
        latest_marker=latest_marker,
        markers=markers,
        rows=summaries,
        trend_days=trend_days,
        trend_series=trend_series,
        outage_days=outage_days,
        uptime_7d=uptime_7d,
        uptime_30d=uptime_30d,
        has_sentry_data=has_sentry_rows(conn),
    )
