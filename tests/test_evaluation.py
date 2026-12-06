from collections import Counter
from types import SimpleNamespace

import pytest

from app import evaluation as ev
from app.extract import Mention


def e(sid, req="required"):
    return {"skill_id": sid, "requirement": req}


def test_score_golden_sets_and_requirement_matches():
    s = ev.score_golden("g", [e("a"), e("b", "nice_to_have"), e("c")], [e("a"), e("b"), e("d")])
    assert (s.tp, s.fp, s.fn) == (["a", "b"], ["d"], ["c"])
    assert s.requirement_matches == 1  # b disagrees


def test_summary_is_micro_averaged():
    # Golden 1: 1/1 right. Golden 2: 1 of 9 right. Macro recall would be ~0.56; micro is 2/10.
    g1 = ev.score_golden("g1", [e("a")], [e("a")])
    g2 = ev.score_golden("g2", [e(x) for x in "bcdefghij"], [e("b")])
    s = ev.summarize(
        [g1, g2],
        {"g1": [e("a")], "g2": [e(x) for x in "bcdefghij"]},
        {"g1": [e("a")], "g2": [e("b")]},
    )
    assert s["recall"] == pytest.approx(0.2)
    assert s["precision"] == 1.0


def test_spearman_known_values():
    assert ev.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert ev.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert ev.spearman([1, 1, 1], [1, 2, 3]) is None  # no variance
    assert ev.spearman([1], [1]) is None


def test_ranks_average_ties():
    assert ev._rank([5, 3, 3, 1]) == [1.0, 2.5, 2.5, 4.0]


def test_top_k_breaks_ties_alphabetically():
    assert ev.top_k(Counter({"b": 2, "a": 2, "c": 1}), 2) == ["a", "b"]


def _extraction(ids):
    return SimpleNamespace(
        mentions=[Mention(i, "required", i) for i in ids], proposed=[], rejected=[], usage={}
    )


def test_run_once_counts_errors_as_misses_and_keeps_going():
    goldens = [
        {"id": "g1", "job_description": "one", "expected": [e("a"), e("b")]},
        {"id": "g2", "job_description": "two", "expected": [e("c")]},
    ]

    def fake(text):
        if text == "one":
            raise RuntimeError("boom")
        return _extraction(["c"])

    r = ev.run_once(goldens, fake)
    assert r.summary["n_errors"] == 1
    assert r.summary["tp"] == 1 and r.summary["fn"] == 2
    assert "boom" in r.predictions["g1"]["error"]


def test_perfect_extractor_scores_one_everywhere():
    goldens = [
        {"id": f"g{i}", "job_description": str(i), "expected": [e(x) for x in ids]}
        for i, ids in enumerate([["a", "b"], ["a", "c"], ["a", "b", "d"]])
    ]
    lookup = {g["job_description"]: [x["skill_id"] for x in g["expected"]] for g in goldens}
    r = ev.run_once(goldens, lambda t: _extraction(lookup[t]))
    s = r.summary
    assert s["precision"] == s["recall"] == s["f1"] == s["requirement_accuracy"] == 1.0
    assert s["rank_spearman"] == pytest.approx(1.0)


def test_across_runs_reports_mean_and_spread():
    runs = [SimpleNamespace(summary={m: v for m in ev.METRICS}) for v in (0.8, 0.9, 1.0)]
    agg = ev.across_runs(runs)
    assert agg["recall"] == {"mean": pytest.approx(0.9), "min": 0.8, "max": 1.0, "n": 3}


def test_seniority_accuracy_counts_only_labeled_goldens():
    goldens = [
        {"id": "g1", "job_description": "a", "expected": [e("a")], "seniority": "junior"},
        {"id": "g2", "job_description": "b", "expected": [e("b")], "seniority": "senior"},
        {"id": "g3", "job_description": "c", "expected": [e("c")]},  # unlabeled
    ]
    from app.extract import Seniority

    levels = {"a": "junior", "b": "mid", "c": "senior"}

    def fake(text):
        x = _extraction([text])
        x.seniority = Seniority(levels[text], "inferred", None)
        return x

    s = ev.run_once(goldens, fake).summary
    assert s["seniority_n"] == 2 and s["seniority_accuracy"] == pytest.approx(0.5)


def test_seniority_accuracy_is_none_when_nothing_is_labeled():
    goldens = [{"id": "g1", "job_description": "a", "expected": [e("a")]}]
    s = ev.run_once(goldens, lambda t: _extraction(["a"])).summary
    assert s["seniority_accuracy"] is None and s["seniority_n"] == 0


def test_german_and_degree_score_null_labels_too():
    from app.extract import Degree, German

    goldens = [
        # labeled "not mentioned": a correct None prediction counts as a hit
        {"id": "g1", "job_description": "a", "expected": [e("a")], "german": None, "degree": None},
        {
            "id": "g2",
            "job_description": "b",
            "expected": [e("b")],
            "german": "required",
            "degree": "master",
            "degree_or_equivalent": True,
        },
        {"id": "g3", "job_description": "c", "expected": [e("c")]},  # unlabeled: not scored
    ]
    pred = {
        "a": (German(None, None, None), Degree(None, None, False, None)),
        "b": (
            German("nice_to_have", "stated", "German is a plus"),
            Degree("master", "required", False, "M.Sc."),
        ),  # both wrong
        "c": (German("required", "inferred", None), Degree("phd", "required", False, "PhD")),
    }

    def fake(text):
        x = _extraction([text])
        x.german, x.degree = pred[text]
        return x

    s = ev.run_once(goldens, fake).summary
    assert s["german_n"] == 2 and s["german_accuracy"] == pytest.approx(0.5)
    assert s["degree_n"] == 2 and s["degree_accuracy"] == pytest.approx(
        0.5
    )  # g2: or_equivalent mismatch


def test_german_and_degree_are_none_when_unlabeled():
    s = ev.run_once(
        [{"id": "g1", "job_description": "a", "expected": [e("a")]}], lambda t: _extraction(["a"])
    ).summary
    assert s["german_accuracy"] is None and s["degree_accuracy"] is None


def test_seniority_none_label_is_scored_when_the_key_is_present():
    from app.extract import Seniority

    goldens = [
        {
            "id": "g1",
            "job_description": "a",
            "expected": [e("a")],
            "seniority": None,
        },  # labeled "none"
        {"id": "g2", "job_description": "b", "expected": [e("b")], "seniority": None},
        {"id": "g3", "job_description": "c", "expected": [e("c")]},  # unlabeled
    ]
    levels = {"a": None, "b": "senior", "c": "mid"}

    def fake(text):
        x = _extraction([text])
        x.seniority = Seniority(levels[text], "inferred" if levels[text] else None, None)
        return x

    s = ev.run_once(goldens, fake).summary
    assert s["seniority_n"] == 2 and s["seniority_accuracy"] == pytest.approx(
        0.5
    )  # g2 guessed a level


def test_production_is_scored_per_class_with_a_confusion_matrix():
    """HIR-69: "none" is a class, so every Golden lands in exactly one row."""
    pairs = [
        ("required", "required"),
        ("required", None),
        (None, "required"),
        (None, None),
        ("nice_to_have", "nice_to_have"),
    ]
    pc = ev.per_class(pairs)
    assert pc["required"] == {
        "support": 2,
        "tp": 1,
        "fp": 1,
        "fn": 1,
        "precision": 0.5,
        "recall": 0.5,
    }
    assert pc["none"]["support"] == 2 and pc["none"]["recall"] == 0.5
    assert pc["nice_to_have"]["precision"] == 1.0
    conf = ev.confusion(pairs)
    assert conf["required"]["none"] == 1 and conf["none"]["required"] == 1
    assert sum(v for row in conf.values() for v in row.values()) == len(pairs)


def test_a_right_class_off_the_wrong_clause_is_not_signal_agreement():
    """HIR-69: the class can be right while the quoted clause is the wrong one."""
    good = ev.score_golden(
        "g1",
        [],
        [],
        production=("required", "required"),
        production_signal=(
            "experience shipping production services",
            "some experience shipping production services",
        ),
    )
    bad = ev.score_golden(
        "g2",
        [],
        [],
        production=("required", "required"),
        production_signal=(
            "experience shipping production services",
            "writing production-quality code and tests",
        ),
    )
    s = ev.summarize([good, bad], {"g1": [], "g2": []}, {"g1": [], "g2": []})
    assert s["production_accuracy"] == 1.0  # both classes right
    assert s["production_signal_n"] == 2
    assert s["production_signal_agreement"] == 0.5  # only one quotes the right clause


# --- grounding (HIR-78) -------------------------------------------------------------

JD = "We want Python and  strong\nSQL skills."


def test_grounding_counts_quotes_the_posting_really_contains():
    mentions = [
        Mention("python", "required", "Python"),
        Mention("sql", "required", "strong SQL"),
    ]  # whitespace-insensitive match
    assert ev.grounding(JD, mentions, [], []) == (2, 2)


def test_an_invented_quote_is_ungrounded_even_when_the_extractor_kept_it():
    # Guards the extractor's own check: if parse_skills ever stopped dropping unfounded
    # quotes, the score falls here instead of the regression passing unnoticed.
    mentions = [
        Mention("python", "required", "Python"),
        Mention("kubernetes", "required", "Kubernetes in production"),
    ]
    assert ev.grounding(JD, mentions, [], []) == (1, 2)


def test_quotes_the_extractor_already_rejected_count_against_the_total():
    rejected = [
        {"item": {}, "reason": ev.UNGROUNDED_REASON},
        {"item": {}, "reason": "unknown skill_id"},
    ]  # a different failure, not grounding
    out = ev.grounding(JD, [Mention("python", "required", "Python")], [], rejected)
    assert out == (1, 2)


def test_proposed_skills_are_held_to_the_same_quote_check():
    from app.extract import Proposed

    proposed = [Proposed("Polars", "required", "Python"), Proposed("Dask", "required", "Dask")]
    assert ev.grounding(JD, [], proposed, []) == (1, 2)


def test_grounding_accuracy_is_micro_averaged_over_goldens():
    g1 = ev.score_golden("g1", [e("a")], [e("a")], grounding=(1, 2))
    g2 = ev.score_golden("g2", [e("b")], [e("b")], grounding=(3, 3))
    s = ev.summarize([g1, g2], {"g1": [e("a")], "g2": [e("b")]}, {"g1": [e("a")], "g2": [e("b")]})
    assert s["grounding_accuracy"] == pytest.approx(4 / 5)
    assert s["grounding_n"] == 5


def test_grounding_accuracy_is_none_when_the_model_returned_no_quotes():
    s = ev.summarize([ev.score_golden("g", [e("a")], [])], {"g": [e("a")]}, {"g": []})
    assert s["grounding_accuracy"] is None
    assert s["grounding_n"] == 0


# ------------------------------------- attribute_hits: one scorer, two readers (HIR-164)
#
# The eval gate counts Goldens that flipped right -> wrong, and it counts them by rescoring
# a finished run's stored predictions. That is only honest if rescoring agrees with what the
# run itself recorded, so the agreement is the property under test here — not the formatting.


def _golden_set():
    from app.extract import Degree, German, Production, Seniority

    goldens = [
        {
            "id": "g1",
            "job_description": "a",
            "expected": [e("a")],
            "seniority": "junior",
            "german": None,
            "degree": None,
            "production": None,
        },
        {
            "id": "g2",
            "job_description": "b",
            "expected": [e("b")],
            "seniority": "senior",
            "german": "required",
            "degree": "master",
            "degree_or_equivalent": True,
            "production": "required",
        },
        {"id": "g3", "job_description": "c", "expected": [e("c")]},  # unlabeled throughout
        # g4/g5: production class right, so the quote is scored — right on g4, wrong on g5
        {
            "id": "g4",
            "job_description": "d",
            "expected": [e("d")],
            "production": "required",
            "production_signal": "systems in production",
        },
        {
            "id": "g5",
            "job_description": "f",
            "expected": [e("f")],
            "production": "required",
            "production_signal": "systems in production",
        },
    ]
    pred = {
        "a": (
            Seniority("junior", "stated", "Junior"),
            German(None, None, None),
            Degree(None, None, False, None),
            Production(None, None, None),
        ),
        "b": (
            Seniority("mid", "inferred", None),
            German("nice_to_have", "stated", "plus"),
            Degree("master", "required", False, "M.Sc."),
            Production("nice_to_have", "stated", "shipped"),
        ),
        "c": (
            Seniority("senior", "stated", "Senior"),
            German("required", "stated", "German"),
            Degree("phd", "required", False, "PhD"),
            Production("required", "stated", "production"),
        ),
        "d": (
            Seniority("senior", "stated", "Senior"),
            German(None, None, None),
            Degree(None, None, False, None),
            Production("required", "stated", "run systems in production"),
        ),
        "f": (
            Seniority("senior", "stated", "Senior"),
            German(None, None, None),
            Degree(None, None, False, None),
            Production("required", "stated", "you like shipping"),
        ),
    }

    def fake(text):
        x = _extraction([text])
        x.seniority, x.german, x.degree, x.production = pred[text]
        return x

    return goldens, fake


def test_rescoring_stored_predictions_reproduces_the_run_it_came_from():
    """The invariant the eval gate rests on: the table's flip counts and the run's own
    accuracies come from the same function, so they cannot drift apart."""
    goldens, fake = _golden_set()
    result = ev.run_once(goldens, fake)
    by_id = {g["id"]: g for g in goldens}

    for metric in ev.ATTRIBUTE_METRICS:
        scored = [
            h
            for gid, pred in result.predictions.items()
            if (h := ev.attribute_hits(by_id[gid], pred)[metric]) is not None
        ]
        mine = sum(1 for h in scored if h) / len(scored) if scored else None
        assert mine == pytest.approx(result.summary[metric]), metric


def test_an_unlabeled_attribute_is_not_scored_rather_than_counted_wrong():
    goldens, fake = _golden_set()
    predictions = ev.run_once(goldens, fake).predictions
    g3 = next(g for g in goldens if g["id"] == "g3")
    assert ev.attribute_hits(g3, predictions["g3"]) == {m: None for m in ev.ATTRIBUTE_METRICS}


def test_a_right_answer_is_a_hit_and_a_wrong_one_is_a_miss():
    goldens, fake = _golden_set()
    predictions = ev.run_once(goldens, fake).predictions
    g1 = next(g for g in goldens if g["id"] == "g1")
    g2 = next(g for g in goldens if g["id"] == "g2")
    assert ev.attribute_hits(g1, predictions["g1"]) == {
        "seniority_accuracy": True,
        "german_accuracy": True,
        "degree_accuracy": True,
        "production_accuracy": True,
        "production_signal_agreement": None,
    }
    # g2: seniority mid vs senior, german nice_to_have vs required, degree or_equivalent
    # mismatch, production nice_to_have vs required — every one wrong
    assert ev.attribute_hits(g2, predictions["g2"]) == {
        "seniority_accuracy": False,
        "german_accuracy": False,
        "degree_accuracy": False,
        "production_accuracy": False,
        "production_signal_agreement": None,
    }


def test_a_golden_whose_extraction_failed_scores_as_said_nothing():
    """The error path and the normal path go through the same helper, so a crashed Golden
    is a miss on every attribute it carries a label for — never an unscored gap."""
    goldens = [
        {
            "id": "g1",
            "job_description": "a",
            "expected": [e("a")],
            "seniority": "junior",
            "german": "required",
            "degree": "master",
            "production": "required",
        }
    ]

    def boom(text):
        raise RuntimeError("no")

    result = ev.run_once(goldens, boom)
    assert ev.attribute_hits(goldens[0], result.predictions["g1"]) == {
        "seniority_accuracy": False,
        "german_accuracy": False,
        "degree_accuracy": False,
        "production_accuracy": False,
        "production_signal_agreement": None,
    }


def test_the_production_quote_is_a_per_golden_hit_only_where_the_class_agrees():
    """HIR-169: the quote score is gated on flips like the other attributes, so each Golden
    needs its own hit, scored only when the production class is right."""
    goldens, fake = _golden_set()
    result = ev.run_once(goldens, fake)
    by_id = {g["id"]: g for g in goldens}
    hit = {
        gid: ev.attribute_hits(by_id[gid], result.predictions[gid])["production_signal_agreement"]
        for gid in by_id
    }
    assert hit == {"g1": None, "g2": None, "g3": None, "g4": True, "g5": False}
    assert result.summary["production_signal_agreement"] == pytest.approx(0.5)
    assert result.summary["production_signal_n"] == 2


def test_a_label_of_none_is_a_label_and_a_none_prediction_matches_it():
    g = {"id": "g1", "job_description": "a", "expected": [], "german": None, "production": None}
    assert ev.attribute_hits(g, {"error": "boom"})["german_accuracy"] is True
    assert ev.attribute_hits(g, {"error": "boom"})["production_accuracy"] is True
    assert ev.attribute_hits(g, {"error": "boom"})["seniority_accuracy"] is None


# --- alternative groups (HIR-251) ------------------------------------------------


def grp(sid, group=None):
    return {"skill_id": sid, "requirement": "required", "alternative_group": group}


def test_group_pairs_ignore_numbering_and_skills_one_side_missed():
    a = [grp("py", 1), grp("go", 1), grp("java", 1), grp("docker")]
    b = [grp("py", 5), grp("go", 5), grp("docker")]
    among = ["docker", "go", "py"]  # java was missed, so its pairs are not scored here
    assert ev.group_pairs_of(a, among) == ev.group_pairs_of(b, among) == {("go", "py")}


def test_group_score_counts_only_reviewed_goldens():
    exp = [grp("py", 1), grp("go", 1), grp("docker")]
    wrong = [grp("py"), grp("go", 1), grp("docker", 1)]
    reviewed = ev.score_golden("g1", exp, wrong, groups_reviewed=True)
    unreviewed = ev.score_golden("g2", [grp("py"), grp("go")], [grp("py", 1), grp("go", 1)])
    assert unreviewed.group_pairs is None
    s = ev.summarize([reviewed, unreviewed], {}, {})
    assert s["group_n"] == 1
    # expected {go-py}, predicted {docker-go}: nothing agrees.
    assert s["group_f1"] == 0.0


def test_group_score_is_none_when_no_reviewed_golden_has_a_group_on_either_side():
    s = ev.summarize([ev.score_golden("g", [grp("py")], [grp("py")], groups_reviewed=True)], {}, {})
    assert (s["group_f1"], s["group_n"]) == (None, 1)


def test_the_run_stores_the_predicted_group_and_scores_a_reviewed_golden():
    g = {
        "id": "g1",
        "job_description": "Python or Go",
        "groups_reviewed": True,
        "expected": [grp("py", 1), grp("go", 1)],
    }
    ex = SimpleNamespace(
        mentions=[Mention("py", "required", "Python", 1), Mention("go", "required", "Go", 1)],
        proposed=[],
        rejected=[],
        usage={},
    )
    run = ev.run_once([g], lambda text: ex)
    assert [m["alternative_group"] for m in run.predictions["g1"]["mentions"]] == [1, 1]
    assert run.summary["group_f1"] == 1.0
