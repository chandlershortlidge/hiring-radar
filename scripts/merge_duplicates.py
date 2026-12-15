"""Fold open jobs that copy an older open job into it, and retire the copies (HIR-591).

The same role was listed two or three times: stored before the duplicate rules learned
one employer's several names and the job boards' reposts (HIR-538), and never folded
together afterwards, because the old fold deleted each copy's row and the repair workflow
(HIR-574) refuses a script that removes jobs.

Does: run today's duplicate rules over the open jobs, oldest first
(`app.repair.merge_open_duplicates`). Each copy is folded into the oldest job it
duplicates: its links, places and log move to the kept job, its skill reading is dropped,
and the kept job's seen window widens. The copy's row stays, marked as a duplicate of the
kept job (`job.duplicate_of`), so it is out of the job list, the chart, profile matching
and the re-read queue, and no new posting is matched to it. One line per copy, then the
count. Without --apply everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job (the copy's row is kept), call a model, or touch closed jobs.
It does not decide whether it may run: through the repair workflow
(`.github/workflows/repair.yml`) it may run at any count (AGENTS.md "What Chandler is
asked", item 4).

Leaves alone the jobs in LEAVE_ALONE: the dry runs of 12 and 14 Dec would have folded
them into a job with a different role (another specialism, level or team), so they stay
open and are reported on the ticket instead.

Safe to run twice: the second run finds nothing, because a retired copy is no longer open.

To undo one copy: `UPDATE job SET duplicate_of = NULL WHERE id = <id>` puts its row back
on the site. The links that moved to the kept job stay there; the run's output on the
ticket names every pair, and the fresh backup the workflow took before applying has the
rows as they were.

    uv run python scripts/merge_duplicates.py            # dry run: the pairs and the count
    uv run python scripts/merge_duplicates.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db
from app.ingest import now_iso
from app.repair import merge_open_duplicates

# Jobs the dry runs of 12 and 14 Dec would fold into a different role (HIR-591). Holding one back
# costs at most a duplicate that stays listed; folding a real role hides it.
LEAVE_ALONE = frozenset(
    {
        957,  # Celonis Senior Value Engineer -> the "(Pharma)" one
        3001,  # DoorDash Senior ML Engineer, Drive -> Senior ML Scientist, Causal Inference
        3169,  # DoorDash Staff ML Scientist -> Staff ML Engineer, Causal Inference
        # OpenAI Applied Scientist, Life Sciences: eight specialisms -> the general posting
        3920,
        3921,
        3922,
        3923,
        3924,
        3925,
        3926,
        3927,
        3931,  # Roku AI Software Engineer, Early Careers -> Software Engineer, Early Careers AI/UI
        # Dry run of 14 Dec: nine more folds into a different role (HIR-591 comment)
        1246,  # Distyl London office posting -> the US (SF/NY) posting
        1247,  # Figma "The Code Area", design to code (London) -> AI Research team (US)
        1353,  # Mistral Europe Applied AI, customer-facing -> US Applied AI Engineering
        1593,  # Hudson River Trading model training -> AI Research Engineer (Inference)
        1680,  # Celonis AI & Cloud Integrations (remote) -> AI & SAP Integrations (Berlin etc.)
        2033,  # OpenAI FDE Life Sciences, New York requisition -> the London requisition
        2075,  # Applied London defence/government -> Munich automotive team
        2742,  # KPN call-centre routing team -> TDO team (thin text on 1703; held to be safe)
        4009,  # Cohere San Francisco -> the "(Europe)" posting
    }
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    lines = merge_open_duplicates(conn, now_iso(), LEAVE_ALONE)
    for line in lines:
        print(line.line())
    if args.apply:
        conn.commit()
        print(f"\napplied: {len(lines)} duplicate job(s) retired into the job they copy")
    else:
        conn.rollback()
        print(
            f"\ndry run: {len(lines)} duplicate job(s) found, nothing written; re-run with --apply"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
