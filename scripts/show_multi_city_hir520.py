"""Inspect stored rows for HIR-520's multi-city jobs read-only via the repair workflow.

Why: HIR-520 tracks multi-city jobs filed under one city — 1026 (Machine Learning Reply,
"GenAI Engineer"), 96 (Avanade, "AI Engineer Germany"), and 3216 (REPLY, "Data AI Engineer",
added in the 2026-12-05 audit comment). Before changing `app/geo.py`, we need the live
database's stored source, sighting URLs, `location_raw`, `job.city`, `job_place`,
`job_place_removed`, and posting-text excerpts for those jobs and any other open Reply or
Avanade listings, plus what `geo.places_of` produces for them today.

Does: opens the database read-only and prints stored metadata, `job_source` rows,
`geo.places_of` / `geo.work_cities` output, and location-relevant excerpts of
`description_text` for the target job ids and matching open Reply/Avanade jobs (capped so
the output stays inside `repair_report.py`'s 400-line comment limit).

Does NOT: write to the database, call a model, or open a link. The `--apply` switch is
there only because the repair workflow sends no script without one
(`scripts/repair_guard.py`); with `--apply` it prints one line and stops.

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/show_multi_city_hir520.py
"""

import argparse
import os
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import open_clause  # noqa: E402

TARGET_IDS = (1026, 96, 3216)
COMPANY_PATTERNS = ("%reply%", "%avanade%")
MAX_EXTRA_JOBS = 15
MAX_EXCERPT_LINES = 8
MAX_LINE_CHARS = 220
EDGE_CHARS = 240

_CITY_TERMS = tuple(
    sorted(
        {
            *(alias for aliases in geo.CITIES.values() for alias in aliases),
            "cologne",
            "köln",
            "koeln",
            "düsseldorf",
            "duesseldorf",
            "stuttgart",
            "bonn",
            "deutschland",
            "germany",
        },
        key=len,
        reverse=True,
    )
)
_EXCERPT_RE = re.compile(
    r"\b(?:standort\w*|location\w*|arbeitsort\w*|einsatzort\w*|büro|office|remote|hybrid"
    r"|home\s?office|mobil\w*|" + "|".join(re.escape(t) for t in _CITY_TERMS) + r")\b",
    re.I,
)


def _open_ids(conn: sqlite3.Connection, now: str) -> set[int]:
    rule, params = open_clause(now)
    return {r[0] for r in conn.execute(f"SELECT j.id FROM job j WHERE {rule}", params)}


def _clip(text: str, limit: int = MAX_LINE_CHARS) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit] + " …"


def _excerpt_lines(raw_text: str | None) -> list[str]:
    text = clean_posting_text(raw_text or "")
    if not text:
        return ["  text: (empty)"]
    lines = text.splitlines()
    out = [f"  text ({len(text)} chars, {len(lines)} lines):"]
    flat = " / ".join(ln.strip() for ln in lines if ln.strip())
    if len(flat) <= EDGE_CHARS * 2 + 40:
        out.append(f"    full: {flat}")
        return out
    out.append(f"    start: {flat[:EDGE_CHARS]} …")
    matched: list[str] = []
    for idx, ln in enumerate(lines, start=1):
        stripped = ln.strip()
        if stripped and _EXCERPT_RE.search(stripped):
            matched.append(f"    L{idx}: {_clip(stripped)}")
            if len(matched) >= MAX_EXCERPT_LINES:
                break
    if matched:
        out.append("    location/city lines:")
        out.extend(matched)
    else:
        out.append("    location/city lines: (none matched)")
    out.append(f"    end: … {flat[-EDGE_CHARS:]}")
    return out


def _job_places_and_sources(
    conn: sqlite3.Connection, jid: int
) -> tuple[list[str], list[str], list[sqlite3.Row]]:
    places = [
        r[0]
        for r in conn.execute("SELECT place FROM job_place WHERE job_id = ? ORDER BY place", (jid,))
    ]
    removed = [
        f"{r[0]} ({r[1]}: {r[2]})"
        for r in conn.execute(
            "SELECT place, removed_at, reason FROM job_place_removed"
            " WHERE job_id = ? ORDER BY place",
            (jid,),
        )
    ]
    sources = conn.execute(
        "SELECT source, source_job_id, url, found_via, first_seen, last_seen"
        " FROM job_source WHERE job_id = ? ORDER BY first_seen, id",
        (jid,),
    ).fetchall()
    return places, removed, sources


def _describe_job(
    conn: sqlite3.Connection, row: sqlite3.Row, open_ids: set[int], *, compact: bool = False
) -> list[str]:
    jid = row["id"]
    if row["duplicate_of"] is not None:
        state = f"retired into #{row['duplicate_of']}"
    elif jid in open_ids:
        state = "open"
    else:
        state = "closed"

    places, removed, sources = _job_places_and_sources(conn, jid)
    title = row["title"]
    loc = row["location_raw"]
    desc = row["description_text"]
    urls = list(dict.fromkeys(s["url"] for s in sources if s["url"]))

    if compact:
        src_summary = (
            ", ".join(f"{s['source']}({s['url'] or 'no url'})" for s in sources) or "(none)"
        )
        got = geo.places_of(loc, title, desc, urls[0] if urls else None)
        return [
            f"- #{jid} [{state}] {row['company']} · {title}",
            f"  city={row['city']!r} loc={loc!r} places={places}"
            f" removed={len(removed)} geo.places_of={got} work_cities={geo.work_cities(desc)}",
            f"  sources: {src_summary}",
        ]

    lines = [
        f"== #{jid}: {row['company']} · {title} [{state}]",
        f"  job.city: {row['city']!r} · job.location_raw: {loc!r}",
        f"  job_place: {', '.join(places) or 'none'}",
        f"  job_place_removed: {', '.join(removed) or 'none'}",
        f"  seen: {row['first_seen']} to {row['last_seen']}"
        f" · extracted_version: {row['extracted_version']!r}",
    ]
    if sources:
        for s in sources:
            via = f" via={s['found_via']}" if s["found_via"] else ""
            lines.append(
                f"  job_source: {s['source']} id={s['source_job_id']!r}{via}"
                f" ({s['first_seen'][:10]}..{s['last_seen'][:10]}) url={s['url'] or '(none)'}"
            )
    else:
        lines.append("  job_source: (none)")

    lines.append(
        f"  geo.work_cities(text): {geo.work_cities(desc)}"
        f" · geo.city_of(location_raw): {geo.city_of(loc)!r}"
    )
    if urls:
        for url in urls:
            got = geo.places_of(loc, title, desc, url)
            active = geo.active_places(loc, title, desc, url)
            suffix = "" if active == got else f" (active: {active})"
            lines.append(f"  geo.places_of(url={url}): {got}{suffix}")
    else:
        got = geo.places_of(loc, title, desc)
        active = geo.active_places(loc, title, desc)
        suffix = "" if active == got else f" (active: {active})"
        lines.append(f"  geo.places_of(no url): {got}{suffix}")

    lines.extend(_excerpt_lines(desc))
    return lines


def _fetch_job(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT id, company, title, city, location_raw, description_text,"
        " first_seen, last_seen, extracted_version, duplicate_of"
        " FROM job WHERE id = ?",
        (job_id,),
    ).fetchone()


def _matching_open_jobs(
    conn: sqlite3.Connection, open_ids: set[int], skip: set[int]
) -> tuple[list[sqlite3.Row], int]:
    where = " OR ".join("LOWER(COALESCE(company, '')) LIKE ?" for _ in COMPANY_PATTERNS)
    rows = conn.execute(
        "SELECT id, company, title, city, location_raw, description_text,"
        " first_seen, last_seen, extracted_version, duplicate_of"
        f" FROM job WHERE {where} ORDER BY last_seen DESC, id DESC",
        COMPANY_PATTERNS,
    ).fetchall()
    extra = [r for r in rows if r["id"] in open_ids and r["id"] not in skip]
    return extra[:MAX_EXTRA_JOBS], len(extra)


def report(conn: sqlite3.Connection, now: str) -> list[str]:
    open_ids = _open_ids(conn, now)
    lines = [
        f"HIR-520 live inspection (read-only, as of {now})",
        f"target ids: {', '.join(map(str, TARGET_IDS))}",
        "",
    ]
    seen: set[int] = set()
    for jid in TARGET_IDS:
        row = _fetch_job(conn, jid)
        if row is None:
            lines.append(f"== #{jid}: not in the database")
        else:
            seen.add(jid)
            lines.extend(_describe_job(conn, row, open_ids))
        lines.append("")

    extra, total_extra = _matching_open_jobs(conn, open_ids, seen)
    lines.append(
        f"matching open Reply/Avanade jobs (excluding targets): {len(extra)} shown of {total_extra}"
    )
    for row in extra:
        lines.extend(_describe_job(conn, row, open_ids, compact=True))
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="does nothing; see the docstring")
    args = ap.parse_args(argv)
    if args.apply:
        print("read-only: nothing to apply; the dry run's output is the inspection")
        return 0
    path = os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db")
    if not Path(path).exists():
        print(f"no database at {path}; nothing read")
        return 2
    conn = db.connect_readonly(path)
    try:
        for line in report(conn, now_iso()):
            print(line)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
