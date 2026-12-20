"""Fold two more repeated listings into the job that stays listed (HIR-1153).

The daily audit of 2026-12-18 found two openings listed twice, each first hidden under a job
board's name until the employer clean-up of the same day (HIR-1128) gave both copies one company.
Both texts of each pair were read by the audit:

- 3232 is a board's short summary of Epic Games' "Machine Learning Engineer, Memory" in London,
  whose full posting is 3705.
- 3192 and 2578 are two boards' short summaries of SambaNova's 12-week "ML Engineer Intern",
  both naming the "AI performance, compiler, and runtime teams".

Does: each pair goes through the reviewed fold of `merge_pairs_hir1132.py` (`fold_pair`, with its
checks: company, shared wording, a phrase both texts hold, places taken off, the kept job open
afterwards, its own link still the Apply link). On top of those, both titles must hold the
pair's title word, so a different opening of the same employer is never folded. London was
taken off Epic's summary 3232 on 2026-12-08 (HIR-700) and is still on the full posting 3705:
the expected exception, as for Fairphone, so the kept job keeps London (HIR-1185). After the fold,
the kept SambaNova job is given San Jose and Austin when the copy's text names them ("onsite at
our global hubs (San Jose, Austin, Bangalore, Stockholm)") and the fold did not already bring
them; a place an earlier repair took off either job is never added back. Each folded line also
gives the share of wording the two texts hold in common, so the dry run shows what was measured.

The audit's texts could not be measured from an agent session (the live site and the backups
are out of its reach), so the floors are set low and the phrase and title word carry the check.
A pair that fails any check is skipped whole, with the reason, and nothing of it changes.
Without --apply everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job, call a model, or touch a job not named below.

Safe to run twice: the second run reports each folded pair as already one job.

Undo: as for `merge_pairs_hir1132.py` — only the backup the repair workflow took just before
applying brings a folded copy back whole (deploy/README.md "Restore a backup").

    uv run python scripts/merge_pairs_hir1153.py            # dry run
    uv run python scripts/merge_pairs_hir1153.py --apply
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
from scripts.merge_groups_hir1001 import _places  # noqa: E402
from scripts.merge_pairs_hir1132 import Pair as _Pair  # noqa: E402
from scripts.merge_pairs_hir1132 import fold_pair as _fold_pair  # noqa: E402


@dataclass(frozen=True)
class Pair(_Pair):
    # A word both titles must hold, so another opening of the same employer never folds.
    title_word: str = ""
    # Places the kept job must show afterwards, added only when the copy's text names them.
    places: tuple[str, ...] = ()


_EPIC = ("Epic Games",)
_SAMBANOVA = ("SambaNova", "SambaNova Systems")
PAIRS = (
    # A board's summary beside the full posting: little wording in common, so a low floor.
    # London came off the summary on 2026-12-08 (HIR-700) and stays on the full posting,
    # which names it, as with Fairphone in HIR-1132 (HIR-1185).
    Pair(3705, 3232, _EPIC, _EPIC, 0.02, kept_place="London", title_word="Memory"),
    Pair(
        3192,
        2578,
        _SAMBANOVA,
        _SAMBANOVA,
        0.02,
        "AI performance, compiler, and runtime teams",
        title_word="Intern",
        places=("San Jose", "Austin"),
    ),
)


def _rows(conn: sqlite3.Connection, p: Pair) -> dict:
    return {
        r["id"]: r
        for r in conn.execute(
            "SELECT id, title, description_text FROM job WHERE id IN (?, ?)", (p.keep, p.copy)
        )
    }


def _title_reason(p: Pair, rows: dict) -> str | None:
    word = dedup.title_key(p.title_word)
    for i in (p.keep, p.copy):
        if i in rows and word not in dedup.title_key(rows[i]["title"] or "").split():
            return f"#{i}'s title '{rows[i]['title']}' does not say '{p.title_word}'"
    return None


def _share(rows: dict, p: Pair) -> float:
    texts = [clean_posting_text(rows[i]["description_text"] or "") for i in (p.keep, p.copy)]
    return dedup.containment(*texts)


def _add_places(conn: sqlite3.Connection, p: Pair, copy_text: str) -> list[str]:
    """Add the pair's places the kept job lacks and the copy's text names. Returns notes."""
    notes = []
    have = _places(conn, p.keep)
    removed = _places(conn, p.keep, "job_place_removed") | _places(
        conn, p.copy, "job_place_removed"
    )
    said = dedup.title_key(clean_posting_text(copy_text))
    for place in p.places:
        if place in have:
            continue
        if place in removed:
            notes.append(f"{place} not added: an earlier repair took it off")
        elif dedup.title_key(place) not in said:
            notes.append(f"{place} not added: #{p.copy}'s text does not name it")
        else:
            conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (p.keep, place))
            notes.append(f"{place} added")
    return notes


def fold(conn: sqlite3.Connection, p: Pair, now: str) -> tuple[bool, str]:
    """(folded, line) for one pair. Writes but never commits; a skipped pair writes nothing."""
    rows = _rows(conn, p)
    if reason := _title_reason(p, rows):
        return False, f"#{p.copy} -> #{p.keep}: skipped, {reason}"
    share = _share(rows, p) if len(rows) == 2 else 0.0
    folded, line = _fold_pair(conn, p, now)
    if not folded:
        return False, line
    notes = _add_places(conn, p, rows[p.copy]["description_text"] or "")
    line += f"; texts share {share:.0%}"
    if notes:
        line += f"; {', '.join(notes)}; places now {sorted(_places(conn, p.keep))}"
    return True, line


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    now = now_iso()
    folded = 0
    for p in PAIRS:
        did, line = fold(conn, p, now)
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
