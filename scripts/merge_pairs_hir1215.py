"""Fold two short repeat listings into the full postings they copy (HIR-1215).

The check of HIR-1184 (run on 2026-12-19, `compare_thin_listings_hir1005.py`) settled both:

- 1542 (Axon, "Senior ML Engineer: Sensor Fusion & Tracking", Seattle) is a job board's
  two-sentence retelling of 1386, whose full posting calls itself a "Senior Machine Learning
  Engineer II focused on Sensor Fusion & Tracking" and holds every detail 1542 names.
- 2634 (BaFin, "AI Engineer (w/m/d)", Frankfurt) is a visa-guide site's English blurb of 3989,
  BaFin's German posting of the same title, city and stack, first stored a second apart.

Why not the reviewed fold of `merge_pairs_hir1132.py` as it is: it refuses both. Each copy is
too short for the shared-wording check (2634 is 298 characters, one of them in English beside
a German posting), and it folds only into a job that is open afterwards, while 3989 closed
on 2026-12-16 and should stay closed. So this script runs the same fold
(`app.repair.merge_jobs`, retire=True: the copy's links, places and log move over, its skill
reading is dropped, the kept job's seen window widens, and the copy's row stays, marked as a
duplicate, so it shows in no window) with its own checks in place of those two:

- both job numbers exactly as named, neither already retired into another job;
- the employer is one of the expected spellings (BaFin is stored both with and without
  "(Bafin)");
- both jobs are posted for the pair's city;
- the copy's title names the role word, and the kept job's title or text does too (1386's
  title is "Sr Machine Learning Engineer II"; its text says "Sensor Fusion & Tracking");
- both texts hold the pair's shared detail ("deployed systems" for Axon, "FastAPI" for BaFin);
- no place taken off one job by an earlier repair is still on the other, and the kept job
  has a link of its own.

After the fold, inside a savepoint, the pair is rolled back whole, with the reason, when the
kept job would be open having been closed before (a copy's later sighting must not reopen a
posting the daily checks closed), or closed having been open before (a dead-link verdict on
the copy moves over with it and must not close a live posting), the copy would still count
anywhere, or the copy's link
would become the kept job's Apply link (`_own_link_stays`, the reviewed routine). Each line
says whether the kept job is open before and after. Without --apply everything is rolled
back: the dry run writes nothing.

Does NOT: remove a stored job, call a model, change the automatic duplicate rules, or touch a
job not named below.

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

    uv run python scripts/merge_pairs_hir1215.py            # dry run
    uv run python scripts/merge_pairs_hir1215.py --apply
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
from app.queries import apply_url, open_clause, public_clause  # noqa: E402
from app.repair import merge_jobs  # noqa: E402
from scripts.fold_summary_copies_hir832 import _sources  # noqa: E402
from scripts.merge_groups_hir1001 import _first_link, _is_open, _places  # noqa: E402
from scripts.merge_pairs_hir1132 import _own_link_stays  # noqa: E402


@dataclass(frozen=True)
class Pair:
    keep: int
    copy: int
    names: tuple[str, ...]  # the employer's expected spellings, for either job
    city: str
    title_word: str  # in the copy's title, and in the kept job's title or text
    detail: str  # words both texts hold


_BAFIN = (
    "Bundesanstalt für Finanzdienstleistungsaufsicht",
    "Bundesanstalt für Finanzdienstleistungsaufsicht (Bafin)",
)
PAIRS = (
    Pair(1386, 1542, ("Axon",), "Seattle", "Sensor Fusion", "deployed systems"),
    Pair(3989, 2634, _BAFIN, "Frankfurt", "AI Engineer", "FastAPI"),
)


def _says(text: str, words: str) -> bool:
    return f" {dedup.title_key(words)} " in f" {dedup.title_key(text)} "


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
    keys = {dedup.company_key(n) for n in p.names}
    for i in (p.keep, p.copy):
        if dedup.company_key(rows[i]["company"]) not in keys:
            return f"#{i} is now listed under {rows[i]['company']}, not {' or '.join(p.names)}"
    for i in (p.keep, p.copy):
        if p.city not in _places(conn, i):
            return f"#{i} is not posted for {p.city}"
    texts = {i: clean_posting_text(rows[i]["description_text"] or "") for i in (p.keep, p.copy)}
    if not _says(rows[p.copy]["title"] or "", p.title_word):
        return f"#{p.copy}'s title '{rows[p.copy]['title']}' does not say '{p.title_word}'"
    if not (_says(rows[p.keep]["title"] or "", p.title_word) or _says(texts[p.keep], p.title_word)):
        return f"#{p.keep} does not say '{p.title_word}' in its title or text"
    for i in (p.keep, p.copy):
        if not _says(texts[i], p.detail):
            return f"#{i}'s text does not say '{p.detail}'"
    if clash := _places(conn, p.keep, "job_place_removed") & _places(conn, p.copy):
        return f"{sorted(clash)} was taken off #{p.keep} but is still on #{p.copy}"
    if clash := _places(conn, p.copy, "job_place_removed") & _places(conn, p.keep):
        return f"{sorted(clash)} was taken off #{p.copy} but is still on #{p.keep}"
    if _first_link(conn, p.keep) is None:
        return f"#{p.keep} has no link of its own"
    return None


def _counted(conn: sqlite3.Connection, job_id: int) -> bool:
    """True when the job is in the public set, which every chart window and list reads."""
    rule, params = public_clause()
    return bool(
        conn.execute(f"SELECT 1 FROM job j WHERE j.id = ? AND {rule}", [job_id, *params]).fetchone()
    )


def _word(is_open: bool) -> str:
    return "open" if is_open else "closed"


def fold(conn: sqlite3.Connection, p: Pair, now: str) -> tuple[bool, str]:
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
    was_open = _is_open(conn, p.keep, now)
    # A savepoint opened outside a transaction would commit on release: open one first, so
    # the dry run's rollback still undoes every fold.
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT fold")
    merge_jobs(conn, p.keep, p.copy, retire=True)
    moved = {r["id"] for r in _sources(conn, p.keep)} - own_ids
    is_open = _is_open(conn, p.keep, now)
    held = None
    if is_open and not was_open:
        held = f"#{p.keep} is closed and would be open again afterwards"
    elif was_open and not is_open:
        held = f"#{p.keep} is open and would be closed afterwards"
    elif _counted(conn, p.copy) or _is_open(conn, p.copy, now):
        held = f"#{p.copy} would still count as a job of its own"
    elif not _own_link_stays(conn, p.keep, moved, own):
        held = f"#{p.copy}'s link would become the Apply link"
    if held:
        conn.execute("ROLLBACK TO fold")
    conn.execute("RELEASE fold")
    if held:
        return False, f"{head}: skipped, {held}"
    return True, (
        f"{head}: {copy['company']} · {copy['title']} → merged into {keep['company']} ·"
        f" {keep['title']}; #{p.keep} {_word(was_open)} before, {_word(is_open)} after;"
        f" places {sorted(_places(conn, p.keep))}; Apply link {own}"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    now = now_iso()
    rule, params = open_clause(now)
    open_before = conn.execute(f"SELECT count(*) FROM job j WHERE {rule}", params).fetchone()[0]
    folded = 0
    for p in PAIRS:
        did, line = fold(conn, p, now)
        folded += did
        print(line)
    open_after = conn.execute(f"SELECT count(*) FROM job j WHERE {rule}", params).fetchone()[0]
    print(f"open jobs: {open_before} before, {open_after} after")
    if args.apply:
        conn.commit()
        print(f"\napplied: {folded} of {len(PAIRS)} copies folded")
    else:
        conn.rollback()
        print(f"\ndry run: {folded} of {len(PAIRS)} copies would be folded, nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
