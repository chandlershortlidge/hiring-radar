"""HIR-1179: the read-only report that brings the real Clera texts behind jobs 432 and 2020
onto the ticket. Runs scripts/show_recruiter_texts_hir1179.py on a scratch database shaped
like job 432, with the board's fetch replaced by a fixed list, so no network is used."""

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from app import db
from app.ingest import ingest_one
from tests.test_dedup_hir817 import BERLIN_TRADES, SF_CONSTRUCTION, SF_PRICING
from tests.test_split_recruiter_titles_hir817 import FEED, _clera, _fold

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

# Made-up texts shaped like job 432's postings: this tests the report's layout, not the
# real figures (the repair's test holds Clera's real texts since HIR-1213).
SF = _clera("3dc0a0f6", "San Francisco", SF_CONSTRUCTION)
BERLIN = _clera("1aa33133", "Berlin", BERLIN_TRADES)
PRICING = _clera("be9768a3", "San Francisco", SF_PRICING)
SF_REWORDED = _clera(
    "da862873",
    "San Francisco",
    """About the company. A seed-stage San Francisco startup builds AI that reads
construction documents: drawings, specifications and submittals, so general contractors
catch conflicts before they reach the job site. The role: build the document understanding
pipeline end to end, from PDF parsing and layout detection to retrieval and LLM review of
thousands of pages per project. You will work directly with superintendents and project
managers. What we look for: 4+ years shipping production Python, experience with vision
language models and evaluation. Pay: $120,000 to $180,000 plus equity. On-site in San
Francisco five days a week. US work authorization required.""",
)
OTHER = _clera("77777777", "Remote", "A different role entirely.", title="Data Scientist")


def _script():
    spec = importlib.util.spec_from_file_location(
        "show1179", ROOT / "scripts" / "show_recruiter_texts_hir1179.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make(path):
    c = db.connect(path)
    db.migrate(c)
    job = ingest_one(c, SF, when="2026-11-20T06:00:00Z").job_id
    _fold(c, job, BERLIN, places=["Berlin"])
    _fold(c, job, PRICING, first_seen="2026-11-25T06:00:00Z")
    c.close()
    return job


@pytest.fixture
def live(tmp_path):
    path = tmp_path / "live.db"
    return path, _make(path)


def _report(path, job):
    mod = _script()
    conn = db.connect_readonly(path)
    try:
        return mod.report(conn, [FEED], (job,), fetch=lambda feed: [SF, BERLIN, PRICING, OTHER])
    finally:
        conn.close()


def test_it_prints_the_stored_job_its_places_and_every_sighting(live):
    path, job = live
    out = "\n".join(_report(path, job))
    assert f"job {job} Clera · 'Founding AI Engineer'" in out
    assert "places: Berlin, San Francisco" in out
    for p in (SF, BERLIN, PRICING):
        assert f"sighting ashby {p.source_job_id}" in out


def test_it_prints_each_same_title_posting_with_its_whole_text_on_one_line(live):
    path, job = live
    lines = _report(path, job)
    texts = [line for line in lines if line.startswith("    text: ")]
    assert len(texts) == 3  # the three "Founding AI Engineer" postings, not the Data Scientist
    assert all("\n" not in t for t in texts)
    assert any("Hybrid in Berlin Kreuzberg" in t for t in texts)  # the end of the Berlin text
    assert any(f"posting {BERLIN.source_job_id}" in x and "names Berlin" in x for x in lines)
    assert any(f"stored on job {job}" in x for x in lines)


def test_it_measures_the_stored_text_and_every_posting_pair(live):
    path, job = live
    lines = _report(path, job)
    pairs = [x for x in lines if " similar, " in x]
    assert len(pairs) == 3 + 3  # stored text against each posting, then the 3 posting pairs
    assert any(f"job {job} stored / {SF.source_job_id[:8]}" in x and "one job" in x for x in pairs)
    assert any(BERLIN.source_job_id[:8] in x and "two jobs" in x for x in pairs)


def test_under_another_title_only_the_pairs_to_judge_are_printed(live):
    path, job = live
    copy_a = _clera(
        "c0000001", "Austin", "Same text in every city. " * 30, title="Founding Engineer"
    )
    copy_b = _clera("c0000002", "Boston", copy_a.description_text, title="Founding Engineer")
    near_a = _clera("d0000001", "San Francisco", SF_CONSTRUCTION, title="Platform Engineer")
    near_b = _clera(
        "d0000002", "San Francisco", SF_REWORDED.description_text, title="Platform Engineer"
    )
    mod = _script()
    conn = db.connect_readonly(path)
    lines = mod.report(
        conn, [FEED], (job,), fetch=lambda f: [SF, BERLIN, PRICING, copy_a, copy_b, near_a, near_b]
    )
    out = "\n".join(lines)
    assert "title 'Founding Engineer'" not in out  # copies: nothing to judge
    assert "posting d0000001" in out and "posting d0000002" in out
    assert any("d0000001 (San Francisco) / d0000002 (San Francisco)" in x for x in lines)


def test_a_board_that_fails_to_fetch_still_leaves_the_stored_part(live):
    path, job = live
    mod = _script()
    conn = db.connect_readonly(path)

    def boom(feed):
        raise TimeoutError

    lines = mod.report(conn, [FEED], (job,), fetch=boom)
    assert any("stored text:" in x for x in lines)
    assert "  fetch failed (TimeoutError)" in lines


def test_a_job_not_stored_is_said_so(live):
    path, _ = live
    assert "job 999999: not stored" in _report(path, 999999)


def test_main_writes_nothing_even_with_apply(live, monkeypatch, capsys, tmp_path):
    path, job = live
    mod = _script()
    before = path.read_bytes()
    monkeypatch.setattr(mod.registry, "fetch", lambda feed: [SF, BERLIN, PRICING])
    feeds = tmp_path / "feeds.json"
    feeds.write_text(json.dumps({"feeds": [FEED]}))
    monkeypatch.setattr(mod.poll, "load_feeds", lambda: json.loads(feeds.read_text())["feeds"])
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    assert mod.main(["--apply", "--job", str(job)]) == 0
    assert "Founding AI Engineer" in capsys.readouterr().out
    assert path.read_bytes() == before
    assert sqlite3.connect(path).execute("SELECT COUNT(*) FROM job").fetchone()[0] == 1


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("show_recruiter_texts_hir1179.py") is None
