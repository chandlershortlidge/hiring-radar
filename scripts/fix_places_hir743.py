"""One-off (HIR-743): put right the places of the jobs the 10 Dec 2026 audit named, and of the
Capital One jobs that state pay for cities they are not filed under.

Each line below was checked against the posting text as stored on 10 Dec 2026.

Taken off: Remote (EU), because the posting requires set office time, or ties itself to the
US or UK and names Europe only as the company's footprint or in the board's footer.

- 389 Passion for People: "Die anderen 50% sollte man in der Zentrale in Frankfurt am Main
  … sein". Berlin stays: "Einsatzort: Berlin".
- 2638 BaFin: "Mobiles Arbeiten mit grds. 40% Mindest-Präsenz im Büro". Frankfurt stays.
- 875 Grabarz & Partner: "hybrides Arbeiten (50 % Büro …, 50 % Remote …)". Berlin and
  Hamburg stay.
- 695 Egen: "401 (k) Employer Match"; Europe appears only in "engineers across North
  America, Europe, and India". Left with no place.
- 3782 CircuitHub: "Pay UK £80k–£125k · US $125k–$250k"; Germany appears only in arbeitnow's
  footer. Left with no place.

Added, because the posting names the city as a place of the role:

- 1028 Medwing: Munich, "is based in Munich, Berlin, or Dublin".
- Capital One's per-city pay lines ("San Francisco, CA: $293,600 - $335,100 …"; "Cambridge,
  MA" is Boston): 3718 San Francisco and San Jose; 3768 Boston and New York; 3612 and 3480
  Boston, San Francisco and San Jose; 3264 New York; 2755 New York and San Jose; 972 Boston.

Each line is applied only when today's place reader agrees on the stored text: a place is
taken off only when `geo.is_remote_eu` no longer reads the posting as EU-remote, and added
only when `geo.work_cities` or `geo.pay_line_cities` reads it from the text. Otherwise the
line says "skipped".

Does, in one transaction: adds each place (never one a repair took off before), then takes
Remote (EU) off through the reviewed routine of `fix_places_2026_12_06.py` (`fix`), which
records it as removed so a later sighting does not add it back (HIR-589) and moves
`job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, or call a model. A job left with no
place drops out of every city and the remote view; it stays stored.

Undo, per job: take its row for Remote (EU) out of the removed-places table and put it back
in its places; delete the added place rows; set `job.city` back. The dry run lists every
change.

    uv run python scripts/fix_places_hir743.py            # dry run
    uv run python scripts/fix_places_hir743.py --apply
"""

import argparse
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "fix_places_2026_12_06", Path(__file__).resolve().parent / "fix_places_2026_12_06.py"
)
_base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_base)

R = geo.REMOTE_EU
CAPITAL_ONE = "text: Capital One pay line per city"

# (job id, places to add, places to take off, evidence)
FIXES = [
    (389, [], [R], "text: 'Die anderen 50% sollte man in der Zentrale in Frankfurt am Main'"),
    (2638, [], [R], "text: 'Mobiles Arbeiten mit grds. 40% Mindest-Präsenz im Büro'"),
    (875, [], [R], "text: 'hybrides Arbeiten (50 % Büro für den Teamspirit, 50 % Remote'"),
    (695, [], [R], "text: '401 (k) Employer Match'; Europe only as the company's footprint"),
    (3782, [], [R], "text: 'Pay UK £80k–£125k · US $125k–$250k'; Germany only in the footer"),
    (1028, ["Munich"], [], "text: 'is based in Munich, Berlin, or Dublin'"),
    (3718, ["San Francisco", "San Jose"], [], CAPITAL_ONE),
    (3768, ["Boston", "New York"], [], CAPITAL_ONE),
    (3612, ["Boston", "San Francisco", "San Jose"], [], CAPITAL_ONE),
    (3480, ["Boston", "San Francisco", "San Jose"], [], CAPITAL_ONE),
    (3264, ["New York"], [], CAPITAL_ONE),
    (2755, ["New York", "San Jose"], [], CAPITAL_ONE),
    (972, ["Boston"], [], CAPITAL_ONE),
]


def _agrees(r, add: list[str], take: list[str]) -> bool:
    """Does today's place reader say the same as the line, on the stored title and text?"""
    title, text = r["title"], r["description_text"] or ""
    read = set(geo.work_cities(text)) | set(geo.pay_line_cities(text))
    if any(p not in read for p in add):
        return False
    return not (R in take and geo.is_remote_eu("Remote", title, text))


def plan(conn) -> tuple[list[tuple[int, str, str]], list[tuple[int, str, str]], list[str]]:
    """(places to add, places to take off, skipped lines), each place as (job, place, why)."""
    adds, takes, skipped = [], [], []
    for job_id, add, take, why in FIXES:
        r = conn.execute(
            "SELECT title, description_text FROM job WHERE id = ?", (job_id,)
        ).fetchone()
        if r is None:
            skipped.append(f"job {job_id}: not found, skipped")
            continue
        if not _agrees(r, add, take):
            skipped.append(f"job {job_id}: skipped, today's reader does not agree")
            continue
        removed = {
            x[0]
            for x in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job_id,))
        }
        have = {
            x[0] for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))
        }
        adds += [(job_id, p, why) for p in add if p not in removed and p not in have]
        takes += [(job_id, p, why) for p in take if p in have]
    return adds, takes, skipped


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    adds, takes, lines = plan(conn)
    try:
        for job_id, place, why in adds:
            conn.execute(
                "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
            )
            conn.execute(
                "UPDATE job SET city = ? WHERE id = ? AND (city IS NULL OR city = '')",
                (place, job_id),
            )
            lines.append(f"job {job_id}: added {place!r} place — {why}")
    except Exception:
        conn.rollback()
        raise
    # The reviewed routine takes the places off and then commits or rolls back the whole
    # transaction, the places added above included.
    _base.FIXES = [(job_id, place, f"HIR-743 {why}") for job_id, place, why in takes]
    for line, (_, _, why) in zip(_base.fix(conn, commit=commit), takes):
        lines.append(f"{line} — {why}")
    lines.append(f"{len(adds)} places added, {len(takes)} places taken off")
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
