"""scripts/show_salary_hir558.py: prints each job's stored salary and its posting's money
lines, writes nothing even with --apply, and passes the repair workflow's guard."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db, job_facts

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

SCRIPT = "show_salary_hir558.py"
BANDS = (
    "About the role\nYou will train models.\n"
    "Level 3: $150,000 - $180,000\nLevel 4: $180,000 - $220,000\n"
    "We have 40 engineers.\n"
)


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    for job_id, text in ((597, BANDS), (428, "Pay: $180k–$400k base and equity.")):
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', 'ML Engineer', 'x', 'New York',"
            " 'New York', ?, 'ml-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, text),
        )
    pay = {
        "salary_min": 150000,
        "salary_max": 220000,
        "salary_currency": "USD",
        "salary_period": "year",
        "salary_signal": "Level 3: $150,000 - $180,000",
    }
    job_facts.store(c, 597, job_facts.Facts(summary="Builds.", **pay), "f1", "m")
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


def test_prints_stored_salary_and_money_lines(path):
    out = run(path, "597", "428", "1")
    assert "job 597: ML Engineer at Acme (New York)" in out
    assert "stored salary: 150000 - 220000 USD per year" in out
    assert "quote: 'Level 3: $150,000 - $180,000'" in out
    assert "| Level 3: $150,000 - $180,000" in out
    assert "| Level 4: $180,000 - $220,000" in out
    assert "40 engineers" not in out
    assert "job 428" in out and "no facts reading yet" in out
    assert "| Pay: $180k–$400k base and equity." in out
    assert "job 1: no such job" in out


def test_writes_nothing_even_with_apply(path):
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    out = run(path, "--apply")
    assert "read only: nothing written" in out
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_passes_the_repair_guard():
    assert repair_guard.check(SCRIPT) is None


def test_long_line_preserves_matched_figures():
    import show_salary_hir558

    long_line = "We build things. " * 30 + "The base salary range is $150,000 - $220,000 per year."
    lines = show_salary_hir558.pay_lines(long_line)
    assert len(lines) == 1
    assert len(lines[0]) <= show_salary_hir558.LINE_MAX
    assert "$150,000" in lines[0] and "$220,000" in lines[0]


def test_standalone_level_labels_are_preserved():
    import show_salary_hir558

    text = (
        "The national base pay ranges for this position.\n\n"
        "I4\n\n$124,100—$182,500 USD\n\n"
        "I5\n\n$152,000—$223,500 USD\n\n"
        "I6\n\n$184,300—$271,000 USD\n"
    )
    lines = show_salary_hir558.pay_lines(text)
    assert lines == [
        "I4: $124,100—$182,500 USD",
        "I5: $152,000—$223,500 USD",
        "I6: $184,300—$271,000 USD",
    ]


def test_figure_crossing_line_max_is_not_truncated():
    import show_salary_hir558

    line = "a" * 397 + "$150,000 per year"
    lines = show_salary_hir558.pay_lines(line)
    assert len(lines) == 1
    assert len(lines[0]) <= show_salary_hir558.LINE_MAX
    assert "$150,000" in lines[0]
