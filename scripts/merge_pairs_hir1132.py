"""Fold seven repeated listings into the job that stays listed (HIR-1132).

The daily audit of 2026-12-18 found seven openings listed twice: the same text under a second
spelling of the employer (Tenex), under a reworded title (Private Equity Insights), under two
recruiters' names (NorthITE / Reveille Technologies, Conquest Consulting / INFT Solutions), or
a job board's short rewrite beside the full posting (Cast AI's Kimchi, Fairphone, Raag). Both
texts of every pair were read. The duplicate rules rightly do not see them: the titles differ,
or too little of the wording is shared. So the pairs are named here, one by one.

Does: for each pair, re-read both rows and fold the copy into the kept job
(`app.repair.merge_jobs`, retire=True): its links, places and log move over, its skill reading
is dropped, the kept job's seen window widens, and the copy's row stays, marked as a duplicate.
The kept job's own link stays the one Apply opens (`app.queries.apply_url`), through the
reviewed routine of `fold_summary_copies_hir832.py`; when both links were seen in the same
second, the kept one is dated a second earlier, as `merge_groups_hir1001.py` does.

A pair is skipped, with the reason, and nothing of it changes, when a row is missing or already
a retired copy, a company name is not one of those expected (two each where the employer repair
of the same day, HIR-1128, may have renamed the job first), the texts no longer match (`floor`,
`phrase`), a place taken off one of the two is still on the other, the kept job would not be
open afterwards, or its own link would not be the Apply link. One taken-off place is expected:
Amsterdam came off Fairphone's copy because that short text never names it (HIR-700), while the
kept posting does ("Amsterdam-based (hybrid)"). The kept job keeps Amsterdam, and the note stays
with the retired copy. Without --apply everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job, call a model, or touch a job not named below.

Safe to run twice: the second run reports each folded pair as already one job.

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back.

    uv run python scripts/merge_pairs_hir1132.py            # dry run
    uv run python scripts/merge_pairs_hir1132.py --apply
"""

import argparse
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import apply_url  # noqa: E402
from app.repair import merge_jobs  # noqa: E402
from scripts.fold_summary_copies_hir832 import (  # noqa: E402
    _keep_the_full_jobs_link,
    _sources,
)
from scripts.merge_groups_hir1001 import (  # noqa: E402
    _first_link,
    _is_open,
    _keep_link_first,
    _places,
)


@dataclass(frozen=True)
class Pair:
    keep: int
    copy: int
    keep_names: tuple[str, ...]
    copy_names: tuple[str, ...]
    # Least share of the shorter text's three-word runs the longer one must hold. Set below
    # what the pair measured on 2026-12-18 (the number in each comment), because stored text
    # can differ a little from what the site serves (HIR-939).
    floor: float
    # Words both texts must hold, for a copy its board rewrote: the share alone is then low.
    # On 2026-12-18 each phrase stood in no stored job but the two of its pair.
    phrase: str | None = None
    # A place taken off the copy that the kept job's own text names, so it stays there.
    kept_place: str | None = None


_TENEX = ("Tenex", "TENEX.AI")
_RAAG = ("Raag Solutions", "via Raag Solutions")
_PEI = ("Private Equity Insights",)
PAIRS = (
    Pair(2944, 2846, _TENEX, _TENEX, 0.9),  # 0.99
    Pair(1767, 4545, ("Cast AI",), ("Kimchi", "Cast AI"), 0.05, "router-vs-router"),  # 0.09
    Pair(
        2274, 1922, ("Fairphone",), ("Latitude", "Fairphone"), 0.07, "OS Longevity", "Amsterdam"
    ),  # 0.118
    Pair(4487, 4489, _RAAG, _RAAG, 0.3, "four days per week in the office"),  # 0.373
    Pair(4521, 4522, _PEI, _PEI, 0.9),  # 1.0
    # Two recruiters, one client's role: nearly all of the shorter ad stands in the longer.
    Pair(2111, 3871, ("NorthITE",), ("Reveille Technologies,Inc",), 0.9),  # 0.974
    Pair(3640, 3843, ("Conquest Consulting",), ("INFT Solutions inc",), 0.9),  # 0.986
)


def _why_not(conn: sqlite3.Connection, p: Pair, rows: dict) -> str | None:
    """The reason this pair may not be folded, or None. Reads only."""
    for i in (p.keep, p.copy):
        if i not in rows:
            return f"job #{i} is not in the database"
    if rows[p.copy]["duplicate_of"] == p.keep:
        return f"already one job (#{p.copy} is retired into #{p.keep})"
    for i in (p.keep, p.copy):
        if (into := rows[i]["duplicate_of"]) is not None:
            return f"#{i} is already retired into #{into}"
    for i, names in ((p.keep, p.keep_names), (p.copy, p.copy_names)):
        if dedup.company_key(rows[i]["company"]) not in {dedup.company_key(n) for n in names}:
            return f"#{i} is now listed under {rows[i]['company']}, not {' or '.join(names)}"
    texts = [clean_posting_text(rows[i]["description_text"] or "") for i in (p.keep, p.copy)]
    if min(len(dedup.shingles(t)) for t in texts) < dedup.MIN_CONTAINED:
        return "a text is too short to compare"
    if (same := dedup.containment(*texts)) < p.floor:
        return f"the texts no longer match ({same:.0%} shared, {p.floor:.0%} needed)"
    if p.phrase and any(dedup.title_key(p.phrase) not in dedup.title_key(t) for t in texts):
        return f"the texts do not both say '{p.phrase}'"
    if clash := _places(conn, p.keep, "job_place_removed") & _places(conn, p.copy):
        return f"{sorted(clash)} was taken off #{p.keep} but is still on #{p.copy}"
    clash = _places(conn, p.copy, "job_place_removed") & _places(conn, p.keep)
    if clash - {p.kept_place}:
        return f"{sorted(clash)} was taken off #{p.copy} but is still on #{p.keep}"
    if _first_link(conn, p.keep) is None:
        return f"#{p.keep} has no link of its own"
    return None


def _own_link_stays(conn: sqlite3.Connection, keep: int, moved: set[int], own: str) -> bool:
    """True when the kept job's own link is the Apply link after the fold (dating links if
    needed)."""
    if _keep_the_full_jobs_link(conn, keep, moved, own):
        return True
    # Both links last seen in the same second: the earlier first sighting decides.
    rows = _sources(conn, keep)
    mine = next(r for r in rows if r["id"] not in moved and r["url"] == own)
    _keep_link_first(conn, keep, mine, next(r for r in rows if r["id"] in moved and r["url"]))
    return apply_url(_sources(conn, keep)) == own


def fold_pair(conn: sqlite3.Connection, p: Pair, now: str) -> tuple[bool, str]:
    """(folded, line) for one pair. Writes but never commits; a skipped pair writes nothing."""
    head = f"#{p.copy} -> #{p.keep}"
    rows = {
        r["id"]: r
        for r in conn.execute(
            "SELECT id, company, title, description_text, duplicate_of FROM job WHERE id IN (?, ?)",
            (p.keep, p.copy),
        )
    }
    if reason := _why_not(conn, p, rows):
        return False, f"{head}: skipped, {reason}"
    keep, copy = rows[p.keep], rows[p.copy]
    own_sources = _sources(conn, p.keep)
    own = apply_url(own_sources)
    own_ids = {r["id"] for r in own_sources}
    note_stays = p.kept_place in _places(conn, p.copy, "job_place_removed")
    # A savepoint opened outside a transaction would commit on release: open one first, so
    # the dry run's rollback still undoes every fold.
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT fold")
    merge_jobs(conn, p.keep, p.copy, retire=True)
    moved = {r["id"] for r in _sources(conn, p.keep)} - own_ids
    if note_stays:
        conn.execute(
            "UPDATE job_place_removed SET job_id = ? WHERE job_id = ? AND place = ?",
            (p.copy, p.keep, p.kept_place),
        )
    held = None
    if not _is_open(conn, p.keep, now):
        held = f"#{p.keep} would not be open afterwards"
    elif not _own_link_stays(conn, p.keep, moved, own):
        held = f"#{p.copy}'s link would become the Apply link"
    if held:
        conn.execute("ROLLBACK TO fold")
    conn.execute("RELEASE fold")
    if held:
        return False, f"{head}: skipped, {held}"
    return True, (
        f"{head}: {copy['company']} · {copy['title']} → merged into {keep['company']} ·"
        f" {keep['title']}; places {sorted(_places(conn, p.keep))}; Apply link {own}"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    now = now_iso()
    folded = 0
    for p in PAIRS:
        did, line = fold_pair(conn, p, now)
        folded += did
        print(line)
    if args.apply:
        conn.commit()
        print(f"\napplied: {folded} of {len(PAIRS)} copies folded")
    else:
        conn.rollback()
        print(f"\ndry run: {folded} of {len(PAIRS)} copies would be folded, nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
