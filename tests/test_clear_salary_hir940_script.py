"""scripts/clear_salary_hir940.py: job 2979's total pay is taken off, no other job is
touched, and neither the fill script nor a new model reading puts it back. The fill script
gives the seven Google jobs of the ticket their stated base pay."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db, job_facts
from tests.test_pay_text import DURLSTON, GOOGLE, google_posting

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

SCRIPT = "clear_salary_hir940.py"
TOTAL = {
    "salary_min": None,
    "salary_max": 750000,
    "salary_currency": "GBP",
    "salary_period": "year",
    "salary_signal": "Up to £750k+",
}


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    jobs = {2979: ("Amsterdam", DURLSTON), 2980: ("Amsterdam", DURLSTON)}
    jobs |= {i: (GOOGLE[i][1], google_posting(i)[0]) for i in GOOGLE}
    for job_id, (city, text) in jobs.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', 'ML Researcher', 'x', ?, ?, ?,"
            " 'ml-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, city, city, text),
        )
        # 2980 is the same posting with the same pay: proof that only 2979 is touched.
        pay = TOTAL if job_id in (2979, 2980) else {}
        job_facts.store(c, job_id, job_facts.Facts(summary="Builds.", **pay), "f1", "m")
    c.commit()
    c.close()
    return p


def run(path, script, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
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


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check(SCRIPT) is None


def test_the_dry_run_names_the_job_and_writes_nothing(path):
    before = snapshot(path)
    out = run(path, SCRIPT)
    assert out == '[dry run] 2979 · up to 750,000 GBP a year · emptied · "Up to £750k+"\n'
    assert snapshot(path) == before


def test_apply_empties_that_salary_and_nothing_else(path):
    jobs, facts = snapshot(path)
    run(path, SCRIPT, "--apply")
    facts[2979] |= dict.fromkeys(TOTAL)
    assert snapshot(path) == (jobs, facts)
    assert "skipped" in run(path, SCRIPT, "--apply")
    assert snapshot(path) == (jobs, facts)


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE job_facts SET salary_max = 200000 WHERE job_id = 2979",
        "UPDATE job_facts SET salary_min = 500000 WHERE job_id = 2979",
        "UPDATE job_facts SET salary_currency = 'EUR' WHERE job_id = 2979",
        "DELETE FROM job_facts WHERE job_id = 2979",
    ],
)
def test_other_stored_pay_is_skipped_with_a_reason(path, change):
    c = db.connect(path)
    c.execute(change)
    c.commit()
    c.close()
    before = snapshot(path)
    assert "2979 · skipped: " in run(path, SCRIPT, "--apply")
    assert snapshot(path) == before


def test_the_fill_gives_the_seven_their_pay_and_leaves_2979_empty(path):
    run(path, SCRIPT, "--apply")
    run(path, "fill_stated_salary.py", "--apply")
    facts = snapshot(path)[1]
    for job_id, (_, _, want) in GOOGLE.items():
        got = tuple(facts[job_id][k] for k in ("salary_min", "salary_max", "salary_currency"))
        assert got == want
        assert facts[job_id]["salary_period"] == "year"
    assert all(facts[2979][k] is None for k in TOTAL)


@pytest.mark.parametrize("quote", ["Up to £750k+", "£750k+ TC"])
def test_a_new_model_reading_does_not_put_it_back(quote):
    facts = job_facts.parse_facts(
        {"summary": "Builds.", **TOTAL, "salary_signal": quote}, DURLSTON, ["Amsterdam"]
    )
    assert facts.salary_max is None and facts.salary_signal is None
