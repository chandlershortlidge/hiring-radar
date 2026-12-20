"""Measure every same-title pair on a recruiter's own board, read only (HIR-965).

Why: on a recruiter's own board (Clera's) two postings with one title are one job when their
texts share at least `dedup.RECRUITER_SAME_TITLE` of their wording, and the old 0.7 bar
otherwise. That limit was set from one reworded repost (0.34) and Clera's different jobs
(at most 0.22) as measured on 16 Dec 2026. The ticket asks for it to be checked against
every same-title pair on the board. An agent's session cannot reach the live site or the
board; the repair workflow (.github/workflows/repair.yml) can, and posts the output on the
ticket.

Does, for every name `employer.is_recruiter_board` accepts:
  1. the open stored jobs under that name: every pair with one title (`dedup.title_key`),
     with its Jaccard, its containment and whether today's rule counts it as one job;
  2. the board itself, fetched once now from config/feeds.json: the same for every pair of
     its postings with one title.
Pairs are printed most alike first, then one line per part with the most alike pair kept
apart and the least alike pair counted as one, which is where the limit sits.

Does NOT: write anything, call the model, or change a job. The `--apply` switch is there
only because the repair workflow sends no script without one (scripts/repair_guard.py);
with or without it, this script does the same read-only thing.

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/recruiter_pairs_hir965.py
"""

import argparse
import itertools
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup, employer, ingest, poll, queries  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.sources import registry  # noqa: E402


def _verdict(title_a: str, text_a: str, title_b: str, text_b: str) -> bool:
    """Whether today's rule counts the pair as one job on a recruiter's own board."""
    return dedup.is_same_posting(
        title_a,
        text_a,
        title_b,
        text_b,
        title_alone=False,
        same_title_threshold=dedup.RECRUITER_SAME_TITLE,
    )


def pairs(items: list[tuple[str, str, str]]) -> list[dict]:
    """Every pair of (label, title, text) items with one title key, most alike first."""
    groups: dict[str, list[tuple[str, str, str]]] = {}
    for it in items:
        key = dedup.title_key(it[1])
        if key:
            groups.setdefault(key, []).append(it)
    out = []
    for group in groups.values():
        for (la, ta, xa), (lb, tb, xb) in itertools.combinations(group, 2):
            out.append(
                {
                    "a": la,
                    "b": lb,
                    "title": ta,
                    "similarity": dedup.similarity(xa, xb),
                    "containment": dedup.containment(xa, xb),
                    "one_job": _verdict(ta, xa, tb, xb),
                }
            )
    return sorted(out, key=lambda p: -p["similarity"])


def report(part: str, found: list[dict]) -> list[str]:
    lines = [f"{part}: {len(found)} same-title pairs"]
    for p in found:
        lines.append(
            f"  {p['similarity']:.3f} similar, {p['containment']:.3f} contained"
            f" · {'one job' if p['one_job'] else 'two jobs'} · {p['title']!r} · {p['a']} / {p['b']}"
        )
    apart = [p["similarity"] for p in found if not p["one_job"]]
    joined = [p["similarity"] for p in found if p["one_job"]]
    lines.append(f"  most alike kept apart: {max(apart):.3f}" if apart else "  no pair kept apart")
    lines.append(
        f"  least alike counted as one: {min(joined):.3f}" if joined else "  no pair counted as one"
    )
    return lines


def stored(conn: sqlite3.Connection, now: str) -> list[tuple[str, str, str]]:
    where, args = queries.open_clause(now)
    rows = conn.execute(
        "SELECT j.id, j.company, j.title, j.city, j.description_text FROM job j WHERE " + where,
        args,
    ).fetchall()
    return [
        (f"job {r[0]} ({r[3] or 'no city'})", r[2] or "", clean_posting_text(r[4] or ""))
        for r in rows
        if employer.is_recruiter_board(r[1])
    ]


def board(feed: dict, fetch=None) -> list[tuple[str, str, str]]:
    postings = (fetch or registry.fetch)(feed)
    return [
        (
            f"{p.source_job_id} ({p.location_raw or 'no location'})",
            p.title,
            clean_posting_text(p.description_text or ""),
        )
        for p in postings
    ]


def measure(conn: sqlite3.Connection, feeds: list[dict], now: str, fetch=None) -> list[str]:
    lines = [f"limit on a recruiter's own board, same title: {dedup.RECRUITER_SAME_TITLE}", ""]
    lines += report("open stored jobs", pairs(stored(conn, now)))
    for feed in feeds:
        if not feed.get("enabled", True) or not employer.is_recruiter_board(feed.get("company")):
            continue
        label = f"board {feed['type']}:{feed['token']} ({feed['company']})"
        try:
            items = board(feed, fetch)
        except Exception as e:  # report it; the stored part above still stands
            lines += ["", f"{label}: fetch failed ({type(e).__name__})"]
            continue
        lines += [""] + report(label, pairs(items))
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument(
        "--apply",
        action="store_true",
        help="accepted for the repair workflow; changes nothing (this script only reads)",
    )
    ap.parse_args(argv)
    path = os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db")
    if not Path(path).exists():
        print(f"no database at {path}; nothing measured")
        return 2
    feeds = poll.load_feeds()
    conn = db.connect_readonly(path)
    try:
        lines = measure(conn, feeds, ingest.now_iso())
    finally:
        conn.close()
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
