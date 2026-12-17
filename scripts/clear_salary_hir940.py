"""One-off (HIR-940): empty the stored salary of job 2979, which is total pay, not base pay.

Run through the repair workflow (`.github/workflows/repair.yml`, HIR-574).

2979 Durlston Partners "Machine Learning Researcher – HFT" (Amsterdam) is stored with up to
750,000 GBP a year. Its posting says "£750k+ TC" (total compensation) and "Up to £750k+".

Does: set the five salary columns of that one job to NULL, only while they still hold up to
750,000 GBP a year; otherwise the line says "skipped" and why. Nothing puts the figure back:
the rule-based reader and `fill_stated_salary.py` read no pay in this posting, and a new
reading by the model that gives it is dropped (`pay_text.states_total_pay`).

Does NOT: touch any other job or column, remove a job or a row, or call a model. The broad
clean-up (`clear_loose_salary.py`) is not used: it would empty correct salaries (HIR-896).

Safe to run twice: the second run skips the job. The dry run prints the quote it removes.

Undo, with that quote: `UPDATE job_facts SET salary_max = 750000, salary_currency = 'GBP',
salary_period = 'year', salary_signal = '<quote>' WHERE job_id = 2979`.

    uv run python scripts/clear_salary_hir940.py            # dry run
    uv run python scripts/clear_salary_hir940.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402

JOB_ID = 2979
WRONG = (None, 750_000, "GBP", "year")


def clear(conn) -> str:
    """Empty the job's salary when it is the wrong one; the line to print. Does not commit."""
    r = conn.execute(
        "SELECT salary_min, salary_max, salary_currency, salary_period, salary_signal"
        " FROM job_facts WHERE job_id = ?",
        (JOB_ID,),
    ).fetchone()
    if r is None:
        return f"{JOB_ID} · skipped: no stored facts for this job"
    stored = tuple(r)[:4]
    if stored != WRONG:
        return f"{JOB_ID} · skipped: its stored pay is {stored}, not {WRONG}"
    conn.execute(
        "UPDATE job_facts SET salary_min = NULL, salary_max = NULL, salary_currency = NULL,"
        " salary_period = NULL, salary_signal = NULL WHERE job_id = ?",
        (JOB_ID,),
    )
    return f'{JOB_ID} · up to 750,000 GBP a year · emptied · "{r["salary_signal"]}"'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    line = clear(conn)
    if args.apply:
        conn.commit()
    else:
        conn.rollback()
    print(("" if args.apply else "[dry run] ") + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
