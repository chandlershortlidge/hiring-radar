"""Fold the five doubled postings named on HIR-250 into the job that stays listed (HIR-250).

Authorized by Chandler on 2026-12-15 ("proceed" on the list including the Almedia pair added on
25 Nov). Each pair is one job ad stored twice because the employer name differed in case,
spacing, or legal suffix, or the title shifted slightly:

- 167 / 357 — Zeta Global ("Zeta Global" / "zetaglobal"), "Senior Data Scientist, Data Cloud
  Acceleration".
- 813 / 908 — Control Risks ("Control Risks" / "Control Risks Group Holdings Ltd"), "AI Engineer".
- 378 / 799 — Botgenossen, "KI Entwickler / AI Engineer … deutschlandweit remote".
- 228 / 293 — Caspar Health, senior backend AI engineer. (Aggregator job 289, "Aimlroles", is
  out of scope and left untouched.)
- 75 / 1884 — Almedia ("almedia" / "Almedia"), "Junior Engineer (Typescript / Python / DevOps /
  AI)" and the same title plus "/ Data".

Does: for each pair, re-read both rows and fold the copy into the kept job
(`app.repair.merge_jobs`, retire=True): its links, places and log move over, its skill reading is
dropped, the kept job's seen window widens, and the copy's row stays, marked as a duplicate, so it
shows in no window. Each pair is checked before folding:

- both job numbers exist, neither already retired into another job (if either is already retired
  into the other, the pair is skipped as already one job);
- both jobs normalize to the pair's employer (`dedup.company_key`), so any spelling of the same
  company matches while an unrelated employer or aggregator name is refused;
- both titles carry the pair's role words;
- no place taken off one job by an earlier repair is still on the other, and the kept job has a
  link of its own.

After the fold, inside a savepoint, the pair is rolled back whole, with the reason, when the kept
job would be open having been closed before (a copy's later sighting must not reopen a closed
posting), or closed having been open before (a dead-link verdict on the copy must not close a live
posting), the copy would still count anywhere, or the copy's link would become the kept job's
Apply link (`_own_link_stays`). Each line says whether the kept job is open before and after.
Without --apply everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job, call a model, touch aggregator job 289, or touch any job not named
below.

Safe to run twice: the second run reports each folded pair as already one job.

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept job,
its skill reading was dropped, and it is still marked as read, so no later run fills it in. To
undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the copy's
links, places and skill reading back out of the backup the repair workflow took just before
applying (its time is in the workflow's comment on the ticket) and changes nothing else. Do not
restore that whole backup to undo a fold: it also holds the accounts, so every sign-up, profile
and saved job made since it was taken is lost for good, and accounts deleted since come back.

    uv run python scripts/merge_pairs_hir250.py            # dry run
    uv run python scripts/merge_pairs_hir250.py --apply
"""

import argparse
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup  # noqa: E402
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
    company: str  # canonical employer name (compared via dedup.company_key)
    title_word: str  # words both titles must hold (compared via dedup.title_key)


PAIRS = (
    Pair(167, 357, "Zeta Global", "Data Scientist"),
    Pair(813, 908, "Control Risks", "AI Engineer"),
    Pair(378, 799, "Botgenossen", "AI Engineer"),
    Pair(228, 293, "Caspar Health", "Backend"),
    Pair(75, 1884, "Almedia", "Junior Engineer"),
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
    if rows[p.keep]["duplicate_of"] == p.copy:
        return f"already one job (#{p.keep} is retired into #{p.copy})"
    for i in (p.keep, p.copy):
        if (into := rows[i]["duplicate_of"]) is not None:
            return f"#{i} is already retired into #{into}"
    expected_key = dedup.company_key(p.company)
    for i in (p.keep, p.copy):
        if dedup.company_key(rows[i]["company"]) != expected_key:
            return f"#{i} is now listed under {rows[i]['company']}, not {p.company}"
    for i in (p.keep, p.copy):
        if not _says(rows[i]["title"] or "", p.title_word):
            return f"#{i}'s title '{rows[i]['title']}' does not say '{p.title_word}'"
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
