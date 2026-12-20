"""HIR-927: the repair that gives stored jobs back the AI words the title tidy-up cut.

Runs scripts/retrack_cut_ai_titles_hir927.py on a scratch database holding jobs as the old
rule stored them ("Software Engineer", filed as software engineer), with the board's fetch
replaced by a fixed list, so no network is used."""

import importlib.util
import sys
from pathlib import Path

import pytest

from app import db
from app.dedup import title_key
from app.sources import Posting

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

FEED = {"type": "greenhouse", "enabled": True, "token": "acme", "company": "Acme"}
TEXT = "We build LLM agents for logistics. Python, PyTorch, Kubernetes. Berlin office."


def _script():
    spec = importlib.util.spec_from_file_location(
        "retrack927", ROOT / "scripts" / "retrack_cut_ai_titles_hir927.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def _stored(conn, sid, title, company="Acme", source="greenhouse"):
    job_id = conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text, family,"
        " first_seen, last_seen) VALUES (?, ?, ?, 'Berlin', 'Berlin, Germany', ?,"
        " 'software-engineer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
        (company, title, title_key(title), TEXT),
    ).lastrowid
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, found_via, first_seen,"
        " last_seen) VALUES (?, ?, ?, ?, 'feed', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
        (job_id, source, sid, f"https://boards.greenhouse.io/acme/jobs/{sid}"),
    )
    conn.commit()
    return job_id


def _posting(sid, title):
    return Posting(
        "greenhouse",
        sid,
        f"https://boards.greenhouse.io/acme/jobs/{sid}",
        "Acme",
        title,
        "Berlin, Germany",
        TEXT,
    )


def _row(conn, job_id):
    r = conn.execute("SELECT title, title_key, family FROM job WHERE id=?", (job_id,)).fetchone()
    return r["title"], r["title_key"], r["family"]


CASES = [
    ("1", "Software Engineer", "Software Engineer — Build AI That Ships", "ai-engineer"),
    ("2", "Backend Engineer", "Backend Engineer - LLMs, Agentic AI, Python", "ai-engineer"),
    (
        "3",
        "Staff Software Engineer",
        "Staff Software Engineer (PyTorch, MLOps, Kubernetes)",
        "ml-platform",
    ),
    ("4", "Platform Engineer", "Platform Engineer | You'll Build LLM Agents", "ml-platform"),
    ("5", "Software Engineer", "Software Engineer: Lead Our AI Roadmap", "ai-engineer"),
]


def test_each_cut_job_gets_its_title_and_ai_family_back(conn):
    ids = [_stored(conn, sid, old) for sid, old, _, _ in CASES]
    postings = [_posting(sid, full) for sid, _, full, _ in CASES]
    lines = _script().retrack(conn, [FEED], fetch=lambda feed: postings)
    for job_id, (_, _, full, family) in zip(ids, CASES):
        assert _row(conn, job_id) == (full, title_key(full), family)
    assert lines[-1].startswith("5 jobs moved off software engineer")


def test_a_plain_software_job_and_an_unlisted_one_are_left(conn):
    plain = _stored(conn, "10", "Software Engineer")
    gone = _stored(conn, "11", "Backend Engineer")
    postings = [_posting("10", "Software Engineer — Power the Future of Travel")]
    _script().retrack(conn, [FEED], fetch=lambda feed: postings)
    assert _row(conn, plain)[2] == "software-engineer"
    assert _row(conn, gone) == (
        "Backend Engineer",
        title_key("Backend Engineer"),
        "software-engineer",
    )


def test_a_board_title_that_differs_otherwise_is_reported_not_changed(conn):
    job_id = _stored(conn, "20", "Frontend Engineer")
    postings = [_posting("20", "Machine Learning Engineer")]
    lines = _script().retrack(conn, [FEED], fetch=lambda feed: postings)
    assert _row(conn, job_id)[0] == "Frontend Engineer"
    assert any("left alone" in line and "job " in line for line in lines)


@pytest.mark.parametrize(
    ("stored", "board"),
    [
        ("Software Engineer", "Software Engineering Manager, Machine Learning"),
        ("Software Engineer", "Software Engineer II, Machine Learning Infrastructure"),
        # Second send-back: added AI pieces the old tidy-up never cut are renames too.
        ("Software Engineer", "Software Engineer - Machine Learning"),
        ("Software Engineer", "Software Engineer (AI Infrastructure)"),
        ("Backend Engineer", "Backend Engineer: AI Platform"),
    ],
)
def test_a_renamed_posting_is_reported_not_changed(conn, stored, board):
    """Review of PR 736: a board title is only accepted when the added piece is one the old
    tidy-up cut (a slogan, keyword list, or ":" lead phrase) and HIR-927 now keeps. Employer
    renames — including "- Machine Learning", "(AI Infrastructure)", and ": AI Platform" — are
    reported and left alone."""
    job_id = _stored(conn, "25", stored)
    lines = _script().retrack(conn, [FEED], fetch=lambda feed: [_posting("25", board)])
    assert _row(conn, job_id) == (
        stored,
        title_key(stored),
        "software-engineer",
    )
    assert any("left alone" in line and "job " in line for line in lines)
    assert lines[-1].startswith("0 jobs moved off software engineer")


def test_a_job_with_no_board_sighting_is_counted_not_changed(conn):
    job_id = _stored(conn, "30", "Software Engineer", source="jsearch")
    lines = _script().retrack(conn, [FEED], fetch=lambda feed: [])
    assert _row(conn, job_id)[2] == "software-engineer"
    assert "1 software-engineer jobs have no board sighting" in lines[-1]


def test_a_failed_fetch_leaves_the_board_alone(conn):
    job_id = _stored(conn, "1", "Software Engineer")

    def boom(feed):
        raise OSError("down")

    lines = _script().retrack(conn, [FEED], fetch=boom)
    assert _row(conn, job_id)[2] == "software-engineer"
    assert any("fetch failed" in line for line in lines)


def test_running_it_twice_changes_nothing_the_second_time(conn):
    _stored(conn, "1", "Software Engineer")
    postings = [_posting("1", "Software Engineer — Build AI That Ships")]
    _script().retrack(conn, [FEED], fetch=lambda feed: postings)
    lines = _script().retrack(conn, [FEED], fetch=lambda feed: postings)
    assert lines == [
        "0 jobs moved off software engineer; 0 software-engineer jobs have no"
        " board sighting this can re-read"
    ]


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check("retrack_cut_ai_titles_hir927.py") is None
