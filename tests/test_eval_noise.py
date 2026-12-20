"""The noise report (HIR-992 step 1): how much readings of one unchanged reader differ.

What matters: a posting that flips between readings counts as noise and one that never
does counts as none; the smallest drop the check can see grows with that noise and
shrinks with more readings; more postings are needed for a smaller drop, by the square;
and two different readers are never mixed into one noise figure.
"""

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import eval_noise  # noqa: E402

# ---------------------------------------------------------------- per posting


def test_a_posting_that_never_flips_adds_no_noise():
    assert eval_noise.posting_variance([True, True, True]) == 0
    assert eval_noise.posting_variance([False, False, False]) == 0


def test_a_posting_right_half_the_time_is_the_noisiest():
    half = eval_noise.posting_variance([True, False, True, False])
    third = eval_noise.posting_variance([True, False, False, False])
    assert half > third > 0
    # p(1-p) * m/(m-1): 0.25 * 4/3
    assert half == pytest.approx(1 / 3)


def test_unscored_readings_are_skipped_and_one_reading_says_nothing():
    assert eval_noise.posting_variance([True, None, False]) == pytest.approx(0.5)
    assert eval_noise.posting_variance([True, None, None]) is None


def test_attribute_spread_is_the_root_of_summed_posting_variances_over_n():
    by_golden = {"a": [True, False], "b": [True, True], "c": [False, False], "d": [None]}
    sd, n = eval_noise.attribute_sd(by_golden)
    assert n == 3  # d has no two scored readings
    assert sd == pytest.approx(math.sqrt(0.5) / 3)


def test_unstable_lists_only_postings_whose_readings_disagree_worst_first():
    by_golden = {
        "steady": [True, True, True],
        "wrong": [False, False, False],
        "coin": [True, False, True, False],
        "once": [True, True, True, False],
    }
    assert eval_noise.unstable(by_golden) == [("coin", 2, 4), ("once", 3, 4)]


# ---------------------------------------------------------------- sizing


def test_smallest_drop_follows_the_formula_and_shrinks_with_more_readings():
    three = eval_noise.smallest_drop(0.01, 3)
    assert three == pytest.approx((1.96 + 0.8416) * 0.01 * math.sqrt(2 / 3))
    assert eval_noise.smallest_drop(0.01, 6) < three
    assert eval_noise.smallest_drop(None, 3) is None


def test_half_the_drop_needs_four_times_the_postings():
    two = eval_noise.postings_needed(0.04, 74, 0.02)
    one = eval_noise.postings_needed(0.04, 74, 0.01)
    assert two == 296
    assert one == 1184


def test_no_spread_sizes_nothing_rather_than_one_posting():
    assert eval_noise.postings_needed(0.0, 74, 0.02) is None
    assert eval_noise.postings_needed(None, 74, 0.02) is None


# ---------------------------------------------------------------- rows


def summary(runs, extractor="x2-abc", split="dev"):
    return {
        "meta": {
            "run_id": "r",
            "split": split,
            "n_goldens": 4,
            "repeats": len(runs),
            "model": "m",
            "extractor_version": extractor,
            "taxonomy_version": 1,
        },
        "runs": runs,
    }


def test_rows_take_skill_spread_from_readings_and_fact_spread_from_postings():
    s1 = summary([{"f1": 0.90, "degree_accuracy": 0.75}, {"f1": 0.92, "degree_accuracy": 1.0}])
    s2 = summary([{"f1": 0.94, "degree_accuracy": 0.75}])
    hits = {"degree_accuracy": {"a": [True, True, False], "b": [True, True, True]}}
    rows = {r["metric"]: r for r in eval_noise.noise_rows([s1, s2], hits, 4)}

    f1 = rows["f1"]
    assert f1["readings"] == 3
    assert f1["sd_from"] == "readings"
    assert f1["sd"] == pytest.approx(0.02)
    assert f1["n"] == 4

    deg = rows["degree_accuracy"]
    assert deg["sd_from"] == "postings"
    assert deg["n"] == 2
    assert deg["unstable"] == [("a", 2, 3)]
    assert deg["sd"] == pytest.approx(math.sqrt(1 / 3) / 2)

    # a metric no reading has is reported empty, not as zero noise
    assert rows["group_f1"]["sd"] is None
    assert rows["group_f1"]["needed"][0.02] is None


def test_render_names_every_score_in_plain_words_and_lists_flipping_postings():
    s = summary([{"f1": 0.90}, {"f1": 0.92}])
    hits = {"degree_accuracy": {"golden_054": [True, False], "golden_001": [True, True]}}
    rows = eval_noise.noise_rows([s], hits, 4)
    meta = {
        "extractor_version": "x2-abc",
        "model": "m",
        "taxonomy_version": 1,
        "n_goldens": 4,
        "readings": 2,
        "runs": ["r"],
    }
    text = eval_noise.render(rows, meta, 3)
    assert "skills overall (F1)" in text
    assert "`golden_054` (1 of 2 right)" in text
    assert "`golden_001`" not in text


# ---------------------------------------------------------------- I/O guards


def _write_run(root: Path, name: str, s: dict) -> Path:
    d = root / name
    d.mkdir()
    (d / "summary.json").write_text(json.dumps(s))
    (d / "predictions.jsonl").write_text("")
    return d


def test_two_different_readers_are_never_mixed(tmp_path):
    a = _write_run(tmp_path, "a", summary([{"f1": 0.9}], extractor="x2-one"))
    b = _write_run(tmp_path, "b", summary([{"f1": 0.9}], extractor="x2-two"))
    with pytest.raises(SystemExit, match="different readers"):
        eval_noise.load([str(a), str(b)])


def test_held_out_runs_are_refused(tmp_path):
    a = _write_run(tmp_path, "a", summary([{"f1": 0.9}], split="heldout"))
    with pytest.raises(SystemExit, match="sealed"):
        eval_noise.load([str(a)])


def test_report_runs_on_the_two_committed_runs_of_one_reader(capsys):
    runs = sorted(
        p.parent.name for p in (ROOT / "evals/results").glob("*_dev_x2-8975b33d10/summary.json")
    )
    assert len(runs) >= 2, "two committed runs of one reader are this test's input"
    assert eval_noise.main(runs[:2]) == 0
    out = capsys.readouterr().out
    assert "How much identical readings differ" in out
    assert "| degree |" in out


def test_the_noise_job_commits_its_paid_readings_before_it_builds_the_report():
    """HIR-1196: the report script may be missing on the branch; the readings are paid for."""
    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "eval-noise.yml").read_text())
    names = [s.get("name") or "" for s in wf["jobs"]["noise"]["steps"]]
    read = names.index("Read the dev postings several times")
    commit = names.index("Commit the readings to the branch")
    report = names.index("Build the noise report")
    post = names.index("Post the report on the pull request")
    assert read < commit < report < post


# ---------------------------------------------------------------- answer keys (HIR-1246)


def _committed_run() -> Path:
    runs = sorted((ROOT / "evals/results").glob("*_dev_x2-8975b33d10/summary.json"))
    assert runs, "a committed run scored against today's answer keys is this test's input"
    return runs[0].parent


def test_a_run_scored_against_todays_answer_keys_is_accepted():
    d = _committed_run()
    s = json.loads((d / "summary.json").read_text())
    goldens = eval_noise.eval_table.load_goldens()
    per_run = eval_noise.scored_against_todays_keys([d], [s], goldens)
    assert len(per_run) == 1 and per_run[0]["seniority_accuracy"]


def test_a_relabelled_posting_refuses_the_run():
    # A posting relabelled after the run was scored: its stored seniority score no longer
    # comes back, and the posting would otherwise read as the reader disagreeing with itself.
    d = _committed_run()
    s = json.loads((d / "summary.json").read_text())
    goldens = eval_noise.eval_table.load_goldens()
    gid = next(iter(eval_noise.eval_table.per_golden_hits(d, goldens)["seniority_accuracy"]))
    old = goldens[gid]["seniority"]
    goldens[gid] = {**goldens[gid], "seniority": "lead" if old != "lead" else "junior"}
    with pytest.raises(SystemExit, match="older answer keys"):
        eval_noise.scored_against_todays_keys([d], [s], goldens)


def test_a_run_with_no_per_posting_readings_is_refused(tmp_path):
    s = summary([{"f1": 0.9, "degree_accuracy": 1.0}])
    a = _write_run(tmp_path, "a", s)
    with pytest.raises(SystemExit, match="no per-posting readings"):
        eval_noise.scored_against_todays_keys([a], [s], eval_noise.eval_table.load_goldens())


def test_report_refuses_an_old_run_scored_before_a_relabel():
    # October's runs predate attributes added to the answer keys since.
    old = sorted(
        p.parent.name for p in (ROOT / "evals/results").glob("20261016T*_dev_*/summary.json")
    )
    assert old, "an October run is this test's input"
    with pytest.raises(SystemExit, match="older answer keys"):
        eval_noise.main(old[:1])
