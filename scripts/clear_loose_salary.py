"""Empty the stored pay the first rule-based pay reader got wrong (HIR-706).

Run through the repair workflow (`.github/workflows/repair.yml`, HIR-574).

Why: the first rule-based pay reader (live 7 Dec, PR #468) filled pay whenever the model's
reading left it empty, without checking that the figure was base pay for the job's own
place. Some jobs now show pay that includes bonus or sales incentives, or pay stated for
another city. The stricter reader (PR #473) stores nothing for those, but the fill repair
only fills empty pay, so it never clears them.

Does: for every stored salary the first reader wrote (it reads the posting to the same
figures, and the stored quote is a piece of its quote, the same pay sentence;
`job_facts.clear_loose_salaries`), read the posting again with
the stricter reader and empty the salary when it stores nothing. A salary it still reads
(even with other figures) is left as it is. Also empties any stored salary, the model's
reading included, whose quote or the posting sentence right after it says the figure is a
total: "OTE", "on-target earnings", "including base salary and commission" (HIR-722,
job 3680), or "Total Cash Compensation Range" / "total compensation" (HIR-771, job 3842;
not "base salary ... is part of total compensation", which states a separate base). Also
empties any stored single figure whose quote gives it as a floor with no top, "$110,000 +
depending on qualifications" (HIR-689, job 3735): it shows a fixed salary the posting never
states. A range is never touched by this. Also empties any stored yearly salary below
10,000, "USD 121, per year" (HIR-822, job 4209): the job board cut the figure off. Pay per
month or per hour is never touched by this. Also empties any stored salary whose quote labels
an unnamed pay zone ("Zone 1 Pay Range", HIR-827, job 2043) that does not cover all of the
job's places. One line per job, then the count. Without --apply
everything is rolled back: the dry run writes nothing.

Does NOT: delete a job or a row, change any other field, call a model, or touch a salary
read from another sentence or with other figures than the first reader's, unless it is a
total, a floor or too small for a year as above.

Safe to run twice: the second run finds nothing, because an emptied salary is no longer
one the first reader wrote.

To undo: the dry run on the ticket lists every job with the salary it had and its quote;
for each, `UPDATE job_facts SET salary_min = <min>, salary_max = <max>,
salary_currency = '<cur>', salary_period = '<period>', salary_signal = '<quote>'
WHERE job_id = <id>` (and the workflow's fresh backup has every row as it was).

    uv run python scripts/clear_loose_salary.py            # dry run: the jobs and the count
    uv run python scripts/clear_loose_salary.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.job_facts import clear_loose_salaries  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    changes = clear_loose_salaries(conn)
    for c in changes:
        print(c.line())
    if args.apply:
        conn.commit()
        print(f"\napplied: {len(changes)} job(s) had their salary emptied")
    else:
        conn.rollback()
        print(
            f"\ndry run: {len(changes)} job(s) would have their salary emptied, nothing"
            " written; re-run with --apply"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
