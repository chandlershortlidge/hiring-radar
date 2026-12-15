"""One-off (HIR-700): take off stored jobs the places their posting does not support.

Two shapes, the ones the JSearch adapter and `geo` now handle for new postings:

1. A European city from a search. A job found only through JSearch (Google for Jobs, which
   shows the town of the search for a copy on another board) keeps a tracked European city
   only when its title, its text (not a company's list of offices) or the listing's own
   link names it (`geo.unnamed_cities`). GP Triage's Birmingham role, job 3581, was
   Frankfurt from learn4good's link; Papaya Global's Israel role, 3593, London; PwC, ista,
   Reply and ML6 (3576, 3577, 3578, 3600) name no city at all; MaibornWolff, 3441, has two
   Indeed listings, Berlin and Hamburg, and names neither. A US city is taken off only when
   the posting is tied to the UK and never names it (Nominal, 2832: "- UK", pay in pounds,
   Los Angeles from another sighting); see `geo.search_town_cities`.

   Fix round 1 (the first dry run, 178 jobs, was not applied): a city counts as named in
   more ways. A list of cities offered to the hire ("3 days in office (Mannheim, Berlin or
   Munich)", pplwise 84/88; "based in Munich, Berlin, or Dublin", Personio 1028) is not a
   company's office list: that needs wording about where the company is ("weltweit",
   "with offices in"). Glued words ("(m/w/d)BerlinVollzeit", 261; "ApplicationsLocation:
   London", 1185), the adjective ("Berliner Office", 362), a district ("Shoreditch", 1912;
   "Marylebone", 2733; "Keizersgracht", 3236), the city's transport ("BVG", 188) and the
   employer's name ("Universitätsmedizin Berlin", 3225; "Development Centre (London)",
   3592) all count.
   Round 2 (12 Dec 2026): XING's link starts with the board's location field, so it no
   longer counts as the posting naming its town ("xing.com/jobs/hamburg-…" with "Ort:
   Bundesweit" in the text, job 3906). Running this script again takes such towns off.
2. Remote (EU) on a US-only job. A job with Remote (EU) whose text ties it to the US by the
   wording HIR-700 added (`geo.US_ZONE_OR_STATUS`: work in a US time zone, "USC status", US
   work authorisation) and names no EU-wide region beside it (`geo.text_ties_to_non_eu`):
   Tekfortune, job 3302, "remote or hybrid work in the PST zone … requires USC status".

Only jobs the public can see are changed, as in HIR-686.

Left alone on purpose: jobs with a sighting from another source (the employer's own board,
the federal job board), whose location is the employer's own. 3440 GISA is one: the federal
job board's work-place field lists its five sites, Berlin among them, which is what its
"an fünf Standorten" says. HIR-686 kept it for the same reason.

Every change line in the dry run ends with the evidence: a quote of at most 15 words from
the posting, or, where the point is that the posting never names the city, its title.

Does, in one transaction: takes each place off through the reviewed routine of
`fix_places_2026_12_06.py` (`fix`), which records it as removed so a later sighting does
not add it back (HIR-589) and moves `job.city` to the job's next place, or empty.

Does NOT add a place, remove a job, touch its skills, or call a model. A job left with no
place drops out of every city and the remote view; it stays stored.

Undo, per job: take its row for that place out of the removed-places table, put the place
back in its places, set its city back. The dry run lists every change.

    uv run python scripts/fix_places_hir700.py            # dry run
    uv run python scripts/fix_places_hir700.py --apply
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

_spec = importlib.util.spec_from_file_location(
    "fix_places_2026_12_06", Path(__file__).resolve().parent / "fix_places_2026_12_06.py"
)
_base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_base)

QUOTE_WORDS = 15


def _quote(text: str, start: int) -> str:
    """At most QUOTE_WORDS words of `text` from four words before text[start:], in quotes."""
    words = list(re.finditer(r"\S+", text))
    first = next((i for i, m in enumerate(words) if m.end() > start), len(words))
    shown = words[max(0, first - 4) : max(0, first - 4) + QUOTE_WORDS]
    return '"' + " ".join(m.group(0) for m in shown).replace('"', "'") + '"'


def changes(conn) -> list[tuple[int, list[str], str]]:
    """(job id, places to take off, evidence) for every public stored job of either shape,
    in job id order."""
    out = []
    for r in conn.execute(
        "SELECT id, company, title, location_raw, description_text FROM job"
        " WHERE duplicate_of IS NULL ORDER BY id"
    ):
        sources = conn.execute(
            "SELECT source, url FROM job_source WHERE job_id = ?", (r["id"],)
        ).fetchall()
        if not sources or not is_public(conn, r["id"]):
            continue
        places = sorted(
            {
                x[0]
                for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (r["id"],))
            },
            key=_base._order,
        )
        title, text = r["title"], r["description_text"] or ""
        takes: list[str] = []
        why: list[str] = []
        if all(s["source"] == "jsearch" for s in sources):
            urls = [s["url"] for s in sources]
            gone = geo.search_town_cities(places, title, text, urls, r["company"])
            if gone:
                takes += gone
                why.append(
                    f"{', '.join(gone)} never named (location {r['location_raw']!r}); title: "
                    + _quote(title or "", 0)
                )
        m = geo.US_ZONE_OR_STATUS.search(text)
        if geo.REMOTE_EU in places and m and geo.text_ties_to_non_eu(title, text):
            takes.append(geo.REMOTE_EU)
            why.append("US-only: " + _quote(text, m.start()))
        if takes:
            out.append((r["id"], takes, "; ".join(why)))
    return out


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    found = changes(conn)
    _base.FIXES = [
        (job_id, place, f"HIR-700 {why}") for job_id, takes, why in found for place in takes
    ]
    why_of = {job_id: why for job_id, _, why in found}
    lines = []
    for line in _base.fix(conn, commit=commit):
        job_id = int(re.match(r"job (\d+)", line).group(1))
        lines.append(f"{line} — {why_of[job_id]}")
    lines.append(f"{len(found)} jobs, {sum(len(t) for _, t, _ in found)} places taken off")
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
