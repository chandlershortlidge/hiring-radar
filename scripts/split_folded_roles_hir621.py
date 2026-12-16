"""One-off (HIR-621): split other roles back out of the jobs they were folded into.

Before HIR-718, a posting from an employer's own board could be filed as one more sighting
of a different role at that employer when the two texts were alike. Databricks' "Forward
Deployed Engineer - Emerging Enterprise & DNB" ended up holding 34 Databricks postings,
among them "Staff Forward Deployed Engineer"; Cohere, Taktile and Mistral had the same.
Ingest no longer does this; this repairs the jobs already stored.

Does, for every job holding two or more sightings from one employer board (Greenhouse,
Lever, Ashby, JOIN):
  1. fetches that board once, now (the board is found from config/feeds.json by the
     company's name, or by the board's token in a sighting's link);
  2. splits a sighting out of the job when the board lists it right now under a title that
     differs from the job's, while the job's own posting (the job's title) is listed beside
     it: the same test ingest applies to a new posting since HIR-718. The sighting row is
     taken off the job and the posting is stored again through `ingest.ingest_one`, so it
     becomes its own job (or joins a stored job with the same title: another split-out
     copy of the same role, one per city; never a job with another title, HIR-878),
     or is passed over when today's title and place rules would not take it. The new job
     keeps the date the sighting was first seen;
  3. takes off the job the places that only split-out sightings named, never `job.city`
     and never a place a sighting the job keeps names. A job with a sighting this run could
     not read (closed, or from another source) keeps its places; the line says so.
Also prints every job with more than 5 sightings from one board (the ticket's survey).

Left alone: a sighting the board no longer lists (nothing says which role it was), a job
whose own posting is not listed (nothing to compare with), a board that fails to fetch.

Does NOT delete a job, touch a job's skills, or call a model. The new jobs are read by the
model at the next poll, like any new posting.

Dry run (the default) does everything on an in-memory copy and prints it; --apply writes.

Undo, per split-out sighting: point its `job_source` row back at the old job
(`UPDATE job_source SET job_id = <old> WHERE source = ? AND source_job_id = ?`) and put
back the old job's places the dry run lists as taken off; the new job is then empty and
can be retired.

    uv run python scripts/split_folded_roles_hir621.py            # dry run
    uv run python scripts/split_folded_roles_hir621.py --apply
"""

import argparse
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
SURVEY_OVER = 5


def survey(conn: sqlite3.Connection) -> list[str]:
    """Every job with more than SURVEY_OVER sightings from one board source."""
    rows = conn.execute(
        "SELECT j.id, j.company, j.title, s.source, COUNT(*) AS n FROM job_source s"
        " JOIN job j ON j.id = s.job_id"
        f" WHERE s.source IN ({','.join('?' * len(BOARDS))}) AND j.duplicate_of IS NULL"
        " GROUP BY j.id, s.source HAVING n > ? ORDER BY n DESC, j.id",
        (*BOARDS, SURVEY_OVER),
    ).fetchall()
    return [
        f"job {r['id']} {r['company']} · {r['title']}: {r['n']} {r['source']} sightings"
        for r in rows
    ]


def _feed_for(feeds: list[dict], source: str, company: str | None, urls: list[str]) -> dict | None:
    """The board feed a job's sightings came from: same board system, and the company's
    name or the board's token in one of the links."""
    key = employer.name_key(company)
    for f in feeds:
        if f["type"] != source or not f.get("token"):
            continue
        tok = f["token"].lower()
        if key and key in {employer.name_key(f.get("company")), employer.name_key(f["token"])}:
            return f
        if any(f"/{tok}/" in (u or "").lower() for u in urls):
            return f
    return None


def _key(p, company: str | None) -> str:
    text = clean_posting_text(p.description_text)
    return dedup.title_key(titles.stored_title(p.location_raw, p.title, text, company) or "")


def split(conn: sqlite3.Connection, feeds: list[dict], fetch=registry.fetch) -> list[str]:
    """Do the repair on `conn` and commit it. Returns the lines to print."""
    out: list[str] = []
    groups = conn.execute(
        "SELECT j.id, j.company, j.title, j.city, s.source FROM job_source s"
        " JOIN job j ON j.id = s.job_id"
        f" WHERE s.source IN ({','.join('?' * len(BOARDS))}) AND j.duplicate_of IS NULL"
        " GROUP BY j.id, s.source HAVING COUNT(*) > 1 ORDER BY j.id",
        BOARDS,
    ).fetchall()
    by_feed: dict[str, tuple[dict, list]] = {}
    for g in groups:
        urls = [
            r[0]
            for r in conn.execute(
                "SELECT url FROM job_source WHERE job_id = ? AND source = ?", (g["id"], g["source"])
            )
        ]
        feed = _feed_for(feeds, g["source"], g["company"], urls)
        if feed is None:
            out.append(
                f"job {g['id']} {g['company']} · {g['title']}: no board feed found, left alone"
            )
            continue
        label = f"{feed['type']}:{feed['token']}"
        by_feed.setdefault(label, (feed, []))[1].append(g)

    when = ingest.now_iso()
    split_count = 0
    for label, (feed, jobs) in by_feed.items():
        try:
            postings = fetch(feed)
        except Exception as e:  # one bad board must not stop the rest
            out.append(f"{label}: fetch failed ({type(e).__name__}), {len(jobs)} jobs left alone")
            continue
        listed = {p.source_job_id: p for p in postings if p.source_job_id}
        for g in jobs:
            own = dedup.title_key(g["title"] or "")
            sightings = conn.execute(
                "SELECT source, source_job_id, first_seen FROM job_source WHERE job_id = ?",
                (g["id"],),
            ).fetchall()
            here = [
                s for s in sightings if s["source"] == g["source"] and s["source_job_id"] in listed
            ]
            mine = [s for s in here if _key(listed[s["source_job_id"]], g["company"]) == own]
            others = [s for s in here if s not in mine]
            if not others:
                continue
            head = f"job {g['id']} {g['company']} · {g['title']}"
            if not mine:
                out.append(
                    f"{head}: its own posting is not listed on {label}; {len(others)} left alone"
                )
                continue
            taken = []
            for s in others:
                p = listed[s["source_job_id"]]
                with conn:
                    conn.execute(
                        "DELETE FROM job_source WHERE source = ? AND source_job_id = ?",
                        (s["source"], s["source_job_id"]),
                    )
                # Only into a job of the same title (HIR-878): a closed job, or one known
                # only from a search service, is not protected by the side-by-side test,
                # and a similar one took the split-out role as a "repost". No fetched_ids,
                # so joining a same-titled job is not counted as a repost: the role was
                # listed all along, folded into the wrong job.
                res = ingest.ingest_one(conn, p, when, same_title_only=True)
                if res.job_id is not None and res.job_id != g["id"]:
                    with conn:
                        conn.execute(
                            "UPDATE job_source SET first_seen = min(first_seen, ?)"
                            " WHERE source = ? AND source_job_id = ?",
                            (s["first_seen"], s["source"], s["source_job_id"]),
                        )
                        conn.execute(
                            "UPDATE job SET first_seen = min(first_seen, ?) WHERE id = ?",
                            (s["first_seen"], res.job_id),
                        )
                    to = conn.execute("SELECT title FROM job WHERE id = ?", (res.job_id,))
                    where = f"job {res.job_id} {to.fetchone()['title']!r} ({res.kind})"
                elif res.job_id == g["id"]:
                    where = "back on this job (today's rules keep it here)"
                else:
                    where = f"not stored ({res.kind})"
                if res.job_id != g["id"]:
                    split_count += 1
                    taken.append(p)
                out.append(
                    f"{head}: split out {s['source']} {s['source_job_id']} {p.title!r} → {where}"
                )
            out.extend(_trim_places(conn, g, taken, listed))
    out.append(f"{split_count} sightings split out")
    return out


def _trim_places(conn, g, taken, listed) -> list[str]:
    """Take off job g the places only split-out postings named (see the module docstring)."""
    if not taken:
        return []
    head = f"job {g['id']} {g['company']} · {g['title']}"
    kept = conn.execute(
        "SELECT source, source_job_id FROM job_source WHERE job_id = ?", (g["id"],)
    ).fetchall()
    if any(k["source"] != g["source"] or k["source_job_id"] not in listed for k in kept):
        return [f"{head}: places left as they are (a sighting it keeps could not be read now)"]

    def named(p):
        return set(geo.places_of(p.location_raw, p.title, p.description_text, p.url))

    keep = {g["city"]} if g["city"] else set()
    for k in kept:
        keep |= named(listed[k["source_job_id"]])
    drop = set().union(*(named(p) for p in taken)) - keep
    have = {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (g["id"],))}
    lines = []
    with conn:
        for place in sorted(drop & have):
            conn.execute("DELETE FROM job_place WHERE job_id = ? AND place = ?", (g["id"], place))
            lines.append(f"{head}: place {place} taken off (only a split-out role named it)")
    return lines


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
    feeds = [f for f in json.loads(FEEDS.read_text())["feeds"] if f.get("enabled", True)]
    prefix = "" if args.apply else "[dry run] "
    print(f"{prefix}Jobs with more than {SURVEY_OVER} sightings from one board, before:")
    for line in survey(conn) or ["none"]:
        print(f"{prefix}  {line}")
    for line in split(conn, [f for f in feeds if f["type"] in BOARDS]):
        print(prefix + line)
    print(f"{prefix}Jobs with more than {SURVEY_OVER} sightings from one board, after:")
    for line in survey(conn) or ["none"]:
        print(f"{prefix}  {line}")


if __name__ == "__main__":
    main()
