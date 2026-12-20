"""Print one city's new jobs per week, split by where they came from (HIR-492).

Run through the repair workflow (`.github/workflows/repair.yml`, HIR-574) without apply:
the workflow runs it on a copy of the live database and posts what it prints on the
ticket. It is a repair script only in name, because that workflow is the one read-only
way into the live data from a session with no server access.

HIR-467 (merged 28 Nov) gave San Francisco the two Google for Jobs searches every other
city has. Before it, San Francisco got 25 new jobs in the 7 days to 25 Nov, all from
company job pages. This prints, for San Francisco by default:

- for each 7-day week starting on the given dates (default 19 Nov, the "before" week,
  and 29 Nov, the first full week after the merge): the new jobs (first seen that week
  and listed in the city), split by the kind of source that first found them, then by the
  source itself, and how many of them Google for Jobs found at all;
- for every day of the last week given: each run of the city's Google for Jobs searches,
  with how many postings it returned and any error, so a week where they added nothing
  says why.

Does NOT: write anything, with or without --apply (accepted only because the workflow
requires a dry-run switch, and changes nothing), call a model, or touch the network.

Safe to run any number of times. Nothing to undo.

    uv run python scripts/city_week_sources_hir492.py
    uv run python scripts/city_week_sources_hir492.py --city "New York" --week 2026-12-06
"""

import argparse
import os
import sys
from datetime import date, timedelta

# Kinds of source, by the job_source.source value.
KINDS = {
    "greenhouse": "company job pages",
    "lever": "company job pages",
    "ashby": "company job pages",
    "join": "company job pages",
    "jsearch": "Google for Jobs",
    "arbeitnow": "job sites",
    "startup_jobs": "job sites",
    "arbeitsagentur": "federal job board",
    "url": "added by hand",
    "paste": "added by hand",
    "screenshot": "added by hand",
}
DEFAULT_WEEKS = ("2026-11-19", "2026-11-29")


def kind(source: str) -> str:
    return KINDS.get(source, "other")


def week_report(conn, city: str, start: date) -> list[str]:
    end = start + timedelta(days=7)
    rows = conn.execute(
        "SELECT j.id,"
        " (SELECT s.source FROM job_source s WHERE s.job_id = j.id"
        "  ORDER BY s.first_seen, s.id LIMIT 1) AS first_source,"
        " EXISTS (SELECT 1 FROM job_source s WHERE s.job_id = j.id"
        "  AND s.source = 'jsearch') AS via_google"
        " FROM job j JOIN job_place p ON p.job_id = j.id"
        " WHERE p.place = ? AND j.first_seen >= ? AND j.first_seen < ?",
        (city, start.isoformat(), end.isoformat()),
    ).fetchall()
    last = end - timedelta(days=1)
    lines = [f"{city}, {start:%d %b} to {last:%d %b} (UTC): {len(rows)} new jobs"]
    by_kind: dict[str, int] = {}
    by_source: dict[str, int] = {}
    for r in rows:
        src = r["first_source"] or "no source row"
        by_kind[kind(src)] = by_kind.get(kind(src), 0) + 1
        by_source[src] = by_source.get(src, 0) + 1
    lines.append("  first found by kind of source:")
    lines += [f"    {k}: {n}" for k, n in sorted(by_kind.items(), key=lambda kv: -kv[1])]
    lines.append("  first found by source:")
    lines += [f"    {k}: {n}" for k, n in sorted(by_source.items(), key=lambda kv: -kv[1])]
    google = sum(1 for r in rows if r["via_google"])
    lines.append(f"  found by Google for Jobs at all (first or later): {google}")
    return lines


def google_runs(conn, city: str, start: date) -> list[str]:
    end = start + timedelta(days=7)
    rows = conn.execute(
        "SELECT day, ran_at, label, ok, seen, error FROM feed_run"
        " WHERE label LIKE 'jsearch:%' AND label LIKE ? AND day >= ? AND day < ?"
        " ORDER BY ran_at",
        (f"%in {city}", start.isoformat(), end.isoformat()),
    ).fetchall()
    lines = [
        f"{city}'s Google for Jobs search runs, {start:%d %b} to {end - timedelta(days=1):%d %b}:"
    ]
    if not rows:
        # A search skipped because the month's JSearch requests reached their cap writes no
        # row (app/poll.py), so "none" may mean skipped, not that nothing ran (HIR-1186).
        lines.append(
            "  none recorded (a search skipped because the month's request cap was reached"
            " leaves no record, so none may mean skipped)"
        )
    for r in rows:
        status = "ok" if r["ok"] else f"FAILED: {r['error']}"
        lines.append(f"  {r['ran_at']} {r['label']}: {r['seen']} postings returned, {status}")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--city", default="San Francisco")
    ap.add_argument(
        "--week",
        action="append",
        type=date.fromisoformat,
        help="first day of a 7-day week, repeatable (default: 19 Nov and 29 Nov 2026)",
    )
    ap.add_argument("--apply", action="store_true", help="accepted and ignored: writes nothing")
    args = ap.parse_args(argv)
    weeks = args.week or [date.fromisoformat(d) for d in DEFAULT_WEEKS]

    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from app import db

    conn = db.connect_readonly(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    for start in weeks:
        print("\n".join(week_report(conn, args.city, start)))
        print()
    print("\n".join(google_runs(conn, args.city, weeks[-1])))
    print()
    conn.close()
    print("read only: nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
