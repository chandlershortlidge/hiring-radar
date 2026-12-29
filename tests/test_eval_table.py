"""The eval gate's table (AGENTS.md "The eval gate", HIR-133).

What matters here is the gate, not the prose: a drop past 0.02 must be caught and named,
a metric present on one side only must never become a delta against zero, and the
baseline must come from git rather than from whatever happens to be in the working tree.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import eval_table  # noqa: E402


def summary(
    run_id="20261103T120000Z_dev_x2-abc",
    split="dev",
    extractor="x2-abc",
    taxonomy_version=8,
    **metrics,
):
    return {
        "meta": {
            "run_id": run_id,
            "split": split,
            "n_goldens": 20,
            "repeats": 3,
            "model": "claude-sonnet-5-5",
            "extractor_version": extractor,
            "taxonomy_version": taxonomy_version,
        },
        "aggregate": {k: {"mean": v, "min": v, "max": v, "n": 3} for k, v in metrics.items()},
    }


# ---------------------------------------------------------------- compare


def test_delta_is_current_minus_baseline():
    rows = compare_one(current=0.90, baseline=0.88)
    assert rows[0]["delta"] == pytest.approx(0.02)

    rows = compare_one(current=0.85, baseline=0.90)
    assert rows[0]["delta"] == pytest.approx(-0.05)


def compare_one(current, baseline):
    return eval_table.compare(summary(f1=current), summary(f1=baseline))


def test_metric_order_follows_the_current_run():
    rows = eval_table.compare(
        summary(precision=0.8, recall=0.9, f1=0.85),
        summary(f1=0.80, recall=0.9, precision=0.8),
    )
    assert [r["metric"] for r in rows] == ["precision", "recall", "f1"]


def test_metric_only_the_baseline_had_still_appears_with_no_delta():
    """A metric dropped from the suite must not silently leave the gate."""
    rows = eval_table.compare(summary(f1=0.9), summary(f1=0.9, top10_overlap=0.8))
    dropped = [r for r in rows if r["metric"] == "top10_overlap"]
    assert dropped and dropped[0]["current"] is None
    assert dropped[0]["baseline"] == 0.8
    assert dropped[0]["delta"] is None


def test_new_metric_has_no_delta_rather_than_a_delta_against_zero():
    rows = eval_table.compare(summary(f1=0.955, brand_new=0.5), summary(f1=0.955))
    new = [r for r in rows if r["metric"] == "brand_new"][0]
    assert new["baseline"] is None and new["delta"] is None
    assert eval_table.regressions(rows) == []


def test_no_baseline_leaves_every_delta_empty():
    rows = eval_table.compare(summary(f1=0.9, precision=0.8), None)
    assert all(r["baseline"] is None and r["delta"] is None for r in rows)


# ---------------------------------------------------------------- the stop line


def test_drop_past_the_stop_line_is_a_regression():
    rows = eval_table.compare(summary(f1=0.87), summary(f1=0.90))
    assert [r["metric"] for r in eval_table.regressions(rows)] == ["f1"]


def test_drop_of_exactly_the_stop_line_is_not_more_than_it():
    """Non-f1 skill scores keep STOP_DROP=0.02, so 0.02 itself passes."""
    rows = eval_table.compare(summary(precision=0.88), summary(precision=0.90))
    assert eval_table.regressions(rows) == []


def test_a_rise_is_never_a_regression():
    rows = eval_table.compare(summary(f1=0.99), summary(f1=0.50))
    assert eval_table.regressions(rows) == []


def test_every_metric_is_gated_not_just_the_headline_ones():
    rows = eval_table.compare(
        summary(f1=0.955, degree_accuracy=0.60),
        summary(f1=0.955, degree_accuracy=0.95),
    )
    assert [r["metric"] for r in eval_table.regressions(rows)] == ["degree_accuracy"]


def test_the_ranking_scores_never_stop_the_merge():
    """HIR-184, DECISIONS 2026-12-01: the 5 Nov top-ten drop (0.833 -> 0.767) was noise
    Chandler cleared by merging; the two ranking scores are reported, not gated."""
    rows = eval_table.compare(
        summary(f1=0.955, top10_overlap=0.767, rank_spearman=0.70),
        summary(f1=0.955, top10_overlap=0.833, rank_spearman=0.90),
    )
    assert eval_table.regressions(rows) == []


def test_a_skill_score_beside_a_ranking_score_still_stops_the_merge():
    rows = eval_table.compare(
        summary(f1=0.85, top10_overlap=0.5),
        summary(f1=0.90, top10_overlap=0.9),
    )
    assert [r["metric"] for r in eval_table.regressions(rows)] == ["f1"]


# ---------------------------------------------------------------- render


def test_a_ranking_drop_is_shown_unflagged_and_said_to_be_ungated():
    cur, base = summary(f1=0.955, top10_overlap=0.7), summary(f1=0.955, top10_overlap=0.8)
    out = eval_table.render(eval_table.compare(cur, base), cur, base)
    assert "| top10_overlap | 0.800 | 0.700 | -0.100 |" in out
    assert "⚠" not in out
    assert "top10_overlap is never judged on the drop" in out
    assert "do not merge" not in out


def test_table_says_when_the_skill_list_differs_between_the_runs():
    """HIR-184: a delta that arrived with someone else's skill-list change must not read
    as the branch's own."""
    cur, base = summary(f1=0.9, taxonomy_version=10), summary(f1=0.9, taxonomy_version=9)
    out = eval_table.render(eval_table.compare(cur, base), cur, base)
    assert "skill list differs between the two runs** (v9 → v10)" in out


def test_table_is_silent_about_the_skill_list_when_it_is_the_same():
    cur, base = summary(f1=0.9), summary(f1=0.9)
    out = eval_table.render(eval_table.compare(cur, base), cur, base)
    assert "skill list differs" not in out


def test_table_names_the_regressed_metric_and_says_do_not_merge():
    cur, base = (
        summary(f1=0.85),
        summary(
            f1=0.95, run_id="20261101T100707Z_dev_x2-old", extractor="x2-old", taxonomy_version=5
        ),
    )
    out = eval_table.render(eval_table.compare(cur, base), cur, base)
    assert "do not merge" in out
    assert "f1 (0.850, Δ=-0.100, below floor 0.945)" in out
    assert "Needs Chandler" in out


def test_clean_table_says_so_and_shows_both_run_ids():
    cur = summary(f1=0.9551, run_id="20261103T120000Z_dev_x2-new", extractor="x2-new")
    base = summary(
        f1=0.9537, run_id="20261101T100707Z_dev_x2-old", extractor="x2-old", taxonomy_version=5
    )
    out = eval_table.render(eval_table.compare(cur, base), cur, base)
    assert "Nothing over the stop line" in out
    assert "do not merge" not in out
    assert "20261103T120000Z_dev_x2-new" in out and "20261101T100707Z_dev_x2-old" in out
    assert "skill list v8" in out and "skill list v5" in out
    assert "| f1 | 0.954 | 0.955 | +0.001 |" in out


def test_first_ever_run_renders_without_deltas():
    cur = summary(f1=0.9)
    out = eval_table.render(eval_table.compare(cur, None), cur, None)
    assert "becomes the first baseline" in out
    assert "Δ" not in out


def test_an_unchanged_metric_reads_as_zero_not_as_a_rounding_sign():
    cur, base = summary(f1=0.9), summary(f1=0.9)
    out = eval_table.render(eval_table.compare(cur, base), cur, base)
    assert "±0.000" in out


# ---------------------------------------------------------------- baseline from git


@pytest.fixture
def repo(tmp_path):
    """A git repo holding two committed dev runs, one held-out run, and one uncommitted."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)

    def write(run_id, folder="evals/results", **kw):
        d = tmp_path / folder / run_id
        d.mkdir(parents=True)
        (d / "summary.json").write_text(json.dumps(summary(run_id=run_id, **kw)))

    write("20261016T084520Z_dev_x2-first", extractor="x2-first", f1=0.80)
    write("20261101T100707Z_dev_x2-latest", extractor="x2-latest", f1=0.92)
    write("20261102T100707Z_heldout_x2-latest", split="heldout", f1=0.99)
    # An experiment: a dev run of something production does not run, e.g. another model.
    write(
        "20261119T150000Z_dev_x2-haiku", folder="evals/experiments", extractor="x2-haiku", f1=0.95
    )
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "runs"], cwd=tmp_path, check=True)

    write("20261103T120000Z_dev_x2-uncommitted", extractor="x2-new", f1=0.95)
    return tmp_path


def test_baseline_is_the_newest_committed_dev_run(repo):
    base = eval_table.load_baseline(repo)
    assert base["meta"]["run_id"] == "20261101T100707Z_dev_x2-latest"


def test_an_uncommitted_run_is_not_a_baseline(repo):
    """It has to be something the next branch will also see."""
    ids = [p.parent.name for p in eval_table.committed_dev_summaries(repo)]
    assert "20261103T120000Z_dev_x2-uncommitted" not in ids


def test_heldout_runs_are_never_the_baseline(repo):
    ids = [p.parent.name for p in eval_table.committed_dev_summaries(repo)]
    assert all("heldout" not in i for i in ids)


def test_experiment_runs_are_never_the_baseline(repo):
    """A run under evals/experiments/ measures something production does not run — another
    model, a prompt trial. It is committed so its numbers can be checked later, but it must
    never become the gate's baseline: the next extractor change would then be measured
    against a model nobody is using (HIR-223).
    """
    ids = [p.parent.name for p in eval_table.committed_dev_summaries(repo)]
    assert "20261119T150000Z_dev_x2-haiku" not in ids
    assert eval_table.load_baseline(repo)["meta"]["run_id"] == "20261101T100707Z_dev_x2-latest"


def test_the_run_being_reported_is_excluded_from_its_own_baseline(repo):
    """The gate commits the run in the same PR, so by table-building time it may already
    be committed — comparing it with itself would show every delta as zero."""
    base = eval_table.load_baseline(repo, exclude_run_id="20261101T100707Z_dev_x2-latest")
    assert base["meta"]["run_id"] == "20261016T084520Z_dev_x2-first"


def test_no_committed_dev_run_gives_no_baseline(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    assert eval_table.load_baseline(tmp_path) is None


# ---------------------------------------------------------------- CLI


def test_heldout_run_is_refused(repo, monkeypatch):
    monkeypatch.setattr(eval_table, "ROOT", repo)
    with pytest.raises(SystemExit, match="held-out is release-only"):
        eval_table.main([str(repo / "evals/results/20261102T100707Z_heldout_x2-latest")])


def test_exit_code_is_nonzero_on_a_regression(repo, monkeypatch, capsys):
    monkeypatch.setattr(eval_table, "ROOT", repo)
    bad = repo / "evals/results/20261103T120000Z_dev_x2-regressed"
    bad.mkdir(parents=True)
    (bad / "summary.json").write_text(
        json.dumps(summary(run_id=bad.name, extractor="x2-bad", f1=0.80))
    )

    assert eval_table.main([str(bad)]) == 1
    assert "do not merge" in capsys.readouterr().out


def test_exit_code_is_zero_on_a_clean_run(repo, monkeypatch, capsys):
    monkeypatch.setattr(eval_table, "ROOT", repo)
    good = repo / "evals/results/20261103T120000Z_dev_x2-uncommitted"
    assert eval_table.main([str(good)]) == 0
    assert "Nothing over the stop line" in capsys.readouterr().out


def test_a_run_id_resolves_as_well_as_a_path(repo):
    p = eval_table.resolve_run("20261101T100707Z_dev_x2-latest", repo)
    assert p == repo / "evals/results/20261101T100707Z_dev_x2-latest/summary.json"


def test_an_unknown_run_says_so(repo):
    with pytest.raises(SystemExit, match="no summary.json"):
        eval_table.resolve_run("nope", repo)


# ---------------------------------------------------------------- the exemption


def test_version_check_matches_when_the_baseline_measured_this_extractor(repo, monkeypatch):
    """The exemption: same extractor_version means the committed baseline already scored
    this exact prompt, schema, model and skill list, so a run cannot say anything new."""
    monkeypatch.setattr(
        eval_table, "load_baseline", lambda root=None: summary(extractor="x2-latest")
    )
    monkeypatch.setitem(sys.modules, "app.extract", _fake_extract("x2-latest"))
    current, baseline, measured = eval_table.version_check(ROOT)
    assert current == "x2-latest" and measured is True


def test_version_check_differs_when_the_extractor_moved(repo, monkeypatch):
    monkeypatch.setattr(eval_table, "load_baseline", lambda root=None: summary(extractor="x2-old"))
    monkeypatch.setitem(sys.modules, "app.extract", _fake_extract("x2-new"))
    current, baseline, measured = eval_table.version_check(ROOT)
    assert current == "x2-new" and measured is False


def test_version_check_with_no_baseline_never_exempts(monkeypatch):
    monkeypatch.setattr(eval_table, "load_baseline", lambda root=None: None)
    monkeypatch.setitem(sys.modules, "app.extract", _fake_extract("x2-new"))
    _, baseline, measured = eval_table.version_check(ROOT)
    assert baseline is None and measured is False


def _fake_extract(version):
    import types

    m = types.ModuleType("app.extract")
    m.DEFAULT_MODEL = "claude-sonnet-5-5"
    m.extractor_version = lambda tax, model: version
    return m


# ------------------------------------------------- flipped Goldens (HIR-164)
#
# The gate's point: on 20 Goldens one yes/no answer is 0.05, so a fractional stop line
# cannot separate one unlucky posting from a regression. These check that the attribute
# scores are judged on counted flips, that the skill scores are not, and that a count
# nobody can trust is never reported as if it were one.


def hits(**by_metric):
    """{metric: {golden_id: [hit per repeat]}}."""
    return {m: dict(v) for m, v in by_metric.items()}


def test_majority_over_repeats_ignores_one_unlucky_repeat():
    assert eval_table._majority([True, True, False]) is True
    assert eval_table._majority([False, False, True]) is False


def test_a_tied_golden_is_evidence_for_neither_side():
    assert eval_table._majority([True, False]) is None
    assert eval_table._majority([]) is None


def test_flip_is_counted_only_when_a_golden_goes_from_right_to_wrong(monkeypatch):
    cur = hits(degree_accuracy={"golden_001": [False], "golden_002": [True], "golden_003": [True]})
    base = hits(degree_accuracy={"golden_001": [True], "golden_002": [False], "golden_003": [True]})
    monkeypatch.setattr(
        eval_table, "per_golden_hits", lambda d, g: cur if str(d) == "cur" else base
    )
    monkeypatch.setattr(eval_table, "reproduces_stored", lambda s, h: True)
    out = eval_table.flip_counts(Path("cur"), Path("base"), {}, {}, {})
    assert out["degree_accuracy"] == {"worse": 1, "better": 1, "n": 3}


def test_a_golden_only_one_run_scored_is_never_a_flip(monkeypatch):
    """Growing the dev set must not read as a regression."""
    cur = hits(degree_accuracy={"golden_001": [True], "golden_099": [False]})
    base = hits(degree_accuracy={"golden_001": [True]})
    monkeypatch.setattr(
        eval_table, "per_golden_hits", lambda d, g: cur if str(d) == "cur" else base
    )
    monkeypatch.setattr(eval_table, "reproduces_stored", lambda s, h: True)
    out = eval_table.flip_counts(Path("cur"), Path("base"), {}, {}, {})
    assert out["degree_accuracy"] == {"worse": 0, "better": 0, "n": 1}


def test_more_flips_than_the_limit_stops_the_merge():
    rows = eval_table.annotate_flips(
        eval_table.compare(summary(degree_accuracy=0.80), summary(degree_accuracy=0.95)),
        {"degree_accuracy": {"worse": 3, "better": 0, "n": 20}},
    )
    assert [r["metric"] for r in eval_table.regressions(rows)] == ["degree_accuracy"]


def test_flips_at_the_limit_pass_even_though_the_drop_is_large():
    """Two Goldens on a 20-Golden set is -0.10 — far past 0.02, and deliberately allowed."""
    rows = eval_table.annotate_flips(
        eval_table.compare(summary(degree_accuracy=0.85), summary(degree_accuracy=0.95)),
        {"degree_accuracy": {"worse": 2, "better": 0, "n": 20}},
    )
    assert eval_table.regressions(rows) == []


def test_improvements_never_stop_the_merge():
    rows = eval_table.annotate_flips(
        eval_table.compare(summary(degree_accuracy=0.95), summary(degree_accuracy=0.80)),
        {"degree_accuracy": {"worse": 0, "better": 3, "n": 20}},
    )
    assert eval_table.regressions(rows) == []


def test_a_skill_score_keeps_the_delta_rule_and_is_not_gated_on_flips():
    rows = eval_table.annotate_flips(
        eval_table.compare(summary(f1=0.90), summary(f1=0.95)),
        {"degree_accuracy": {"worse": 0, "better": 0, "n": 20}},
    )
    assert [r["metric"] for r in eval_table.regressions(rows)] == ["f1"]


def test_an_uncountable_flip_falls_back_to_the_delta_rule():
    """No flips attached: the attribute score is judged on 0.02 like everything else."""
    rows = eval_table.annotate_flips(
        eval_table.compare(summary(degree_accuracy=0.80), summary(degree_accuracy=0.95)), None
    )
    assert [r["metric"] for r in eval_table.regressions(rows)] == ["degree_accuracy"]


def test_relabelled_goldens_give_no_flip_count_rather_than_a_wrong_one(monkeypatch):
    monkeypatch.setattr(
        eval_table, "per_golden_hits", lambda d, g: hits(degree_accuracy={"golden_001": [True]})
    )
    monkeypatch.setattr(eval_table, "reproduces_stored", lambda s, h: False)
    assert eval_table.flip_counts(Path("cur"), Path("base"), {}, {}, {}) is None


def test_missing_predictions_give_no_flip_count(monkeypatch):
    monkeypatch.setattr(eval_table, "per_golden_hits", lambda d, g: {})
    assert eval_table.flip_counts(Path("cur"), Path("base"), {}, {}, {}) is None


def test_reproduces_stored_rejects_a_run_whose_numbers_do_not_come_back():
    stored = {"runs": [{"degree_accuracy": 1.0}]}
    assert (
        eval_table.reproduces_stored(stored, hits(degree_accuracy={"golden_001": [True]})) is True
    )
    assert (
        eval_table.reproduces_stored(stored, hits(degree_accuracy={"golden_001": [False]})) is False
    )


def test_table_shows_flips_as_counts_and_names_them_in_the_stop_line():
    cur, base = (
        summary(degree_accuracy=0.80),
        summary(degree_accuracy=0.95, run_id="20261101T100707Z_dev_x2-old", extractor="x2-old"),
    )
    rows = eval_table.annotate_flips(
        eval_table.compare(cur, base), {"degree_accuracy": {"worse": 3, "better": 1, "n": 20}}
    )
    out = eval_table.render(rows, cur, base)
    assert "| Goldens worse / better |" in out
    assert "**3 / 1** ⚠" in out
    assert "degree_accuracy (3 Goldens worse)" in out
    assert "do not merge" in out and "Needs Chandler" in out


def test_a_gated_row_does_not_also_flag_its_delta():
    """A 0.05 move is one Golden. Marking it as a drop would contradict this gate."""
    cur, base = summary(degree_accuracy=0.90), summary(degree_accuracy=0.95)
    rows = eval_table.annotate_flips(
        eval_table.compare(cur, base), {"degree_accuracy": {"worse": 1, "better": 0, "n": 20}}
    )
    out = eval_table.render(rows, cur, base)
    assert "| degree_accuracy | 0.950 | 0.900 | -0.050 | 1 / 0 |" in out
    assert "do not merge" not in out


def test_table_says_when_flips_could_not_be_counted():
    cur, base = summary(f1=0.90), summary(f1=0.91)
    out = eval_table.render(eval_table.compare(cur, base), cur, base)
    assert "could not be counted" in out and "relabelled" in out


# ------------------------------------- the production quote on flips (HIR-169)
#
# The quote score is scored only in repeats where the production class was right, so a
# Golden can be scored in repeat 1 and not repeat 2. The per-repeat lists must keep that gap
# or the next repeat's hit lands on the wrong index and rescoring stops reproducing the run.


def test_a_repeat_that_did_not_score_a_golden_keeps_its_place(tmp_path):
    goldens = {
        "g1": {"id": "g1", "production": "required", "production_signal": "in production"},
        "g2": {"id": "g2", "production": "required", "production_signal": "in production"},
    }
    right = {"requirement": "required", "signal": "run it in production"}
    wrong_quote = {"requirement": "required", "signal": "ship fast"}
    wrong_class = {"requirement": None, "signal": None}
    rows = [
        {"run": 1, "golden_id": "g1", "production": wrong_class},
        {"run": 1, "golden_id": "g2", "production": right},
        {"run": 2, "golden_id": "g1", "production": right},
        {"run": 2, "golden_id": "g2", "production": wrong_quote},
    ]
    (tmp_path / "predictions.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    hits = eval_table.per_golden_hits(tmp_path, goldens)
    assert hits["production_signal_agreement"] == {"g1": [None, True], "g2": [True, False]}
    # repeat 1 scored g2 only (1 of 1 right), repeat 2 scored both (1 of 2)
    stored = {
        "runs": [
            {"production_accuracy": 0.5, "production_signal_agreement": 1.0},
            {"production_accuracy": 1.0, "production_signal_agreement": 0.5},
        ]
    }
    assert eval_table.reproduces_stored(stored, hits) is True


def test_unscored_repeats_are_skipped_by_the_majority():
    assert eval_table._majority([None, True]) is True
    assert eval_table._majority([None, None]) is None
    assert eval_table._majority([True, None, False]) is None


def test_the_production_quote_is_judged_on_flips_not_on_the_drop():
    """One quote lost is a 0.11 drop on ~9 postings: under the limit, so it passes."""
    from app.evaluation import ATTRIBUTE_METRICS

    assert "production_signal_agreement" in ATTRIBUTE_METRICS
    rows = eval_table.annotate_flips(
        [
            {
                "metric": "production_signal_agreement",
                "current": 0.889,
                "baseline": 1.0,
                "delta": -0.111,
            }
        ],
        {"production_signal_agreement": {"worse": 1, "better": 0, "n": 9}},
    )
    assert eval_table.regressions(rows) == []


# ---------------------------------------------------------------- top-ten skills lost (HIR-135)


def with_tops(s, gold, *pred_tops):
    """A summary carrying one model top ten per reading, as run_eval stores them."""
    s["runs"] = [{"gold_top": gold, "pred_top": list(p)} for p in pred_tops]
    return s


GOLD = ["python", "llms", "rag", "agents", "apis", "cloud", "sql", "docker", "mlops", "evals"]


def judged(cur, base):
    rows = eval_table.compare(cur, base)
    return eval_table.annotate_top_ten(rows, eval_table.top_ten_lost(cur, base))


def test_the_hir_251_case_does_not_stop_the_merge():
    """DECISIONS 2026-12-15: `apis` was in the baseline's top ten in 1 of 3 readings and in
    none of the new run's. A fall of one reading is a tie at tenth place, not a loss."""
    without_apis = [g for g in GOLD if g != "apis"]
    base = with_tops(summary(top10_overlap=0.833), GOLD, without_apis, without_apis, GOLD)
    cur = with_tops(summary(top10_overlap=0.800), GOLD, without_apis, without_apis, without_apis)
    rows = judged(cur, base)
    assert eval_table.regressions(rows) == []
    out = eval_table.render(rows, cur, base)
    assert "No skill lost" in out
    assert "`apis` (1 → 0 of 3)" in out
    assert "do not merge" not in out


def test_a_skill_missing_in_two_of_three_readings_stops_the_merge():
    without_cloud = [g for g in GOLD if g != "cloud"] + ["vector-databases"]
    base = with_tops(summary(top10_overlap=0.9), GOLD, GOLD, GOLD, GOLD)
    cur = with_tops(summary(top10_overlap=0.833), GOLD, GOLD, without_cloud, without_cloud)
    rows = judged(cur, base)
    assert [r["metric"] for r in eval_table.regressions(rows)] == ["top10_overlap"]
    out = eval_table.render(rows, cur, base)
    assert "**Lost:** `cloud` (3 → 1 of 3)" in out
    assert "do not merge:** top10_overlap (lost from the top ten: cloud)" in out


def test_a_run_that_gains_a_skill_never_stops_the_merge():
    without_cloud = [g for g in GOLD if g != "cloud"] + ["excel"]
    base = with_tops(summary(top10_overlap=0.9), GOLD, without_cloud, without_cloud, without_cloud)
    cur = with_tops(summary(top10_overlap=1.0), GOLD, GOLD, GOLD, GOLD)
    assert eval_table.regressions(judged(cur, base)) == []


def test_the_table_still_shows_the_overlap_number_unflagged():
    without_cloud = [g for g in GOLD if g != "cloud"]
    base = with_tops(summary(top10_overlap=1.0), GOLD, GOLD, GOLD, GOLD)
    cur = with_tops(summary(top10_overlap=0.9), GOLD, without_cloud, without_cloud, without_cloud)
    out = eval_table.render(judged(cur, base), cur, base)
    assert "| top10_overlap | 1.000 | 0.900 | -0.100 | — |" in out


def test_runs_read_a_different_number_of_times_are_compared_on_the_readings_both_have():
    """Chandler, 5 Nov on HIR-135: a single reading against an average of three adds a step
    of its own. Three readings holding `cloud` once each must not count as 3 → 1."""
    without_cloud = [g for g in GOLD if g != "cloud"]
    base = with_tops(summary(top10_overlap=1.0), GOLD, GOLD, GOLD, GOLD)
    cur = with_tops(summary(top10_overlap=0.9), GOLD, without_cloud)
    top = eval_table.top_ten_lost(cur, base)
    assert top["repeats"] == 1
    assert top["lost"] == []
    out = eval_table.render(judged(cur, base), cur, base)
    assert "Compared on 1 reading of each run" in out
    assert "cannot stop this merge" in out


def test_a_run_without_per_reading_top_tens_is_not_checked_and_says_so():
    base = summary(top10_overlap=1.0)
    cur = with_tops(summary(top10_overlap=0.5), GOLD, [], [], [])
    assert eval_table.top_ten_lost(cur, base) is None
    rows = judged(cur, base)
    assert eval_table.regressions(rows) == []
    assert "could not be checked" in eval_table.render(rows, cur, base)


def test_the_rule_is_the_shared_function_not_a_copy(monkeypatch):
    """HIR-135 must call HIR-288's function rather than restate the rule."""
    import app.top_skills

    calls = []

    def fake(expected, baseline, new_run):
        calls.append((expected, baseline, new_run))
        return ["python"]

    monkeypatch.setattr(app.top_skills, "find_skills_dropped_from_top_10_skills", fake)
    base = with_tops(summary(top10_overlap=1.0), GOLD, GOLD, GOLD, GOLD)
    cur = with_tops(summary(top10_overlap=1.0), GOLD, GOLD, GOLD, GOLD)
    assert eval_table.top_ten_lost(cur, base)["lost"] == [
        {"skill": "python", "baseline": 3, "current": 3}
    ]
    assert calls == [(GOLD, [GOLD] * 3, [GOLD] * 3)]


# ---------------------------------------------------------------- baseline is main's (HIR-987)


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def workdir(tmp_path_factory):
    """Where choose_baseline writes main's copy of a run; the caller owns it (HIR-1108)."""
    return tmp_path_factory.mktemp("baseline")


@pytest.fixture
def pr_repo(tmp_path):
    """Main holds one dev run; a pull request's branch holds its own first run on top."""
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@t")
    _git(tmp_path, "config", "user.name", "t")

    def write(run_id, **kw):
        d = tmp_path / "evals/results" / run_id
        d.mkdir(parents=True)
        (d / "summary.json").write_text(json.dumps(summary(run_id=run_id, **kw)))

    write("20261215T090000Z_dev_x2-main", extractor="x2-main", f1=0.92)
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "main's run")
    _git(tmp_path, "switch", "-q", "-c", "pr")
    write("20261216T090000Z_dev_x2-pr", extractor="x2-pr", f1=0.80)
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "the pull request's first run")
    return tmp_path


def test_a_second_run_on_a_pull_request_is_compared_with_mains_newest_run(pr_repo, workdir):
    """PR 641: the second run was compared with the same PR's first run and read "nothing
    fell" although it was still worse than main. Two runs stored for one PR; the baseline
    must be main's."""
    path, source = eval_table.choose_baseline(
        pr_repo,
        exclude_run_id="20261217T090000Z_dev_x2-pr",
        ref="main",
        before="20261217T090000Z_dev_x2-pr",
        workdir=workdir,
    )
    assert source == "main"
    assert json.loads(path.read_text())["meta"]["run_id"] == "20261215T090000Z_dev_x2-main"


def test_mains_copy_is_used_even_when_the_branch_lacks_the_run(pr_repo, workdir):
    """A branch cut before main's newest run still gets main's run as baseline."""
    _git(pr_repo, "switch", "-q", "main")
    d = pr_repo / "evals/results/20261217T080000Z_dev_x2-newer"
    d.mkdir(parents=True)
    (d / "summary.json").write_text(json.dumps(summary(run_id=d.name, f1=0.95)))
    (d / "predictions.jsonl").write_text("")
    _git(pr_repo, "add", "-A")
    _git(pr_repo, "commit", "-qm", "newer run on main")
    _git(pr_repo, "switch", "-q", "pr")
    assert not d.exists()

    path, source = eval_table.choose_baseline(pr_repo, ref="main", workdir=workdir)
    assert source == "main"
    assert path.parent.name == "20261217T080000Z_dev_x2-newer"
    assert (path.parent / "predictions.jsonl").is_file()


def test_without_main_the_branchs_newest_run_stands_in_and_says_so(repo, workdir):
    path, source = eval_table.choose_baseline(repo, ref="origin/main", workdir=workdir)
    assert source == "branch"
    assert path.parent.name == "20261101T100707Z_dev_x2-latest"


def test_main_with_no_dev_run_gives_no_baseline(tmp_path, workdir):
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(
        tmp_path,
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "empty",
    )
    assert eval_table.choose_baseline(tmp_path, ref="main", workdir=workdir) == (
        None,
        "main",
    )


def test_the_table_says_in_words_whether_the_baseline_is_mains():
    cur, base = summary(f1=0.9), summary(run_id="20261215T090000Z_dev_x2-main", f1=0.9)
    rows = eval_table.compare(cur, base)
    on_main = eval_table.render(rows, cur, base, baseline_source="main")
    assert "main's newest score run made before this one" in on_main
    assert "20261215T090000Z_dev_x2-main" in on_main
    stand_in = eval_table.render(rows, cur, base, baseline_source="branch")
    assert "Main could not be read" in stand_in
    assert "does not clear the change against main" in stand_in


def test_the_cli_compares_with_main_not_the_prs_first_run(pr_repo, monkeypatch, capsys):
    """End to end: a second run equal to the PR's first run (worse than main) must still
    be stopped, because it is measured against main."""
    monkeypatch.setattr(eval_table, "ROOT", pr_repo)
    monkeypatch.setattr(eval_table, "MAIN_REF", "main")
    second = pr_repo / "evals/results/20261217T090000Z_dev_x2-pr"
    second.mkdir(parents=True)
    (second / "summary.json").write_text(
        json.dumps(summary(run_id=second.name, extractor="x2-pr", f1=0.80))
    )
    assert eval_table.main([str(second)]) == 1
    out = capsys.readouterr().out
    assert "20261215T090000Z_dev_x2-main" in out
    assert "main's newest score run made before this one" in out


# ---------------------------------------------------------------- never a later run (HIR-1108)


def _main_gains(repo, run_id, **kw):
    """Commit a dev run on main, after the pull request's branch was cut."""
    _git(repo, "switch", "-q", "main")
    d = repo / "evals/results" / run_id
    d.mkdir(parents=True)
    (d / "summary.json").write_text(json.dumps(summary(run_id=run_id, **kw)))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "a later run on main")
    _git(repo, "switch", "-q", "pr")


def test_a_run_main_gained_after_this_one_is_never_its_baseline(pr_repo, workdir):
    """The 17 Dec finding: main 1 Dec 0.90, the branch's run 2 Dec 0.91, then main gains
    3 Dec 0.94 from another change. The branch's run must still be measured against 1 Dec,
    the newest main run made before it, not against the later one."""
    _main_gains(pr_repo, "20261217T080000Z_dev_x2-other", f1=0.95)
    path, source = eval_table.choose_baseline(
        pr_repo,
        exclude_run_id="20261216T090000Z_dev_x2-pr",
        ref="main",
        before="20261216T090000Z_dev_x2-pr",
        workdir=workdir,
    )
    assert source == "main"
    assert path.parent.name == "20261215T090000Z_dev_x2-main"


def test_the_branch_stand_in_also_skips_later_runs(repo, workdir):
    """Without main, the stand-in from the branch obeys the same rule."""
    path, source = eval_table.choose_baseline(
        repo,
        ref="origin/main",
        before="20261101T100707Z_dev_x2-latest",
        workdir=workdir,
    )
    assert source == "branch"
    assert path.parent.name != "20261101T100707Z_dev_x2-latest"
    assert path.parent.name < "20261101T100707Z_dev_x2-latest"


def test_the_cli_ignores_a_later_main_run_and_leaves_no_folder(
    pr_repo, monkeypatch, capsys, tmp_path_factory
):
    """End to end, and the scratch copy of main's run is gone afterwards."""
    tmp = tmp_path_factory.mktemp("tmpdir")
    monkeypatch.setenv("TMPDIR", str(tmp))
    monkeypatch.setattr(eval_table.tempfile, "tempdir", None)
    monkeypatch.setattr(eval_table, "ROOT", pr_repo)
    monkeypatch.setattr(eval_table, "MAIN_REF", "main")
    _main_gains(pr_repo, "20261217T080000Z_dev_x2-other", f1=0.95)
    run = pr_repo / "evals/results/20261216T090000Z_dev_x2-pr"
    (run / "summary.json").write_text(
        json.dumps(summary(run_id=run.name, extractor="x2-pr", f1=0.95))
    )
    assert eval_table.main([str(run)]) == 0
    out = capsys.readouterr().out
    assert "20261215T090000Z_dev_x2-main" in out
    assert "20261217T080000Z_dev_x2-other" not in out
    assert list(tmp.iterdir()) == []


# ---------------------------------------------------------------- a second run confirms a stop (HIR-1034)


def test_flip_detail_names_the_goldens_that_got_worse(monkeypatch):
    cur = hits(degree_accuracy={"golden_001": [False], "golden_002": [True], "golden_003": [False]})
    base = hits(degree_accuracy={"golden_001": [True], "golden_002": [False], "golden_003": [True]})
    monkeypatch.setattr(
        eval_table, "per_golden_hits", lambda d, g: cur if str(d) == "cur" else base
    )
    monkeypatch.setattr(eval_table, "reproduces_stored", lambda s, h: True)
    out = eval_table.flip_detail(Path("cur"), Path("base"), {}, {}, {})
    assert out["degree_accuracy"]["worse_ids"] == ["golden_001", "golden_003"]
    assert out["degree_accuracy"]["worse"] == 2


def degree_rows(*worse_ids):
    """Rows for one run whose degree score lost `worse_ids` against main."""
    return eval_table.annotate_flips(
        eval_table.compare(summary(degree_accuracy=0.80), summary(degree_accuracy=0.95)),
        {
            "degree_accuracy": {
                "worse": len(worse_ids),
                "better": 0,
                "n": 20,
                "worse_ids": sorted(worse_ids),
            }
        },
    )


def test_three_goldens_worse_in_one_run_only_is_not_a_stop():
    """17 Dec: three postings had their degree read differently between identical runs. A
    different three each time is that noise, not a regression."""
    first = degree_rows("golden_001", "golden_002", "golden_003")
    second = degree_rows("golden_004", "golden_005", "golden_006")
    [outcome] = eval_table.confirm(first, second)
    assert outcome["metric"] == "degree_accuracy" and not outcome["confirmed"]
    assert "0 of the same Goldens" in outcome["why"]


def test_the_same_three_goldens_worse_in_both_runs_is_a_stop():
    first = degree_rows("golden_001", "golden_002", "golden_003")
    second = degree_rows("golden_001", "golden_002", "golden_003", "golden_009")
    [outcome] = eval_table.confirm(first, second)
    assert outcome["confirmed"]
    assert "golden_001, golden_002, golden_003" in outcome["why"]


def test_two_shared_goldens_are_within_the_stop_line_so_not_a_stop():
    """The stop line does not move: more than 2 of the same Goldens, not 2."""
    first = degree_rows("golden_001", "golden_002", "golden_003")
    second = degree_rows("golden_001", "golden_002", "golden_007")
    [outcome] = eval_table.confirm(first, second)
    assert not outcome["confirmed"]


def test_a_skill_score_past_the_line_in_both_runs_is_a_stop():
    base = summary(f1=0.95)
    first = eval_table.compare(summary(f1=0.90), base)
    second = eval_table.compare(summary(f1=0.92), base)
    [outcome] = eval_table.confirm(first, second)
    assert outcome["metric"] == "f1" and outcome["confirmed"]


def test_a_skill_score_past_the_line_in_one_run_only_is_not_a_stop():
    base = summary(precision=0.95)
    first = eval_table.compare(summary(precision=0.90), base)
    second = eval_table.compare(summary(precision=0.94), base)
    [outcome] = eval_table.confirm(first, second)
    assert not outcome["confirmed"]
    assert "first run only" in outcome["why"] and "-0.010" in outcome["why"]


def test_a_score_past_the_line_in_the_second_run_only_is_not_a_stop():
    base = summary(f1=0.95, recall=0.90)
    first = eval_table.compare(summary(f1=0.90, recall=0.90), base)
    second = eval_table.compare(summary(f1=0.90, recall=0.80), base)
    outcome = eval_table.confirm(first, second)
    assert [o["metric"] for o in outcome] == ["f1"]


def test_a_skill_lost_from_the_top_ten_in_both_runs_is_a_stop():
    without_cloud = [g for g in GOLD if g != "cloud"]
    base = with_tops(summary(top10_overlap=1.0), GOLD, GOLD, GOLD, GOLD)
    lost = with_tops(summary(top10_overlap=0.9), GOLD, without_cloud, without_cloud, GOLD)
    kept = with_tops(summary(top10_overlap=0.9), GOLD, without_cloud, GOLD, GOLD)
    [confirmed] = eval_table.confirm(judged(lost, base), judged(lost, base))
    assert confirmed["confirmed"]
    [cleared] = eval_table.confirm(judged(lost, base), judged(kept, base))
    assert not cleared["confirmed"]
    assert "no skill lost from the top ten" in cleared["why"]


def test_an_uncounted_flip_in_one_run_falls_back_to_the_line_in_both():
    first = degree_rows("golden_001", "golden_002", "golden_003")
    second = eval_table.annotate_flips(
        eval_table.compare(summary(degree_accuracy=0.94), summary(degree_accuracy=0.95)), None
    )
    [outcome] = eval_table.confirm(first, second)
    assert not outcome["confirmed"]


def test_the_confirmation_says_in_words_that_a_second_run_was_made():
    outcome = [
        {"metric": "degree_accuracy", "confirmed": True, "why": "3 of the same Goldens"},
        {"metric": "f1", "confirmed": False, "why": "past the line in the first run only"},
    ]
    out = eval_table.render_confirmation("run-a", "run-b", outcome, "TABLE A", "TABLE B")
    assert out.startswith("## Eval (dev)")
    assert "**The score check ran twice.**" in out
    assert "`run-a`" in out and "`run-b`" in out
    assert "- `degree_accuracy`: **confirmed**" in out
    assert "- `f1`: not confirmed" in out
    assert "**On the stop list, do not merge:** degree_accuracy" in out
    assert "### First run: `run-a`" in out and "TABLE A" in out
    assert "### Second run: `run-b`" in out and "TABLE B" in out

    cleared = eval_table.render_confirmation("run-a", "run-b", outcome[1:], "A", "B")
    assert "No stop was confirmed" in cleared
    assert "do not merge" not in cleared


def _write_run(repo, run_id, **metrics):
    d = repo / "evals/results" / run_id
    d.mkdir(parents=True)
    (d / "summary.json").write_text(
        json.dumps(summary(run_id=run_id, extractor="x2-pr", **metrics))
    )
    return d


def test_the_cli_clears_a_stop_the_second_run_does_not_repeat(pr_repo, monkeypatch, capsys):
    """Both runs are measured against main, never against each other: with f1_floor disabled
    or a strong second run clearing the mean, the first run's stop is cleared."""
    monkeypatch.setattr(eval_table, "ROOT", pr_repo)
    monkeypatch.setattr(eval_table, "MAIN_REF", "main")
    second = _write_run(pr_repo, "20261217T100000Z_dev_x2-pr", f1=0.92)
    assert (
        eval_table.main(
            [
                second.name,
                "--confirms",
                "20261216T090000Z_dev_x2-pr",
                "--f1-floor",
                "0.80",
                "--f1-noise-band",
                "0.08",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "**The score check ran twice.**" in out
    assert "- `f1`: not confirmed" in out
    assert out.count("20261215T090000Z_dev_x2-main") >= 2  # both tables compared with main


def test_the_cli_stops_when_the_second_run_repeats_the_drop(pr_repo, monkeypatch, capsys):
    monkeypatch.setattr(eval_table, "ROOT", pr_repo)
    monkeypatch.setattr(eval_table, "MAIN_REF", "main")
    second = _write_run(pr_repo, "20261217T100000Z_dev_x2-pr", f1=0.81)
    assert eval_table.main([second.name, "--confirms", "20261216T090000Z_dev_x2-pr"]) == 1
    out = capsys.readouterr().out
    assert "- `f1`: **confirmed**" in out
    assert "**On the stop list, do not merge:** f1" in out


def test_both_runs_of_a_confirmation_use_the_main_run_made_before_the_first(
    pr_repo, monkeypatch, capsys
):
    """HIR-1108: a main run made between the two runs is after the first one, so neither
    table is measured against it; both use the same baseline."""
    monkeypatch.setattr(eval_table, "ROOT", pr_repo)
    monkeypatch.setattr(eval_table, "MAIN_REF", "main")
    _main_gains(pr_repo, "20261216T120000Z_dev_x2-other", f1=0.99)
    second = _write_run(pr_repo, "20261217T100000Z_dev_x2-pr", f1=0.92)
    eval_table.main([second.name, "--confirms", "20261216T090000Z_dev_x2-pr"])
    out = capsys.readouterr().out
    assert out.count("20261215T090000Z_dev_x2-main") >= 2
    assert "20261216T120000Z_dev_x2-other" not in out


def test_each_confirmation_table_says_its_baseline_was_made_before_the_first_run(
    pr_repo, monkeypatch, capsys
):
    """Review of HIR-1108: main gains a run between the two runs, so "made before this one"
    would be false for the second run. Each table names the first run as the cut-off."""
    monkeypatch.setattr(eval_table, "ROOT", pr_repo)
    monkeypatch.setattr(eval_table, "MAIN_REF", "main")
    _main_gains(pr_repo, "20261216T120000Z_dev_x2-other", f1=0.99)
    second = _write_run(pr_repo, "20261217T100000Z_dev_x2-pr", f1=0.92)
    eval_table.main([second.name, "--confirms", "20261216T090000Z_dev_x2-pr"])
    out = capsys.readouterr().out
    first_part, second_part = out.split("### Second run:")
    first_table = first_part.split("### First run:")[1]
    for table in (first_table, second_part):
        assert "made before this one" not in table
        assert (
            "`20261215T090000Z_dev_x2-main`, main's newest score run made before the first "
            "of the two runs (a later run on main is not used)" in table
        )


def test_the_table_says_its_baseline_was_made_before_the_run_not_mains_newest(
    pr_repo, monkeypatch, capsys
):
    """Review of HIR-1108: main has runs on 1, 2 and 3 Dec and the reported run is from
    2 Dec 12:00. The table compares with 2 Dec and must not call it main's newest run."""
    monkeypatch.setattr(eval_table, "ROOT", pr_repo)
    monkeypatch.setattr(eval_table, "MAIN_REF", "main")
    _main_gains(pr_repo, "20261201T090000Z_dev_x2-one", f1=0.90)
    _main_gains(pr_repo, "20261202T090000Z_dev_x2-two", f1=0.90)
    _main_gains(pr_repo, "20261203T090000Z_dev_x2-three", f1=0.90)
    run = _write_run(pr_repo, "20261202T120000Z_dev_x2-pr2", f1=0.90)
    first = _write_run(pr_repo, "20261202T110000Z_dev_x2-pr1", f1=0.90)

    eval_table.main([str(run)])
    out = capsys.readouterr().out
    assert "`20261202T090000Z_dev_x2-two`" in out
    assert "the newest score run on main" not in out
    assert "main's newest score run made before this one" in out
    assert "a later run on main is not used" in out

    eval_table.main([run.name, "--confirms", first.name])
    out = capsys.readouterr().out
    assert "compared with main's newest run made before the first of the two" in out
    assert "Both runs are compared with main's newest run." not in out


# ---------------------------------------------------------------- HIR-1289 Rule 2: F1 floor & ratchet-drift


def test_f1_hard_floor_stops_even_with_tiny_delta():
    # Current 0.944 < 0.945 floor breaches even though delta is only -0.002 (inside 0.005 band).
    assert eval_table.F1_FLOOR == 0.945
    rows = eval_table.compare(summary(f1=0.944), summary(f1=0.946))
    assert [r["metric"] for r in eval_table.regressions(rows)] == ["f1"]
    rows_ok = eval_table.compare(summary(f1=0.945), summary(f1=0.947))
    assert eval_table.regressions(rows_ok) == []


def test_f1_noise_band_stops_drop_past_half_point():
    rows = eval_table.compare(summary(f1=0.949), summary(f1=0.955))
    assert [r["metric"] for r in eval_table.regressions(rows)] == ["f1"]
    rows_ok = eval_table.compare(summary(f1=0.950), summary(f1=0.955))
    assert eval_table.regressions(rows_ok) == []


def test_needs_confirmation_triggers_on_any_negative_f1_delta():
    # Small dip inside noise band and above floor still requires confirmation (anti-ratchet).
    dip = eval_table.compare(summary(f1=0.954), summary(f1=0.955))
    assert eval_table.regressions(dip) == []
    assert eval_table.needs_confirmation(dip) is True
    flat = eval_table.compare(summary(f1=0.955), summary(f1=0.955))
    assert eval_table.needs_confirmation(flat) is False
    gain = eval_table.compare(summary(f1=0.957), summary(f1=0.955))
    assert eval_table.needs_confirmation(gain) is False


def test_confirm_catches_mean_f1_below_floor_or_noise_band():
    base = summary(f1=0.951)
    first = eval_table.compare(summary(f1=0.948), base)  # -0.003 (above floor, inside band)
    second = eval_table.compare(summary(f1=0.943), base)  # -0.008 (mean 0.9455, mean delta -0.0055)
    [out] = eval_table.confirm(first, second)
    assert out["metric"] == "f1" and out["confirmed"] is True

    # Two runs averaging below 0.945 confirm even with delta inside the 0.005 band.
    floor_base = summary(f1=0.946)
    floor_r1 = eval_table.compare(summary(f1=0.945), floor_base)  # -0.001 (at floor)
    floor_r2 = eval_table.compare(summary(f1=0.943), floor_base)  # -0.003 (mean 0.944 < 0.945)
    [floor_out] = eval_table.confirm(floor_r1, floor_r2)
    assert floor_out["metric"] == "f1" and floor_out["confirmed"] is True

    # Two runs that recover above both floor and band clear the dip.
    recovered = eval_table.compare(summary(f1=0.953), base)  # mean 0.9505, mean delta -0.0005
    [cleared] = eval_table.confirm(first, recovered)
    assert cleared["metric"] == "f1" and cleared["confirmed"] is False


def test_check_target_metric_requires_positive_improvement():
    base = summary(f1=0.955, recall=0.920)
    r1_same = eval_table.compare(summary(f1=0.955, recall=0.920), base)
    r1_up = eval_table.compare(summary(f1=0.955, recall=0.925), base)
    assert eval_table.check_target_metric(r1_same, "recall")["improved"] is False
    assert eval_table.check_target_metric(r1_up, "recall")["improved"] is True
    outcome = eval_table.confirm(r1_same, r1_same, target_metric="recall")
    assert any(o["metric"] == "recall" and o["confirmed"] for o in outcome)


def test_confirm_deduplicates_target_metric_already_in_run1_regressions():
    base = summary(precision=0.95)
    first = eval_table.compare(summary(precision=0.90), base)
    second = eval_table.compare(summary(precision=0.94), base)
    outcome = eval_table.confirm(first, second, target_metric="precision")
    assert [o["metric"] for o in outcome] == ["precision"]
    assert outcome[0]["confirmed"] is True
    assert "target metric did not improve" in outcome[0]["why"]


# ---------------------------------------------------------------- the closing line (HIR-904)


def closing(out):
    return next(line for line in out.splitlines() if line.startswith("Nothing over the stop line"))


def test_closing_line_says_none_lost_when_the_top_ten_held():
    base = with_tops(summary(top10_overlap=1.0), GOLD, GOLD, GOLD, GOLD)
    cur = with_tops(summary(top10_overlap=1.0), GOLD, GOLD, GOLD, GOLD)
    line = closing(eval_table.render(judged(cur, base), cur, base))
    assert line.endswith("no skill dropped out of the model's top ten.")


def test_closing_line_says_a_skill_slipped_when_one_did():
    without_apis = [g for g in GOLD if g != "apis"]
    base = with_tops(summary(top10_overlap=0.833), GOLD, without_apis, without_apis, GOLD)
    cur = with_tops(summary(top10_overlap=0.800), GOLD, without_apis, without_apis, without_apis)
    line = closing(eval_table.render(judged(cur, base), cur, base))
    assert "1 slipped by one reading" in line
    assert "no skill dropped out" not in line


def test_closing_line_says_not_checked_on_one_reading_even_with_all_ten_gone():
    """The ticket's case: one reading, every skill gone, and the line used to say none lost."""
    other = [f"other-{i}" for i in range(10)]
    base = with_tops(summary(top10_overlap=1.0), GOLD, GOLD)
    cur = with_tops(summary(top10_overlap=0.0), GOLD, other)
    rows = judged(cur, base)
    assert eval_table.regressions(rows) == []
    line = closing(eval_table.render(rows, cur, base))
    assert "the top ten was not checked: too few readings" in line
    assert "no skill dropped out" not in line


def test_closing_line_says_not_checked_without_per_reading_top_tens():
    base = summary(top10_overlap=1.0)
    cur = with_tops(summary(top10_overlap=1.0), GOLD, [], [], [])
    line = closing(eval_table.render(judged(cur, base), cur, base))
    assert "the top ten was not checked: a run has no per-reading top ten" in line
