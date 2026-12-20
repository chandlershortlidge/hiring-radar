"""scripts/show_quota_jobs_hir765.py: lists every stored posting whose text holds a
sales-quota wording with the passage that holds it, leaves the others out, writes nothing
even with --apply, and passes the repair workflow's guard."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402
import show_quota_jobs_hir765 as script  # noqa: E402

SCRIPT = "show_quota_jobs_hir765.py"
JOBS = (
    (1, "ML Engineer", "About us\nWe train models.\nYou will NOT carry a quota.\n", None),
    (2, "Solutions Architect", "<p>This is a <b>quota-carrying</b> role.</p>", None),
    (3, "AI Sales Engineer", "Carry a revenue quota of $1M.", None),
    (4, "ML Engineer", "Our sales team carries quotas; you build models.", None),
    (5, "Solutions Architect", "This is a quota carrying role.", 2),
)


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    for job_id, title, text, dup in JOBS:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, location_raw, description_text,"
            " family, first_seen, last_seen, duplicate_of) VALUES (?, 'Acme', ?, 'x', 'Berlin',"
            " 'Berlin', ?, 'ml-engineer', '2026-12-01T00:00:00Z', '2026-12-09T00:00:00Z', ?)",
            (job_id, title, text, dup),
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


def test_lists_each_matching_posting_with_its_passage(path):
    out = run(path)
    assert "4 of 5 stored postings hold a sales-quota wording" in out
    assert "job 1: ML Engineer at Acme (Berlin), last seen 2026-12-09\n" in out
    assert "| You will NOT carry a quota." in out
    assert "We train models." not in out
    assert "job 2: Solutions Architect at Acme (Berlin)" in out
    assert "| This is a quota-carrying role." in out  # markup stripped, as the site shows it
    assert "job 3: AI Sales Engineer" in out and "[title already names a sales role]" in out
    assert "[copy of job 2]" in out
    assert "job 4" not in out  # "carries quotas" is not one of the wordings


def test_long_line_is_cut_around_the_wording():
    text = "x" * 1000 + " you carry a quota " + "y" * 1000
    (p,) = script.passages(text)
    assert "carry a quota" in p
    assert p.startswith("…") and p.endswith("…")
    assert len(p) <= script.PASSAGE_MAX + 2


def test_writes_nothing_even_with_apply(path):
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    out = run(path, "--apply")
    assert "read only: nothing written" in out
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_passes_the_repair_guard():
    assert repair_guard.check(SCRIPT) is None
