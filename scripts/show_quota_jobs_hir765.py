"""List the stored postings the sales-quota wording keeps off the charts (HIR-765).

Run through the repair workflow (`.github/workflows/repair.yml`, HIR-574) without apply:
the workflow runs it on a copy of the live database and posts what it prints on the
ticket. It is a repair script only in name, because that workflow is the one read-only
way into the live data from a session with no server access.

Does: find every stored posting whose text holds one of the wordings by which a posting
says the role carries a sales quota (SALES_TEXT_PHRASES in app/ingest.py, the same test
the chart applies), and print its id, title, company, city, when it was last seen, whether
its title already names a sales role (so it would be off the chart anyway) and whether it
is a copy of another posting, then each passage of its text that holds a wording, as the
site shows the text, cut to about PASSAGE_MAX characters around the wording.

Does NOT: write anything, with or without --apply (which is accepted only because the
workflow requires a dry-run switch, and changes nothing), call a model, change the
wording list, or judge whether a posting is a seller or a builder: that verdict is the
ticket's job.

Safe to run any number of times. Nothing to undo.

    uv run python scripts/show_quota_jobs_hir765.py
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.ingest import SALES_TEXT_PHRASES, sales_text, sales_title  # noqa: E402

PASSAGE_MAX = 400


def passages(text: str) -> list[str]:
    """Each line of the posting that holds a wording, cut to about PASSAGE_MAX characters
    centred on the first wording in it."""
    out = []
    for line in clean_posting_text(text or "").splitlines():
        line = " ".join(line.split())
        low = line.lower()
        hits = [low.find(p) for p in SALES_TEXT_PHRASES if p in low]
        if not hits:
            continue
        if len(line) > PASSAGE_MAX:
            at = min(hits)
            start = max(0, at - PASSAGE_MAX // 2)
            end = min(len(line), start + PASSAGE_MAX)
            start = max(0, end - PASSAGE_MAX)
            line = ("…" if start else "") + line[start:end] + ("…" if end < len(line) else "")
        out.append(line)
    return out


def hidden_jobs(conn) -> list:
    """The stored postings whose text holds a wording, oldest id first. The SQL narrows on
    the raw text; sales_text, the ingest rule, has the last word."""
    where = " OR ".join("instr(lower(description_text), ?) > 0" for _ in SALES_TEXT_PHRASES)
    rows = conn.execute(
        "SELECT id, title, company, city, last_seen, duplicate_of, description_text"
        f" FROM job WHERE {where} ORDER BY id",
        SALES_TEXT_PHRASES,
    ).fetchall()
    return [r for r in rows if sales_text(r["description_text"])]


def report(row) -> list[str]:
    notes = []
    if sales_title(row["title"]):
        notes.append("title already names a sales role")
    if row["duplicate_of"] is not None:
        notes.append(f"copy of job {row['duplicate_of']}")
    lines = [
        f"job {row['id']}: {row['title']} at {row['company']} ({row['city'] or 'no city'}),"
        f" last seen {(row['last_seen'] or '')[:10]}" + (f" [{'; '.join(notes)}]" if notes else "")
    ]
    found = passages(row["description_text"])
    if not found:
        lines.append("  (the wording is in the stored text but not in the text as shown)")
    lines += [f"  | {p}" for p in found]
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="accepted and ignored: writes nothing")
    ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    rows = hidden_jobs(conn)
    total = conn.execute("SELECT count(*) FROM job").fetchone()[0]
    print(f"{len(rows)} of {total} stored postings hold a sales-quota wording")
    print(f"wordings: {', '.join(SALES_TEXT_PHRASES)}")
    print()
    for row in rows:
        print("\n".join(report(row)))
        print()
    conn.rollback()
    print("read only: nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
