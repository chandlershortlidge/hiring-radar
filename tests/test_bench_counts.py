"""The filter-count benchmark (tools/bench_counts.py, HIR-949): its made-up database is the
same on every run, and a changed number is named and fails the command."""

import importlib.util
import json
from pathlib import Path

import pytest

from app import db
from app import queries as q

spec = importlib.util.spec_from_file_location(
    "bench_counts", Path(__file__).parent.parent / "tools" / "bench_counts.py"
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


@pytest.fixture
def small(monkeypatch):
    """The command over a database small enough for a test."""
    build = bench.build_database
    monkeypatch.setattr(bench, "build_database", lambda path: build(path, jobs=120))
    monkeypatch.setattr(bench, "checked_filters", lambda: {})


def test_two_made_up_databases_hold_the_same_jobs(tmp_path):
    found = []
    for name in ("a.db", "b.db"):
        bench.build_database(tmp_path / name, jobs=120)
        conn = db.connect_readonly(tmp_path / name)
        found.append(bench.numbers(conn, bench.NOW, bench.CASES))
        conn.close()
    assert found[0] == found[1]
    assert found[0]["every city"]["total"] > 100


def test_unchanged_counts_pass_the_comparison(small, tmp_path, capsys):
    saved = str(tmp_path / "numbers.json")
    assert bench.main(["--repeats", "1", "--save", saved]) == 0
    assert bench.main(["--repeats", "1", "--compare", saved]) == 0
    assert "0 of" in capsys.readouterr().out


def test_one_wrong_count_is_named_and_fails_the_command(small, tmp_path, monkeypatch, capsys):
    saved = str(tmp_path / "numbers.json")
    bench.main(["--repeats", "1", "--save", saved])
    right = q.option_counts

    def one_off(conn, filters, now):
        answer = right(conn, filters, now)
        answer["options"]["german"]["not_required"] += 1
        return answer

    monkeypatch.setattr(q, "option_counts", one_off)
    assert bench.main(["--repeats", "1", "--compare", saved]) == 1
    out = capsys.readouterr().out
    assert "DIFFERENT  one city: options.german.not_required was" in out
    assert "options.german.any" not in out


def test_a_missing_option_and_a_missing_case_are_differences():
    saved = {"one city": {"total": 3, "options.german.any": 3}, "gone": {"total": 1}}
    assert bench.differences(saved, {"one city": {"total": 3}}) == [
        "gone: only in the saved numbers",
        "one city: options.german.any was 3, is now None",
    ]


def test_numbers_saved_at_another_moment_are_refused_not_called_different(small, tmp_path, capsys):
    saved = tmp_path / "numbers.json"
    bench.main(["--repeats", "1", "--save", str(saved)])
    kept = json.loads(saved.read_text())
    kept["asked"]["now"] = "2026-01-01T00:00:00Z"
    saved.write_text(json.dumps(kept))
    assert bench.main(["--repeats", "1", "--compare", str(saved)]) == 2
    assert "cannot compare" in capsys.readouterr().out
