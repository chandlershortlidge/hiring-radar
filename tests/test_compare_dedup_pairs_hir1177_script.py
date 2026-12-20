"""The pair comparison of HIR-1177: every stored pair at one employer whose duplicate
verdict differs between two versions of the rules is listed, and nothing is written."""

from app import db
from scripts import compare_dedup_pairs_hir1177 as compare
from tests.test_repair import add_job

OLD_RULES = """
THRESHOLD = 0.7
RECRUITER_SAME_TITLE = 0.3


def is_same_posting(*args, **kwargs):
    return True
"""


def test_every_changed_pair_is_listed_and_nothing_is_written(tmp_path, monkeypatch, capsys):
    path = tmp_path / "t.db"
    conn = db.connect(path)
    db.migrate(conn)
    a = add_job(conn, "Acme", "AI Engineer", "2026-11-20T10:00:00Z")
    b = add_job(conn, "Acme", "AI Engineer, GenAI", "2026-11-21T10:00:00Z")
    c = add_job(conn, "Acme GmbH", "AI Engineer", "2026-11-22T10:00:00Z")
    add_job(conn, "Other", "AI Engineer", "2026-11-23T10:00:00Z")
    conn.commit()
    before = tmp_path / "old_dedup.py"
    before.write_text(OLD_RULES)
    monkeypatch.setenv("HIRING_RADAR_DB", str(path))
    total = conn.total_changes

    assert compare.main(["--before", str(before)]) == 0

    out = capsys.readouterr().out
    # Old: every pair one job. New: the GenAI specialism is another role; a and c stay one.
    assert f"#{a} Acme · AI Engineer  /  #{b} AI Engineer, GenAI: now TWO jobs" in out
    assert f"#{b} Acme · AI Engineer, GenAI  /  #{c} AI Engineer: now TWO jobs" in out
    assert "2 of 3 stored pairs at one employer change" in out
    assert conn.total_changes == total


def test_a_missing_database_is_an_error_not_a_new_empty_file(tmp_path, monkeypatch):
    import sqlite3

    import pytest

    before = tmp_path / "old_dedup.py"
    before.write_text(OLD_RULES)
    missing = tmp_path / "none.db"
    monkeypatch.setenv("HIRING_RADAR_DB", str(missing))
    with pytest.raises(sqlite3.OperationalError):
        compare.main(["--before", str(before)])
    assert not missing.exists()
