"""One-off (HIR-817): split a recruiter's different jobs that share a title back apart.

Before HIR-817, two postings with the same title under one name were one job, whatever
their texts said. That is right for an employer and wrong for a recruiter that posts for many
employers on its own board: Clera's board lists different employers' jobs as "Founding AI
Engineer", and job 432 (a San Francisco job about construction documents) also held the
Berlin job about software for tradespeople, so it showed under Berlin. Ingest no longer does
this (`employer.posts_for_many`); this repairs the jobs already stored.

Does, for every stored job under a name that posts for many employers (a recruiter's board,
a "via <recruiter>" mark, "Unnamed client") holding two or more sightings from one board
(Greenhouse, Lever, Ashby, JOIN):
  1. fetches that board once, now (found from config/feeds.json by the company's name, or by
     the board's token in a sighting's link, as scripts/split_folded_roles_hir621.py does);
  2. keeps on the job each sighting whose posting today reads as the job's own stored text
     (`dedup.is_same_posting` with the title alone not counting, the posting's title tidied
     as ingest stores it, HIR-964), and moves every other
     listed sighting off it: the posting is stored again through `ingest.ingest_one`
     (`move_from`), so it becomes its own job, or joins the job it really is a copy of (the
     Berlin posting may join handly's job 1002, its employer's own posting). The sighting
     row itself is moved, so it keeps the date it was first seen; the job it lands on is
     given that date too when it is earlier;
  3. takes off the old job the places only moved sightings named, through the reviewed
     place routine (scripts/fix_places_2026_12_06.py: the place is recorded as taken off, so
     a later sighting does not add it back, and `job.city` moves to the job's next place).
     Never a place the job's own stored posting or a sighting it keeps names. A job keeping
     a sighting this run could not read (closed, or from another source) keeps its places;
     the line says so.

Left alone: a job none of whose listed sightings reads as its own text (nothing says which
posting the job is), a sighting the board no longer lists, a board that fails to fetch, and
a posting today's rules would not store (it stays where it is; the line says so).

Does NOT delete a job or a sighting, touch a job's skills, or call a model. A new job is read
by the model at the next poll, like any new posting.

Dry run (the default) does everything on an in-memory copy and prints it; --apply writes.

Undo, per moved sighting: `UPDATE job_source SET job_id = <old> WHERE source = ? AND
source_job_id = ?`, and per place taken off, the undo in scripts/fix_places_2026_12_06.py.
A new job left with no sighting is then empty and can be retired.

    uv run python scripts/split_recruiter_titles_hir817.py            # dry run
    uv run python scripts/split_recruiter_titles_hir817.py --apply
"""

import argparse
import importlib.util
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup, employer, geo, ingest, titles  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.sources import registry  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FEEDS = ROOT / "config" / "feeds.json"
BOARDS = tuple(s.name for s in registry.SOURCES if s.kind == "board")


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_hir621 = _load("split_folded_roles_hir621")  # finds a job's board feed
_places = _load("fix_places_2026_12_06")  # the reviewed routine that takes a place off


def _named(p) -> set[str]:
    return set(geo.places_of(p.location_raw, p.title, p.description_text, p.url))


def split(
    conn: sqlite3.Connection, feeds: list[dict], fetch=None, when: str | None = None
) -> list[str]:
    """Do the repair on `conn` and commit it. Returns the lines to print. `fetch` reads one
    board feed (default: the real one)."""
    fetch = fetch or registry.fetch
    out: list[str] = []
    when = when or ingest.now_iso()
    groups = [
        g
        for g in conn.execute(
            "SELECT j.id, j.company, j.title, j.city, j.location_raw, j.description_text, s.source"
            " FROM job_source s JOIN job j ON j.id = s.job_id"
            f" WHERE s.source IN ({','.join('?' * len(BOARDS))}) AND j.duplicate_of IS NULL"
            " GROUP BY j.id, s.source HAVING COUNT(*) > 1 ORDER BY j.id",
            BOARDS,
        ).fetchall()
        if employer.posts_for_many(g["company"])
    ]
    by_feed: dict[str, tuple[dict, list]] = {}
    for g in groups:
        urls = [
            r[0]
            for r in conn.execute(
                "SELECT url FROM job_source WHERE job_id = ? AND source = ?", (g["id"], g["source"])
            )
        ]
        feed = _hir621._feed_for(feeds, g["source"], g["company"], urls)
        if feed is None:
            out.append(
                f"job {g['id']} {g['company']} · {g['title']}: no board feed found, left alone"
            )
            continue
        by_feed.setdefault(f"{feed['type']}:{feed['token']}", (feed, []))[1].append(g)

    fixes: list[tuple[int, str, str]] = []
    moved = 0
    for label, (feed, jobs) in by_feed.items():
        try:
            postings = fetch(feed)
        except Exception as e:  # one bad board must not stop the rest
            out.append(f"{label}: fetch failed ({type(e).__name__}), {len(jobs)} jobs left alone")
            continue
        listed = {p.source_job_id: p for p in postings if p.source_job_id}
        fetched_ids = frozenset(listed)
        for g in jobs:
            head = f"job {g['id']} {g['company']} · {g['title']}"
            own_text = clean_posting_text(g["description_text"] or "")
            sightings = conn.execute(
                "SELECT source, source_job_id, first_seen FROM job_source WHERE job_id = ?",
                (g["id"],),
            ).fetchall()
            here = [
                s for s in sightings if s["source"] == g["source"] and s["source_job_id"] in listed
            ]

            def compared(s):
                p = listed[s["source_job_id"]]
                text = clean_posting_text(p.description_text)
                # Compare titles as stored: the board's "Founding AI Engineer - Munich" is
                # stored as "Founding AI Engineer", so the raw one reads as another role
                # (HIR-964).
                title = titles.stored_title(
                    p.location_raw, p.title, p.description_text, g["company"], [p.url]
                )
                return title or "", text

            def is_own(s):
                title, text = compared(s)
                # The bar ingest uses on a recruiter's own board (HIR-965): a job posted
                # again there comes back reworded, so under the exact same title a lower
                # text match is still the job's own posting (HIR-1067).
                return dedup.is_same_posting(
                    g["title"] or "",
                    own_text,
                    title,
                    text,
                    title_alone=False,
                    same_title_threshold=board,
                )

            def readings(ss):
                return ", ".join(
                    f"{s['source_job_id'][:8]} ({listed[s['source_job_id']].location_raw or '?'})"
                    f" {dedup.similarity(own_text, compared(s)[1]):.2f}"
                    for s in ss
                )

            board = (
                dedup.RECRUITER_SAME_TITLE if employer.is_recruiter_board(g["company"]) else None
            )
            mine = [s for s in here if is_own(s)]
            others = [s for s in here if s not in mine]
            if not others:
                continue
            if not mine:
                out.append(
                    f"{head}: none of its {len(here)} listed postings reads as its own text"
                    f" (text match with each: {readings(here)}); left alone"
                )
                continue
            taken = []
            for s in others:
                p = listed[s["source_job_id"]]
                res = ingest.ingest_one(conn, p, when, fetched_ids=fetched_ids, move_from=g["id"])
                if res.job_id is not None and res.job_id != g["id"]:
                    with conn:
                        conn.execute(
                            "UPDATE job SET first_seen = min(first_seen, ?) WHERE id = ?",
                            (s["first_seen"], res.job_id),
                        )
                    moved += 1
                    taken.append(p)
                    where = f"job {res.job_id} ({res.kind})"
                else:
                    where = f"left on this job (today's rules would not store it: {res.kind})"
                out.append(
                    f"{head}: {s['source']} {s['source_job_id']} {p.title!r}"
                    f" ({p.location_raw or 'no location'}) → {where}"
                )
            if not taken:
                continue
            kept = conn.execute(
                "SELECT source, source_job_id FROM job_source WHERE job_id = ?", (g["id"],)
            ).fetchall()
            unread = [
                k for k in kept if k["source"] != g["source"] or k["source_job_id"] not in listed
            ]
            if unread:
                names = ", ".join(f"{k['source']} {k['source_job_id']}" for k in unread)
                out.append(
                    f"{head}: places left as they are (a sighting it keeps could not be read"
                    f" now: {names})"
                )
                continue
            keep = set(geo.places_of(g["location_raw"], g["title"], g["description_text"], None))
            for k in kept:
                keep |= _named(listed[k["source_job_id"]])
            drop = set().union(*(_named(p) for p in taken)) - keep
            have = {
                r[0]
                for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (g["id"],))
            }
            fixes += [
                (g["id"], place, "HIR-817: only a different job moved off it named this place")
                for place in sorted(drop & have)
            ]
    conn.commit()
    _places.FIXES = fixes
    out += _places.fix(conn, commit=True, when=when)
    out.append(f"{moved} sightings moved to their own job, {len(fixes)} places taken off")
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
    for line in split(conn, feeds):
        print(prefix + line)


if __name__ == "__main__":
    main()
