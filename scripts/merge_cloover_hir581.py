"""Fold Cloover's two extra copies into its full English posting: one job, not three (HIR-581).

Cloover's "AI Engineering & Automation Specialist" was stored three times (DECISIONS.md,
2026-11-03, HIR-113): job 231 is the full English text, job 76 a shorter English extract of it
(every three-word run of 76 is in 231), and job 206 the same posting in German. The duplicate
check catches both shapes for new postings since HIR-113 and HIR-117, but rows already stored
stayed split. Chandler approved this merge on the ticket (2026-12-15).

Does: re-reads the three rows and checks, before writing anything, that they are still one
posting by the rules the duplicate check uses today (`dedup.is_same_posting` on the cleaned
text): 76 against 231 (the shorter text inside the longer), and 206 against 76 (the German
twin: same title but for "(vor Ort)" / "(on-site)", texts in two languages). Then folds 76 and
206 into 231 (`app.repair.merge_jobs`, retire=True): their links, places and log move to 231,
their skill readings are dropped, 231's seen window widens, and their rows stay, marked as
duplicates of 231. 231 keeps its own text, the longest English one, and its own reading.
231's own link stays first, because Apply and the daily link check use the first one (HIR-968):
when a copy was found earlier, 231's link is dated one second before the earliest copy's.

All or nothing: when a row is missing or already retired elsewhere, the company is not
Cloover, 231 is no longer the longest text in its language (the German translation may be
longer, HIR-1068), a pair no longer reads as one posting, a place taken off one row is still
on another, or any of the three was open and 231 would not be afterwards, nothing changes and
the reason is printed. Without --apply everything is rolled back.

Does NOT: remove a stored job, call a model, change 231's title or reading, or touch any other
job.

Safe to run twice: the second run reports the three rows as already one job.

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back.
Here the copies are 76 and 206.

    uv run python scripts/merge_cloover_hir581.py            # dry run
    uv run python scripts/merge_cloover_hir581.py --apply
"""

import argparse
import os
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import open_clause  # noqa: E402
from app.repair import merge_jobs  # noqa: E402

KEEP = 231  # the full English text
COPIES = (76, 206)  # the shorter English extract, the German translation
# Each copy and the row it is checked against: the extract against the full text, the German
# copy against the extract, whose title it shares but for the translated work-mode bracket.
EVIDENCE = ((76, 231), (206, 76))
COMPANY = "Cloover"
ALL = (KEEP, *COPIES)

_STAMP = "%Y-%m-%dT%H:%M:%SZ"


def _is_open(conn: sqlite3.Connection, job_id: int, now: str) -> bool:
    rule, params = open_clause(now)
    return bool(
        conn.execute(f"SELECT 1 FROM job j WHERE j.id = ? AND {rule}", [job_id, *params]).fetchone()
    )


def _places(conn: sqlite3.Connection, job_id: int, table: str = "job_place") -> set[str]:
    return {r[0] for r in conn.execute(f"SELECT place FROM {table} WHERE job_id = ?", (job_id,))}


def _first_link(conn: sqlite3.Connection, job_id: int):
    return conn.execute(
        "SELECT id, url, first_seen FROM job_source WHERE job_id = ? AND url IS NOT NULL"
        " AND url != '' ORDER BY first_seen, id LIMIT 1",
        (job_id,),
    ).fetchone()


def _text(row) -> str:
    return clean_posting_text(row["description_text"] or "")


def _why_not(conn: sqlite3.Connection, rows: dict) -> str | None:
    """The reason the three rows may not be folded, or None. Reads only."""
    for i in ALL:
        if i not in rows:
            return f"job #{i} is not in the database"
    if all(rows[c]["duplicate_of"] == KEEP for c in COPIES):
        return f"already one job (#{COPIES[0]} and #{COPIES[1]} are retired into #{KEEP})"
    for i in ALL:
        into = rows[i]["duplicate_of"]
        if into is not None and not (i in COPIES and into == KEEP):
            return f"#{i} is already retired into #{into}"
    for i in ALL:
        if dedup.company_key(rows[i]["company"]) != dedup.company_key(COMPANY):
            return f"#{i} is now listed under {rows[i]['company']}, not {COMPANY}"
    # Only a copy in 231's language can be a longer version of it: the German translation
    # runs longer than the English original on the live site (HIR-1068).
    lang = dedup.language(_text(rows[KEEP]))
    lengths = {i: len(_text(rows[i])) for i in ALL if dedup.language(_text(rows[i])) == lang}
    if (longest := max(lengths, key=lengths.get)) != KEEP:
        return f"#{longest} now has the longest text, not #{KEEP}"
    for copy, against in EVIDENCE:
        a, b = rows[copy], rows[against]
        if not dedup.is_same_posting(a["title"], _text(a), b["title"], _text(b)):
            return f"#{copy} and #{against} no longer read as one posting"
    for a in ALL:
        for b in ALL:
            if a != b and (clash := _places(conn, a, "job_place_removed") & _places(conn, b)):
                return f"{sorted(clash)} was taken off #{a} but is still on #{b}"
    if _first_link(conn, KEEP) is None:
        return f"#{KEEP} has no link of its own"
    return None


def _keep_link_first(conn: sqlite3.Connection) -> None:
    """Date the kept job's own link one second before the earliest copy link when it is not
    already earlier. Moving the kept link back, not the copies' forward, keeps every link's
    first_seen at or before its last_seen. The job's own first_seen goes back with it, so the
    job's seen window still covers every link (app/invariants.py "seen-covers-sightings",
    HIR-1083)."""
    own = _first_link(conn, KEEP)
    links = [link for c in COPIES if (link := _first_link(conn, c)) is not None]
    if not links:
        return
    earliest = min(link["first_seen"] for link in links)
    if own["first_seen"] < earliest:
        return
    earlier = (datetime.strptime(earliest, _STAMP) - timedelta(seconds=1)).strftime(_STAMP)
    conn.execute("UPDATE job_source SET first_seen = ? WHERE id = ?", (earlier, own["id"]))
    conn.execute("UPDATE job SET first_seen = min(first_seen, ?) WHERE id = ?", (earlier, KEEP))


def fold(conn: sqlite3.Connection, now: str) -> tuple[bool, list[str]]:
    """(folded, lines). Writes but never commits; when it does not fold, it writes nothing."""
    rows = {
        r["id"]: r
        for r in conn.execute(
            f"SELECT id, company, title, description_text, duplicate_of FROM job"
            f" WHERE id IN ({','.join('?' * len(ALL))})",
            ALL,
        )
    }
    head = f"#{COPIES[0]}, #{COPIES[1]} -> #{KEEP}"
    if reason := _why_not(conn, rows):
        return False, [f"{head}: skipped, {reason}"]
    before = [
        f"#{i} {rows[i]['company']} · {rows[i]['title']} · {len(_text(rows[i]))} characters"
        f" · places {sorted(_places(conn, i))}"
        f" · {'open' if _is_open(conn, i, now) else 'not open'}"
        for i in ALL
    ]
    # Any of the three open now: the role is listed, so 231 must be open after the fold. All
    # three closed (the live case on 2026-12-18): nothing to lose (HIR-1068).
    was_open = any(_is_open(conn, i, now) for i in ALL)
    # A savepoint opened outside a transaction would commit on release: open one first, so
    # the dry run's rollback still undoes the fold.
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT fold")
    _keep_link_first(conn)
    for c in COPIES:
        if rows[c]["duplicate_of"] is None:
            merge_jobs(conn, KEEP, c, retire=True)
    lost_open = was_open and not _is_open(conn, KEEP, now)
    if lost_open:
        conn.execute("ROLLBACK TO fold")
    conn.execute("RELEASE fold")
    if lost_open:
        return False, [f"{head}: skipped, the role is open now and #{KEEP} would not be afterwards"]
    links = [
        r[0]
        for r in conn.execute(
            "SELECT url FROM job_source WHERE job_id = ? ORDER BY first_seen, id", (KEEP,)
        )
    ]
    return True, [
        *before,
        f"{head}: merged into {rows[KEEP]['company']} · {rows[KEEP]['title']};"
        f" places {sorted(_places(conn, KEEP))};"
        f" {'open' if _is_open(conn, KEEP, now) else 'not open'};"
        f" links in order {links}",
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    did, lines = fold(conn, now_iso())
    print("\n".join(lines))
    if args.apply:
        conn.commit()
        print(f"\napplied: {2 * did} of 2 copies folded into #{KEEP}")
    else:
        conn.rollback()
        print(f"\ndry run: {2 * did} of 2 copies would be folded into #{KEEP}, nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
