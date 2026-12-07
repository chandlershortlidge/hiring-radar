"""One-off (HIR-686): give stored jobs only the places their posting supports.

Two shapes, the ones `geo.places_of` and the JSearch adapter now handle for new postings:

1. Search town. A job found only on JobLeads' European sites or Jooble, which may file a
   job under the town of the search that found it (`geo.search_town_link`). A city in its
   location that its title and text never name is taken off when the text places the job
   in the whole country or in another named place, or (HIR-650) gives its own remote
   "Location:" line or remote title. It stays when the listing's own title, in the board's
   link, names it (Microsoft, job 711: "…-AI-for-Science-Berlin"). A tracked city the text
   names as the job's own office is put in its place (StellDirVor, job 933: "option to work
   from our Munich office" -> Munich, not Berlin). A posting that names no place at all
   keeps the board's town (AVIV Group's Berlin role, job 376).
2. "Anywhere". A job found only through JSearch whose whole stored location is "Anywhere",
   which JSearch writes for a posting it does not mark remote. Remote (EU) is taken off
   when the title and text alone do not make it EU-remote (Payward, job 3460).

Only jobs the public can see are changed: a hidden job cannot be checked against its
posting through the public tools, so it is left as it is (fix round 1: 1736, 3227, 3451).

Every change line in the dry run ends with a quote of at most 15 words from the posting
(or its title or link) that the change rests on, so each can be checked from the log.

Left alone on purpose (the ticket named them; checked on the posting and its stored
location, 7 Dec): 3440 and 203 (the federal job board's own work-place field names Berlin),
3441 and 3446 (the employer's own Indeed listing in that city), 3447 (a Germany-wide role,
waiting on HIR-498), 3425 and 3427 (Taktile's Berlin/London posting is merged into each
job: the places are real), 3459 (two boards list it in London), 3444 (Experteer's own
location). None of them is of either shape above, so the selection never reaches them.

Does, in one transaction: adds the office city (skipped when that place was taken off the
job on purpose before), then takes each wrong place off through the reviewed routine of
`fix_places_2026_12_06.py` (`fix`), which records it as removed so a later sighting does
not add it back (HIR-589) and moves `job.city` to the job's next place, or empty.

Does NOT add Remote (EU), remove a job, touch its skills, or call a model. A job left with
no place drops out of every city and the remote view; it stays stored.

Undo, per job: take its row for that place out of the removed-places table, put the place
back in its places, set its city back; take off any place this script added. The dry run
lists every change.

    uv run python scripts/fix_places_hir686.py            # dry run
    uv run python scripts/fix_places_hir686.py --apply
"""

import argparse
import importlib.util
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402
from app.queries import is_public  # noqa: E402
from app.sources.jsearch import is_anywhere  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "fix_places_2026_12_06", Path(__file__).resolve().parent / "fix_places_2026_12_06.py"
)
_base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_base)

QUOTE_WORDS = 15


def _quote(text: str, start: int, end: int) -> str:
    """At most QUOTE_WORDS words of `text` from four words before text[start:], in quotes."""
    words = [m for m in re.finditer(r"\S+", text)]
    first = next((i for i, m in enumerate(words) if m.end() > start), len(words))
    shown = words[max(0, first - 4) : max(0, first - 4) + QUOTE_WORDS]
    return '"' + " ".join(m.group(0) for m in shown).replace('"', "'") + '"'


def evidence(title: str | None, text: str | None, url: str | None) -> str:
    """The posting's own words a search-town change rests on, as a short quote."""
    text = text or ""
    for rx in (geo._OUR_CITY_OFFICE, geo._PLACED_ELSEWHERE, geo._LOCATION_LINE):
        m = rx.search(text)
        if m and (rx is not geo._OUR_CITY_OFFICE or geo._cities_in(m.group(1))):
            return _quote(text, m.start(), m.end())
    return "title: " + _quote(title or "", 0, 0)


def changes(conn) -> list[tuple[int, list[str], list[str], str]]:
    """(job id, places to take off, places to add, evidence) for every public stored job of
    either shape, in job id order."""
    out = []
    for r in conn.execute(
        "SELECT id, title, location_raw, description_text FROM job"
        " WHERE duplicate_of IS NULL ORDER BY id"
    ):
        sources = conn.execute(
            "SELECT source, url FROM job_source WHERE job_id = ?", (r["id"],)
        ).fetchall()
        if not sources or not is_public(conn, r["id"]):
            continue
        places = {
            x[0] for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (r["id"],))
        }
        title, text, loc = r["title"], r["description_text"], r["location_raw"]
        urls = [s["url"] for s in sources]
        takes: list[str] = []
        adds: list[str] = []
        why = ""
        if all(geo.search_town_link(u) for u in urls):
            today = geo.places_of(loc, title, text, urls[0])
            takes = [c for c in geo._cities_in(loc) if c in places and c not in today]
            if takes:
                adds = [c for c in today if c in geo.CITIES and c not in places]
                why = f"search town on {re.sub(r'[?#].*', '', urls[0])[:60]}; " + evidence(
                    title, text, urls[0]
                )
        if is_anywhere(loc) and all(s["source"] == "jsearch" for s in sources):
            if geo.REMOTE_EU in places and geo.REMOTE_EU not in geo.places_of(
                None, title, text, urls[0]
            ):
                takes.append(geo.REMOTE_EU)
                why = "location 'Anywhere', not marked remote; title: " + _quote(title or "", 0, 0)
        if takes:
            out.append((r["id"], takes, adds, why))
    return out


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    found = changes(conn)
    lines = []
    for job_id, _, adds, why in found:
        for place in adds:
            if conn.execute(
                "SELECT 1 FROM job_place_removed WHERE job_id = ? AND place = ?", (job_id, place)
            ).fetchone():
                lines.append(f"job {job_id}: {place!r} was removed on purpose before, not added")
                continue
            conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place))
            lines.append(f"job {job_id}: added {place!r} — {why}")
    _base.FIXES = [
        (job_id, place, f"HIR-686 {why}") for job_id, takes, _, why in found for place in takes
    ]
    why_of = {job_id: why for job_id, _, _, why in found}
    # `fix` commits or rolls back the whole transaction, the additions above included.
    for line in _base.fix(conn, commit=commit):
        job_id = int(re.match(r"job (\d+)", line).group(1))
        lines.append(f"{line} — {why_of[job_id]}")
    n_off = sum(len(t) for _, t, _, _ in found)
    n_on = sum(len(a) for _, _, a, _ in found)
    lines.append(f"{len(found)} jobs, {n_off} places taken off, {n_on} added")
    return lines


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args()
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    for line in fix(conn, commit=args.apply):
        print(("" if args.apply else "[dry run] ") + line)


if __name__ == "__main__":
    main()
