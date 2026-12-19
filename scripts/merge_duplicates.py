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
them into a job with a different role that the duplicate rules cannot tell apart by title
(same title, another office or team), so they stay open and are reported on the ticket
instead.

Safe to run twice: the second run finds nothing, because a retired copy is no longer open.

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back.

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
# costs at most a duplicate that stays listed; folding a real role hides it. Only the pairs the
# duplicate rules cannot tell apart stay here: since HIR-776 the rules themselves refuse a pair
# whose titles differ in level, kind of role, or an added specialism, team or place (OpenAI's
# eight life-science specialisms, DoorDash, Celonis, Roku, Hudson River Trading, Cohere).
LEAVE_ALONE = frozenset(
    {
        # Dry run of 14 Dec: folds into a different role (HIR-591 comment)
        1246,  # Distyl London office posting -> the US (SF/NY) posting
        1247,  # Figma "The Code Area", design to code (London) -> AI Research team (US)
        1353,  # Mistral Europe Applied AI, customer-facing -> US Applied AI Engineering
        1680,  # Celonis AI & Cloud Integrations (remote) -> AI & SAP Integrations (Berlin etc.)
        2033,  # OpenAI FDE Life Sciences, New York requisition -> the London requisition
        2075,  # Applied London defence/government -> Munich automotive team
        2742,  # KPN call-centre routing team -> TDO team (thin text on 1703; held to be safe)
        # Dry run of 18 Dec (HIR-1090): folds into a different role
        4361,  # BJAK iOS Developer -> Android Developer - AI Finance Agent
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
