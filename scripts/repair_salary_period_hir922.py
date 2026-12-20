"""One-off (HIR-922): a yearly salary stored as monthly or hourly pay is read again.

Run through the repair workflow (`.github/workflows/repair.yml`, HIR-574).

Why: the pay reader took the period from any time word in the pay sentence, so
"Salary: €70,000 – €90,000, plus a monthly team event" was stored as €70,000–90,000 a month,
and "... our office is an hour from Berlin" as an hourly wage: the job showed pay 12 or about
2,000 times too high, at the top of the salary sort and past any salary filter.

Does: for every job the public site serves whose stored salary is per month or per hour with
a figure of 20,000 or more (`job_facts.repair_wrong_period_salaries`), empty the salary and
read the posting again with the fixed reader, which takes the period from the words next to
the figures; store what it reads, with its quote, or leave the salary empty. One line per
job (what was stored, what it is now), then the count. Without --apply everything is rolled
back: the dry run writes nothing.

Does NOT: delete a job or a row, change any other field, call a model, or touch a monthly or
hourly salary under 20,000, or any yearly one.

Safe to run twice: the second run finds nothing, because no salary it stores is monthly or
hourly at that size.

To undo: the dry run on the ticket lists every job with the salary it had; for each,
`UPDATE job_facts SET salary_min = <min>, salary_max = <max>, salary_currency = '<cur>',
salary_period = '<period>' WHERE job_id = <id>` (the workflow's fresh backup has every row,
quote included, as it was).

    uv run python scripts/repair_salary_period_hir922.py            # dry run
    uv run python scripts/repair_salary_period_hir922.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.job_facts import repair_wrong_period_salaries  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    changes = repair_wrong_period_salaries(conn)
    for c in changes:
        print(c.line())
    if args.apply:
        conn.commit()
    else:
        conn.rollback()
    print(f"{'' if args.apply else '[dry run] '}{len(changes)} salaries read again")
    return 0


if __name__ == "__main__":
    sys.exit(main())
