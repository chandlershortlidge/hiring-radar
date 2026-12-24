"""One-off: take `Remote (EU)` off stored jobs whose title or location names a non-EU country (HIR-455).

Job 1826, FullStack's "Senior Forward Deployed AI Engineer - LLMs & RAG - Remote - USA",
was stored under Remote (EU): an aggregator filed it under a German town and flagged it
remote, and the location rule read that as "remote, Germany". `geo.is_remote_eu` now lets
such a title outrank the location, so new postings like it are not collected. This script
finds the ones stored before the fix.

Does: list every stored job that has a `Remote (EU)` place which today's rule
(`geo.places_of` on the stored location, title and text) would not give it, and whose
title ties it to a non-EU country (`geo.title_restricts_to_non_eu`) or whose stored
location names one. With `--apply` it removes the `Remote (EU)` place from those jobs:
the `job_place` row goes, and `job.city` becomes the job's next place, or empty.

HIR-534 widened it to the jobs today's rule takes out for three more reasons: the
posting's own text ties it to a non-EU country (`geo.text_ties_to_non_eu`: a UK office to
attend, UK right to work, a US clearance, arbeitnow's "Find Jobs in United Kingdom" footer,
pay in pounds or francs with no mention of Europe); every sighting is on arbeitnow's UK or
Swiss site and the stored location is the "Remote (Germany)" the adapter used to write for
them; or the text names the job's own office in a tracked city ("our office in Berlin"),
which moves the job to that city instead of leaving it with no place. The run also prints
how many Remote (EU) jobs name the United Kingdom or pay in GBP, before and after.

HIR-511 needed no change here: a location in parts ("Remote; United States", "Canada |
Remote") is now placed outside Remote (EU) by `geo.places_of`, and names a non-EU country,
so those jobs are listed by their location like "Remote (US)".

HIR-589: a removal is now kept as a correction (`job_place_removed`, migration 036), so the
next sighting of the job does not put Remote (EU) back; before, every removal was undone
the next morning when one of the job's postings still read as EU-remote. `--ids 1323,1324`
takes the tag off the named jobs whatever today's rule says (why "hand"), for jobs a person
has read and found not open across the EU (an onsite Lisbon role, a German freelance
project); each is recorded the same way. A job named there that has no Remote (EU) place
gets the correction alone, so a later sighting cannot add it.

HIR-647: US ties count too (a 401(k), "W2 candidates", "Remote United States", a link on
JobLeads' US site, why "link"), and a job whose own "Location:" line, title, office
sentence or JobLeads US-site link names a tracked city moves to that city (why "named", only
when its stored location names no city; a job taken out for another reason gets that city
as well). Each sighting's link is read: the one on JobLeads' US site, else the first.
JobLeads' European sites name the town of the search, not of the job, so they are not read.

HIR-443: stored jobs whose posting text requires weekly office attendance
(`geo.required_office_time`) lose `Remote (EU)` from any board (why `OFFICE_DAYS`), including
multi-city / hybrid jobs merged from two sightings.

Does NOT delete a job, touch its skills, or call a model. A job left with no place is out
of every city and out of the remote view, but still counts when no place is chosen, as a
hand-added job with no place does; taking it out altogether means deleting it, which is
Chandler's call (AGENTS.md "What Chandler is asked", item 4).

Does NOT change a job found by its location alone when more than one posting was merged
into it: only the first posting's location is stored, so the `Remote (EU)` place may have
come from another sighting that really said so. Those are listed as "look" and left.

Does NOT decide whether it may run. Through the repair workflow (`.github/workflows/repair.yml`,
HIR-574) it may run at any count; by hand, more than 5 stored jobs is on Chandler's list
(AGENTS.md "What Chandler is asked", item 4). The default is a dry run that writes
nothing, which gives the count.

Safe to run twice: the second run finds nothing. To undo one job:
`DELETE FROM job_place_removed WHERE job_id = <id> AND place = 'Remote (EU)'`, then
`INSERT INTO job_place (job_id, place) VALUES (<id>, 'Remote (EU)')`, and set `job.city`
back to 'Remote (EU)' where the dry run showed it.

    uv run python scripts/untag_non_eu_remote.py            # dry run: the list and the count
    uv run python scripts/untag_non_eu_remote.py --apply
    uv run python scripts/untag_non_eu_remote.py --ids 3071,3047 --apply   # named jobs too
"""

import argparse
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402
from app.sources import arbeitnow  # noqa: E402

TITLE, LOCATION, TEXT, BOARD, OFFICE, HAND = "title", "location", "text", "board", "office", "hand"
LINK, NAMED = "link", "named"  # HIR-647
OFFICE_DAYS = "required office days (HIR-443)"


def _city_order(place: str) -> int:
    return list(geo.CITIES).index(place) if place in geo.CITIES else len(geo.CITIES)


def candidates(conn: sqlite3.Connection) -> list[dict]:
    """Pure read. Each dict carries `why` (TITLE, LOCATION, TEXT, BOARD, OFFICE or OFFICE_DAYS), `fix`
    (False for a "look" row this script leaves alone), `add` (the tracked city an OFFICE
    row moves to, else None) and `city_after` (what `job.city` becomes)."""
    rows = conn.execute(
        "SELECT j.id, j.company, j.title, j.city, j.location_raw, j.description_text, "
        "  (SELECT COUNT(*) FROM job_source s WHERE s.job_id = j.id) AS sightings "
        "FROM job j JOIN job_place p ON p.job_id = j.id AND p.place = ? ORDER BY j.id",
        (geo.REMOTE_EU,),
    ).fetchall()
    out: list[dict] = []
    for r in rows:
        urls = [
            x[0] for x in conn.execute("SELECT url FROM job_source WHERE job_id = ?", (r["id"],))
        ]
        # The sighting whose link says most about the place (JobLeads' US site, HIR-647),
        # else the first.
        link = next(
            (u for u in urls if geo.link_us(u)),
            urls[0] if urls else None,
        )
        today = geo.places_of(r["location_raw"], r["title"], r["description_text"], link)
        # The location arbeitnow's adapter wrote for an empty remote posting before it read
        # the site's country (HIR-534); a location the employer wrote is judged as before.
        on_non_eu_board = (
            r["location_raw"] == "Remote (Germany)"
            and bool(urls)
            and all(arbeitnow.non_eu_host(u) for u in urls)
            and not geo.worldwide_remote(r["title"], r["description_text"])
        )  # HIR-575
        if geo.REMOTE_EU in today and not on_non_eu_board:
            continue
        add = None
        if geo.title_restricts_to_non_eu(r["title"]):
            why = TITLE
        elif geo.text_ties_to_non_eu(r["title"], r["description_text"]):
            why = TEXT
        elif geo.required_office_time(r["description_text"]):
            why = OFFICE_DAYS  # HIR-443: required office attendance from any board
        elif on_non_eu_board:
            why = BOARD  # every sighting is on arbeitnow's UK or Swiss site (HIR-534)
        elif geo.link_us(link):
            why = LINK  # listed on JobLeads' US site (HIR-647)
        elif r["location_raw"] and geo._TITLE_NON_EU_COUNTRY.search(r["location_raw"]):
            why = LOCATION
        elif (
            today and today[0] in geo.CITIES and geo.office_city(r["description_text"]) == today[0]
        ):
            why = OFFICE  # "our office in Berlin": that city, not remote (HIR-534)
        elif (
            today
            and not geo.city_of(r["location_raw"])
            and today[0] in geo.named_cities(r["title"], r["description_text"], link)
        ):
            # Its own Location line, title or link names the city (HIR-647). Only when the stored
            # location names none: a job whose location is "Berlin" is Berlin by that, and its
            # Remote (EU) place from another sighting is not this cleanup's (job 998).
            why = NAMED
        else:
            continue  # placed differently today for some other reason: not this cleanup
        # The tracked city today's rule gives it instead (an office, a named city), if any.
        if today and today[0] in geo.CITIES and not geo.city_of(r["location_raw"]):
            add = today[0]
        others = [
            x[0]
            for x in conn.execute(
                "SELECT place FROM job_place WHERE job_id = ? AND place != ?",
                (r["id"], geo.REMOTE_EU),
            )
        ]
        others = sorted(set(others) | ({add} if add else set()), key=_city_order)
        city_after = r["city"] if r["city"] != geo.REMOTE_EU else (others[0] if others else None)
        # The title, the posting's own text and every sighting's link speak for every
        # sighting; a stored location is only the first sighting's.
        out.append(
            {
                "id": r["id"],
                "company": r["company"],
                "title": r["title"],
                "city": r["city"],
                "location_raw": r["location_raw"],
                "why": why,
                "add": add,
                "city_after": city_after,
                "fix": why != LOCATION or r["sightings"] <= 1,
            }
        )
    return out


def named(conn: sqlite3.Connection, ids: list[int], found: list[dict]) -> list[dict]:
    """Rows for the jobs a person named (`--ids`, HIR-589) that `candidates` did not already
    find: the tag comes off whatever today's rule says. A job with no Remote (EU) place is
    listed too, so its correction is recorded; an id with no job is skipped."""
    seen = {c["id"] for c in found}
    out: list[dict] = []
    for job_id in ids:
        r = conn.execute(
            "SELECT id, company, title, city, location_raw FROM job WHERE id = ?", (job_id,)
        ).fetchone()
        if r is None or job_id in seen:
            continue
        others = sorted(
            {
                x[0]
                for x in conn.execute(
                    "SELECT place FROM job_place WHERE job_id = ? AND place != ?",
                    (job_id, geo.REMOTE_EU),
                )
            },
            key=_city_order,
        )
        city_after = r["city"] if r["city"] != geo.REMOTE_EU else (others[0] if others else None)
        out.append(
            {
                "id": job_id,
                "company": r["company"],
                "title": r["title"],
                "city": r["city"],
                "location_raw": r["location_raw"],
                "why": HAND,
                "add": None,
                "city_after": city_after,
                "fix": True,
            }
        )
    return out


def untag(
    conn: sqlite3.Connection,
    commit: bool = False,
    ids: list[int] | None = None,
    when: str | None = None,
) -> dict:
    """Remove the Remote (EU) place from every fixable candidate and every job in `ids` (and
    give an OFFICE row its city), and record each removal in `job_place_removed` so a later
    sighting does not add it back (HIR-589); one transaction; with commit=False, roll back.
    Returns {"fixed": [...], "look": [...]}."""
    ids = ids or []
    found = candidates(conn)
    found += named(conn, ids, found)
    fixed = [c for c in found if c["fix"] or c["id"] in ids]
    when = when or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        for c in fixed:
            if c["add"]:
                conn.execute(
                    "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)",
                    (c["id"], c["add"]),
                )
            if c["city"] == geo.REMOTE_EU:
                conn.execute("UPDATE job SET city = ? WHERE id = ?", (c["city_after"], c["id"]))
            conn.execute(
                "DELETE FROM job_place WHERE job_id = ? AND place = ?", (c["id"], geo.REMOTE_EU)
            )
            conn.execute(
                "INSERT OR REPLACE INTO job_place_removed (job_id, place, removed_at, reason)"
                " VALUES (?, ?, ?, ?)",
                (c["id"], geo.REMOTE_EU, when, f"untag_non_eu_remote: {c['why']}"),
            )
    except Exception:
        conn.rollback()
        raise
    conn.commit() if commit else conn.rollback()
    return {"fixed": fixed, "look": [c for c in found if c not in fixed]}


def uk_gbp_counts(conn: sqlite3.Connection) -> dict:
    """How many jobs under Remote (EU) have text naming the United Kingdom, and pay in GBP:
    the two counts the data-quality trend tracks (HIR-490, HIR-534)."""
    texts = [
        r[0] or ""
        for r in conn.execute(
            "SELECT j.description_text FROM job j JOIN job_place p ON p.job_id = j.id AND p.place = ?",
            (geo.REMOTE_EU,),
        )
    ]
    return {
        "United Kingdom": sum("United Kingdom" in t for t in texts),
        "GBP": sum("GBP" in t or "£" in t for t in texts),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    ap.add_argument(
        "--ids", default="", help="comma-separated job ids to take out of Remote (EU) as well"
    )
    args = ap.parse_args()
    ids = [int(x) for x in args.ids.split(",") if x.strip()]
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    print(
        f"Remote (EU) jobs whose text names the United Kingdom / pays in GBP, before: {uk_gbp_counts(conn)}"
    )
    result = untag(conn, commit=args.apply, ids=ids)
    if args.apply:
        after = uk_gbp_counts(conn)
    else:  # measured on an in-memory copy, so the dry run still writes nothing
        copy = db.connect(":memory:")
        conn.backup(copy)
        untag(copy, commit=True, ids=ids)
        after = uk_gbp_counts(copy)
    print(f"... after{'' if args.apply else ' (dry run: what it would leave)'}: {after}")
    verb = "untagged" if args.apply else "would untag"
    for c in result["fixed"]:
        print(
            f"{verb} job {c['id']} (by {c['why']}): {c['company']!r} — {c['title']!r} "
            f"[{c['location_raw']!r}; city {c['city']!r} -> {c['city_after']!r}]"
        )
    for c in result["look"]:
        print(
            f"LOOK job {c['id']} (left alone, merged from several postings): {c['company']!r} — "
            f"{c['title']!r} [{c['location_raw']!r}]"
        )
    print(f"{verb}: {len(result['fixed'])} job(s); left for a look: {len(result['look'])}")


if __name__ == "__main__":
    main()
