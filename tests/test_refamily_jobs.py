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


# HIR-688: the jobs the 2026-12-07 audit names, as stored (id → title, stored family,
# family after the repair), and the suspects that stay because the posting builds AI or
# the title is an "Applied AI" one, outside the ticket.
HIR_688_MOVES = {
    203: ("Operations Engineer (m/w/d) Data & KI-Plattform", "ai-engineer", "software-engineer"),
    1177: ("Senior Test Engineer - AI Process Automation", "ai-engineer", "software-engineer"),
    360: ("Azure Plattform Engineer mit AI", "ai-engineer", "software-engineer"),
    304: (
        "Senior Software Engineer (Agentic Search) – Web Rendering (Chromium)",
        "ai-engineer",
        "software-engineer",
    ),
    1411: ("Helix AI Engineer, Android", "ai-engineer", "software-engineer"),
    1873: ("AI Dev Ops Engineer", "ai-engineer", "software-engineer"),
    1318: ("Senior Software Engineer (ML QA)", "ai-engineer", "software-engineer"),
    3150: (
        "Senior ML Acceleration SoC Engineer - HW/SW Co-Design",
        "ai-engineer",
        "software-engineer",
    ),
    3003: ("Quality Systems Engineer - AI Transformation", "ai-engineer", "software-engineer"),
    2003: ("AI Security Engineer – Identity", "ai-engineer", "software-engineer"),
    3393: ("ML Ops Engineer, Machine Learning & AI", "ai-engineer", "ml-platform"),
    3471: ("Sovereign AI Infrastructure Reliability Engineer", "ai-engineer", "ml-platform"),
    3233: ("Senior ML Ops Engineer (Experiences)", "ai-engineer", "ml-platform"),
    2705: ("ML Ops Engineer: Build Production-Ready Pipelines", "ai-engineer", "ml-platform"),
}
HIR_688_KEPT = {
    2274: ("Android Full-stack AI Engineer - Remote (Europe)", "ai-engineer"),
    1922: ("Remote/Hybrid Android Full-Stack AI Engineer (ML/LLM)", "ai-engineer"),
    3360: ("Staff DevEx Engineer: AI-Powered CI/CD", "ai-engineer"),
    1939: ("SDET - AI/ML Quality Engineering", "ai-engineer"),
    2957: ("AI Test Automation Engineer (m/f/d)", "ai-engineer"),
    1669: ("Early in Career - AI Test Engineer", "ai-engineer"),
    2994: ("Hardware ML Engineer for Custom AI Accelerators", "ml-engineer"),
    2768: ("AI SOC Engineer", "ai-engineer"),
    1338: ("Applied AI Engineer, Site Reliability Engineer - EMEA", "forward-deployed-engineer"),
    1339: (
        "Applied AI Engineer, ML Infrastructure Engineer / Devops - EMEA",
        "forward-deployed-engineer",
    ),
    1917: ("Security Engineer, Applied AI", "ai-engineer"),
    1693: ("Privacy Security Engineer, Privacy and Data Protection - Applied AI", "ai-engineer"),
}


@pytest.fixture
def path_688(tmp_path):
    p = tmp_path / "copy688.db"
    c = db.connect(p)
    db.migrate(c)
    rows = [(i, t, f) for i, (t, f, _) in HIR_688_MOVES.items()]
    rows += [(i, t, f) for i, (t, f) in HIR_688_KEPT.items()]
    for job_id, title, family in rows:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, family,"
            " first_seen, last_seen) VALUES (?, 'Acme', ?, 'x', 'Berlin', 'jd', ?,"
            " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, title, family),
        )
    c.commit()
    c.close()
    return p


def test_hir_688_dry_run_lists_every_ticket_job_and_none_of_the_kept_ones(path_688):
    before = families(path_688)
    out = run(path_688)
    for job_id, (_, old, new) in HIR_688_MOVES.items():
        assert f"{job_id} · " in out and f"{old} → {new}" in out
    listed = {line.split(" · ")[0] for line in out.splitlines() if " · " in line}
    assert not listed & {str(i) for i in HIR_688_KEPT}
    assert f"dry run: {len(HIR_688_MOVES)} job(s) would move" in out
    assert families(path_688) == before


def test_hir_688_apply_moves_the_ticket_jobs_and_keeps_the_rest(path_688):
    assert f"applied: {len(HIR_688_MOVES)} job(s) moved" in run(path_688, "--apply")
    after = families(path_688)
    assert len(after) == len(HIR_688_MOVES) + len(HIR_688_KEPT)
    assert {i: after[i] for i in HIR_688_MOVES} == {
        i: new for i, (_, _, new) in HIR_688_MOVES.items()
    }
    assert {i: after[i] for i in HIR_688_KEPT} == {i: f for i, (_, f) in HIR_688_KEPT.items()}
    assert "dry run: 0 job(s)" in run(path_688)
