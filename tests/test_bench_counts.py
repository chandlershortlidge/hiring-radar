"""The filter-count benchmark (tools/bench_counts.py, HIR-949): its made-up database is the
same on every run, a changed number is named and fails the command, and the mistakes a
faster version could make are each caught (HIR-978), in the filter-menu counts and in the
skill chart, the related-skills panel and the drawer's suggested skills (HIR-988), and
the ones HIR-1103 found it blind to."""

import importlib.util
import json
from dataclasses import replace
from pathlib import Path

import pytest

from app import db, scope
from app import queries as q

spec = importlib.util.spec_from_file_location(
    "bench_counts", Path(__file__).parent.parent / "tools" / "bench_counts.py"
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)
SITE_TRACKS = scope.TRACKS  # as the site has them, before any test pins the benchmark's own


@pytest.fixture(autouse=True)
def benchmark_scope():
    """Every test counts the made-up jobs as the benchmark does: with its own hidden track."""
    with bench.made_up_scope():
        yield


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
    titles = (*bench.TITLES, *bench.EDGE_TITLES)
    mp.setattr(q, "has_words", lambda text, typed: text not in titles and right_words(text, typed))


def the_search_matches_parts_of_words(mp):
    mp.setattr(q, "has_words", lambda text, typed: typed.lower() in (text or "").lower())


def two_searched_words_mean_either(mp):
    mp.setattr(q, "has_words", lambda text, typed: any(right_words(text, w) for w in typed.split()))


def two_posting_words_mean_either(mp):
    mp.setattr(q, "fts_query", lambda text: right_fts(text).replace(" AND ", " OR "))


# HIR-1103: the searches' other wrong readings, and the job kinds the list and chart part on.


def two_searched_words_may_stand_anywhere(mp):
    mp.setattr(q, "has_words", lambda text, typed: all(right_words(text, w) for w in typed.split()))


def two_posting_words_must_stand_together(mp):
    mp.setattr(q, "fts_query", lambda text: f'"{" ".join(text.split())}"' if text.split() else "")


def posting_words_match_longer_words(mp):
    mp.setattr(q, "fts_query", lambda text: " AND ".join(f'"{w}" *' for w in text.split()))


right_job_set = q.job_set_clause


def the_list_leaves_out_what_only_the_chart_should(mp):
    mp.setattr(
        q,
        "job_set_clause",
        lambda filters, now, include_legacy=False, include_incubating=False: right_job_set(
            filters, now, False, include_incubating
        ),
    )


def the_chart_counts_what_only_the_list_shows(mp):
    mp.setattr(
        q,
        "job_set_clause",
        lambda filters, now, include_legacy=False, include_incubating=False: right_job_set(
            filters, now, True, include_incubating
        ),
    )


def a_blocked_employer_is_matched_by_lowercase_only(mp):
    mp.setattr(q, "_SQUASHED_COMPANY", "lower(j.company)")


def the_second_blocked_site_is_forgotten(mp):
    mp.setattr(q, "BLOCKED_SITES", q.BLOCKED_SITES[:1])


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
    two_searched_words_may_stand_anywhere,
    two_posting_words_must_stand_together,
    posting_words_match_longer_words,
    the_list_leaves_out_what_only_the_chart_should,
    a_blocked_employer_is_matched_by_lowercase_only,
    the_second_blocked_site_is_forgotten,
]


@pytest.fixture(scope="module")
def made_up(tmp_path_factory):
    path = tmp_path_factory.mktemp("bench") / "bench.db"
    bench.build_database(path, jobs=800)
    conn = db.connect_readonly(path)
    with bench.made_up_scope():
        right = bench.numbers(conn, bench.NOW, bench.CASES)
    yield conn, right
    conn.close()


@pytest.mark.parametrize("mistake", MISTAKES, ids=lambda m: m.__name__)
def test_the_benchmark_catches(mistake, made_up, monkeypatch):
    conn, right = made_up
    mistake(monkeypatch)
    assert bench.differences(right, bench.numbers(conn, bench.NOW, bench.CASES))


# --- the skill chart, the related-skills panel and the drawer's suggestions (HIR-988) ------


@pytest.fixture(scope="module")
def made_up_skills(tmp_path_factory):
    path = tmp_path_factory.mktemp("bench") / "bench.db"
    bench.build_database(path, jobs=800)
    conn = db.connect_readonly(path)
    with bench.made_up_scope():
        right = bench.skill_numbers(conn, bench.NOW)
    yield conn, right
    conn.close()


def test_the_skill_spread_moves_no_filter_menu_number(tmp_path):
    """The skills added for the skill answers are never ones the filter-menu cases pick."""
    assert not {s for s, *_ in bench.SPREAD} & set(bench.SKILLS)
    path = tmp_path / "bench.db"
    bench.build_database(path, jobs=300)
    conn = db.connect(path)
    before = bench.numbers(conn, bench.NOW, bench.CASES)
    spread = [s for s, *_ in bench.SPREAD]
    marks = ",".join("?" * len(spread))
    # HIR-456 hides thin (< THIN_CHARS), already-read jobs whose last skill is removed;
    # leave SPREAD on those jobs so this still checks that filter-menu cases never pick SPREAD.
    conn.execute(
        f"DELETE FROM skill_mention WHERE skill_id IN ({marks})"
        " AND job_id NOT IN ("
        "   SELECT j.id FROM job j WHERE length(j.description_text) < ?"
        f"   AND NOT EXISTS (SELECT 1 FROM skill_mention m WHERE m.job_id = j.id"
        f"                   AND m.skill_id NOT IN ({marks}))"
        " )",
        [*spread, q.THIN_CHARS, *spread],
    )
    conn.commit()
    assert bench.numbers(conn, bench.NOW, bench.CASES) == before
    conn.close()


def test_launching_the_hidden_track_moves_no_number_and_its_mistake_is_still_caught(
    made_up, made_up_skills, monkeypatch
):
    """HIR-1103: the day Software Engineer goes live on the site, the made-up jobs give the
    same answers, and showing hidden tracks is still a mistake the benchmark sees."""
    launched = {**SITE_TRACKS}
    launched[bench.HIDDEN_FAMILY] = replace(SITE_TRACKS[bench.HIDDEN_FAMILY], state=scope.LIVE)
    (conn, right), (_, right_skills) = made_up, made_up_skills
    # Not monkeypatch: it would put back the pinned tracks after the pin was undone.
    before, scope.TRACKS = scope.TRACKS, launched
    try:
        with bench.made_up_scope():
            assert not bench.differences(right, bench.numbers(conn, bench.NOW, bench.CASES))
            assert not bench.differences(right_skills, bench.skill_numbers(conn, bench.NOW))
            hidden_tracks_are_shown(monkeypatch)
            assert bench.differences(right, bench.numbers(conn, bench.NOW, bench.CASES))
        assert scope.TRACKS is launched  # put back as it was
    finally:
        scope.TRACKS = before


def test_the_laid_out_jobs_decide_the_rows_they_are_laid_out_for(made_up_skills):
    """The tenth row goes to the tie on lift with the most jobs (tie-2, not tie-1 or tie-3),
    and a skill exactly on the 75% line is shown while one just above it is not."""
    _, found = made_up_skills
    tie = found["related skills: tie for the tenth row"]["order"].split()
    assert len(tie) == 10 and "tie-2" in tie and not {"tie-1", "tie-3"} & set(tie)
    assert found["related skills: on the 75% line"]["order"] == "line-75"


def test_every_skill_answer_has_named_cases_and_combinations(made_up_skills):
    _, found = made_up_skills
    for name, _, cases in bench.SKILL_ANSWERS:
        for case in cases:
            assert f"{name}: {case}" in found
        assert f"{name}: combination 1" in found
    assert all(found[f"related skills: {case}"]["selected_count"] for case in bench.RELATED_CASES)


def test_one_wrong_skill_number_is_named_and_fails_the_command(
    small, tmp_path, monkeypatch, capsys
):
    saved = str(tmp_path / "numbers.json")
    bench.main(["--repeats", "1", "--save", saved])
    right = q.skills_together

    def one_off(conn, filters, now):
        answer = right(conn, filters, now)
        if "linux" in answer["together"].get("git", {}):
            answer["together"]["git"]["linux"] += 1
        return answer

    monkeypatch.setattr(q, "skills_together", one_off)
    assert bench.main(["--repeats", "1", "--compare", saved]) == 1
    out = capsys.readouterr().out
    assert "DIFFERENT  suggested skills: every city, open: together.git.linux was" in out


right_frequency, right_related, right_together = (
    q.skill_frequency,
    q.related_skills,
    q.skills_together,
)


def related_keeps_a_skill_too_few_jobs_share(mp):
    mp.setattr(q, "MIN_CO_JOBS", q.MIN_CO_JOBS - 1)


def related_drops_a_skill_enough_jobs_share(mp):
    mp.setattr(q, "MIN_CO_JOBS", q.MIN_CO_JOBS + 1)


def related_keeps_a_skill_in_nearly_every_job(mp):
    mp.setattr(q, "BASELINE_CEILING", 1.0)


def related_keeps_a_skill_just_above_the_line(mp):
    mp.setattr(q, "BASELINE_CEILING", 0.76)


def related_drops_a_skill_exactly_on_the_line(mp):
    """As `>=` in place of `>`: with whole job counts, the same rows."""
    mp.setattr(q, "BASELINE_CEILING", q.BASELINE_CEILING - 1e-9)


def _related_picked_by(name, order):
    """The panel's ten rows picked from every row in another order, then shown as usual."""

    def mistake(mp):
        def picked(conn, filters, now):
            mp.setattr(q, "RELATED_LIMIT", 10**6)
            answer = right_related(conn, filters, now)
            mp.setattr(q, "RELATED_LIMIT", 10)
            top = sorted(answer["skills"], key=order)[:10]
            top.sort(key=lambda s: (-s["pct"], -s["count"], s["skill_id"]))
            return answer | {"skills": top}

        mp.setattr(q, "related_skills", picked)

    mistake.__name__ = name
    return mistake


related_ties_ignore_the_count = _related_picked_by(
    "related_ties_ignore_the_count", lambda s: (-s["lift"], s["skill_id"])
)
related_ties_go_to_the_fewest_jobs = _related_picked_by(
    "related_ties_go_to_the_fewest_jobs", lambda s: (-s["lift"], s["count"], s["skill_id"])
)
related_ties_go_to_the_last_skill_id = _related_picked_by(  # ids compared backwards
    "related_ties_go_to_the_last_skill_id",
    lambda s: (-s["lift"], -s["count"], [-ord(ch) for ch in s["skill_id"]]),
)


def related_shows_one_row_too_many(mp):
    mp.setattr(q, "RELATED_LIMIT", q.RELATED_LIMIT + 1)


def related_shows_one_row_too_few(mp):
    mp.setattr(q, "RELATED_LIMIT", q.RELATED_LIMIT - 1)


def the_drawer_suggests_from_one_skill_too_many(mp):
    mp.setattr(q, "SUGGEST_POOL", q.SUGGEST_POOL + 1)


def the_drawer_suggests_from_one_skill_too_few(mp):
    mp.setattr(q, "SUGGEST_POOL", q.SUGGEST_POOL - 1)


def nice_to_have_mentions_count_as_required(mp):
    mp.setattr(q, "_mention_clause", lambda filters, alias="m": ("1=1", []))


def a_job_counts_in_one_of_its_places_only(mp):
    mp.setattr(
        q,
        "_public_place",
        lambda column: (
            f"{column} = (SELECT min(x.place) FROM job_place x WHERE x.job_id = jpl.job_id)",
            [],
        ),
    )


def a_job_in_two_places_counts_twice(mp):
    def summed(conn, filters, now):
        answer = right_frequency(conn, filters, now)
        for skill in answer["skills"]:
            skill["count"] = sum(skill["by_city"].values()) or skill["count"]
        return answer

    mp.setattr(q, "skill_frequency", summed)


def ties_are_broken_the_other_way(mp):
    def reordered(conn, filters, now):
        answer = right_frequency(conn, filters, now)
        answer["skills"].sort(key=lambda s: s["skill_id"], reverse=True)
        answer["skills"].sort(key=lambda s: -s["count"])
        return answer

    mp.setattr(q, "skill_frequency", reordered)


def lift_is_worked_out_from_rounded_shares(mp):
    def rounded(conn, filters, now):
        answer = right_related(conn, filters, now)
        for skill in answer["skills"]:
            skill["lift"] = round(skill["pct"] / skill["base_pct"], 3)
        return answer

    mp.setattr(q, "related_skills", rounded)


def a_skill_is_counted_beside_itself(mp):
    def with_itself(conn, filters, now):
        answer = right_together(conn, filters, now)
        for skill in answer["skills"]:
            answer["together"][skill["skill_id"]][skill["skill_id"]] = skill["count"]
        return answer

    mp.setattr(q, "skills_together", with_itself)


# The filter-menu mistakes that change which jobs a skill answer reads. The searches are
# left out: the skill answers never narrow by a company, a title or posting words. So is
# the list taking the chart's rule, which the chart already keeps.
LIST_ONLY = {
    the_search_skips_the_title,
    the_search_matches_parts_of_words,
    two_searched_words_mean_either,
    two_posting_words_mean_either,
    two_searched_words_may_stand_anywhere,
    two_posting_words_must_stand_together,
    posting_words_match_longer_words,
    the_list_leaves_out_what_only_the_chart_should,
}
SKILL_MISTAKES = [m for m in MISTAKES if m not in LIST_ONLY] + [
    the_chart_counts_what_only_the_list_shows,
    related_keeps_a_skill_too_few_jobs_share,
    related_drops_a_skill_enough_jobs_share,
    related_keeps_a_skill_in_nearly_every_job,
    related_keeps_a_skill_just_above_the_line,
    related_drops_a_skill_exactly_on_the_line,
    related_ties_ignore_the_count,
    related_ties_go_to_the_fewest_jobs,
    related_ties_go_to_the_last_skill_id,
    related_shows_one_row_too_many,
    related_shows_one_row_too_few,
    the_drawer_suggests_from_one_skill_too_many,
    the_drawer_suggests_from_one_skill_too_few,
    nice_to_have_mentions_count_as_required,
    a_job_counts_in_one_of_its_places_only,
    a_job_in_two_places_counts_twice,
    ties_are_broken_the_other_way,
    lift_is_worked_out_from_rounded_shares,
    a_skill_is_counted_beside_itself,
]


@pytest.mark.parametrize("mistake", SKILL_MISTAKES, ids=lambda m: m.__name__)
def test_the_benchmark_catches_in_the_skill_answers(mistake, made_up_skills, monkeypatch):
    conn, right = made_up_skills
    mistake(monkeypatch)
    assert bench.differences(right, bench.skill_numbers(conn, bench.NOW))
