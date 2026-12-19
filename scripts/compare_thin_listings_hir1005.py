"""Show two thin listings next to the jobs they may repeat, with their links opened (HIR-1005).

Why: HIR-1001 found two open listings that may be a job board's short summary of a job we
already list in full: 1542 (Axon, "Senior ML Engineer: Sensor Fusion & Tracking", maybe
1386) and 2634 (BaFin, "AI Engineer (w/m/d)", maybe 3989). Their stored texts are too short
to tell. The ticket asks for each listing's link to be opened and the full posting compared.
An agent's session cannot reach the live database or the job boards; the server can, and
the repair workflow (.github/workflows/repair.yml) runs this there and posts the output on
the ticket. Whether a listing is folded is decided from that output, in a later change.

Does: for each pair, print both stored jobs (company, title, places, dates, whether it is
open or already retired, every link) and their stored texts; then open each of the thin
listing's links, as the daily link check does (`app.posting_check.fetch`), and print the
page's status, its text, how much of it the possible original holds, and the three jobs whose
texts hold most of it, from the open jobs of the same employer and the possible original
(always, open or not). That last list is what tells "a summary of 1386" from "a summary of
1382", the other Axon job that mentions sensor fusion.

Does NOT: write to the database, fold or hide a job, call a model, or open any link but the
thin listings'. The `--apply` switch is there only because the repair workflow sends no
script without one (scripts/repair_guard.py); with --apply it prints one line and stops,
so the workflow's trial on a copy does not open the links a second time.

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/compare_thin_listings_hir1005.py
"""

import argparse
import http.client
import os
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup, posting_check  # noqa: E402
from app.html_text import clean_posting_text, html_to_text  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import open_clause  # noqa: E402

# (thin listing, the job it may repeat). From the ticket.
PAIRS = ((1542, 1386), (2634, 3989))
# Most characters of one text printed. The comment on the ticket keeps 400 lines; a text is
# printed on one line, so this bounds the comment's length, not its line count.
MAX_CHARS = 4000
# How many same-employer jobs to list as the closest to a fetched page.
CLOSEST = 3


def _one_line(text: str, limit: int = MAX_CHARS) -> str:
    flat = " / ".join(part.strip() for part in text.splitlines() if part.strip())
    return flat if len(flat) <= limit else flat[:limit] + f" … [{len(flat) - limit} more chars]"


def _open_ids(conn: sqlite3.Connection, now: str) -> set[int]:
    rule, params = open_clause(now)
    return {r[0] for r in conn.execute(f"SELECT j.id FROM job j WHERE {rule}", params)}


def _job(conn: sqlite3.Connection, job_id: int):
    return conn.execute(
        "SELECT id, company, title, description_text, duplicate_of, first_seen, last_seen"
        " FROM job WHERE id = ?",
        (job_id,),
    ).fetchone()


def _links(conn: sqlite3.Connection, job_id: int) -> list:
    return conn.execute(
        "SELECT source, url, first_seen, last_seen FROM job_source WHERE job_id = ?"
        " ORDER BY first_seen, id",
        (job_id,),
    ).fetchall()


def _places(conn: sqlite3.Connection, job_id: int) -> list[str]:
    return sorted(
        r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))
    )


def _describe(conn: sqlite3.Connection, job_id: int, open_ids: set[int]) -> list[str]:
    row = _job(conn, job_id)
    if row is None:
        return [f"#{job_id}: not in the database"]
    state = (
        f"retired into #{row['duplicate_of']}"
        if row["duplicate_of"] is not None
        else ("open" if job_id in open_ids else "closed")
    )
    lines = [
        f"#{job_id}: {row['company']} · {row['title']} — {state};"
        f" places {_places(conn, job_id)}; seen {row['first_seen']} to {row['last_seen']}"
    ]
    for link in _links(conn, job_id):
        lines.append(
            f"  link ({link['source']}, {link['first_seen'][:10]} to {link['last_seen'][:10]}):"
            f" {link['url'] or '(none)'}"
        )
    text = clean_posting_text(row["description_text"] or "")
    lines.append(f"  stored text ({len(text)} chars): {_one_line(text)}")
    return lines


def held(page: str, text: str) -> float:
    """How much of the opened page `text` holds: shared word runs over the page's own
    (HIR-1184). Not `dedup.containment`, which divides by the shorter text, so a job of a
    few words found in the page scored 100% and outranked the full posting the page copies."""
    sp = dedup.shingles(page)
    return len(sp & dedup.shingles(text)) / len(sp) if sp else 0.0


def _closest(
    conn, company: str, page: str, open_ids: set[int], skip: int, original: int
) -> list[str]:
    """The CLOSEST open jobs of the same employer whose texts hold most of `page`, and the
    possible original always: ranked with them, open or not and whatever its employer is
    called, and added at the end when it ranks below them (HIR-1184: BaFin's two spellings
    gave two company keys, and 3989 had closed, so it was left out)."""
    key = dedup.company_key(company)
    scored = []
    for r in conn.execute("SELECT id, company, title, description_text FROM job"):
        if r["id"] == skip:
            continue
        if r["id"] != original and (
            r["id"] not in open_ids or dedup.company_key(r["company"]) != key
        ):
            continue
        text = clean_posting_text(r["description_text"] or "")
        scored.append((held(page, text), r["id"], r["title"]))
    scored.sort(reverse=True)
    shown = scored[:CLOSEST]
    # The possible original is listed even when three others hold more of the page.
    shown += [x for x in scored[CLOSEST:] if x[1] == original]
    return [f"#{i} {s:.1%} {t}" for s, i, t in shown]


def compare(
    conn: sqlite3.Connection,
    thin: int,
    original: int,
    now: str,
    fetch: posting_check.Fetcher | None = None,
) -> list[str]:
    """The report lines for one pair. Reads only."""
    fetch = fetch or posting_check.fetch
    open_ids = _open_ids(conn, now)
    lines = [f"== #{thin} (thin listing) against #{original} (may be the same opening)"]
    lines += _describe(conn, thin, open_ids)
    lines += _describe(conn, original, open_ids)
    thin_row, orig_row = _job(conn, thin), _job(conn, original)
    if thin_row is None or orig_row is None:
        return lines
    orig_text = clean_posting_text(orig_row["description_text"] or "")
    thin_text = clean_posting_text(thin_row["description_text"] or "")
    lines.append(
        f"  stored texts: {dedup.containment(thin_text, orig_text):.1%} of the shorter"
        f" is in the longer"
    )
    for link in _links(conn, thin):
        url = link["url"]
        if not url:
            continue
        try:
            page = fetch(url)
        except (OSError, http.client.HTTPException, ValueError) as e:
            lines.append(f"  opened {url}: no answer ({type(e).__name__}: {e})")
            continue
        text = html_to_text(page.text) if page.text else ""
        lines.append(f"  opened {url}: status {page.status}, {len(text)} chars of text")
        if not text:
            continue
        lines.append(
            f"    page held by #{original}: {held(text, orig_text):.1%};"
            f" closest jobs of {thin_row['company']}:"
            f" {', '.join(_closest(conn, thin_row['company'], text, open_ids, thin, original))}"
        )
        lines.append(f"    page text: {_one_line(text)}")
        time.sleep(posting_check.PAUSE_S)
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="does nothing; see the docstring")
    args = ap.parse_args(argv)
    if args.apply:
        print("read-only: nothing to apply; the dry run's output is the comparison")
        return 0
    path = os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db")
    conn = db.connect_readonly(path)
    now = now_iso()
    for thin, original in PAIRS:
        for line in compare(conn, thin, original, now):
            print(line)
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
