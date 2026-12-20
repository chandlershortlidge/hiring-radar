"""scripts/clean_markup_postings_hir424.py: the dry run counts the stored postings that are
web-page code by source and changes nothing; --apply stores exactly the text the job page
shows, puts only those jobs back in the reading queue, keeps search in step, and a second run
finds nothing."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db
from app.html_text import clean_posting_text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402

SCRIPT = "clean_markup_postings_hir424.py"
RAW = "<div><p>We build agents with zebrafish tooling.</p><ul><li>Python</li></ul></div>"
ESCAPED = "&lt;p&gt;Solutions engineer &amp;amp; builder.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;LLMs&lt;/li&gt;&lt;/ul&gt;"
PLAIN = "Plain text, with experience < 3 years and List<String>."
NOW = "2026-12-01T00:00:00Z"


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    rows = (
        # id, text, stamp, duplicate_of, source, url
        (1, RAW, "v1", None, "url", "https://jobs.example.com/1"),
        (2, PLAIN, "v1", None, "greenhouse", "https://boards.greenhouse.io/a/2"),
        (1679, ESCAPED, "v1", None, "url", "https://careers.stark.example/ai"),
        (4, RAW, "v1", 1, "url", "https://jobs.example.com/4"),  # a retired copy of 1
        (5, RAW, "legacy", None, "url", "https://jobs.example.com/5"),
    )
    for job_id, text, stamp, dup, source, url in rows:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, description_text, extracted_version,"
            " duplicate_of, blank_extractions, first_seen, last_seen)"
            " VALUES (?, 'Acme', 'AI Engineer', 'ai engineer', ?, ?, ?, 1, ?, ?)",
            (job_id, text, stamp, dup, NOW, NOW),
        )
        c.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (job_id, source, str(job_id), url, NOW, NOW),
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


def jobs(path):
    c = db.connect(path)
    out = {
        r["id"]: dict(r)
        for r in c.execute(
            "SELECT id, description_text, extracted_version, blank_extractions FROM job"
        )
    }
    c.close()
    return out


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check(SCRIPT) is None


def test_the_dry_run_counts_by_source_names_1679_and_writes_nothing(path):
    before = jobs(path)
    out = run(path)
    assert "stored postings that are web-page code: 4" in out
    assert "url jobs.example.com" in out and "job ids: 1, 4, 5" in out
    assert "url careers.stark.example" in out and "(1 with escaped tags)" in out
    assert "greenhouse" not in out
    assert "job 1679: escaped tags; sources: url https://careers.stark.example/ai" in out
    assert "to be read again by the model: 2 (left out: 2" in out
    assert "[dry run]" in out
    assert jobs(path) == before


def test_apply_stores_the_page_text_and_rereads_only_the_markup_jobs(path):
    before = jobs(path)
    out = run(path, "--apply")
    after = jobs(path)
    assert "cleaned: 4 job(s)" in out and "still web-page code: 0" in out
    for job_id in (1, 1679, 4, 5):
        assert after[job_id]["description_text"] == clean_posting_text(
            before[job_id]["description_text"]
        )
        assert "<" not in after[job_id]["description_text"]
    assert after[1679]["description_text"].startswith("Solutions engineer & builder.")
    # Read again: the two live jobs, with their blank-reading count reset.
    assert after[1]["extracted_version"] is None and after[1]["blank_extractions"] == 0
    assert after[1679]["extracted_version"] is None
    # Not read again: the retired copy, the legacy import, and the plain posting.
    assert after[4]["extracted_version"] == "v1"
    assert after[5]["extracted_version"] == "legacy"
    assert after[2] == before[2]


def test_search_follows_the_new_text(path):
    run(path, "--apply")
    c = db.connect(path)
    hits = [r[0] for r in c.execute("SELECT rowid FROM job_fts WHERE job_fts MATCH 'zebrafish'")]
    tag_hits = c.execute("SELECT count(*) FROM job_fts WHERE job_fts MATCH 'div'").fetchone()[0]
    c.close()
    assert sorted(hits) == [1, 4, 5]
    assert tag_hits == 0


def test_a_second_run_finds_nothing(path):
    run(path, "--apply")
    snap = jobs(path)
    out = run(path, "--apply")
    assert "stored postings that are web-page code: 0" in out and "cleaned: 0 job(s)" in out
    assert jobs(path) == snap


def test_apply_stops_above_the_spending_limit(path, monkeypatch):
    import clean_markup_postings_hir424 as script

    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    monkeypatch.setattr(script, "MAX_EUR", 0.0)
    before = jobs(path)
    assert script.main(["--apply"]) == 1
    assert jobs(path) == before
