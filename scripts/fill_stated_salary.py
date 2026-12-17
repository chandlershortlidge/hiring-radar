"""Fill the stored salary of jobs whose posting states pay the reading missed (HIR-689).

Run through the repair workflow (`.github/workflows/repair.yml`, HIR-574).

Does: for every stored job, open or closed, that has no salary, read the posting with the
rule-based pay reader (`app/pay_text.py`): German thousands with dots ("64.000 - 104.000 €
pro Jahr"), a range with no period word ("Salaris: €4500 - €5500" is a month by size),
cents ("€43,000.00"), a currency code on both ends ("EUR 113,000 - EUR 141,251"), "k"
amounts, the word "euro" after the figures ("120,000 - 130,000 euro", HIR-722), base pay
with extras on top ("€80k - €120k base + meaningful equity", HIR-746; "€85,000 to €160,000
annually, plus equity", a money emoji label, a bare repeat of the salary, a sign-up bonus
beside it, HIR-808), a "hiring range", a posting that also mentions company funding or a perk
budget (HIR-822); figures on the line under
their label, separate minimum and maximum lines, a range in brackets under the job title,
HIR-781), and a base range with no currency on a US-only job ("200K–300K base", HIR-1002).
The posting is read as the site shows it: one stored with its HTML tags is cleaned
first (HIR-822, jobs 1587, 1157). When the posting's money says one thing, its salary is
stored with the sentence that states it (`job_facts.fill_stated_salaries`). One line per job, then the count.
Without --apply everything is rolled back: the dry run writes nothing.

Does NOT: delete a job, change any salary already stored, change any other field, call a
model, or pick between figures: a posting with one figure per level or per region, or a
range plus a higher "up to" figure, is left for the model's reading. A job with no facts
reading at all gets a row holding only its salary, under a version that keeps it queued
for its full reading, which replaces that row.

Safe to run twice: the second run finds nothing, because a filled job has a salary.

To undo: the dry run on the ticket lists every job id; for each,
`UPDATE job_facts SET salary_min = NULL, salary_max = NULL, salary_currency = NULL,
salary_period = NULL, salary_signal = NULL WHERE job_id = <id>` (and the workflow's fresh
backup has every row as it was).

    uv run python scripts/fill_stated_salary.py            # dry run: the jobs and the count
    uv run python scripts/fill_stated_salary.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.job_facts import fill_stated_salaries  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    fills = fill_stated_salaries(conn)
    for f in fills:
        print(f.line())
    if args.apply:
        conn.commit()
        print(f"\napplied: {len(fills)} job(s) given their stated salary")
    else:
        conn.rollback()
        print(
            f"\ndry run: {len(fills)} job(s) would get a salary, nothing written; re-run with --apply"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
