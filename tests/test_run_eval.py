import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import run_eval  # noqa: E402

from app import extract  # noqa: E402


def test_heldout_requires_explicit_flag(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    with pytest.raises(SystemExit, match="release points"):
        run_eval.main(["--split", "heldout"])


def test_missing_api_key_exits_before_any_call(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(
        run_eval, "make_client", lambda: pytest.fail("client should not be created")
    )
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        run_eval.main([])


def _one_golden(tmp_path):
    (tmp_path / "evals/goldens").mkdir(parents=True)
    (tmp_path / "evals/goldens/golden_001.json").write_text(
        json.dumps(
            {
                "id": "g1",
                "split": "dev",
                "source_sha256": "x",
                "job_description": "Python",
                "expected": [
                    {"skill_id": "python", "requirement": "required", "raw_text": "Python"}
                ],
            }
        )
    )


def test_all_errors_prints_cause_and_writes_nothing(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    _one_golden(tmp_path)

    def boom(**kw):
        raise RuntimeError("401 invalid x-api-key")

    monkeypatch.setattr(
        run_eval, "make_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=boom))
    )
    with pytest.raises(SystemExit, match="Every Golden failed"):
        run_eval.main(["--repeats", "1", "--model", "m"])
    assert "401 invalid x-api-key" in capsys.readouterr().out
    assert not (tmp_path / "evals/results").exists()


def test_full_run_writes_results_with_mocked_model(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    (tmp_path / "evals/goldens").mkdir(parents=True)
    (tmp_path / "evals/goldens/golden_001.json").write_text(
        json.dumps(
            {
                "id": "g1",
                "split": "dev",
                "source_sha256": "x",
                "job_description": "Python and LangChain",
                "expected": [
                    {"skill_id": "python", "requirement": "required", "raw_text": "Python"},
                    {"skill_id": "langchain", "requirement": "required", "raw_text": "LangChain"},
                ],
            }
        )
    )

    tool = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={"skills": [{"skill_id": "python", "requirement": "required", "raw_text": "Python"}]},
    )
    resp = SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: resp))
    monkeypatch.setattr(run_eval, "make_client", lambda: client)

    run_eval.main(["--repeats", "2", "--model", "m"])

    [out] = list((tmp_path / "evals/results").iterdir())
    summary = json.loads((out / "summary.json").read_text())
    assert summary["aggregate"]["recall"]["mean"] == pytest.approx(0.5)
    assert summary["aggregate"]["recall"]["n"] == 2
    assert len((out / "predictions.jsonl").read_text().splitlines()) == 2
    md = (out / "summary.md").read_text()
    assert "Most-missed skills" in md
    assert "## By city" in md  # the per-city split rides along (HIR-242)
    assert "not recorded" in md  # this key matches no labelling run's pick


def _capture_cap(monkeypatch, tmp_path, argv):
    """Run the eval against a mocked model: (kwargs it was sent, summary.json, summary.md).

    HIR-223: a reading cut off at the output cap returns nothing and scores as a total miss,
    so measuring a model that writes more than our cap allows measures the cap. --max-tokens
    lifts it for one run; these tests pin that it reaches the request and nothing else does.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    _one_golden(tmp_path)

    seen = []
    tool = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={"skills": [{"skill_id": "python", "requirement": "required", "raw_text": "Python"}]},
    )
    resp = SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)
    client = SimpleNamespace(
        messages=SimpleNamespace(create=lambda **kw: (seen.append(kw), resp)[1])
    )
    monkeypatch.setattr(run_eval, "make_client", lambda: client)

    run_eval.main(argv)
    [out] = list((tmp_path / "evals/results").iterdir())
    return seen, json.loads((out / "summary.json").read_text()), (out / "summary.md").read_text()


def test_max_tokens_flag_raises_the_cap_for_this_run(monkeypatch, tmp_path):
    seen, summary, _ = _capture_cap(
        monkeypatch, tmp_path, ["--repeats", "1", "--model", "m", "--max-tokens", "8192"]
    )
    assert seen[0]["max_tokens"] == 8192
    assert summary["meta"]["max_tokens"] == 8192


def test_without_the_flag_the_cap_is_the_extractors_own(monkeypatch, tmp_path):
    """The default has to stay the live cap, or a trial run would silently measure
    something the poll does not do."""
    seen, summary, _ = _capture_cap(monkeypatch, tmp_path, ["--repeats", "1", "--model", "m"])
    assert seen[0]["max_tokens"] == extract.MAX_TOKENS
    assert summary["meta"]["max_tokens"] == extract.MAX_TOKENS


def test_the_run_records_which_cap_it_used(monkeypatch, tmp_path):
    """The run id and extractor_version do not encode the cap, so two runs of one model
    under different caps would otherwise be indistinguishable afterwards."""
    _, _, md = _capture_cap(
        monkeypatch, tmp_path, ["--repeats", "1", "--model", "m", "--max-tokens", "8192"]
    )
    assert "output cap 8192" in md


def _goldens_and_client(tmp_path):
    """One Golden whose extraction returns a skill the Golden does not list (an extra).

    Writes the Golden straight away: run_eval loads the Goldens before it builds a client,
    so creating them inside the make_client lambda would be too late.
    """
    (tmp_path / "evals/goldens").mkdir(parents=True)
    (tmp_path / "evals/goldens/golden_001.json").write_text(
        json.dumps(
            {
                "id": "g1",
                "split": "dev",
                "source_sha256": "x",
                "job_description": "Requirements: Python. We run on Kubernetes.",
                "expected": [
                    {"skill_id": "python", "requirement": "required", "raw_text": "Python"}
                ],
            }
        )
    )

    skills = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={
            "skills": [
                {"skill_id": "python", "requirement": "required", "raw_text": "Python"},
                {"skill_id": "kubernetes", "requirement": "required", "raw_text": "Kubernetes"},
            ]
        },
    )
    verdicts = SimpleNamespace(
        type="tool_use",
        name="record_verdicts",
        input={
            "verdicts": [
                {
                    "skill": "kubernetes",
                    "verdict": "model_wrong",
                    "reason": "only in the stack blurb",
                }
            ]
        },
    )

    def create(**kw):
        name = kw["tools"][0]["name"]
        block = verdicts if name == "record_verdicts" else skills
        return SimpleNamespace(stop_reason="tool_use", content=[block], usage=None)

    return SimpleNamespace(messages=SimpleNamespace(create=create))


def test_the_extras_judge_is_off_unless_asked_for(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    client = _goldens_and_client(tmp_path)
    monkeypatch.setattr(run_eval, "make_client", lambda: client)
    monkeypatch.setattr(
        run_eval.extras_judge,
        "judge_golden",
        lambda *a, **kw: pytest.fail("the judge should not run"),
    )

    run_eval.main(["--repeats", "1", "--model", "m"])

    [out] = list((tmp_path / "evals/results").iterdir())
    row = json.loads((out / "predictions.jsonl").read_text().splitlines()[0])
    assert "extras_verdicts" not in row


def test_the_extras_judge_writes_a_verdict_per_extra_on_run_1(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    client = _goldens_and_client(tmp_path)
    monkeypatch.setattr(run_eval, "make_client", lambda: client)

    run_eval.main(["--repeats", "2", "--model", "m", "--extras-judge"])

    [out] = list((tmp_path / "evals/results").iterdir())
    rows = [json.loads(line) for line in (out / "predictions.jsonl").read_text().splitlines()]
    assert rows[0]["extras_verdicts"] == [
        {"skill_id": "kubernetes", "verdict": "model_wrong", "reason": "only in the stack blurb"}
    ]
    assert "extras_verdicts" not in rows[1]  # run 2 is not judged twice
    summary = json.loads((out / "summary.json").read_text())
    assert summary["meta"]["extras_verdicts"]["model_wrong"] == 1
    assert "extras judge over run 1" in capsys.readouterr().out


def test_the_extras_judge_goes_through_the_experiment_when_langsmith_is_on(monkeypatch, tmp_path):
    """HIR-162: with an experiment, each judge call is handed to it to log inside run 1's
    trace; the judge client itself is never wrapped, so it cannot open a trace."""
    from contextlib import nullcontext

    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    client = _goldens_and_client(tmp_path)
    monkeypatch.setattr(run_eval, "make_client", lambda: client)
    judged = []

    class Exp:
        name, url = "x", None

        def trace(self, g):
            return nullcontext(
                SimpleNamespace(
                    mapping=lambda e: None, result=lambda p: None, record=lambda s: None
                )
            )

        def judged(self, golden_id, inputs, call):
            judged.append((golden_id, inputs["model"]))
            return call()

        def finish(self, *a):
            pass

    monkeypatch.setattr(run_eval.langsmith_eval, "start", lambda *a, **kw: Exp())
    wrapped = []
    monkeypatch.setattr(run_eval.langsmith_eval, "wrap_client", lambda c: wrapped.append(c) or c)

    run_eval.main(["--repeats", "1", "--model", "m", "--extras-judge"])

    assert judged == [("g1", run_eval.extras_judge.DEFAULT_JUDGE_MODEL)]
    assert len(wrapped) == 1  # the extractor's client only
    [out] = list((tmp_path / "evals/results").iterdir())
    row = json.loads((out / "predictions.jsonl").read_text().splitlines()[0])
    assert row["extras_verdicts"][0]["verdict"] == "model_wrong"


def test_grounding_lands_in_the_committed_summary(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    client = _goldens_and_client(tmp_path)
    monkeypatch.setattr(run_eval, "make_client", lambda: client)

    run_eval.main(["--repeats", "1", "--model", "m"])

    [out] = list((tmp_path / "evals/results").iterdir())
    summary = json.loads((out / "summary.json").read_text())
    # Both quotes are in the posting, so nothing was invented.
    assert summary["aggregate"]["grounding_accuracy"]["mean"] == 1.0
    assert "grounding_accuracy" in (out / "summary.md").read_text()


def test_langsmith_is_not_touched_without_a_key(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    client = _goldens_and_client(tmp_path)
    monkeypatch.setattr(run_eval, "make_client", lambda: client)
    monkeypatch.setattr(
        run_eval.langsmith_eval,
        "start",
        lambda *a, **kw: pytest.fail("start() must not be reached"),
    )
    # conftest already unsets the key; this asserts run_eval asks before it connects.
    monkeypatch.setattr(run_eval.langsmith_eval, "enabled", lambda: False)
    run_eval.main(["--repeats", "1", "--model", "m", "--no-langsmith"])
    assert list((tmp_path / "evals/results").iterdir())


def test_prompt_trial_reaches_the_request_and_only_this_run(monkeypatch, tmp_path):
    """HIR-368: a trial instruction is measured without touching the live prompt. It sits
    after the rules and before the skill list, the run is marked as a trial, and its
    extractor version is not the live one, so it can never pass for the live extractor."""
    from app.taxonomy import Taxonomy

    trial = tmp_path / "trial.md"
    trial.write_text("10. TRIAL RULE\n")
    live = extract.system_prompt(Taxonomy.load())
    seen, summary, md = _capture_cap(
        monkeypatch, tmp_path, ["--repeats", "1", "--model", "m", "--prompt-trial", str(trial)]
    )
    sent = seen[0]["system"][0]["text"]
    rules = extract.PRINCIPLES.rstrip("\n")
    assert sent == rules + "\n\n10. TRIAL RULE\n" + live[len(extract.PRINCIPLES) :]
    assert sent.index("10. TRIAL RULE") < sent.index("TAXONOMY (version")
    assert extract.system_prompt(Taxonomy.load()) == live
    assert summary["meta"]["prompt_trial"] == {"file": "trial.md", "text": "10. TRIAL RULE\n"}
    assert summary["meta"]["extractor_version"] != extract.extractor_version(Taxonomy.load(), "m")
    assert "prompt trial `trial.md`" in md


def test_without_a_trial_the_prompt_is_the_live_one(monkeypatch, tmp_path):
    from app.taxonomy import Taxonomy

    seen, summary, _ = _capture_cap(monkeypatch, tmp_path, ["--repeats", "1", "--model", "m"])
    assert seen[0]["system"][0]["text"] == extract.system_prompt(Taxonomy.load())
    assert "prompt_trial" not in summary["meta"]
    assert summary["meta"]["extractor_version"] == extract.extractor_version(Taxonomy.load(), "m")


def _split_golden(tmp_path, split):
    (tmp_path / "evals/goldens").mkdir(parents=True)
    (tmp_path / "evals/goldens/golden_001.json").write_text(
        json.dumps(
            {
                "id": "g1",
                "split": split,
                "source_sha256": "x",
                "job_description": "Python",
                "expected": [
                    {"skill_id": "python", "requirement": "required", "raw_text": "Python"}
                ],
            }
        )
    )
    tool = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={"skills": [{"skill_id": "python", "requirement": "required", "raw_text": "Python"}]},
    )
    resp = SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)
    return SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: resp))


def test_a_heldout_run_with_a_tracing_key_skips_tracing_and_finishes(monkeypatch, tmp_path, capsys):
    """HIR-394: a held-out run used to crash at startup on the upload guard unless
    --no-langsmith was passed by hand. It now skips tracing itself and says so."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("LANGSMITH_API_KEY", "ls-key")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    client = _split_golden(tmp_path, "heldout")
    monkeypatch.setattr(run_eval, "make_client", lambda: client)
    monkeypatch.setattr(
        run_eval.langsmith_eval,
        "start",
        lambda *a, **kw: pytest.fail("no tracing session on the held-out split"),
    )
    monkeypatch.setattr(
        run_eval.langsmith_eval,
        "wrap_client",
        lambda c: pytest.fail("the client must not be wrapped for tracing"),
    )

    run_eval.main(["--split", "heldout", "--i-am-releasing", "--repeats", "1", "--model", "m"])

    assert "langsmith: skipped for the heldout split" in capsys.readouterr().out
    [out] = list((tmp_path / "evals/results").iterdir())
    assert json.loads((out / "summary.json").read_text())["meta"]["split"] == "heldout"


def test_the_upload_guard_still_refuses_a_heldout_golden():
    """The guard the skip sits in front of is unchanged (HIR-394 keeps it)."""
    with pytest.raises(ValueError, match="only the dev split"):
        run_eval.langsmith_eval.example_payload(
            {"id": "g1", "split": "heldout", "job_description": "x", "expected": []}
        )


def test_a_dev_run_with_a_tracing_key_still_starts_tracing(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("LANGSMITH_API_KEY", "ls-key")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    client = _split_golden(tmp_path, "dev")
    monkeypatch.setattr(run_eval, "make_client", lambda: client)
    started = []
    monkeypatch.setattr(
        run_eval.langsmith_eval,
        "start",
        lambda goldens, meta: started.append([g["split"] for g in goldens]),
    )

    run_eval.main(["--repeats", "1", "--model", "m"])

    assert started == [["dev"]]


def test_a_trial_and_its_cap_reach_the_summary_question_too(monkeypatch, tmp_path):
    """HIR-1108: a short summary read without skills is asked a second question (HIR-920).
    In a trial, that second request must carry the trial prompt and the run's output cap,
    or the trial measures the live prompt on those postings."""
    from app.taxonomy import Taxonomy

    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    text = "A small team building data tools in Python for city planners."
    assert extract.is_summary(text)
    (tmp_path / "evals/goldens").mkdir(parents=True)
    (tmp_path / "evals/goldens/golden_001.json").write_text(
        json.dumps(
            {
                "id": "g1",
                "split": "dev",
                "source_sha256": "x",
                "job_description": text,
                "expected": [
                    {"skill_id": "python", "requirement": "required", "raw_text": "Python"}
                ],
            }
        )
    )
    trial = tmp_path / "trial.md"
    trial.write_text("10. TRIAL RULE\n")

    def answer(skills):
        tool = SimpleNamespace(type="tool_use", name="record_skills", input={"skills": skills})
        return SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)

    seen = []
    python = {"skill_id": "python", "requirement": "required", "raw_text": "Python"}

    def create(**kw):
        seen.append(kw)
        return answer([] if len(seen) == 1 else [python])

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    monkeypatch.setattr(run_eval, "make_client", lambda: client)

    run_eval.main(
        ["--repeats", "1", "--model", "m", "--prompt-trial", str(trial), "--max-tokens", "8192"]
    )

    assert len(seen) == 2, "the short summary should have been asked the second question"
    first, second = seen
    assert "10. TRIAL RULE" in second["system"][0]["text"]
    assert second["system"][0]["text"] == first["system"][0]["text"]
    assert second["system"][-1]["text"] == extract.SUMMARY_RULE
    assert second["max_tokens"] == 8192
    assert extract.system_prompt(Taxonomy.load()) != second["system"][0]["text"]
