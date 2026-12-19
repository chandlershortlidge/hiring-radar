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


# HIR-701: the jobs the 2026-12-08 audit names, plus the other stored titles that open with
# "Security Engineer", as stored (id → title, stored family, family after the repair), and
# stored titles near the new words that stay.
SWE = "software-engineer"
#
# Follow-up (the 2026-12-08 repair dry run, every posting read): six security titles whose
# main work is securing AI systems stay in the AI track; 2928 leaves.
HIR_701_MOVES = {
    3550: ("Lead IoT, Edge AI & Linux Device Engineer", "ai-engineer", SWE),
    3216: ("DATA AI ENGINEER (M/F/D) || AZURE DATABRICKS / LAKEHOUSE", "ai-engineer", SWE),
    3450: (
        "Senior Full Stack Software Engineer – React, Node.js, TypeScript + AI",
        "ai-engineer",
        SWE,
    ),
    997: ("SAP SD Developer (ABAP) – AI Integration (f/m/d)", "ai-engineer", SWE),
    3495: ("AI-Native Software Engineer, Paid Expert Panel", "ai-engineer", SWE),
    1436: ("Security Engineer, GRC Frameworks & AI Governance", "ai-engineer", SWE),
    2928: ("Senior Full-stack Engineer (React/Python) | AI-native Scale-up", "ai-engineer", SWE),
}
HIR_701_KEPT = {
    3560: ("AI Security Engineer – Azure & GCP (Relocation Provided)", "ai-engineer"),
    3566: ("Staff / Principal Security Engineer, AI Safety and Security", "ai-engineer"),
    936: ("Security Engineer, AI Platform", "ai-engineer"),
    2207: ("Senior Security Engineer, AI & Application Security", "ai-engineer"),
    3053: ("Security Engineer (AI Red Team)", "ai-engineer"),
    448: ("Security Engineer, Agent Security", "ai-engineer"),
    989: ("AI Security Engineer", "ai-engineer"),
    3387: ("AI Security Engineer: Secure Agents, Platforms & Infrastructure", "ai-engineer"),
    1917: ("Security Engineer, Applied AI", "ai-engineer"),
    551: ("Security Engineer / Research Engineer, RL Security", "research"),
    3496: ("Production AI Engineer, Customer-Embedded Systems", "ai-engineer"),
    1090: ("SAP Senior Consultant / Data & AI Engineer (w/m/d)", "ai-engineer"),
    3434: ("AI Full Stack Engineer (m/w/d)", "ai-engineer"),
    2860: ("Senior Full Stack Developer – Python, Angular & AI/LLM", "ai-engineer"),
}


@pytest.fixture
def path_701(tmp_path):
    p = tmp_path / "copy701.db"
    c = db.connect(p)
    db.migrate(c)
    rows = [(i, t, f) for i, (t, f, _) in HIR_701_MOVES.items()]
    rows += [(i, t, f) for i, (t, f) in HIR_701_KEPT.items()]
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


def test_hir_701_dry_run_lists_every_ticket_job_and_none_of_the_kept_ones(path_701):
    before = families(path_701)
    out = run(path_701)
    for job_id, (_, old, new) in HIR_701_MOVES.items():
        assert f"{job_id} · " in out and f"{old} → {new}" in out
    listed = {line.split(" · ")[0] for line in out.splitlines() if " · " in line}
    assert not listed & {str(i) for i in HIR_701_KEPT}
    assert f"dry run: {len(HIR_701_MOVES)} job(s) would move" in out
    assert families(path_701) == before


def test_hir_701_apply_moves_the_ticket_jobs_and_keeps_the_rest(path_701):
    assert f"applied: {len(HIR_701_MOVES)} job(s) moved" in run(path_701, "--apply")
    after = families(path_701)
    assert len(after) == len(HIR_701_MOVES) + len(HIR_701_KEPT)
    assert {i: after[i] for i in HIR_701_MOVES} == {
        i: new for i, (_, _, new) in HIR_701_MOVES.items()
    }
    assert {i: after[i] for i in HIR_701_KEPT} == {i: f for i, (_, f) in HIR_701_KEPT.items()}
    assert "dry run: 0 job(s)" in run(path_701)


# HIR-719: the jobs the 2026-12-09 audit names, as stored (id → title, stored family,
# family after the repair), and the real AI roles and near titles that stay. 1689 ("Senior
# Software Engineer (Machine Learning)") is data engineering on its posting but stays: its
# title names an ML role, and the rule reads only titles (a known limit).
HIR_719_MOVES = {
    247: ("ML Research Engineer PyTorch Expert", "research", SWE),
    2618: ("ML Research Scientist - PhD", "research", SWE),
    346: ("Senior Software Engineer — Agentic Coding", "ai-engineer", SWE),
    352: ("KI Prompt Engineer/AI Consultant (m/w/d) - 100% remote", "ai-engineer", SWE),
    2071: ("Product Engineer - AI Finance", "ai-engineer", SWE),
    812: ("Senior Data and Cloud Engineer, AI for Science", "ai-engineer", SWE),
    124: (
        "Qualitätsingenieur KI-Fokus / Quality Engineer (AI-augmented) (m/w/d) IT-Consulting",
        "ai-engineer",
        SWE,
    ),
    969: (
        "70% remote: AI Infrastructure Engineer (w/m/d) für on-prem Infrastruktur",
        "ai-engineer",
        SWE,
    ),
}
HIR_719_KEPT = {
    1689: ("Senior Software Engineer (Machine Learning)", "ai-engineer"),
    1996: ("AI Native Engineer – Quality & Testing", "ai-engineer"),
    1824: ("Staff Software Engineer, Applied AI", "ai-engineer"),
    3217: ("ML Scientist - Adversarial Robustness", "ml-engineer"),
    3212: (
        "Full Stack Software Engineer - AI-Driven Development & Agentic Coding (m/w/d)",
        "ai-engineer",
    ),
    233: ("Product Engineer, AI", "ai-engineer"),
    1329: ("Full Stack Software Engineer - AI Finance Agent", "ai-engineer"),
    1350: ("AI Scientist - (Internship, Masters or Phd)", "research"),
}


@pytest.fixture
def path_719(tmp_path):
    p = tmp_path / "copy719.db"
    c = db.connect(p)
    db.migrate(c)
    rows = [(i, t, f) for i, (t, f, _) in HIR_719_MOVES.items()]
    rows += [(i, t, f) for i, (t, f) in HIR_719_KEPT.items()]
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


def test_hir_719_dry_run_lists_every_ticket_job_and_none_of_the_kept_ones(path_719):
    before = families(path_719)
    out = run(path_719)
    for job_id, (_, old, new) in HIR_719_MOVES.items():
        assert f"{job_id} · " in out and f"{old} → {new}" in out
    listed = {line.split(" · ")[0] for line in out.splitlines() if " · " in line}
    assert not listed & {str(i) for i in HIR_719_KEPT}
    assert f"dry run: {len(HIR_719_MOVES)} job(s) would move" in out
    assert families(path_719) == before


def test_hir_719_apply_moves_the_ticket_jobs_keeps_the_rest_and_deletes_nothing(path_719):
    assert f"applied: {len(HIR_719_MOVES)} job(s) moved" in run(path_719, "--apply")
    after = families(path_719)
    assert len(after) == len(HIR_719_MOVES) + len(HIR_719_KEPT)
    assert {i: after[i] for i in HIR_719_MOVES} == {
        i: new for i, (_, _, new) in HIR_719_MOVES.items()
    }
    assert {i: after[i] for i in HIR_719_KEPT} == {i: f for i, (_, f) in HIR_719_KEPT.items()}
    assert "dry run: 0 job(s)" in run(path_719)


# HIR-744: the jobs the 2026-12-10 audit names, as stored (id → employer, title, link,
# stored family, family after the repair). Gig platforms' postings leave the AI families
# whatever the title; Mercor's own staff jobs, on its careers board, keep theirs, as do the
# same titles at a normal employer.
HIR_744_MOVES = {
    3806: (
        "DataAnnotation",
        "Remote Backend Engineer For Ai Systems & Impact - $50 - $100 An Hour - Remote",
        "https://nl.jooble.org/jdp/8710824516464982273",
        "ai-engineer",
        SWE,
    ),
    3217: (
        "Mercor",
        "ML Scientist - Adversarial Robustness",
        "https://de.talent.com/view?id=648648618463854835",
        "ml-engineer",
        SWE,
    ),
    1040: (
        "Mercor",
        "ML Engineer - Model Evaluation",
        "https://trabajos.univision.com/job/23-16275_117c50a42",
        "ml-engineer",
        SWE,
    ),
    1207: (
        "Alignerr",
        "Principal Python Engineer — ML Infrastructure",
        "https://nl.linkedin.com/jobs/view/4490841133",
        "ml-platform",
        SWE,
    ),
    1835: (
        "Alignerr",
        "Senior Software Engineer: Agentic AI Coding (Remote)",
        "https://www.jobleads.com/nl/job/e55e25a17d30738f53a9dc8547b5a7778",
        "ai-engineer",
        SWE,
    ),
    3760: (
        "Lenovo",
        "AI Engineering Ecosystem & Systems Administrator",
        "https://www.indeed.com/viewjob?jk=0d35db5ec5541b20",
        "ai-engineer",
        SWE,
    ),
    3750: (
        "TikTok USDS Joint Venture",
        "Machine Learning Infrastructure Engineer, Recommendations and Search",
        "https://www.linkedin.com/jobs/view/4499425087",
        "ai-engineer",
        "ml-platform",
    ),
}
HIR_744_KEPT = {
    626: (
        "Mercor",
        "Research Engineer - Environments, Data and Post-Training",
        "https://jobs.ashbyhq.com/mercor/97b8c17e-e438-4b61-bab1-9ae18e2c3f34",
        "research",
    ),
    635: (
        "Mercor",
        "AI Infrastructure Engineer",
        "https://jobs.ashbyhq.com/mercor/799ecfcc-4258-4075-8b11-12fc64fb2868",
        "ai-engineer",
    ),
    9101: ("Acme", "ML Scientist - Adversarial Robustness", "https://x/9101", "ml-engineer"),
    9102: (
        "Acme",
        "Principal Python Engineer — ML Infrastructure",
        "https://x/9102",
        "ml-platform",
    ),
    528: (
        "Anthropic",
        "Machine Learning Infrastructure Engineer, Safeguards Research",
        "https://job-boards.greenhouse.io/anthropic/jobs/5364804008",
        "research",
    ),
}


@pytest.fixture
def path_744(tmp_path):
    p = tmp_path / "copy744.db"
    c = db.connect(p)
    db.migrate(c)
    rows = [(i, co, t, u, f) for i, (co, t, u, f, _) in HIR_744_MOVES.items()]
    rows += [(i, co, t, u, f) for i, (co, t, u, f) in HIR_744_KEPT.items()]
    for job_id, company, title, url, family in rows:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, family,"
            " first_seen, last_seen) VALUES (?, ?, ?, 'x', 'Berlin', 'jd', ?,"
            " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, company, title, family),
        )
        c.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, 'url', ?, ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
            (job_id, str(job_id), url),
        )
    c.commit()
    c.close()
    return p


def test_hir_744_dry_run_lists_every_ticket_job_and_none_of_the_kept_ones(path_744):
    before = families(path_744)
    out = run(path_744)
    for job_id, (_, _, _, old, new) in HIR_744_MOVES.items():
        assert f"{job_id} · " in out and f"{old} → {new}" in out
    listed = {line.split(" · ")[0] for line in out.splitlines() if " · " in line}
    assert not listed & {str(i) for i in HIR_744_KEPT}
    assert f"dry run: {len(HIR_744_MOVES)} job(s) would move" in out
    assert families(path_744) == before


def test_hir_744_apply_moves_the_ticket_jobs_keeps_the_rest_and_leaves_no_drift(path_744):
    from app import invariants

    assert f"applied: {len(HIR_744_MOVES)} job(s) moved" in run(path_744, "--apply")
    after = families(path_744)
    assert len(after) == len(HIR_744_MOVES) + len(HIR_744_KEPT)
    assert {i: after[i] for i in HIR_744_MOVES} == {
        i: new for i, (*_, new) in HIR_744_MOVES.items()
    }
    assert {i: after[i] for i in HIR_744_KEPT} == {i: v[-1] for i, v in HIR_744_KEPT.items()}
    assert "dry run: 0 job(s)" in run(path_744)
    c = db.connect(path_744)
    assert invariants.family_drift(c) == []


def test_hir_744_a_mercor_job_also_seen_on_its_careers_board_is_a_real_job(path_744):
    """A Mercor job with one link on a job board and one on Mercor's own careers board is a
    staff job: any link on the board is enough."""
    c = db.connect(path_744)
    c.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (3217, 'ashby', 'm1', 'https://jobs.ashbyhq.com/mercor/abc',"
        " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')"
    )
    c.commit()
    c.close()
    out = run(path_744)
    assert "3217 · " not in out
    assert f"dry run: {len(HIR_744_MOVES) - 1} job(s) would move" in out


# HIR-938: the jobs the 2026-12-16 audit names, as stored (id → employer, title, stored
# family, family after the repair), 495 (the other open programme manager), and the jobs
# next to them that stay. 2957 is in the ticket's list but builds AI agents (HIR-688).
FDE = "forward-deployed-engineer"
HIR_938_MOVES = {
    4308: (
        "Prolific",
        "AI Engineer/ML Engineer - Senior Developers - AI Training",
        "ml-engineer",
        SWE,
    ),
    4305: ("Begun", "AI Tools & Models Engineer", "ai-engineer", SWE),
    2838: ("Begun", "Remote Part-Time Head of AI Engineering & Documentation", "ai-engineer", SWE),
    4296: (
        "Advanced Micro Devices",
        "Linux Compute Engineer: AI Workload Automation",
        "ai-engineer",
        SWE,
    ),
    4344: ("Reply", "Test Automation Engineer AI (m/w/d)", "ai-engineer", SWE),
    4357: (
        "Databricks",
        "Senior Technical Program Manager, Forward Deployed Engineering",
        FDE,
        SWE,
    ),
    495: (
        "OpenAI",
        "Technical Program Manager, Global Programs — Applied AI Engineering",
        FDE,
        SWE,
    ),
    4355: ("OpenAI", "Data Scientist, Forward Deployed Engineering", FDE, "data-scientist"),
    4319: ("Grainger", "Senior ML & Optimization Engineer", "ai-engineer", "ml-engineer"),
}
HIR_938_KEPT = {
    2957: ("SThree", "AI Test Automation Engineer (m/f/d)", "ai-engineer"),
    1996: ("Accenture", "AI Native Engineer – Quality & Testing", "ai-engineer"),
    1669: ("PaloAlto Networks", "Early in Career - AI Test Engineer", "ai-engineer"),
    140: ("Intercom", "Forward Deployed Data Scientist", FDE),
    9201: ("Prolific", "AI Research Engineer", "research"),
}


def test_hir_938_the_repair_moves_the_ticket_jobs_keeps_the_rest_and_leaves_no_drift(tmp_path):
    from app import invariants

    p = tmp_path / "copy938.db"
    c = db.connect(p)
    db.migrate(c)
    rows = [(i, *v[:3]) for i, v in [*HIR_938_MOVES.items(), *HIR_938_KEPT.items()]]
    for job_id, company, title, family in rows:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, family,"
            " first_seen, last_seen) VALUES (?, ?, ?, 'x', 'Berlin', 'jd', ?,"
            " '2026-12-16T00:00:00Z', '2026-12-16T00:00:00Z')",
            (job_id, company, title, family),
        )
    c.commit()
    c.close()

    out = run(p)
    listed = {line.split(" · ")[0] for line in out.splitlines() if " · " in line}
    assert listed == {str(i) for i in HIR_938_MOVES}

    run(p, "--apply")
    expected = {i: v[-1] for i, v in [*HIR_938_MOVES.items(), *HIR_938_KEPT.items()]}
    assert families(p) == expected
    assert "dry run: 0 job(s)" in run(p)
    assert invariants.family_drift(db.connect(p)) == []


# HIR-999: the jobs the 2026-12-17 audit names, as stored (id → employer, title, stored
# family, family after the repair), 2584 (the same EY role as 4398, posted under another
# title), and the jobs next to them that stay.
HIR_999_MOVES = {
    4401: ("Accenture", "AI Value Engineer Consultant/Manager/Senior Manager", "ai-engineer", SWE),
    3963: (
        "Accenture",
        "AI Value Engineer Consultant/Manager/Senior Manager - Risk",
        "ai-engineer",
        SWE,
    ),
    4389: (
        "InfoVision, Inc.",
        "Senior Azure engineer, AI Search and security",
        "ai-engineer",
        SWE,
    ),
    4396: ("Sapience AI Corporation", "Senior Engineer, AI-Powered Release", "ai-engineer", SWE),
    4398: ("EY", "Senior AI Systems Engineer: Trusted Execution", "ai-engineer", SWE),
    2584: ("EY", "AI Systems Engineer - Secure Execution - Senior", "ai-engineer", SWE),
    4402: (
        "Xsolla",
        "Principal ML Engineer — Lead Global Data Science",
        "data-scientist",
        "ml-engineer",
    ),
}
HIR_999_KEPT = {
    1732: ("EY", "AI Systems Engineer - Data & State Management - Senior", "ai-engineer"),
    1829: ("Avanade", "Azure Agentic AI Engineer", "ai-engineer"),
    4064: ("URise", "Staff+ Engineer, AI Safety Release Infrastructure", "ai-engineer"),
    3839: ("Genentech", "Head of Data Science & ML Engineering", "data-scientist"),
    4462: ("Figure", "AI Electrical Engineer", "ai-engineer"),
}


def test_hir_999_the_repair_moves_the_ticket_jobs_keeps_the_rest_and_leaves_no_drift(tmp_path):
    from app import invariants

    p = tmp_path / "copy999.db"
    c = db.connect(p)
    db.migrate(c)
    rows = [(i, *v[:3]) for i, v in [*HIR_999_MOVES.items(), *HIR_999_KEPT.items()]]
    for job_id, company, title, family in rows:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, family,"
            " first_seen, last_seen) VALUES (?, ?, ?, 'x', 'Berlin', 'jd', ?,"
            " '2026-12-17T00:00:00Z', '2026-12-17T00:00:00Z')",
            (job_id, company, title, family),
        )
    c.commit()
    c.close()

    out = run(p)
    listed = {line.split(" · ")[0] for line in out.splitlines() if " · " in line}
    assert listed == {str(i) for i in HIR_999_MOVES}

    run(p, "--apply")
    expected = {i: v[-1] for i, v in [*HIR_999_MOVES.items(), *HIR_999_KEPT.items()]}
    assert families(p) == expected
    assert "dry run: 0 job(s)" in run(p)
    assert invariants.family_drift(db.connect(p)) == []


# HIR-1130: the jobs the 2026-12-18 audit names, as stored (id → employer, title), and the
# ones that stay: 3888 secures AI agents, and the six AI jobs the ticket says to keep.
HIR_1130_MOVES = {
    4508: ("Micron Technology", "AI Memory Systems Engineer for Next-Gen AI Accelerators"),
    4512: ("NexGen Cloud", "Technical Architect - AI Infrastructure Deployment"),
    1588: ("Fal Ai", "AI Fabric Architect"),
    4475: ("Madison Reed", "Senior Staff Engineer, E-commerce (AI-Native)"),
    3880: ("Etched", "AI Hardware Production & Final Assembly Lead Engineer"),
    2706: ("Etched", "AI Factory Test Infrastructure Engineer"),
    3762: ("BMO Financial Group", "Senior Application Security Engineer for AI Security Testing"),
}
HIR_1130_KEPT = {
    3888: ("Grafana Labs", "AI Staff Application Security Engineer"),
    4467: ("Microsoft", "Principal Software Engineer, AI Gateway (Safety, Security & Privacy)"),
    3053: ("Refractal", "Security Engineer (AI Red Team)"),
    1333: ("BJAK", "AI Security Engineer"),
    4515: ("Vinted", "Senior Backend Engineer II, Agentic Engineering"),
    4491: (
        "EY",
        "AI & Distributed Systems Fullstack Engineer - Senior - Consulting - Location OPEN",
    ),
    3545: ("IMC Trading", "ML Hardware Architect"),
}


def test_hir_1130_the_repair_moves_the_ticket_jobs_keeps_the_rest_and_leaves_no_drift(tmp_path):
    from app import invariants

    p = tmp_path / "copy1130.db"
    c = db.connect(p)
    db.migrate(c)
    for job_id, (company, title) in [*HIR_1130_MOVES.items(), *HIR_1130_KEPT.items()]:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, family,"
            " first_seen, last_seen) VALUES (?, ?, ?, 'x', 'Berlin', 'jd', 'ai-engineer',"
            " '2026-12-18T00:00:00Z', '2026-12-18T00:00:00Z')",
            (job_id, company, title),
        )
    c.commit()
    c.close()

    out = run(p)
    listed = {line.split(" · ")[0] for line in out.splitlines() if " · " in line}
    assert listed == {str(i) for i in HIR_1130_MOVES}

    run(p, "--apply")
    assert families(p) == {i: SWE for i in HIR_1130_MOVES} | {
        i: "ai-engineer" for i in HIR_1130_KEPT
    }
    assert "dry run: 0 job(s)" in run(p)
    assert invariants.family_drift(db.connect(p)) == []


# HIR-1226: the jobs the 2026-12-19 audit names, as stored (id → employer, title, stored
# family, family after the repair), and the ones the ticket says to keep.
HIR_1226_MOVES = {
    4588: ("Intaker", "AI-Powered Paid Acquisition Growth Engineer", "ai-engineer", SWE),
    4615: ("Reddit", "Learning Architect, AI Readiness", "ai-engineer", SWE),
    4655: (
        "DoorDash",
        "Marketing Web Developer, Organic Search & AI Discovery (Senior Associate)",
        "ai-engineer",
        SWE,
    ),
    4647: (
        "Doctolib",
        "Junior Technical Onboarding Engineer – AI Phone Assistant (x/f/m)",
        "ai-engineer",
        SWE,
    ),
    4104: (
        "SIGNAL IDUNA Gruppe",
        "Produktverantwortlicher (m/w/d) AI Developer Experience und Enablement",
        "ai-engineer",
        SWE,
    ),
    3934: (
        "Agency.com",
        "ML Engineer Specialist - Freelance AI Trainer Project",
        "ml-engineer",
        SWE,
    ),
    4581: (
        "Amazon Web Services",
        "Senior AI Customer Engineer, Physical AI, AWS Prototyping and AI Customer Engineering (PACE)",
        "ai-engineer",
        FDE,
    ),
}
HIR_1226_KEPT = {
    4298: ("Google", "AI Outcome Customer Engineer III, Forward Deployed Engineering", FDE),
    3680: ("AssemblyAI", "Forward Deployed Engineer, Onboarding", FDE),
    4078: ("DRW", "AI Enablement Engineer", "ai-engineer"),
    4430: ("DataCamp", "AI Engineer - Sales and Marketing", "ai-engineer"),
    4651: ("OpenAI", "Machine Learning Engineer, Growth", "ml-engineer"),
    1598: (
        "Nightlet",
        "Marketing AI Marketing Engineer Remote (EU) or Hamburg office",
        "ai-engineer",
    ),
    4592: (
        "CDFAM - Computational Design Symposium",
        "AI Solutions Engineer & Enablement Lead",
        FDE,
    ),
    2127: ("United Media", "AI Engineering, Growth", "ai-engineer"),
    4421: ("CFO Insights", "AI Engineer, Growth", "ai-engineer"),
    4426: ("HRtechX", "AI Engineer, Growth", "ai-engineer"),
    4521: ("Private Equity Insights", "AI Engineer, Growth", "ai-engineer"),
}


def test_hir_1226_the_repair_moves_the_ticket_jobs_keeps_the_rest_and_leaves_no_drift(tmp_path):
    from app import invariants

    p = tmp_path / "copy1226.db"
    c = db.connect(p)
    db.migrate(c)
    rows = [(i, *v[:3]) for i, v in [*HIR_1226_MOVES.items(), *HIR_1226_KEPT.items()]]
    for job_id, company, title, family in rows:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, family,"
            " first_seen, last_seen) VALUES (?, ?, ?, 'x', 'Berlin', 'jd', ?,"
            " '2026-12-19T00:00:00Z', '2026-12-19T00:00:00Z')",
            (job_id, company, title, family),
        )
    c.commit()
    c.close()

    out = run(p)
    listed = {line.split(" · ")[0] for line in out.splitlines() if " · " in line}
    assert listed == {str(i) for i in HIR_1226_MOVES}

    run(p, "--apply")
    expected = {i: v[-1] for i, v in [*HIR_1226_MOVES.items(), *HIR_1226_KEPT.items()]}
    assert families(p) == expected
    assert "dry run: 0 job(s)" in run(p)
    assert invariants.family_drift(db.connect(p)) == []
