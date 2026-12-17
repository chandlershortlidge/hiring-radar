"""scripts/fold_summary_copies_hir832.py (HIR-832): a job board's summary copy is folded into
the full posting we store, after the full-text lookup's strict match is checked again. Dry
run by default, --apply writes, no job is removed, the full posting is the one kept, and a
pair that is another role, or whose fold would hide an open job, is held untouched."""

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import db
from app import full_text as ft

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT / "scripts"))

import fold_summary_copies_hir832 as fold  # noqa: E402
import repair_guard  # noqa: E402

CASES = json.loads((ROOT / "tests" / "fixtures" / "full_text_cases.json").read_text())


def _stamp(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


NOW, OLD = _stamp(0), _stamp(40)


@pytest.fixture(autouse=True)
def rarity(monkeypatch):
    """The real word counts: a test database has too few postings to tell a rare word."""
    r = ft.Rarity([])
    r.n = CASES["postings"]
    r.df.update(CASES["df"])
    monkeypatch.setattr(ft, "Rarity", lambda texts: r)


def add(c, job_id, company, title, text, place, *, seen=NOW, skills=0, source="jsearch"):
    c.execute(
        "INSERT INTO job (id, company, title, title_key, city, description_text,"
        " first_seen, last_seen) VALUES (?,?,?,'x',?,?,?,?)",
        (job_id, company, title, place, text, seen, seen),
    )
    c.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?,?)", (job_id, place))
    c.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?,?,?,?,?,?)",
        (job_id, source, f"s-{job_id}", f"https://x/{job_id}", seen, seen),
    )
    for n in range(skills):
        c.execute(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
            " taxonomy_version, extractor_version) VALUES (?,?,'required','x',3,'v1')",
            (job_id, f"skill{n}"),
        )


def summary(c, job_id, key):
    t = CASES["thin"][key]
    add(c, job_id, t["company"], t["title"], t["text"], t["places"][0])


def full(c, job_id, key, place, **kw):
    p = CASES["posting"][key]
    add(c, job_id, p["company"], p["title"], p["text"], place, skills=9, **kw)


@pytest.fixture
def path(tmp_path, monkeypatch):
    p = tmp_path / "copy.db"
    c = db.connect(p)
    db.migrate(c)
    # The Anthropic summary (stored under the board's "URise") and Anthropic's own posting,
    # stored first: the full one is kept although the summary has the higher id here.
    summary(c, 10, "4064")
    full(c, 20, "safeguards", "Seattle")
    # A summary paired with another employer's posting: never folded.
    summary(c, 11, "2672")
    full(c, 21, "self", "San Francisco")
    # The full job closed 40 days ago; the open summary copy brings it back.
    summary(c, 12, "4197")
    full(c, 22, "self", "Austin", seen=OLD)
    c.commit()
    c.close()
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    monkeypatch.setattr(fold, "PAIRS", ((10, 20), (11, 21), (12, 22)))
    return p


def state(path):
    with sqlite3.connect(path) as c:
        return {
            "jobs": dict(c.execute("SELECT id, duplicate_of FROM job")),
            "sources": sorted(c.execute("SELECT job_id, source_job_id FROM job_source")),
            "skills": sorted({r[0] for r in c.execute("SELECT job_id FROM skill_mention")}),
        }


def run(capsys, *args) -> str:
    assert fold.main(list(args)) == 0
    return capsys.readouterr().out


def test_the_dry_run_names_each_pair_with_both_texts_and_writes_nothing(path, capsys):
    before = state(path)
    out = run(capsys)
    assert "#10 -> #20: FOLDED into the full job;" in out
    assert "#11 -> #21: HELD, the strict match no longer holds (another employer)" in out
    assert "#12 -> #22: FOLDED into the full job (the full job is open again)" in out
    assert CASES["thin"]["4064"]["text"].split()[0] in out  # the summary, printed
    assert "summary #10 URise" in out and "full    #20 Anthropic" in out
    assert "dry run: 2 of 3 summary copies would be folded, nothing written" in out
    assert state(path) == before


def test_apply_keeps_the_full_posting_and_retires_the_summary_copy(path, capsys):
    out = run(capsys, "--apply")
    assert "applied: 2 of 3 summary copies folded into the full job" in out
    s = state(path)
    assert s["jobs"] == {10: 20, 20: None, 11: None, 21: None, 12: 22, 22: None}
    assert (20, "s-10") in s["sources"] and (22, "s-12") in s["sources"]
    assert (11, "s-11") in s["sources"]  # the held pair is untouched
    assert 20 in s["skills"] and 22 in s["skills"]  # the full posting's reading is kept
    with sqlite3.connect(path) as c:
        assert c.execute("SELECT count(*) FROM job").fetchone()[0] == 6  # no job removed


def test_a_fold_that_would_leave_the_job_closed_is_held_and_undone(path, capsys):
    with sqlite3.connect(path) as c:
        c.execute(
            # Found dead now, at its last sighting: a link counts as dead only from the
            # moment it was found dead (HIR-881), so a date in the future closes nothing.
            "INSERT INTO posting_check (job_id, url, checked_at, outcome, dead_at)"
            " VALUES (22, 'https://x/22', ?, 'gone', ?)",
            (NOW, NOW),
        )
    out = run(capsys, "--apply")
    assert "#12 -> #22: HELD, the copy is open but the full job would stay closed" in out
    s = state(path)
    assert s["jobs"][12] is None and (12, "s-12") in s["sources"]
    assert s["jobs"][10] == 20  # the pair before it still folded


def test_a_pair_left_alone_after_reading_is_held(path, capsys, monkeypatch):
    monkeypatch.setattr(fold, "LEAVE_ALONE", frozenset({10}))
    out = run(capsys, "--apply")
    assert "#10 -> #20: HELD, left alone after reading both texts" in out
    assert state(path)["jobs"][10] is None


def test_a_second_run_reports_each_folded_pair_as_one_job(path, capsys):
    run(capsys, "--apply")
    out = run(capsys, "--apply")
    assert "#10 -> #20: already one job (#10 is retired into #20)" in out
    assert "applied: 0 of 3" in out


def test_a_missing_job_is_held(path, capsys, monkeypatch):
    monkeypatch.setattr(fold, "PAIRS", ((10, 99),))
    out = run(capsys)
    assert "#10 -> #99: HELD, job #99 is not in the database" in out


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("fold_summary_copies_hir832.py") is None
