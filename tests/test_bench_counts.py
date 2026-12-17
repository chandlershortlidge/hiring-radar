"""The filter-count benchmark (tools/bench_counts.py, HIR-949): its made-up database is the
same on every run, a changed number is named and fails the command, and the mistakes a
faster version could make are each caught (HIR-978)."""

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


def test_another_database_with_the_same_name_is_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bench, "checked_filters", lambda: {})
    saved = str(tmp_path / "numbers.json")
    for folder, jobs in (("old", 60), ("new", 61)):
        (tmp_path / folder).mkdir()
        bench.build_database(tmp_path / folder / "copy.db", jobs=jobs)
    run = ["--now", bench.NOW, "--repeats", "1"]
    old, new = str(tmp_path / "old/copy.db"), str(tmp_path / "new/copy.db")
    assert bench.main(["--db", old, *run, "--save", saved]) == 0
    assert bench.main(["--db", old, *run, "--compare", saved]) == 0
    assert bench.main(["--db", new, *run, "--compare", saved]) == 2
    assert "cannot compare" in capsys.readouterr().out


# --- each rule that decides whether a job counts, forgotten or bent ------------------------

right_words, right_fts = q.has_words, q.fts_query


def a_relisted_job_stays_closed(mp):
    mp.setattr(
        q,
        "_LINK_NOT_DEAD",
        q._LINK_NOT_DEAD.replace("c.dead_at >= j.last_seen", "c.dead_at IS NOT NULL"),
    )


def a_dead_link_is_ignored(mp):
    mp.setattr(q, "_LINK_NOT_DEAD", "1=1")


def open_goes_by_the_jobs_date_not_the_boards(mp):
    mp.setattr(q, "_FEED_SEEN", q._FEED_SEEN.replace("s.last_seen >= ?", "j.last_seen >= ?"))


def a_board_is_treated_like_a_search(mp):
    mp.setattr(q, "_HAS_FEED", "1=0")


def hidden_tracks_are_shown(mp):
    mp.setattr(q.scope, "incubating_tracks", lambda: ())


def blocked_sites_are_shown(mp):
    mp.setattr(q, "BLOCKED_SITES", ("nothing.invalid",))


def blocked_employers_are_shown(mp):
    mp.setattr(q, "BLOCKED_EMPLOYERS", ("nothing",))


def a_retired_copy_counts(mp):
    mp.setattr(q, "_NOT_RETIRED", "1=1")


def the_search_skips_the_title(mp):
    mp.setattr(
        q, "has_words", lambda text, typed: text not in bench.TITLES and right_words(text, typed)
    )


def the_search_matches_parts_of_words(mp):
    mp.setattr(q, "has_words", lambda text, typed: typed.lower() in (text or "").lower())


def two_searched_words_mean_either(mp):
    mp.setattr(q, "has_words", lambda text, typed: any(right_words(text, w) for w in typed.split()))


def two_posting_words_mean_either(mp):
    mp.setattr(q, "fts_query", lambda text: right_fts(text).replace(" AND ", " OR "))


MISTAKES = [
    a_relisted_job_stays_closed,
    a_dead_link_is_ignored,
    open_goes_by_the_jobs_date_not_the_boards,
    a_board_is_treated_like_a_search,
    hidden_tracks_are_shown,
    blocked_sites_are_shown,
    blocked_employers_are_shown,
    a_retired_copy_counts,
    the_search_skips_the_title,
    the_search_matches_parts_of_words,
    two_searched_words_mean_either,
    two_posting_words_mean_either,
]


@pytest.fixture(scope="module")
def made_up(tmp_path_factory):
    path = tmp_path_factory.mktemp("bench") / "bench.db"
    bench.build_database(path, jobs=800)
    conn = db.connect_readonly(path)
    yield conn, bench.numbers(conn, bench.NOW, bench.CASES)
    conn.close()


@pytest.mark.parametrize("mistake", MISTAKES, ids=lambda m: m.__name__)
def test_the_benchmark_catches(mistake, made_up, monkeypatch):
    conn, right = made_up
    mistake(monkeypatch)
    assert bench.differences(right, bench.numbers(conn, bench.NOW, bench.CASES))
