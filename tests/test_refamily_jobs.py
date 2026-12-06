"""scripts/refamily_jobs.py (HIR-536): stored jobs take the family today's title rule
gives them, through a script the repair workflow can run. Dry run by default, --apply
writes, no job is ever removed."""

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

# Tracked jobs of the 2026-12-04 audit, as stored: id → (title, stored family, family after).
TRACKED = {
    715: (
        "DevOps Engineer (m/f/d) | Legal AI Tech Scale-up | Full Remote",
        "ai-engineer",
        "software-engineer",
    ),
    1324: ("Android Software Engineer - AI Finance Agent", "ai-engineer", "software-engineer"),
    1326: ("Android Developer - AI Finance Agent", "ai-engineer", "software-engineer"),
    1328: ("Mobile Developer - AI Finance Agent", "ai-engineer", "software-engineer"),
    1118: (
        "Solutions Engineer Machine Learning (all genders) - Hybrid, Berlin/Frankfurt",
        "ai-engineer",
        "forward-deployed-engineer",
    ),
    222: (
        "AI Solutions Engineer (m/w/d) mit Fokus auf AWS/Bedrock",
        "ai-engineer",
        "forward-deployed-engineer",
    ),
    2849: (
        "Staff DevOps Engineer - Platform Engineering (AI Security)",
        "ml-platform",
        "software-engineer",
    ),
}
STAYS = (9001, "Senior Machine Learning Engineer", "ml-engineer")


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    for job_id, (title, family, _) in [*TRACKED.items(), (STAYS[0], STAYS[1:] + (None,))]:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, family,"
            " first_seen, last_seen) VALUES (?, 'Acme', ?, 'x', 'Berlin', 'jd', ?,"
            " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, title, family),
        )
    c.commit()
    c.close()
    return p


def run(path, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "refamily_jobs.py"), *args],
        env={**os.environ, "HIRING_RADAR_DB": str(path)},
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def families(path):
    with sqlite3.connect(path) as c:
        return dict(c.execute("SELECT id, family FROM job"))


def test_dry_run_lists_715_1324_1326_1328_1118_222_2849_and_writes_nothing(path):
    before = families(path)
    out = run(path)
    for job_id, (_, old, new) in TRACKED.items():
        assert f"{job_id} · " in out and f"{old} → {new}" in out
    assert f"{STAYS[0]} · " not in out
    assert f"dry run: {len(TRACKED)} job(s) would move" in out
    assert families(path) == before


def test_apply_moves_the_tracked_jobs_keeps_every_job_and_a_second_run_finds_nothing(path):
    assert f"applied: {len(TRACKED)} job(s) moved" in run(path, "--apply")
    after = families(path)
    assert len(after) == len(TRACKED) + 1
    assert {i: after[i] for i in TRACKED} == {i: new for i, (_, _, new) in TRACKED.items()}
    assert after[STAYS[0]] == STAYS[2]
    assert "dry run: 0 job(s)" in run(path)


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("refamily_jobs.py") is None
