"""Before/after (HIR-1076): every stored job whose places change under the new remote readings,
and the repair of those jobs.

HIR-1076 changes four readings:
- "work remotely from anywhere in the EU for up to 30 days a year" is a benefit of an office
  job, not a role that is remote across Europe;
- "isn't", "cannot be", "no longer" refuse a role remote across Europe, as "not" did;
- a role remote across Europe whose hire must live in one country outside the EU ("but you
  must be based in the UK") is not Remote (EU);
- "This role is currently not fully remote", "cannot be fully remote", "can't be remote" say
  the job is not remote, and "This is not your average remote job" no longer does.

The run reads every stored job, not a retired copy, under the rules before (the readings
copied below, as main had them before HIR-1076) and after (today's code), over each of its
links, and lists every job whose places differ. Nothing else in the place rules is compared,
so a job whose stored places drifted for another reason is not listed.

Does, with --apply, in one transaction, through the reviewed routine of `fix_places_hir939.py`
(`fix`): adds the places the new readings give, takes off the ones they no longer give,
recording each as removed so a later sighting does not add it back (HIR-589), and moves
`job.city` to the job's next place, or empty. A place an earlier repair took off is never
added back.

Does NOT remove a job, touch its skills or sightings, change any job the readings do not move,
or call a model. Safe to run twice.

Undo: the dry run lists every change; delete the added places, take the removed ones out of
the removed-places table, put them back and set `job.city` back.

    uv run python scripts/fix_places_hir1076.py            # dry run: the before/after list
    uv run python scripts/fix_places_hir1076.py --apply
"""

import argparse
import contextlib
import importlib.util
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "fix_places_hir939", Path(__file__).resolve().parent / "fix_places_hir939.py"
)
_hir939 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hir939)

# The readings as main had them before HIR-1076.
_OLD_ROLE_REMOTE_IN_EUROPE = re.compile(
    r"(?:\b(?:role|position|job)\b|\blocation\s*:)"
    r"(?:(?!\b(?:not|team|company|we|our|customers?)\b)[^.;\n]){0,60}?"
    r"(?:\b(?:fully|100\s?%)\s+remote(?:ly)?\s+(?:within|in|across|throughout)"
    r"|\bremote(?:ly)?\s+(?:in|from)\s+any(?:where|\s+(?:location|place|country)\b[^.;,\n]{0,15}?)"
    r"\s+(?:with)?in)"
    r"\s+(?:the\s+)?(?:Europe|European\s+(?:Union|time\s*zones?)|(?-i:EU|EEA))(?!\w)",
    re.I,
)
_OLD_NOT_REMOTE = re.compile(
    r"(?:\b(?:role|position|job|opportunity)\s+(?:(?:is|will\s+be)\s+not|isn['’]t)"
    r"|\bthis\s+is\s+not)\s+(?:\w+\s+){0,3}(?:(?:100\s?%|fully)\s+)?remote\b"
    r"|\bnot\s+an?\s+(?:(?:100\s?%|fully)\s+)?remote\s+(?:role|position|job|opportunity)\b",
    re.I,
)


def _old_remote_open_to_europe(text: str | None) -> bool:
    if _OLD_ROLE_REMOTE_IN_EUROPE.search(text or "") and not geo.required_office_time(text):
        return True
    return any(
        geo._STRONG_REMOTE_TEXT.search(para) and geo._LIVING_IN_EUROPE.search(para)
        for para in (text or "").split("\n")
    )


@contextlib.contextmanager
def _before():
    """The place rules with the readings as they were before HIR-1076."""
    saved = geo._NOT_REMOTE, geo.remote_open_to_europe
    geo._NOT_REMOTE, geo.remote_open_to_europe = _OLD_NOT_REMOTE, _old_remote_open_to_europe
    try:
        yield
    finally:
        geo._NOT_REMOTE, geo.remote_open_to_europe = saved


def _places(r, text: str, urls: list[str | None]) -> set[str]:
    return {p for u in urls for p in geo.places_of(r["location_raw"], r["title"], text, u)}


def changes(conn) -> list[tuple[int, list[str], list[str], str, set[str], set[str]]]:
    """(job id, places to add, places to take off, quote, before, after) per changed job."""
    out = []
    rows = conn.execute(
        "SELECT id, title, description_text, location_raw FROM job"
        " WHERE duplicate_of IS NULL ORDER BY id"
    ).fetchall()
    for r in rows:
        text = clean_posting_text(r["description_text"] or "")
        urls = [
            s[0] for s in conn.execute("SELECT url FROM job_source WHERE job_id = ?", (r["id"],))
        ]
        urls = urls or [None]
        with _before():
            before = _places(r, text, urls)
        after = _places(r, text, urls)
        if before != after:
            quote = " ".join(text.split())[:60]
            add, take = sorted(after - before), sorted(before - after)
            out.append((r["id"], add, take, quote, before, after))
    return out


def fix(conn, commit: bool = False) -> list[str]:
    """List the changed jobs and apply them; commit only when asked (the dry run rolls back)."""
    found = changes(conn)
    lines = [
        f"job {job_id}: before {sorted(before)}, after {sorted(after)}"
        for job_id, _, _, _, before, after in found
    ]
    lines.append(f"{len(found)} jobs change under the HIR-1076 readings")
    _hir939.FIXES = [(job_id, add, take, quote) for job_id, add, take, quote, _, _ in found]
    _hir939.TICKET = "HIR-1076"
    return lines + _hir939.fix(conn, commit=commit)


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
