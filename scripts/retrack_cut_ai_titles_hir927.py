"""One-off (HIR-927): give back the AI words the title tidy-up cut, and the job family with them.

Before HIR-927 the tidy-up cut a slogan, a keyword list or a ":" phrase after the title
even when it was the only part naming AI: "Software Engineer — Build AI That Ships" was
stored as "Software Engineer", and the family, read from the stored title, became software
engineer, a track the dashboard does not show. The stored title no longer holds the cut
words, so tidying it again cannot bring them back; the board still lists the posting under
its full title, so this reads them from there.

Does, for every stored job filed as software engineer that has a sighting on a company's
own job board (Greenhouse, Ashby, Lever, JOIN, …):
  1. fetches that board once, now (the board is found from config/feeds.json by the
     company's name or by the board's token in a sighting's link, as
     scripts/split_folded_roles_hir621.py does);
  2. tidies the title the board lists today with today's rule (`titles.stored_title`, as
     ingest does) and works out its family (`ingest.stored_family`);
  3. when that title is the stored one with one piece added at the end, after a separator,
     a ":" or a "(", that piece alone names AI, and its family is no longer software engineer, stores that title, its duplicate key and that family.

Left alone, one line each: a job whose board fetch fails, a job its board no longer lists,
and a job whose board title today differs from the stored one in some other way (that is
another repair's change, not this one). Jobs seen only on a job search or a by-hand link
cannot be re-read here and are counted, not changed.

Does NOT delete or merge a job, touch its places, skills or sightings, or call a model.

Dry run (the default) does everything on an in-memory copy and prints it; --apply writes.

Undo, per job: `UPDATE job SET title = '<old>', title_key = '<old key>', family =
'software-engineer' WHERE id = <id>`, with the old title from the run's output on the
ticket; the key is `app.dedup.title_key(<old title>)`. The backup the repair workflow takes
before applying has every row as it was.

    uv run python scripts/retrack_cut_ai_titles_hir927.py            # dry run
    uv run python scripts/retrack_cut_ai_titles_hir927.py --apply
"""

import argparse
import importlib.util
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup, ingest, titles  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.sources import registry  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FEEDS = ROOT / "config" / "feeds.json"
BOARDS = registry.BOARD_SOURCES


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_hir621 = _load("split_folded_roles_hir621")  # finds a job's board feed

_PAREN_TAIL = re.compile(r"\s*\(([^()]*)\)\s*$")


def _added_ai_piece(old: str, new: str) -> bool:
    """`new` is `old` with one piece added at the end that the old tidy-up cut (a slogan, a
    keyword list, or a ":" lead phrase) and HIR-927 now keeps because it alone names AI.
    Any other added AI piece ("Software Engineer - Machine Learning", "(AI Infrastructure)",
    ": AI Platform") was never cut by the old tidy-up, so it is an employer rename."""
    old = old.rstrip()
    if not old or not new.startswith(old):
        return False
    colon = titles._COLON_TAIL.search(new)
    if (
        colon
        and new[: colon.start()].rstrip() == old
        and len(old.split()) >= 2
        and (titles._SLOGAN.match(colon[1].strip()) or titles._COLON_LEAD.match(colon[1].strip()))
        and titles._names_ai_alone(old, colon[1])
    ):
        return True
    paren = _PAREN_TAIL.search(new)
    if (
        paren
        and paren.start() > 0
        and new[: paren.start()].rstrip() == old
        and not re.fullmatch(titles._GENDER, paren[1].strip(), re.I)
        and titles._slogan_or_list(paren[1])
        and titles._names_ai_alone(old, paren[1])
    ):
        return True
    last = None
    for m in titles._SEPARATOR.finditer(new):
        if m.start() > 0:
            last = m
    if last is not None and new[: last.start()].rstrip() == old:
        piece = new[last.end() :]
        if titles._slogan_or_list(piece) and titles._names_ai_alone(old, piece):
            return True
    return False


def retrack(conn: sqlite3.Connection, feeds: list[dict], fetch=None) -> list[str]:
    """Do the repair on `conn` and commit it. Returns the lines to print. `fetch` reads one
    board feed (default: the real one)."""
    fetch = fetch or registry.fetch
    out: list[str] = []
    jobs = conn.execute(
        "SELECT id, company, title, family FROM job WHERE family = ? AND duplicate_of IS NULL"
        " ORDER BY id",
        (ingest.NOT_AI_FAMILY,),
    ).fetchall()
    by_feed: dict[str, tuple[dict, list]] = {}
    unreadable = 0
    for j in jobs:
        sightings = conn.execute(
            f"SELECT source, source_job_id, url FROM job_source WHERE job_id = ?"
            f" AND source IN ({','.join('?' * len(BOARDS))}) AND source_job_id IS NOT NULL",
            (j["id"], *BOARDS),
        ).fetchall()
        feed = None
        for source in dict.fromkeys(s["source"] for s in sightings):
            urls = [s["url"] for s in sightings if s["source"] == source]
            feed = _hir621._feed_for(feeds, source, j["company"], urls)
            if feed is not None:
                break
        if feed is None:
            unreadable += 1
            continue
        ids = {s["source_job_id"] for s in sightings if s["source"] == feed["type"]}
        by_feed.setdefault(f"{feed['type']}:{feed['token']}", (feed, []))[1].append((j, ids))

    changed = 0
    for label, (feed, group) in by_feed.items():
        try:
            postings = fetch(feed)
        except Exception as e:  # one bad board must not stop the rest
            out.append(f"{label}: fetch failed ({type(e).__name__}), {len(group)} jobs left alone")
            continue
        listed = {p.source_job_id: p for p in postings if p.source_job_id}
        for j, ids in group:
            head = f"job {j['id']} {j['company']} · {j['title']!r}"
            found = [listed[i] for i in sorted(ids) if i in listed]
            if not found:
                continue  # no longer listed: nothing to read the full title from
            p = found[0]
            text = clean_posting_text(p.description_text)
            new = titles.stored_title(p.location_raw, p.title, text, j["company"], [p.url])
            old = j["title"] or ""
            if not new or new == old:
                continue
            family = ingest.stored_family(conn, j["id"], new, j["company"])
            if family == j["family"]:
                continue
            if not _added_ai_piece(old, new):
                out.append(
                    f"{head}: the board's title tidies to {new!r} ({family}), which is not the"
                    " stored title with an AI piece added after a separator; left alone"
                )
                continue
            with conn:
                conn.execute(
                    "UPDATE job SET title = ?, title_key = ?, family = ? WHERE id = ?",
                    (new, dedup.title_key(new), family, j["id"]),
                )
            changed += 1
            out.append(f"{head} → {new!r}: {j['family']} → {family}")
    conn.commit()
    out.append(
        f"{changed} jobs moved off software engineer; {unreadable} software-engineer jobs have"
        " no board sighting this can re-read"
    )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args()
    live = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(live)
    if args.apply:
        conn = live
    else:  # the whole run on an in-memory copy: nothing reaches the database
        conn = db.connect(":memory:")
        live.backup(conn)
    feeds = [
        f
        for f in json.loads(FEEDS.read_text())["feeds"]
        if f.get("enabled", True) and f["type"] in BOARDS
    ]
    prefix = "" if args.apply else "[dry run] "
    for line in retrack(conn, feeds):
        print(prefix + line)


if __name__ == "__main__":
    main()
