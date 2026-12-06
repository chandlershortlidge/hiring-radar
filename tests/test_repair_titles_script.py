"""scripts/repair_titles.py (HIR-580): the stored-title repair as a script the repair
workflow can run. Dry run by default, --apply writes, no job is ever removed."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app import db

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

JD = (
    "AI Engineer. Requirements: 3+ years Python, experience with LLM applications, RAG "
    "pipelines and vector databases. Nice to have: Kubernetes, AWS. We build agents in Berlin."
)

# The tracked titles of the 2026-12-04 audit, by job id: (stored, tidied).
TRACKED = {
    2138: ("Senior AI Engineer · View role", "Senior AI Engineer"),
    713: ("Senior) AI Engineer; m/f/d Remote", "(Senior) AI Engineer (m/f/d)"),
    2245: ("Staff ML Engineer | up to €180k", "Staff ML Engineer"),
}
UNTOUCHED = (9001, "Research Scientist, Post-Training")


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    for job_id, (title, _) in [*TRACKED.items(), (UNTOUCHED[0], (UNTOUCHED[1], None))]:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', ?, 'x', 'Berlin', 'Berlin', ?,"
            " 'ai-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, title, JD),
        )
    c.commit()
    c.close()
    return p


def run(path, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "repair_titles.py"), *args],
        env={**os.environ, "HIRING_RADAR_DB": str(path)},
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def titles(path):
    with sqlite3.connect(path) as c:
        return dict(c.execute("SELECT id, title FROM job"))


def test_dry_run_lists_2138_713_2245_and_writes_nothing(path):
    before = titles(path)
    out = run(path)
    for job_id in TRACKED:
        assert f"{job_id} · " in out
    assert f"{UNTOUCHED[0]} · " not in out
    assert "dry run: 3 title(s) would change" in out
    assert titles(path) == before


def test_apply_tidies_2138_713_2245_keeps_every_job_and_a_second_run_finds_nothing(path):
    out = run(path, "--apply")
    assert "applied: 3 title(s) tidied" in out
    after = titles(path)
    assert len(after) == len(TRACKED) + 1
    assert {i: after[i] for i in TRACKED} == {i: new for i, (_, new) in TRACKED.items()}
    assert after[UNTOUCHED[0]] == UNTOUCHED[1]
    assert "dry run: 0 title(s)" in run(path)


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("repair_titles.py") is None
