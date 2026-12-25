"""The admin page: every collected place and career track with its state, and the month's
spending against each limit we have (HIR-398).

Does: answer three questions from what is already stored, and draw them as one page.
`overview` gives one row per place and per track (app/scope.py's list, in its order):
state, read mode, postings stored, open now, waiting to be read, first and last collection
day, days collected, kinds of source, and for an incubating row how ready it is to go live.
`spend` gives the month's model reading, JSearch requests and board searches, each next to
its limit. `costs` gives what each model run actually cost, by day and kind of run, per
posting by model, and per eval run (app/run_cost.py, HIR-449). `mcp_use` gives the MCP
tools' calls, error rate and slowest call per day (app/mcp_usage.py, HIR-448);
`mcp_telemetry` the MCP section above it: how calls ended, retry loops, clients, empty
searches, trends, the robot benchmark and before/after a release (app/mcp_telemetry.py,
HIR-750). `page` turns them into HTML; `incubating_section` turns the same rows into the
Monday summary's lines, so the page and the summary cannot print different numbers.

Does NOT: change anything. There is no button and no write: switching a place or track to
live is a line in app/scope.py, through a reviewed pull request. It does not check who is
asking either: `/admin` is kept private by the web server's password
(decisions/2026-11-23-hir-398-…, tests/test_admin.py reads deploy/Caddyfile). It calls no
model, and it is the one reader that shows incubating places and tracks, so nothing a
visitor can reach (app/api.py's read routes, app/mcp_server.py) may call it.

Invariants: every count is a count of distinct jobs; a job posted for two places counts
in both rows, a job in a place and on a track counts in both tables' rows. "Open" is
app/queries.py's open rule and "waiting to be read" is the pipeline's own queue with the
held jobs included, so neither can drift from what the dashboard and the collector mean.
"""

import html
import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from app import (
    caretaker,
    mcp_telemetry as tel,
    mcp_usage,
    poll,
    run_cost,
    scope,
    site_speed as site_speed_mod,
)
from app.ingest import family_of
from app.launch_read import MAX_LAUNCH_COST_EUR
from app.pipeline import pending_counts_by_family, pending_counts_by_place
from app.queries import open_clause
from app.reread_cost import USAGE_KEYS, Tokens, price_eur
from app.sources import jsearch

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
PLACE, TRACK = "place", "track"


# --- how ready an incubating row is ---------------------------------------------------------


@dataclass(frozen=True)
class Ready:
    """What is on record towards switching an incubating place or track to live."""

    skill_list: bool | None  # None for a place: every place uses the one shared list
    goldens: int  # reviewed Goldens drawn from its postings
    launch_sample: str | None  # day of the latest labelling sample drawn only from it

    def text(self) -> str:
        skills = {
            None: "skill list: the shared one",
            True: "skill list: yes",
            False: "skill list: not yet",
        }[self.skill_list]
        sample = (
            f"launch check sample: {self.launch_sample}"
            if self.launch_sample
            else "launch check sample: none"
        )
        return f"{skills}; Goldens: {self.goldens}; {sample}"


_PICKS_CACHE: list[tuple[str, list[dict]]] | None = None
_GOLDENS_CACHE: frozenset[str] | None = None


def labelling_picks(evals: Path = EVALS) -> list[tuple[str, list[dict]]]:
    """Every labelling run's picked postings, as (run id, picks), oldest run first. A run
    whose record cannot be read is skipped: the page must still load."""
    global _PICKS_CACHE
    use_cache = evals == EVALS
    if use_cache and _PICKS_CACHE is not None:
        return list(_PICKS_CACHE)
    runs = []
    for path in sorted((evals / "labeling").glob("*/picks.json")):
        try:
            picks = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(picks, list) and picks:
            runs.append((path.parent.name, [p for p in picks if isinstance(p, dict)]))
    if use_cache:
        _PICKS_CACHE = list(runs)
    return runs


def reviewed_goldens(evals: Path = EVALS) -> set[str]:
    """The ids of the Goldens that exist and are not drafts."""
    global _GOLDENS_CACHE
    use_cache = evals == EVALS
    if use_cache and _GOLDENS_CACHE is not None:
        return set(_GOLDENS_CACHE)
    out = set()
    for path in (evals / "goldens").glob("golden_*.json"):
        try:
            golden = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not golden.get("draft"):
            out.add(golden.get("id") or path.stem)
    if use_cache:
        _GOLDENS_CACHE = frozenset(out)
    return out


def _belongs(kind: str, name: str, pick: dict) -> bool:
    """Was this labelled posting one of the place's, or one of the track's? A labelling run
    records a posting's first place and its title; the track is read off the title by the
    rule that sorted the job when it was stored."""
    if kind == PLACE:
        return pick.get("place") == name
    return family_of(pick.get("title") or "") == name


def _run_day(run_id: str) -> str:
    return f"{run_id[:4]}-{run_id[4:6]}-{run_id[6:8]}" if run_id[:8].isdigit() else run_id


def readiness(kind: str, name: str, runs: list[tuple[str, list[dict]]], goldens: set[str]) -> Ready:
    """Pure: the ready hint for one incubating place or track, from the labelling runs'
    picks and the ids of the reviewed Goldens."""
    drawn = {p.get("golden_id") for _, picks in runs for p in picks if _belongs(kind, name, p)}
    whole = [run_id for run_id, picks in runs if all(_belongs(kind, name, p) for p in picks)]
    skill_list = None if kind == PLACE else scope.TRACKS[name].read == scope.READ_NOW
    return Ready(skill_list, len(drawn & goldens), _run_day(whole[-1]) if whole else None)


# --- employer-concentration launch-readiness gate (HIR-1300) -------------------------------

MAX_TOP3_EMPLOYER_SHARE = 0.20


@dataclass(frozen=True)
class EmployerSkew:
    """Per-city employer concentration for one career track (HIR-1300)."""

    place: str
    postings: int
    employers: int
    top3: tuple[tuple[str, int], ...]
    top3_share: float  # 0.0..1.0; 1.0 when postings == 0
    passes: bool


def employer_concentration(
    rows: Iterable[tuple[str, str | None]],
    places: Iterable[str],
    max_top3_share: float = MAX_TOP3_EMPLOYER_SHARE,
) -> list[EmployerSkew]:
    """Pure: compute top-3 employer share per place and apply the launch-readiness gate.

    `rows` is an iterable of `(place, company)` pairs (one per non-duplicate job-place).
    Company names are grouped case-insensitively after stripping whitespace; the most
    common display spelling is kept for reporting. A place passes only when it has at least
    one posting and its top-3 employers account for `<= max_top3_share`.
    """
    counts_by_place: dict[str, Counter[str]] = defaultdict(Counter)
    display_by_place: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    for place, company in rows:
        raw = (company or "").strip() or "(unknown)"
        key = raw.lower()
        counts_by_place[place][key] += 1
        display_by_place[place][key][raw] += 1

    out: list[EmployerSkew] = []
    for place in places:
        counts = counts_by_place.get(place)
        if not counts:
            out.append(EmployerSkew(place, 0, 0, (), 1.0, False))
            continue
        total = sum(counts.values())
        top_keys = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        top3 = tuple((display_by_place[place][k].most_common(1)[0][0], cnt) for k, cnt in top_keys)
        share = sum(cnt for _, cnt in top3) / total
        passes = share <= max_top3_share + 1e-9
        out.append(EmployerSkew(place, total, len(counts), top3, share, passes))
    return out


def track_employer_skew(
    conn: sqlite3.Connection,
    track: str,
    places: Iterable[str] | None = None,
    max_top3_share: float = MAX_TOP3_EMPLOYER_SHARE,
) -> list[EmployerSkew]:
    """Read live (non-duplicate) stored postings for `track` and compute per-place employer skew."""
    from app.db import live_job_clause

    target_places = (
        tuple(places) if places is not None else (scope.track_places(track) or scope.places())
    )
    rows = conn.execute(
        "SELECT jp.place, j.company"
        " FROM job j JOIN job_place jp ON jp.job_id = j.id"
        f" WHERE j.family = ? AND {live_job_clause()}",
        (track,),
    ).fetchall()
    return employer_concentration(((r[0], r[1]) for r in rows), target_places, max_top3_share)


def incubating_track_skew(
    conn: sqlite3.Connection, max_top3_share: float = MAX_TOP3_EMPLOYER_SHARE
) -> dict[str, list[EmployerSkew]]:
    """Employer skew per place for every incubating career track, in scope.TRACKS order."""
    return {
        track: track_employer_skew(conn, track, max_top3_share=max_top3_share)
        for track in scope.incubating_tracks()
    }


# --- the rows -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    kind: str  # PLACE or TRACK
    name: str
    state: str  # scope.LIVE or scope.INCUBATING
    read: str  # scope.READ_NOW or scope.READ_LATER
    stored: int
    open_now: int
    waiting: int  # stored and still to be read by the model, held on purpose or not
    first_day: str | None  # YYYY-MM-DD the first posting was stored; None with nothing stored
    last_day: str | None  # YYYY-MM-DD a posting was last seen
    days: int  # first_day to last_day, both included; 0 with nothing stored
    sources: int  # kinds of source that supplied a posting
    ready: Ready | None  # incubating rows only


def _build_row(
    kind: str,
    name: str,
    state: str,
    read: str,
    stats: tuple[int, str | None, str | None, int],
    waiting: int,
    sources: int,
    ready: Ready | None,
) -> Row:
    stored, first, last, open_now = stats
    first_day, last_day = (first[:10], last[:10]) if stored else (None, None)
    days = (date.fromisoformat(last_day) - date.fromisoformat(first_day)).days + 1 if stored else 0
    return Row(
        kind,
        name,
        state,
        read,
        stored,
        open_now,
        waiting,
        first_day,
        last_day,
        days,
        sources,
        ready,
    )


def _place_stats(
    conn: sqlite3.Connection, now: str
) -> dict[str, tuple[int, str | None, str | None, int]]:
    open_sql, open_params = open_clause(now)
    rows = conn.execute(
        f"SELECT jp.place, count(*), min(j.first_seen), max(j.last_seen),"
        f" sum(CASE WHEN {open_sql} THEN 1 ELSE 0 END)"
        f" FROM job_place jp JOIN job j ON j.id = jp.job_id"
        f" GROUP BY jp.place",
        open_params,
    ).fetchall()
    return {r[0]: (r[1], r[2], r[3], r[4] or 0) for r in rows}


def _track_stats(
    conn: sqlite3.Connection, now: str
) -> dict[str, tuple[int, str | None, str | None, int]]:
    open_sql, open_params = open_clause(now)
    rows = conn.execute(
        f"SELECT j.family, count(*), min(j.first_seen), max(j.last_seen),"
        f" sum(CASE WHEN {open_sql} THEN 1 ELSE 0 END)"
        f" FROM job j WHERE j.family IS NOT NULL"
        f" GROUP BY j.family",
        open_params,
    ).fetchall()
    return {r[0]: (r[1], r[2], r[3], r[4] or 0) for r in rows}


def _place_sources(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT jp.place, count(DISTINCT s.source)"
        " FROM job_place jp JOIN job_source s ON s.job_id = jp.job_id"
        " GROUP BY jp.place"
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def _track_sources(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT j.family, count(DISTINCT s.source)"
        " FROM job j JOIN job_source s ON s.job_id = j.id"
        " WHERE j.family IS NOT NULL"
        " GROUP BY j.family"
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def overview(conn: sqlite3.Connection, now: str, version: str, evals: Path = EVALS) -> list[Row]:
    """One row per collected place, then one per career track, in app/scope.py's order.
    `version` is the current extractor's: a job read at an older one and still open is
    waiting to be read again, exactly as the collector counts it."""
    runs, goldens = labelling_picks(evals), reviewed_goldens(evals)
    empty_stats: tuple[int, str | None, str | None, int] = (0, None, None, 0)

    place_stats = _place_stats(conn, now)
    place_waiting = pending_counts_by_place(conn, version, include_held=True, now=now)
    place_sources = _place_sources(conn)

    track_stats = _track_stats(conn, now)
    track_waiting = pending_counts_by_family(conn, version, include_held=True, now=now)
    track_sources = _track_sources(conn)

    def ready(kind, name, state):
        return readiness(kind, name, runs, goldens) if state == scope.INCUBATING else None

    rows = [
        _build_row(
            PLACE,
            place,
            state,
            scope.PLACE_READ.get(place, scope.READ_NOW),
            place_stats.get(place, empty_stats),
            place_waiting.get(place, 0),
            place_sources.get(place, 0),
            ready(PLACE, place, state),
        )
        for place, state in scope.PLACE_STATE.items()
    ]
    rows += [
        _build_row(
            TRACK,
            name,
            track.state,
            track.read,
            track_stats.get(name, empty_stats),
            track_waiting.get(name, 0),
            track_sources.get(name, 0),
            ready(TRACK, name, track.state),
        )
        for name, track in scope.TRACKS.items()
    ]
    return rows


def _n(count: int, word: str, plural: str | None = None) -> str:
    return f"{count:,} {word if count == 1 else plural or word + 's'}"


def incubating_line(row: Row) -> str:
    """One Monday line for an incubating place or track, from the row the page shows."""
    kind = "city" if row.kind == PLACE else "career track"
    if not row.stored:
        return f"- {row.name} ({kind}): nothing stored yet. Ready? {row.ready.text()}."
    return (
        f"- {row.name} ({kind}): {_n(row.stored, 'posting')} stored, {row.open_now:,} open now, "
        f"{row.waiting:,} waiting to be read, {_n(row.days, 'day')} collected "
        f"({row.first_day} to {row.last_day}). Ready? {row.ready.text()}."
    )


def incubating_section(rows: list[Row], weeks: dict[str, str] | None = None) -> str:
    """The Monday summary's part: one line per incubating place or track, or "" when
    nothing is incubating, so the summary is then exactly what it was. `weeks` gives a
    row's week line (`week_volume`), printed under it."""
    lines = [
        incubating_line(r) + (f"\n  - {weeks[r.name]}" if r.name in (weeks or {}) else "")
        for r in rows
        if r.state == scope.INCUBATING
    ]
    if not lines:
        return ""
    return "# Collected in the background, not shown yet\n\n" + "\n".join(lines) + "\n"


def week_volume(conn: sqlite3.Connection, track: str, start: str, end: str) -> str:
    """One Monday line for a track (HIR-397): the postings first stored from `start` to
    `end` (days, both included), a day in each of its places, where the week's listings
    came from, and how many of them were a copy of a posting already stored, which dedup
    joined to it instead of storing twice. A job posted for two places counts in both."""
    since = f"{start}T00:00:00Z"
    until = (date.fromisoformat(end) + timedelta(days=1)).isoformat() + "T00:00:00Z"
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    new = conn.execute(
        "SELECT count(*) FROM job WHERE family = ? AND first_seen >= ? AND first_seen < ?",
        (track, since, until),
    ).fetchone()[0]
    places = scope.track_places(track) or scope.places()
    per_place = {
        p: conn.execute(
            "SELECT count(*) FROM job j JOIN job_place jp ON jp.job_id = j.id WHERE j.family = ?"
            " AND jp.place = ? AND j.first_seen >= ? AND j.first_seen < ?",
            (track, p, since, until),
        ).fetchone()[0]
        for p in places
    }
    sightings = conn.execute(
        "SELECT s.source, count(*) AS n,"
        " sum(s.id != (SELECT min(f.id) FROM job_source f WHERE f.job_id = s.job_id)) AS copies"
        " FROM job_source s JOIN job j ON j.id = s.job_id WHERE j.family = ?"
        " AND s.first_seen >= ? AND s.first_seen < ? GROUP BY s.source ORDER BY n DESC, s.source",
        (track, since, until),
    ).fetchall()
    head = f"Last week ({start} to {end}): "
    if not new and not sightings:
        return head + "nothing new stored."
    listed = sum(r["n"] for r in sightings)
    a_day = ", ".join(
        f"{p} {per_place[p] / days:.1f}"
        for p in places
        if per_place[p] or scope.track_places(track)
    )
    shares = ", ".join(f"{r['source']} {round(100 * r['n'] / listed)}%" for r in sightings)
    copies = sum(r["copies"] or 0 for r in sightings)
    return (
        head + f"{_n(new, 'new posting')}; a day: {a_day or 'none in any place'}; "
        f"from: {shares}; {_n(copies, 'duplicate')} caught (a listing of a posting already stored)."
    )


# --- the month's spending -----------------------------------------------------------------


@dataclass(frozen=True)
class Spend:
    what: str
    used: str
    limit: str
    note: str = ""


def model_reading(
    conn: sqlite3.Connection, month: str, before: str | None = None
) -> tuple[float, int, int]:
    """(euros, readings priced, readings with no token counts) for the readings stored in
    `month` (YYYY-MM) — only those stored before `before` (an ISO time) when it is given —
    each priced at its model's full rate. An upper bound: a reading sent as a batch cost
    half, and the record does not say which were. Used only for readings no recorded run
    covers (HIR-493)."""
    eur, priced, blank = 0.0, 0, 0
    sql, args = "SELECT model, usage FROM extraction_log WHERE created_at LIKE ?", [f"{month}-%"]
    if before is not None:
        sql, args = sql + " AND created_at < ?", args + [before]
    for row in conn.execute(sql, args):
        try:
            usage = json.loads(row["usage"])
        except (ValueError, TypeError):
            usage = {}
        if not (isinstance(usage, dict) and any(usage.get(k) for k in USAGE_KEYS)):
            blank += 1
            continue
        eur += price_eur(Tokens(*[(usage.get(k) or 0) for k in USAGE_KEYS]), row["model"])
        priced += 1
    return eur, priced, blank


def search_spend(conn: sqlite3.Connection, month: str) -> float:
    """Euros the morning caretaker recorded spending on board searches in `month`."""
    total = 0.0
    for row in conn.execute(
        "SELECT data FROM caretaker_log WHERE finding = 'spend' AND day LIKE ?", (f"{month}-%",)
    ):
        try:
            total += float(json.loads(row["data"]).get("eur", 0))
        except (ValueError, TypeError, AttributeError):
            continue
    return total


def spend(conn: sqlite3.Connection, month: str) -> list[Spend]:
    """This month's use next to each limit we have, read from the counters that exist.

    Model reading is the sum of the month's recorded runs (run_cost, HIR-449), at the
    batch half rate where it applied, so it agrees with the per-run table (HIR-493).
    Readings stored before the first run was recorded belong to no run: they are added
    the old way, at the full rate, and that part is named as an upper bound. Eval runs
    are left out: they run on a laptop and are listed in their own table."""
    first = run_cost.first_recorded(conn)
    recorded = run_cost.runs(conn, f"{month}-01", f"{month}-31") if first else []
    ran = sum(r.cost_eur for r in recorded)
    if first is None or first[:7] >= month:  # some (or all) of the month predates the record
        old, priced, blank = model_reading(conn, month, before=first)
    else:
        old, priced, blank = 0.0, 0, 0
    used = f"€{ran + old:.2f} ({_n(len(recorded), 'run')})"
    note = "What each recorded run cost, at the batch half rate where it applied."
    if priced or blank:
        used = (
            f"€{ran + old:.2f}: {_n(len(recorded), 'run')} €{ran:.2f}, plus at most €{old:.2f}"
            f" ({_n(priced, 'reading')} from before run costs were recorded)"
        )
        note += (
            " Readings from before "
            + (
                f"{first[:10]}, when run costs began to be recorded,"
                if first
                else "run costs were recorded"
            )
            + " are priced at the full rate, so that part is an upper bound."
        )
        if blank:
            note += (
                f" {_n(blank, 'reading')} of those came with no token counts"
                " and could not be priced."
            )
    note += " Eval runs are not included."
    searches = search_spend(conn, month)
    return [
        Spend(
            "Model reading",
            used,
            f"no monthly limit; one city launch or bulk read stops above €{MAX_LAUNCH_COST_EUR:.0f}",
            note,
        ),
        Spend(
            "Google for Jobs searches (JSearch)",
            f"{_n(poll.jsearch_requests(conn, month), 'request')}",
            f"{jsearch.MONTHLY_CAP:,} requests a month",
            "At the limit those searches stop until the month turns.",
        ),
        Spend(
            "Board searches (Brave)",
            f"€{searches:.2f} (about {_n(round(searches / caretaker.SEARCH_EUR), 'search', 'searches')})",
            f"€{caretaker.DAILY_CAP_EUR:.2f} a day",
            "The morning caretaker's searches for boards that moved. The searches a city launch runs are not counted anywhere.",
        ),
    ]


# --- what each model run cost (HIR-449) ---------------------------------------------------

COST_DAYS = 30  # how far back the per-day table goes
MODEL_HISTORY_DAYS = (
    60  # how far back cost per posting by model looks: long enough to span a switch
)
EVAL_RUNS_SHOWN = 10


@dataclass(frozen=True)
class Costs:
    days: list  # run_cost.DayKind, newest day first, eval runs included
    models: list  # run_cost.ModelCost, oldest model first
    evals: list  # run_cost.Run for the latest eval runs, newest first


def costs(conn: sqlite3.Connection, now: str, results: Path = EVALS / "results") -> Costs:
    """The model-cost section's numbers: every run of the last COST_DAYS days by day and
    kind, cost per posting by model, and the latest eval runs."""
    since = run_cost.days_before(now[:10], COST_DAYS - 1)
    evals = run_cost.eval_runs(results)
    recent = run_cost.runs(conn, since, now[:10]) + [r for r in evals if r.day >= since]
    return Costs(
        run_cost.by_day_and_kind(recent),
        run_cost.per_model(conn, run_cost.days_before(now[:10], MODEL_HISTORY_DAYS)),
        sorted(evals, key=lambda r: r.started_at, reverse=True)[:EVAL_RUNS_SHOWN],
    )


def _eur(x: float | None, places: int = 2) -> str:
    return "" if x is None else f"€{x:.{places}f}"


def _table(head, body: str) -> str:
    cols = "".join(f"<th{' class=n' if n else ''}>{html.escape(h)}</th>" for h, n in head)
    return f"<div class=scroll><table><thead><tr>{cols}</tr></thead><tbody>{body}</tbody></table></div>"


def _costs_html(c: Costs) -> str:
    alert = run_cost.RUN_ALERT_EUR
    days = "".join(
        f"<tr{' class=incubating' if d.over else ''}>"
        + _cell(d.day)
        + _cell(run_cost.KIND_WORDS.get(d.kind, d.kind))
        + _cell(d.runs, "n")
        + _cell(d.readings, "n")
        + _cell(_eur(d.cost_eur), "n")
        + _cell(_eur(d.per_posting, 4), "n")
        + "</tr>"
        for d in c.days
    )
    models = "".join(
        "<tr>"
        + _cell(m.model, "mono")
        + _cell(m.first_day)
        + _cell(m.last_day)
        + _cell(m.readings, "n")
        + _cell(_eur(m.eur_per_reading, 4), "n")
        + "</tr>"
        for m in c.models
    )
    evals = "".join(
        f"<tr{' class=incubating' if e.cost_eur > alert else ''}>"
        + _cell(e.label, "mono")
        + _cell(e.model, "mono")
        + _cell(e.readings, "n")
        + _cell(_eur(e.cost_eur), "n")
        + "</tr>"
        for e in c.evals
    )
    none = "<p class=empty>None recorded yet.</p>"
    day_head = (
        ("Day", 0),
        ("Kind of run", 0),
        ("Runs", 1),
        ("Postings read", 1),
        ("Cost", 1),
        ("Per posting", 1),
    )
    model_head = (
        ("Model", 0),
        ("First reading", 0),
        ("Last reading", 0),
        ("Postings read", 1),
        ("Per posting", 1),
    )
    eval_head = (("Run", 0), ("Model", 0), ("Readings", 1), ("Cost", 1))
    return f"""<section class=costs>
<h2>Model cost</h2>
<p class=intro>What each run of the model actually cost, from the token counts the provider sent back. A peach-highlighted row
holds a run above €{alert:.0f}, the alert for one run; the morning check puts those in its "needs you now" note.</p>
<h3>By day and kind of run, last {COST_DAYS} days</h3>
{_table(day_head, days) if c.days else none}
<div class=pair>
<div>
<h3>Per posting read, by model</h3>
<p class=intro>Every reading on record in the last {MODEL_HISTORY_DAYS} days, priced at the half rate the daily collection
and re-reads pay as a batch; a posting added by hand costs twice this. A change of model shows as a new row.</p>
{_table(model_head, models) if c.models else none}
</div>
<div>
<h3>Eval runs</h3>
<p class=intro>Measuring runs on the answer keys, costed from their saved results at the standard rate. Only runs whose
results were committed are here.</p>
{_table(eval_head, evals) if c.evals else none}
</div>
</div>
</section>"""


# --- MCP use (HIR-448) ---------------------------------------------------------------------

MCP_DAYS = 14  # how far back the MCP use table goes


def mcp_use(conn: sqlite3.Connection, now: str) -> list[mcp_usage.Day]:
    """The MCP section's rows: calls per tool per day for the last MCP_DAYS days, newest
    first. Empty on a database from before the usage log existed."""
    try:
        return mcp_usage.daily(conn, run_cost.days_before(now[:10], MCP_DAYS - 1), now[:10])
    except sqlite3.OperationalError:
        return []


def _mcp_html(days: list[mcp_usage.Day]) -> str:
    body = "".join(
        f"<tr{' class=incubating' if d.crashes else ''}>"
        + _cell(d.day)
        + _cell(d.tool)
        + _cell(d.calls, "n")
        + _cell(d.errors, "n")
        + _cell(f"{100 * d.error_rate:.0f}%", "n")
        + (
            f"<td class=n><b class=alarm>{d.crashes:,}</b></td>"
            if d.crashes
            else _cell(d.crashes, "n")
        )
        + _cell(f"{d.slowest_ms / 1000:.2f} s", "n")
        + "</tr>"
        for d in days
    )
    head = (
        ("Day", 0),
        ("Tool", 0),
        ("Calls", 1),
        ("Failed", 1),
        ("Error rate", 1),
        ("Crashed", 1),
        ("Slowest call", 1),
    )
    return f"""<section class=mcp>
<div class=sec-head>
<div>
<h2>MCP use, last {MCP_DAYS} days</h2>
<p class=intro>Every call an assistant made to one of the tools at /mcp, per day and tool. "Failed" counts every call that
returned an error; "Crashed" is the part where the tool itself broke rather than refusing a bad request (an unknown
skill, a limit out of range), and its rows are highlighted. Nothing a person typed is kept.</p>
</div>
<a href="{MCP_PAGE}" class=btn>Full MCP dashboard →</a>
</div>
{_table(head, body) if days else "<p class=empty>No tool calls in these days.</p>"}
</section>"""


# --- MCP telemetry (HIR-750) ---------------------------------------------------------------

MCP_PERIODS = (7, 30)  # the section's two views, in days


@dataclass(frozen=True)
class McpTelemetry:
    days: int
    since: str
    until: str
    summary: tel.Summary
    previous: tel.Summary  # the same number of days just before, for each card's change
    tools: list[tel.ToolRow]
    loops: list[tel.RetryLoop]
    clients: list[tel.ClientRow]
    empties: list[tel.EmptyRow]
    weeks: list[tel.Week]
    deploys: list[tuple[str, str]]
    benchmark: tel.Benchmark
    before_after: tel.BeforeAfter
    last_poll: tuple[str, int] | None
    dropped: int  # log rows the server could not queue, since it started
    failed: int  # log rows the database refused, since it started
    sentry_url: str | None


def mcp_telemetry(
    conn: sqlite3.Connection,
    now: str,
    days: int = 7,
    dropped: int = 0,
    failed: int = 0,
    sentry_url: str | None = None,
) -> McpTelemetry | None:
    """The MCP section's numbers for the last `days` days; None on a database from before
    the telemetry columns existed."""
    days = days if days in MCP_PERIODS else MCP_PERIODS[0]
    today = now[:10]
    since = tel.day_start(run_cost.days_before(today, days - 1))
    until = tel.day_start(run_cost.days_before(today, -1))
    before = tel.day_start(run_cost.days_before(today, 2 * days - 1))
    try:
        weeks = tel.weekly_trend(conn, today)
        return McpTelemetry(
            days,
            since,
            until,
            tel.summary(conn, since, until),
            tel.summary(conn, before, since),
            tel.per_tool(conn, since, until),
            tel.retry_loops(conn, since, until),
            tel.clients(conn, since, until),
            tel.empty_answers(conn, since, until),
            weeks,
            tel.deploys(conn, weeks[0].start),
            tel.robot_benchmark(conn),
            tel.before_after(conn, weeks[0].start),
            tel.last_poll(conn),
            dropped,
            failed,
            sentry_url,
        )
    except sqlite3.OperationalError:
        return None


def _e(value) -> str:
    return html.escape("" if value is None else str(value))


def _pct_text(x: float) -> str:
    return f"{x:.1f}%"


def _change(now: float, before: float, calls_before: int, unit: str = " points") -> str:
    if not calls_before:
        return "no calls the period before"
    d = now - before
    if abs(d) < 0.05:
        return "same as the period before"
    amount = f"{abs(d):,.0f}" if unit == " calls" else f"{abs(d):.1f}"
    return f"{'+' if d > 0 else '−'}{amount}{unit} vs the period before"


def _spark(values: list[float | None], marks: list[int], label: str) -> str:
    """A small line of the 12 weeks, oldest left; a tick under each week a release went out."""
    w, h, pad = 160, 36, 3
    known = [v for v in values if v is not None]
    top = max(known) if known else 0
    top = top or 1
    step = (w - 2 * pad) / max(len(values) - 1, 1)
    points = " ".join(
        f"{pad + i * step:.1f},{h - 8 - (h - 12) * (v or 0) / top:.1f}"
        for i, v in enumerate(values)
    )
    ticks = "".join(
        f'<line x1="{pad + i * step:.1f}" x2="{pad + i * step:.1f}" y1="{h - 5}" y2="{h}" class=tick />'
        for i in marks
    )
    return (
        f'<svg class=spark viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img"'
        f' aria-label="{_e(label)}"><polyline points="{points}" fill="none" />{ticks}</svg>'
    )


def _card(
    title: str, value: str, lines: list[str], spark: str = "", alarm: bool = False, extra: str = ""
) -> str:
    """One summary card. `lines` and `extra` are HTML already escaped."""
    body = "".join(f"<div class=sub>{line}</div>" for line in lines) + extra
    return (
        f"<div class=card><div class=label>{_e(title)}</div>"
        f"<div class='big{' alarm' if alarm else ''}'>{_e(value)}</div>{body}{spark}</div>"
    )


def _chips(codes: list[str]) -> str:
    return "".join(f"<code class=chip>{_e(c)}</code>" for c in codes)


def _filters(value) -> str:
    if value is None:
        return "any"
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def _mcp_telemetry_html(t: McpTelemetry) -> str:
    s, prev = t.summary, t.previous
    week_starts = [w.start for w in t.weeks]
    marks = sorted(
        {
            max(i for i, start in enumerate(week_starts) if start <= day)
            for _, day in t.deploys
            if day >= week_starts[0]
        }
    )

    def spark(attr: str, what: str) -> str:
        return _spark([getattr(w, attr) for w in t.weeks], marks, f"{what}, last 12 weeks")

    toggle = "".join(
        f"<span class='btn on'>{d} days</span>"
        if d == t.days
        else f'<a href="?days={d}" class=btn>{d} days</a>'
        for d in MCP_PERIODS
    )
    if t.last_poll:
        failed = t.last_poll[1]
        poll_line = (
            f"<span class='dot{' warn' if failed else ''}' aria-hidden=true></span>"
            f"Last poll: {_e(t.last_poll[0][:16].replace('T', ' '))} UTC · "
            + (
                "every feed answered"
                if not failed
                else f"{failed} feed{'s' if failed != 1 else ''} failed"
            )
        )
    else:
        poll_line = "<span class='dot warn' aria-hidden=true></span>No poll recorded yet"
    sentry = (
        f'<a href="{_e(t.sentry_url)}" rel="noopener" target="_blank" class=btn>Sentry issues ↗</a>'
        if t.sentry_url
        else ""
    )
    reasons = (
        "<div class=reasons>"
        + "".join(f"<div><code>{_e(code)}</code><b>{n:,}</b></div>" for code, n in s.reasons)
        + "</div>"
        if s.reasons
        else ""
    )
    cards = "".join(
        [
            _card(
                "Tool calls",
                f"{s.calls:,}",
                [_n(s.connections, "connection"), _e(_change(s.calls, prev.calls, 1, " calls"))],
                spark("calls", "Calls per week"),
            ),
            _card(
                "Empty answers",
                _pct_text(s.share(s.empty)),
                [
                    f"{s.empty:,} calls answered with no results",
                    _e(_change(s.share(s.empty), prev.share(prev.empty), prev.calls)),
                ],
                spark("empty_pct", "Empty answers per week, percent"),
            ),
            _card(
                "Refused",
                _pct_text(s.share(s.refused)),
                [f"{s.refused:,} refused, by reason:" if s.refused else "none refused"],
                spark("refused_pct", "Refused calls per week, percent"),
                extra=reasons
                + "<div class=sub>"
                + _e(_change(s.share(s.refused), prev.share(prev.refused), prev.calls))
                + "</div>",
            ),
            _card(
                "Crashed",
                _pct_text(s.share(s.crashed)),
                [
                    f"{s.crashed:,} runtime error{'s' if s.crashed != 1 else ''}"
                    if s.crashed
                    else "no runtime errors",
                    _e(_change(s.share(s.crashed), prev.share(prev.crashed), prev.calls)),
                ],
                spark("crashed_pct", "Crashed calls per week, percent"),
                alarm=s.crashed > 0,
            ),
            _card(
                "Slowest calls (95th percentile)",
                f"{t.weeks[-1].p95_ms:,.0f} ms"
                if t.weeks and t.weeks[-1].p95_ms is not None
                else "–",
                [
                    "this week, all tools",
                    f"log rows dropped since the server started: {t.dropped + t.failed:,}",
                ],
                spark("p95_ms", "95th-percentile time per week, milliseconds"),
                alarm=(t.dropped + t.failed) > 0,
            ),
        ]
    )

    def table(head, rows, empty: str) -> str:
        if not rows:
            return f"<p>{_e(empty)}</p>"
        return _table(head, "".join(rows))

    tools = table(
        (
            ("Tool", 0),
            ("Calls", 1),
            ("Avg ms", 1),
            ("p50 ms", 1),
            ("p95 ms", 1),
            ("Empty", 1),
            ("Refused", 1),
            ("Crashed", 1),
        ),
        [
            "<tr>"
            + _cell(r.tool, "mono")
            + _cell(r.calls, "n")
            + _cell(f"{r.avg_ms:,.0f}", "n")
            + _cell(f"{r.p50_ms:,.0f}", "n")
            + _cell(f"{r.p95_ms:,.0f}", "n")
            + _rate(r.empty_pct, HOT_EMPTY)
            + _rate(r.refused_pct, HOT_REFUSED)
            + _rate(r.crashed_pct, 0.0, alarm=True)
            + "</tr>"
            for r in t.tools
        ],
        "No tool calls in this period.",
    )
    loops = table(
        (
            ("Connection", 0),
            ("Tool", 0),
            ("Client", 0),
            ("Bad calls", 1),
            ("Empty / refused", 0),
            ("Last call's filters · reason", 0),
            ("When", 0),
            ("Recovered", 0),
        ),
        [
            "<tr>"
            + _cell(r.session_id[:4] + "…" + r.session_id[-2:], "mono muted")
            + _cell(r.tool, "mono")
            + _cell(r.client or "unnamed")
            + _cell(r.bad_calls, "n")
            + _cell(f"{r.empties} empty · {r.refused} refused")
            + f"<td class=wrap>{_e(tel.args_text(r.last_args) or 'no filters')} {_chips(r.error_codes)}</td>"
            + _cell(loop_when(r.first_at, r.last_at))
            + f"<td><span class='pill {'yes' if r.recovered else 'no'}'>{'Yes' if r.recovered else 'No'}</span></td>"
            + "</tr>"
            for r in t.loops
        ],
        "No retry loops in this period.",
    )
    clients = table(
        (
            ("Client", 0),
            ("Version", 0),
            ("Protocol", 0),
            ("Calls", 1),
            ("Connections", 1),
            ("Not success", 1),
        ),
        [
            "<tr>"
            + f"<td><b>{_e(r.client)}</b>{' <span class=muted>(User-Agent)</span>' if r.from_user_agent else ''}</td>"
            + _cell(r.version or "unknown")
            + _cell(r.protocol or "unknown", "mono")
            + _cell(r.calls, "n")
            + _cell(r.connections if r.connections else "none", "n")
            + _cell(_pct_text(r.not_success_pct), "n")
            + "</tr>"
            for r in t.clients
        ],
        "No tool calls in this period.",
    )
    empties = table(
        (("Tool", 0), ("City", 0), ("Job family", 0), ("Calls", 1), ("Empty", 1)),
        [
            "<tr>"
            + _cell(r.tool, "mono")
            + _cell(_filters(r.city))
            + _cell(_filters(r.family))
            + _cell(r.calls, "n")
            + (
                f"<td class=n><span class='pill hot'>{r.empties:,} · {100 * r.empties / r.calls:.0f}%</span></td>"
                if r.empties / r.calls >= 0.5
                else _cell(f"{r.empties:,} · {100 * r.empties / r.calls:.0f}%", "n")
            )
            + "</tr>"
            for r in t.empties
        ],
        "No search came back empty in this period.",
    )
    b = t.benchmark
    bench_head = (("Tool", 0),) + tuple((r, 1) for r in b.releases)
    bench = table(
        bench_head,
        [
            "<tr>"
            + _cell(tool, "mono")
            + "".join(
                (
                    f"<td class='n wrap{' flag' if c.changed else ''}'>{c.p50_ms:,.0f} ms · "
                    f"{_e(_n(c.result_count, 'result') if c.result_count is not None else '–')}"
                    + ("<br><b>count changed</b>" if c.changed else "")
                    + (
                        "<br><span class=muted>(a poll ran in between)</span>"
                        if c.poll_between
                        else ""
                    )
                    + "</td>"
                )
                if (c := cells.get(r))
                else "<td class=n>–</td>"
                for r in b.releases
            )
            + "</tr>"
            for tool, cells in sorted(b.tools.items())
        ],
        "The robot visitor has made no calls yet.",
    )
    ba = t.before_after

    def side(x: tel.Side) -> str:
        return (
            f"{x.calls:,} calls · p95 {x.p95_ms:,.0f} ms · empty {x.empty_pct:.1f}% · "
            f"refused {x.refused_pct:.1f}% · crashed {x.crashed_pct:.1f}%"
            if x.calls
            else "no calls"
        )

    compare = table(
        (
            ("Tool", 0),
            (f"Before ({ba.before or '–'})", 0),
            (f"After ({ba.after or '–'})", 0),
            ("Verdict", 0),
        ),
        [
            f"<tr{'' if c.enough else ' class=few'}>"
            + _cell(c.tool, "mono")
            + _cell(side(c.before), "wrap")
            + _cell(side(c.after), "wrap")
            + (
                _cell(
                    ("worse: " + ", ".join(c.worse) if c.worse else "")
                    + ("; " if c.worse and c.better else "")
                    + ("better: " + ", ".join(c.better) if c.better else "")
                    or "no clear change"
                )
                if c.enough
                else _cell(f"too few calls (under {tel.MIN_CALLS})", "wrap")
            )
            + "</tr>"
            for c in ba.tools
        ],
        "Only one release has answered calls so far: nothing to compare yet.",
    )
    return f"""<div class=mcpx>
<header class=top>
<div>
<p class=eyebrow>Hiring Radar admin</p>
<h1>MCP calls</h1>
<p class=muted>Last {t.days} days · robot visitor left out of every number
({_n(s.robot_calls, "call")}, {_n(s.robot_connections, "connection")})</p>
</div>
<div class=controls>
<div class=buttons>{toggle}{sentry}</div>
<p class=poll>{poll_line}</p>
</div>
</header>
<p class=intro>Every call an assistant made to the tools at /mcp, by how it ended: answered, answered with nothing (an
empty search), refused (a bad request: an unknown skill, a limit out of range) or crashed (the tool broke). Each line
shows 12 weeks; a tick marks a week a new release went out.</p>
<div class=cards>{cards}</div>
<section><h2>Per tool</h2>
<p class=intro>Server time per call, and how each call ended.</p>
{tools}</section>
<section><h2>Retry loops</h2>
<p class=intro>One connection, one tool, {tel.RETRY_CALLS} or more empty, refused or crashed answers in a row,
each within {tel.RETRY_MINUTES} minutes of the one before. Calls on the newest MCP protocol carry no connection, so they cannot appear here.</p>
{loops}</section>
<div class=pair>
<section><h2>Clients</h2>
<p class=intro>By the name and version each client gives itself; "(User-Agent)" when it gave none.</p>
{clients}</section>
<section><h2>Empty answers</h2>
<p class=intro>Which searches come back with nothing. A city or family the radar does not know is stored as
(other).</p>
{empties}</section>
</div>
<section><h2>Robot benchmark, last {tel.BENCHMARK_RELEASES} releases</h2>
<p class=intro>The robot visitor makes the same example calls after every deploy and every morning, so a change here
comes from the code, not from what people asked. Median time and result count per release; a count that moved
between two runs with no poll in between is flagged.</p>
{bench}</section>
<section><h2>Before and after the last release</h2>
<p class=intro>People's calls only. A tool is judged only when both releases have {tel.MIN_CALLS} calls or more;
worse means the 95th-percentile time grew by a quarter or more, or a share of empty, refused or crashed calls grew
by {tel.RATE_WORSE:.0f} points or more.</p>
{compare}</section>
</div>"""


HOT_EMPTY = 10.0  # an empty-answer rate at or above this many percent gets a peach pill
HOT_REFUSED = 10.0


def _rate(pct: float, hot: float, alarm: bool = False) -> str:
    """A percentage cell: a pill above `hot` (peach), red text for any crash (`alarm`)."""
    text = _e(_pct_text(pct))
    if alarm and pct > 0:
        return f"<td class=n><b class=alarm>{text}</b></td>"
    if not alarm and pct >= hot and pct > 0:
        return f"<td class=n><span class='pill hot'>{text}</span></td>"
    return f"<td class=n>{text}</td>"


# Shared plum-led light theme for /admin and /admin/mcp (HIR-767, HIR-1273).
_MCP_CSS = """
:root { color-scheme: light; --fg: #1F1A1F; --bg: #FBF8F4; --muted: #5E555E; --line: #E7DFD6;
  --plum: #3E1A40; --plum-2: #5B2A5E; --tint: #F5EEF4; --peach: #F6D2BA; --coral: #E8735A;
  --red: #A3361F; --mark: #F9DCD5; --sand: #FDF5E6; --amber: #8A5300; --sage: #E6F2EB; --sage-ink: #1F5B3A; }
* { box-sizing: border-box; }
body { font: 14px/1.5 Inter, system-ui, sans-serif; background: var(--bg); color: var(--fg); margin: 0; padding: 32px 24px 64px; }
main { max-width: 1200px; margin: 0 auto; }
a { color: var(--plum-2); }
.mcpx, .adm { display: flex; flex-direction: column; gap: 24px; }
.mcpx .muted, .adm .muted { color: var(--muted); }
.mcpx h1, .adm h1 { font-size: 30px; line-height: 1.2; color: var(--plum); margin: 0; }
.mcpx h2, .adm h2 { font-size: 18px; line-height: 1.3; color: var(--plum); margin: 0 0 4px; }
.adm h3 { font-size: 14px; line-height: 1.3; color: var(--plum); margin: 16px 0 6px; }
.mcpx .eyebrow, .adm .eyebrow { margin: 0; font-size: 12px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
.mcpx p, .adm p { margin: 0; }
.mcpx .intro, .adm .intro { color: var(--muted); font-size: 13px; margin-bottom: 10px; max-width: 80ch; }
.adm .footnote { color: var(--muted); font-size: 12.5px; margin-top: 8px; max-width: 85ch; }
.adm .empty { color: var(--muted); font-size: 13px; padding: 14px 16px; background: #fff; border: 1px solid var(--line); border-radius: 10px; }
.mcpx header.top, .adm header.top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 16px; padding-bottom: 16px; border-bottom: 1px solid var(--line); }
.adm .sec-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 4px; }
.mcpx .controls, .adm .controls { display: flex; flex-direction: column; align-items: flex-end; gap: 8px; }
.buttons { display: flex; flex-wrap: wrap; gap: 8px; }
.btn { min-height: 38px; display: inline-flex; align-items: center; padding: 0 14px; border-radius: 8px;
  border: 1px solid #D8CCD8; background: #fff; color: #4A3A4B; font-size: 13px; font-weight: 500; text-decoration: none; white-space: nowrap; }
.btn:hover { border-color: var(--plum-2); color: var(--plum); }
.btn.on { border-color: var(--coral); background: var(--peach); color: var(--plum); font-weight: 600; }
.mcpx .poll { font-size: 12px; color: var(--muted); display: flex; align-items: center; gap: 6px; }
.mcpx .dot { width: 8px; height: 8px; border-radius: 999px; background: #3F8A5C; display: inline-block; }
.mcpx .dot.warn { background: var(--coral); }
.mcpx .cards, .adm .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; margin: 0; }
.mcpx .card, .adm .card { background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 16px; display: flex; flex-direction: column; gap: 4px; }
.mcpx .card .label, .mcpx .sub, .adm .card .label, .adm .sub { font-size: 12px; color: var(--muted); }
.mcpx .big, .adm .big { font-size: 28px; line-height: 1.15; font-weight: 700; color: var(--plum); font-variant-numeric: tabular-nums; }
.mcpx .big.alarm, .mcpx b.alarm, .adm .big.alarm, .adm b.alarm { color: var(--red); }
.mcpx .reasons { display: flex; flex-direction: column; gap: 2px; font-size: 12px; margin: 2px 0; }
.mcpx .reasons div { display: flex; justify-content: space-between; gap: 8px; }
.mcpx .reasons code { color: var(--plum); }
.mcpx svg.spark { margin-top: 8px; color: var(--plum-2); } .mcpx svg.spark .tick { stroke: var(--coral); }
.mcpx .scroll, .adm .scroll { overflow-x: auto; }
.mcpx table, .adm table { width: 100%; border-collapse: separate; border-spacing: 0; overflow: clip; background: #fff;
  border: 1px solid var(--line); border-radius: 10px; font-size: 13px; }
.mcpx th, .mcpx td { padding: 10px 14px; border-bottom: 1px solid #EFE8E0; text-align: left; vertical-align: middle; }
.adm th, .adm td { padding: 8px 10px; border-bottom: 1px solid #EFE8E0; text-align: left; vertical-align: middle; white-space: nowrap; }
.adm td.wrap { white-space: normal; min-width: 16ch; max-width: 34ch; line-height: 1.35; }
.mcpx thead th, .adm thead th { background: var(--tint); color: #4A3A4B; font-weight: 600; font-size: 12px; white-space: normal; line-height: 1.25; }
.mcpx tbody tr:last-child td, .adm tbody tr:last-child td { border-bottom: none; }
.mcpx td.n, .mcpx th.n, .adm td.n, .adm th.n { text-align: right; font-variant-numeric: tabular-nums; }
.mcpx td.mono, .mcpx .mono, .adm td.mono, .adm .mono { font-family: "JetBrains Mono", ui-monospace, monospace; font-size: 12px; }
.mcpx .pill, .adm .pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.mcpx .pill.hot, .adm .pill.hot { background: var(--peach); color: var(--plum); }
.mcpx .pill.yes, .adm .pill.yes { background: #E8DCEA; color: var(--plum); }
.mcpx .pill.no, .adm .pill.no { background: var(--mark); color: #7A2414; }
.adm .pill.live { background: var(--sage); color: var(--sage-ink); }
.adm .pill.inc { background: #F8E3B5; color: var(--amber); }
.adm .pill.later { background: var(--peach); color: var(--plum); }
.adm .overview tr.incubating td { background: var(--sand); }
.adm .costs tr.incubating td { background: #FDECE2; }
.adm .mcp tr.incubating td { background: var(--mark); }
.adm .overview td.zero { color: #A095A0; }
.mcpx code.chip { font-size: 12px; background: var(--tint); color: var(--plum); border: none; border-radius: 4px; padding: 1px 6px; margin-left: 6px; }
.mcpx td.flag { background: var(--mark); } .mcpx tr.few td { color: var(--muted); }
.mcpx .pair, .adm .pair { display: flex; flex-wrap: wrap; gap: 20px; align-items: flex-start; }
.mcpx .pair section, .adm .pair > div { flex: 1 1 460px; min-width: 0; }
.adm .pair h3 { margin-top: 0; }
.mcpx .back, .topbar { font-size: 13px; color: var(--muted); display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin: 0 0 12px; }
.topbar a { text-decoration: none; font-weight: 500; }
.topbar a:hover { text-decoration: underline; }
.adm .speed-grid { display: flex; flex-wrap: wrap; gap: 20px; align-items: flex-start; }
.adm .speed-main { flex: 1 1 680px; min-width: 0; }
.adm .uptime-panel { flex: 0 1 250px; min-width: 220px; display: flex; flex-direction: column; gap: 12px; }
.adm .uptime-panel h3, .adm .speed-main h3 { margin-top: 0; }
.adm .speed-chart-wrap { margin-top: 18px; background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 16px; }
.adm .speed-chart-wrap h3 { margin: 0 0 8px; }
.adm svg.speed-chart { width: 100%; height: auto; display: block; overflow: visible; }
.adm .speed-legend { display: flex; flex-wrap: wrap; gap: 10px 18px; margin-top: 10px; font-size: 12px; color: var(--muted); align-items: center; }
.adm .speed-legend .item { display: inline-flex; align-items: center; gap: 6px; }
.adm .speed-legend .swatch { width: 14px; height: 3px; border-radius: 2px; display: inline-block; }
.adm .speed-legend .swatch-marker { width: 14px; height: 0; border-top: 2px dashed var(--plum-2); display: inline-block; }
.adm .speed-legend .swatch-outage { width: 8px; height: 8px; background: var(--red); transform: rotate(45deg); display: inline-block; }
"""

# Kept as an alias for callers that expect _CSS; both pages use the unified plum theme.
_CSS = _MCP_CSS

_FAVICON = (
    '<link rel="icon" href="data:image/svg+xml,'
    "%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 32 32%22%3E"
    "%3Crect width=%2232%22 height=%2232%22 rx=%228%22 fill=%22%233E1A40%22/%3E"
    '%3Ccircle cx=%2216%22 cy=%2216%22 r=%227%22 fill=%22%23E8735A%22/%3E%3C/svg%3E">'
)


def loop_when(first_at: str, last_at: str) -> str:
    """A retry loop's span as its row shows it: "07-01 09:00–09:50", with the end's date
    too when it falls on another day, so a long loop never looks short (HIR-1193)."""
    end = last_at[11:16] if last_at[:10] == first_at[:10] else last_at[5:16].replace("T", " ")
    return f"{first_at[5:16].replace('T', ' ')}–{end}"


def _cell(value, cls: str = "") -> str:
    text = "" if value is None else (f"{value:,}" if isinstance(value, int) else str(value))
    return f"<td{f' class={cls!r}' if cls else ''}>{html.escape(text)}</td>"


def _num_cell(value: int) -> str:
    return _cell(value, "n zero" if value == 0 else "n")


def _state_cell(state: str) -> str:
    pill = "live" if state == scope.LIVE else "inc"
    return f'<td><span class="pill {pill}">{html.escape(state)}</span></td>'


def _read_cell(read: str) -> str:
    if read == scope.READ_LATER:
        return f'<td><span class="pill later">{html.escape(read)}</span></td>'
    return _cell(read, "muted")


def _rows_table(rows: list[Row], first_column: str) -> str:
    head = "".join(
        f"<th{' class=n' if n else ''}>{html.escape(h)}</th>"
        for h, n in (
            (first_column, 0),
            ("State", 0),
            ("Read", 0),
            ("Stored", 1),
            ("Open now", 1),
            ("Waiting to be read", 1),
            ("First collected", 0),
            ("Last seen", 0),
            ("Days", 1),
            ("Sources", 1),
            ("Ready?", 0),
        )
    )
    body = "".join(
        f"<tr class={html.escape(r.state)!r}>"
        + _cell(r.name)
        + _state_cell(r.state)
        + _read_cell(r.read)
        + _num_cell(r.stored)
        + _num_cell(r.open_now)
        + _num_cell(r.waiting)
        + _cell(r.first_day)
        + _cell(r.last_day)
        + _num_cell(r.days)
        + _num_cell(r.sources)
        + _cell(r.ready.text() if r.ready else "", "wrap")
        + "</tr>"
        for r in rows
    )
    return f"<div class=scroll><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


# The dashboard shows its "doesn't belong here" button only in a browser where this page
# has loaded (HIR-519, web/src/flagger.js): the site is open for reading, flagging is not,
# and this page sits behind the web server's password, so loading it proves the sign-in.
FLAGGER_KEY = "hiring-radar:flagger"  # web/src/flagger.js FLAGGER_KEY
_FLAGGER_SCRIPT = (
    f'<script>try{{localStorage.setItem({json.dumps(FLAGGER_KEY)},"1")}}catch(e){{}}</script>'
)


MCP_PAGE = "/admin/mcp"  # the MCP calls section's own page (HIR-762)


def mcp_page(t: McpTelemetry | None, now: str) -> str:
    """The MCP calls page, /admin/mcp (HIR-762): the section HIR-750 built, on its own.
    Pure; every value is escaped. `t` None (a database from before the telemetry): says so."""
    body = (
        _mcp_telemetry_html(t) if t is not None else "<p>No MCP telemetry in this database yet.</p>"
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
{_FAVICON}
<title>Hiring Radar admin: MCP calls</title><style>{_MCP_CSS}</style></head>
<body><main>
<div class=topbar>
<span><a href="/admin">← Overview</a> · As of {html.escape(now[:16].replace("T", " "))} UTC</span>
<nav class=buttons aria-label="Admin sections"><a href="/admin" class=btn>Overview</a><span class="btn on">MCP calls</span></nav>
</div>
{body}
</main></body></html>
"""


def _overview_cards(
    places: list[Row],
    tracks: list[Row],
    spending: list[Spend],
    now: str,
    mcp_days: list[mcp_usage.Day] | None,
) -> str:
    basis = tracks or places
    open_total = sum(r.open_now for r in basis)
    stored_total = sum(r.stored for r in basis)
    waiting_total = sum(r.waiting for r in basis)
    inc_places = sum(1 for r in places if r.state == scope.INCUBATING)
    inc_tracks = sum(1 for r in tracks if r.state == scope.INCUBATING)
    inc_parts = []
    if inc_places:
        inc_parts.append(_n(inc_places, "incubating city", "incubating cities"))
    if inc_tracks:
        inc_parts.append(_n(inc_tracks, "incubating track"))
    inc_note = ", ".join(inc_parts) if inc_parts else "all live"

    spend_val = spending[0].used.split(" (")[0] if spending else "–"
    spend_labels = ("JSearch", "Brave")
    spend_lines = [
        html.escape(f"{label}: {s.used}")
        for label, s in zip(spend_labels, spending[1:3], strict=False)
    ] or [f"spending in {now[:7]}"]

    if mcp_days is not None:
        mcp_calls = sum(d.calls for d in mcp_days)
        mcp_crashes = sum(d.crashes for d in mcp_days)
        mcp_val = f"{mcp_calls:,}"
        mcp_lines = [
            f"<b class=alarm>{_n(mcp_crashes, 'crash', 'crashes')}</b> in last {MCP_DAYS} days"
            if mcp_crashes
            else f"no crashes in last {MCP_DAYS} days",
            f'<a href="{MCP_PAGE}">MCP calls →</a>',
        ]
        mcp_alarm = mcp_crashes > 0
    else:
        mcp_val = "–"
        mcp_lines = [f'<a href="{MCP_PAGE}">MCP calls →</a>']
        mcp_alarm = False

    return "".join(
        [
            _card(
                "Open postings",
                f"{open_total:,}",
                [
                    html.escape(f"{stored_total:,} stored across {len(places)} cities"),
                    html.escape(f"{len(tracks)} career tracks"),
                ],
            ),
            _card(
                "Waiting to be read",
                f"{waiting_total:,}",
                [html.escape(inc_note), "queued or held for next read"],
            ),
            _card(
                f"Model spend ({now[:7]})",
                spend_val,
                spend_lines,
            ),
            _card(
                f"MCP calls ({MCP_DAYS}d)",
                mcp_val,
                mcp_lines,
                alarm=mcp_alarm,
            ),
        ]
    )


# --- Site speed & uptime (HIR-789) ---------------------------------------------------------

_SPEED_COLORS = ("#3E1A40", "#E8735A", "#2B7A78", "#B87D14", "#5C6BC0")


def site_speed(conn: sqlite3.Connection, now: str) -> site_speed_mod.AdminSiteSpeed | None:
    """The Site speed section's data from SQLite; None on a database from before migration 058."""
    return site_speed_mod.build_admin_view(conn, now)


def _ms(val: float | None) -> str:
    return "–" if val is None else f"{val:,.0f} ms"


def _speed_delta(pct: float | None) -> str:
    if pct is None:
        return "<td class=n>–</td>"
    if abs(pct) < 0.5:
        return "<td class=n>0%</td>"
    text = f"−{abs(pct):.0f}%" if pct < 0 else f"+{pct:.0f}%"
    if pct <= -15.0:
        return f"<td class=n><span class='pill live'>{_e(text)}</span></td>"
    if pct >= 25.0:
        return f"<td class=n><span class='pill hot'>{_e(text)}</span></td>"
    return f"<td class=n>{_e(text)}</td>"


def _uptime_card(title: str, w: site_speed_mod.UptimeWindow) -> str:
    if w.days_recorded == 0 or w.pass_share is None:
        return _card(title, "–", ["No uptime recorded yet", "History starts 13 Dec 2026"])
    pct = f"{w.pass_share * 100:.2f}%"
    outage_line = (
        f"<b class=alarm>{_e(_n(w.outage_count, 'outage'))} · {w.down_minutes:.0f} min down</b>"
        if w.outage_count > 0
        else "0 outages · 0 min down"
    )
    return _card(
        title,
        pct,
        [outage_line, _e(f"{_n(w.days_recorded, 'day')} recorded")],
        alarm=w.outage_count > 0,
    )


def _speed_chart_svg(s: site_speed_mod.AdminSiteSpeed) -> str:
    """Pure SVG line chart of daily p95 (ms) for the 5 busiest addresses, with markers and outages."""
    if not s.trend_days or not s.trend_series:
        return "<p class=empty>No daily p95 series recorded yet.</p>"

    w, h = 760, 230
    left, right, top, bottom = 68, 20, 26, 36
    plot_w = w - left - right
    plot_h = h - top - bottom
    days = s.trend_days
    day_index = {d: i for i, d in enumerate(days)}
    n_days = len(days)

    def x_of(i: int) -> float:
        if n_days <= 1:
            return left + plot_w / 2.0
        return left + plot_w * i / (n_days - 1)

    all_vals = [v for ser in s.trend_series for v in ser.points.values()]
    max_y = max(all_vals) if all_vals else 100.0
    max_y = max(max_y, 1.0)

    def y_of(v: float) -> float:
        return top + plot_h * (1.0 - min(max(v, 0.0), max_y) / max_y)

    parts: list[str] = []

    # Horizontal gridlines (0%, 50%, 100%)
    for frac in (0.0, 0.5, 1.0):
        val = max_y * frac
        yy = y_of(val)
        parts.append(
            f'<line x1="{left}" x2="{w - right}" y1="{yy:.1f}" y2="{yy:.1f}"'
            f' stroke="#EFE8E0" stroke-width="1" />'
        )
        parts.append(
            f'<text x="{left - 8}" y="{yy + 4:.1f}" text-anchor="end"'
            f' fill="#5E555E" font-size="11">{_e(f"{val:,.0f} ms")}</text>'
        )

    # X-axis date labels (first, middle, last)
    tick_indices = sorted({0, n_days // 2, n_days - 1})
    for idx in tick_indices:
        xx = x_of(idx)
        anchor = "start" if idx == 0 else ("end" if idx == n_days - 1 else "middle")
        parts.append(
            f'<text x="{xx:.1f}" y="{h - 10}" text-anchor="{anchor}"'
            f' fill="#5E555E" font-size="11">{_e(days[idx])}</text>'
        )

    # Markers (vertical dashed lines)
    for m in s.markers:
        if m.day not in day_index:
            continue
        xx = x_of(day_index[m.day])
        parts.append(
            f"<g class=marker><title>{_e(f'{m.day}: {m.label}')}</title>"
            f'<line x1="{xx:.1f}" x2="{xx:.1f}" y1="{top}" y2="{top + plot_h}"'
            f' stroke="#5B2A5E" stroke-width="1.5" stroke-dasharray="4 3" />'
            f'<text x="{xx + 4:.1f}" y="{top + 11}" fill="#3E1A40" font-size="11"'
            f' font-weight="600">{_e(m.label)}</text></g>'
        )

    # Outages (red vertical tint + diamond mark on bottom axis)
    for o in s.outage_days:
        if o.day not in day_index:
            continue
        xx = x_of(day_index[o.day])
        by = top + plot_h
        tip = f"{o.day}: {_n(o.outage_count, 'outage')}, {o.down_minutes:.0f} min down"
        parts.append(
            f"<g class=outage><title>{_e(tip)}</title>"
            f'<line x1="{xx:.1f}" x2="{xx:.1f}" y1="{top}" y2="{by}"'
            f' stroke="#A3361F" stroke-opacity="0.28" stroke-width="3" />'
            f'<polygon points="{xx:.1f},{by - 5:.1f} {xx + 5:.1f},{by:.1f}'
            f' {xx:.1f},{by + 5:.1f} {xx - 5:.1f},{by:.1f}" fill="#A3361F" /></g>'
        )

    # Series polylines (split on missing days)
    for idx, ser in enumerate(s.trend_series):
        color = _SPEED_COLORS[idx % len(_SPEED_COLORS)]
        seg: list[tuple[float, float]] = []

        def _flush_seg() -> None:
            if len(seg) >= 2:
                pts = " ".join(f"{px:.1f},{py:.1f}" for px, py in seg)
                parts.append(
                    f'<polyline fill="none" stroke="{color}" stroke-width="2"'
                    f' points="{pts}"><title>{_e(ser.display)} (p95)</title></polyline>'
                )
            elif len(seg) == 1:
                px, py = seg[0]
                parts.append(
                    f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3" fill="{color}">'
                    f"<title>{_e(ser.display)} (p95)</title></circle>"
                )
            seg.clear()

        for i, d in enumerate(days):
            val = ser.points.get(d)
            if val is None:
                _flush_seg()
            else:
                seg.append((x_of(i), y_of(val)))
        _flush_seg()

    legend_items = [
        f'<span class=item><span class=swatch style="background:{_SPEED_COLORS[i % len(_SPEED_COLORS)]}"></span>'
        f"<span class=mono>{_e(ser.display)}</span></span>"
        for i, ser in enumerate(s.trend_series)
    ]
    if s.markers:
        legend_items.append(
            "<span class=item><span class=swatch-marker></span><span>Speed marker</span></span>"
        )
    outage_label = (
        f"Outage ({len(s.outage_days)} day{'s' if len(s.outage_days) != 1 else ''})"
        if s.outage_days
        else "Outage (none in range)"
    )
    legend_items.append(
        f"<span class=item><span class=swatch-outage></span><span>{_e(outage_label)}</span></span>"
    )

    return (
        f'<svg class=speed-chart viewBox="0 0 {w} {h}" role="img"'
        f' aria-label="Daily p95 latency in milliseconds for the 5 busiest addresses">'
        + "".join(parts)
        + f"</svg><div class=speed-legend>{''.join(legend_items)}</div>"
    )


def _site_speed_html(s: site_speed_mod.AdminSiteSpeed) -> str:
    marker_text = (
        f" vs 7 days before {s.latest_marker.label} ({s.before_start} to {s.before_end})"
        if s.latest_marker and s.before_start and s.before_end
        else ""
    )
    body = "".join(
        "<tr>"
        + _cell(r.display, "mono")
        + _cell(r.recent.sampled_requests if r.recent else None, "n")
        + _cell(_ms(r.recent.p50_ms) if r.recent else "–", "n")
        + _cell(_ms(r.recent.p95_ms) if r.recent else "–", "n")
        + _cell(_ms(r.before.p50_ms) if r.before else "–", "n")
        + _cell(_ms(r.before.p95_ms) if r.before else "–", "n")
        + _speed_delta(r.p50_change_pct)
        + _speed_delta(r.p95_change_pct)
        + "</tr>"
        for r in s.rows
    )
    head = (
        ("Page address", 0),
        ("Sampled requests (7d)", 1),
        ("p50 (7d)", 1),
        ("p95 (7d)", 1),
        ("p50 (before)", 1),
        ("p95 (before)", 1),
        ("p50 change", 1),
        ("p95 change", 1),
    )
    seed_note = (
        ""
        if s.has_sentry_data
        else " Showing the captured baseline and week-after numbers until the first live Sentry sync runs."
    )
    return f"""<section class=speed>
<h2>Site speed</h2>
<p class=intro>Daily per-page latency (p50 and p95 in milliseconds) kept in our own database so history never ages out.
Server sampling is 20%, so counts are sampled requests. Nothing about visitors is stored.{_e(seed_note)}</p>
<div class=speed-grid>
<div class=speed-main>
<h3>Last 7 days ({_e(s.recent_start)} to {_e(s.recent_end)}){_e(marker_text)}</h3>
{_table(head, body) if s.rows else "<p class=empty>No site speed data recorded yet.</p>"}
</div>
<div class=uptime-panel>
<h3>Uptime (hiringradar.app)</h3>
{_uptime_card("7-day uptime", s.uptime_7d)}
{_uptime_card("30-day uptime", s.uptime_30d)}
</div>
</div>
<div class=speed-chart-wrap>
<h3>p95 over time (5 busiest addresses)</h3>
{_speed_chart_svg(s)}
</div>
</section>"""


def _employer_skew_html(
    skew_by_track: dict[str, list[EmployerSkew]],
    max_top3_share: float = MAX_TOP3_EMPLOYER_SHARE,
) -> str:
    """HTML section showing per-city employer concentration for incubating tracks (HIR-1300)."""
    if not skew_by_track:
        return ""
    limit_pct = max_top3_share * 100
    body_rows = []
    for track, items in skew_by_track.items():
        for r in items:
            share_cell = f"{r.top3_share * 100:.1f}%" if r.postings else "–"
            pill = (
                "<span class='pill live'>PASS</span>"
                if r.passes
                else "<span class='pill hot'>HOLD</span>"
            )
            top3_text = ", ".join(f"{name} ({cnt})" for name, cnt in r.top3) or "–"
            body_rows.append(
                "<tr>"
                + _cell(f"{track} · {r.place}", "mono")
                + _cell(r.postings, "n")
                + _cell(r.employers, "n")
                + _cell(share_cell, "n")
                + f"<td>{pill}</td>"
                + _cell(top3_text, "wrap")
                + "</tr>"
            )
    if not body_rows:
        return ""
    head = (
        ("Track · City", 0),
        ("Postings", 1),
        ("Employers", 1),
        ("Top-3 share", 1),
        (f"Gate (<= {limit_pct:.0f}%)", 0),
        ("Top 3 employers", 0),
    )
    return (
        "<section class=overview>"
        "<h2>Employer concentration (incubating tracks)</h2>"
        f"<p class=intro>A city clears the launch-readiness gate only when it has stored postings"
        f" and its top 3 employers are at most {limit_pct:.0f}% of postings (HIR-1300).</p>"
        f"{_table(head, ''.join(body_rows))}"
        "</section>"
    )


def page(
    rows: list[Row],
    spending: list[Spend],
    now: str,
    model_costs: Costs | None = None,
    mcp_days: list[mcp_usage.Day] | None = None,
    speed: site_speed_mod.AdminSiteSpeed | None = None,
    track_skew: dict[str, list[EmployerSkew]] | None = None,
) -> str:
    """The whole page as HTML. Pure; every value is escaped. `model_costs` left out leaves
    the model-cost section off; `mcp_days` left out (None) the MCP use section; `speed` left
    out (None) the Site speed section; `track_skew` left out (None) the employer skew section.
    The MCP calls section has its own page (`mcp_page`), linked from here (HIR-762)."""
    places = [r for r in rows if r.kind == PLACE]
    tracks = [r for r in rows if r.kind == TRACK]
    spend_rows = "".join(
        "<tr>" + _cell(s.what) + _cell(s.used) + _cell(s.limit) + _cell(s.note, "wrap") + "</tr>"
        for s in spending
    )
    cards = _overview_cards(places, tracks, spending, now, mcp_days)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
{_FAVICON}
<title>Hiring Radar admin</title><style>{_CSS}</style></head>
<body><main>
<div class=topbar>
<span>Read-only · As of {html.escape(now[:16].replace("T", " "))} UTC</span>
<nav class=buttons aria-label="Admin sections"><span class="btn on">Overview</span><a href="{MCP_PAGE}" class=btn>MCP calls</a></nav>
</div>
<div class=adm>
<header class=top>
<div>
<p class=eyebrow>Hiring Radar admin</p>
<h1>What is collected</h1>
<p class=muted>Every city and career track, live or incubating (collected in the background and shown nowhere public).</p>
</div>
</header>
<div class=cards>{cards}</div>
<section class=overview>
<h2>Cities</h2>
{_rows_table(places, "City")}
</section>
<section class=overview>
<h2>Career tracks</h2>
{_rows_table(tracks, "Career track")}
<p class=footnote>A posting for two cities counts in both rows. "Waiting to be read" counts every stored posting the model has
still to read, held back on purpose or not. "Days" runs from the first collection day to the day a posting was last seen.</p>
</section>
{_employer_skew_html(track_skew) if track_skew else ""}
{_site_speed_html(speed) if speed is not None else ""}
<section class=spending>
<h2>Spending in {html.escape(now[:7])}</h2>
<div class=scroll><table><thead><tr><th>What</th><th>Used this month</th><th>Limit</th><th>Note</th></tr></thead>
<tbody>{spend_rows}</tbody></table></div>
</section>
{_costs_html(model_costs) if model_costs else ""}
{_mcp_html(mcp_days) if mcp_days is not None else ""}
</div></main>{_FLAGGER_SCRIPT}</body></html>
"""
