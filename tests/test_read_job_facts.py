"""The one-off facts backfill (HIR-631): its counts, its failure list, and that the dry run
reads nothing. No live call: the batch is stubbed."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import db, job_facts
from tests.test_job_facts import ANSWER, POSTING, add, message

_spec = importlib.util.spec_from_file_location(
    "read_job_facts", Path(__file__).parent.parent / "scripts" / "read_job_facts.py"
)
read_job_facts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(read_job_facts)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    c = db.connect(path)
    db.migrate(c)
    return c


def _read(conn, job, answer=ANSWER, text=POSTING, version=None):
    job_facts.store(
        conn, job, job_facts.parse_facts(answer, text), version or job_facts.facts_version(), "m"
    )


def test_the_counts_split_unread_older_empty_and_outside_the_text(conn):
    unread = add(conn, "a1")
    older = add(conn, "a2")
    _read(conn, older, version="f1-older")
    stated = add(conn, "a3")
    _read(conn, stated)
    empty = add(conn, "a4")
    _read(conn, empty, answer={**ANSWER, "work_mode": None, "work_mode_signal": None})
    outside = add(
        conn,
        "a5",
        text=POSTING.replace("This role is hybrid, 3 days a week in our Berlin office. ", ""),
    )
    conn.execute("UPDATE job SET location_raw = 'Berlin (Hybrid)' WHERE id = ?", (outside,))
    _read(conn, outside, answer={**ANSWER, "work_mode": None, "work_mode_signal": None})
    add(conn, "a6", text="too short")  # stored, but too short to read

    c = read_job_facts.census(conn)
    assert (c["open"], c["unreadable"]) == (6, 1)
    assert (c["no_reading"], c["older_reading"], c["current_mode_empty"]) == (1, 1, 2)
    assert c["mode_only_outside_text"] == 1
    assert c["not_specified"] == 5  # all but the one that states it
    assert unread and stated and empty
    assert any("5 of 6 (83%)" in line for line in read_job_facts.census_lines(c))


def test_a_mode_word_in_the_posting_text_is_not_counted_as_outside(conn):
    job = add(conn)  # the posting says "hybrid"
    conn.execute("UPDATE job SET location_raw = 'Berlin, Hybrid' WHERE id = ?", (job,))
    _read(conn, job, answer={**ANSWER, "work_mode": None, "work_mode_signal": None})
    assert read_job_facts.census(conn)["mode_only_outside_text"] == 0


def test_failures_are_grouped_by_reason_most_common_first():
    lines = read_job_facts.failure_lines(
        [(1, "batch item errored"), (2, "max_tokens"), (3, "batch item errored")]
    )
    assert lines[0].startswith("  2 failed: batch item errored — jobs 1, 3")
    assert lines[1].startswith("  1 failed: max_tokens — jobs 2")
    many = read_job_facts.failure_lines([(i, "x") for i in range(12)])
    assert many[0].endswith("(+2 more)")


def test_the_dry_run_reads_nothing(conn, monkeypatch, capsys):
    add(conn)
    monkeypatch.setattr(
        job_facts, "default_batch_fn", lambda *a, **k: pytest.fail("called the model")
    )
    assert read_job_facts.main([]) == 0
    out = capsys.readouterr().out
    assert "no facts reading: 1" in out and "dry run: nothing read" in out


def test_apply_reads_the_queue_in_one_batch_and_names_the_failures(conn, monkeypatch, capsys):
    ok, bad = add(conn, "a1"), add(conn, "a2")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.delenv("HIRING_RADAR_FACTS", raising=False)
    calls = []

    def batch(requests):
        calls.append(len(requests))
        return {
            str(ok): SimpleNamespace(type="succeeded", message=message()),
            str(bad): SimpleNamespace(type="errored"),
        }

    monkeypatch.setattr(job_facts, "default_batch_fn", lambda *a, **k: batch)
    assert read_job_facts.main(["--apply"]) == 0
    out = capsys.readouterr().out
    assert calls == [2]
    assert "facts: 1/2 read, 1 failed" in out
    assert f"1 failed: batch item errored — jobs {bad}" in out
    assert job_facts.facts_for(conn, ok)["work_mode"] == "hybrid"
    assert out.index("after:") > out.index("facts: 1/2")


def test_apply_without_a_key_reads_nothing(conn, monkeypatch, capsys):
    add(conn)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(
        job_facts, "default_batch_fn", lambda *a, **k: pytest.fail("called the model")
    )
    assert read_job_facts.main(["--apply"]) == 1
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().out


def test_the_repair_workflow_accepts_it():
    from scripts import repair_guard

    assert repair_guard.check("read_job_facts.py") is None
