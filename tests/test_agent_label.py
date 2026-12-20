"""Tests for scripts/agent_label.py. Every model call is mocked (AGENTS.md)."""

import importlib.util
import json
import re
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("agent_label", ROOT / "scripts" / "agent_label.py")
al = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(al)

from app.taxonomy import Taxonomy  # noqa: E402

TAX = Taxonomy(
    {
        "version": 9,
        "skills": [
            {"id": "python", "display": "Python"},
            {"id": "rag", "display": "RAG", "aliases": ["Retrieval-Augmented Generation"]},
            {"id": "llms", "display": "LLMs"},
            {"id": "docker", "display": "Docker"},
        ],
    }
)

POSTING = """Senior AI Engineer (m/f/d)

Requirements:
- Strong Python and experience with RAG pipelines
- 6+ years of professional experience building LLM applications
- Master's degree in computer science or equivalent experience
- Fluent German (C1)

Nice to have:
- Docker
"""


def ok_answer(**over):
    answer = {
        "expected": [
            {"skill_id": "python", "requirement": "required", "raw_text": "Strong Python"},
            {
                "skill_id": "rag",
                "requirement": "required",
                "raw_text": "experience with RAG pipelines",
            },
            {"skill_id": "docker", "requirement": "nice_to_have", "raw_text": "Docker"},
        ],
        "unmapped": [],
        "seniority": "senior",
        "seniority_basis": "inferred",
        "seniority_signal": "6+ years of professional experience",
        "german": "required",
        "german_basis": "stated",
        "german_signal": "Fluent German (C1)",
        "degree": "master",
        "degree_requirement": "required",
        "degree_or_equivalent": True,
        "degree_signal": "Master's degree in computer science or equivalent experience",
        "notes": "",
    }
    answer.update(over)
    return answer


# --- auto-check -------------------------------------------------------------------


def test_auto_check_passes_a_clean_answer():
    assert al.auto_check(ok_answer(), POSTING, TAX) == []


@pytest.mark.parametrize(
    "over, scope, needle",
    [
        # raw_text must be in the posting
        (
            {
                "expected": [
                    {
                        "skill_id": "python",
                        "requirement": "required",
                        "raw_text": "deep Python mastery",
                    }
                ]
            },
            "skill:python",
            "raw_text does not appear",
        ),
        (
            {"expected": [{"skill_id": "python", "requirement": "required", "raw_text": ""}]},
            "skill:python",
            "raw_text does not appear",
        ),
        # unknown ids, bad requirement, duplicate ids
        (
            {
                "expected": [
                    {"skill_id": "kubernetes", "requirement": "required", "raw_text": "Docker"}
                ]
            },
            "skill:kubernetes",
            "not in the taxonomy",
        ),
        (
            {
                "expected": [
                    {"skill_id": "Python", "requirement": "required", "raw_text": "Strong Python"}
                ]
            },
            "skill:Python",
            "did it mean 'python'?",
        ),
        (
            {
                "expected": [
                    {"skill_id": "python", "requirement": "must have", "raw_text": "Strong Python"}
                ]
            },
            "skill:python",
            "requirement is 'must have'",
        ),
        (
            {
                "expected": [
                    {"skill_id": "python", "requirement": "required", "raw_text": "Strong Python"},
                    {
                        "skill_id": "python",
                        "requirement": "nice_to_have",
                        "raw_text": "Strong Python",
                    },
                ]
            },
            "skill:python",
            "2 criteria for one skill_id",
        ),
        # signals must be verbatim
        (
            {"seniority_signal": "very senior role"},
            "field:seniority",
            "seniority_signal does not appear",
        ),
        (
            {"german_signal": "speaks German natively"},
            "field:german",
            "german_signal does not appear",
        ),
        # the string "null" is called out by name, because the prompt forbids it
        (
            {"seniority": "null", "seniority_basis": None, "seniority_signal": None},
            "field:seniority",
            'the string "null"',
        ),
        # field consistency
        (
            {"german": "required", "german_basis": None, "german_signal": None},
            "field:german",
            "a value needs a basis",
        ),
        (
            {"seniority": "senior", "seniority_basis": "stated", "seniority_signal": None},
            "field:seniority",
            "a stated label quotes the text",
        ),
        (
            {
                "german": "required",
                "german_basis": "inferred",
                "german_signal": None,
            },
            "field:german",
            "never evidence",
        ),
        (
            {
                "degree": None,
                "degree_requirement": "required",
                "degree_or_equivalent": False,
                "degree_signal": None,
            },
            "field:degree",
            "degree is null but degree_requirement",
        ),
        (
            {
                "degree": None,
                "degree_requirement": None,
                "degree_or_equivalent": True,
                "degree_signal": None,
            },
            "field:degree",
            "degree_or_equivalent is true",
        ),
        (
            {
                "degree": "master",
                "degree_requirement": None,
                "degree_or_equivalent": False,
                "degree_signal": "Master's degree in computer science or equivalent experience",
            },
            "field:degree",
            "degree_requirement is None",
        ),
        (
            {
                "degree": "master",
                "degree_requirement": "required",
                "degree_or_equivalent": "yes",
                "degree_signal": "Master's degree in computer science or equivalent experience",
            },
            "field:degree",
            "not a boolean",
        ),
    ],
)
def test_auto_check_catches(over, scope, needle):
    problems = al.auto_check(ok_answer(**over), POSTING, TAX)
    assert any(p["scope"] == scope and needle in p["problem"] for p in problems), problems


def test_auto_check_rejects_a_non_list_expected():
    problems = al.auto_check(ok_answer(expected="python, rag"), POSTING, TAX)
    assert problems[0]["scope"] == "run"


# --- merge ------------------------------------------------------------------------


def merged_for(a, b):
    return al.merge(
        "golden_030", POSTING, a, b, al.auto_check(a, POSTING, TAX), al.auto_check(b, POSTING, TAX)
    )


def test_merge_accepts_what_both_labelers_said():
    m = merged_for(ok_answer(), ok_answer())
    assert [s["skill_id"] for s in m.accepted_skills] == ["docker", "python", "rag"]
    assert sorted(m.accepted_attrs) == ["degree", "german", "seniority"]
    assert m.review == []


def test_merge_queues_a_requirement_disagreement_and_keeps_the_rest():
    b = ok_answer(
        expected=[
            {"skill_id": "python", "requirement": "required", "raw_text": "Strong Python"},
            {
                "skill_id": "rag",
                "requirement": "nice_to_have",
                "raw_text": "experience with RAG pipelines",
            },
            {"skill_id": "docker", "requirement": "nice_to_have", "raw_text": "Docker"},
        ]
    )
    m = merged_for(ok_answer(), b)
    assert [s["skill_id"] for s in m.accepted_skills] == ["docker", "python"]
    (item,) = m.review
    assert (item["kind"], item["key"], item["reason"]) == ("skill", "rag", "disagreement")
    assert item["a"]["requirement"] == "required" and item["b"]["requirement"] == "nice_to_have"
    assert item["decision"] == "?"


def test_merge_queues_a_skill_only_one_labeler_gave():
    b = ok_answer(expected=ok_answer()["expected"][:2])
    m = merged_for(ok_answer(), b)
    (item,) = m.review
    assert item["key"] == "docker" and item["reason"] == "disagreement"
    assert item["a"]["skill_id"] == "docker" and item["b"] is None


def test_merge_pairs_the_same_evidence_mapped_to_different_ids():
    a = ok_answer(
        expected=[
            {
                "skill_id": "rag",
                "requirement": "required",
                "raw_text": "experience with RAG pipelines",
            }
        ]
    )
    b = ok_answer(
        expected=[
            {
                "skill_id": "llms",
                "requirement": "required",
                "raw_text": "experience with RAG   pipelines",
            }
        ]
    )
    m = merged_for(a, b)
    (item,) = [i for i in m.review if i["kind"] == "skill"]
    assert item["reason"] == "mapping" and item["key"] == "rag|llms"
    assert item["a"]["skill_id"] == "rag" and item["b"]["skill_id"] == "llms"


def test_merge_queues_an_uncertain_flag_even_when_both_agree():
    a = ok_answer()
    a["expected"] = [dict(a["expected"][0], uncertain=True), *a["expected"][1:]]
    a["uncertain"] = ["german"]
    m = merged_for(a, ok_answer())
    reasons = {(i["kind"], i["key"]): i["reason"] for i in m.review}
    assert reasons == {("skill", "python"): "uncertain", ("attribute", "german"): "uncertain"}
    assert "german" not in m.accepted_attrs and "seniority" in m.accepted_attrs
    # HIR-159: the queue is where an unsure skill waits for a hand-check, and the posting
    # text has to travel with it — a person cannot rule on a skill id alone.
    (skill,) = [i for i in m.review if i["kind"] == "skill"]
    assert "Python" in skill["excerpt"] and skill["decision"] == "?"


def test_merge_queues_an_attribute_disagreement_per_field():
    b = ok_answer(
        seniority="mid",
        seniority_basis="inferred",
        seniority_signal="6+ years of professional experience",
    )
    m = merged_for(ok_answer(), b)
    (item,) = m.review
    assert (item["kind"], item["key"], item["reason"]) == ("attribute", "seniority", "disagreement")
    assert item["a"]["seniority"] == "senior" and item["b"]["seniority"] == "mid"
    assert sorted(m.accepted_attrs) == ["degree", "german"]


def test_merge_sends_a_check_failure_to_review_rather_than_dropping_it():
    b = ok_answer(
        expected=[
            {
                "skill_id": "python",
                "requirement": "required",
                "raw_text": "unbeatable Python skills",
            },
            *ok_answer()["expected"][1:],
        ]
    )
    m = merged_for(ok_answer(), b)
    (item,) = m.review
    assert item["key"] == "python" and item["reason"] == "check-failed"
    assert any("B: raw_text does not appear" in p for p in item["problems"])
    assert "python" not in {s["skill_id"] for s in m.accepted_skills}


def test_merge_keeps_as_agreed_when_only_the_quoted_signal_differs():
    b = ok_answer(seniority_signal="6+ years of professional experience building LLM applications")
    m = merged_for(ok_answer(), b)
    assert m.review == [] and m.accepted_attrs["seniority"]["seniority"] == "senior"
    assert m.signal_mismatches and "golden_030 seniority" in m.signal_mismatches[0]


# --- the same-model refusal -------------------------------------------------------


def test_refuses_a_labeler_on_the_extractors_model():
    with pytest.raises(SystemExit, match="the extractor's model"):
        al.check_models("claude-sonnet-5-5", "gpt-5.6", extractor="claude-sonnet-5-5")
    with pytest.raises(SystemExit, match="labeler B is"):
        al.check_models("claude-opus-5-5", "claude-sonnet-5-5", extractor="claude-sonnet-5-5")


def test_refuses_two_copies_of_one_model():
    with pytest.raises(SystemExit, match="not two labelers"):
        al.check_models("claude-opus-5-5", "claude-opus-5-5", extractor="claude-sonnet-5-5")


def test_allows_two_different_non_extractor_models():
    assert al.check_models("claude-opus-5-5", "gpt-5.6", extractor="claude-sonnet-5-5") is None


# --- spot-check sampling ----------------------------------------------------------


def many_merged(n_postings=6, n_skills=10):
    out = []
    for p in range(n_postings):
        m = al.Merged(golden_id=f"golden_{p:03d}")
        m.accepted_skills = [
            {"skill_id": f"s{i}", "requirement": "required", "raw_text": "x"}
            for i in range(n_skills)
        ]
        m.accepted_attrs = {a: {} for a in ("seniority", "german", "degree")}
        out.append(m)
    return out


def test_spot_check_is_seeded_and_reproducible():
    pool = many_merged()
    first = al.spot_check_sample(pool, 20, seed=7)
    assert first == al.spot_check_sample(pool, 20, seed=7)
    assert first != al.spot_check_sample(pool, 20, seed=8)


def test_spot_check_samples_labels_not_postings():
    sample = al.spot_check_sample(many_merged(), 20, seed=3)
    assert len(sample) == 20
    assert all(kind in ("skill", "attribute") and key for _, kind, key in sample)
    # 20 labels drawn from 6 postings must repeat postings and must not be whole postings
    by_posting = {}
    for gid, kind, key in sample:
        by_posting.setdefault(gid, []).append(key)
    assert max(len(v) for v in by_posting.values()) < 13  # a whole posting is 13 labels
    assert len(sample) == len(set(sample))


def test_spot_check_takes_everything_when_the_pool_is_smaller_than_asked():
    pool = many_merged(n_postings=1, n_skills=2)
    assert len(al.spot_check_sample(pool, 80, seed=0)) == 5  # 2 skills + 3 attributes


def test_spot_check_pool_excludes_queued_labels():
    b = ok_answer(expected=ok_answer()["expected"][:2])  # docker is one-sided -> queued
    m = merged_for(ok_answer(), b)
    keys = {key for _, kind, key in al.spot_check_sample([m], 80, seed=0) if kind == "skill"}
    assert keys == {"python", "rag"}


# --- applying decisions -----------------------------------------------------------


def test_apply_decision_skill_words():
    item = {
        "kind": "skill",
        "key": "rag",
        "reason": "disagreement",
        "a": {"skill_id": "rag", "requirement": "required", "raw_text": "RAG"},
        "b": {"skill_id": "rag", "requirement": "nice_to_have", "raw_text": "RAG"},
    }
    assert al.apply_decision(item, "A") == ([item["a"]], None)
    assert al.apply_decision(item, "`b`") == ([item["b"]], None)
    assert al.apply_decision(item, "drop") == ([], None)
    assert al.apply_decision(dict(item, key="rag|llms", reason="mapping"), "both")[0] == [
        item["a"],
        item["b"],
    ]


def test_apply_decision_rejects_a_word_the_item_does_not_allow():
    item = {
        "kind": "skill",
        "key": "docker",
        "reason": "disagreement",
        "a": {"skill_id": "docker", "requirement": "required", "raw_text": "Docker"},
        "b": None,
    }
    with pytest.raises(ValueError, match="labeler B did not label"):
        al.apply_decision(item, "B")
    with pytest.raises(ValueError, match="needs an agreed value"):
        al.apply_decision(item, "ok")
    with pytest.raises(ValueError, match="not one of"):
        al.apply_decision(item, "maybe")
    with pytest.raises(ValueError, match="no decision"):
        al.apply_decision(item, "?")


def test_apply_decision_json_override():
    item = {
        "kind": "skill",
        "key": "rag",
        "reason": "disagreement",
        "a": {"skill_id": "rag", "requirement": "required", "raw_text": "RAG"},
        "b": None,
    }
    add, group = al.apply_decision(
        item, '{"requirement": "nice_to_have", "raw_text": "RAG pipelines"}'
    )
    assert add == [{"skill_id": "rag", "requirement": "nice_to_have", "raw_text": "RAG pipelines"}]
    assert group is None

    attr = {"kind": "attribute", "key": "degree", "reason": "disagreement", "a": {}, "b": {}}
    _, group = al.apply_decision(
        attr,
        '{"degree": "bachelor", "degree_requirement": "required", "degree_signal": "Degree in CS"}',
    )
    assert group == {
        "degree": "bachelor",
        "degree_requirement": "required",
        "degree_or_equivalent": False,
        "degree_signal": "Degree in CS",
    }
    with pytest.raises(ValueError, match="not part of degree"):
        al.apply_decision(attr, '{"seniority": "senior"}')


def test_apply_decision_drop_nulls_a_whole_attribute_group():
    item = {"kind": "attribute", "key": "german", "reason": "disagreement", "a": {}, "b": {}}
    assert al.apply_decision(item, "drop") == (
        [],
        {"german": None, "german_basis": None, "german_signal": None},
    )


def test_parse_queue_reads_one_decision_per_item_in_order():
    text = al.render_queue(
        "r1",
        {
            "seed": 0,
            "provider_a": "anthropic",
            "model_a": "m-a",
            "provider_b": "openai",
            "model_b": "m-b",
            "extractor": "m-x",
            "spot_n": 1,
            "spot_pool": 9,
        },
        [
            {
                "golden_id": "golden_030",
                "kind": "skill",
                "key": "rag",
                "reason": "disagreement",
                "a": {"skill_id": "rag", "requirement": "required", "raw_text": "RAG"},
                "b": {"skill_id": "rag", "requirement": "nice_to_have", "raw_text": "RAG"},
                "excerpt": "…RAG…",
                "problems": [],
                "decision": "?",
            },
            {
                "golden_id": "golden_030",
                "kind": "attribute",
                "key": "german",
                "reason": "spot-check",
                "a": {"german": "required"},
                "b": {"german": "required"},
                "excerpt": "…German…",
                "problems": [],
                "decision": "?",
            },
        ],
    )
    assert al.parse_queue(text) == [(1, "?"), (2, "?")]
    assert al.parse_queue(text.replace("DECISION: ?", "DECISION: A", 1)) == [(1, "A"), (2, "?")]


# --- the final Golden -------------------------------------------------------------


def test_final_golden_matches_the_attribute_registry_plus_provenance():
    # The shape is the attribute registry plus the fields the eval reads plus HIR-70
    # provenance - not whatever one committed Golden happens to carry. Asserting against a
    # single file coupled this test to Goldens labeled under other rules: a fourth attribute
    # added on another branch broke it while final_golden was still correct for its own three.
    attr_fields = {f for fields in al.ATTR_FIELDS.values() for f in fields}
    eval_fields = {
        "id",
        "split",
        "source_sha256",
        "job_description",
        "expected",
        "seniority_reviewed",
        "attrs_reviewed",
    }
    provenance = {"labeled_by", "adjudicated", "adjudicated_by_model", "spot_checked_by"}
    base = {"id": "golden_030", "source_sha256": "abc", "job_description": POSTING}
    golden = al.final_golden(
        base,
        [
            {"skill_id": "rag", "requirement": "required", "raw_text": "RAG pipelines"},
            {"skill_id": "python", "requirement": "required", "raw_text": "Strong Python"},
        ],
        {
            "seniority": {
                "seniority": "senior",
                "seniority_basis": "inferred",
                "seniority_signal": "6+ years of professional experience",
            },
            "german": {
                "german": "required",
                "german_basis": "stated",
                "german_signal": "Fluent German (C1)",
            },
        },
        labeled_by=["claude-opus-5-5", "gpt-5.6"],
        adjudicated={"german": "human", "skill:rag": "human"},
        spot_checked_by="human",
        reviewed={"german", "skill:rag"},
    )

    assert set(golden) == attr_fields | eval_fields | provenance, (
        "a Golden lost a key the eval reads, or gained one nothing reads"
    )
    assert list(golden)[:2] == ["id", "split"] and golden["split"] == "heldout"
    assert golden["labeled_by"] == ["claude-opus-5-5", "gpt-5.6"]
    assert golden["adjudicated"] == ["german", "skill:rag"]
    assert golden["spot_checked_by"] == "human"
    assert golden["adjudicated_by_model"] == []
    # a person decided german but not seniority, so only attrs_reviewed is true
    assert golden["attrs_reviewed"] is True and golden["seniority_reviewed"] is False
    # an attribute nobody labeled is null, not missing; expected is sorted by skill_id
    assert golden["degree"] is None and golden["degree_or_equivalent"] is False
    assert [e["skill_id"] for e in golden["expected"]] == ["python", "rag"]
    assert all(set(e) == {"skill_id", "requirement", "raw_text"} for e in golden["expected"])
    assert "draft" not in golden


def test_final_golden_keeps_reviewed_false_for_a_field_a_model_decided():
    """`*_reviewed` means a person looked at this label. A judge agreeing with a proposal is
    recorded, and reported, but it is not a person reading the posting."""
    base = {"id": "golden_030", "source_sha256": "abc", "job_description": POSTING}
    golden = al.final_golden(
        base,
        [],
        {
            "german": {
                "german": "required",
                "german_basis": "stated",
                "german_signal": "Fluent German (C1)",
            },
            "seniority": {
                "seniority": "senior",
                "seniority_basis": "stated",
                "seniority_signal": "Senior AI Engineer",
            },
        },
        labeled_by=["a", "b"],
        adjudicated={"german": "model", "seniority": "model", "skill:rag": "model"},
        spot_checked_by=None,
        third_labeler="gemini-4-argon",
        reviewed=set(),
    )

    assert golden["adjudicated"] == [] and golden["spot_checked_by"] is None
    assert golden["adjudicated_by_model"] == ["german", "seniority", "skill:rag"]
    assert golden["attrs_reviewed"] is False and golden["seniority_reviewed"] is False
    assert golden["third_labeler"] == "gemini-4-argon"


# --- agreement and the Wilson interval --------------------------------------------


def test_agreement_scores_b_against_a():
    a = ok_answer()
    b = ok_answer(
        expected=[
            {"skill_id": "python", "requirement": "required", "raw_text": "Strong Python"},
            {"skill_id": "rag", "requirement": "nice_to_have", "raw_text": "RAG pipelines"},
            {"skill_id": "llms", "requirement": "required", "raw_text": "LLM applications"},
        ],
        german=None,
        german_basis=None,
        german_signal=None,
    )
    report = al.agreement([al.Merged(golden_id="golden_030")], {"golden_030": {"A": a, "B": b}})
    assert report["skills"] == {
        "tp": 2,
        "fp": 1,
        "fn": 1,
        "precision": 2 / 3,
        "recall": 2 / 3,
        "f1": pytest.approx(2 / 3),
    }
    assert report["requirement_agreement"] == 0.5  # python agrees, rag does not
    assert report["attributes"]["seniority"]["rate"] == 1.0
    assert report["attributes"]["german"]["rate"] == 0.0


def test_wilson_interval():
    assert al.wilson(0, 0) == (None, None)
    lo, hi = al.wilson(0, 80)
    assert lo == 0.0 and 0.0 < hi < 0.06  # zero errors still leaves an upper bound
    lo, hi = al.wilson(4, 80)
    assert lo < 0.05 < hi and 0 < lo and hi < 0.13
    lo, hi = al.wilson(1, 1)
    assert hi == 1.0 and lo > 0.0  # never outside [0, 1], unlike the normal approx


# --- prompt assembly and response parsing -----------------------------------------


def test_labeler_prompt_inlines_the_guide_and_the_taxonomy_without_parents():
    prompt = al.labeler_prompt(
        (ROOT / "evals" / "LABELER_PROMPT.md").read_text(),
        (ROOT / "evals" / "LABELING.md").read_text(),
        TAX,
    )
    assert (
        "TAXONOMY (version 9)" in prompt and "rag: RAG [Retrieval-Augmented Generation]" in prompt
    )
    assert "## requirement: `required` or `nice_to_have`" in prompt  # the guide, verbatim
    assert "{LABELING.md" not in prompt and "{TAXONOMY" not in prompt
    # the taxonomy block carries ids, display names and aliases, and nothing else
    assert "rag: RAG [Retrieval-Augmented Generation]\n" in prompt + "\n"
    assert "parents]" not in prompt and "- parents" not in prompt
    assert "<posting>" not in prompt  # the posting is the user turn
    assert "System prompt for the independent labeler agents" not in prompt  # file docs dropped


def test_labeler_prompt_never_carries_the_extractors_prompt():
    from app.extract import PRINCIPLES

    prompt = al.labeler_prompt(
        (ROOT / "evals" / "LABELER_PROMPT.md").read_text(),
        (ROOT / "evals" / "LABELING.md").read_text(),
        TAX,
    )
    assert PRINCIPLES.splitlines()[0] not in prompt


@pytest.mark.parametrize(
    "text",
    [
        '{"expected": []}',
        'Here you go:\n```json\n{"expected": []}\n```\n',
        'I labeled it.\n{"expected": []}\nLet me know.',
        '{"expected": [], "notes": "the brace } is inside a string"}',
    ],
)
def test_parse_response_finds_the_one_object(text):
    assert "expected" in al.parse_response(text)


def test_parse_response_rejects_prose():
    with pytest.raises(ValueError, match="no JSON object"):
        al.parse_response("I cannot label this posting.")


# --- picking ----------------------------------------------------------------------

DE = (
    "Wir suchen eine KI-Entwicklerin für unser Team in Berlin. Du arbeitest mit Python und der "
    "Cloud, bist für die Pipelines zuständig und bringst Erfahrung mit LLMs mit. "
) * 4
EN = (
    "We are looking for an AI engineer for our team in Berlin. You work with Python and the "
    "cloud, own the pipelines and bring experience with LLMs. "
) * 4


def db_rows(tmp_path):
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        "CREATE TABLE job (id INTEGER PRIMARY KEY, company TEXT, title TEXT, city TEXT, seniority TEXT,"
        " description_text TEXT, first_seen TEXT, extracted_version TEXT);"
        "CREATE TABLE job_source (job_id INTEGER, source TEXT);"
    )
    jobs, sources = [], []
    for i in range(1, 21):
        german = i % 3 == 0
        jobs.append(
            (
                i,
                f"Co{i}",
                ["Senior AI Engineer", "Data Engineer", "ML Engineer", "Werkstudent KI"][i % 4],
                "Remote (EU)" if i in (4, 9, 14) else "Berlin",
                [None, "junior", "mid", "senior"][i % 4],
                (DE if german else EN) + f" #{i}",
                "2026-10-20",
                None,
            )
        )
        sources.append((i, ["greenhouse", "arbeitsagentur", "ashby", "jsearch"][i % 4]))
    conn.executemany("INSERT INTO job VALUES (?,?,?,?,?,?,?,?)", jobs)
    conn.executemany("INSERT INTO job_source VALUES (?,?)", sources)
    conn.commit()
    return al.ng.candidates(conn, set())  # the query agent_label shares with new_goldens


def test_pick_honours_quotas_and_is_seeded(tmp_path):
    rows = db_rows(tmp_path)
    picks = al.pick(rows, count=8, seed=5, quotas={"remote_eu": 2, "german": 3})
    assert len(picks) == 8
    assert [r["id"] for r in picks] == [
        r["id"] for r in al.pick(rows, 8, 5, {"remote_eu": 2, "german": 3})
    ]
    described = [al.describe(r) for r in picks]
    assert sum(1 for d in described if d["place"] == "Remote (EU)") >= 2
    assert sum(1 for d in described if d["language"] == "de") >= 3


def test_pick_spreads_across_strata_when_it_can(tmp_path):
    rows = db_rows(tmp_path)
    described = [al.describe(r) for r in al.pick(rows, count=8, seed=1, quotas={})]
    assert len({d["seniority"] for d in described}) >= 3
    assert len({d["source"] for d in described}) >= 3
    assert len({d["role"] for d in described}) >= 3


def test_pick_takes_a_named_source_and_seniority_quota(tmp_path):
    rows = db_rows(tmp_path)
    picks = al.pick(rows, count=6, seed=2, quotas={"source:jsearch": 2, "seniority:junior": 2})
    described = [al.describe(r) for r in picks]
    assert sum(1 for d in described if "jsearch" in d["sources"]) >= 2
    assert sum(1 for d in described if d["seniority"] == "junior") >= 2


def test_pick_reports_a_quota_the_corpus_cannot_meet(tmp_path):
    rows = db_rows(tmp_path)  # the fixture has exactly 3 Remote (EU) postings
    unmet = []
    picks = al.pick(rows, count=8, seed=0, quotas={"remote_eu": 5}, unmet=unmet)
    assert unmet == ["remote_eu: asked for 5, the corpus has 3"]
    assert sum(1 for r in picks if al.describe(r)["place"] == "Remote (EU)") == 3
    met = []
    al.pick(rows, 8, 0, {"remote_eu": 3}, unmet=met)
    assert met == []  # a quota the corpus can meet stays silent


def test_pick_rejects_an_unknown_quota(tmp_path):
    with pytest.raises(ValueError, match="unknown quota"):
        al.pick(db_rows(tmp_path), 4, 0, {"city:Paris": 1})


def test_excerpt_shows_the_quote_in_context_on_word_boundaries():
    e = al.excerpt(POSTING, "RAG pipelines")
    assert "RAG pipelines" in e and e.startswith("...") and e.endswith("...")
    assert not e.startswith("...trong")  # no half words at the edges
    assert "\n" not in e
    # the window reaches the start of the posting, so there is nothing elided before it
    assert al.excerpt(POSTING, "Strong Python").startswith("Senior AI Engineer")
    assert al.excerpt(POSTING, "a phrase that is not there").startswith("(not found")
    assert al.excerpt(POSTING, None) == "Senior AI Engineer (m/f/d)"  # falls back to the title


def test_role_family():
    assert al.role_family("Senior Data Engineer (m/f/d)") == "data-engineer"
    assert al.role_family("Machine Learning Engineer") == "ml-engineer"
    assert al.role_family("Werkstudent KI") == "ai-engineer"
    assert al.role_family("Office Manager") == "other"
    assert al.role_family(None) == "other"


# --- the pipeline, end to end with a fake client ----------------------------------


class FakeAnthropic:
    """Returns one canned answer per call, in order."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        body = json.dumps(self.answers.pop(0))
        return type("R", (), {"content": [type("B", (), {"type": "text", "text": body})()]})()


def test_label_posting_sends_only_the_prompt_and_the_posting():
    client = FakeAnthropic([ok_answer()])
    record = al.label_posting(POSTING, "SYSTEM", "anthropic", "claude-opus-5-5", client)
    assert record["parsed"]["expected"][0]["skill_id"] == "python"
    assert record["error"] is None
    (call,) = client.calls
    assert call["model"] == "claude-opus-5-5"
    assert call["system"][0]["text"] == "SYSTEM"
    assert call["messages"] == [{"role": "user", "content": f"<posting>\n{POSTING}\n</posting>"}]


def test_label_posting_records_a_bad_response_instead_of_raising():
    record = al.label_posting(POSTING, "S", "anthropic", "m", FakeAnthropic(["not json at all"]))
    assert record["parsed"] is None and "no JSON object" in record["error"]


def test_label_then_apply_writes_a_golden_and_reuses_the_cached_calls(
    tmp_path, monkeypatch, capsys
):
    goldens = tmp_path / "goldens"
    goldens.mkdir()
    runs = tmp_path / "labeling"
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE job (id INTEGER PRIMARY KEY, company TEXT, title TEXT, city TEXT, seniority TEXT,"
        " description_text TEXT, first_seen TEXT, extracted_version TEXT);"
        "CREATE TABLE job_source (job_id INTEGER, source TEXT);"
    )
    conn.execute(
        "INSERT INTO job VALUES (1,'Acme','Senior AI Engineer','Berlin','senior',?,'2026-10-20',NULL)",
        (POSTING,),
    )
    conn.execute("INSERT INTO job_source VALUES (1, 'greenhouse')")
    conn.commit()
    conn.close()

    monkeypatch.setattr(al, "GOLDENS", goldens)
    monkeypatch.setattr(al, "RUNS", runs)
    monkeypatch.setattr(al.ng, "DB", db)
    monkeypatch.setattr(al.ng, "GOLDENS", goldens)
    # Labeler B disagrees on docker's requirement, so one item needs a decision.
    b = ok_answer(
        expected=[
            *ok_answer()["expected"][:2],
            {"skill_id": "docker", "requirement": "required", "raw_text": "Docker"},
        ]
    )
    made = {}

    def fake_client(provider):
        made[provider] = FakeAnthropic([ok_answer() if provider == "anthropic" else b])
        return made[provider]

    monkeypatch.setattr(al, "make_client", fake_client)
    monkeypatch.setitem(al.PROVIDERS, "openai", al.call_anthropic)  # the fake speaks one API

    al.main(
        [
            "label",
            "--count",
            "1",
            "--spot-check",
            "2",
            "--seed",
            "0",
            "--remote-eu",
            "0",
            "--german",
            "0",
        ]
    )
    (run_dir,) = list(runs.iterdir())
    queue = run_dir / "review_queue.md"
    items = json.loads((run_dir / "items.json").read_text())
    assert [i["reason"] for i in items].count("disagreement") == 1
    assert [i["reason"] for i in items].count("spot-check") == 2
    assert "DECISION: ?" in queue.read_text()

    # re-merge: the cached raw answers are reused, no client is made
    made.clear()
    al.main(["label", "--run", run_dir.name, "--spot-check", "2", "--seed", "0"])
    assert made == {}

    with pytest.raises(SystemExit, match="still say `?`"):
        al.main(["apply", "--run", run_dir.name])

    # once decisions exist, a re-merge would throw them away, so it refuses
    queue.write_text(queue.read_text().replace("DECISION: ?", "DECISION: A", 1))
    with pytest.raises(SystemExit, match="already has 1 decisions"):
        al.main(["label", "--run", run_dir.name, "--spot-check", "2"])

    queue.write_text(
        queue.read_text()
        .replace("DECISION: ?", "DECISION: A")
        .replace("DECISION: A", "DECISION: ok", 0)
    )
    text = queue.read_text()
    # answer the disagreement with A and the two spot-checks with ok
    out = []
    for block in text.split("\n## "):
        if "(spot-check)" in block.split("\n")[0]:
            block = block.replace("DECISION: A", "DECISION: ok")
        out.append(block)
    queue.write_text("\n## ".join(out))

    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((goldens / "golden_001.json").read_text())
    assert golden["split"] == "heldout" and "draft" not in golden
    assert {e["skill_id"] for e in golden["expected"]} == {"python", "rag", "docker"}
    assert (
        next(e for e in golden["expected"] if e["skill_id"] == "docker")["requirement"]
        == "nice_to_have"
    )
    assert golden["labeled_by"] == [al.DEFAULT_MODEL_A, al.DEFAULT_MODEL_B]
    assert golden["adjudicated"] == ["skill:docker"] and golden["spot_checked_by"] == "human"
    assert golden["job_description"].startswith("Senior AI Engineer")
    summary = json.loads((run_dir / "summary.json").read_text())
    assert summary["spot_check"]["errors"] == 0 and summary["spot_check"]["n"] == 2
    assert summary["spot_check"]["wilson_95"][0] == 0.0
    assert "Spot-check error rate" in (run_dir / "summary.md").read_text()


def test_dry_run_makes_no_calls_and_writes_nothing(tmp_path, monkeypatch, capsys):
    goldens = tmp_path / "goldens"
    goldens.mkdir()
    runs = tmp_path / "labeling"
    rows_db = tmp_path / "t.db"
    conn = sqlite3.connect(rows_db)
    conn.executescript(
        "CREATE TABLE job (id INTEGER PRIMARY KEY, company TEXT, title TEXT, city TEXT, seniority TEXT,"
        " description_text TEXT, first_seen TEXT, extracted_version TEXT);"
        "CREATE TABLE job_source (job_id INTEGER, source TEXT);"
    )
    conn.execute(
        "INSERT INTO job VALUES (1,'Acme','Senior AI Engineer','Berlin','senior',?,'2026-10-20',NULL)",
        (POSTING,),
    )
    conn.execute("INSERT INTO job_source VALUES (1, 'greenhouse')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(al, "GOLDENS", goldens)
    monkeypatch.setattr(al, "RUNS", runs)
    monkeypatch.setattr(al.ng, "DB", rows_db)
    monkeypatch.setattr(al.ng, "GOLDENS", goldens)

    def boom(provider):
        raise AssertionError("a dry run must not make a client")

    monkeypatch.setattr(al, "make_client", boom)
    al.main(["label", "--dry-run", "--count", "1", "--remote-eu", "0", "--german", "0"])
    out = capsys.readouterr().out
    assert "golden_001" in out and "Senior AI Engineer" in out
    assert "seniority: senior=1" in out and "place: Berlin=1" in out
    assert not runs.exists()


def test_a_guide_edit_invalidates_the_cached_labels(tmp_path, monkeypatch):
    """LABELING.md is inlined into the prompt, so editing it must re-call the labelers.

    Without the prompt in the cache key, a --run re-merge after a guide change silently
    reuses labels made under the old rules and scores them as if they followed the new ones.
    """
    goldens = tmp_path / "goldens"
    goldens.mkdir()
    runs = tmp_path / "labeling"
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE job (id INTEGER PRIMARY KEY, company TEXT, title TEXT, city TEXT, seniority TEXT,"
        " description_text TEXT, first_seen TEXT, extracted_version TEXT);"
        "CREATE TABLE job_source (job_id INTEGER, source TEXT);"
    )
    conn.execute(
        "INSERT INTO job VALUES (1,'Acme','Senior AI Engineer','Berlin','senior',?,'2026-10-20',NULL)",
        (POSTING,),
    )
    conn.execute("INSERT INTO job_source VALUES (1, 'greenhouse')")
    conn.commit()
    conn.close()

    monkeypatch.setattr(al, "GOLDENS", goldens)
    monkeypatch.setattr(al, "RUNS", runs)
    monkeypatch.setattr(al.ng, "DB", db)
    monkeypatch.setattr(al.ng, "GOLDENS", goldens)
    monkeypatch.setitem(al.PROVIDERS, "openai", al.call_anthropic)

    made = {}

    def fake_client(provider):
        made[provider] = FakeAnthropic([ok_answer()])
        return made[provider]

    monkeypatch.setattr(al, "make_client", fake_client)
    monkeypatch.setattr(al, "labeler_prompt", lambda *a, **k: "GUIDE VERSION ONE")

    al.main(
        [
            "label",
            "--count",
            "1",
            "--spot-check",
            "1",
            "--seed",
            "0",
            "--remote-eu",
            "0",
            "--german",
            "0",
        ]
    )
    (run_dir,) = list(runs.iterdir())
    raw = json.loads((run_dir / "raw" / "golden_001.A.json").read_text())
    assert raw["prompt_sha256"] == al.ng.sha("GUIDE VERSION ONE")

    # same prompt -> cache hit, no client made
    made.clear()
    al.main(["label", "--run", run_dir.name, "--spot-check", "1", "--seed", "0"])
    assert made == {}

    # edited guide -> cache miss, labelers called again and the new hash stored
    monkeypatch.setattr(al, "labeler_prompt", lambda *a, **k: "GUIDE VERSION TWO")
    made.clear()
    al.main(["label", "--run", run_dir.name, "--spot-check", "1", "--seed", "0"])
    assert set(made) == {"anthropic", "openai"}
    raw = json.loads((run_dir / "raw" / "golden_001.A.json").read_text())
    assert raw["prompt_sha256"] == al.ng.sha("GUIDE VERSION TWO")


@pytest.mark.parametrize(
    "decision, keep, why",
    [
        ("yes", True, ""),
        ("`yes`", True, ""),
        ("YES", True, ""),
        ("no", False, ""),
        ("no marketing role, not AI engineering", False, "marketing role, not AI engineering"),
        ("no: wrong field", False, "wrong field"),
        ("no — a sales listing", False, "a sales listing"),
    ],
)
def test_parse_scope_vocabulary(decision, keep, why):
    assert al.parse_scope(decision) == (keep, why)


@pytest.mark.parametrize("bad", ["", "?", "maybe", "drop", "A", "nope"])
def test_parse_scope_rejects_anything_else(bad):
    with pytest.raises(ValueError):
        al.parse_scope(bad)


def _scope_run(tmp_path, monkeypatch, postings, answers=None):
    """A run over `postings` [(company, title, text)], with the scope item in the queue.

    `answers` maps a provider to the one answer its labeler returns, so the two labelers
    can be made to disagree; by default both return `ok_answer()` and agree on everything.
    """
    goldens = tmp_path / "goldens"
    goldens.mkdir()
    runs = tmp_path / "labeling"
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE job (id INTEGER PRIMARY KEY, company TEXT, title TEXT, city TEXT, seniority TEXT,"
        " description_text TEXT, first_seen TEXT, extracted_version TEXT);"
        "CREATE TABLE job_source (job_id INTEGER, source TEXT);"
    )
    for i, (company, title, text) in enumerate(postings, 1):
        conn.execute(
            "INSERT INTO job VALUES (?,?,?,'Berlin','senior',?,'2026-10-20',NULL)",
            (i, company, title, text),
        )
        conn.execute("INSERT INTO job_source VALUES (?, 'greenhouse')", (i,))
    conn.commit()
    conn.close()

    monkeypatch.setattr(al, "GOLDENS", goldens)
    monkeypatch.setattr(al, "RUNS", runs)
    monkeypatch.setattr(al.ng, "DB", db)
    monkeypatch.setattr(al.ng, "GOLDENS", goldens)
    answers = answers or {}
    monkeypatch.setattr(
        al,
        "make_client",
        lambda provider: FakeAnthropic([answers.get(provider, ok_answer())] * len(postings)),
    )
    monkeypatch.setitem(al.PROVIDERS, "openai", al.call_anthropic)
    al.main(
        [
            "label",
            "--count",
            str(len(postings)),
            "--spot-check",
            "1",
            "--seed",
            "0",
            "--remote-eu",
            "0",
            "--german",
            "0",
        ]
    )
    (run_dir,) = list(runs.iterdir())
    return goldens, run_dir


def test_scope_items_come_first_and_pre_answered_yes(tmp_path, monkeypatch):
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    items = json.loads((run_dir / "items.json").read_text())
    assert items[0]["kind"] == "scope" and items[0]["key"] == "in_scope"
    assert items[0]["reason"] == "in-scope" and items[0]["decision"] == "yes"
    assert all(i["kind"] != "scope" for i in items[1:])

    text = (run_dir / "review_queue.md").read_text()
    assert "## 1. golden_001 - scope `in_scope` (in-scope)" in text
    assert "DECISION: yes" in text
    # the default is not a decision, so a re-merge is still allowed
    al.main(["label", "--run", run_dir.name, "--spot-check", "1", "--seed", "0"])


def test_scope_yes_still_writes_the_golden(tmp_path, monkeypatch):
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    queue = run_dir / "review_queue.md"
    queue.write_text(queue.read_text().replace("DECISION: ?", "DECISION: ok"))
    al.main(["apply", "--run", run_dir.name])
    assert (goldens / "golden_001.json").exists()
    assert not (goldens / "excluded.json").exists()


def test_scope_no_writes_excluded_json_instead_of_a_golden(tmp_path, monkeypatch, capsys):
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("benuta", "Marketing Manager", POSTING)])
    queue = run_dir / "review_queue.md"
    text = queue.read_text().replace("DECISION: ?", "DECISION: ok")
    # the other items stay answered; a `no` makes them irrelevant
    queue.write_text(
        text.replace("DECISION: yes", "DECISION: no marketing role, not AI engineering")
    )

    al.main(["apply", "--run", run_dir.name])
    assert not (goldens / "golden_001.json").exists()

    record = json.loads((goldens / "excluded.json").read_text())["excluded"]
    assert len(record) == 1
    e = record[0]
    assert e["golden_id"] == "golden_001"
    assert e["reason"] == "marketing role, not AI engineering"
    assert e["company"] == "benuta" and e["title"] == "Marketing Manager"
    assert e["source_sha256"] == al.ng.sha(POSTING)
    assert e["run"] == run_dir.name and e["labeled_by"] == [al.DEFAULT_MODEL_A, al.DEFAULT_MODEL_B]
    assert "ruled out of scope" in capsys.readouterr().out

    # an excluded posting's spot-checks must not count toward the error rate
    summary = json.loads((run_dir / "summary.json").read_text())
    assert summary["spot_check"]["n"] == 0


def test_an_excluded_posting_is_never_picked_again(tmp_path, monkeypatch):
    goldens = tmp_path / "goldens"
    goldens.mkdir()
    monkeypatch.setattr(al.ng, "GOLDENS", goldens)

    assert al.ng.existing() == (set(), 0)

    (goldens / "excluded.json").write_text(
        json.dumps(
            {
                "excluded": [
                    {
                        "golden_id": "golden_048",
                        "source_sha256": al.ng.sha(POSTING),
                        "company": "benuta",
                        "title": "Marketing Manager",
                        "reason": "marketing role",
                    }
                ]
            }
        )
    )
    used, top = al.ng.existing()
    assert al.ng.sha(POSTING) in used
    # the number stays spent, so the next Golden does not reuse golden_048
    assert top == 48

    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE job (id INTEGER PRIMARY KEY, company TEXT, title TEXT, city TEXT, seniority TEXT,"
        " description_text TEXT, first_seen TEXT, extracted_version TEXT);"
        "CREATE TABLE job_source (job_id INTEGER, source TEXT);"
    )
    conn.execute(
        "INSERT INTO job VALUES (1,'benuta','Marketing Manager','Berlin','senior',?,'2026-10-20',NULL)",
        (POSTING,),
    )
    conn.execute(
        "INSERT INTO job VALUES (2,'Acme','AI Engineer','Berlin','senior','Other posting entirely','2026-10-20',NULL)"
    )
    conn.execute("INSERT INTO job_source VALUES (1, 'greenhouse'), (2, 'greenhouse')")
    conn.commit()
    conn.row_factory = sqlite3.Row
    rows = al.ng.candidates(conn, used)
    assert [r["id"] for r in rows] == [2]


# --- queue order and blind spot-checks --------------------------------------------


def _b_drops_docker():
    """Labeler B's answer: the same as A's minus `docker`, so `docker` is one-sided."""
    return {
        "openai": ok_answer(
            expected=[s for s in ok_answer()["expected"] if s["skill_id"] != "docker"]
        )
    }


def test_queue_is_grouped_by_what_it_asks_of_the_reviewer(tmp_path, monkeypatch):
    _, run_dir = _scope_run(
        tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)], answers=_b_drops_docker()
    )
    items = json.loads((run_dir / "items.json").read_text())
    reasons = [i["reason"] for i in items]
    assert reasons[0] == "in-scope"
    assert "disagreement" in reasons and "spot-check" in reasons
    # every group is contiguous and in the documented order
    assert reasons == sorted(reasons, key=al.REASON_ORDER.__getitem__)
    assert reasons.index("disagreement") < reasons.index("spot-check")


def test_a_spot_check_item_hides_both_labelers(tmp_path, monkeypatch):
    _, run_dir = _scope_run(
        tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)], answers=_b_drops_docker()
    )
    items = json.loads((run_dir / "items.json").read_text())
    spot = [(n, i) for n, i in enumerate(items, 1) if i["reason"] == "spot-check"]
    assert spot
    for n, item in spot:
        block = al.render_item(n, item)
        assert "- agreed label: " in block
        assert "- A: " not in block and "- B: " not in block
        # the posting excerpt and the label itself are still there to judge it by
        assert block.split("\n")[2].startswith(">")
        assert f"`{item['key']}`" in block
    # a disagreement still names who said what
    dis = [(n, i) for n, i in enumerate(items, 1) if i["reason"] == "disagreement"]
    n, item = dis[0]
    assert "- A: " in al.render_item(n, item) and "- B: " in al.render_item(n, item)


def _answer(queue, by_item):
    """Rewrite the queue, setting item n's DECISION to by_item(n, block) for every item."""
    out, text = [], queue.read_text()
    head, *blocks = re.split(r"(?m)^(?=## \d+\. )", text)
    out.append(head)
    for b in blocks:
        n = int(re.match(r"## (\d+)\.", b).group(1))
        want = by_item(n, b)
        out.append(re.sub(r"(?m)^DECISION: .*$", f"DECISION: {want}", b) if want else b)
    queue.write_text("".join(out))


def test_apply_ignores_undecided_items_of_an_out_of_scope_posting(tmp_path, monkeypatch, capsys):
    goldens, run_dir = _scope_run(
        tmp_path,
        monkeypatch,
        [("Acme", "Senior AI Engineer", POSTING), ("benuta", "Marketing Manager", POSTING)],
    )
    items = json.loads((run_dir / "items.json").read_text())
    gid = {n: i["golden_id"] for n, i in enumerate(items, 1)}
    scope = {n: i["golden_id"] for n, i in enumerate(items, 1) if i["kind"] == "scope"}
    out, keep = "golden_002", "golden_001"
    assert set(scope.values()) == {keep, out}

    queue = run_dir / "review_queue.md"
    # the out-of-scope posting is answered `no`; none of its other items are answered at all
    _answer(
        queue,
        lambda n, b: (
            "no marketing role"
            if scope.get(n) == out
            else "yes"
            if n in scope
            else "ok"
            if gid[n] == keep
            else "?"
        ),
    )
    # only the excluded posting's own items are left undecided -- otherwise this proves nothing
    undecided = [n for n, d in al.parse_queue(queue.read_text()) if d == "?"]
    assert undecided and all(gid[n] == out for n in undecided)

    al.main(["apply", "--run", run_dir.name])
    assert (goldens / f"{keep}.json").exists()
    assert not (goldens / f"{out}.json").exists()
    assert json.loads((goldens / "excluded.json").read_text())["excluded"][0]["golden_id"] == out


def test_apply_still_refuses_an_undecided_item_on_a_posting_that_stays(tmp_path, monkeypatch):
    goldens, run_dir = _scope_run(
        tmp_path,
        monkeypatch,
        [("Acme", "Senior AI Engineer", POSTING), ("benuta", "Marketing Manager", POSTING)],
    )
    items = json.loads((run_dir / "items.json").read_text())
    gid = {n: i["golden_id"] for n, i in enumerate(items, 1)}
    scope = {n: i["golden_id"] for n, i in enumerate(items, 1) if i["kind"] == "scope"}
    queue = run_dir / "review_queue.md"
    # the posting that stays is one with items of its own; the other is ruled out
    keep = next(gid[n] for n in sorted(gid) if n not in scope)
    (out,) = set(scope.values()) - {keep}
    first_kept = min(n for n in gid if gid[n] == keep and n not in scope)
    _answer(
        queue,
        lambda n, b: (
            "no marketing role"
            if scope.get(n) == out
            else "yes"
            if n in scope
            else "?"
            if n == first_kept
            else "ok"
        ),
    )
    with pytest.raises(SystemExit) as e:
        al.main(["apply", "--run", run_dir.name])
    assert "still say `?`" in str(e.value)
    assert not (goldens / f"{keep}.json").exists()


def test_apply_refuses_an_undecided_scope_item(tmp_path, monkeypatch):
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    queue = run_dir / "review_queue.md"
    _answer(queue, lambda n, b: "?" if n == 1 else "ok")
    with pytest.raises(SystemExit) as e:
        al.main(["apply", "--run", run_dir.name])
    assert "in-scope answer" in str(e.value)
    assert not (goldens / "golden_001.json").exists()


# --- judge: a third model rules on the items a proposal was written for -----------


def test_parse_proposal_reads_a_word_and_a_json_verdict():
    assert al.parse_proposal("`B` - qualification bullet names it") == (
        "B",
        "qualification bullet names it",
    )
    assert al.parse_proposal("drop") == ("drop", "")
    verdict, why = al.parse_proposal('{"requirement": "nice_to_have"} - "is useful" is optional')
    assert json.loads(verdict) == {"requirement": "nice_to_have"}
    assert why.startswith('"is useful"')


def test_parse_proposals_scopes_each_proposal_to_its_own_item():
    """A proposal belongs to the item it is written under. Most items have none - every scope
    item, every spot-check - and scanning forward would hand item 1 item 2's proposal."""
    queue = (
        "## 1. golden_001 - scope `in_scope` (in-scope)\n\nDECISION: yes\n\n"
        "## 2. golden_001 - skill `docker` (disagreement)\n\nPROPOSED: `A` - first\n\nDECISION: ?\n\n"
        "## 3. golden_001 - skill `rag` (uncertain)\n\nDECISION: ?\n\n"
        "## 4. golden_001 - skill `llms` (disagreement)\n\nPROPOSED: `drop` - second\n\nDECISION: ?\n"
    )
    assert al.parse_proposals(queue) == {2: ("A", "first"), 4: ("drop", "second")}


@pytest.mark.parametrize(
    "proposed, verdict, same",
    [
        ("B", "B", True),
        ("B", "`b`", True),
        ("B", " B ", True),
        ("B", "A", False),
        ("drop", "ok", False),
        ("B", {"requirement": "required"}, False),
        (
            '{"requirement": "required", "raw_text": "x"}',
            {"raw_text": "x", "requirement": "required"},
            True,
        ),
        ('{"requirement": "required"}', {"requirement": "nice_to_have"}, False),
    ],
)
def test_verdict_matches(proposed, verdict, same):
    assert al.verdict_matches(proposed, verdict) is same


def test_write_decisions_fills_only_the_items_asked_for():
    queue = (
        "## 1. g - skill `a` (disagreement)\n\nDECISION: ?\n\n"
        "## 2. g - skill `b` (disagreement)\n\nDECISION: ?\n"
    )
    out = al.write_decisions(queue, {2: "drop"})
    assert "## 1. g - skill `a` (disagreement)\n\nDECISION: ?" in out
    assert out.endswith("DECISION: drop\n")


def test_write_decisions_refuses_to_overwrite_a_decision_already_made():
    queue = "## 1. g - skill `a` (disagreement)\n\nDECISION: B\n"
    with pytest.raises(ValueError, match="already says 'B'"):
        al.write_decisions(queue, {1: "drop"})
    with pytest.raises(ValueError, match="not found in the queue"):
        al.write_decisions(queue, {9: "drop"})


def test_check_extra_model_refuses_the_extractor_and_either_labeler():
    with pytest.raises(SystemExit, match="the extractor's model"):
        al.check_extra_model("judge", "m-extractor", ["a", "b"], extractor="m-extractor")
    with pytest.raises(SystemExit, match="which labeled this run"):
        al.check_extra_model("judge", "b", ["a", "b"], extractor="m-extractor")
    al.check_extra_model("judge", "c", ["a", "b"], extractor="m-extractor")


def test_heading_above_finds_the_section_and_skips_bullets():
    posting = "Role\n\nCore Requirements\n\n- Strong Python\n- Docker in production\n"
    assert al.heading_above(posting, posting.index("Docker")) == "Core Requirements"


def test_is_bullet_tells_a_list_item_from_a_bold_heading():
    assert al.is_bullet("* Strong Python")
    assert al.is_bullet("  - Docker")
    assert al.is_bullet("• Kubernetes")
    assert al.is_bullet("*")
    assert not al.is_bullet("**Deine Benefits**")
    assert not al.is_bullet("*Dein Profil*")
    assert not al.is_bullet("")
    assert not al.is_bullet("Core Requirements")


def test_heading_above_skips_a_star_bullet_and_keeps_a_bold_heading():
    # golden_027's shape: `*` bullets under a bold heading.
    posting = (
        "Rolle\n\n**Dein Profil**\n\n* Fundierte Erfahrung in GenAI-Technologien (\n* LLM APIs\n"
    )
    assert al.heading_above(posting, posting.index("LLM APIs")) == "Dein Profil"


def test_heading_above_ignores_the_line_at_cuts_through():
    posting = "Role\n\nCore Requirements\n\n- Strong Python\n- Docker in production\n"
    # `at` lands inside "- Docker in production", so the fragment "- Docker in " is not a heading.
    assert al.heading_above(posting, posting.index("in production")) == "Core Requirements"


def test_heading_above_ignores_a_sentence():
    # golden_038: a sentence is prose, not a section called "requirements".
    posting = (
        "Requirements\n\nThese are meant to be indicative, not hard requirements.\n\n"
        "- Docker in production\n"
    )
    assert al.heading_above(posting, posting.index("Docker")) == "Requirements"


def test_wide_excerpt_carries_the_heading_and_marks_the_truncation():
    posting = "Role\n\nNice-to-haves\n\n- " + ("filler " * 200) + "Docker in production\n"
    out = al.wide_excerpt(posting, "Docker in production", width=60)
    assert "section heading above the quote: Nice-to-haves" in out
    assert out.startswith("section heading") and "..." in out
    assert "Docker in production" in out


def test_judge_question_shows_both_labelers_the_proposal_and_the_options():
    item = {
        "golden_id": "golden_001",
        "kind": "skill",
        "key": "docker",
        "reason": "disagreement",
        "a": {"skill_id": "docker", "requirement": "nice_to_have", "raw_text": "Docker"},
        "b": None,
        "problems": [],
    }
    q = al.judge_question(item, POSTING, "A", "nice-to-have heading")
    assert "- A: `docker` · nice_to_have" in q and "- B: (did not label this)" in q
    assert "proposed decision: A" in q and "proposer's reason: nice-to-have heading" in q
    assert al.DECISIONS["disagreement"] in q
    # the judge rules on one item; it is never handed the other labels or the taxonomy
    assert "python" not in q.lower().split("posting-excerpt")[0]


# Labeler B's skills in `judge_run`: A's, with docker required rather than nice-to-have.
B_EXPECTED = [
    *ok_answer()["expected"][:2],
    {"skill_id": "docker", "requirement": "required", "raw_text": "Docker"},
]


def judge_run(
    tmp_path,
    monkeypatch,
    proposal="`B` - the heading says required",
    spot=2,
    b_over=None,
    posting=POSTING,
    a_over=None,
):
    """A one-posting run whose single disagreement carries a proposal, ready to judge."""
    goldens = tmp_path / "goldens"
    goldens.mkdir()
    runs = tmp_path / "labeling"
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE job (id INTEGER PRIMARY KEY, company TEXT, title TEXT, city TEXT, seniority TEXT,"
        " description_text TEXT, first_seen TEXT, extracted_version TEXT);"
        "CREATE TABLE job_source (job_id INTEGER, source TEXT);"
    )
    conn.execute(
        "INSERT INTO job VALUES (1,'Acme','Senior AI Engineer','Berlin','senior',?,'2026-10-20',NULL)",
        (posting,),
    )
    conn.execute("INSERT INTO job_source VALUES (1, 'greenhouse')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(al, "GOLDENS", goldens)
    monkeypatch.setattr(al, "RUNS", runs)
    monkeypatch.setattr(al.ng, "DB", db)
    monkeypatch.setattr(al.ng, "GOLDENS", goldens)
    b = ok_answer(expected=json.loads(json.dumps(B_EXPECTED)))
    b.update(b_over or {})
    a = ok_answer(**(a_over or {}))
    monkeypatch.setattr(
        al,
        "make_client",
        lambda provider: FakeAnthropic([a if provider == "anthropic" else b]),
    )
    monkeypatch.setitem(al.PROVIDERS, "openai", al.call_anthropic)
    al.main(
        [
            "label",
            "--count",
            "1",
            "--spot-check",
            str(spot),
            "--seed",
            "0",
            "--remote-eu",
            "0",
            "--german",
            "0",
        ]
    )
    (run_dir,) = list(runs.iterdir())
    queue = run_dir / "review_queue.md"
    text = queue.read_text()
    # the proposal a reviewer wrote by hand, on the one disagreement
    n = next(
        i
        for i, item in enumerate(json.loads((run_dir / "items.json").read_text()), 1)
        if item["reason"] == "disagreement"
    )
    if proposal is None:
        return run_dir, queue, n
    blocks = re.split(r"(?=^## \d+\.)", text, flags=re.M)
    for i, block in enumerate(blocks):
        if block.startswith(f"## {n}."):
            blocks[i] = block.replace("DECISION: ?", f"PROPOSED: {proposal}\n\nDECISION: ?")
    queue.write_text("".join(blocks))
    return run_dir, queue, n


def judge_client(monkeypatch, *answers):
    """A fake judge. Speaks the one API the FakeAnthropic double implements."""
    client = FakeAnthropic(list(answers))
    monkeypatch.setattr(al, "make_client", lambda provider: client)
    monkeypatch.setitem(al.PROVIDERS, "google", al.call_anthropic)
    return client


def test_judge_records_its_agreement_with_the_proposal_as_a_model_decision(
    tmp_path, monkeypatch, capsys
):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch)
    client = judge_client(
        monkeypatch, {"decision": "B", "why": "rule 3: the required mention wins"}
    )
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model"])

    assert f"## {n}." in queue.read_text()
    decisions = dict(al.parse_queue(queue.read_text()))
    assert decisions[n] == "B"
    # the spot-checks and the scope item are not the judge's business
    assert len(client.calls) == 1
    adj = json.loads((run_dir / "adjudication.json").read_text())
    assert adj["items"][str(n)]["by"] == "model"
    assert adj["items"][str(n)]["model"] == "judge-model"
    assert adj["items"][str(n)]["decision"] == "B"
    assert adj["judge"]["agreed"] == 1 and adj["judge"]["open"] == 0
    assert adj["judge"]["ruled"] == 1 and "rules" in adj["judge"]
    assert adj["judge_passes"] == [
        {
            "model": "judge-model",
            "provider": "google",
            "ruled": 1,
            "agreed": 1,
            "disagreed": 0,
            "unusable": 0,
        }
    ]
    assert "agreed with the proposal on 1/1" in capsys.readouterr().out


def test_judge_leaves_a_disagreement_undecided_and_prints_it(tmp_path, monkeypatch, capsys):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch)
    judge_client(monkeypatch, {"decision": "A", "why": "rule 1: the bullet is nice-to-have"})
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model"])

    assert dict(al.parse_queue(queue.read_text()))[n] == "?"
    assert not (run_dir / "adjudication.json").exists()
    out = capsys.readouterr().out
    assert "1 left at `?` for you" in out
    assert "proposed: B   judge: A" in out
    assert "rule 1" in out


def test_judge_refuses_a_verdict_the_item_does_not_allow(tmp_path, monkeypatch, capsys):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch)
    judge_client(monkeypatch, {"decision": "maybe", "why": "unsure"})
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model"])
    assert dict(al.parse_queue(queue.read_text()))[n] == "?"
    out = capsys.readouterr().out
    assert "could not be used" in out and "does not allow" in out


def test_judge_reuses_its_cached_ruling(tmp_path, monkeypatch):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch)
    judge_client(monkeypatch, {"decision": "A", "why": "no"})
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model"])
    assert (run_dir / "judge" / f"{n:03d}.json").exists()
    second = judge_client(monkeypatch)  # no answers left: a second call would raise
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model"])
    assert second.calls == []


def test_judge_skips_an_item_on_a_posting_ruled_out_of_scope(tmp_path, monkeypatch, capsys):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch)
    queue.write_text(queue.read_text().replace("DECISION: yes", "DECISION: no marketing role"))
    client = judge_client(monkeypatch)
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model"])
    assert client.calls == []
    assert "0 undecided items with a proposal" in capsys.readouterr().out


def test_judge_dry_run_makes_no_calls(tmp_path, monkeypatch, capsys):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch)
    client = judge_client(monkeypatch)
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model", "--dry-run"])
    assert client.calls == [] and dict(al.parse_queue(queue.read_text()))[n] == "?"
    assert "1 undecided items with a proposal" in capsys.readouterr().out


def test_judge_refuses_a_model_that_labeled_the_run(tmp_path, monkeypatch):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch)
    judge_client(monkeypatch)
    with pytest.raises(SystemExit, match="which labeled this run"):
        al.main(["judge", "--run", run_dir.name, "--model", al.DEFAULT_MODEL_B])


# --- propose: a model with no stake writes the PROPOSED lines (HIR-379) ---------------


def item_numbers(run_dir, **match):
    return [
        n
        for n, i in enumerate(json.loads((run_dir / "items.json").read_text()), 1)
        if all(i.get(k) == v for k, v in match.items())
    ]


def test_judge_question_without_a_proposal_has_no_proposal_lines():
    item = {
        "golden_id": "golden_001",
        "kind": "skill",
        "key": "docker",
        "reason": "disagreement",
        "a": {"skill_id": "docker", "requirement": "nice_to_have", "raw_text": "Docker"},
        "b": None,
        "problems": [],
    }
    q = al.judge_question(item, POSTING, None, None)
    assert "proposed decision" not in q and "proposer's reason" not in q
    assert al.DECISIONS["disagreement"] in q


def test_propose_system_keeps_the_judges_rules_and_answer_form():
    assert al.JUDGE_RULES in al.PROPOSE_SYSTEM
    assert (
        al.JUDGE_SYSTEM.split("Answer with one JSON object")[1].split("Rule on what")[0]
        in al.PROPOSE_SYSTEM
    )
    assert "earlier reviewer" not in al.PROPOSE_SYSTEM


def test_propose_writes_a_line_the_judge_reads(tmp_path, monkeypatch, capsys):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch, proposal=None)
    before = queue.read_text()
    client = judge_client(
        monkeypatch, {"decision": "B", "why": "rule 3:\nthe required mention wins"}
    )
    monkeypatch.setitem(al.PROVIDERS, "anthropic", al.call_anthropic)
    al.main(["propose", "--run", run_dir.name, "--model", "proposer-model"])

    after = queue.read_text()
    assert al.parse_proposals(after) == {n: ("B", "rule 3: the required mention wins")}
    assert dict(al.parse_queue(after))[n] == "?"  # a proposal is not a decision
    assert after.replace("PROPOSED: B - rule 3: the required mention wins\n\n", "") == before
    assert len(client.calls) == 1  # spot-checks and scope are skipped
    assert (run_dir / "propose" / f"{n:03d}.json").exists()
    adj = json.loads((run_dir / "adjudication.json").read_text())
    assert adj["proposer"]["model"] == "proposer-model" and adj["proposer"]["proposed"] == 1
    assert "wrote 1 PROPOSED lines" in capsys.readouterr().out


def test_propose_reuses_its_cache_and_skips_an_item_that_has_a_proposal(tmp_path, monkeypatch):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch, proposal=None)
    judge_client(monkeypatch, {"decision": "B", "why": "rule 3"})
    al.main(["propose", "--run", run_dir.name, "--model", "proposer-model"])
    second = judge_client(monkeypatch)  # no answers left: a call would raise
    al.main(["propose", "--run", run_dir.name, "--model", "proposer-model"])
    assert second.calls == []
    assert queue.read_text().count("PROPOSED:") == 1


def test_propose_writes_nothing_for_an_unusable_verdict(tmp_path, monkeypatch, capsys):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch, proposal=None)
    judge_client(monkeypatch, {"decision": "maybe", "why": "unsure"})
    al.main(["propose", "--run", run_dir.name, "--model", "proposer-model"])
    assert al.parse_proposals(queue.read_text()) == {}
    assert "does not allow" in capsys.readouterr().out


def test_propose_skip_key_leaves_a_degree_item_without_a_proposal(tmp_path, monkeypatch):
    run_dir, queue, _ = judge_run(
        tmp_path, monkeypatch, proposal=None, b_over={"degree": "bachelor"}
    )
    (degree,) = item_numbers(run_dir, kind="attribute", key="degree", reason="disagreement")
    (docker,) = item_numbers(run_dir, kind="skill", key="docker", reason="disagreement")
    client = judge_client(monkeypatch, {"decision": "B", "why": "rule 3"})
    al.main(["propose", "--run", run_dir.name, "--model", "proposer-model", "--skip-key", "degree"])
    assert set(al.parse_proposals(queue.read_text())) == {docker}
    assert len(client.calls) == 1 and degree != docker


@pytest.mark.parametrize("model", [al.DEFAULT_MODEL_A, al.DEFAULT_MODEL_B, al.EXTRACTOR_MODEL])
def test_propose_refuses_a_model_with_a_stake(tmp_path, monkeypatch, model):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch, proposal=None)
    judge_client(monkeypatch)
    with pytest.raises(SystemExit):
        al.main(["propose", "--run", run_dir.name, "--model", model])


def test_default_proposer_has_no_stake():
    """HIR-409: Haiku became the extractor, so the default proposer had to move off it."""
    assert al.DEFAULT_PROPOSER not in {
        al.EXTRACTOR_MODEL,
        al.DEFAULT_MODEL_A,
        al.DEFAULT_MODEL_B,
        al.DEFAULT_MODEL_C,
    }


def test_propose_runs_with_its_default_model(tmp_path, monkeypatch):
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch, proposal=None)
    judge_client(monkeypatch, {"decision": "B", "why": "rule 3"})
    al.main(["propose", "--run", run_dir.name])
    assert len(al.parse_proposals(queue.read_text())) >= 1
    adj = json.loads((run_dir / "adjudication.json").read_text())
    assert adj["proposer"]["model"] == al.DEFAULT_PROPOSER


def test_judge_refuses_the_model_that_wrote_the_proposals(tmp_path, monkeypatch):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch, proposal=None)
    judge_client(monkeypatch, {"decision": "B", "why": "rule 3"})
    al.main(["propose", "--run", run_dir.name, "--model", "proposer-model"])
    judge_client(monkeypatch)
    with pytest.raises(SystemExit, match="wrote this run's proposals"):
        al.main(["judge", "--run", run_dir.name, "--model", "proposer-model"])


# --- degree labels re-read under the lowest-level rule (HIR-381) ----------------------

MULTI_LEVEL = POSTING.replace(
    "- Master's degree in computer science", "- Bachelor's or Master's degree in computer science"
)
DEGREE_ITEM = {
    "golden_id": "golden_001",
    "kind": "attribute",
    "key": "degree",
    "reason": "spot-check",
    "problems": [],
    "excerpt": "...Master's degree...",
    "a": {
        "degree": "master",
        "degree_requirement": "required",
        "degree_or_equivalent": True,
        "degree_signal": "Master's degree in computer science or equivalent experience",
    },
}
DEGREE_ITEM["b"] = DEGREE_ITEM["a"]


@pytest.mark.parametrize(
    "text, levels",
    [
        ("BS, MS or PhD in Computer Engineering", {"bachelor", "master", "phd"}),
        ("PhD / Master in a relevant field", {"master", "phd"}),
        ("MSc or PhD in a numerate discipline", {"master", "phd"}),
        (
            "Master's degree in Computer Science",
            {"master"},
        ),  # "degree" after a level is not a second level
        (
            "Degree in computer science; a PhD is a plus",
            {"bachelor", "phd"},
        ),  # a bare degree reads as bachelor
        ("Abgeschlossenes Studium, Promotion von Vorteil", {"bachelor", "phd"}),
        ("A bachelor's or above degree in computer science", {"bachelor"}),
        ("PhD in Computer Science, Robotics, AI/ML", {"phd"}),
        ("Strong Python and Docker", set()),
    ],
)
def test_degree_levels_named(text, levels):
    assert al.degree_levels_named(text) == levels


def test_degree_items_are_ruled_on_under_the_guides_degree_section_not_the_skill_rules():
    guide = al.GUIDE_FILE.read_text()
    judge, propose, rules = al.systems_for(DEGREE_ITEM, guide)
    assert rules == al.guide_section(guide, "Degree") and "**lowest** level named" in rules
    for system in (judge, propose):
        assert rules in system and al.JUDGE_RULES not in system
        assert "older rule that recorded the highest" in system
    assert "earlier reviewer" not in propose and "earlier reviewer" in judge
    # everything else keeps the skill rules, byte for byte, so cached rulings stay valid
    skill = {**DEGREE_ITEM, "kind": "skill", "key": "docker"}
    assert al.systems_for(skill) == (al.JUDGE_SYSTEM, al.PROPOSE_SYSTEM, al.JUDGE_RULES)
    with pytest.raises(ValueError, match="no `## Degree` section"):
        al.guide_section("# Guide\n\n## Seniority\n\ntext\n", "Degree")


def test_a_degree_item_shows_the_model_the_whole_posting_and_the_agreed_label():
    posting = POSTING + "\n" + "filler line\n" * 200 + "PhD preferred\n"
    q = al.judge_question(DEGREE_ITEM, posting, None, None)
    assert "<posting>" in q and "PhD preferred" in q
    assert '- agreed label: value="master"' in q and "- B:" not in q


def test_key_degree_takes_agreed_degree_items_and_nothing_else():
    rule_change = {**DEGREE_ITEM, "reason": "rule-change"}
    skill_spot = {**DEGREE_ITEM, "kind": "skill", "key": "docker"}
    assert al.model_target(DEGREE_ITEM, {"degree"})
    assert al.model_target(rule_change, {"degree"}) and al.model_target(rule_change, set())
    assert not al.model_target(skill_spot, {"degree"})
    assert not al.model_target(DEGREE_ITEM, set())  # the spot-check stays a person's
    assert not al.model_target({**DEGREE_ITEM, "kind": "scope"}, {"degree"})


def test_attribute_verdicts_agree_on_value_requirement_and_flag_not_on_the_quote():
    item = {**DEGREE_ITEM, "reason": "rule-change"}
    long = json.dumps(
        {
            "degree": "bachelor",
            "degree_requirement": "required",
            "degree_or_equivalent": True,
            "degree_signal": "Bachelor's or Master's degree in computer science or equivalent experience",
        }
    )
    short = {
        "degree": "bachelor",
        "degree_requirement": "required",
        "degree_or_equivalent": True,
        "degree_signal": "Bachelor's or Master's degree",
    }
    assert al.verdicts_agree(item, long, short)
    assert not al.verdicts_agree(item, long, {**short, "degree_requirement": "nice_to_have"})
    assert not al.verdicts_agree(item, "ok", short)  # ok keeps master
    assert al.settled_decision(item, long, json.dumps(short)) == json.dumps(short)
    assert al.settled_decision(item, "ok", json.dumps(short)) == "ok"


def test_rule_change_items_are_read_by_apply_like_any_decision():
    item = {**DEGREE_ITEM, "reason": "rule-change"}
    assert al.apply_decision(item, "ok") == ([], DEGREE_ITEM["a"])
    _, group = al.apply_decision(item, '{"degree": "bachelor", "degree_requirement": "required"}')
    assert group["degree"] == "bachelor" and group["degree_or_equivalent"] is False
    assert al.apply_decision(item, "drop")[1]["degree"] is None
    assert "- agreed label:" in al.render_item(9, item) and "- A:" not in al.render_item(9, item)


def recheck_run(tmp_path, monkeypatch, posting=MULTI_LEVEL):
    run_dir, queue, n = judge_run(tmp_path, monkeypatch, proposal=None, spot=0, posting=posting)
    judge_client(monkeypatch)  # no answers: recheck must not call a model
    al.main(["recheck", "--run", run_dir.name])
    return run_dir, queue, n


def test_recheck_queues_an_agreed_degree_in_a_posting_naming_two_levels(
    tmp_path, monkeypatch, capsys
):
    run_dir, queue, _ = recheck_run(tmp_path, monkeypatch)
    items = json.loads((run_dir / "items.json").read_text())
    new = items[-1]
    assert (new["reason"], new["key"], new["a"]["degree"]) == ("rule-change", "degree", "master")
    assert al.parse_queue(queue.read_text())[-1] == (len(items), "?")
    assert f"## {len(items)}. golden_001 - attribute `degree` (rule-change)" in queue.read_text()
    adj = json.loads((run_dir / "adjudication.json").read_text())
    assert adj["rule_change"] == [
        {"key": "degree", "rule": "lowest level named (HIR-245)", "items": [len(items)]}
    ]
    # a second run adds nothing: the posting now has a degree item
    al.main(["recheck", "--run", run_dir.name])
    assert len(json.loads((run_dir / "items.json").read_text())) == len(items)
    assert "0 agreed `degree` labels" in capsys.readouterr().out


def test_recheck_leaves_a_posting_that_names_one_level(tmp_path, monkeypatch):
    run_dir, queue, _ = recheck_run(tmp_path, monkeypatch, posting=POSTING)
    assert not any(
        i["reason"] == "rule-change" for i in json.loads((run_dir / "items.json").read_text())
    )
    assert not (run_dir / "adjudication.json").exists()


def test_propose_and_judge_with_key_degree_settle_a_rule_change_item(tmp_path, monkeypatch, capsys):
    run_dir, queue, docker = recheck_run(tmp_path, monkeypatch)
    (n,) = item_numbers(run_dir, reason="rule-change")
    signal = "Bachelor's or Master's degree in computer science or equivalent experience"
    value = {"degree": "bachelor", "degree_requirement": "required", "degree_or_equivalent": True}
    proposer = judge_client(
        monkeypatch, {"decision": {**value, "degree_signal": signal}, "why": "lowest level named"}
    )
    monkeypatch.setitem(al.PROVIDERS, "anthropic", al.call_anthropic)
    al.main(["propose", "--run", run_dir.name, "--model", "proposer-model", "--key", "degree"])
    assert set(al.parse_proposals(queue.read_text())) == {n}  # not the docker disagreement
    (call,) = proposer.calls
    assert "**lowest** level named" in call["system"][0]["text"]
    assert MULTI_LEVEL.strip() in call["messages"][0]["content"]

    judge = judge_client(
        monkeypatch,
        {
            "decision": {**value, "degree_signal": "Bachelor's or Master's degree"},
            "why": "lowest level",
        },
    )
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model", "--key", "degree"])
    assert len(judge.calls) == 1 and "**lowest** level named" in judge.calls[0]["system"][0]["text"]
    decisions = dict(al.parse_queue(queue.read_text()))
    assert (
        json.loads(decisions[n])["degree_signal"] == "Bachelor's or Master's degree"
    )  # the shorter quote
    assert decisions[docker] == "?"
    adj = json.loads((run_dir / "adjudication.json").read_text())
    assert adj["items"][str(n)]["by"] == "model"
    assert adj["proposer_passes"][0]["keys"] == ["degree"]
    assert adj["judge_passes"][0]["keys"] == ["degree"]

    # apply writes the re-read level into the answer key
    _answer(queue, lambda i, b: None if i == n else "yes" if "(in-scope)" in b else "A")
    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((tmp_path / "goldens" / "golden_001.json").read_text())
    assert golden["degree"] == "bachelor"
    assert golden["degree_signal"] == "Bachelor's or Master's degree"
    assert "degree" in golden["adjudicated_by_model"]


def two_pass_run(tmp_path, monkeypatch):
    """A run with two judgeable items: the docker disagreement, proposed B by hand, and the
    degree rule-change item, proposed by a model. Neither is judged yet."""
    run_dir, queue, docker = recheck_run(tmp_path, monkeypatch)
    (degree,) = item_numbers(run_dir, reason="rule-change")
    blocks = re.split(r"(?=^## \d+\.)", queue.read_text(), flags=re.M)
    queue.write_text(
        "".join(
            b.replace("DECISION: ?", "PROPOSED: B\n\nDECISION: ?")
            if b.startswith(f"## {docker}.")
            else b
            for b in blocks
        )
    )
    judge_client(monkeypatch, {"decision": {**DEGREE_VALUE, "degree_signal": SIGNAL}, "why": "x"})
    monkeypatch.setitem(al.PROVIDERS, "anthropic", al.call_anthropic)
    al.main(["propose", "--run", run_dir.name, "--model", "proposer-model", "--key", "degree"])
    return run_dir, queue, docker, degree


SIGNAL = "Bachelor's or Master's degree in computer science or equivalent experience"
DEGREE_VALUE = {
    "degree": "bachelor",
    "degree_requirement": "required",
    "degree_or_equivalent": True,
}


def judge_pass(monkeypatch, run_dir, answer, *extra):
    client = judge_client(monkeypatch, answer)
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model", *extra])
    assert len(client.calls) == 1
    return json.loads((run_dir / "adjudication.json").read_text())


def test_a_second_judge_pass_keeps_the_first_pass_open_items_in_the_count(tmp_path, monkeypatch):
    """HIR-416: re-asking only the new items must not drop the earlier pass's open items."""
    run_dir, queue, docker, degree = two_pass_run(tmp_path, monkeypatch)
    # pass 1, on the docker item only: the judge disagrees, so it stays open
    client = judge_client(monkeypatch, {"decision": "A", "why": "nice-to-have"})
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model", "--items", str(docker)])
    assert len(client.calls) == 1
    assert dict(al.parse_queue(queue.read_text()))[docker] == "?"

    # pass 2 asks only the degree item, and agrees
    adj = judge_pass(
        monkeypatch,
        run_dir,
        {"decision": {**DEGREE_VALUE, "degree_signal": SIGNAL}, "why": "y"},
        "--key",
        "degree",
    )
    assert dict(al.parse_queue(queue.read_text()))[degree] != "?"
    assert (adj["judge"]["agreed"], adj["judge"]["open"], adj["judge"]["ruled"]) == (1, 1, 2)
    assert [p["ruled"] for p in adj["judge_passes"]] == [1]


def test_a_later_judge_pass_with_no_agreement_still_updates_the_count(tmp_path, monkeypatch):
    run_dir, queue, docker, degree = two_pass_run(tmp_path, monkeypatch)
    adj = judge_pass(
        monkeypatch,
        run_dir,
        {"decision": {**DEGREE_VALUE, "degree_signal": SIGNAL}, "why": "y"},
        "--key",
        "degree",
    )
    assert (adj["judge"]["agreed"], adj["judge"]["open"], adj["judge"]["ruled"]) == (1, 0, 1)

    adj = judge_pass(monkeypatch, run_dir, {"decision": "A", "why": "nice-to-have"})
    assert (adj["judge"]["agreed"], adj["judge"]["open"], adj["judge"]["ruled"]) == (1, 1, 2)
    assert [p["disagreed"] for p in adj["judge_passes"]] == [0, 1]

    # a person deciding the open item takes it out of the count on the next pass
    blocks = re.split(r"(?=^## \d+\.)", queue.read_text(), flags=re.M)
    queue.write_text(
        "".join(
            b.replace("DECISION: ?", "DECISION: A") if b.startswith(f"## {docker}.") else b
            for b in blocks
        )
    )
    assert (
        al.open_judged_items(
            run_dir,
            json.loads((run_dir / "items.json").read_text()),
            dict(al.parse_queue(queue.read_text())),
        )
        == []
    )


def test_a_ruling_on_an_item_since_renumbered_is_not_counted_as_open(tmp_path):
    """HIR-1212: a re-merge put a different item at number 3. The judge's saved ruling for
    number 3 was about `degree`; the `python` item now there was never judged."""
    (tmp_path / "judge").mkdir()
    ruling = {"item": 3, "golden_id": "g1", "kind": "attribute", "key": "degree"}
    (tmp_path / "judge" / "003.json").write_text(json.dumps(ruling))
    item = {"golden_id": "g1", "kind": "skill", "key": "python"}
    items = [{"golden_id": "g0", "kind": "skill", "key": "x"}] * 2 + [item]
    assert al.open_judged_items(tmp_path, items, {3: "?"}) == []
    items[2] = {"golden_id": "g1", "kind": "attribute", "key": "degree"}
    assert al.open_judged_items(tmp_path, items, {3: "?"}) == [3]


def test_propose_refuses_a_second_proposer_on_a_run(tmp_path, monkeypatch):
    run_dir, queue, n = recheck_run(tmp_path, monkeypatch)
    judge_client(monkeypatch, {"decision": "B", "why": "rule 3"})
    monkeypatch.setitem(al.PROVIDERS, "anthropic", al.call_anthropic)
    al.main(["propose", "--run", run_dir.name, "--model", "proposer-model", "--items", str(n)])
    with pytest.raises(SystemExit, match="written by 'proposer-model'"):
        al.main(["propose", "--run", run_dir.name, "--model", "other-model", "--key", "degree"])


def test_write_proposals_refuses_a_decided_item():
    text = "## 1. g - skill `x` (disagreement)\n\nDECISION: A\n"
    with pytest.raises(ValueError, match="already says"):
        al.write_proposals(text, {1: ("B", "why")})


def test_item_range():
    assert al.item_range("30-33") == {30, 31, 32, 33}
    assert al.item_range("30,41") == {30, 41}
    assert al.item_range("5") == {5}
    with pytest.raises(Exception):
        al.item_range("30-")


# --- third labeler over the agreed labels -----------------------------------------


def skill_item(**over):
    item = {
        "golden_id": "golden_001",
        "kind": "skill",
        "key": "docker",
        "reason": "spot-check",
        "a": {"skill_id": "docker", "requirement": "nice_to_have", "raw_text": "Docker"},
        "b": None,
        "problems": [],
    }
    item.update(over)
    return item


def test_third_agrees_on_a_skill_by_id_and_requirement():
    agrees, mine = al.third_agrees(skill_item(), ok_answer())
    assert agrees and mine["skill_id"] == "docker"


def test_third_differs_when_the_requirement_differs():
    answer = ok_answer(
        expected=[{"skill_id": "docker", "requirement": "required", "raw_text": "Docker"}]
    )
    agrees, mine = al.third_agrees(skill_item(), answer)
    assert not agrees and mine["requirement"] == "required"


def test_third_differs_when_it_did_not_label_the_skill_at_all():
    agrees, mine = al.third_agrees(skill_item(), ok_answer(expected=[]))
    assert not agrees and mine is None


def test_third_ignores_a_differently_quoted_signal_on_an_attribute():
    """The same rule merge uses for A against B: two correct quotes of one requirement often
    differ in length, so only the value and its basis are compared."""
    item = {
        "golden_id": "golden_001",
        "kind": "attribute",
        "key": "german",
        "reason": "spot-check",
        "a": {
            "german": "required",
            "german_basis": "stated",
            "german_signal": "Fluent German (C1)",
        },
        "b": None,
        "problems": [],
    }
    agrees, _ = al.third_agrees(item, ok_answer(german_signal="Fluent German"))
    assert agrees
    agrees, mine = al.third_agrees(item, ok_answer(german="nice_to_have"))
    assert not agrees and mine["german"] == "nice_to_have"


def test_by_field_counts_each_field_separately():
    out = al.by_field([("skill", True), ("skill", False), ("german", True)])
    assert out["skill"] == {"n": 2, "agreed": 1, "differed": 1, "rate": 0.5}
    assert out["german"]["rate"] == 0.0


def third_client(monkeypatch, *answers):
    client = FakeAnthropic(list(answers))
    monkeypatch.setattr(al, "make_client", lambda provider: client)
    monkeypatch.setitem(al.PROVIDERS, "google", al.call_anthropic)
    return client


def spot_numbers(run_dir):
    return [
        n
        for n, i in enumerate(json.loads((run_dir / "items.json").read_text()), 1)
        if i["reason"] == "spot-check"
    ]


def test_third_records_ok_where_all_three_labelers_agree(tmp_path, monkeypatch, capsys):
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch)
    third_client(monkeypatch, ok_answer())
    al.main(["third", "--run", run_dir.name, "--model", "third-model"])

    decisions = dict(al.parse_queue(queue.read_text()))
    spots = spot_numbers(run_dir)
    assert [decisions[n] for n in spots] == ["ok"] * len(spots)
    check = json.loads((run_dir / "third_check.json").read_text())
    assert check["n_items"] == len(spots) and check["differed"] == 0
    assert check["model"] == "third-model" and check["failed"] == []
    adj = json.loads((run_dir / "adjudication.json").read_text())
    assert all(
        adj["items"][str(n)]
        == {
            "n": n,
            "golden_id": "golden_001",
            "kind": adj["items"][str(n)]["kind"],
            "key": adj["items"][str(n)]["key"],
            "reason": "spot-check",
            "mode": "third",
            "by": "model",
            "model": "third-model",
            "decision": "ok",
        }
        for n in spots
    )
    assert adj["third_labeler"]["differed"] == 0
    out = capsys.readouterr().out
    assert "third labeler differed on 0/2" in out
    assert "recorded `ok` on three-way agreement" in out


def test_third_skip_key_leaves_a_degree_spot_check_for_a_person(tmp_path, monkeypatch):
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch, spot=80)
    (degree,) = item_numbers(run_dir, kind="attribute", key="degree", reason="spot-check")
    third_client(monkeypatch, ok_answer())
    al.main(["third", "--run", run_dir.name, "--model", "third-model", "--skip-key", "degree"])
    decisions = dict(al.parse_queue(queue.read_text()))
    assert decisions[degree] == "?"
    others = [n for n in spot_numbers(run_dir) if n != degree]
    assert others and all(decisions[n] == "ok" for n in others)


def test_third_leaves_a_difference_undecided_and_prints_both_sides(tmp_path, monkeypatch, capsys):
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch)
    # a third labeler that labels nothing and nulls every attribute differs on every item
    third_client(
        monkeypatch,
        ok_answer(
            expected=[],
            seniority=None,
            seniority_basis=None,
            seniority_signal=None,
            german=None,
            german_basis=None,
            german_signal=None,
            degree=None,
            degree_requirement=None,
            degree_or_equivalent=False,
            degree_signal=None,
        ),
    )
    al.main(["third", "--run", run_dir.name, "--model", "third-model"])

    decisions = dict(al.parse_queue(queue.read_text()))
    assert [decisions[n] for n in spot_numbers(run_dir)] == ["?", "?"]
    check = json.loads((run_dir / "third_check.json").read_text())
    assert check["differed"] == 2 and check["rate"] == 1.0
    assert not (run_dir / "adjudication.json").exists()
    out = capsys.readouterr().out
    assert "2 left at `?` for you" in out
    assert "agreed by A and B:" in out and "third labeler:" in out


def test_third_no_record_reports_without_touching_the_queue(tmp_path, monkeypatch):
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch)
    before = queue.read_text()
    third_client(monkeypatch, ok_answer())
    al.main(["third", "--run", run_dir.name, "--model", "third-model", "--no-record"])
    assert queue.read_text() == before
    assert json.loads((run_dir / "third_check.json").read_text())["agreed"] == 2
    assert not (run_dir / "adjudication.json").exists()


def test_third_refuses_when_the_guide_changed_since_the_run(tmp_path, monkeypatch):
    """A third labeler asked a different question is not a check on A and B; its
    disagreements would be indistinguishable from a rule change."""
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch)
    client = third_client(monkeypatch, ok_answer())
    monkeypatch.setattr(al, "labeler_prompt", lambda *a, **k: "A DIFFERENT GUIDE")
    with pytest.raises(SystemExit, match="labeler prompt has changed"):
        al.main(["third", "--run", run_dir.name, "--model", "third-model"])
    assert client.calls == []


def test_third_reuses_the_cached_label(tmp_path, monkeypatch):
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch)
    third_client(monkeypatch, ok_answer())
    al.main(["third", "--run", run_dir.name, "--model", "third-model", "--no-record"])
    assert (run_dir / "raw" / "golden_001.C.json").exists()
    second = third_client(monkeypatch)  # no answers left: another call would raise
    al.main(["third", "--run", run_dir.name, "--model", "third-model", "--no-record"])
    assert second.calls == []


def test_third_reports_a_labeler_that_returned_no_usable_json(tmp_path, monkeypatch, capsys):
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch)
    third_client(monkeypatch, "not json at all")
    al.main(["third", "--run", run_dir.name, "--model", "third-model"])
    check = json.loads((run_dir / "third_check.json").read_text())
    assert check["failed"] and check["n_items"] == 0
    assert check["not_compared"] == spot_numbers(run_dir)
    assert [dict(al.parse_queue(queue.read_text()))[n] for n in spot_numbers(run_dir)] == ["?", "?"]
    assert "FAILED" in capsys.readouterr().out


def test_third_refuses_a_model_that_labeled_the_run(tmp_path, monkeypatch):
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch)
    third_client(monkeypatch)
    with pytest.raises(SystemExit, match="which labeled this run"):
        al.main(["third", "--run", run_dir.name, "--model", al.DEFAULT_MODEL_A])


# --- the human sample, and who apply says decided what ----------------------------


def test_human_sample_pick_is_seeded_and_reproducible():
    pool = list(range(100, 140))
    first = al.human_sample_pick(pool, 15, 0)
    assert first == al.human_sample_pick(pool, 15, 0)
    assert first != al.human_sample_pick(pool, 15, 1)
    assert len(first) == 15 and set(first) <= set(pool) and first == sorted(first)


def test_human_sample_pick_takes_everything_when_the_pool_is_smaller_than_asked():
    assert al.human_sample_pick([3, 1, 2], 15, 0) == [1, 2, 3]


def test_reset_decisions_puts_only_the_chosen_items_back_to_question():
    queue = (
        "## 1. g - skill `a` (spot-check)\n\nDECISION: ok\n\n"
        "## 2. g - skill `b` (spot-check)\n\nDECISION: ok\n"
    )
    out = al.reset_decisions(queue, [2])
    assert dict(al.parse_queue(out)) == {1: "ok", 2: "?"}


def full_pass(tmp_path, monkeypatch, n=1):
    """judge, then third, then sample: one run carried to the point a person answers."""
    run_dir, queue, disagreement = judge_run(tmp_path, monkeypatch)
    judge_client(monkeypatch, {"decision": "B", "why": "rule 3"})
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model"])
    third_client(monkeypatch, ok_answer())
    al.main(["third", "--run", run_dir.name, "--model", "third-model"])
    al.main(["sample", "--run", run_dir.name, "--n", str(n), "--seed", "0"])
    return run_dir, queue, disagreement


def test_sample_draws_from_the_three_way_agreed_labels_and_hands_them_back(
    tmp_path, monkeypatch, capsys
):
    run_dir, queue, _ = full_pass(tmp_path, monkeypatch)
    adj = json.loads((run_dir / "adjudication.json").read_text())
    chosen = adj["spot_check_sample"]["items"]
    spots = spot_numbers(run_dir)

    assert len(chosen) == 1 and chosen[0] in spots
    assert adj["spot_check_sample"] == {
        "n": 1,
        "asked": 1,
        "seed": 0,
        "pool": 2,
        "items": chosen,
        "answered_by": "human",
    }
    decisions = dict(al.parse_queue(queue.read_text()))
    assert decisions[chosen[0]] == "?", "a sampled label waits for a person"
    (other,) = [n for n in spots if n != chosen[0]]
    assert decisions[other] == "ok", "the rest keep the third labeler's confirmation"
    # the sampled item stops being a model decision
    assert adj["items"][str(chosen[0])]["by"] == "human"
    assert adj["items"][str(chosen[0])]["third_agreed"] is True
    # still a three-way-agreed label, so a redraw can still see it in the pool
    assert adj["items"][str(chosen[0])]["mode"] == "third"
    assert adj["items"][str(other)]["by"] == "model"
    out = capsys.readouterr().out
    assert "spot-check for human: 1 of 2 three-way-agreed labels, seed 0" in out
    assert "agreed label:" in out and "> " in out


def test_sample_refuses_to_redraw_over_an_existing_sample(tmp_path, monkeypatch):
    run_dir, queue, _ = full_pass(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match="already has a spot-check sample"):
        al.main(["sample", "--run", run_dir.name, "--n", "1"])
    al.main(["sample", "--run", run_dir.name, "--n", "2", "--force"])
    assert json.loads((run_dir / "adjudication.json").read_text())["spot_check_sample"]["n"] == 2


def test_sample_needs_the_third_pass_first(tmp_path, monkeypatch):
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match="no three-way-agreed labels"):
        al.main(["sample", "--run", run_dir.name])


def test_apply_counts_the_error_rate_over_the_human_sample_and_names_who_decided(
    tmp_path, monkeypatch, capsys
):
    run_dir, queue, disagreement = full_pass(tmp_path, monkeypatch)
    chosen = json.loads((run_dir / "adjudication.json").read_text())["spot_check_sample"]["items"]
    # the person answers their one sampled label
    queue.write_text(al.write_decisions(queue.read_text(), {chosen[0]: "ok"}))

    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((al.GOLDENS / "golden_001.json").read_text())

    # the judge decided the docker disagreement, so it is recorded as a model decision
    assert golden["adjudicated_by_model"] == ["skill:docker"]
    assert golden["adjudicated"] == []
    assert golden["seniority_reviewed"] is False and golden["attrs_reviewed"] is False
    assert golden["third_labeler"] == "third-model"
    assert golden["spot_checked_by"] == "human"
    # B's label won the disagreement, as the judge ruled
    assert (
        next(e for e in golden["expected"] if e["skill_id"] == "docker")["requirement"]
        == "required"
    )

    summary = json.loads((run_dir / "summary.json").read_text())
    spot = summary["spot_check"]
    assert spot["n"] == 1 and spot["errors"] == 0, "the denominator is the human sample"
    assert spot["sample_items"] == chosen and spot["answered_by"] == "human"
    # the pool the sample was drawn from is still there, untouched
    assert len(spot["sample"]) == spot["pool"] or spot["sample"]
    assert spot["wilson_95"][1] > 0.5, "one label is one label; the interval should say so"


def test_apply_counts_a_wrong_human_sample_label_as_an_error(tmp_path, monkeypatch):
    run_dir, queue, _ = full_pass(tmp_path, monkeypatch, n=2)
    chosen = json.loads((run_dir / "adjudication.json").read_text())["spot_check_sample"]["items"]
    queue.write_text(al.write_decisions(queue.read_text(), {chosen[0]: "drop", chosen[1]: "ok"}))
    al.main(["apply", "--run", run_dir.name])
    spot = json.loads((run_dir / "summary.json").read_text())["spot_check"]
    assert spot["n"] == 2 and spot["errors"] == 1 and spot["rate"] == 0.5
    assert spot["wrong"] and "-> drop" in spot["wrong"][0]
    # a sampled label a person changed is adjudicated by that person, not by a model
    golden = json.loads((al.GOLDENS / "golden_001.json").read_text())
    assert golden["adjudicated"] and all(
        f.startswith("skill:") or f in al.ATTRS for f in golden["adjudicated"]
    )


def test_verdicts_agree_on_the_outcome_not_the_word():
    """`ok` takes A's value on an item both labelers agreed on, so `A` and `ok` are one
    decision. Comparing words made those look like judge-vs-proposer disagreements."""
    agreed = {"skill_id": "docker", "requirement": "nice_to_have", "raw_text": "Docker"}
    item = {
        "golden_id": "golden_001",
        "kind": "skill",
        "key": "docker",
        "reason": "uncertain",
        "a": agreed,
        "b": dict(agreed),
        "problems": [],
    }
    assert al.verdicts_agree(item, "A", "ok")
    assert al.verdicts_agree(item, "ok", "A")
    assert al.verdicts_agree(item, "B", "ok")  # b is the same value here
    assert not al.verdicts_agree(item, "ok", "drop")
    # the same value written out by hand is still the same decision
    assert al.verdicts_agree(item, "ok", dict(agreed))
    # B quoting the requirement differently is a different outcome
    item["b"] = {**agreed, "raw_text": "Docker in production"}
    assert not al.verdicts_agree(item, "B", "ok")


def test_verdicts_agree_falls_back_to_the_word_for_a_verdict_it_cannot_apply():
    item = {
        "golden_id": "golden_001",
        "kind": "skill",
        "key": "docker",
        "reason": "disagreement",
        "a": None,
        "b": {"skill_id": "docker", "requirement": "required", "raw_text": "Docker"},
        "problems": [],
    }
    assert al.verdicts_agree(item, "A", "A")  # neither applies: A did not label it
    assert not al.verdicts_agree(item, "A", "B")


def test_final_golden_counts_a_confirmed_spot_check_as_reviewed():
    """DECISIONS: `*_reviewed` is true for a field a person decided *or spot-checked*. A
    confirmed spot-check adjudicates nothing - there was nothing to change - but a person
    did read it."""
    base = {"id": "golden_034", "source_sha256": "abc", "job_description": POSTING}
    golden = al.final_golden(
        base,
        [],
        {
            "seniority": {
                "seniority": "senior",
                "seniority_basis": "stated",
                "seniority_signal": "Senior AI Engineer",
            }
        },
        labeled_by=["a", "b"],
        adjudicated={},
        spot_checked_by="human",
        reviewed={"seniority"},
    )
    assert golden["seniority_reviewed"] is True
    assert golden["adjudicated"] == [], "confirming a label does not adjudicate it"
    assert golden["attrs_reviewed"] is False


def test_apply_marks_an_attribute_a_person_confirmed_as_reviewed(tmp_path, monkeypatch):
    """End to end: the flag follows what a person read, not what they changed."""
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch, spot=5)  # 2 skills + 3 attributes
    judge_client(monkeypatch, {"decision": "B", "why": "rule 3"})
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model"])
    third_client(monkeypatch, ok_answer())
    al.main(["third", "--run", run_dir.name, "--model", "third-model"])
    al.main(["sample", "--run", run_dir.name, "--n", "99", "--seed", "0"])  # the whole pool
    items = json.loads((run_dir / "items.json").read_text())
    chosen = json.loads((run_dir / "adjudication.json").read_text())["spot_check_sample"]["items"]
    queue.write_text(al.write_decisions(queue.read_text(), {n: "ok" for n in chosen}))

    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((al.GOLDENS / "golden_001.json").read_text())
    sampled = {items[n - 1]["key"] for n in chosen if items[n - 1]["kind"] == "attribute"}
    assert sampled, "this fixture should sample at least one attribute"
    assert golden["seniority_reviewed"] is ("seniority" in sampled)
    assert golden["attrs_reviewed"] is bool({"german", "degree"} & sampled)
    assert golden["adjudicated"] == [], "every sampled label was confirmed, not changed"


def test_a_model_answered_spot_check_is_recorded_as_such_and_reviews_nothing(tmp_path, monkeypatch):
    """The HIR-70 run's sample was answered by a Claude model, not a person. `*_reviewed`
    means a person looked at this label, so a model confirming one reviews nothing, and the
    Golden names who answered instead of claiming a spot-check happened."""
    run_dir, queue, _ = judge_run(tmp_path, monkeypatch, spot=5)
    judge_client(monkeypatch, {"decision": "B", "why": "rule 3"})
    al.main(["judge", "--run", run_dir.name, "--model", "judge-model"])
    third_client(monkeypatch, ok_answer())
    al.main(["third", "--run", run_dir.name, "--model", "third-model"])
    al.main(
        [
            "sample",
            "--run",
            run_dir.name,
            "--n",
            "99",
            "--seed",
            "0",
            "--answered-by",
            "fourth-model (assistant)",
        ]
    )

    adj = json.loads((run_dir / "adjudication.json").read_text())
    chosen = adj["spot_check_sample"]["items"]
    assert adj["spot_check_sample"]["answered_by"] == "fourth-model (assistant)"
    assert all(adj["items"][str(n)]["by"] == "model" for n in chosen)
    queue.write_text(al.write_decisions(queue.read_text(), {n: "ok" for n in chosen}))

    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((al.GOLDENS / "golden_001.json").read_text())
    assert golden["spot_checked_by"] == "fourth-model (assistant)"
    # the sample covered every accepted label, attributes included, and still reviews nothing
    assert golden["seniority_reviewed"] is False and golden["attrs_reviewed"] is False
    assert golden["adjudicated"] == []
    spot = json.loads((run_dir / "summary.json").read_text())["spot_check"]
    assert spot["n"] == len(chosen) and spot["answered_by"] == "fourth-model (assistant)"


def test_narrowing_the_pool_to_one_city_keeps_only_that_city(tmp_path):
    """A city launch samples that city alone (HIR-132).

    Narrowing the pool, not adding a quota: with a quota the rest of the sample fills from
    other cities, which would make a New York quality check mostly a Berlin one. Guards the
    `city` column name the --city filter reads.
    """
    rows = db_rows(tmp_path)
    assert {r["city"] for r in rows} == {"Berlin", "Remote (EU)"}
    narrowed = [r for r in rows if r["city"] == "Remote (EU)"]
    assert len(narrowed) == 3
    picks = al.pick(narrowed, count=3, seed=1, quotas={})
    assert {al.describe(r)["place"] for r in picks} == {"Remote (EU)"}


def test_narrowing_the_pool_to_one_track_keeps_only_that_track():
    """A track launch samples that track alone (HIR-408), read off the stored family."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        "CREATE TABLE job (id INTEGER PRIMARY KEY, family TEXT);"
        "INSERT INTO job VALUES (1, 'ai-engineer'), (2, 'forward-deployed-engineer'),"
        " (3, 'forward-deployed-engineer'), (4, NULL);"
    )
    rows = [{"id": i, "title": f"t{i}"} for i in (1, 2, 3, 4)]
    assert [r["id"] for r in al.only_track(conn, rows, "forward-deployed-engineer")] == [2, 3]
    assert al.only_track(conn, rows, "research") == []


# --- which split a batch joins (HIR-164) ------------------------------------------
#
# New Goldens went to held-out unconditionally, which is why dev never grew past 20 while
# the corpus reached 46. Held-out stays the default on purpose (DECISIONS 2026-10-17): a
# batch quietly landing in dev would weaken the release gate without anyone choosing it.


def _a_golden(**kw):
    base = {"id": "golden_030", "source_sha256": "abc", "job_description": POSTING}
    return al.final_golden(
        base,
        [{"skill_id": "rag", "requirement": "required", "raw_text": "RAG pipelines"}],
        {},
        labeled_by=["claude-opus-5-5", "gpt-5.6"],
        adjudicated={},
        **kw,
    )


def test_a_batch_is_held_out_unless_someone_says_otherwise():
    assert _a_golden()["split"] == "heldout"


def test_a_batch_can_be_written_into_dev():
    assert _a_golden(split="dev")["split"] == "dev"


def test_split_stays_the_second_key_so_the_eval_still_reads_it():
    assert list(_a_golden(split="dev"))[:2] == ["id", "split"]


def test_an_unknown_split_is_refused_rather_than_written():
    """A typo must not produce a Golden no run will ever score."""
    with pytest.raises(ValueError, match="split must be one of"):
        _a_golden(split="held-out")


def test_the_cli_only_offers_the_two_real_splits():
    assert al.SPLITS == ("heldout", "dev")
    with pytest.raises(SystemExit):
        al.main(["apply", "--run", "nope", "--split", "holdout"])


def test_apply_refuses_to_overwrite_a_golden_held_by_a_different_posting(tmp_path, monkeypatch):
    """Two runs numbered before either applied claim the same ids (HIR-167).

    Each run numbers its picks from the highest Golden that existed when it started, so the
    second run to apply would overwrite the first's Goldens with different postings, and the
    only symptom would be a set smaller than expected. apply refuses instead.
    """
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    _answer(run_dir / "review_queue.md", lambda n, b: "yes" if n == 1 else "ok")

    # another run got here first and put a different posting in this run's slot
    held = {
        "id": "golden_001",
        "company": "Other GmbH",
        "title": "AI Engineer",
        "source_sha256": "f" * 64,
        "split": "dev",
        "expected": [],
    }
    (goldens / "golden_001.json").write_text(json.dumps(held) + "\n")

    with pytest.raises(SystemExit) as e:
        al.main(["apply", "--run", run_dir.name, "--split", "dev"])
    msg = str(e.value)
    assert "already exist for a different posting" in msg
    assert "golden_001" in msg and "Other GmbH" in msg
    # nothing was written: the posting already there is untouched
    assert json.loads((goldens / "golden_001.json").read_text()) == held


def test_apply_reports_the_id_clash_before_it_demands_the_decisions(tmp_path, monkeypatch):
    """The clash is a property of the run's numbering, not of its decisions, so it is
    reported while the queue is still unanswered — otherwise it surfaces only after someone
    has worked through every item, which is the whole cost this refusal exists to save."""
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    # only the scope item is answered; every other item is still `?`
    _answer(run_dir / "review_queue.md", lambda n, b: "yes" if n == 1 else "?")
    held = {
        "id": "golden_001",
        "company": "Other GmbH",
        "title": "AI Engineer",
        "source_sha256": "f" * 64,
        "split": "dev",
        "expected": [],
    }
    (goldens / "golden_001.json").write_text(json.dumps(held) + "\n")

    with pytest.raises(SystemExit) as e:
        al.main(["apply", "--run", run_dir.name, "--split", "dev"])
    msg = str(e.value)
    assert "already exist for a different posting" in msg
    assert "still say `?`" not in msg


def test_apply_overwrites_the_same_posting_so_rerunning_after_a_fix_still_works(
    tmp_path, monkeypatch
):
    """The guard keys on the posting, not the id, so the ordinary fix-and-apply-again loop
    is unaffected: the same posting in its own slot is written over as before."""
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    _answer(run_dir / "review_queue.md", lambda n, b: "yes" if n == 1 else "ok")

    al.main(["apply", "--run", run_dir.name, "--split", "dev"])
    first = json.loads((goldens / "golden_001.json").read_text())
    assert first["source_sha256"]

    al.main(["apply", "--run", run_dir.name, "--split", "dev"])  # no refusal
    assert (
        json.loads((goldens / "golden_001.json").read_text())["source_sha256"]
        == first["source_sha256"]
    )


# --- a correction made after apply is not undone by applying again (HIR-376) --------
#
# Re-applying an October batch rewrote 20 Berlin keys from the run's own files and took
# five skills, an any-of group and a reviewed marker off one of them, with a success
# message. apply now stops on a Golden someone changed after the run last wrote it.


def _two_goldens_applied(tmp_path, monkeypatch):
    goldens, run_dir = _scope_run(
        tmp_path,
        monkeypatch,
        [("Acme", "Senior AI Engineer", POSTING), ("Beta", "ML Engineer", POSTING)],
    )
    items = json.loads((run_dir / "items.json").read_text())
    scope = {n for n, i in enumerate(items, 1) if i["kind"] == "scope"}
    _answer(run_dir / "review_queue.md", lambda n, b: "yes" if n in scope else "ok")
    al.main(["apply", "--run", run_dir.name, "--split", "dev"])
    return goldens, run_dir


def _correct_by_hand(path):
    """A person adds a skill to a written Golden, the way the October keys were corrected."""
    g = json.loads(path.read_text())
    g["expected"].append({"skill_id": "cuda", "requirement": "required", "raw_text": "CUDA"})
    path.write_text(json.dumps(g, indent=2, ensure_ascii=False) + "\n")
    return g


def test_apply_stops_on_a_golden_corrected_since_it_was_written(tmp_path, monkeypatch):
    goldens, run_dir = _two_goldens_applied(tmp_path, monkeypatch)
    corrected = _correct_by_hand(goldens / "golden_001.json")
    untouched = (goldens / "golden_002.json").read_text()

    with pytest.raises(SystemExit) as e:
        al.main(["apply", "--run", run_dir.name, "--split", "dev"])
    msg = str(e.value)
    assert "golden_001" in msg and "changed on disk" in msg
    lost = [ln for ln in msg.splitlines() if ln.startswith("-") and not ln.startswith("---")]
    assert any('"cuda"' in ln for ln in lost)  # the line that would be lost is shown
    assert "golden_002" not in msg.split("--only")[0]  # an untouched key is not reported
    assert "--only golden_001" in msg
    # nothing was written: the correction and the other key are as they were
    assert json.loads((goldens / "golden_001.json").read_text()) == corrected
    assert (goldens / "golden_002.json").read_text() == untouched


def test_apply_stops_on_a_changed_golden_of_a_run_applied_before_the_record(tmp_path, monkeypatch):
    """Batches applied before HIR-376 carry no record of what apply wrote, so any
    difference on disk is treated as a correction - which is the October case exactly."""
    goldens, run_dir = _two_goldens_applied(tmp_path, monkeypatch)
    (run_dir / "applied.json").unlink()
    _correct_by_hand(goldens / "golden_002.json")

    with pytest.raises(SystemExit, match="golden_002"):
        al.main(["apply", "--run", run_dir.name, "--split", "dev"])


def test_naming_a_changed_golden_writes_it_and_leaves_the_rest_of_the_batch_alone(
    tmp_path, monkeypatch
):
    goldens, run_dir = _two_goldens_applied(tmp_path, monkeypatch)
    _correct_by_hand(goldens / "golden_001.json")
    corrected_2 = _correct_by_hand(goldens / "golden_002.json")

    al.main(["apply", "--run", run_dir.name, "--split", "dev", "--only", "golden_001"])
    # the named key is rewritten from the run; the unnamed one keeps its correction
    assert "cuda" not in {
        s["skill_id"] for s in json.loads((goldens / "golden_001.json").read_text())["expected"]
    }
    assert json.loads((goldens / "golden_002.json").read_text()) == corrected_2


def test_only_refuses_a_golden_the_run_does_not_write(tmp_path, monkeypatch):
    goldens, run_dir = _two_goldens_applied(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match="golden_099"):
        al.main(["apply", "--run", run_dir.name, "--split", "dev", "--only", "golden_099"])


def test_a_batch_whose_goldens_are_untouched_applies_again_normally(tmp_path, monkeypatch):
    goldens, run_dir = _two_goldens_applied(tmp_path, monkeypatch)
    before = {p.name: p.read_text() for p in goldens.glob("golden_*.json")}
    al.main(["apply", "--run", run_dir.name, "--split", "dev"])  # no refusal
    assert {p.name: p.read_text() for p in goldens.glob("golden_*.json")} == before


def test_fixing_a_decision_and_applying_again_still_writes(tmp_path, monkeypatch):
    """The ordinary loop: the Golden on disk is this run's own last output, so a changed
    decision rewrites it without a stop. Only an edit made outside the run stops it."""
    goldens, run_dir = _two_goldens_applied(tmp_path, monkeypatch)
    items = json.loads((run_dir / "items.json").read_text())
    n, spot = next((n, i) for n, i in enumerate(items, 1) if i["reason"] == "spot-check")
    scope = {k for k, i in enumerate(items, 1) if i["kind"] == "scope"}
    _answer(
        run_dir / "review_queue.md",
        lambda k, b: "yes" if k in scope else "drop" if k == n else "ok",
    )
    path = goldens / f"{spot['golden_id']}.json"
    before = path.read_text()

    al.main(["apply", "--run", run_dir.name, "--split", "dev"])  # no refusal
    assert path.read_text() != before


# --- renumber: the fix the id-clash refusal sends you to ---------------------------


def _taken_slot(goldens, gid="golden_001"):
    """A Golden already on disk for a posting this run knows nothing about."""
    held = {
        "id": gid,
        "company": "Other GmbH",
        "title": "AI Engineer",
        "source_sha256": "f" * 64,
        "split": "dev",
        "expected": [],
    }
    (goldens / f"{gid}.json").write_text(json.dumps(held) + "\n")
    return held


def test_renumber_moves_the_run_off_a_taken_id_and_apply_then_writes(tmp_path, monkeypatch):
    """The whole point: a run whose ids another run took becomes applicable, and the
    posting already on disk is left alone."""
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    _answer(run_dir / "review_queue.md", lambda n, b: "yes" if n == 1 else "ok")
    held = _taken_slot(goldens)

    with pytest.raises(SystemExit):
        al.main(["apply", "--run", run_dir.name, "--split", "dev"])

    al.main(["renumber", "--run", run_dir.name])
    al.main(["apply", "--run", run_dir.name, "--split", "dev"])

    assert json.loads((goldens / "golden_001.json").read_text()) == held
    written = json.loads((goldens / "golden_002.json").read_text())
    assert written["id"] == "golden_002"
    assert written["source_sha256"] == al.ng.sha(POSTING) != held["source_sha256"]


def test_renumber_rewrites_every_file_and_the_cached_labeler_replies(tmp_path, monkeypatch):
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    _taken_slot(goldens)
    al.main(["renumber", "--run", run_dir.name])

    for name in ("picks.json", "items.json", "merged.json", "summary.json", "review_queue.md"):
        text = (run_dir / name).read_text()
        assert "golden_001" not in text, name
        assert "golden_002" in text, name
    raw = sorted(p.name for p in (run_dir / "raw").iterdir())
    assert raw and all(p.startswith("golden_002.") for p in raw)
    assert not any(p.endswith(".renumbering") for p in raw)


def test_renumber_keeps_the_decisions_already_written(tmp_path, monkeypatch):
    """Decisions are keyed by item number, so renumbering must not disturb one."""
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    queue = run_dir / "review_queue.md"
    _answer(queue, lambda n, b: "yes" if n == 1 else "ok")
    before = al.parse_queue(queue.read_text())
    _taken_slot(goldens)

    al.main(["renumber", "--run", run_dir.name])
    assert al.parse_queue(queue.read_text()) == before


def test_renumber_refuses_a_start_that_holds_another_posting(tmp_path, monkeypatch):
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    held = _taken_slot(goldens)

    with pytest.raises(SystemExit) as e:
        al.main(["renumber", "--run", run_dir.name, "--start", "1"])
    msg = str(e.value)
    assert "golden_001 is already 'Other GmbH'" in msg
    assert "renumber from golden_002" in msg
    assert json.loads((goldens / "golden_001.json").read_text()) == held
    assert "golden_001" in (run_dir / "picks.json").read_text()  # the run is untouched


def test_renumber_dry_run_writes_nothing(tmp_path, monkeypatch, capsys):
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    _taken_slot(goldens)
    al.main(["renumber", "--run", run_dir.name, "--dry-run"])

    out = capsys.readouterr().out
    assert "golden_001 -> golden_002" in out
    assert "golden_001" in (run_dir / "picks.json").read_text()


def test_renumber_does_nothing_when_the_ids_are_already_free(tmp_path, monkeypatch, capsys):
    goldens, run_dir = _scope_run(tmp_path, monkeypatch, [("Acme", "Senior AI Engineer", POSTING)])
    al.main(["renumber", "--run", run_dir.name])

    assert "nothing to do" in capsys.readouterr().out
    assert "golden_001" in (run_dir / "picks.json").read_text()


# --- "any one of" groups marked by two models (HIR-387) --------------------------------

GROUP_POSTING = POSTING.replace("Strong Python and experience", "Strong Python or experience")
GROUPS_ITEM = {
    "golden_id": "golden_001",
    "kind": "groups",
    "key": "alternative_group",
    "reason": "groups",
    "a": None,
    "b": None,
    "problems": [],
    "excerpt": "x",
    "skills": [
        {"skill_id": "docker", "requirement": "nice_to_have", "raw_text": "Docker"},
        {"skill_id": "python", "requirement": "required", "raw_text": "Strong Python"},
        {"skill_id": "rag", "requirement": "required", "raw_text": "experience with RAG pipelines"},
    ],
}


def test_groups_are_ruled_on_under_the_guides_alternative_group_section():
    guide = al.GUIDE_FILE.read_text()
    judge, propose, rules = al.systems_for(GROUPS_ITEM, guide)
    assert rules == al.guide_section(guide, al.GROUPS_HEADING)
    assert (
        "**any one of several\nskills**" in rules and "A group needs at least two skills" in rules
    )
    for system in (judge, propose):
        assert rules in system and al.JUDGE_RULES not in system
        assert "a group changes no requirement" in system
    assert "earlier reviewer" in judge and "earlier reviewer" not in propose
    assert "first reader" in propose


def test_a_groups_item_shows_the_whole_posting_and_its_skills():
    posting = GROUP_POSTING + "\n" + "filler line\n" * 200 + "Python is a must\n"
    q = al.judge_question(GROUPS_ITEM, posting, None, None)
    assert "<posting>" in q and "Python is a must" in q
    assert '- `python` · required · raw_text: "Strong Python"' in q
    assert "proposed decision" not in q
    q = al.judge_question(GROUPS_ITEM, posting, '[["python", "rag"]]', "an or")
    assert 'proposed decision: [["python", "rag"]]' in q


def test_parse_groups_sorts_and_refuses_what_the_guide_does_not_allow():
    assert al.parse_groups(GROUPS_ITEM, '[["rag", "python"]]') == [["python", "rag"]]
    assert al.parse_groups(GROUPS_ITEM, "[]") == []
    assert al.apply_decision(GROUPS_ITEM, '[["rag", "python"]]') == ([], [["python", "rag"]])
    for bad, why in (
        ('[["python"]]', "fewer than two"),
        ('[["python", "go"]]', "not labeled"),
        ('[["python", "rag"], ["rag", "docker"]]', "in two groups"),
        ("ok", "not a JSON list"),
        ('{"a": 1}', "not a JSON list"),
    ):
        with pytest.raises(ValueError, match=why):
            al.parse_groups(GROUPS_ITEM, bad)


def test_grouping_verdicts_agree_whatever_the_order():
    assert al.verdicts_agree(GROUPS_ITEM, '[["rag", "python"]]', [["python", "rag"]])
    assert not al.verdicts_agree(GROUPS_ITEM, '[["rag", "python"]]', [])
    assert (
        al.settled_decision(GROUPS_ITEM, '[["rag", "python"]]', '[["python", "rag"]]')
        == '[["python", "rag"]]'
    )
    assert al.parse_proposal('[["python", "rag"]] - an or')[0] == '[["python", "rag"]]'
    assert al.verdict_text([["python", "rag"]]) == '[["python", "rag"]]'


def test_key_alternative_group_takes_the_groups_items_only():
    assert al.model_target(GROUPS_ITEM, {"alternative_group"})
    assert not al.model_target(DEGREE_ITEM, {"alternative_group"})
    assert not al.model_target(GROUPS_ITEM, {"degree"})


def test_group_candidates_keep_open_items_and_decided_additions_not_drops():
    items = [
        {
            "golden_id": "g",
            "kind": "skill",
            "key": "docker",
            "reason": "disagreement",
            "a": {"skill_id": "docker", "requirement": "nice_to_have", "raw_text": "Docker"},
            "b": None,
        },
        {
            "golden_id": "g",
            "kind": "skill",
            "key": "go",
            "reason": "disagreement",
            "a": {"skill_id": "go", "requirement": "required", "raw_text": "Go"},
            "b": None,
        },
        {
            "golden_id": "g",
            "kind": "skill",
            "key": "java",
            "reason": "disagreement",
            "a": {"skill_id": "java", "requirement": "required", "raw_text": "Java"},
            "b": None,
        },
        {
            "golden_id": "other",
            "kind": "skill",
            "key": "rust",
            "reason": "disagreement",
            "a": {"skill_id": "rust", "requirement": "required", "raw_text": "Rust"},
            "b": None,
        },
    ]
    accepted = [{"skill_id": "python", "requirement": "required", "raw_text": "Python"}]
    got = al.group_candidates("g", accepted, items, {1: "?", 2: "drop", 3: "A"})
    assert [s["skill_id"] for s in got] == ["docker", "java", "python"]


def test_groups_items_skip_a_posting_with_fewer_than_two_skills():
    one = {
        "accepted_skills": [{"skill_id": "python", "requirement": "required", "raw_text": "Python"}]
    }
    two = {
        "accepted_skills": one["accepted_skills"]
        + [{"skill_id": "go", "requirement": "required", "raw_text": "Go"}]
    }
    picks = {g: {"job_description": "Title\nbody"} for g in ("g1", "g2", "g3")}
    new, nothing = al.groups_items([], {"g1": one, "g2": two, "g3": two}, picks, {}, {"g3"})
    assert [i["golden_id"] for i in new] == ["g2"] and nothing == ["g1"]
    assert new[0]["reason"] == "groups" and new[0]["excerpt"] == "Title"
    # a second run adds nothing for a posting that already has its item
    assert al.groups_items(new, {"g2": two}, picks, {}, set()) == ([], [])


def test_number_groups_drops_members_that_left_the_key_and_numbers_in_posting_order():
    skills = {s: {"skill_id": s, "raw_text": s.upper()} for s in ("aws", "gcp", "go", "java")}
    posting = "We use GO or JAVA. Clouds: AWS, GCP or AZURE."
    groups = [["aws", "azure", "gcp"], ["go", "java"], ["python", "rust"]]
    assert al.number_groups(groups, skills, posting) == {"go": 1, "java": 1, "aws": 2, "gcp": 2}
    # one member left: no group
    assert al.number_groups([["aws", "azure"]], skills, posting) == {}


def test_a_slash_pair_of_two_skills_is_one_group():
    # HIR-390, Chandler: "“Terraform/CloudFormation” is an either/or pair, so the two
    # should share a group." The grouping models read the guide's section word for word.
    rules = al.guide_section(al.GUIDE_FILE.read_text(), al.GROUPS_HEADING)
    assert "A slash between two skills of the same kind" in rules
    assert '"CI/CD" is one skill' in rules
    item = dict(
        GROUPS_ITEM,
        skills=[
            {
                "skill_id": "terraform",
                "requirement": "nice_to_have",
                "raw_text": "Terraform/CloudFormation",
            },
            {
                "skill_id": "cloudformation",
                "requirement": "nice_to_have",
                "raw_text": "CloudFormation",
            },
            {"skill_id": "git", "requirement": "nice_to_have", "raw_text": "Git, CI/CD"},
        ],
    )
    groups = al.parse_groups(item, '[["terraform", "cloudformation"]]')
    assert groups == [["cloudformation", "terraform"]]
    skills = {s["skill_id"]: s for s in item["skills"]}
    posting = "Preferred: Terraform/CloudFormation, Git, CI/CD, testing and Jira"
    assert al.number_groups(groups, skills, posting) == {"cloudformation": 1, "terraform": 1}


def groups_run(tmp_path, monkeypatch):
    run_dir, queue, docker = judge_run(
        tmp_path, monkeypatch, proposal=None, spot=0, posting=GROUP_POSTING
    )
    judge_client(monkeypatch)  # no answers: recheck must not call a model
    al.main(["recheck", "--run", run_dir.name, "--key", "alternative_group"])
    (n,) = item_numbers(run_dir, reason="groups")
    return run_dir, queue, docker, n


def test_recheck_queues_one_groups_item_per_posting(tmp_path, monkeypatch, capsys):
    run_dir, queue, docker, n = groups_run(tmp_path, monkeypatch)
    item = json.loads((run_dir / "items.json").read_text())[n - 1]
    assert [s["skill_id"] for s in item["skills"]] == ["docker", "python", "rag"]
    assert f"## {n}. golden_001 - groups `alternative_group` (groups)" in queue.read_text()
    assert al.parse_queue(queue.read_text())[-1] == (n, "?")
    adj = json.loads((run_dir / "adjudication.json").read_text())
    assert adj["groups"]["items"] == [n] and adj["groups"]["nothing_to_group"] == []
    al.main(["recheck", "--run", run_dir.name, "--key", "alternative_group"])
    assert item_numbers(run_dir, reason="groups") == [n]
    assert "0 postings with two or more skills" in capsys.readouterr().out


def test_propose_and_judge_settle_the_groups_and_apply_writes_them(tmp_path, monkeypatch):
    run_dir, queue, docker, n = groups_run(tmp_path, monkeypatch)
    proposer = judge_client(monkeypatch, {"decision": [["rag", "python"]], "why": "an or"})
    monkeypatch.setitem(al.PROVIDERS, "anthropic", al.call_anthropic)
    al.main(
        [
            "propose",
            "--run",
            run_dir.name,
            "--model",
            "proposer-model",
            "--key",
            "alternative_group",
        ]
    )
    assert set(al.parse_proposals(queue.read_text())) == {n}  # not the docker disagreement
    (call,) = proposer.calls
    assert "<alternative-group-rule>" in call["system"][0]["text"]
    assert GROUP_POSTING.strip() in call["messages"][0]["content"]

    judge = judge_client(monkeypatch, {"decision": [["python", "rag"]], "why": "X or Y"})
    al.main(
        ["judge", "--run", run_dir.name, "--model", "judge-model", "--key", "alternative_group"]
    )
    assert len(judge.calls) == 1
    decisions = dict(al.parse_queue(queue.read_text()))
    assert decisions[n] == '[["python", "rag"]]' and decisions[docker] == "?"
    assert json.loads((run_dir / "adjudication.json").read_text())["items"][str(n)]["by"] == "model"

    _answer(queue, lambda i, b: None if i == n else "yes" if "(in-scope)" in b else "A")
    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((tmp_path / "goldens" / "golden_001.json").read_text())
    assert golden["groups_reviewed"] is True
    groups = {e["skill_id"]: e.get("alternative_group") for e in golden["expected"]}
    assert groups == {"docker": None, "python": 1, "rag": 1}
    assert "alternative_group" in golden["adjudicated_by_model"]
    assert {e["skill_id"]: e["requirement"] for e in golden["expected"]}["python"] == "required"


def test_a_split_on_groups_stays_for_a_person(tmp_path, monkeypatch):
    run_dir, queue, docker, n = groups_run(tmp_path, monkeypatch)
    judge_client(monkeypatch, {"decision": [["python", "rag"]], "why": "an or"})
    monkeypatch.setitem(al.PROVIDERS, "anthropic", al.call_anthropic)
    al.main(
        [
            "propose",
            "--run",
            run_dir.name,
            "--model",
            "proposer-model",
            "--key",
            "alternative_group",
        ]
    )
    judge_client(monkeypatch, {"decision": [], "why": "asked together"})
    al.main(
        ["judge", "--run", run_dir.name, "--model", "judge-model", "--key", "alternative_group"]
    )
    assert dict(al.parse_queue(queue.read_text()))[n] == "?"

    # a person answers it; their answer is a human adjudication
    _answer(queue, lambda i, b: "[]" if i == n else "yes" if "(in-scope)" in b else "A")
    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((tmp_path / "goldens" / "golden_001.json").read_text())
    assert golden["groups_reviewed"] is True
    assert not any("alternative_group" in e for e in golden["expected"])
    assert "alternative_group" in golden["adjudicated"]


def test_a_run_without_a_groups_pass_writes_no_groups_marker(tmp_path, monkeypatch):
    run_dir, queue, docker = judge_run(tmp_path, monkeypatch, proposal=None, spot=0)
    _answer(queue, lambda i, b: "yes" if "(in-scope)" in b else "A")
    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((tmp_path / "goldens" / "golden_001.json").read_text())
    assert "groups_reviewed" not in golden
    assert not any("alternative_group" in e for e in golden["expected"])


def test_apply_marks_a_posting_with_nothing_to_group_as_reviewed(tmp_path, monkeypatch):
    run_dir, queue, docker = judge_run(tmp_path, monkeypatch, proposal=None, spot=0)
    adj = al.load_adjudication(run_dir)
    adj["groups"] = {"rule": "x", "items": [], "nothing_to_group": ["golden_001"]}
    al.save_adjudication(run_dir, adj)
    _answer(queue, lambda i, b: "yes" if "(in-scope)" in b else "A")
    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((tmp_path / "goldens" / "golden_001.json").read_text())
    assert golden["groups_reviewed"] is True
    assert "alternative_group" not in golden["adjudicated_by_model"]


# --- HIR-392: the agent-harnesses labels in the 19 Nov batches ---------------------------

HARNESS = {
    "skill_id": "agent-harnesses",
    "requirement": "nice_to_have",
    "raw_text": "agent harness development",
}


def test_hir392_a_queued_new_skill_label_is_read_by_apply():
    # Both labelers flagged the phrase while the skill did not exist: an agreed draft, `ok`.
    agreed = {
        "kind": "skill",
        "key": "agent-harnesses",
        "reason": "rule-change",
        "a": dict(HARNESS),
        "b": dict(HARNESS),
    }
    assert al.apply_decision(agreed, "ok") == ([HARNESS], None)
    assert al.apply_decision(agreed, "drop") == ([], None)
    # Only one labeler flagged it: B or drop.
    one = {
        "kind": "skill",
        "key": "agent-harnesses",
        "reason": "disagreement",
        "a": None,
        "b": dict(HARNESS),
    }
    assert al.apply_decision(one, "B") == ([HARNESS], None)


def test_hir392_an_override_moves_a_decided_label_to_the_new_skill():
    # golden_103: the judge kept A's label under agent-architecture; the id moves, the
    # requirement and the quote stay the judge's.
    item = {
        "kind": "skill",
        "key": "agent-harnesses",
        "reason": "disagreement",
        "a": {
            "skill_id": "agent-architecture",
            "requirement": "nice_to_have",
            "raw_text": "Building agent harnesses",
        },
        "b": None,
    }
    assert al.apply_decision(item, '{"skill_id": "agent-harnesses"}') == (
        [
            {
                "skill_id": "agent-harnesses",
                "requirement": "nice_to_have",
                "raw_text": "Building agent harnesses",
            }
        ],
        None,
    )
    groups = {
        "kind": "groups",
        "key": "alternative_group",
        "reason": "groups",
        "skills": [
            {"skill_id": s}
            for s in ("agent-harnesses", "ai-infrastructure", "distributed-training")
        ],
    }
    answer = '[["agent-harnesses", "ai-infrastructure", "distributed-training"]]'
    assert al.parse_groups(groups, answer) == [
        ["agent-harnesses", "ai-infrastructure", "distributed-training"]
    ]
    with pytest.raises(ValueError, match="not labeled with"):
        al.parse_groups(groups, '[["agent-architecture", "ai-infrastructure"]]')


HIR392_RUNS = (
    "20261119T110104Z_label",
    "20261119T112034Z_label",
    "20261119T114422Z_label",
    "20261119T135145Z_label",
)


@pytest.mark.parametrize("run", HIR392_RUNS)
def test_hir392_batch_queues_stay_whole_and_every_harness_item_is_recorded(run):
    run_dir, items, picks, _, text = al.load_run(run)
    decisions = al.parse_queue(text)
    # One decision per item, numbered 1..N: a hand-appended item apply would miss or count twice.
    assert [n for n, _ in decisions] == list(range(1, len(items) + 1))
    decided = dict(decisions)
    adj = json.loads((run_dir / "adjudication.json").read_text())
    recorded = {
        n for r in adj.get("rule_change", []) if r["key"] == "agent-harnesses" for n in r["items"]
    }
    harness = [n for n, i in enumerate(items, 1) if i["key"] == "agent-harnesses"]
    assert harness
    for n in harness:
        item = items[n - 1]
        if run == "20261119T112034Z_label":
            assert n == 33 and n not in recorded  # moved, not appended
        else:
            assert n in recorded
        if decided[n] != "?":
            added, _ = al.apply_decision(item, decided[n])
            assert [s["skill_id"] for s in added] == ["agent-harnesses"]
            posting = picks[item["golden_id"]]["job_description"]
            assert al.norm_text(added[0]["raw_text"]) in al.norm_text(posting)
        # The posting's "any one of" question offers the new skill, so an answer can name it.
        offered = [
            s["skill_id"]
            for i in items
            if i["kind"] == "groups" and i["golden_id"] == item["golden_id"]
            for s in i["skills"]
        ]
        assert offered.count("agent-harnesses") == 1


# --- HIR-388: the merge keeps the "any one of" groups both labelers mark -----------------


def grouped(answer_expected, **numbers):
    """The labeler's skill items with an `alternative_group` number on the named ids."""
    return [
        {**e, "alternative_group": numbers[e["skill_id"]]} if e["skill_id"] in numbers else e
        for e in answer_expected
    ]


def test_labeler_groups_ignore_numbering_order_and_one_skill_groups():
    expected = grouped(
        ok_answer()["expected"] + [{"skill_id": "go", "requirement": "required", "raw_text": "Go"}],
        rag=2,
        python=2,
        docker=1,
    )
    assert al.labeler_groups({"expected": expected}) == [["python", "rag"]]
    renumbered = grouped(ok_answer()["expected"], python="7", rag=7)
    assert al.labeler_groups({"expected": renumbered}) == [["python", "rag"]]
    assert al.labeler_groups(ok_answer()) == []


def test_merge_accepts_groups_both_labelers_marked_and_holds_a_split():
    a = ok_answer(expected=grouped(ok_answer()["expected"], python=1, rag=1))
    b = ok_answer(expected=grouped(ok_answer()["expected"], python=3, rag=3))
    m = merged_for(a, b)
    assert m.groups == [["python", "rag"]] and m.group_sides is None
    assert m.review == []  # agreed groups are no question

    m = merged_for(a, ok_answer())
    assert m.groups is None
    assert m.group_sides == ([["python", "rag"]], [])

    # Neither labeler marking any group is not agreement: leave unsettled for the grouping pass.
    m = merged_for(ok_answer(), ok_answer())
    assert m.groups is None and m.group_sides is None


def test_neither_labeler_marking_groups_stays_unsettled_for_grouping_pass(tmp_path, monkeypatch):
    run_dir, queue, docker = judge_run(
        tmp_path, monkeypatch, proposal=None, spot=0, posting=GROUP_POSTING
    )
    assert item_numbers(run_dir, kind="groups") == []
    assert "groups" not in json.loads((run_dir / "merged.json").read_text())["golden_001"]

    # Applying before a grouping pass does not mark the posting's grouping checked.
    _answer(queue, lambda i, b: "yes" if "(in-scope)" in b else "A")
    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((tmp_path / "goldens" / "golden_001.json").read_text())
    assert "groups_reviewed" not in golden

    # A later grouping pass still queues one `groups` item; deciding it marks grouping checked.
    judge_client(monkeypatch)
    al.main(["recheck", "--run", run_dir.name, "--key", "alternative_group"])
    (n,) = item_numbers(run_dir, kind="groups")
    _answer(queue, lambda i, b: '[["python", "rag"]]' if i == n else None)
    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((tmp_path / "goldens" / "golden_001.json").read_text())
    assert golden["groups_reviewed"] is True
    assert {e["skill_id"]: e.get("alternative_group") for e in golden["expected"]} == {
        "docker": None,
        "python": 1,
        "rag": 1,
    }


def test_agreed_groups_reach_the_answer_key_without_a_grouping_pass(tmp_path, monkeypatch):
    numbers = {"python": 1, "rag": 1}
    run_dir, queue, docker = judge_run(
        tmp_path,
        monkeypatch,
        proposal=None,
        spot=0,
        posting=GROUP_POSTING,
        a_over={"expected": grouped(ok_answer()["expected"], **numbers)},
        b_over={"expected": grouped(json.loads(json.dumps(B_EXPECTED)), **numbers)},
    )
    assert item_numbers(run_dir, kind="groups") == []
    assert json.loads((run_dir / "merged.json").read_text())["golden_001"]["groups"] == [
        ["python", "rag"]
    ]
    # a later grouping pass finds the posting settled and adds nothing
    judge_client(monkeypatch)
    al.main(["recheck", "--run", run_dir.name, "--key", "alternative_group"])
    assert item_numbers(run_dir, kind="groups") == []

    _answer(queue, lambda i, b: "yes" if "(in-scope)" in b else "A")
    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((tmp_path / "goldens" / "golden_001.json").read_text())
    assert golden["groups_reviewed"] is True
    groups = {e["skill_id"]: e.get("alternative_group") for e in golden["expected"]}
    assert groups == {"docker": None, "python": 1, "rag": 1}
    # accepted on agreement: nobody adjudicated it
    assert "alternative_group" not in golden["adjudicated"] + golden["adjudicated_by_model"]


def test_differing_groups_queue_one_groups_item_for_the_posting(tmp_path, monkeypatch):
    run_dir, queue, docker = judge_run(
        tmp_path,
        monkeypatch,
        proposal=None,
        spot=0,
        posting=GROUP_POSTING,
        a_over={"expected": grouped(ok_answer()["expected"], python=1, rag=1)},
    )
    (n,) = item_numbers(run_dir, kind="groups")
    item = json.loads((run_dir / "items.json").read_text())[n - 1]
    assert item["a"] == [["python", "rag"]] and item["b"] == []
    assert [s["skill_id"] for s in item["skills"]] == ["docker", "python", "rag"]
    assert "groups" not in json.loads((run_dir / "merged.json").read_text())["golden_001"]
    text = queue.read_text()
    assert f"## {n}. golden_001 - groups `alternative_group` (groups)" in text
    assert '- A grouped: [["python", "rag"]]' in text and "- B grouped: []" in text
    # a later grouping pass does not queue it twice
    judge_client(monkeypatch)
    al.main(["recheck", "--run", run_dir.name, "--key", "alternative_group"])
    assert item_numbers(run_dir, kind="groups") == [n]

    # the proposer and the judge settle it as they settle a `recheck` item
    judge_client(monkeypatch, {"decision": [["rag", "python"]], "why": "an or"})
    monkeypatch.setitem(al.PROVIDERS, "anthropic", al.call_anthropic)
    al.main(["propose", "--run", run_dir.name, "--model", "p-model", "--key", "alternative_group"])
    judge_client(monkeypatch, {"decision": [["python", "rag"]], "why": "X or Y"})
    al.main(["judge", "--run", run_dir.name, "--model", "j-model", "--key", "alternative_group"])
    assert dict(al.parse_queue(queue.read_text()))[n] == '[["python", "rag"]]'

    _answer(queue, lambda i, b: None if i == n else "yes" if "(in-scope)" in b else "A")
    al.main(["apply", "--run", run_dir.name])
    golden = json.loads((tmp_path / "goldens" / "golden_001.json").read_text())
    assert golden["groups_reviewed"] is True
    assert {e["skill_id"]: e.get("alternative_group") for e in golden["expected"]} == {
        "docker": None,
        "python": 1,
        "rag": 1,
    }
    assert "alternative_group" in golden["adjudicated_by_model"]
