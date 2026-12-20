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
  3. takes off the old job every place its own posting does not name, through the reviewed
     place routine (scripts/fix_places_2026_12_06.py: the place is recorded as taken off, so
     a later sighting does not add it back, and `job.city` moves to the job's next place).
     Never a place the job's own stored posting or a listed posting it keeps names.

HIR-1213, from Clera's real texts (printed by scripts/show_recruiter_texts_hir1179.py):
  * Runs on jobs 432 and 2020 only (`JOBS`, or `--job`): the two jobs the ticket fixes.
  * A posting that is not the job's own but is not plainly another job either (its text
    reads `PLAINLY_OTHER` or more alike) stays on the job. Clera's reworded repost of job
    432's San Francisco role reads 0.217, under the recruiter bar of 0.3; moving it made it
    a second entry for one role. Where the bar belongs is its own question, not this repair's.
  * A job whose own posting is no longer listed (job 2020) is still split: its stored text
    says what the job is, and a posting reading under `PLAINLY_OTHER` against it is another
    job. A job with no stored text is left alone.
  * The job keeps exactly the places its own stored posting, or a listed posting it keeps,
    names. A sighting on another site (Indeed, startup.jobs) or a closed one no longer
    holds a place: job 432's San Jose came from neither of its two San Francisco postings.

Left alone: a job with no stored text, a sighting the board no longer lists, a board that
fails to fetch, and a posting today's rules would not store (it stays where it is; the line
says so).

Does NOT delete a job or a sighting, touch a job's skills, or call a model. A new job is read
by the model at the next poll, like any new posting.

Dry run (the default) does everything on an in-memory copy and prints it; --apply writes.

Undo, per moved sighting: `UPDATE job_source SET job_id = <old> WHERE source = ? AND
source_job_id = ?`, and per place taken off, the undo in scripts/fix_places_2026_12_06.py.
A new job left with no sighting is then empty and can be retired.

    uv run python scripts/split_recruiter_titles_hir817.py            # dry run, 432 and 2020
    uv run python scripts/split_recruiter_titles_hir817.py --apply
    uv run python scripts/split_recruiter_titles_hir817.py --job 432  # one job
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
# The jobs this repair is for (HIR-1213); the ticket leaves Clera's other jobs alone.
JOBS = (432, 2020)
# Under this text match a posting is plainly another job: on Clera's board on 19 Dec 2026
# its different jobs under one title read 0.01 to 0.04, and every pair reading 0.1 or more
# was one role reworded when a person read both (HIR-1213).
PLAINLY_OTHER = 0.1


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
    conn: sqlite3.Connection,
    feeds: list[dict],
    fetch=None,
    when: str | None = None,
    jobs: tuple[int, ...] | None = None,
) -> list[str]:
    """Do the repair on `conn` and commit it. Returns the lines to print. `fetch` reads one
    board feed (default: the real one). `jobs`: only these job ids (None: every one)."""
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
        if employer.posts_for_many(g["company"]) and (jobs is None or g["id"] in jobs)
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
            if not own_text.strip():
                out.append(f"{head}: no stored text says which posting it is; left alone")
                continue
            mine = [s for s in here if is_own(s)]
            unsure = [
                s
                for s in here
                if s not in mine and dedup.similarity(own_text, compared(s)[1]) >= PLAINLY_OTHER
            ]
            others = [s for s in here if s not in mine and s not in unsure]
            if not others:
                continue
            if unsure:
                out.append(f"{head}: kept on it, not plainly another job: {readings(unsure)}")
            if not mine and not unsure:
                out.append(
                    f"{head}: its own posting is no longer listed; its stored text decides"
                    f" (text match with each listed posting: {readings(here)})"
                )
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
            # The job's own posting, and the listed postings it keeps, say where it is
            # (HIR-1213): a copy on another site or a closed sighting does not add a place.
            keep = set(geo.places_of(g["location_raw"], g["title"], g["description_text"], None))
            for s in mine + unsure:
                keep |= _named(listed[s["source_job_id"]])
            have = {
                r[0]
                for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (g["id"],))
            }
            fixes += [
                (g["id"], place, "HIR-1213: the job's own posting does not name this place")
                for place in sorted(have - keep)
            ]
    conn.commit()
    _places.FIXES = fixes
    out += _places.fix(conn, commit=True, when=when)
    out.append(f"{moved} sightings moved to their own job, {len(fixes)} places taken off")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    ap.add_argument("--job", type=int, action="append", help="a job id (default: 432 and 2020)")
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
    for line in split(conn, feeds, jobs=tuple(args.job or JOBS)):
        print(prefix + line)


if __name__ == "__main__":
    main()
