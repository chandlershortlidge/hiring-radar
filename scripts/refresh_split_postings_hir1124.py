"""One-off: give jobs added from a link the requirements their page kept outside "description".

HIR-1124: a careers page's search-engine data block (JSON-LD `JobPosting`) can split the
posting over several fields. Before the fix in `app/check.py` only "description" was read,
so a job added from such a link was stored with its tasks but not its requirements. Known:
two Exxeta jobs (Senior Agentic Engineer; Senior AI Architect - Agentic platforms), stored
with no German requirement although both pages ask for fluent German.

For every job stored from a link that was read from its page (not from a job board's API),
this fetches the page and finds its JobPosting node. The job is refreshed only when both
hold:
  - its stored text is exactly what the old reading gives (the description alone), so a
    job whose text came from anywhere else, or was changed since, is left alone;
  - today's reading (`jobposting_text`) adds at least one field to it.
A refreshed job gets today's text (`full_text._set_text`): its reading is cleared so the
next `poll` or `extract` reads it again (one model call, cents), its blank-read count goes
back to 0, and its plain facts are marked to be read again.

Without `--apply` it changes nothing: it prints what it would do, with the text that would
be added, so the dry run shows the requirements were found.

Does NOT delete anything, and does NOT touch the job's title, company, city or stored
location. Does NOT make a model call itself. A job whose page no longer answers is reported
and left alone. It fetches every page first, with no transaction open, then writes in one
short transaction at the end, so the server's own writes never wait on this script's
network calls; a job whose stored text the server changed during the fetching is reported
and left alone. Pages are fetched one after another; after `--minutes` (default 5, so the
repair workflow's three runs fit its 17-minute step) the rest are reported as not reached,
and the last line names the `--after <job id>` that starts a second run where this one
stopped.

Safe to run twice: a refreshed job's stored text no longer matches the old reading.

    uv run python scripts/refresh_split_postings_hir1124.py            # dry run
    uv run python scripts/refresh_split_postings_hir1124.py --apply
    uv run python scripts/refresh_split_postings_hir1124.py --apply --after 1114
"""

import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.check import (  # noqa: E402
    _BOLT_HOST_RE,
    _job_postings,
    _PageParser,
    fetch_patiently,
    jobposting_text,
    parse_ats_url,
    workable_api_url,
    workday_api_url,
)
from app.full_text import _set_text  # noqa: E402
from app.html_text import clean_posting_text, html_to_text  # noqa: E402

URL_JOBS_SQL = """
SELECT j.id, j.company, j.title, j.description_text, s.url
FROM job j JOIN job_source s ON s.job_id = j.id
WHERE s.source = 'url' AND s.url IS NOT NULL AND j.id > ?
ORDER BY j.id, s.id
"""


def read_from_api(url: str) -> bool:
    """True when adding this link reads the posting from a job board's API, not the page."""
    ref = parse_ats_url(url)
    host = urllib.parse.urlparse(url).hostname or ""
    return bool(
        (ref is not None and ref.token is not None)
        or workday_api_url(url)
        or workable_api_url(url)
        or _BOLT_HOST_RE.search(host)
    )


def page_texts(markup: str) -> tuple[str, str, list[str]] | None:
    """(the old reading, today's reading, the fields today's adds) of the page's first
    JobPosting with a description, as `posting_from_html` picks it; None without one."""
    p = _PageParser()
    p.feed(markup)
    p.close()
    for raw in p.ld_json:
        try:
            nodes = _job_postings(json.loads(raw))
        except ValueError:
            continue
        if nodes:
            jp = nodes[0]
            old = html_to_text(jp.get("description") or "")
            if not old:
                return None
            new, added = jobposting_text(jp)
            return clean_posting_text(old), clean_posting_text(new), added
    return None


def refresh(
    conn: sqlite3.Connection,
    fetch=fetch_patiently,
    commit: bool = True,
    minutes: float = 5,
    clock=time.monotonic,
    after: int = 0,
) -> dict:
    """Give split-posting jobs their full text: fetches every page first, then writes in
    one short transaction.

    No transaction is open while pages are fetched (the caller must not hand over a
    connection with one open), so no other writer waits on the network: holding the write
    lock across the fetches made the server's writes fail with "database is locked".

    Returns {"refreshed", "unchanged", "failed", "not_reached"}, one dict per job with its
    id, company, title, url and stored length (`chars`); a refreshed one adds `new_chars`,
    `added` (field names) and `text`; a failed one `error`. commit=False rolls back; a run
    that stops before the write changes nothing.
    Only jobs with an id above `after` are looked at, so a run can start where the last
    one's time ran out (its first not-reached job's id, minus one).
    """
    assert not conn.in_transaction, "refresh() needs a connection with no open transaction"
    out: dict[str, list[dict]] = {"refreshed": [], "unchanged": [], "failed": [], "not_reached": []}
    seen: set[int] = set()
    planned: list[tuple[dict, str, str, list[str], str]] = []  # row, stored, new, added, old
    deadline = clock() + minutes * 60
    # Phase 1: fetch, no writes and no transaction.
    for r in conn.execute(URL_JOBS_SQL, (after,)).fetchall():
        if r["id"] in seen or read_from_api(r["url"]):
            continue
        seen.add(r["id"])
        stored = r["description_text"] or ""
        row = {
            "id": r["id"],
            "company": r["company"],
            "title": r["title"],
            "url": r["url"],
            "chars": len(stored),
        }
        if clock() > deadline:
            out["not_reached"].append(row)
            continue
        try:
            texts = page_texts(fetch(r["url"]))
        except Exception as e:  # posting taken down, site unreachable: report, change nothing
            out["failed"].append({**row, "error": f"{type(e).__name__}: {str(e)[:120]}"})
            continue
        if texts is None:
            out["unchanged"].append(row)
            continue
        old, new, added = texts
        if not added or stored != old:
            out["unchanged"].append(row)
        else:
            planned.append((row, stored, new, added, old))
    # Phase 2: one short write, no network call inside. The dry run goes through it too
    # and rolls back.
    if planned:
        try:
            conn.execute("BEGIN IMMEDIATE")
            for row, stored, new, added, old in planned:
                if _set_text(conn, row["id"], stored, new):
                    out["refreshed"].append(
                        {
                            **row,
                            "new_chars": len(new),
                            "added": added,
                            "text": new[len(old) :].strip(),
                        }
                    )
                else:  # the server changed it while the pages were being fetched
                    out["failed"].append(
                        {**row, "error": "stored text changed meanwhile; not replaced"}
                    )
            conn.commit() if commit else conn.rollback()
        except Exception:
            conn.rollback()
            raise
    return out


def resume_after(result: dict) -> int | None:
    """The `--after` that starts the next run at the first job this one did not reach."""
    return result["not_reached"][0]["id"] - 1 if result["not_reached"] else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the new texts (default: dry run)")
    ap.add_argument("--minutes", type=float, default=5, help="stop fetching pages after this")
    ap.add_argument("--after", type=int, default=0, help="only jobs with an id above this")
    args = ap.parse_args()
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    conn.commit()
    result = refresh(conn, commit=args.apply, minutes=args.minutes, after=args.after)
    verb = "refreshed" if args.apply else "would refresh"
    for r in result["refreshed"]:
        print(
            f"{verb} job {r['id']}: {r['company']!r} — {r['title']!r} "
            f"({r['chars']} → {r['new_chars']} chars, adding the page's {', '.join(r['added'])})"
            f"\n  {r['url']}"
        )
        print("----- added:")
        print(r["text"])
        print("-----")
    for r in result["failed"]:
        print(f"FAILED job {r['id']}: {r['company']!r} — {r['title']!r}: {r['error']}")
    for r in result["not_reached"]:
        print(f"not reached (time limit) job {r['id']}: {r['company']!r} — {r['title']!r}")
    print(
        f"{verb}: {len(result['refreshed'])} job(s); left alone: {len(result['unchanged'])}; "
        f"failed: {len(result['failed'])}; not reached: {len(result['not_reached'])}. "
        "Refreshed jobs are read on the next poll or extract."
    )
    if result["not_reached"]:
        print(f"time ran out; to go on: --after {resume_after(result)}")


if __name__ == "__main__":
    main()
