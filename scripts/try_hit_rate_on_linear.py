"""Try the Monday hit-rate posts once against real Linear, on a copy of last night's backup
(HIR-505). Run it before the change is merged, so the writes to Linear have been seen working.

Does:
  - download the newest nightly backup of the server's database and open a copy of it
    (or use --db for a database you already have);
  - create a throwaway Linear document with the same header as the real history document;
  - run the caretaker's two new Monday steps twice for --day: post the weekly hit-rate
    issue and add the week's row to the throwaway document;
  - read the document back after each run and check that the text above the row came back
    unchanged, that the row sits in the table, and that the second run added nothing;
  - print the week's line from the server's own report next to the issue's and the row's;
  - archive the issue it posted and delete the throwaway document, so nothing is left for
    Chandler to clear up. --keep leaves both in place.

Does NOT: touch the real history document, post the Monday summary or any fix ticket, or
write to the live database. The backup copy is thrown away at the end.

Run, from the repo root on a machine with gcloud and the Linear key (.env or environment):
    uv run python scripts/try_hit_rate_on_linear.py
"""

import argparse
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import caretaker_run as run
from app import db, misses, poll

BUCKET = "gs://hiring-radar-512318-backups/db/"
API = "https://api.linear.app/graphql"


def linear_key() -> str:
    key = os.environ.get("LINEAR_API_KEY", "").strip()
    if key:
        return key
    # A worktree has no .env of its own: also look in the main checkout it belongs to.
    common = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "--git-common-dir"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    main = (ROOT / common).resolve().parent if common else ROOT
    for env in (ROOT / ".env", main / ".env", *(p / ".env" for p in ROOT.parents)):
        if env.exists():
            for line in env.read_text().splitlines():
                if line.startswith("LINEAR_API_KEY="):
                    return line.split("=", 1)[1].strip().strip("'\"")
    sys.exit("No LINEAR_API_KEY in the environment or a .env file.")


def gql(key: str, query: str, variables: dict) -> dict:
    r = run.post_json(
        API,
        {"query": query, "variables": variables},
        {"Authorization": key, "Content-Type": "application/json"},
    )
    if r.get("errors"):
        sys.exit(f"Linear said: {json.dumps(r['errors'])[:400]}")
    return r["data"]


def backup_copy(tmp: Path) -> Path:
    listing = subprocess.run(
        ["gcloud", "storage", "ls", BUCKET], capture_output=True, text=True, check=True
    )
    newest = max(line for line in listing.stdout.split() if line.endswith(".db.gz"))
    gz = tmp / "backup.db.gz"
    subprocess.run(["gcloud", "storage", "cp", newest, str(gz)], check=True, capture_output=True)
    out = tmp / "copy.db"
    with gzip.open(gz) as src, open(out, "wb") as dst:
        shutil.copyfileobj(src, dst)
    print(f"backup: {newest}")
    return out


def copy_db(src: Path, tmp: Path) -> Path:
    """A consistent copy, write-ahead log included, as the nightly backup takes it."""
    out = tmp / "copy.db"
    a, b = db.connect(src), db.connect(out)
    a.backup(b)
    a.close(), b.close()
    return out


def content(key: str, doc_id: str) -> str:
    return gql(key, "query($id: String!) { document(id: $id) { content } }", {"id": doc_id})[
        "document"
    ]["content"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="2026-11-30", help="the Monday to run for")
    ap.add_argument("--db", default=None, help="a database to copy, instead of the newest backup")
    ap.add_argument(
        "--keep", action="store_true", help="leave the issue and the throwaway document"
    )
    args = ap.parse_args()
    key = linear_key()
    tmp = Path(tempfile.mkdtemp())
    try:
        path = copy_db(Path(args.db), tmp) if args.db else backup_copy(tmp)
        conn = db.connect(path)
        db.migrate(conn)  # brings the copy up to this branch's schema

        header = content(key, run.HIT_RATE_DOC_ID)
        made = gql(
            key,
            "mutation($input: DocumentCreateInput!) { documentCreate(input: $input) "
            "{ success document { id url } } }",
            {
                "input": {
                    "title": "THROWAWAY: hit-rate history test (HIR-505)",
                    "content": header,
                    "teamId": run.LINEAR_TEAM_ID,
                }
            },
        )["documentCreate"]["document"]
        doc_id = made["id"]
        print(f"throwaway document: {made['url']}")
        before = content(key, doc_id)

        posted, said = [], []
        post = run.linear_poster(key, run.LINEAR_TEAM_ID)
        recorded = lambda t, b: posted.append((t, post(t, b))) or posted[-1][1]
        append = run.linear_history(key, doc_id)
        feeds = poll.load_feeds()
        for n in (1, 2):
            run.hit_rate_issue(conn, args.day, recorded, said.append, feeds)
            added = run.hit_rate_history(conn, args.day, append, said.append)
            print(f"run {n}: issues posted so far {len(posted)}, row added this run: {added}")
        after = content(key, doc_id)

        start, end = run._day(args.day, 7), run._day(args.day, 1)
        new = after[len(before.rstrip("\n")) :] if after.startswith(before.rstrip("\n")) else None
        rows = [line for line in after.splitlines() if line.startswith(f"| {start} |")]
        print("\n## Run on a copy of the database\n")
        print(
            f"- Issue created: {posted[0][1] if posted else 'none'} — {posted[0][0] if posted else ''}"
        )
        print(f"- Issues created by the second run: {len(posted) - 1}")
        print(f"- Row read back from Linear: `{rows[0] if rows else 'NOT FOUND'}`")
        print(f"- Rows for that week in the document: {len(rows)} (must be 1)")
        print(f"- Text above the row came back unchanged: {new is not None}")
        lines = after.splitlines()
        i = lines.index(rows[0]) if rows else -1
        print(f"- The line above the row is the table's: `{lines[i - 1] if i > 0 else '?'}`")
        print(
            "- The server's own report for that week: "
            f"`{misses.week_section(misses.records(conn, start, end), start, end).splitlines()[2]}`"
        )
        _, body = misses.hit_rate_issue(misses.records(conn), start, end, feeds)
        # The 8-week table's row (7 cells), not the per-city or by-source rows of the same week.
        week_line = next(
            (
                line
                for line in body.splitlines()
                if line.startswith(f"| {start} |") and line.count("|") == 8
            ),
            "?",
        )
        print(f"- The issue's line for that week: `{week_line}`")

        if not args.keep:
            if posted:
                ident = posted[0][1]
                issue = gql(key, "query($id: String!) { issue(id: $id) { id } }", {"id": ident})[
                    "issue"
                ]["id"]
                gql(
                    key,
                    "mutation($id: String!) { issueArchive(id: $id) { success } }",
                    {"id": issue},
                )
            gql(
                key,
                "mutation($id: String!) { documentDelete(id: $id) { success } }",
                {"id": doc_id},
            )
            print("\nCleaned up: the test issue was archived and the throwaway document deleted.")
        ok = len(posted) == 1 and len(rows) == 1 and new is not None
        print("\nRESULT:", "PASS" if ok else "FAIL")
        sys.exit(0 if ok else 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
