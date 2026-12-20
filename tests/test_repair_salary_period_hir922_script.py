"""scripts/repair_salary_period_hir922.py (HIR-922): a year's salary stored as monthly or
hourly pay is emptied and read again with the fixed reader; real monthly and hourly pay and
every other column are left as they are. Dry run by default; no job or row is removed."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db, job_facts

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

SCRIPT = "repair_salary_period_hir922.py"
SALARY = ("salary_min", "salary_max", "salary_currency", "salary_period", "salary_signal")
# job id -> (posting, city, stored (min, max, currency, period))
JOBS = {
    # stored wrong: read again as yearly
    1: ("Salary: €70,000 – €90,000, plus a monthly team event.", "Berlin",
        (70000, 90000, "EUR", "month")),
    2: ("Salary: €70,000 – €90,000, and our office is an hour from Berlin.", "Berlin",
        (70000, 90000, "EUR", "hour")),
    # stored wrong, and the posting now reads as no salary at all: emptied
    3: ("Salary: €70,000 – €90,000 per month.", "Berlin", (70000, 90000, "EUR", "month")),
    # real monthly and hourly pay, and a yearly salary: kept
    4: ("Salary: €4,500 per month.", "Berlin", (4500, 4500, "EUR", "month")),
    5: ("Pay: $60/hour.", "New York", (60, 60, "USD", "hour")),
    6: ("Salary: €70,000 – €90,000 per year.", "Berlin", (70000, 90000, "EUR", "year")),
}  # fmt: skip


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    for job_id, (text, city, (lo, hi, cur, per)) in JOBS.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', 'AI Engineer', 'x', ?, ?, ?,"
            " 'ai-engineer', '2026-12-16T00:00:00Z', '2026-12-16T00:00:00Z')",
            (job_id, city, city, text),
        )
        facts = job_facts.Facts(summary="Builds AI.", salary_min=lo, salary_max=hi,
                                salary_currency=cur, salary_period=per,
                                salary_signal=text)  # fmt: skip
        job_facts.store(c, job_id, facts, "f1", "m")
    c.commit()
    c.close()
    return p


def run(path, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / SCRIPT), *args],
        env={**os.environ, "HIRING_RADAR_DB": str(path)},
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def snapshot(path):
    c = db.connect(path)
    jobs = [tuple(r) for r in c.execute("SELECT * FROM job ORDER BY id")]
    facts = {r["job_id"]: dict(r) for r in c.execute("SELECT * FROM job_facts")}
    c.close()
    return jobs, facts


def listed(out):
    return {int(line.split(" · ")[0]) for line in out.splitlines() if " · " in line}


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check(SCRIPT) is None


def test_the_dry_run_lists_the_jobs_and_writes_nothing(path):
    before = snapshot(path)
    out = run(path)
    assert listed(out) == {1, 2, 3}
    assert "[dry run] 3 salaries read again" in out
    assert snapshot(path) == before


def test_apply_reads_the_wrong_ones_again_and_touches_nothing_else(path):
    jobs_before, before = snapshot(path)
    run(path, "--apply")
    jobs_after, after = snapshot(path)
    assert jobs_after == jobs_before
    assert set(after) == set(before)
    for job_id in (1, 2):
        got = tuple(after[job_id][k] for k in SALARY[:4])
        assert got == (70000, 90000, "EUR", "year")
        assert after[job_id]["salary_signal"] in JOBS[job_id][0]
    assert all(after[3][k] is None for k in SALARY)
    for job_id in (4, 5, 6):
        assert after[job_id] == before[job_id]
    for job_id in (1, 2, 3):
        rest = {k: v for k, v in after[job_id].items() if k not in SALARY}
        assert rest == {k: v for k, v in before[job_id].items() if k not in SALARY}
    assert listed(run(path)) == set()  # safe to run twice
