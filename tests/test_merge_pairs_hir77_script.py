"""scripts/merge_pairs_hir77.py (HIR-77): the nine named pairs stored twice are folded into
one job each. Dry run by default, --apply writes, no job is ever removed, and a pair that is
already one job, or no longer the same company and title, is left alone."""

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

JD = "AI Engineer. Python, LLM applications, RAG pipelines and vector databases. Berlin."


def add(c, job_id, company, title, when, *, duplicate_of=None, url=None):
    c.execute(
        "INSERT INTO job (id, company, title, title_key, city, description_text,"
        " first_seen, last_seen, duplicate_of) VALUES (?,?,?,'x','Berlin',?,?,?,?)",
        (job_id, company, title, JD, when, when, duplicate_of),
    )
    c.execute(
        "INSERT INTO job_source (job_id, source, url, first_seen, last_seen) VALUES (?,?,?,?,?)",
        (job_id, "url", url or f"https://x/{job_id}", when, when),
    )
    c.execute(
        "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
        " taxonomy_version, extractor_version) VALUES (?,'python','required','python',3,'v1')",
        (job_id,),
    )


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    # commercetools: one posting from two boards, one second apart; 2 came first.
    add(c, 2, "commercetools", "AI Engineer (m/f/x)", "2026-10-28T10:00:00Z")
    add(c, 16, "commercetools GmbH", "AI Engineer (m/f/x)", "2026-10-28T10:00:01Z")
    # Nebius: already folded by the general clean-up.
    add(c, 196, "Nebius", "Senior ML Engineer", "2026-10-29T10:00:00Z")
    add(c, 219, "Nebius", "Senior ML Engineer", "2026-10-30T10:00:00Z", duplicate_of=196)
    # eGroup: 240 has since been retitled, so the pair is no longer one posting.
    add(c, 77, "eGroup", "AI Product Engineer (f/m/d)", "2026-10-29T10:00:00Z")
    add(c, 240, "eGroup", "Data Engineer (f/m/d)", "2026-10-30T10:00:00Z")
    # A job no pair names, with the same title as the commercetools pair.
    add(c, 900, "commercetools", "AI Engineer (m/f/x)", "2026-11-20T10:00:00Z")
    c.commit()
    c.close()
    return p


def run(path, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "merge_pairs_hir77.py"), *args],
        env={**os.environ, "HIRING_RADAR_DB": str(path)},
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def state(path):
    with sqlite3.connect(path) as c:
        return {
            "jobs": dict(c.execute("SELECT id, duplicate_of FROM job")),
            "sources": sorted(c.execute("SELECT job_id, url FROM job_source")),
            "skills": sorted(r[0] for r in c.execute("SELECT job_id FROM skill_mention")),
        }


def test_dry_run_lists_every_pair_and_writes_nothing(path):
    before = state(path)
    out = run(path)
    assert "#16 commercetools GmbH · AI Engineer (m/f/x) → merged into #2" in out
    assert "#196 / #219: already one job (#219 is retired into #196)" in out
    assert "#77 / #240: skipped, no longer the same company and title" in out
    assert "#184 / #185: skipped, job #184 is not in the database" in out
    assert "dry run: 1 of 9 pair(s) would be folded, nothing written" in out
    assert state(path) == before


def test_apply_retires_the_later_copy_keeps_every_row_and_runs_twice_safely(path):
    out = run(path, "--apply")
    assert "applied: 1 of 9 pair(s) folded into one job" in out
    after = state(path)
    assert len(after["jobs"]) == 7  # nothing deleted
    assert after["jobs"][16] == 2 and after["jobs"][2] is None
    assert (2, "https://x/16") in after["sources"]  # the copy's link moved to the kept job
    assert 16 not in after["skills"]  # the copy's reading is dropped, the kept one stays
    assert 2 in after["skills"]
    # Untouched: the skipped pair and the job no pair names.
    assert after["jobs"][240] is None and after["jobs"][900] is None
    assert "#2 / #16: already one job (#16 is retired into #2)" in run(path)


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("merge_pairs_hir77.py") is None
