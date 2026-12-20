"""One-off: give jobs added from a Bolt careers link their full posting text, so they are read again.

HIR-330: Bolt's careers pages (bolt.eu/<lang>/careers/positions/<id>/) carry the job
description only in the page's embedded Next.js data. Before the fix in `app/check.py` a
job added from such a link was stored with the visible page text — title, department,
locations and the site menu — and read with no skills. One such job is known: 759, Bolt,
"Senior Data Scientist, Delivery Consumer Discovery" (1,090 characters, 0 skills).

For every job stored from a bolt.eu link, this fetches the page and reads it as `check`
now does (`posting_from_html`). Only when the text came from the page's data and is longer
than what is stored does it replace the stored text (`full_text._set_text`): the job's
reading is cleared so the next `poll` or `extract` reads it again (one model call, cents),
its blank-read count goes back to 0, and its plain facts are marked to be read again.

Without `--apply` it changes nothing: it prints what it would do, with the first
TEXT_SHOWN characters of the new text, so the dry run shows the description was found.

Does NOT delete anything, and does NOT touch the job's title, company, city or stored
location — a person set those when adding the job. Does NOT make a model call itself. A
job whose page no longer answers, or whose page carries no description in its data, is
reported and left alone.

Safe to run twice: the second run finds the stored text already as long as the page's.

    uv run python scripts/refresh_bolt_jobs_hir330.py            # dry run
    uv run python scripts/refresh_bolt_jobs_hir330.py --apply
"""

import argparse
import os
import sqlite3
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.check import _BOLT_HOST_RE, fetch_patiently, posting_from_html  # noqa: E402
from app.full_text import _set_text  # noqa: E402

TEXT_SHOWN = 600

URL_JOBS_SQL = """
SELECT j.id, j.company, j.title, j.description_text, s.url
FROM job j JOIN job_source s ON s.job_id = j.id
WHERE s.source = 'url' AND s.url IS NOT NULL
ORDER BY j.id, s.id
"""


def is_bolt(url: str) -> bool:
    return bool(_BOLT_HOST_RE.search(urllib.parse.urlparse(url).hostname or ""))


def refresh(conn: sqlite3.Connection, fetch=fetch_patiently, commit: bool = True) -> dict:
    """Replace the stored text of Bolt-link jobs with their page data's, in one transaction.

    Returns {"refreshed": [...], "unchanged": [...], "failed": [...]}, one dict per job with
    its id, company, title, url, the stored length (`chars`) and, where the page answered,
    the new length (`new_chars`), where it came from (`how`) and the text (`text`); a
    failed one carries `error`. commit=False rolls back.
    """
    out: dict[str, list[dict]] = {"refreshed": [], "unchanged": [], "failed": []}
    seen: set[int] = set()
    try:
        for r in conn.execute(URL_JOBS_SQL).fetchall():
            if not is_bolt(r["url"]) or r["id"] in seen:
                continue
            seen.add(r["id"])
            old = r["description_text"] or ""
            row = {
                "id": r["id"],
                "company": r["company"],
                "title": r["title"],
                "url": r["url"],
                "chars": len(old),
            }
            try:
                posting, how = posting_from_html(r["url"], fetch(r["url"]))
            except Exception as e:  # posting taken down, site unreachable: report, change nothing
                out["failed"].append({**row, "error": f"{type(e).__name__}: {str(e)[:120]}"})
                continue
            text = posting.description_text
            row.update(new_chars=len(text), how=how, text=text)
            if how != "page-data" or len(text) <= len(old):
                out["unchanged"].append(row)
            elif _set_text(conn, r["id"], r["description_text"], text):
                out["refreshed"].append(row)
            else:  # no stored text to compare against: left for a person
                out["failed"].append({**row, "error": "stored text is empty; not replaced"})
    except Exception:
        conn.rollback()
        raise
    conn.commit() if commit else conn.rollback()
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the new texts (default: dry run)")
    args = ap.parse_args()
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    result = refresh(conn, commit=args.apply)
    verb = "refreshed" if args.apply else "would refresh"
    for r in result["refreshed"]:
        print(
            f"{verb} job {r['id']}: {r['company']!r} — {r['title']!r} "
            f"({r['chars']} → {r['new_chars']} chars, from the page's data)\n  {r['url']}"
        )
        print("-----")
        print(r["text"][:TEXT_SHOWN])
        print("-----")
    for r in result["unchanged"]:
        print(
            f"left job {r['id']} alone (stored {r['chars']} chars, page {r['new_chars']} "
            f"from {r['how']}): {r['company']!r} — {r['title']!r}\n  {r['url']}"
        )
    for r in result["failed"]:
        print(f"FAILED job {r['id']}: {r['company']!r} — {r['title']!r}: {r['error']}")
    print(
        f"{verb}: {len(result['refreshed'])} job(s); left alone: {len(result['unchanged'])}; "
        f"failed: {len(result['failed'])}. Refreshed jobs are read on the next poll or extract."
    )


if __name__ == "__main__":
    main()
