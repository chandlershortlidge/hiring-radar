"""One-off (HIR-443): inspect bjak's London jobs and take `Remote (EU)` off stored jobs
whose posting text requires office days.

bjak's Applied AI Engineer (job 1327, Ashby board `bjakcareer`) and seven sibling jobs
(1323, 1324, 1325, 1326, 1328, 1329, 1333) were reported under both London and Remote (EU).
`geo.required_office_time` now catches required office days in phrasings like
"work from our London office at least three days a week", "3 office days a week",
"on-site four days a week", and "2 days a week on-site", and `geo.remote_open_to_europe`
also refuses to add `Remote (EU)` beside a city when office days are required.

Does:
1. Prints diagnostic rows for the eight named bjakcareer jobs (1323-1329, 1333): stored
   places, city, location_raw, job_source rows, `required_office_time`, `text_ties_to_non_eu`,
   and the matched office-days snippet (never modifying a job purely by id).
2. Counts all non-duplicate stored jobs that carry both `Remote (EU)` and another place
   (from any board), and how many of them match `required_office_time`.
3. Lists every non-duplicate stored job currently carrying `Remote (EU)` (from any board)
   whose cleaned posting text triggers `geo.required_office_time`. With `--apply`, removes
   `Remote (EU)` from `job_place`, records the removal in `job_place_removed` so future
   sightings do not add it back (HIR-589), and updates `job.city` to the job's next place
   in `geo.CITIES` order (or NULL when no place remains).

Does NOT delete a job, touch its skills or sightings, modify any job whose text does not
require office days, or call a model. Safe to run twice.

Undo, per job:
`DELETE FROM job_place_removed WHERE job_id = <id> AND place = 'Remote (EU)'`,
`INSERT INTO job_place (job_id, place) VALUES (<id>, 'Remote (EU)')`, and restore `job.city`
from the dry run output.

    uv run python scripts/fix_places_hir443.py            # dry run: inspect + plan
    uv run python scripts/fix_places_hir443.py --apply
"""

import argparse
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402

BJAK_IDS: tuple[int, ...] = (1323, 1324, 1325, 1326, 1327, 1328, 1329, 1333)
R = geo.REMOTE_EU


def _city_order(place: str) -> int:
    return list(geo.CITIES).index(place) if place in geo.CITIES else len(geo.CITIES)


def office_time_snippet(text: str | None) -> str | None:
    """Return the matched non-optional office-time phrase, or None.

    Mirrors `geo.required_office_time` exactly so the reported reason matches the rule.
    """
    text = text or ""
    for m in geo._OFFICE_SHARE.finditer(text):
        start = max(text.rfind(".", 0, m.start()), text.rfind("\n", 0, m.start())) + 1
        before = text[start : m.start()]
        inside = m.group(0)
        if geo._OFFICE_OPTIONAL.search(before) or geo._OFFICE_OPTIONAL.search(inside):
            continue
        return " ".join(inside.split())[:80]
    return None


def _places_for(conn: sqlite3.Connection, job_id: int) -> list[str]:
    rows = conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,)).fetchall()
    return sorted((x[0] for x in rows), key=_city_order)


def inspect_bjak(conn: sqlite3.Connection) -> list[str]:
    """Diagnostic lines for the 8 named bjakcareer jobs (read-only)."""
    lines: list[str] = []
    for job_id in BJAK_IDS:
        r = conn.execute(
            "SELECT id, company, title, city, location_raw, duplicate_of, description_text "
            "FROM job WHERE id = ?",
            (job_id,),
        ).fetchone()
        if r is None:
            lines.append(f"bjak job {job_id}: not found")
            continue
        places = _places_for(conn, job_id)
        sources = conn.execute(
            "SELECT source, source_job_id, url FROM job_source WHERE job_id = ? ORDER BY first_seen, id",
            (job_id,),
        ).fetchall()
        src_summary = [f"{s['source']}:{s['source_job_id']}({s['url'] or ''})" for s in sources]
        text = clean_posting_text(r["description_text"] or "")
        snippet = office_time_snippet(text)
        non_eu = geo.text_ties_to_non_eu(r["title"], text)
        dup = f" dup_of={r['duplicate_of']}" if r["duplicate_of"] is not None else ""
        lines.append(
            f"bjak job {job_id}{dup}: company={r['company']!r} title={r['title']!r} "
            f"city={r['city']!r} location_raw={r['location_raw']!r} places={places} "
            f"required_office_time={snippet is not None} text_ties_to_non_eu={non_eu} "
            f"snippet={snippet!r} sources={src_summary}"
        )
    return lines


def candidates(conn: sqlite3.Connection) -> tuple[list[dict], dict[str, int]]:
    """Find every non-duplicate `Remote (EU)` job whose text requires office days.

    Returns (candidate_dicts, summary_counts).
    """
    multi_rows = conn.execute(
        "SELECT DISTINCT j.id FROM job j "
        "JOIN job_place r ON r.job_id = j.id AND r.place = ? "
        "JOIN job_place o ON o.job_id = j.id AND o.place != ? "
        "WHERE j.duplicate_of IS NULL",
        (R, R),
    ).fetchall()
    multi_ids = {r[0] for r in multi_rows}

    rows = conn.execute(
        "SELECT j.id, j.company, j.title, j.city, j.location_raw, j.description_text "
        "FROM job j "
        "JOIN job_place p ON p.job_id = j.id AND p.place = ? "
        "WHERE j.duplicate_of IS NULL "
        "ORDER BY j.id",
        (R,),
    ).fetchall()

    out: list[dict] = []
    multi_matched = 0
    for r in rows:
        text = clean_posting_text(r["description_text"] or "")
        snippet = office_time_snippet(text)
        if snippet is None:
            continue
        places = _places_for(conn, r["id"])
        others = [p for p in places if p != R]
        if r["id"] in multi_ids:
            multi_matched += 1
        city_after = r["city"] if r["city"] != R else (others[0] if others else None)
        out.append(
            {
                "id": r["id"],
                "company": r["company"],
                "title": r["title"],
                "city": r["city"],
                "city_after": city_after,
                "location_raw": r["location_raw"],
                "places_before": places,
                "places_after": others,
                "snippet": snippet,
            }
        )

    counts = {
        "remote_eu_total": len(rows),
        "remote_eu_with_city": len(multi_ids),
        "matched_total": len(out),
        "matched_with_city": multi_matched,
    }
    return out, counts


def fix(
    conn: sqlite3.Connection,
    commit: bool = False,
    when: str | None = None,
) -> tuple[list[dict], dict[str, int], list[str]]:
    """Inspect, find affected jobs, and remove `Remote (EU)` in one transaction.

    Rolls back when `commit` is False (the dry run). Returns (fixed, counts, lines).
    """
    lines = inspect_bjak(conn)
    found, counts = candidates(conn)
    when = when or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines.append(
        f"counts: remote_eu_total={counts['remote_eu_total']} "
        f"remote_eu_with_city={counts['remote_eu_with_city']} "
        f"matched_total={counts['matched_total']} "
        f"matched_with_city={counts['matched_with_city']}"
    )
    verb = "untagged" if commit else "would untag"
    try:
        for c in found:
            if c["city"] == R:
                conn.execute("UPDATE job SET city = ? WHERE id = ?", (c["city_after"], c["id"]))
            conn.execute("DELETE FROM job_place WHERE job_id = ? AND place = ?", (c["id"], R))
            conn.execute(
                "INSERT OR REPLACE INTO job_place_removed (job_id, place, removed_at, reason)"
                " VALUES (?, ?, ?, ?)",
                (c["id"], R, when, f"HIR-443 required office time: {c['snippet']}"),
            )
            lines.append(
                f"{verb} job {c['id']}: {c['company']!r} — {c['title']!r} "
                f"[places {c['places_before']} -> {c['places_after']}; "
                f"city {c['city']!r} -> {c['city_after']!r}; "
                f"snippet={c['snippet']!r}]"
            )
    except Exception:
        conn.rollback()
        raise
    conn.commit() if commit else conn.rollback()
    lines.append(f"{verb}: {len(found)} job(s)")
    return found, counts, lines


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args()
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    _, _, lines = fix(conn, commit=args.apply)
    prefix = "" if args.apply else "[dry run] "
    for line in lines:
        print(prefix + line)


if __name__ == "__main__":
    main()
