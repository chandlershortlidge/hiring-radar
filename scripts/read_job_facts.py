"""One-off: read the summary and facts of every open job that has none yet (HIR-631).

On 4 Dec 2026 nearly every opened job's work-mode box read "Not specified". Measured from
outside, a third of the open jobs had no facts reading at all, old and new alike: the
daily poll's facts reading kept failing on the same jobs, and a failed reading stores
nothing and only says why in the poll's log on the server. This runs the same reading
(app/job_facts.py, unchanged) over that queue once, through the repair workflow, so the
reasons land on the ticket.

Does: print the counts the ticket asks for, then the reader's own cost line. With
`--apply`, read every queued job in one Message Batch, print why each failed one failed
(grouped by reason, with job ids), the run's line with its cost, and the counts again.
The counts:
  - open jobs with no facts reading, or one from an older version of the reader;
  - open jobs with a current reading whose work mode is empty;
  - of those, how many name the work mode only outside the posting text (the board's
    location line or the job title says "Hybrid" or "Remote", the posting text doesn't);
  - the share of open jobs whose work-mode box shows "Not specified".

Does NOT: change the reader's instructions, read work mode from the location line, touch
skills, or delete anything. It writes only `job_facts` rows, as the daily poll does.

Cost: about €0.0002 a job at the batch rate; the reader refuses a run above €5
(job_facts.RUN_CAP_EUR) and reads nothing. To stop the daily reading altogether, set
HIRING_RADAR_FACTS=off on the server (deploy/README.md).

Safe to run twice: the second run reads only what is still missing. To undo: nothing
needs undoing, because the daily poll writes the same facts rows. To put the jobs back in
the queue anyway, remove the facts rows this run wrote (those read after it started); the
next poll reads them again.

    uv run python scripts/read_job_facts.py            # dry run: the counts and the cost
    uv run python scripts/read_job_facts.py --apply    # read the queue (needs ANTHROPIC_API_KEY)
"""

import argparse
import os
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, job_facts  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import MIN_TEXT_CHARS, open_clause  # noqa: E402

# Words that state a work mode. Only to count jobs whose location line or title says it
# while the posting text doesn't; never used to fill a job's work mode.
MODE_WORDS = re.compile(
    r"\b(hybrid|remote|on[- ]?site|in[- ]office|vor ort|home[- ]?office|mobiles arbeiten)\b", re.I
)


def census(conn: sqlite3.Connection, now: str | None = None, version: str | None = None) -> dict:
    """Pure read: the ticket's counts over the open jobs."""
    now = now or now_iso()
    version = version or job_facts.facts_version()
    open_rule, params = open_clause(now)
    rows = conn.execute(
        f"SELECT j.id, j.title, j.location_raw, j.description_text,"
        f" length(j.description_text) >= {MIN_TEXT_CHARS}"
        f"   AND (j.extracted_version IS NULL OR j.extracted_version != 'legacy') AS readable,"
        f" f.facts_version, f.work_mode"
        f" FROM job j LEFT JOIN job_facts f ON f.job_id = j.id WHERE {open_rule}",
        params,
    ).fetchall()
    out = {
        "open": len(rows),
        "no_reading": 0,
        "older_reading": 0,
        "unreadable": 0,
        "current_mode_empty": 0,
        "mode_only_outside_text": 0,
        "not_specified": 0,
    }
    for r in rows:
        if r["facts_version"] != version or not r["work_mode"]:
            out["not_specified"] += 1
        if r["facts_version"] is None:
            out["no_reading" if r["readable"] else "unreadable"] += 1
        elif r["facts_version"] != version:
            out["older_reading"] += 1
        elif not r["work_mode"]:
            out["current_mode_empty"] += 1
            outside = f"{r['location_raw'] or ''} {r['title'] or ''}"
            if MODE_WORDS.search(outside) and not MODE_WORDS.search(r["description_text"] or ""):
                out["mode_only_outside_text"] += 1
    return out


def census_lines(c: dict) -> list[str]:
    share = 100 * c["not_specified"] / c["open"] if c["open"] else 0.0
    return [
        f"open jobs: {c['open']}",
        f"no facts reading: {c['no_reading']} (plus {c['unreadable']} too short or legacy, never read)",
        f"reading from an older version of the reader: {c['older_reading']}",
        f"current reading, work mode empty: {c['current_mode_empty']}",
        f"  of those, work mode named only in the location line or title: {c['mode_only_outside_text']}",
        f'work mode shows "Not specified": {c["not_specified"]} of {c["open"]} ({share:.0f}%)',
    ]


def failure_lines(failed: list[tuple[int, str]]) -> list[str]:
    """Failed readings grouped by reason, most common first, with up to 10 job ids each."""
    by_reason: dict[str, list[int]] = defaultdict(list)
    for job_id, reason in failed:
        by_reason[reason].append(job_id)
    lines = []
    for reason, ids in sorted(by_reason.items(), key=lambda kv: -len(kv[1])):
        more = f" (+{len(ids) - 10} more)" if len(ids) > 10 else ""
        lines.append(f"  {len(ids)} failed: {reason} — jobs {', '.join(map(str, ids[:10]))}{more}")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="read the queue (calls the model)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)

    print("before:")
    for line in census_lines(census(conn)):
        print(f"  {line}")
    print(job_facts.cost_line(conn))
    if not args.apply:
        print("dry run: nothing read")
        return 0
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        print("ANTHROPIC_API_KEY is not set: nothing read")
        return 1
    if job_facts.switched_off():
        print("HIRING_RADAR_FACTS=off on this server: nothing read")
        return 1

    report = job_facts.read_pending(conn, batch=True, log=lambda _line: None)
    if report.skipped_over_cap:
        print(
            f"nothing read: {report.skipped_over_cap} jobs are above the reader's"
            f" €{job_facts.RUN_CAP_EUR:.0f} cap"
        )
        return 1
    print(report.line())
    for line in failure_lines(report.failed):
        print(line)
    print("after:")
    for line in census_lines(census(conn)):
        print(f"  {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
