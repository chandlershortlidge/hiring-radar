"""Fold two more repeated listings into the job that stays listed (HIR-1228).

The daily audit of 2026-12-19 found two openings listed twice. Both texts of each pair were read:

- 4340 is Capgemini's "AI Platform Engineer (w/m/d)" for Berlin; 1089 is the same ad for Hamburg,
  Frankfurt and Munich. The tasks and the profile are word for word the same; the opening
  paragraph, the benefits and the closing text differ.
- 4316 and 1874 are one board's two short summaries of United's "Forward Deployed AI Engineer" in
  Chicago. The summaries alone share a third of their wording, so the board's full page behind
  4316 was read too: it holds what only 1874's summary says (CI/CD, automated testing, improving
  on real user behaviour), and it lists 1874's ad with the same pay, USD 118,000 - 153,000.

Does: each pair goes through the reviewed fold of `merge_pairs_hir1153.py` (`fold`), with all its
checks: company, title word, shared wording, a phrase both texts hold, places taken off, the kept
job open afterwards, its own link still the Apply link. The Capgemini job gets Berlin from its
copy. "United" may have been renamed "United Airlines" first, so both names are accepted.
A pair that fails any check is skipped whole, with the reason, and nothing of it changes.
Without --apply everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job, call a model, or touch a job not named below.

Safe to run twice: the second run reports each folded pair as already one job.

Undo: as for `merge_pairs_hir1132.py` — only the backup the repair workflow took just before
applying brings a folded copy back whole (deploy/README.md "Restore a backup").

    uv run python scripts/merge_pairs_hir1228.py            # dry run
    uv run python scripts/merge_pairs_hir1228.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from scripts.merge_pairs_hir1153 import Pair, fold  # noqa: E402

_CAPGEMINI = ("Capgemini",)
_UNITED = ("United", "United Airlines")
# The floor sits below what each pair measured on 2026-12-19 (the number in each comment). On
# that day each phrase stood in no open job but the two of its pair.
PAIRS = (
    Pair(
        1089,
        4340,
        _CAPGEMINI,
        _CAPGEMINI,
        0.6,  # 0.714
        "Souveräne KI‑Plattformen sind die Grundlage",
        title_word="Platform",
    ),
    Pair(
        1874,
        4316,
        _UNITED,
        _UNITED,
        0.25,  # 0.344
        "embed with business teams, identify AI opportunities",
        title_word="Deployed",
    ),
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
