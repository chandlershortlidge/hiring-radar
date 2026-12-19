"""scripts/search_postings_hir1184.py (HIR-1184): the site's own posting search for "nbsp",
counted over open jobs and over all jobs, read-only."""

import hashlib
from datetime import datetime, timedelta, timezone

from app import db
from scripts import repair_guard
from scripts import search_postings_hir1184 as script


def _ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _build(tmp_path, monkeypatch):
    p = tmp_path / "db.sqlite"
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    c = db.connect(str(p))
    db.migrate(c)
    rows = (
        (1, "Team&nbsp;player li ul strong", 1),  # open, still holds the code
        (2, "A plain posting about Python", 1),  # open, clean
        (3, "Old nbsp leftovers", 90),  # closed long ago
    )
    for job_id, text, days in rows:
        c.execute(
            "INSERT INTO job (id, company, title, title_key, description_text, first_seen,"
            " last_seen) VALUES (?, 'Acme', 'Engineer', 'engineer', ?, ?, ?)",
            (job_id, text, _ago(days + 1), _ago(days)),
        )
        c.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, 'jsearch', ?, ?, ?, ?)",
            (job_id, str(job_id), f"https://x/{job_id}", _ago(days + 1), _ago(days)),
        )
    c.commit()
    c.close()
    return p


def test_counts_open_and_all_matches_as_the_site_search_does(tmp_path, monkeypatch, capsys):
    p = _build(tmp_path, monkeypatch)
    before = hashlib.sha256(p.read_bytes()).hexdigest()
    assert script.main([]) == 0
    out = capsys.readouterr().out
    assert "search 'nbsp': 1 open job(s), 2 in all" in out
    assert "  open: 1\n  all: 1, 3" in out
    assert "search 'li ul strong nbsp': 1 open job(s), 1 in all" in out
    assert script.main(["--apply"]) == 0
    assert "nothing to apply" in capsys.readouterr().out
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check("search_postings_hir1184.py") is None
