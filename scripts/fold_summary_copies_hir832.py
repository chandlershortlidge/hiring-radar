"""Fold the job boards' short summary copies into the full posting we already store (HIR-832).

Some job boards repost a job under a rewritten title with a two-paragraph summary. The
employer's own full posting is stored too, so the same job was listed twice, and the summary
copy was read into few or no skills. The duplicate rules for new postings miss these pairs:
neither the title nor the text is close enough. The full-text lookup (HIR-667,
`app/full_text.py`) found them with its strict match, and its dry run of 2026-12-15 listed
the pairs below; it reports them but changes nothing.

Does: for each pair below, re-read both jobs from the database and check the pair again with
that strict match (`full_text.judge`: same employer, a full text, same rank and level, same
place, same pay, and most of the summary's telling details in the full text). When it still
holds, the summary copy is folded into the full job (`app.repair.merge_jobs`, retire=True):
its links, places and log move to the full job, its skill reading is dropped, the full job's
seen window widens, and the copy's row stays, marked as a duplicate of the full job. The
full posting is always the one kept, whichever is older.

A pair is held, with the reason, and nothing of it changes, when a job is missing, the full
job is itself a retired copy, the strict match no longer holds, or the fold would leave the
job closed while either of the two was open (it would hide an open job; a copy's dead link
moves with it, HIR-968). It is also held when it is in LEAVE_ALONE, or when the copy's link
would become the kept job's Apply link and cannot be put after the full job's own link
(HIR-968: the moved links' sighting dates are brought back behind the full job's link,
`_keep_the_full_jobs_link`, so the Apply button and the daily link check keep opening the
employer's posting).

Prints, per pair, the verdict and both texts (the summary whole, the full text's opening),
so the dry run on the ticket is where each pair is read before the real run. Without
--apply everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job, call a model, send a search, or touch a job not named below.

Safe to run twice: the second run reports each folded pair as already one job.

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back.

    uv run python scripts/fold_summary_copies_hir832.py            # dry run
    uv run python scripts/fold_summary_copies_hir832.py --apply
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, full_text  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import FEED_SOURCES, apply_url, open_clause  # noqa: E402
from app.repair import merge_jobs  # noqa: E402
from app.sources import Posting  # noqa: E402

# (summary copy, full job), from the full-text lookup's live dry run of 2026-12-15 (the
# ticket's first comment).
PAIRS = (
    (4064, 3712),
    (3917, 3918),
    (3744, 1855),
    (3156, 1646),
    (3002, 603),
    (2978, 1891),
    (2914, 1564),
    (2750, 2080),
    (2741, 2160),  # the full job was closed on 15 Dec: folded only if it ends up open
    (2591, 1383),
    (1922, 2274),
    (1835, 346),  # Alignerr posts many near-identical gigs: read side by side first
    (1734, 1552),
    (1672, 1444),
    (1524, 1645),
    (1070, 732),
    (846, 794),
)

# Copies held after reading both texts in the dry run: not the same role.
LEAVE_ALONE: frozenset[int] = frozenset()

FULL_SHOWN = 1500  # characters of the full text printed beside the summary


def _row(conn: sqlite3.Connection, job_id: int, now: str):
    oc, params = open_clause(now)
    return conn.execute(
        f"SELECT j.id, j.company, j.title, j.description_text, j.first_seen, j.duplicate_of,"
        f" ({oc}) AS is_open,"
        " (SELECT count(*) FROM skill_mention m WHERE m.job_id = j.id) AS skills,"
        " (SELECT s.url FROM job_source s WHERE s.job_id = j.id AND s.url IS NOT NULL"
        "  ORDER BY s.id LIMIT 1) AS url"
        " FROM job j WHERE j.id = ?",
        [*params, job_id],
    ).fetchone()


def _is_open(conn: sqlite3.Connection, job_id: int, now: str) -> bool:
    return bool(_row(conn, job_id, now)["is_open"])


def _sources(conn: sqlite3.Connection, job_id: int) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT id, source, url, first_seen, last_seen, folded FROM job_source WHERE job_id = ?"
            " ORDER BY first_seen, id",
            (job_id,),
        )
    ]


def _keep_the_full_jobs_link(
    conn: sqlite3.Connection, full: int, moved: set[int], before: str | None
) -> bool:
    """After the fold, put the full job's own Apply link back first (HIR-968). The Apply
    button and the daily link check take the likeliest live link (`apply_url`): a complete
    feed's first, then the most recently seen, then the earliest. A summary copy's link
    seen more recently, or as recently and earlier, would win and send visitors (and the
    link check, which closes the job when that page goes) to the board's summary.

    So each moved link from a search source is dated no later than the full job's own
    link: its last sighting is brought back to that link's, and its first sighting is put
    just after that link's first (never after its own last). If the two still tie, the
    full job's link is counted as seen one second later, when that stays inside the job's
    own seen window. The job's own
    window, and so whether it is open, is not changed. Nothing is changed when the full
    job had no link of its own. True when the full job's link is first again (or was all
    along); False when it cannot be, e.g. a copy from a complete feed, or both jobs seen
    once in the same second."""
    if before is None:
        return True
    rows = _sources(conn, full)
    if apply_url(rows) == before:
        return True
    own = next(r for r in rows if r["id"] not in moved and r["url"] == before)
    marks = ",".join("?" * len(moved))
    # One statement, so first_seen reads the row's old last_seen: min(old, L) is the new one.
    conn.execute(
        "UPDATE job_source SET last_seen = min(last_seen, ?),"
        " first_seen = min(max(first_seen, strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+1 second')),"
        "                  min(last_seen, ?))"
        f" WHERE id IN ({marks}) AND source NOT IN {FEED_SOURCES}",
        [own["last_seen"], own["first_seen"], own["last_seen"], *sorted(moved)],
    )
    if apply_url(_sources(conn, full)) == before:
        return True
    conn.execute(
        "UPDATE job_source SET last_seen = strftime('%Y-%m-%dT%H:%M:%SZ', last_seen, '+1 second')"
        " WHERE id = ? AND strftime('%Y-%m-%dT%H:%M:%SZ', last_seen, '+1 second')"
        "  <= (SELECT last_seen FROM job WHERE id = ?)",
        (own["id"], full),
    )
    return apply_url(_sources(conn, full)) == before


def _places(conn: sqlite3.Connection, job_id: int) -> tuple[str, ...]:
    return tuple(
        r[0]
        for r in conn.execute(
            "SELECT place FROM job_place WHERE job_id = ? ORDER BY place", (job_id,)
        )
    )


def _thin(conn: sqlite3.Connection, r) -> full_text.Thin:
    """The summary copy as the full-text lookup sees it (`full_text.thin_jobs`)."""
    places = _places(conn, r["id"])
    text = r["description_text"] or ""
    country = full_text.country_of(places, r["url"], f"{r['title']} {text}")
    first_seen = (r["first_seen"] or "")[:10] or None
    return full_text.Thin(
        r["id"], r["company"], r["title"] or "", text, places, r["url"], country, first_seen
    )


def _posting(conn: sqlite3.Connection, r) -> Posting:
    """The full job as the lookup compares stored jobs (`full_text.stored_postings`)."""
    return Posting(
        "stored",
        str(r["id"]),
        "",
        r["company"],
        r["title"] or "",
        "; ".join(_places(conn, r["id"])) or None,
        clean_posting_text(r["description_text"] or ""),
    )


def _one_line(text: str, limit: int | None = None) -> str:
    flat = " ".join((text or "").split())
    return flat if limit is None or len(flat) <= limit else flat[:limit] + " …"


def _describe(r, label: str) -> str:
    state = "open" if r["is_open"] else "closed"
    return (
        f"  {label} #{r['id']} {r['company']} · {r['title']}"
        f" [{state}, {r['skills']} skills, {len(r['description_text'] or '')} characters]"
    )


def fold_pair(
    conn: sqlite3.Connection, copy: int, full: int, rarity: full_text.Rarity, now: str
) -> tuple[bool, list[str]]:
    """(folded, lines) for one pair. Writes but never commits; a held pair writes nothing."""
    head = f"#{copy} -> #{full}"
    rc, rf = _row(conn, copy, now), _row(conn, full, now)
    missing = [i for i, r in ((copy, rc), (full, rf)) if r is None]
    if missing:
        return False, [f"{head}: HELD, job #{missing[0]} is not in the database"]
    if rc["duplicate_of"] is not None:
        if rc["duplicate_of"] == full:
            return False, [f"{head}: already one job (#{copy} is retired into #{full})"]
        return False, [f"{head}: HELD, #{copy} is already retired into #{rc['duplicate_of']}"]
    texts = [
        _describe(rc, "summary"),
        "    " + _one_line(rc["description_text"]),
        _describe(rf, "full   "),
        "    " + _one_line(rf["description_text"], FULL_SHOWN),
    ]
    if rf["duplicate_of"] is not None:
        return False, [
            f"{head}: HELD, the full job is itself retired into #{rf['duplicate_of']}",
            *texts,
        ]
    if copy in LEAVE_ALONE:
        return False, [f"{head}: HELD, left alone after reading both texts", *texts]
    v = full_text.judge(_thin(conn, rc), _posting(conn, rf), rarity)
    if not v.ok:
        return False, [f"{head}: HELD, the strict match no longer holds ({v.reason})", *texts]
    evidence = f"{v.coverage:.0%} of the summary's details shared ({', '.join(v.details[:8])})"
    # A savepoint opened outside a transaction would commit on release: open one first, so
    # the dry run's rollback still undoes every fold.
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT fold")
    own_sources = _sources(conn, full)
    own_ids = {r["id"] for r in own_sources}
    link_before = apply_url(own_sources)
    merge_jobs(conn, full, copy, retire=True)
    moved = {r["id"] for r in _sources(conn, full)} - own_ids
    held = None
    # A copy's dead link moves with it: the fold must not close a job either of the two
    # kept open (HIR-968), not only an open copy's.
    if (rc["is_open"] or rf["is_open"]) and not _is_open(conn, full, now):
        held = "the fold would leave the job closed though one of the two was open"
    elif not _keep_the_full_jobs_link(conn, full, moved, link_before):
        held = "the summary copy's link would become the Apply link"
    if held:
        conn.execute("ROLLBACK TO fold")
        conn.execute("RELEASE fold")
        return False, [f"{head}: HELD, {held} ({evidence})", *texts]
    conn.execute("RELEASE fold")
    reopened = " (the full job is open again)" if not rf["is_open"] else ""
    return True, [f"{head}: FOLDED into the full job{reopened}; {evidence}", *texts]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    now = now_iso()
    rarity = full_text.Rarity(p.description_text for p in full_text.stored_postings(conn))
    folded = 0
    for copy, full in PAIRS:
        did, lines = fold_pair(conn, copy, full, rarity, now)
        folded += did
        print("\n".join(lines))
    if args.apply:
        conn.commit()
        print(f"\napplied: {folded} of {len(PAIRS)} summary copies folded into the full job")
    else:
        conn.rollback()
        print(
            f"\ndry run: {folded} of {len(PAIRS)} summary copies would be folded,"
            " nothing written; re-run with --apply"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
