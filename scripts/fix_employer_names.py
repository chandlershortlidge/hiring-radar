"""One-off: give stored jobs their employer's name, as new postings now get (HIR-539).

Jobs stored before app/employer.py existed carry the reposting board or recruiter as their
company ("SportsTechJobs", "Loomans & Matz AG", "wehrtyou"), a feed's slug ("Vinteden",
"gitlab"), a leading number ("020 Cisco Systems, Inc.") or a trailing space ("Deliveroo ").
A reposter whose posting names no employer becomes "via <reposter>" (HIR-590). One employer
stored under several spellings ("REPLY", "Reply", "Reply Group"; "Databricks, Inc." beside
"Databricks") gets one name on all its jobs (HIR-703).

Does: for every stored job, work out the name `employer.employer_of` gives today, from the
stored company, the stored text and each sighting's link; list every job whose name would
change. With `--apply` it writes the new names, in one transaction. Then it lists the jobs
that now share a company and a title with another stored job: copies that dedup could not
see while their names differed. It lists them only; merging is not this script's job.

Does NOT: call a model, fetch anything, merge or delete a job, or touch its skills. Nor
does it decide whether it may run: through the repair workflow (`.github/workflows/repair.yml`,
HIR-574) it may run at any count; by hand, more than 5 stored jobs is on Chandler's list
(AGENTS.md "What Chandler is asked", item 4). The default is a dry run that writes
nothing, which gives the list and the count.

Safe to run twice: the second run finds nothing. To undo one job, set its company back to
the old name the run printed: `UPDATE job SET company = '<old>' WHERE id = <id>`.

    uv run python scripts/fix_employer_names.py            # dry run: the list and the count
    uv run python scripts/fix_employer_names.py --apply
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup, employer


def renames(conn: sqlite3.Connection) -> list[dict]:
    """Pure read: {"id", "old", "new", "title"} for every job whose name would change.

    First each job's name as employer_of gives it; then, where one employer ends up under
    several spellings employer.name_key counts as one ("REPLY", "Reply", "Reply Group";
    "Adobe Systems" and "Adobe", HIR-721), every job of it gets the name
    employer.shown_names picks from how its postings write it (HIR-703)."""
    named = _employer_names(conn)
    groups: dict[str, dict[str, int]] = {}
    texts: dict[str, list[str]] = {}
    for r in named:
        if _is_mark(r["new"]):
            continue
        key = employer.name_key(r["new"])
        g = groups.setdefault(key, {})
        g[r["new"]] = g.get(r["new"], 0) + 1
        texts.setdefault(key, []).append(r["text"] or "")
    shown = {key: employer.shown_names(g, texts[key]) for key, g in groups.items()}
    out = []
    for r in named:
        new = r["new"] if _is_mark(r["new"]) else shown[employer.name_key(r["new"])][r["new"]]
        if new and new != r["old"] and dedup.company_key(new):
            out.append({"id": r["id"], "old": r["old"], "new": new, "title": r["title"]})
    return out


def _is_mark(name: str | None) -> bool:
    return not name or employer.is_via(name) or name == employer.UNNAMED


def _employer_names(conn: sqlite3.Connection) -> list[dict]:
    """{"id", "old", "new", "title", "text"} for every stored job, "new" as employer_of
    gives it."""
    out = []
    for r in conn.execute(
        "SELECT id, company, title, description_text FROM job WHERE company IS NOT NULL ORDER BY id"
    ).fetchall():
        urls = [
            u[0]
            for u in conn.execute(
                "SELECT url FROM job_source WHERE job_id = ? AND url IS NOT NULL ORDER BY id",
                (r["id"],),
            )
        ]
        new = None
        for url in urls or [None]:
            new = employer.employer_of(r["company"], r["description_text"], url)
            if not employer.is_via(new) and new != employer.UNNAMED:  # read off this link's posting
                break
        out.append(
            {
                "id": r["id"],
                "old": r["company"],
                "new": new,
                "title": r["title"],
                "text": r["description_text"],
            }
        )
    return out


def apply(conn: sqlite3.Connection, found: list[dict], commit: bool = False) -> None:
    """Write the new names in one transaction; with commit=False, roll back."""
    try:
        for c in found:
            conn.execute("UPDATE job SET company = ? WHERE id = ?", (c["new"], c["id"]))
    except Exception:
        conn.rollback()
        raise
    conn.commit() if commit else conn.rollback()


def now_alike(conn: sqlite3.Connection, ids: set[int]) -> list[tuple[int, int]]:
    """(renamed job, other job) pairs that share a company and a title key after the rename."""
    rows = conn.execute(
        "SELECT id, company, title_key FROM job WHERE company IS NOT NULL"
    ).fetchall()
    by_key: dict[tuple[str, str], list[int]] = {}
    for r in rows:
        by_key.setdefault((dedup.company_key(r["company"]), r["title_key"] or ""), []).append(
            r["id"]
        )
    return [(i, o) for group in by_key.values() for i in group if i in ids for o in group if o != i]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args()
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    found = renames(conn)
    if args.apply:
        apply(conn, found, commit=True)
        after = conn
    else:  # measured on an in-memory copy, so the dry run still writes nothing
        after = db.connect(":memory:")
        conn.backup(after)
        apply(after, found, commit=True)
    verb = "renamed" if args.apply else "would rename"
    for c in found:
        print(f"{verb} job {c['id']}: {c['old']!r} -> {c['new']!r} — {c['title']!r}")
    for job, other in now_alike(after, {c["id"] for c in found}):
        print(f"LOOK job {job} now shares its company and title with job {other}")
    print(f"{verb}: {len(found)} job(s)")


if __name__ == "__main__":
    main()
