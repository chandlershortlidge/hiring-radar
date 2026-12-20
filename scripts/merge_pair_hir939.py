"""Fold job 4341 into job 1058: one BridgingIT posting stored twice (HIR-939).

"Senior AI Engineer & Consultant – Agentic Product Development (w|m|d)" came in from the
employment agency (1058) and again from berliner.jobs as "… (Remote / Mobil möglich)" (4341),
with the same text. Modelled on `merge_pairs_hir77.py`; the titles differ here, so the pair is
checked by company and by near-identical text (`SAME_TEXT`) instead of by title.

Does: re-reads both rows and folds 4341 into 1058 (`app.repair.merge_jobs`, retire=True): its
links, places and log move to 1058, its skill reading is dropped, 1058's seen window widens, and
4341's row stays, marked as a duplicate of 1058. 1058 gains no place it was taken off and never
Remote (EU): 4341's row for such a place is dropped before the fold, and so is a "taken off"
record of 4341 for a place 1058 holds. The pair is skipped, with the reason, when a row is
missing, either is already a retired copy, the companies differ, or the texts are no longer
near-identical. Without --apply everything is rolled back.

Does NOT: remove a stored job, call a model, take a place off 1058 (that is
`fix_places_hir939.py`; either script may run first), or touch any other job.

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back.

    uv run python scripts/merge_pair_hir939.py            # dry run
    uv run python scripts/merge_pair_hir939.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup, geo  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.repair import merge_jobs  # noqa: E402

KEEP, DROP = 1058, 4341
# Share of three-word runs the texts have in common. The pair measures 0.94 on the text the
# site shows, but just under 0.9 on the stored text (dry run of 2026-12-17). The two differ
# only in dashes, bullets, two links and a few joined words.
SAME_TEXT = 0.85


def _places(conn, job_id: int, table: str = "job_place") -> set[str]:
    return {r[0] for r in conn.execute(f"SELECT place FROM {table} WHERE job_id=?", (job_id,))}


def merge_pair(conn) -> tuple[bool, list[str]]:
    """(folded, lines). Writes but never commits."""
    pair = f"#{KEEP} / #{DROP}"
    rows = {
        r["id"]: r
        for r in conn.execute(
            "SELECT id, company, title, description_text, duplicate_of FROM job WHERE id IN (?,?)",
            (KEEP, DROP),
        )
    }
    for i in (KEEP, DROP):
        if i not in rows:
            return False, [f"{pair}: skipped, job #{i} is not in the database"]
    for i in (KEEP, DROP):
        if (into := rows[i]["duplicate_of"]) is not None:
            return False, [f"{pair}: skipped, #{i} is already retired into #{into}"]
    keep, drop = rows[KEEP], rows[DROP]
    if dedup.company_key(keep["company"]) != dedup.company_key(drop["company"]):
        return False, [
            f"{pair}: skipped, not the same company ({keep['company']} vs {drop['company']})"
        ]
    same = dedup.similarity(
        *(clean_posting_text(r["description_text"] or "") for r in (keep, drop))
    )
    if same < SAME_TEXT:
        return False, [f"{pair}: skipped, the texts are only {same:.0%} the same"]
    have, dropped = _places(conn, KEEP), _places(conn, DROP)
    barred = (_places(conn, KEEP, "job_place_removed") | {geo.REMOTE_EU}) & dropped
    for place in barred:
        conn.execute("DELETE FROM job_place WHERE job_id=? AND place=?", (DROP, place))
    for place in have:
        conn.execute("DELETE FROM job_place_removed WHERE job_id=? AND place=?", (DROP, place))
    merge_jobs(conn, KEEP, DROP, retire=True)
    after = _places(conn, KEEP)
    return True, [
        f"#{DROP} {drop['company']} · {drop['title']} → merged into #{KEEP} {keep['title']}"
        f" (texts {same:.0%} the same)",
        f"#{KEEP} places: {sorted(have)} -> {sorted(after)}; #{DROP} had {sorted(dropped)}",
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    did, lines = merge_pair(conn)
    print("\n".join(lines))
    if args.apply:
        conn.commit()
        print(f"\napplied: {int(did)} of 1 pair folded into one job")
    else:
        conn.rollback()
        print(f"\ndry run: {int(did)} of 1 pair would be folded, nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
