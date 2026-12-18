"""scripts/remove_bare_deployment_hir185.py: the eight bare "deployment" mentions of
`ai-deployment` go, every other mention stays, and a changed quote is skipped."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import remove_bare_deployment_hir185 as script  # noqa: E402
import repair_guard  # noqa: E402

SCRIPT = "remove_bare_deployment_hir185.py"
# A job that names a model keeps the skill; another skill on a listed job stays too.
KEPT = [
    (500, "ai-deployment", "model deployment"),
    (18, "mlops", "deployment"),
    (420, "model-serving", "serving and inference"),
]


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    for job_id in [*script.WRONG, 500]:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen) VALUES (?, 'Acme', 'ML Engineer', 'x', 'Berlin',"
            " 'Berlin', 'text', 'ml-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id,),
        )
    rows = [(j, "ai-deployment", q) for j, q in script.WRONG.items()] + KEPT
    for job_id, skill, quote in rows:
        c.execute(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
            " taxonomy_version, extractor_version) VALUES (?, ?, 'required', ?, 9, 'e1')",
            (job_id, skill, quote),
        )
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


def mentions(path):
    c = db.connect(path)
    out = sorted(
        (r["job_id"], r["skill_id"], r["raw_text"])
        for r in c.execute("SELECT job_id, skill_id, raw_text FROM skill_mention")
    )
    c.close()
    return out


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check(SCRIPT) is None


def test_the_dry_run_names_the_eight_and_writes_nothing(path):
    before = mentions(path)
    out = run(path)
    assert out.count("[dry run] ") == 9
    assert out.count(" · removed · ") == 8
    assert "[dry run] 329 · removed · required · 'deployment at scale'" in out
    assert out.endswith("[dry run] ai-deployment: 9 jobs before, 1 after\n")
    assert mentions(path) == before


def test_apply_removes_the_eight_and_nothing_else(path):
    run(path, "--apply")
    assert mentions(path) == sorted(KEPT)
    again = run(path, "--apply")
    assert again.count("skipped: no ai-deployment mention stored") == 8
    assert mentions(path) == sorted(KEPT)


def test_a_changed_quote_is_skipped(path):
    c = db.connect(path)
    c.execute(
        "UPDATE skill_mention SET raw_text = 'ML model deployment'"
        " WHERE job_id = 213 AND skill_id = 'ai-deployment'"
    )
    c.commit()
    c.close()
    out = run(path, "--apply")
    assert "213 · skipped: its quote is 'ML model deployment'" in out
    assert (213, "ai-deployment", "ML model deployment") in mentions(path)
    assert out.endswith("ai-deployment: 9 jobs before, 2 after\n")
